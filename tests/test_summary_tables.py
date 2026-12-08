# -*- coding: utf-8 -*-
"""v1.5 two-group summary tables: t (Student/Welch) and 2×2 χ² recomputed from x̄±s, n(%) and n."""
import math
import os
import random
import statistics
import sys
from decimal import ROUND_HALF_UP, Decimal

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import geng_check as g  # noqa: E402
import stats_check as sc  # noqa: E402


def table(rows, caption="", index=0):
    return {"index": index, "name": None, "caption": caption, "notes": "", "rows": [[{"text": c} for c in r] for r in rows]}


def _r(x, d):
    return str(Decimal(repr(x)).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP))


def check(rows, caption=""):
    return sc.check_summary_tables([table(rows, caption)], "p.docx", g.chi_square_pvalue)


def _p_text(p):
    return "<0.001" if p < 0.001 else _r(p, 3)


HEADER = ["项目", "观察组(n=45)", "对照组(n=45)", "t/χ2值", "P值"]


def test_planted_t_and_clean_rows():
    rows = [HEADER,
            ["年龄(岁)", "56.32±8.41", "55.87±8.96", "0.246", "0.806"],
            ["男性[例(%)]", "26(57.8)", "24(53.3)", "0.180", "0.671"],
            ["干预后评分", "3.12±0.85", "4.56±1.02", "9.276", "<0.001"],
            ["有效[例(%)]", "42(93.3)", "34(75.6)", "5.414", "0.020"],
            ["BMI(kg/m2)", "23.41±2.10", "23.56±2.31", "0.322", "0.748"]]
    found = check(rows)
    assert [f["type"] for f in found] == ["reported_t_inconsistent"]
    stat = found[0]["stat"]
    assert stat["recomputedRange"][0] < 7.28 < stat["recomputedRange"][1] and stat["significanceFlip"] is False
    assert found[0]["severity"] == "medium" and "行4" in found[0]["location"]
    rows[3][3] = "7.276"
    assert check(rows) == []


def test_wrong_chi2_and_significance_flip():
    rows = [HEADER, ["有效[例(%)]", "42(93.3)", "34(75.6)", "2.414", "0.120"]]
    found = check(rows)
    assert found[0]["type"] == "reported_chi2_inconsistent" and found[0]["severity"] == "high"
    assert found[0]["stat"]["table2x2"] == [[42, 3], [34, 11]]
    flip = [HEADER, ["评分", "3.12±0.85", "3.30±1.02", "2.450", "0.016"]]
    found = check(flip)
    assert found[0]["type"] == "reported_t_inconsistent" and found[0]["severity"] == "high" and found[0]["stat"]["significanceFlip"]


def test_p_cell_is_checked_against_the_statistic():
    rows = [HEADER, ["年龄(岁)", "56.32±8.41", "55.87±8.96", "0.246", "0.040"]]
    found = check(rows)
    assert [f["type"] for f in found] == ["reported_p_inconsistent"]


def test_standard_error_reading_is_reported_as_info():
    n = 45
    sd1, sd2 = 0.85, 1.02
    se1, se2 = sd1 / math.sqrt(n), sd2 / math.sqrt(n)
    t = abs(sc.t_from_summary(3.12, sd1, n, 3.50, sd2, n))
    rows = [HEADER, ["评分", f"3.12±{_r(se1, 3)}", f"3.50±{_r(se2, 3)}", _r(t, 3), _p_text(sc.p_t(t, 2 * n - 2))]]
    found = check(rows)
    assert len(found) == 1 and found[0]["severity"] == "info" and found[0]["stat"]["fitsIfSE"] is True


def test_paired_nonparametric_and_multicategory_tables_are_skipped():
    rows = [HEADER, ["干预后评分", "3.12±0.85", "4.56±1.02", "9.276", "<0.001"]]
    assert check(rows, caption="表2 两组治疗前后评分比较（配对 t 检验）") == []
    assert check(rows, caption="Table 2 Mann-Whitney U test") == []
    assert check([["项目", "A组(n=45)", "B组(n=45)", "Z值", "P值"]] + rows[1:]) == []
    multi = [HEADER, ["文化程度[例(%)]", "", "", "1.234", "0.540"], ["初中", "10(22.2)", "12(26.7)", "", ""],
             ["高中", "20(44.4)", "18(40.0)", "", ""], ["大学", "15(33.3)", "15(33.3)", "", ""]]
    assert check(multi) == []
    three_groups = [["项目", "A组(n=30)", "B组(n=30)", "C组(n=30)", "F值", "P值"], ["评分", "3.1±0.8", "3.4±0.9", "3.9±1.0", "5.10", "0.008"]]
    assert check(three_groups) == []


def test_groups_in_rows_layout():
    rows = [["组别", "n", "评分", "有效[例(%)]"],
            ["观察组", "45", "3.12±0.85", "42(93.3)"],
            ["对照组", "45", "4.56±1.02", "34(75.6)"],
            ["t/χ2值", "", "7.276", "5.414"],
            ["P值", "", "<0.001", "0.020"]]
    rows[3][0] = "t值"
    assert check(rows) == []
    rows[3][2] = "9.276"
    found = check(rows)
    assert [f["type"] for f in found] == ["reported_t_inconsistent"]


def test_simulated_two_group_data_never_flags():
    rng = random.Random(11)
    for trial in range(200):
        n1, n2 = rng.randint(8, 120), rng.randint(8, 120)
        mu, delta, sd1, sd2 = rng.uniform(10, 80), rng.uniform(-6, 6), rng.uniform(1, 12), rng.uniform(1, 12)
        x1 = [rng.gauss(mu, sd1) for _ in range(n1)]
        x2 = [rng.gauss(mu + delta, sd2) for _ in range(n2)]
        m1, m2, s1, s2 = statistics.mean(x1), statistics.mean(x2), statistics.stdev(x1), statistics.stdev(x2)
        welch = trial % 2 == 1
        t = abs(sc.t_from_summary(m1, s1, n1, m2, s2, n2, welch=welch))
        df = sc.welch_df(s1, n1, s2, n2) if welch else n1 + n2 - 2
        a, c = rng.randint(1, n1 - 1), rng.randint(1, n2 - 1)
        chi = sc.chi2_2x2(a, n1 - a, c, n2 - c)
        header = ["项目", f"甲组(n={n1})", f"乙组(n={n2})", "t/χ2值", "P值"]
        cols = [header,
                ["指标", f"{_r(m1, 2)}±{_r(s1, 2)}", f"{_r(m2, 2)}±{_r(s2, 2)}", _r(t, 3), _p_text(sc.p_t(t, df))],
                ["阳性[例(%)]", f"{a}({_r(a / n1 * 100, 1)})", f"{c}({_r(c / n2 * 100, 1)})", _r(chi, 3), _p_text(g.chi_square_pvalue(chi, 1))]]
        assert check(cols) == [], cols
        by_rows = [["组别", "n", "指标"], ["甲组", str(n1), cols[1][1]], ["乙组", str(n2), cols[1][2]], ["t值", "", cols[1][3]], ["P值", "", cols[1][4]]]
        assert check(by_rows) == [], by_rows


def test_df_exceeds_sample():
    ledger = [{"n": 60, "role": "total"}, {"n": 30, "role": "group"}]
    found = sc.check_df_vs_sample("两组差异显著，t(118) = 7.28, p < .001。", ledger, "p.docx")
    assert found and found[0]["stat"]["largestReportedN"] == 60
    assert sc.check_df_vs_sample("t(58) = 7.28, p < .001", ledger, "p.docx") == []
    assert sc.check_df_vs_sample("t(118) = 7.28, p < .001", [], "p.docx") == []
