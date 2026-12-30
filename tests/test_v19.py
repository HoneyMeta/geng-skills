"""v1.9: report view (counts, verdict tally, seven check groups), Word annotated copy, effect-only ANOVA check."""

import copy
import datetime
import json
import os
import re
import subprocess
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import docx_comments as dc  # noqa: E402
import geng_check as g  # noqa: E402
import model_table_check as mt  # noqa: E402

HERE = os.path.dirname(__file__)
SCRIPT = os.path.join(HERE, "..", "scripts", "geng_check.py")
CLINICAL = os.path.join(HERE, "..", "testdoc", "clinical_paper.docx")
TODAY = datetime.date(2026, 12, 8)
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def table(rows, caption="", notes="", index=0):
    return {"index": index, "name": None, "caption": caption, "notes": notes, "rows": [[{"text": c} for c in r] for r in rows]}


def model(rows):
    return mt.check_model_tables([table(rows)], "p.docx", g.chi_square_pvalue)


def has_comments_api():
    try:
        from docx.document import Document
    except ImportError:
        return False
    return hasattr(Document, "add_comment")


needs_docx = pytest.mark.skipif(not has_comments_api(), reason="python-docx >= 1.2 not installed")


@pytest.fixture(scope="module")
def clinical():
    return g.analyze(CLINICAL, today=TODAY)


VERDICTS = {
    "verdicts": [
        {"id": "data-0001", "verdict": "确认问题", "comment": "45 例中 23 例应为 51.1%。"},
        {"id": "data-0004", "verdict": "需复核", "comment": "t 值与均值差不符。"},
        {"id": "data-0007", "verdict": "可解释", "comment": "图在附录里引用。"},
        {"id": "data-0011", "verdict": "可解释", "comment": "页码是文章编号。"},
    ],
    "overallAssessment": "表 1 有一处百分比算错。",
}


# --------------------------------------------------------------------------- report view


def test_every_finding_type_has_a_label_and_a_group():
    sources = []
    for name in os.listdir(os.path.join(HERE, "..", "scripts")):
        if name.endswith(".py"):
            with open(os.path.join(HERE, "..", "scripts", name), encoding="utf-8") as fh:
                sources.append(fh.read())
    types = set()
    for text in sources:
        types.update(re.findall(r"[\"']type[\"']\s*:\s*[\"']([a-z_]+)[\"']", text))
        types.update(re.findall(r"_finding\(\s*[\"']([a-z_]+)[\"']", text))
    types.discard("")
    types -= {"cross_table_overlap", "cross_image_reuse"}  # v1.12: signals between papers, they have a report of their own
    assert len(types) > 40
    missing_label = sorted(t for t in types if t not in g.TYPE_LABELS)
    missing_group = sorted(t for t in types if t not in g.GROUP_OF_TYPE and t not in dict.fromkeys(
        t for _k, _n, _s, ts in g.CHECK_GROUPS for t in ts))
    assert missing_label == [] and missing_group == []
    assert [key for key, *_ in g.CHECK_GROUPS] == ["data", "stats", "references", "baselines", "text", "numbering", "images"]


def test_unjudged_report_says_these_are_only_signals(clinical):
    view = g.report_view(clinical, {})
    assert view["judged"] is False and view["unjudged"] == len(clinical["findings"])
    assert "模型尚未判读" in g.verdict_line(view) and "不是结论" in g.verdict_line(view)
    assert view["counts"] == {s: clinical["severityCounts"].get(s, 0) for s in ("high", "medium", "low")}
    groups = {item["key"]: item for item in view["groups"]}
    assert groups["images"]["status"] == "unchecked" and g.group_result_text(groups["images"]).startswith("未检查")
    assert groups["references"]["status"] == "found"
    assert groups["baselines"]["status"] == "unchecked"  # clinical paper has no comparison table


def test_partial_verdicts_tally_sort_and_explained_section(clinical):
    view = g.report_view(clinical, VERDICTS)
    assert view["judged"] and view["tally"] == {"确认问题": 1, "需复核": 1, "可解释": 2}
    assert view["unjudged"] == len(clinical["findings"]) - 4
    line = g.verdict_line(view)
    assert line.startswith("判读后：确认问题 1 · 需复核 1 · 可解释 2") and line.endswith(f"未判读 {view['unjudged']}")
    assert [r["id"] for r in view["explained"]] == ["data-0011"]  # numbering rows stay in their own section
    assert [r["id"] for r in view["numbering"] if r["verdict"] == "可解释"] == ["data-0007"]
    assert all(r["verdict"] != "可解释" for r in view["signals"])
    order = [(g.SEV_ORDER[r["severity"]], g.VERDICT_ORDER.get(r["verdict"], 2)) for r in view["signals"]]
    assert order == sorted(order)
    medium = [r["id"] for r in view["signals"] if r["severity"] == "medium"]
    assert medium[:2] == ["data-0001", "data-0004"]  # confirmed, then needs-review, then unjudged


def test_stat_pairs_are_readable():
    one = g.stat_pairs({"cells": [{"label": "治疗组 n(%)", "reported": "24(53.3)", "recomputed": "51.1%"}]})
    assert ("报告值", "24(53.3)") in one and len(one) == 3
    many = g.stat_pairs({"cells": [{"reported": "1"}, {"reported": "2"}, {"reported": "3"}]})
    assert many and many[0][1].startswith("3 处；第一处：")
    assert g.stat_pairs({"nested": {"a": 1}}) == []
    assert g.stat_pairs("not a dict") == []
    long = g.stat_pairs({"a": 1, "b": 2, "c": 3, "d": 4, "e": 5, "f": 6})
    assert len(long) == 4


def test_html_report_has_no_raw_json_and_escapes(tmp_path, clinical):
    data = copy.deepcopy(clinical)
    data["findings"][0]["explanation"] = "<script>alert(1)</script> 百分比不符"
    out = tmp_path / "r.html"
    g.generate_html_report(data, VERDICTS, str(out))
    html = out.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    assert '{"' not in html and "\"reported\":" not in html
    for title in ("各项检查概览", "已判读为可解释", "参考文献核查", "图像取证"):
        assert title in html
    assert "判读后：确认问题 1" in html and "表 1 有一处百分比算错。" in html


def test_pdf_report_renders(tmp_path, clinical):
    pytest.importorskip("reportlab")
    out = tmp_path / "r.pdf"
    assert g.generate_pdf_report(clinical, VERDICTS, str(out))
    assert out.stat().st_size > 10000


# --------------------------------------------------------------------------- annotated copy


def _comments(path):
    with zipfile.ZipFile(path) as z:
        if "word/comments.xml" not in z.namelist():
            return []
        xml = z.read("word/comments.xml").decode("utf-8")
    return re.findall(r"<w:comment\b[^>]*w:id=\"(\d+)\"", xml)


def _anchored_texts(path):
    """Text between commentRangeStart/End for each comment id."""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    out = {}
    for cid in re.findall(r"<w:commentRangeStart w:id=\"(\d+)\"", xml):
        start = xml.index(f'<w:commentRangeStart w:id="{cid}"')
        end = xml.index(f'<w:commentRangeEnd w:id="{cid}"', start)
        out[cid] = "".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", xml[start:end]))
    return out


def _plain_text(path):
    import docx

    doc = docx.Document(path)
    return "".join("".join(t.text or "" for t in p.iter(W + "t")) for p in doc.element.iter(W + "p"))


@needs_docx
def test_clinical_annotated_copy(tmp_path, clinical):
    out = tmp_path / dc.comments_name(CLINICAL)
    assert out.name == "clinical_paper.geng-comments.docx"
    res = dc.annotate_docx(CLINICAL, clinical, VERDICTS, str(out), type_label=g.type_label, sev_label=g.SEV_LABEL,
                           stat_pairs=g.stat_pairs)
    assert "error" not in res
    assert res["explained"] == 2 and res["unplaced"] == [] and res["sourceUnchanged"]
    assert res["comments"] == len(clinical["findings"]) - 2 == len(_comments(out))
    texts = list(_anchored_texts(out).values())
    assert any("51.1" in t or "24" in t for t in texts)  # the percent cell
    assert any("9.276" in t for t in texts)              # the t cell
    assert any(t.startswith("表2") or "表2" in t for t in texts)
    assert sum(1 for t in texts if re.match(r"^\s*\[\d\]", t)) >= 3  # reference entries
    assert _plain_text(out) == _plain_text(CLINICAL)  # run splits do not change the text
    with zipfile.ZipFile(out) as z:
        comments = z.read("word/comments.xml").decode("utf-8")
    assert comments.count(dc.DISCLAIMER) == 1 and "geng-skills" in comments and "模型判读：确认问题" in comments


def _build_docx(path, build):
    import docx

    doc = docx.Document()
    build(doc)
    doc.save(path)
    return path


@needs_docx
def test_merged_and_nested_tables_line_up_with_read_docx(tmp_path):
    def build(doc):
        doc.add_paragraph("表1 合并单元格")
        t1 = doc.add_table(rows=3, cols=4)
        t1.cell(0, 0).merge(t1.cell(0, 1)).text = "分组"
        t1.cell(0, 2).text, t1.cell(0, 3).text = "n", "%"
        for r, row in enumerate((["A", "x", "12", "40.0"], ["B", "y", "18", "60.0"]), start=1):
            for c, value in enumerate(row):
                t1.cell(r, c).text = value
        outer = doc.add_table(rows=1, cols=2)
        outer.cell(0, 0).text = "外层"
        inner = outer.cell(0, 1).add_table(rows=2, cols=2)
        inner.cell(0, 0).text, inner.cell(0, 1).text = "内层甲", "77.7"
        inner.cell(1, 0).text, inner.cell(1, 1).text = "内层乙", "88.8"

    path = _build_docx(str(tmp_path / "m.docx"), build)
    _text, tables = g.read_docx(path)
    import docx

    annotator = dc._Annotator(docx.Document(path))
    assert len(annotator.tables) == len(tables) == 3
    for tbl, rows in zip(annotator.tables, tables):
        grid = dc._cell_grid(tbl)
        assert [[dc._tc_text(tc) if i == 0 or tc is not row[i - 1] else "" for i, tc in enumerate(row)] for row in grid] == rows
    # nested table is its own table (index 3 in report numbering) and the cell lands inside it
    finding = {"id": "data-0001", "type": "count_percent_mismatch", "severity": "medium",
               "location": "m.docx#表3(表3) 行1 列2", "explanation": "x", "stat": {"cells": [{"reported": "77.7"}]}}
    runs, kind = annotator.anchor(finding)
    assert kind == "单元格" and "".join(r.text for r in runs) == "77.7"
    # a merged header: column 2 points at the same cell as column 1
    finding = {"id": "data-0002", "type": "x", "severity": "low", "location": "m.docx#表1(表1) 行1 列2", "stat": {}}
    runs, kind = annotator.anchor(finding)
    assert kind == "单元格" and "".join(r.text for r in runs) == "分组"


@needs_docx
def test_empty_cell_falls_back_to_caption_and_existing_comments_keep_ids(tmp_path):
    def build(doc):
        doc.add_paragraph("正文第一段，样本量为 30 例。")
        doc.add_paragraph("表1 空单元格")
        t = doc.add_table(rows=2, cols=2)
        t.cell(0, 0).text = "组"
        t.cell(1, 0).text = "A"
        para = doc.add_paragraph("作者原有批注的段落。")
        doc.add_comment(para.runs, text="作者自己的批注", author="Author", initials="AU")

    path = _build_docx(str(tmp_path / "e.docx"), build)
    data = {"source": "e.docx", "findings": [
        {"id": "data-0001", "type": "table_total_mismatch", "severity": "medium", "location": "e.docx#表1(表1) 行2 列2",
         "explanation": "空格子", "stat": {}},
        {"id": "data-0002", "type": "subgroup_sum_mismatch", "severity": "low", "location": "e.docx#正文样本量",
         "explanation": "句子", "stat": {"sentence": "样本量为 30 例"}},
        {"id": "data-0003", "type": "x", "severity": "low", "location": "e.docx#正文:找不到的句子内容", "explanation": "", "stat": {}},
    ]}
    out = str(tmp_path / "e.geng-comments.docx")
    res = dc.annotate_docx(path, data, {}, out, type_label=g.type_label, sev_label=g.SEV_LABEL, stat_pairs=g.stat_pairs)
    # a sentence that is not in the document: the signal still shows, on the first paragraph
    assert res["comments"] == 3 and res["unplaced"] == []
    assert res["anchors"] == {"表题": 1, "句子": 1, "全文": 1}
    ids = _comments(out)
    assert len(ids) == 4 and len(set(ids)) == 4
    texts = _anchored_texts(out)
    assert sorted(texts.values()) == sorted(["作者原有批注的段落。", "表1 空单元格", "样本量为 30 例", "正文第一段，样本量为 30 例。"])
    with zipfile.ZipFile(out) as z:
        assert "范围：正文:找不到的句子内容（全文性的信号，批注挂在标题上）" in z.read("word/comments.xml").decode("utf-8")
    assert _plain_text(out) == _plain_text(path)


@needs_docx
def test_document_wide_signals_find_a_place(tmp_path):
    def build(doc):
        doc.add_paragraph("一篇测试论文")
        doc.add_paragraph("正文。")
        doc.add_paragraph("图1 流程")
        doc.add_paragraph("图3 结果")
        doc.add_paragraph("Table 5 Correlation between factors")
        doc.add_paragraph("Table 6 Correlation between factors")
        doc.add_paragraph("[1] 甲. 第一条. 2020.")
        doc.add_paragraph("[2] 乙. 第二条. 2021.")

    path = _build_docx(str(tmp_path / "w.docx"), build)
    data = {"source": "w.docx", "findings": [
        {"id": "data-0001", "type": "caption_number_gap", "severity": "low", "location": "w.docx#图题注", "explanation": "跳号",
         "stat": {"kind": "图", "missingNumbers": ["2"]}},
        {"id": "data-0002", "type": "reference_never_cited", "severity": "low", "location": "w.docx#参考文献", "explanation": "未引用",
         "stat": {"entries": [2], "referenceCount": 2}},
        {"id": "data-0003", "type": "duplicate_caption_text", "severity": "low", "location": "w.docx#表题注", "explanation": "重复",
         "stat": {"kind": "表", "groups": [["Table 5 Correlation between factors", "Table 6 Correlation between factors"]]}},
        {"id": "data-0004", "type": "p_value_bunching", "severity": "info", "location": "w.docx#正文全部精确 p 值", "explanation": "堆积",
         "stat": {}},
    ]}
    out = str(tmp_path / "w.geng-comments.docx")
    res = dc.annotate_docx(path, data, {}, out, type_label=g.type_label, sev_label=g.SEV_LABEL, stat_pairs=g.stat_pairs)
    assert res["unplaced"] == [] and res["comments"] == 4
    texts = sorted(_anchored_texts(out).values())
    assert texts == sorted(["图1 流程", "[2] 乙. 第二条. 2021.", "Table 5 Correlation between factors", "一篇测试论文"])
    with zipfile.ZipFile(out) as z:
        comments = z.read("word/comments.xml").decode("utf-8")
    assert "geng-skills · 提示：" in comments and "提示风险" not in comments and "geng-skills · 低风险：" in comments


@needs_docx
def test_annotate_refuses_to_overwrite_source(tmp_path):
    path = _build_docx(str(tmp_path / "s.docx"), lambda doc: doc.add_paragraph("文字"))
    assert "error" in dc.annotate_docx(path, {"findings": []}, {}, path)


@needs_docx
def test_report_command_writes_annotated_copy_and_no_annotate_skips_it(tmp_path, clinical):
    findings = tmp_path / "findings.json"
    findings.write_text(json.dumps(clinical, ensure_ascii=False), encoding="utf-8")
    verdicts = tmp_path / "verdicts.json"
    verdicts.write_text(json.dumps(VERDICTS, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    base = [sys.executable, SCRIPT, "report", "--findings", str(findings), "--verdicts", str(verdicts)]
    out = subprocess.run(base + ["--out", str(tmp_path / "a.html"), "--input", CLINICAL], capture_output=True, text=True,
                         encoding="utf-8", env=env)
    assert out.returncode == 0, out.stderr
    copy_path = tmp_path / "clinical_paper.geng-comments.docx"
    assert copy_path.exists() and "批注版 Word" in out.stdout and "可解释的 2 条不批注" in out.stdout
    copy_path.unlink()
    out = subprocess.run(base + ["--out", str(tmp_path / "b.html"), "--input", CLINICAL, "--no-annotate"],
                         capture_output=True, text=True, encoding="utf-8", env=env)
    assert out.returncode == 0 and not copy_path.exists()
    # without --input and with the source not next to findings.json: a hint, no crash
    out = subprocess.run(base + ["--out", str(tmp_path / "c.html")], capture_output=True, text=True, encoding="utf-8",
                         env=env, cwd=str(tmp_path))
    assert out.returncode == 0 and "没找到原文 DOCX" in out.stdout


# --------------------------------------------------------------------------- effect-only ANOVA


EFFECTS = [["变异来源", "SS", "df", "MS", "F", "P"],
           ["A", "40.0", "2", "20.0", "8.00", "0.001"],
           ["B", "15.0", "1", "15.0", "6.00", "0.016"],
           ["A×B", "8.0", "2", "4.0", "1.60", "0.21"]]


def test_effect_only_anova_checks_ms():
    found, checked = model(EFFECTS)
    assert found == [] and checked == 1
    bad = [r[:] for r in EFFECTS]
    bad[2][3] = "7.5"  # 15.0 / 1 should be 15.0
    found, checked = model(bad)
    assert checked == 1 and [f["type"] for f in found] == ["anova_table_inconsistent"]
    stat = found[0]["stat"]
    assert stat["effectOnly"] is True and stat["rowsChecked"] == 3 and len(stat["issues"]) == 1
    assert "只核对了 MS" in found[0]["explanation"] or "MS" in found[0]["explanation"]


def test_effect_only_anova_skips_what_it_cannot_check():
    one_row = EFFECTS[:2]
    assert model(one_row)[0] == []
    no_ms = [[c for i, c in enumerate(r) if i != 3] for r in EFFECTS]
    assert model(no_ms)[0] == []
    fractional = [r[:] for r in EFFECTS]
    fractional[1][2] = "1.5"  # Greenhouse–Geisser df: MS is not SS/df of an integer df
    fractional[1][3] = "99"
    assert model(fractional)[0] == []  # row A is skipped; B and A×B are consistent
    fractional[2][3] = "1.0"
    found = model(fractional)[0]
    assert len(found) == 1 and found[0]["stat"]["rowsChecked"] == 2


def test_anova_with_several_error_rows_is_left_alone():
    rows = [["来源", "SS", "df", "MS", "F", "P"],
            ["组间", "30.0", "2", "15.0", "5.00", "0.01"],
            ["误差(组间)", "60.0", "20", "3.0", "", ""],
            ["时间", "12.0", "3", "99.0", "2.00", "0.12"],
            ["误差(时间)", "120.0", "60", "2.0", "", ""]]
    assert model(rows)[0] == []
