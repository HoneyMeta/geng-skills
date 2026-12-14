# -*- coding: utf-8 -*-
"""v1.7: digit tests on tables only, duplicates that are the same method or a count column, interval brackets,
t / χ² without degrees of freedom, 一般资料 table layouts, regression and ANOVA tables."""
import html
import json
import os
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import geng_check as g  # noqa: E402
import model_table_check as mt  # noqa: E402
import refs_check as rc  # noqa: E402
import stats_check as st  # noqa: E402

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "geng_check.py")


def table(rows, caption="", notes="", index=0):
    return {"index": index, "name": None, "caption": caption, "notes": notes, "rows": [[{"text": c} for c in r] for r in rows]}


def kinds(findings):
    return [(f["type"], f["severity"]) for f in findings]


def forensics(tables, text=""):
    return [f for f in g.run_data_forensics(text, tables, "p.docx")["findings"]]


# --------------------------------------------------------------------------- digit tests


THESIS_PROSE = ("第 3 章 实验与分析。3.1 数据集。本文使用 2019 年发布的 DeepShip 数据集，共 47 小时 4 分钟录音，"
                "采样率 32000 Hz，帧长 25 ms，帧移 10 ms。3.2 参数设置。学习率 0.001，批大小 64，训练 100 轮，"
                "权重衰减 0.0005。3.3 结果。所提方法准确率 99.25%，F1 为 99.15%，参数量 0.45 M，FLOPs 0.55 G，"
                "比 CAM++ 高 1.65 个百分点，比 ECAPA-TDNN 高 2.75 个百分点，推理时间 3.5 ms，比 ResNet-18 快 2.5 倍。"
                "在 5 dB、0 dB、-5 dB、-10 dB、-15 dB 信噪比下分别为 98.45%、97.35%、95.15%、91.25%、85.65%。") * 3


def test_prose_numbers_never_enter_digit_tests():
    found = forensics([], THESIS_PROSE)
    assert not [f for f in found if f["type"] in ("terminal_digit_uniformity", "benford_first_digit")]


def test_table_where_half_the_values_end_in_the_same_digit_is_high():
    rows = [["组别", "指标A", "指标B", "指标C"]] + [["组%d" % i, "%d.%d5" % (10 + i, i), "%d.%d5" % (20 + i, i), "%d.%d5" % (30 + i, i)]
                                              for i in range(1, 7)]
    found = [f for f in forensics([rows]) if f["type"] == "terminal_digit_uniformity"]
    assert kinds(found) == [("terminal_digit_uniformity", "high")]
    assert found[0]["location"] == "p.docx#表1" and found[0]["stat"]["scope"] == "table"
    assert found[0]["stat"]["dominantDigit"] == "5"


def test_trailing_zeros_are_info_and_sd_percent_parts_do_not_count():
    zeros = [["组别", "A", "B", "C"]] + [["g%d" % i, "%d.%d0" % (10 + i, i), "%d.%d0" % (20 + i, i), "%d.%d0" % (30 + i, i)]
                                        for i in range(1, 7)]
    found = [f for f in forensics([zeros]) if f["type"] == "terminal_digit_uniformity"]
    assert kinds(found) == [("terminal_digit_uniformity", "info")]
    # the SDs and the percentages all end in 5, the means and counts do not
    sd = [["指标", "观察组", "对照组"]] + [["x%d" % i, "%d.%d±1.%d5" % (40 + i, i, i), "%d (5%d.%d5)" % (20 + i, i, i)] for i in range(1, 9)]
    assert not [f for f in forensics([sd]) if f["type"] == "terminal_digit_uniformity"]


def test_benford_runs_per_column_only():
    rows = [["编号", "值"]] + [["s%d" % i, str(9 * 10 ** (i % 4) + i % 7)] for i in range(60)]
    found = [f for f in forensics([rows]) if f["type"] == "benford_first_digit"]
    assert found and all("列" in f["location"] for f in found)


# --------------------------------------------------------------------------- duplicates

MAIN = [["Method", "Accuracy (%)", "F1 (%)", "FLOPs (G)"], ["ResNet-18 [12]", "94.12", "93.87", "1.82"],
        ["CAM++ [14]", "97.58", "97.57", "0.50"], ["Ours", "99.23", "99.23", "0.55"]]
ABL = [["Variant", "Accuracy (%)", "F1 (%)", "FLOPs (G)"], ["CQT + CAM (CAM++)", "97.58", "97.57", "0.50"],
       ["CQT + DCAM", "98.34", "98.33", "0.52"], ["BSCQT + DCAM (Ours)", "99.23", "99.23", "0.55"]]


def per_class(prec):
    return [["Class", "Precision (%)", "F1", "Support"]] + [[c, p, f, s] for c, p, f, s in zip(
        ["Cargo", "Passenger", "Tanker", "Tug"], prec, ["0.9906", "0.9923", "0.9925", "0.9937"], ["3828", "4606", "4407", "4041"])]


def test_same_method_in_main_and_ablation_tables_and_support_column_are_info():
    found = forensics([MAIN, ABL, per_class(["99.16", "99.45", "99.18", "99.09"]),
                       [r[:2] + [str(round(float(r[2]) - 0.03, 4)) if i else r[2]] + r[3:] for i, r in
                        enumerate(per_class(["95.19", "98.01", "97.66", "97.18"]))]])
    dups = [f for f in found if f["type"] in ("duplicate_row", "duplicate_data_block")]
    assert len(dups) == 3 and {f["severity"] for f in dups} == {"info"}
    rows = [f for f in dups if f["type"] == "duplicate_row"]
    assert all(f["stat"]["sameEntity"] for f in rows)
    block = [f for f in dups if f["type"] == "duplicate_data_block"][0]
    assert block["stat"]["expected"] == "count_column" and "Support" in block["stat"]["columnHeaders"][0]
    assert not [f for f in found if f["severity"] in ("high", "medium")]


def test_different_methods_with_identical_rows_stay_high():
    a = [["Method", "Acc", "F1", "AUC"], ["ResNet-50 + A", "91.23", "90.87", "0.9312"], ["ResNet-50", "89.10", "88.75", "0.9104"]]
    b = [["Method", "Acc", "F1", "AUC"], ["ResNet-50 + B", "91.23", "90.87", "0.9312"], ["ResNet-50 + C", "90.02", "89.64", "0.9208"]]
    assert kinds([f for f in forensics([a, b]) if f["type"] == "duplicate_row"]) == [("duplicate_row", "high")]
    assert not g.same_entity("ResNet-50", "ResNet-50 + attention")
    assert g.same_entity("CAM++ [14]", "CQT + CAM (CAM++)") and g.same_entity("Ours", "BSCQT + DCAM (Ours)")
    assert g.same_entity("本文方法", "Proposed")


def test_decimal_block_under_different_tables_stays_high():
    found = forensics([per_class(["95.19", "98.01", "97.66", "97.18"]), per_class(["95.19", "98.01", "97.66", "97.18"])])
    high = [f for f in found if f["type"] == "duplicate_data_block" and f["severity"] == "high"]
    assert high and "95.19" in high[0]["stat"]["block"]


# --------------------------------------------------------------------------- interval brackets


def test_interval_brackets_are_not_citations():
    body = "将权重限制在[0, 6] 之间，学习率取值范围为[1, 100]，阈值 ∈ [2, 9]，相关研究见文献[1]和[2]。"
    entries = ["[1] 张三. 水声目标识别[J]. 声学学报, 2020, 45(1): 1-10.", "[2] 李四. 深度学习[J]. 电子学报, 2021, 49(2): 2-9."]
    assert rc.check_numeric_citations(body, entries, "p.docx") == []
    beyond = rc.check_numeric_citations(body + "另见[5]。", entries, "p.docx")
    assert kinds(beyond) == [("citation_without_reference", "medium")] and beyond[0]["stat"]["citedNumbers"] == [5]


# --------------------------------------------------------------------------- t / χ² without df


def test_tests_without_df_use_bounds_over_every_df():
    def run(text):
        return kinds(st.check_tests_without_df(text, "p.docx", g.chi_square_pvalue))

    assert run("差异有统计学意义（t=1.52，P<0.05）。") == [("reported_p_inconsistent", "high")]
    assert run("差异有统计学意义（χ2=3.21，P=0.03）。") == [("reported_p_inconsistent", "high")]
    assert run("差异有统计学意义（χ2=3.80，P<0.05）。") == [("reported_p_inconsistent", "high")]
    assert run("差异有统计学意义（t=1.85，P=0.03）。") == [("reported_p_inconsistent", "low")]
    assert run("差异无统计学意义（t=3.9，P=0.30）。") == [("reported_p_inconsistent", "medium")]
    for ok in ("两组比较差异有统计学意义（t=3.462，P=0.001）。", "差异有统计学意义（χ2=3.84，P=0.05）。",
               "差异有统计学意义（t=1.96，P=0.05）。", "差异有统计学意义（χ²＝4.865，P＝0.027）。"):
        assert run(ok) == [], ok
    for not_a_test in ("当 t=2.5，P=0.3 MPa 时压力稳定。", "取 t=10, P=0.5 进行仿真。", "t(28) = 2.20, p = .036",
                       "t = 2.20, df = 28, P = 0.36"):
        assert st.extract_tests_without_df(not_a_test) == [], not_a_test
    found = st.check_tests_without_df("差异有统计学意义（t=1.52，P<0.05）。", "p.docx", g.chi_square_pvalue)[0]
    assert found["stat"]["dfUnknown"] and found["stat"]["pBounds"][0] > 0.05


def test_table_t_and_p_columns_without_group_sizes():
    rows = [["指标", "治疗前", "治疗后", "t值", "P值"], ["收缩压", "150.2±12.1", "138.5±11.4", "1.20", "<0.05"],
            ["舒张压", "95.4±8.2", "86.1±7.9", "3.50", "<0.01"]]
    found, checked = st.check_table_tests_without_df([table(rows, caption="表3 治疗前后血压比较")], "p.docx", g.chi_square_pvalue)
    assert checked == 2 and kinds(found) == [("reported_p_inconsistent", "high")]
    assert "行2" in found[0]["location"] and found[0]["stat"]["dfUnknown"]
    # a time column and a pressure column are not a test
    other = [["工况", "t", "P"], ["A", "1.20", "0.50"], ["B", "3.50", "0.80"]]
    assert st.check_table_tests_without_df([table(other, caption="表4 工况参数")], "p.docx", g.chi_square_pvalue) == ([], 0)


# --------------------------------------------------------------------------- 一般资料 layouts


def general_rows(label, sex=("24/21", "26/19"), chi="0.180", t="0.291"):
    return [["组别", "例数", "性别（男/女）", "年龄（岁，x±s）"], ["观察组", "45", sex[0], "56.3±8.4"], ["对照组", "45", sex[1], "55.8±7.9"],
            [label, "", chi, t], ["P值", "", "0.671", "0.772"]]


def test_combined_statistic_row_labels_and_ratio_cells():
    for label in ("t/χ2值", "χ2/t", "t/χ²", "统计值", "检验值"):
        honest = st.check_summary_tables([table(general_rows(label))], "p.docx", g.chi_square_pvalue)
        assert honest == [], label
        bad = st.check_summary_tables([table(general_rows(label, chi="6.250", t="2.891"))], "p.docx", g.chi_square_pvalue)
        assert {("reported_chi2_inconsistent", "high"), ("reported_t_inconsistent", "high")} <= set(kinds(bad)), label
    # 120/80 is a blood pressure, not counts that add up to the group size
    bp = general_rows("t/χ2值", sex=("120/80", "118/79"), chi="6.250")
    assert [f for f in st.check_summary_tables([table(bp)], "p.docx", g.chi_square_pvalue) if f["type"] == "reported_chi2_inconsistent"] == []


def block_rows(sex_chi="0.301", edu_chi="0.503", edu_p="0.778", smoke_chi="0.600"):
    return [["项目", "观察组（n=60）", "对照组（n=60）", "t/χ2值", "P值"],
            ["年龄（岁，x±s）", "45.2±10.3", "46.1±9.8", "0.490", "0.625"],
            ["性别[例（%）]", "", "", sex_chi, "0.583"], ["男", "33（55.00）", "30（50.00）", "", ""], ["女", "27（45.00）", "30（50.00）", "", ""],
            ["文化程度[例（%）]", "", "", edu_chi, edu_p], ["初中及以下", "12（20.00）", "15（25.00）", "", ""],
            ["高中", "28（46.67）", "25（41.67）", "", ""], ["大专及以上", "20（33.33）", "20（33.33）", "", ""],
            ["吸烟史（有/无）", "18/42", "22/38", smoke_chi, "0.439"]]


def test_category_blocks_use_k_minus_one_df():
    assert st.check_summary_tables([table(block_rows())], "p.docx", g.chi_square_pvalue) == []
    bad = st.check_summary_tables([table(block_rows("2.950", "9.210", "0.010", "3.600"))], "p.docx", g.chi_square_pvalue)
    by_row = {f["location"].split(" ")[1]: f for f in bad}
    assert by_row["行3"]["severity"] == "medium" and by_row["行3"]["stat"]["categories"] == 2
    assert by_row["行6"]["severity"] == "high" and by_row["行6"]["stat"]["df"] == 2
    assert by_row["行10"]["type"] == "reported_chi2_inconsistent"
    # first category carries the statistic
    first = [["项目", "观察组（n=60）", "对照组（n=60）", "χ2值", "P值"], ["初中及以下", "12（20.00）", "15（25.00）", "9.210", "0.010"],
             ["高中", "28（46.67）", "25（41.67）", "", ""], ["大专及以上", "20（33.33）", "20（33.33）", "", ""]]
    assert kinds(st.check_summary_tables([table(first)], "p.docx", g.chi_square_pvalue)) == [("reported_chi2_inconsistent", "high")]


# --------------------------------------------------------------------------- regression and ANOVA tables

LOGIT = [["变量", "β", "SE", "Wald χ2", "P值", "OR", "95%CI"],
         ["年龄", "0.042", "0.018", "5.444", "0.020", "1.043", "1.007~1.080"],
         ["病程", "0.156", "0.061", "6.540", "0.011", "1.169", "1.037~1.317"],
         ["BMI", "0.118", "0.052", "5.149", "0.023", "1.125", "1.016~1.246"],
         ["强化健康教育", "-0.912", "0.384", "5.641", "0.018", "0.402", "0.189~0.853"]]
ANOVA = [["变异来源", "SS", "df", "MS", "F值", "P值"], ["组间", "30.000", "2", "15.000", "11.447", "<0.001"],
         ["组内", "114.000", "87", "1.310", "", ""], ["总计", "144.000", "89", "", "", ""]]


def test_regression_rows_recomputed_from_b_and_se():
    found, checked = mt.check_model_tables([table(LOGIT)], "p.docx", g.chi_square_pvalue)
    assert checked == 1 and found == []
    bad = [r[:] for r in LOGIT]
    bad[3][3], bad[3][4] = "9.874", "0.002"
    bad[2][5] = "1.469"
    found, _ = mt.check_model_tables([table(bad)], "p.docx", g.chi_square_pvalue)
    assert kinds(found) == [("regression_row_inconsistent", "medium")] * 2
    assert [i["cell"] for i in found[1]["stat"]["issues"]] == ["Wald", "P"]
    flip = [r[:] for r in LOGIT]
    flip[1][1] = "0.012"  # B/SE = 0.67: not significant, but the row says Wald 5.444, P 0.020
    found, _ = mt.check_model_tables([table(flip)], "p.docx", g.chi_square_pvalue)
    assert kinds(found) == [("regression_row_inconsistent", "high")] and found[0]["stat"]["significanceFlip"]


def test_linear_table_uses_b_not_standardised_beta():
    rows = [["变量", "B", "SE", "β", "t", "P"], ["年龄", "0.250", "0.050", "0.410", "5.000", "<0.001"],
            ["收入", "1.200", "0.400", "0.180", "3.000", "0.003"]]
    assert mt.check_model_tables([table(rows)], "p.docx", g.chi_square_pvalue) == ([], 1)
    beta_only = [["变量", "β", "SE", "t", "P"], ["年龄", "0.410", "0.050", "5.000", "<0.001"]]
    assert mt.check_model_tables([table(beta_only)], "p.docx", g.chi_square_pvalue) == ([], 0)


def test_anova_table_ms_f_and_totals():
    assert mt.check_model_tables([table(ANOVA)], "p.docx", g.chi_square_pvalue) == ([], 1)
    bad = [r[:] for r in ANOVA]
    bad[1][4] = "7.250"
    found, _ = mt.check_model_tables([table(bad)], "p.docx", g.chi_square_pvalue)
    assert kinds(found) == [("anova_table_inconsistent", "medium")]
    assert found[0]["stat"]["issues"][0] == {"row": "组间", "cell": "F", "reported": 7.25, "recomputed": 11.45}
    totals = [r[:] for r in ANOVA]
    totals[3][1], totals[3][2] = "150.000", "90"
    cells = [i["cell"] for i in mt.check_model_tables([table(totals)], "p.docx", g.chi_square_pvalue)[0][0]["stat"]["issues"]]
    assert cells == ["df", "SS"]


# --------------------------------------------------------------------------- end to end

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _para(text):
    return '<w:p><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % html.escape(text, quote=False)


def _tbl(rows):
    cells = lambda row: "".join("<w:tc>%s</w:tc>" % _para(c) for c in row)  # noqa: E731
    return "<w:tbl>%s</w:tbl>" % "".join("<w:tr>%s</w:tr>" % cells(r) for r in rows)


def test_data_command_counts_no_df_tests_and_model_tables():
    body = "".join([
        _para("两组比较，差异有统计学意义（t=1.52，P<0.05）；性别构成差异无统计学意义（χ2=0.180，P=0.671）。"),
        _para("表1 多因素 Logistic 回归分析"), _tbl(LOGIT),
        _para("表2 单因素方差分析"), _tbl(ANOVA),
    ])
    doc = '<?xml version="1.0"?><w:document xmlns:w="%s"><w:body>%s</w:body></w:document>' % (W, body)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "p.docx")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", doc)
        out = os.path.join(d, "findings.json")
        run = subprocess.run([sys.executable, SCRIPT, "data", "--input", path, "--out", out, "--today", "2026-12-13"],
                             capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stderr
        assert "另有 2 处未写自由度" in run.stdout
        data = json.load(open(out, encoding="utf-8"))
        assert data["stats"]["reportedTestsNoDf"] == 2 and data["stats"]["modelTablesChecked"] == 2
        assert [(f["type"], f["severity"]) for f in data["findings"] if f["type"] == "reported_p_inconsistent"] == \
            [("reported_p_inconsistent", "high")]
        assert not [f for f in data["findings"] if f["type"] in ("terminal_digit_uniformity", "benford_first_digit")]
