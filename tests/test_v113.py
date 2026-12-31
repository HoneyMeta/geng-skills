"""v1.13: the numbers of the tables computed again from the raw data, and quieter checks of raw data files."""

import csv
import json
import math
import os
import random
import re
import sys
import zipfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import geng_check as g  # noqa: E402
import raw_match as m  # noqa: E402
import rawdata_check as raw  # noqa: E402

SAMPLE = os.path.join(HERE, "..", "testdoc", "rawdata")
GROUPS = ("对照组", "试验组")
MEASURES = [("年龄", "岁", 52, 9, 0), ("BMI", "kg/m2", 24, 3, 1), ("ALT", "U/L", 38, 11, 1), ("TG", "mmol/L", 1.7, 0.5, 2), ("空腹血糖", "mmol/L", 6.1, 1.1, 2)]


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows(rows)
    return str(path)


def rich(grid, caption="", notes="", index=0):
    return {"index": index, "name": "", "caption": caption, "notes": notes, "rows": [[{"text": x, "spanCopy": False} for x in row] for row in grid]}


def check(grid, path, caption="表1 两组比较（均值±标准差）", data_map=None):
    return m.check_raw_match([rich(grid, caption)], [path], "paper.docx", g.chi_square_pvalue, data_map)


def mean_sd(values, d=2, se=False):
    mean = math.fsum(values) / len(values)
    sd = math.sqrt(math.fsum((x - mean) ** 2 for x in values) / (len(values) - 1))
    return f"{mean:.{d}f} ± {sd / math.sqrt(len(values)) if se else sd:.{d}f}"


@pytest.fixture
def study(tmp_path):
    """(raw file, table grid, values(name, group)) of two groups of 45, everything consistent."""
    rng = random.Random(3)
    rows = [["编号", "分组", "性别"] + [n for n, *_ in MEASURES]]
    for i in range(1, 91):
        group = GROUPS[i > 45]
        rows.append([str(i), group, rng.choice("男女")] + [f"{rng.gauss(mu + (0.3 * s if i > 45 else 0), s):.{d}f}" for _n, _u, mu, s, d in MEASURES])
    path = write_csv(tmp_path / "raw.csv", rows)
    names = [n for n, *_ in MEASURES]

    def values(name, group):
        return [float(r[3 + names.index(name)]) for r in rows[1:] if r[1] == group]

    grid = [["指标", "对照组 (n=45)", "试验组 (n=45)", "P"]]
    for name, unit, *_ in MEASURES:
        a, b = values(name, GROUPS[0]), values(name, GROUPS[1])
        p = m.test_p_values([a, b], g.chi_square_pvalue)["t 检验"]
        grid.append([f"{name}（{unit}）", mean_sd(a), mean_sd(b), f"{p:.3f}"])
    for sex in "男女":
        counts = [sum(1 for r in rows[1:] if r[1] == group and r[2] == sex) for group in GROUPS]
        grid.append([sex] + [f"{c} ({100 * c / 45:.1f})" for c in counts] + [""])
    return path, grid, values


def by_problem(findings):
    return {f["stat"].get("problem") or f["type"]: f for f in findings}


# ---------------------------------------------------------------------------
# the numbers of a table
# ---------------------------------------------------------------------------


def test_a_table_made_from_the_raw_data_gives_no_signal(study):
    path, grid, _values = study
    findings, trace = check(grid, path)
    assert findings == []
    assert trace["counts"] == {"match": 14, "close": 0, "differ": 0, "missing": 0}
    row = trace["tables"][0]["rows"][0]
    assert row["cells"][0]["source"] == "raw.csv#sheet1!D，分组 = 对照组" and row["cells"][0]["basis"] == "按数值对应"
    assert [r["p"]["status"] for r in trace["tables"][0]["rows"][:5]] == ["match"] * 5 and row["p"]["test"] == "t 检验"


def test_two_extreme_values_left_out(study):
    path, grid, values = study
    grid[3][2] = mean_sd(sorted(values("ALT", "试验组"))[:-2])
    (finding,), _ = check(grid, path)
    assert finding["stat"]["problem"] == "excluded" and finding["severity"] == "medium"
    assert finding["stat"]["dropped"] == sorted(values("ALT", "试验组"))[-2:]
    assert finding["location"].endswith("行4 列3") and "剔除标准" in finding["explanation"]


def test_a_number_copied_from_the_other_group_or_another_row(study):
    path, grid, _values = study
    grid[4][1] = grid[4][2]
    grid[2][2] = grid[5][2]
    findings = by_problem(check(grid, path)[0])
    assert set(findings) == {"other_group", "other_row"}
    assert findings["other_group"]["stat"]["sameAs"] == "试验组" and findings["other_group"]["severity"] == "high"
    assert findings["other_row"]["stat"]["sameAs"].startswith("空腹血糖") and findings["other_row"]["severity"] == "high"


def test_standard_errors_called_standard_deviations_are_one_signal(study):
    path, grid, values = study
    for r, name in ((1, "年龄"), (2, "BMI")):
        grid[r][1:3] = [mean_sd(values(name, group), se=True) for group in GROUPS]
    (finding,), _trace = check(grid, path)
    assert finding["stat"]["problem"] == "se_as_sd" and finding["stat"]["count"] == 4
    assert finding["location"].endswith("行2 列2 等 4 处"), "the comment in Word needs a cell"
    findings, _ = check(grid, path, caption="表1 两组比较（均值±标准误）")
    assert [f for f in findings if f["stat"].get("problem") == "se_as_sd"] == []
    findings, _ = check(grid, path, caption="表1 两组比较")
    assert [(f["severity"], f["stat"]["problem"]) for f in findings] == [("low", "se_unstated")]


def test_one_person_moved_between_two_rows_of_counts_is_one_signal(study):
    path, grid, _values = study
    men, women = (int(grid[r][2].split()[0]) for r in (6, 7))
    grid[6][2], grid[7][2] = (f"{c} ({100 * c / 45:.1f})" for c in (men - 1, women + 1))
    (finding,), _ = check(grid, path)
    assert finding["type"] == "raw_count_mismatch" and finding["stat"]["count"] == 2 and finding["severity"] == "medium"


def test_one_wrong_number_in_a_row_of_two_is_placed_by_the_rest_of_the_table(study):
    path, grid, _values = study
    grid[3][0] = "指标甲"  # no name to go by: the other group, the right SD and the column next to it speak for ALT
    right = grid[3][2]
    grid[3][2] = ("5" if right[0] != "5" else "6") + right[1:]
    (finding,), trace = check(grid, path)
    assert finding["stat"]["recomputed"] == right and finding["stat"]["problem"] == "mean" and trace["counts"]["missing"] == 0


def test_a_coded_category_is_placed_by_the_rows_around_it(tmp_path):
    rng = random.Random(12)
    rows = [["id", "arm", "edu", "age", "bmi"]] + [[str(i), "12"[i % 2], rng.choice("1233"), f"{rng.gauss(55, 9):.1f}", f"{rng.gauss(23, 3):.1f}"] for i in range(120)]
    path = write_csv(tmp_path / "raw.csv", rows)
    grid = [["Item", "Intervention (n = 60)", "Control (n = 60)"]]
    for label, c in (("Age, years", 3), ("BMI", 4)):
        grid.append([label, *(mean_sd([float(r[c]) for r in rows[1:] if r[1] == a]) for a in "12")])
    counts = {(e, a): sum(1 for r in rows[1:] if r[1:3] == [a, e]) for e in "123" for a in "12"}
    counts["1", "2"] += 2
    for label, e in (("Primary", "1"), ("Secondary", "2"), ("University", "3")):
        grid.append([label] + [f"{counts[e, a]} ({100 * counts[e, a] / 60:.1f}%)" for a in "12"])
    (finding,), _ = check(grid, path, caption="Table 1 Mean ± SD or n (%)")
    assert finding["type"] == "raw_count_mismatch" and finding["stat"]["row"] == "Primary"
    assert finding["stat"]["source"].endswith("（edu）= 1") and finding["stat"]["reported"].startswith(str(counts["1", "2"]))


def test_the_report_keeps_the_order_of_the_paper_and_every_row_that_differs():
    def row(i):
        return {"row": i + 2, "label": f"r{i}", "cells": [{"column": 2, "head": "A", "paper": "1", "raw": "1", "status": "differ" if i in (3, 49) else "match"}]}

    (table,) = g.raw_match.report_tables({"tables": [{"table": 1, "caption": "Table 1", "counts": {"match": 48, "differ": 2}, "rows": [row(i) for i in range(50)]}]})
    assert [r["label"] for r in table["rows"]] == [f"r{i}" for i in [*range(39), 49]] and table["more"] == 10


def test_a_p_value_no_usual_test_gives(study):
    path, grid, values = study
    row = next(r for r in range(1, 6) if float(grid[r][3]) > 0.2)
    grid[row][3] = "0.012"
    (finding,), _ = check(grid, path)
    assert finding["type"] == "raw_p_mismatch" and finding["severity"] == "high" and finding["stat"]["decisionError"]
    tests = m.test_p_values([values(MEASURES[row - 1][0], x) for x in GROUPS], g.chi_square_pvalue)
    grid[row][3] = f"{tests['秩和检验']:.3f}"
    assert check(grid, path)[0] == [], "the rank-sum test is a usual test too"


def test_another_n_in_the_header(study):
    path, grid, _values = study
    grid[0][1] = "对照组 (n=43)"
    findings, _ = check(grid, path)
    assert [f["type"] for f in findings] == ["raw_n_mismatch"] and findings[0]["stat"]["n"] == 45


def test_other_data_says_nothing(study, tmp_path):
    _path, grid, _values = study
    rng = random.Random(8)
    other = write_csv(tmp_path / "other.csv", [["样品", "温度", "强度"]] + [[f"S{i}", f"{rng.gauss(200, 20):.1f}", f"{rng.gauss(35, 4):.2f}"] for i in range(60)])
    findings, trace = check(grid, other)
    assert findings == [] and trace["counts"]["match"] == 0


def test_another_version_of_the_data_is_one_signal(study, tmp_path):
    _path, grid, values = study
    rows = [["编号", "分组"] + [n for n, *_ in MEASURES]]
    for group in GROUPS:  # the same people, but three measures were corrected later
        columns = [values(n, group) for n, *_ in MEASURES]
        for i in range(45):
            rows.append([f"{group}{i}", group] + [f"{c[i] * (1.04 if k >= 2 else 1):.4f}" for k, c in enumerate(columns)])
    findings, trace = check(grid[:6], write_csv(tmp_path / "v2.csv", rows))
    assert trace["counts"]["match"] == 4
    assert [f["type"] for f in findings] == ["raw_table_mismatch"] and findings[0]["severity"] == "medium"


def test_one_column_per_group(tmp_path):
    rng = random.Random(4)
    columns = {name: [round(rng.gauss(mu, 6), 2) for _ in range(12)] for name, mu in (("Vehicle", 100), ("Low dose", 88), ("High dose", 71))}
    path = write_csv(tmp_path / "raw.csv", [list(columns)] + [[f"{c[i]:.2f}" for c in columns.values()] for i in range(12)])
    grid = [["", *columns], ["Weight (g)", *(mean_sd(v) for v in columns.values())]]
    findings, trace = check(grid, path, caption="Table 1 Body weight (mean ± SD)")
    assert findings == [] and trace["counts"]["match"] == 3


def test_before_and_after_in_columns_of_their_own(tmp_path):
    rng = random.Random(5)
    rows = [["id", "group", "SBP_pre", "SBP_post", "HR_pre", "HR_post"]]
    for i in range(60):
        base, rate = rng.gauss(150, 11), rng.gauss(76, 7)
        rows.append([f"p{i}", "AB"[i % 2], f"{base:.0f}", f"{base - rng.gauss(9, 5):.0f}", f"{rate:.0f}", f"{rate - rng.gauss(2, 3):.0f}"])
    path = write_csv(tmp_path / "raw.csv", rows)

    def pick(c, group):
        return [float(r[c]) for r in rows[1:] if r[1] == group]

    grid = [["Variable", "A pre", "A post", "B pre", "B post"]]
    for name, c in (("SBP (mmHg)", 2), ("Heart rate (bpm)", 4)):
        grid.append([name] + [mean_sd(pick(c + k, group), 1) for group in "AB" for k in (0, 1)])
    findings, trace = check(grid, path, caption="Table 2 Mean ± SD")
    assert findings == [] and trace["counts"]["match"] == 8


def test_medians_with_either_kind_of_quartiles(tmp_path):
    rng = random.Random(6)
    data = {k: [round(rng.lognormvariate(3, 0.5), 1) for _ in range(31)] for k in ("CRP", "IL-6")}
    path = write_csv(tmp_path / "raw.csv", [["CRP", "IL-6"]] + [[data["CRP"][i], data["IL-6"][i]] for i in range(31)])
    grid = [["指标", "全体 (n=31)"]]
    for (name, v), method in zip(data.items(), ("inc", "exc")):
        q = m.quantiles(sorted(v), method)
        grid.append([name, f"{q[1]:.2f} ({q[0]:.2f}, {q[2]:.2f})"])
    findings, trace = check(grid, path, caption="表1 中位数（四分位数）")
    assert findings == [] and trace["counts"]["match"] == 2


# ---------------------------------------------------------------------------
# the map file
# ---------------------------------------------------------------------------


def test_what_was_not_found_can_be_given_by_hand(study):
    path, grid, values = study
    # no name to go by, and neither number is right
    grid[3][:3] = ["指标甲", mean_sd([v + 3 for v in values("ALT", "对照组")]), mean_sd([v * 1.2 for v in values("ALT", "试验组")])]
    findings, trace = check(grid, path)
    assert findings == [] and trace["counts"]["missing"] == 2
    template = trace["template"]
    table = template["tables"][0]
    assert table["rows"]["行4 指标甲"] is None and table["rows"]["行2 年龄（岁）"] == "raw.csv#sheet1!D"
    assert table["columns"]["列3 试验组 (n=45)"] == {"column": "raw.csv#sheet1!B", "value": "试验组"}
    assert check(grid, path, data_map=template)[0] == [], "the template itself changes nothing"
    table["rows"]["行4 指标甲"] = "raw.csv#sheet1!F"
    findings, trace = check(grid, path, data_map=template)
    assert {f["type"] for f in findings} == {"raw_value_mismatch"} and trace["counts"]["differ"] == 2
    assert findings[0]["stat"]["basis"] == "按给定的对应关系"


def test_a_wrong_entry_in_the_map_file_is_an_error_not_a_guess(study, tmp_path):
    path, grid, _values = study
    template = check(grid, path)[1]["template"]
    template["tables"][0]["rows"]["行2 年龄（岁）"] = "raw.csv#sheet1!ZZ"
    with pytest.raises(SystemExit, match="ZZ"):
        check(grid, path, data_map=template)
    broken = tmp_path / "map.json"
    broken.write_text("[1, 2", encoding="utf-8")
    with pytest.raises(SystemExit):
        m.load_map(str(broken))


# ---------------------------------------------------------------------------
# command line, report, comments, re-check: the invented sample paper
# ---------------------------------------------------------------------------


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["geng_check.py", *map(str, args)])
    g.main()


@pytest.fixture
def sample(monkeypatch, tmp_path, capsys):
    out = tmp_path / "f.json"
    run(monkeypatch, "data", "--input", os.path.join(SAMPLE, "sleep.docx"), "--data-file", os.path.join(SAMPLE, "sleep_raw.xlsx"), "--out", out)
    return out, json.loads(out.read_text(encoding="utf-8")), capsys.readouterr().out


def test_the_sample_paper(sample):
    out, data, printed = sample
    assert [(f["stat"].get("problem"), f["severity"]) for f in data["findings"]] == [
        ("excluded", "medium"), ("count", "medium"), ("other_row", "high"), ("se_as_sd", "medium"), (None, "high")]
    assert data["rawMatch"]["counts"] == {"match": 14, "close": 0, "differ": 8, "missing": 2} and "template" not in data["rawMatch"]
    assert "对得上 14 个 · 不同 8 个 · 没找到对应的列 2 个" in printed and "f.rawmap.json" in printed
    template = json.loads((out.parent / "f.rawmap.json").read_text(encoding="utf-8"))
    assert [k for k, v in template["tables"][1]["rows"].items() if v is None] == ["行8 皮质醇（nmol/L）,干预后"]


def test_report_shows_both_numbers(sample, monkeypatch, tmp_path):
    out, _data, _printed = sample
    html = tmp_path / "r.html"
    run(monkeypatch, "report", "--findings", out, "--out", html, "--no-annotate")
    page = html.read_text(encoding="utf-8")
    assert "<h2>和原始数据核对<small>sleep_raw.xlsx</small></h2>" in page and "<h3>表 1 两组护士的基线资料</h3>" in page
    assert "算出来 5.94 ± 4.88（去掉 2 个最大或最小的值（21.5、24）后正好对得上）" in page
    assert "另有 1 行在原始数据里没找到对应的列" in page and "other_row" not in page and "se_as_sd" not in page
    pytest.importorskip("reportlab")
    pdf = tmp_path / "r.pdf"
    run(monkeypatch, "report", "--findings", out, "--out", pdf, "--no-annotate")
    assert pdf.read_bytes()[:4] == b"%PDF"


def test_comments_sit_on_the_cells(sample, monkeypatch, tmp_path):
    docx = pytest.importorskip("docx")
    if not hasattr(docx.document.Document, "comments"):
        pytest.skip("python-docx without comments")
    out, _data, _printed = sample
    run(monkeypatch, "report", "--findings", out, "--out", tmp_path / "r.html", "--input", os.path.join(SAMPLE, "sleep.docx"))
    with zipfile.ZipFile(tmp_path / "sleep.geng-comments.docx") as z:
        xml = z.read("word/document.xml").decode("utf-8")
    marked = [re.sub("<[^>]+>", "", x) for x in re.findall(r'<w:commentRangeStart w:id="\d+"/>(.*?)<w:commentRangeEnd', xml, re.S)]
    assert sorted(marked) == sorted(["5.14 ± 3.23", "38 (90.5)", "9.69 ± 2.64", "102.7 ± 2.8", "0.021"])


def test_recheck_without_the_raw_data_does_not_call_them_solved(sample, monkeypatch, tmp_path):
    out, _data, _printed = sample
    new = tmp_path / "new.json"
    run(monkeypatch, "data", "--input", os.path.join(SAMPLE, "sleep.docx"), "--out", new, "--previous", out)
    again = json.loads(new.read_text(encoding="utf-8"))
    assert json.dumps(again, ensure_ascii=False).count("本次没有给原始数据") == 5 and "rawMatch" not in again
    with pytest.raises(SystemExit, match="--data-file"):
        run(monkeypatch, "data", "--input", os.path.join(SAMPLE, "sleep.docx"), "--out", new, "--data-map", out)


def test_every_new_type_has_a_name_and_a_group():
    for kind in ("raw_value_mismatch", "raw_count_mismatch", "raw_n_mismatch", "raw_p_mismatch", "raw_table_mismatch"):
        assert kind in g.TYPE_LABELS and any(kind in group[3] for group in g.CHECK_GROUPS)
    assert set(m.PROBLEM_TEXT) <= set(m.PROBLEM_NAMES)


# ---------------------------------------------------------------------------
# checks of the raw file itself
# ---------------------------------------------------------------------------


def lab_rows(n=90, seed=5):
    rng = random.Random(seed)
    rows = [["编号", "组", "身高", "体重", "ALT", "TG", "Hb"]]
    for i in range(n):
        rows.append([f"P{i + 1:03d}", "AB"[i % 2], f"{rng.gauss(168, 8):.1f}", f"{rng.gauss(66, 10):.1f}", f"{rng.lognormvariate(3.3, .4):.1f}",
                     f"{rng.lognormvariate(.4, .4):.2f}", f"{rng.gauss(138, 13):.0f}"])
    return rows


def raw_signals(tmp_path, rows):
    return raw.run_raw_data_checks(write_csv(tmp_path / "x.csv", rows), g.RAW_DATA_HELPERS)[0]


def serious(findings):
    return [f for f in findings if f["severity"] != "info"]


def test_ordinary_lab_values_give_no_signal(tmp_path):
    for seed in range(8):
        assert serious(raw_signals(tmp_path, lab_rows(seed=seed))) == [], "Benford used to report nearly every file"


def test_rounding_steps_of_two_and_averages_are_explained(tmp_path):
    rng = random.Random(2)
    rounded, even, thirds = [], [], []
    for _ in range(400):
        value = rng.randint(3000, 9000)
        rounded.append(str(value // 10 * 10 if rng.random() < .3 else value))
        even.append(str(2 * rng.randint(450, 1050)))
        thirds.append(f"{rng.randint(300, 1200) / 3:.1f}")
    for name, column in (("取整", rounded), ("步长2", even), ("均分", thirds)):
        findings = raw_signals(tmp_path, [["编号", name]] + [[f"a{i}", v] for i, v in enumerate(column)])
        assert [f["severity"] for f in findings if f["type"] == "terminal_digit_uniformity"] == ["info"], name
    fives = [[f"a{i}", f"{rng.randint(300, 900)}.5"] for i in range(240)]
    assert [f["severity"] for f in raw_signals(tmp_path, [["编号", "强度"]] + fives)] == ["high"]


def test_a_copied_run_a_copied_line_and_a_line_entered_twice(tmp_path):
    rows = lab_rows()
    for k in range(5):
        rows[60 + k][4] = rows[11 + k][4]
    (finding,) = serious(raw_signals(tmp_path, rows))
    assert finding["type"] == "duplicate_data_block" and finding["severity"] == "high" and finding["stat"]["length"] == 5
    rows = lab_rows()
    rows[70][2:] = rows[13][2:]
    (finding,) = serious(raw_signals(tmp_path, rows))
    assert finding["type"] == "duplicate_row" and finding["severity"] == "high" and "第 14、71 行" in finding["location"]
    rows[70] = list(rows[13])
    (finding,) = serious(raw_signals(tmp_path, rows))
    assert finding["severity"] == "medium" and "录入了两次" in finding["explanation"]


def test_a_baseline_repeated_for_the_second_visit_is_no_signal(tmp_path):
    rng = random.Random(9)
    base = [(f"{rng.gauss(66, 10):.1f}", f"{rng.gauss(168, 8):.1f}") for _ in range(30)]
    rows = [["编号", "访视", "基线体重", "身高", "血压"]]
    for visit in (1, 2):
        rows += [[f"P{i}", f"V{visit}", w, h, f"{rng.gauss(130, 12):.1f}"] for i, (w, h) in enumerate(base)]
    assert [f for f in raw_signals(tmp_path, rows) if f["severity"] in ("high", "medium")] == []


def test_a_sheet_full_of_repeats_is_a_layout_not_fifty_problems(tmp_path):
    rows = lab_rows(200)
    for k in range(9):
        rows[120 + 7 * k][2:] = rows[10 + 5 * k][2:]
    findings = [f for f in raw_signals(tmp_path, rows) if f["type"] == "duplicate_row"]
    assert len(findings) == 5 and {f["severity"] for f in findings} == {"medium"} and findings[0]["stat"]["inSheet"] == 9


def test_the_version_is_the_newest_one_in_the_changelog():
    with open(os.path.join(os.path.dirname(__file__), "..", "CHANGELOG.md"), encoding="utf-8") as fh:
        assert re.search(r"^## (\S+)", fh.read(), re.M).group(1) == g.TOOL_VERSION
