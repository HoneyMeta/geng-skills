# -*- coding: utf-8 -*-
"""v1.8: repeated numbers have to be informative, thousands separators and truncated P values, row percentages and
smaller denominators, nested totals, response-surface and SPSS two-row model tables, supplementary tables."""
import json
import os
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
sys.path.insert(0, os.path.dirname(__file__))
import geng_check as g  # noqa: E402
import interval_check as iv  # noqa: E402
import model_table_check as mt  # noqa: E402
import numbering_check as nc  # noqa: E402
import stats_check as st  # noqa: E402
import table_math_check as tm  # noqa: E402
from test_v17 import SCRIPT, W, _para, _tbl, forensics, kinds, table  # noqa: E402


def column_table(values, header="值", labels="行"):
    return [["组别", header]] + [["%s%s" % (labels, "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未"[i % 18]), v] for i, v in enumerate(values)]


def duplicates(tables):
    result = g.run_data_forensics("", tables, "p.docx")
    return [f for f in result["findings"] if f["type"].startswith("duplicate_")], result["stats"]


# --------------------------------------------------------------------------- duplicates


def test_duplicate_information():
    assert g.duplicate_information(["1", "2", "0.001", "20"]) == 0
    assert g.duplicate_information(["88.2"]) == 2
    assert g.duplicate_information(["0.530"]) == 2
    assert g.duplicate_information(["46.352"]) == 3
    assert g.duplicate_information(["88.2", "88.2", "±4.11"]) == 2  # distinct values only, SDs ignored


def test_codes_and_rounded_p_values_are_counted_not_listed():
    for values in (["1", "2", "1", "2", "1"], ["0.410", "0.256", "0.001", "0.001", "0.001"]):
        found, stats = duplicates([column_table(values), column_table(values, labels="项")])
        assert found == []
        assert stats["duplicatesSkippedLowInformation"] >= 1


def test_specific_block_in_two_tables_stays_high():
    values = ["12.34", "56.78", "90.12", "34.56"]
    found, _stats = duplicates([column_table(values), column_table(values, labels="项")])
    assert kinds(found) == [("duplicate_data_block", "high")]


def test_few_digits_are_listed_as_info():
    values = ["24", "59", "19", "12"]  # four two-digit numbers: worth a look, not a signal
    found, _stats = duplicates([column_table(values), column_table(values, labels="项")])
    assert kinds(found) == [("duplicate_data_block", "info")]
    assert found[0]["stat"]["expected"] == "few_digits"


def test_long_run_of_simple_scores_is_still_reported():
    scores = ["3", "4", "2", "5", "4", "1", "3", "5", "2", "2", "4", "3", "1", "5", "4", "2", "3", "1"]
    found, _stats = duplicates([column_table(scores), column_table(scores, labels="项")])
    assert [f for f in found if f["type"] == "duplicate_data_block" and f["severity"] in ("medium", "high")]
    # the same numbers as row labels (ages, doses) in the first column of two tables are not a copied measurement
    labelled = [["特征", "值"]] + [[v, "%d.%d7" % (i + 11, i % 10)] for i, v in enumerate(scores)]
    other = [["特征", "值"]] + [[v, "%d.%d3" % (i + 41, i % 10)] for i, v in enumerate(scores)]
    found, _stats = duplicates([labelled, other])
    assert not [f for f in found if f["severity"] in ("medium", "high")]


def test_correlation_matrix_and_single_df_mean_square_are_info():
    matrix = [["变量", "甲", "乙", "丙", "丁"],
              ["甲", "1.000", "0.412", "0.387", "0.265"], ["乙", "0.412", "1.000", "0.531", "0.478"],
              ["丙", "0.387", "0.531", "1.000", "0.619"], ["丁", "0.265", "0.478", "0.619", "1.000"]]
    found, _stats = duplicates([matrix])
    assert found and {(f["severity"], f["stat"]["expected"]) for f in found} == {("info", "symmetric_matrix")}
    anova = [["Source", "Sum of Squares", "df", "Mean Square"], ["A", "12.35", "1", "12.35"], ["B", "48.17", "1", "48.17"],
             ["C", "7.934", "1", "7.934"], ["AB", "3.268", "1", "3.268"]]
    found, _stats = duplicates([anova])
    assert found and {(f["severity"], f["stat"]["expected"]) for f in found} == {("info", "ss_equals_ms")}


def test_rows_need_specific_values():
    specific = [["组别", "A", "B", "C"], ["甲", "88.2", "83.1", "71.4"], ["乙", "90.5", "84.6", "73.3"], ["丙", "88.2", "83.1", "71.4"]]
    found, _stats = duplicates([specific])
    assert [f for f in found if f["type"] == "duplicate_row" and f["severity"] in ("medium", "high")]
    weak = [["项目", "n", "%"], ["甲", "12", "30.0"], ["乙", "17", "42.5"], ["丙", "12", "30.0"]]
    assert duplicates([weak])[0] == []


def test_index_labels_do_not_enter_a_series():
    rows = [["Stage", "Group A (n = 63)", "Group B (n = 61)"], ["Stage 1", "12.35", "14.17"], ["Stage 2", "15.84", "13.92"],
            ["Stage 3", "18.46", "19.73"]]
    series = g.table_numeric_series(rows)
    assert series["columns"][0] == []
    assert [c for _v, c in series["columns"][1]] == ["12.35", "15.84", "18.46"]


def test_copied_run_in_raw_data_is_still_reported(tmp_path):
    values = ["%d.%d%d" % (30 + (i * 7) % 23, (i * 3) % 10, (i * 7 + 1) % 10) for i in range(40)]
    values[25:29] = values[4:8]
    path = tmp_path / "raw.csv"
    path.write_text("id,weight\n" + "\n".join("s%d,%s" % (i, v) for i, v in enumerate(values)), encoding="utf-8")
    out = tmp_path / "f.json"
    doc = tmp_path / "p.txt"
    doc.write_text("原始数据见附件。", encoding="utf-8")
    run = subprocess.run([sys.executable, SCRIPT, "data", "--input", str(doc), "--data-file", str(path), "--out", str(out)],
                         capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr
    found = json.loads(out.read_text(encoding="utf-8"))["findings"]
    assert [f for f in found if f["type"] == "duplicate_data_block" and f["severity"] == "high"]


# --------------------------------------------------------------------------- reported statistics


def text_findings(text):
    return st.check_reported_tests(text, "p.docx", g.chi_square_pvalue)


def test_group_n_reads_thousands_separators():
    assert st._group_n("Control (n = 11,640)") == 11640
    assert st._group_n("对照组（n=1，234，567）") == 1234567
    assert st._group_n("n=12,5") == 12
    assert st._group_n("对照组") is None


def test_large_groups_and_subgroup_rows_are_not_misread():
    t = st.t_from_summary(50.2, 10.1, 11640, 49.8, 10.3, 9870)
    t = t[0] if isinstance(t, tuple) else t
    rows = [["Variable", "Treatment (n = 11,640)", "Control (n = 9,870)", "t", "P"],
            ["Age", "50.2 ± 10.1", "49.8 ± 10.3", "%.3f" % t, "0.004"]]
    assert st.check_summary_tables([table(rows)], "p.docx", g.chi_square_pvalue) == []
    # with n = 60 the subgroup row would be recomputed as t = 2.63
    t12 = st.t_from_summary(50.2, 10.1, 12, 45.3, 10.3, 12)
    t12 = t12[0] if isinstance(t12, tuple) else t12
    t60 = st.t_from_summary(50.2, 10.1, 60, 45.3, 10.3, 60)
    t60 = t60[0] if isinstance(t60, tuple) else t60
    rows = [["指标", "观察组(n=60)", "对照组(n=60)", "t", "P"], ["年龄", "50.2±10.1", "45.3±10.3", "%.3f" % t60, "0.010"],
            ["颈椎骨折（n = 12）", "50.2±10.1", "45.3±10.3", "%.3f" % t12, "0.252"]]
    assert st.check_summary_tables([table(rows)], "p.docx", g.chi_square_pvalue) == []
    rows[2][0] = "颈椎骨折"
    assert st.check_summary_tables([table(rows)], "p.docx", g.chi_square_pvalue)


def test_truncated_p_and_smallest_printed_p():
    assert text_findings("The groups differed, F(1, 60) = 4.12, P = 0.04.") == []  # 0.0468 cut to two decimals
    assert text_findings("The groups differed, F(1, 60) = 15.8, P = 0.001.") == []  # 0.0002 printed as the floor
    found = text_findings("The groups differed, F(1, 60) = 1.68, P = 0.03.")  # 0.20
    assert kinds(found) == [("reported_p_inconsistent", "high")]


def test_small_gap_is_low_unless_it_crosses_alpha():
    assert st.small_p_gap(0.0301, 0.0305, "=", 0.028)
    assert st.small_p_gap(0.0001, 0.0002, "=", 0.004)
    assert not st.small_p_gap(0.052, 0.055, "=", 0.049)  # significant as reported, not as recomputed
    assert not st.small_p_gap(0.045, 0.047, "=", 0.052)
    assert not st.small_p_gap(0.0001, 0.0002, "<", 0.00005)
    found = text_findings("The groups differed, t(60) = 2.22, P = 0.028.")  # 0.0302
    assert kinds(found) == [("reported_p_inconsistent", "low")] and found[0]["stat"]["smallGap"] is True


def test_a_p_cell_that_crosses_alpha_is_still_listed_in_model_tables():
    rows = [["变量", "B", "SE", "Wald", "P"], ["年龄", "0.250", "0.130", "3.698", "0.048"]]  # P = 0.0545
    found, read = mt.check_model_tables([table(rows)], "p.docx", g.chi_square_pvalue)
    assert read == 1 and kinds(found) and "P" in [i["cell"] for i in found[0]["stat"]["issues"]]


def test_p_followed_by_a_clause_or_a_unit():
    tests = st.extract_tests_without_df("The rates differed (χ2 = 35.5, p < 0.01 and the trend held).")
    assert [t["p"] for t in tests] == [0.01]
    assert st.extract_tests_without_df("在 t = 3.0，p = 0.03 MPa 的条件下比较") == []


def test_chi2_within_five_percent_is_low():
    def found(chi2):
        rows = [["项目", "观察组(n=45)", "对照组(n=45)", "χ2值", "P值"], ["有效", "40(88.9)", "34(75.6)", chi2, "0.05"]]
        return [f for f in st.check_summary_tables([table(rows)], "p.docx", g.chi_square_pvalue)
                if f["type"] == "reported_chi2_inconsistent"]
    pearson = st.chi2_2x2(40, 5, 34, 11)
    assert found("%.3f" % pearson) == []
    near = found("%.3f" % (pearson * 0.97))
    assert kinds(near) == [("reported_chi2_inconsistent", "low")] and near[0]["stat"]["smallGap"] is True
    far = found("%.3f" % (pearson * 1.2))
    assert kinds(far) == [("reported_chi2_inconsistent", "medium")] and "smallGap" not in far[0]["stat"]


def test_ratio_measure_must_be_a_word_of_its_own():
    rows = [["Factor", "Estimate (95% CI)"], ["Smoking", "0.08 (0.00-0.17)"], ["Drinking", "-0.05 (-0.14-0.04)"]]
    assert iv.check_table_intervals([table(rows, "Table 2 Predictors present or absent at baseline")], "p.docx") == []
    rows = [["Factor", "OR (95% CI)"], ["Smoking", "1.22 (1.94-3.39)"]]
    found = iv.check_table_intervals([table(rows, "Table 2 Risk factors")], "p.docx")
    assert [f["type"] for f in found] == ["ci_bounds_invalid"]


# --------------------------------------------------------------------------- n (%), totals, terminal digits


def percent(rows, caption="表1 一般资料 n(%)"):
    return tm.check_count_percent(table(rows, caption), "p.docx")


def test_row_percentages_and_ratios_are_not_errors():
    rows = [["项目 n(%)", "有效(n=60)", "无效(n=40)"], ["男", "30(75.0)", "10(25.0)"], ["女", "20(50.0)", "20(50.0)"],
            ["吸烟", "10(62.5)", "6(37.5)"]]
    assert percent(rows) == []
    assert percent([["项目", "A组(n=79)", "B组(n=79)"], ["男/女", "42/37 (1.14)", "40/39 (1.03)"]]) == []


def test_wrong_percentages_and_explicit_denominators():
    rows = [["项目 n(%)", "A组(n=47)", "B组(n=47)"], ["x", "24/47 (57.1)", "20(42.6)"], ["y", "20(42.6)", "24(51.1)"]]
    found = percent(rows)
    assert kinds(found) == [("count_percent_mismatch", "medium")]  # 24/47 is stated: no other denominator explains it
    assert found[0]["stat"]["unexplained"] == 1 and found[0]["stat"]["cells"][0]["explicitDenominator"] is True


def test_smaller_denominators():
    def one(n, cell):
        found = percent([["项目 n(%)", "A组(n=%d)" % n], ["x", cell], ["y", "%d(50.0)" % (n // 2)]])
        assert len(found) == 1
        return found[0]["severity"], found[0]["stat"]["unexplained"], found[0]["stat"]["smallerDenominatorFits"]
    assert one(60, "20(35.1)") == ("low", 0, 1)     # 20/57: three missing values
    assert one(80, "2(33.33)") == ("low", 0, 1)     # 2/6: hardly a coincidence, a subgroup
    assert one(600, "60(15.2)") == ("medium", 1, 0)  # 60/395 fits, but at this size some denominator always does
    shared = percent([["项目 n(%)", "A组(n=600)", "B组(n=600)"], ["x", "60(15.2)", "300(50.0)"], ["y", "120(30.4)", "300(50.0)"],
                      ["z", "90(22.8)", "300(50.0)"]])
    assert kinds(shared) == [("count_percent_mismatch", "low")]  # one denominator (395) for the whole column
    assert not [k for k in shared[0]["stat"]["cells"][0] if k.startswith("_")]


def totals(rows):
    return [f for f in tm.check_totals(table(rows), "p.docx")]


def test_totals_of_anova_tables_and_nested_subtotals():
    anova = [["Source", "Sum of Squares", "df", "Mean Square", "F"], ["Model", "90.00", "3", "30.00", "12.00"],
             ["A", "50.00", "1", "50.00", "20.00"], ["B", "40.00", "2", "20.00", "8.00"], ["Residual", "40.00", "16", "2.50", ""],
             ["Total", "130.00", "19", "", ""]]
    assert totals(anova) == []
    nested = [["科室", "例数"], ["内科", "30"], ["心内", "18"], ["呼吸", "12"], ["外科", "20"], ["骨科", "15"], ["普外", "5"], ["合计", "50"]]
    assert totals(nested) == []
    wrong = [["科室", "例数"], ["内科", "30"], ["外科", "25"], ["儿科", "16"], ["合计", "81"]]
    assert kinds(totals(wrong)) == [("table_total_mismatch", "medium")]


def digits(values):
    return g.check_terminal_digits([(float(v), v) for v in values], "p.docx#表1列2", min_n=30)


def test_terminal_digit_grids_and_narrow_ranges():
    grid = digits(["%d.%d" % (10 + i, 5 * (i % 2)) for i in range(40)])
    assert grid["severity"] == "info" and grid["stat"]["coarseGrid"] is True
    fives = digits(["%d.%d5" % (10 + i, i % 10) for i in range(40)])
    assert fives["severity"] == "high" and fives["stat"]["coarseGrid"] is False
    assert digits(["0.%d" % (970 + i % 29) for i in range(60)]) is None


# --------------------------------------------------------------------------- model tables

RSM = [["Source", "Sum of Squares", "df", "Mean Square", "F-Value", "p-Value"],
       ["Model", "98.00", "4", "24.50", "24.50", "<0.0001"], ["A", "40.00", "1", "40.00", "40.00", "<0.0001"],
       ["B", "30.00", "1", "30.00", "30.00", "0.0001"], ["AB", "8.00", "1", "8.00", "8.00", "0.0152"],
       ["A²", "20.00", "1", "20.00", "20.00", "0.0008"], ["Residual", "12.00", "12", "1.00", "", ""],
       ["Lack of Fit", "9.00", "8", "1.125", "1.50", "0.3690"], ["Pure Error", "3.00", "4", "0.75", "", ""],
       ["Cor Total", "110.00", "16", "", "", ""]]


def model(rows):
    return mt.check_model_tables([table(rows)], "p.docx", g.chi_square_pvalue)


def test_response_surface_anova():
    assert model(RSM) == ([], 1)
    hyphens = [r[:] for r in RSM]
    hyphens[7][0] = "Lack-of-Fit"
    assert model(hyphens) == ([], 1)
    bad = [r[:] for r in RSM]
    bad[3][4] = "20.00"
    found, _read = model(bad)
    assert kinds(found) == [("anova_table_inconsistent", "medium")]
    assert {"row": "B", "cell": "F", "reported": 20.0, "recomputed": 30.0} in found[0]["stat"]["issues"]
    total = [r[:] for r in RSM]
    total[9][2] = "18"
    assert [i["cell"] for i in model(total)[0][0]["stat"]["issues"]] == ["df"]


def test_wider_regression_headers_and_spss_two_row_header():
    rows = [["Variable", "B", "Standard error", "Wald", "P-value", "OR (95% CI)"],
            ["Age", "0.693", "0.231", "9.000", "0.003", "2.00 (1.27-3.14)"],
            ["Sex", "0.405", "0.250", "2.624", "0.105", "1.50 (0.92-2.45)"]]
    assert model(rows) == ([], 1)
    rows[1][2] = "0.331"
    assert [f["type"] for f in model(rows)[0]] == ["regression_row_inconsistent"]
    spss = [["", "Unstandardized Coefficients", "", "Standardized Coefficients", "t", "Sig."],
            ["", "B", "Std. Error", "Beta", "", ""],
            ["Age", "0.250", "0.050", "0.410", "5.000", "0.000"], ["Income", "1.200", "0.400", "0.180", "3.000", "0.003"]]
    assert model(spss) == ([], 1)
    spss[2][4] = "7.000"
    assert [f["type"] for f in model(spss)[0]] == ["regression_row_inconsistent"]


def test_section_title_under_the_header_does_not_hide_the_table():
    rows = [["变量", "B", "SE", "Wald", "P"], ["模型一", "未调整", "未调整", "未调整", "未调整"],
            ["年龄", "0.693", "0.231", "9.000", "0.003"], ["性别", "0.405", "0.250", "2.624", "0.105"]]
    assert model(rows) == ([], 1)
    anova = [["变异来源", "SS", "df", "MS", "F"], ["产量", "kg", "—", "kg", "—"], ["组间", "60.00", "2", "30.00", "12.00"],
             ["组内", "67.50", "27", "2.50", ""]]
    assert model(anova) == ([], 1)


# --------------------------------------------------------------------------- numbering


def missing(body):
    text = "\n".join(["Table 1 Baseline", "Table 2 Outcomes", "表 3 回归结果", "Tables 1 and 2 show the cohort. 见表 3。", body])
    return [f for f in nc.check_text_numbering(text, "p.docx") if f["type"] == "figure_table_ref_missing"]


def test_supplementary_tables_and_numbers_after_a_reference():
    for body in ("Details are in Supplementary Table 5.", "See Appendix Table 4.", "Extended Data Fig. 7 shows the gel.",
                 "详细数据见附表 6。", "As shown in Table 1, 76.7% of participants were women.", "In Table 2, 45 patients withdrew."):
        assert missing(body) == [], body
    assert missing("Tables 1 and 4 show the outcomes.")
    assert missing("The estimates in Tables 1 and 7 of this paper differ.")
    assert missing("结果见表 8。")


# --------------------------------------------------------------------------- end to end


def test_data_command_prints_the_number_of_unlisted_duplicates():
    codes = ["1", "2", "1", "2", "1"]
    body = "".join([_para("表1 甲组编码"), _tbl(column_table(codes)), _para("表2 乙组编码"), _tbl(column_table(codes, labels="项"))])
    doc = '<?xml version="1.0"?><w:document xmlns:w="%s"><w:body>%s</w:body></w:document>' % (W, body)
    with tempfile.TemporaryDirectory() as d:
        path, out = os.path.join(d, "p.docx"), os.path.join(d, "findings.json")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", doc)
        run = subprocess.run([sys.executable, SCRIPT, "data", "--input", path, "--out", out], capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stderr
        assert "处低信息量的重复" in run.stdout
        assert json.load(open(out, encoding="utf-8"))["stats"]["duplicatesSkippedLowInformation"] >= 1
