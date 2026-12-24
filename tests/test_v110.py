"""v1.10: re-check against the previous findings, and .doc / .wps / .rtf / .odt input."""

import copy
import datetime
import json
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import docx_comments as dc  # noqa: E402
import geng_check as g  # noqa: E402
import legacy_doc  # noqa: E402
import recheck  # noqa: E402

HERE = os.path.dirname(__file__)
CLINICAL = os.path.join(HERE, "..", "testdoc", "clinical_paper.docx")
TODAY = datetime.date(2026, 12, 8)
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600


@pytest.fixture(scope="module")
def clinical():
    return g.analyze(CLINICAL, today=TODAY)


def by_type(data, kind):
    return next(f for f in data["findings"] if f["type"] == kind)


def verdicts_for(data, **kinds):
    return {"verdicts": [{"id": by_type(data, kind)["id"], "verdict": verdict, "comment": f"{kind} 的说明"} for kind, verdict in kinds.items()]}


def finding(kind="count_percent_mismatch", location="a.docx#表1", stat=None, severity="medium", explanation="说明"):
    return {"type": kind, "location": location, "stat": stat or {"cell": "24(51.1)"}, "severity": severity, "explanation": explanation}


def result(findings, source="a.docx", **stats):
    data = {"source": source, "toolVersion": g.TOOL_VERSION, "stats": stats, "findings": copy.deepcopy(findings), "generatedAt": "2026-12-20T10:00:00"}
    for i, item in enumerate(data["findings"], 1):
        item["id"] = f"data-{i:04d}"
    return data


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["geng_check.py", *map(str, args)])
    g.main()


# --- matching -------------------------------------------------------------------------


def test_same_paper_under_another_name_is_all_same(clinical, tmp_path):
    copy_path = tmp_path / "修改稿.docx"
    shutil.copyfile(CLINICAL, copy_path)
    new = g.analyze(str(copy_path), today=TODAY)
    info = recheck.compare(new, clinical, verdicts_for(clinical, reported_t_inconsistent="确认问题", subgroup_sum_mismatch="可解释"))
    assert info["counts"] == {"same": len(clinical["findings"]), "changed": 0, "new": 0, "resolved": 0, "notRechecked": 0}
    assert info["carriedVerdicts"] == 2 and info["notes"] == []
    assert all("movedFrom" not in f["previous"] for f in new["findings"])


def test_changed_new_and_resolved():
    old = result([finding(), finding(kind="table_total_mismatch", stat={"sum": 38}), finding(kind="p_value_bunching", location="a.docx#正文")])
    new = result([finding(stat={"cell": "24(52.2)"}, location="b.docx#表1"), finding(kind="reference_year_implausible", location="b.docx#参考文献 第2条")], source="b.docx")
    info = recheck.compare(new, old, {"verdicts": [{"id": "data-0001", "verdict": "确认问题", "comment": "应为 53.3%"}]})
    changed, added = new["findings"]
    assert changed["previous"]["status"] == "changed" and changed["previous"]["stat"] == {"cell": "24(51.1)"}
    assert changed["previous"]["verdict"] == "确认问题"
    assert added["previous"] == {"status": "new"}
    assert sorted(item["type"] for item in info["resolved"]) == ["p_value_bunching", "table_total_mismatch"]
    assert info["resolved"][0]["location"] == "表1" and info["carriedVerdicts"] == 0


def test_a_table_inserted_in_front_moves_the_signals():
    cells = ["3.12±0.85", "4.56±1.02"]
    old = result([finding(location="a.docx#表1 行4", stat={"cells": cells, "reported": "9.276"}), finding(kind="table_total_mismatch", location="a.docx#表2", stat={"sum": 38})])
    new = result([finding(location="a.docx#表2 行4", stat={"cells": cells, "reported": "8.276"}), finding(kind="table_total_mismatch", location="a.docx#表3", stat={"sum": 38})])
    recheck.compare(new, old, {"verdicts": [{"id": "data-0002", "verdict": "需复核"}]})
    first, second = (f["previous"] for f in new["findings"])
    assert (first["status"], first["movedFrom"]) == ("changed", "表1 行4")
    assert (second["status"], second["movedFrom"], second["verdict"]) == ("same", "表2", "需复核")


def test_another_problem_at_a_similar_place_is_new():
    old = result([finding(location="a.docx#表1 行4", stat={"cells": ["3.12±0.85", "4.56±1.02"], "reported": "9.276"}, explanation="甲")])
    new = result([finding(location="a.docx#表5 行4", stat={"cells": ["70.1±9.9", "71.4±8.8"], "reported": "1.1"}, explanation="乙")])
    assert recheck.compare(new, old)["counts"] == {"same": 0, "changed": 0, "new": 1, "resolved": 1, "notRechecked": 0}


def test_each_old_signal_is_used_once():
    old = result([finding()])
    new = result([finding(), finding()])
    assert [f["previous"]["status"] for f in (recheck.compare(new, old), new)[1]["findings"]] == ["same", "new"]


def test_checks_that_did_not_run_are_not_resolved():
    items = [finding(kind="reference_not_found", location="a.docx#参考文献 第1条"), finding(kind="baseline_value_not_in_source", location="a.docx#Table 1"),
             finding(kind="duplicate_row", location="raw.xlsx#Sheet1 第 3、9 行")]
    old = result(items, referencesVerifiedOnline=True, baselinesFetchedOnline=True, rawDataFiles=[{"file": "raw.xlsx"}])
    info = recheck.compare(result([]), old)
    assert info["counts"]["resolved"] == 0 and [item["reason"].split("（")[1] for item in info["notRechecked"]] == ["--verify-refs）", "--fetch-baselines）", "--data-file）"]
    info = recheck.compare(result([], referencesVerifiedOnline=True, baselinesFetchedOnline=True, rawDataFiles=[{"file": "raw.xlsx"}]), old)
    assert info["counts"]["resolved"] == 3 and info["notRechecked"] == []


def test_findings_of_an_older_version_get_a_note():
    old = result([finding()])
    del old["toolVersion"]
    assert "1.9 或更早" in recheck.compare(result([finding()]), old)["notes"][0]


# --- verdicts and report --------------------------------------------------------------


def rechecked():
    old = result([finding(), finding(kind="table_total_mismatch", stat={"sum": 38}), finding(kind="p_value_bunching", location="a.docx#正文"),
                  finding(kind="subgroup_sum_mismatch", location="a.docx#正文样本量", stat={"total": 120})])
    new = result([finding(stat={"cell": "24(52.2)"}), finding(kind="table_total_mismatch", stat={"sum": 38}),
                  finding(kind="subgroup_sum_mismatch", location="a.docx#正文样本量", stat={"total": 120})])
    recheck.compare(new, old, {"verdicts": [{"id": "data-0001", "verdict": "确认问题"}, {"id": "data-0002", "verdict": "需复核", "comment": "合计不对"},
                                            {"id": "data-0003", "verdict": "可解释"}, {"id": "data-0004", "verdict": "可解释", "comment": "第三组"}]})
    return new


def test_only_unchanged_signals_keep_the_old_verdict():
    data = rechecked()
    rows = {r["id"]: r for r in g.report_view(data, {})["signals"] + g.report_view(data, {})["explained"]}
    assert (rows["data-0001"]["verdict"], rows["data-0001"]["change"]) == ("", "数字变了")
    assert "24(51.1)" in rows["data-0001"]["before"] and "确认问题" in rows["data-0001"]["before"]
    assert (rows["data-0002"]["verdict"], rows["data-0002"]["carried"], rows["data-0002"]["change"]) == ("需复核", True, "仍在")
    assert rows["data-0003"]["verdict"] == "可解释"
    view = g.report_view(data, {"verdicts": [{"id": "data-0002", "verdict": "可解释", "comment": "已改表注"}]})
    row = next(r for r in view["explained"] if r["id"] == "data-0002")
    assert row["comment"] == "已改表注" and not row["carried"]
    assert "其中 1 条沿用上次" in g.verdict_line(view) and "未判读 1" in g.verdict_line(view)


def test_report_shows_the_comparison(tmp_path):
    data = rechecked()
    html = open(g.generate_html_report(data, {}, str(tmp_path / "r.html")), encoding="utf-8").read()
    assert "和上次相比" in html and "不再出现 1 · 仍在 2 · 数字变了 1 · 新出现 0" in html
    assert "p 值在 0.05 下方堆积" in html or g.type_label("p_value_bunching") in html
    assert "需复核（沿用上次）" in html and recheck.NOTE in html
    pytest.importorskip("reportlab")
    assert os.path.getsize(g.generate_pdf_report(data, {}, str(tmp_path / "r.pdf"))) > 2000


def test_report_without_previous_is_as_before(clinical, tmp_path):
    view = g.report_view(clinical, {})
    assert view["recheck"] is None and all(r["change"] == "" and not r["carried"] for r in view["signals"])
    html = open(g.generate_html_report(clinical, {}, str(tmp_path / "r.html")), encoding="utf-8").read()
    assert "和上次相比" not in html and "沿用上次" not in html and "class=\"change" not in html


def test_word_comments_say_what_changed():
    lines = dc._comment_lines({**finding(), "id": "data-0001", "previous": {"status": "new"}}, {}, str, {}, [], False)
    assert "和上次相比：新出现。" in lines
    lines = dc._comment_lines({**finding(), "previous": {"status": "same"}}, {"verdict": "需复核", "comment": "查", "carried": True}, str, {}, [], False)
    assert "模型判读（沿用上次）：需复核。查" in lines
    lines = dc._comment_lines({**finding(), "previous": {"status": "changed", "verdict": "确认问题"}}, {}, str, {}, [], False)
    assert "和上次相比：数字变了（上次判读：确认问题）。" in lines


def test_command_line(tmp_path, monkeypatch, capsys):
    first, second = tmp_path / "f1.json", tmp_path / "f2.json"
    run(monkeypatch, "data", "--input", CLINICAL, "--out", first, "--today", "2026-12-08")
    old = json.loads(first.read_text(encoding="utf-8"))
    assert old["toolVersion"] == g.TOOL_VERSION and "recheck" not in old
    verdicts = tmp_path / "v1.json"
    verdicts.write_text(json.dumps({**verdicts_for(old, reported_t_inconsistent="确认问题"), "overallAssessment": "上次的结论"}, ensure_ascii=False), encoding="utf-8")
    run(monkeypatch, "data", "--input", CLINICAL, "--out", second, "--today", "2026-12-08", "--previous", first, "--previous-verdicts", verdicts)
    total = len(old["findings"])
    out = capsys.readouterr().out
    assert f"不再出现 0 · 仍在 {total} · 数字变了 0 · 新出现 0" in out and f"还要判读 {total - 1} 条" in out
    # last time's verdicts.json by mistake: its ids belong to the old findings
    run(monkeypatch, "report", "--findings", second, "--verdicts", verdicts, "--out", tmp_path / "r.html", "--no-annotate")
    assert "给的 verdicts.json 是上次的" in capsys.readouterr().out
    html = (tmp_path / "r.html").read_text(encoding="utf-8")
    assert "确认问题（沿用上次）" in html and "上次的结论" not in html


def test_wrong_previous_files_are_explained(tmp_path, monkeypatch):
    other = tmp_path / "x.json"
    other.write_text("{}", encoding="utf-8")
    for args, message in ((["--previous", other], "findings.json"), (["--previous", tmp_path / "missing.json"], "读不了"), (["--previous-verdicts", other], "一起用")):
        with pytest.raises(SystemExit, match=message):
            run(monkeypatch, "data", "--input", CLINICAL, "--out", tmp_path / "f.json", *args)


# --- old formats ----------------------------------------------------------------------


def fake_word(calls):
    def convert(source, target, timeout):
        calls.append(source.name)
        shutil.copyfile(CLINICAL, target)

    return [("Word", convert)]


def test_doc_input_from_data_to_annotated_copy(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(legacy_doc, "available_converters", lambda: fake_word(calls))
    source = tmp_path / "in" / "临床论文.doc"
    source.parent.mkdir()
    source.write_bytes(OLE)
    out = tmp_path / "out"
    run(monkeypatch, "data", "--input", source, "--out", out / "findings.json", "--today", "2026-12-08")
    data = json.loads((out / "findings.json").read_text(encoding="utf-8"))
    assert data["convertedFrom"]["name"] == "临床论文.doc" and data["convertedFrom"]["converter"] == "Word"
    assert data["source"] == "临床论文.converted.docx" and data["findings"]
    run(monkeypatch, "images", "--input", source, "--out-dir", out / "img")
    run(monkeypatch, "report", "--findings", out / "findings.json", "--out", out / "report.html")
    html = (out / "report.html").read_text(encoding="utf-8")
    assert "<h1>临床论文.doc</h1>" in html and "用 Word 转成 .docx 检测" in html
    if "未生成批注版" not in capsys.readouterr().out:
        assert (out / "临床论文.geng-comments.docx").is_file()
    assert [p.name for p in source.parent.iterdir()] == ["临床论文.doc"] and len(calls) == 2


def test_textutil_is_not_used_because_it_drops_the_tables(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy_doc, "available_converters", lambda: [("textutil", lambda *a: pytest.fail("used"))])
    source = tmp_path / "a.doc"
    source.write_bytes(OLE)
    with pytest.raises(SystemExit, match="另存为 .docx"):
        run(monkeypatch, "data", "--input", source, "--out", tmp_path / "f.json")


def test_other_inputs_are_not_converted(tmp_path):
    assert g.readable_input(CLINICAL, str(tmp_path)) == (CLINICAL, None)
    assert g.readable_input(str(tmp_path), str(tmp_path)) == (str(tmp_path), None)
