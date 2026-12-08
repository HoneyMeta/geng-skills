# -*- coding: utf-8 -*-
"""v1.5 table arithmetic: count/percent, totals, averages, subgroup sums, sample-size ledger."""
import os
import random
import sys
from decimal import ROUND_HALF_UP, Decimal

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import table_math_check as tm  # noqa: E402


def table(rows, caption="", index=0, name=None):
    return {"index": index, "name": name, "caption": caption, "notes": "", "rows": [[{"text": c} for c in r] for r in rows]}


def _r(x, d):
    return str(Decimal(repr(x)).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP))


def test_count_percent_planted_and_clean():
    rows = [["项目", "观察组(n=45)", "对照组(n=45)", "χ2值", "P值"],
            ["男性[例(%)]", "26(57.8)", "24(53.3)", "0.180", "0.671"],
            ["有效[例(%)]", "42(93.3)", "34(72.6)", "5.414", "0.020"]]
    found = tm.check_count_percent(table(rows, "表1 两组一般资料比较"), "p.docx")
    assert len(found) == 1 and found[0]["severity"] == "medium"
    cell = found[0]["stat"]["cells"][0]
    assert cell["cell"] == "34(72.6)" and cell["recomputed"] == 75.56 and cell["impliedN"] == []  # no n gives 72.6%
    assert found[0]["stat"]["mismatched"] == 1
    rows[2][2] = "34(75.6)"
    assert tm.check_count_percent(table(rows), "p.docx") == []


def test_count_percent_three_cells_is_high_and_explicit_denominator():
    rows = [["指标 n(%)", "A组(n=40)", "B组(n=40)"],
            ["x", "10(30.0)", "12(30.0)"], ["y", "11(30.0)", "13(32.5)"], ["z", "5 (12.5%)", "6/40 (20.0%)"]]
    found = tm.check_count_percent(table(rows), "p.docx")
    assert found and found[0]["severity"] == "high" and found[0]["stat"]["mismatched"] == 3  # 10/40, 11/40, 6/40


def test_mean_sd_in_parentheses_is_not_a_percentage():
    rows = [["变量", "A组(n=40)", "B组(n=40)"], ["年龄(岁)", "45 (12)", "47 (11)"], ["体重(kg)", "61 (9)", "63 (10)"]]
    assert tm.check_count_percent(table(rows), "p.docx") == []


def test_random_count_tables_with_correct_percentages_never_flag():
    rng = random.Random(7)
    for _ in range(300):
        n1, n2 = rng.randint(5, 400), rng.randint(5, 400)
        d = rng.choice([1, 2])
        rows = [["指标 例(%)", f"甲组(n={n1})", f"乙组(n={n2})"]]
        for k in range(4):
            a, b = rng.randint(1, n1), rng.randint(1, n2)
            rows.append([f"v{k}", f"{a}({_r(a / n1 * 100, d)})", f"{b} ({_r(b / n2 * 100, d)}%)"])
        assert tm.check_count_percent(table(rows), "p.docx") == [], rows


def test_totals_rows_columns_and_composition_percentages():
    planted = [["类型", "例数", "构成比(%)"], ["恶心", "12", "30.0"], ["头晕", "9", "22.5"], ["皮疹", "17", "42.5"], ["合计", "40", "100.0"]]
    found = tm.check_totals(table(planted), "p.docx")
    assert found and {c["col"] for c in found[0]["stat"]["cells"]} == {2, 3}
    clean = [["类型", "例数", "构成比(%)"], ["恶心", "12", "33.3"], ["头晕", "12", "33.3"], ["皮疹", "12", "33.3"], ["合计", "36", "100.0"]]
    assert tm.check_totals(table(clean), "p.docx") == []
    columns = [["地区", "男", "女", "合计"], ["甲", "10", "12", "22"], ["乙", "8", "9", "17"]]
    assert tm.check_totals(table(columns), "p.docx") == []
    columns[2][3] = "18"
    assert tm.check_totals(table(columns), "p.docx")[0]["stat"]["cells"][0]["direction"] == "column"


def test_totals_accept_subtotals_and_skip_rates_and_mean_sd():
    sub = [["类别", "人数"], ["A1", "3"], ["A2", "4"], ["小计", "7"], ["B1", "5"], ["B2", "6"], ["小计", "11"], ["合计", "18"]]
    assert tm.check_totals(table(sub), "p.docx") == []
    rates = [["组别", "例数", "有效率(%)"], ["甲", "40", "80.0"], ["乙", "40", "70.0"], ["合计", "80", "75.0"]]
    assert tm.check_totals(table(rates), "p.docx") == []
    mean_sd = [["组别", "年龄"], ["甲", "45.2±3.1"], ["乙", "47.0±2.9"], ["合计", "46.1±3.0"]]
    assert tm.check_totals(table(mean_sd), "p.docx") == []
    # multiple choice: "合计" is the number of respondents, so counts and shares add up to more
    respondents = [["选项（多选）", "人数", "占比(%)"], ["A", "30", "60.0"], ["B", "25", "50.0"], ["合计", "50", "100.0"]]
    assert tm.check_totals(table(respondents), "p.docx") == []
    assert tm.check_totals(table(respondents[:1] + respondents[1:], caption="Table 3 Reasons (multiple responses allowed)"), "p.docx") == []


def test_averages_row_and_column():
    rows = [["Method", "D1", "D2", "D3", "Avg"], ["A", "80.0", "70.0", "60.0", "70.0"], ["B", "81.0", "72.0", "63.0", "75.0"]]
    found = tm.check_averages(table(rows), "p.tex")
    assert found and found[0]["stat"]["cells"][0]["row"] == 3
    rows[2][4] = "72.0"
    assert tm.check_averages(table(rows), "p.tex") == []
    weighted = [["Method", "D1", "D2", "D3", "Avg"], ["A", "80.0", "70.0", "60.0", "75.0"]]
    assert tm.check_averages(table(weighted, caption="Weighted average over datasets"), "p.tex") == []
    descriptive = [["Variable", "Mean", "SD", "Min", "Max"], ["Age", "45.2", "3.1", "30", "60"], ["BMI", "23.1", "2.0", "18", "30"]]
    assert tm.check_averages(table(descriptive), "p.docx") == []
    by_row = [["Run", "Acc"], ["1", "90.1"], ["2", "90.3"], ["3", "90.2"], ["平均", "91.0"]]
    assert tm.check_averages(table(by_row), "p.docx")[0]["stat"]["cells"][0]["direction"] == "row"


def test_subgroup_sums():
    bad = ["方法 选取2023年1月至2024年6月收治的患者120例，随机分为观察组和对照组，每组各45例。",
           "共纳入患者120例，其中男58例、女60例。",
           "A total of 120 patients (58 men and 60 women) were enrolled.",
           "共纳入120例，分为试验组60例、对照组58例。",
           "We enrolled 100 participants, randomized into two groups (n = 45 each)."]
    for sentence in bad:
        assert tm.check_subgroup_sums(sentence, "p.docx"), sentence
    good = ["共纳入患者120例，其中男60例、女60例。",
            "共纳入患者120例，剔除5例，其中男58例、女57例。",
            "共纳入120例，分为A组40例、B组40例、C组40例。",
            "We enrolled 90 participants, randomized into two groups (n = 45 each).",
            "选取患者90例，随机分为观察组和对照组，每组各45例。"]
    for sentence in good:
        assert tm.check_subgroup_sums(sentence, "p.docx") == [], sentence


def test_sample_size_ledger():
    text = "共纳入患者120例，其中观察组60例。随访期间脱落4例。"
    tables = [table([["指标", "观察组(n=58)", "对照组(n=58)"], ["x", "1", "2"]], name="表1")]
    ledger = tm.sample_size_ledger(text, tables)
    roles = {(item["n"], item["role"]) for item in ledger}
    assert {(120, "total"), (60, "group"), (4, "excluded"), (58, "group")} <= roles
    assert any(item["section"] == "表1" for item in ledger)
