# -*- coding: utf-8 -*-
"""Reported-statistics checks (zero dependencies).

1. statcheck-style recomputation: find "t(28) = 2.20, p = .036", "F(2, 57) = 3.12, p < .05",
   "χ2(1, N = 90) = 4.5, p = .03", "r(48) = .30, p = .03", "z = 2.1, p = .04" in the text,
   recompute the p value from the test statistic and degrees of freedom, and flag reported
   p values that cannot result from them (allowing for rounding of the statistic).
2. p-value caliper signal: exact p values that pile up just below .05.

Like every other check in geng-skills these are leads for the author to re-check, not
proof of misconduct: a mismatch is most often a typo in the statistic, df or p value.
"""

import math
import re

# ---------------------------------------------------------------------------
# distributions
# ---------------------------------------------------------------------------


def _betacf(a, b, x):
    """Continued fraction for the incomplete beta function (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 500):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return h


def betainc_regularized(a, b, x):
    """I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    log_front = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(log_front) * _betacf(a, b, x) / a
    return 1.0 - math.exp(log_front) * _betacf(b, a, 1.0 - x) / b


def p_t(t, df):
    """Two-tailed p for Student's t."""
    if df <= 0:
        return float("nan")
    return betainc_regularized(df / 2.0, 0.5, df / (df + t * t))


def p_f(f, df1, df2):
    if f <= 0 or df1 <= 0 or df2 <= 0:
        return 1.0
    return betainc_regularized(df2 / 2.0, df1 / 2.0, df2 / (df2 + df1 * f))


def p_z(z):
    return math.erfc(abs(z) / math.sqrt(2.0))


def p_r(r, df):
    if abs(r) >= 1:
        return 0.0
    return p_t(r * math.sqrt(df / (1.0 - r * r)), df)


def p_chi2(x, df, chi_square_pvalue):
    return chi_square_pvalue(x, df)


# ---------------------------------------------------------------------------
# extraction
# ---------------------------------------------------------------------------

_NUMV = r"[-−–]?\s*(?:\d+(?:\.\d+)?|\.\d+)"
_DF = r"\d+(?:\.\d+)?"
_P = r"[pP]\s*(?P<cmp><=|>=|=|<|>|≤|≥)\s*(?P<p>\d(?:\.\d+)?\s*[x×]\s*10\s*\^?\s*\{?[-−]\s*\d+\}?|\d(?:\.\d+)?[eE][-−]\d+|0?\.\d+|1(?:\.0+)?(?![\d.])|0(?![\d.]))"
_SEP = r"\s*[,，;；]?\s*(?:\w+\s*=\s*[^,，;；]{1,12}[,，;；]\s*){0,2}"  # allow e.g. "d = 0.5," between stat and p

STAT_PATTERNS = [
    ("t", re.compile(r"(?<![A-Za-z])t\s*\(\s*(?P<df1>" + _DF + r")\s*\)\s*=\s*(?P<stat>" + _NUMV + r")" + _SEP + _P)),
    ("F", re.compile(r"(?<![A-Za-z])F\s*\(\s*(?P<df1>" + _DF + r")\s*,\s*(?P<df2>" + _DF + r")\s*\)\s*=\s*(?P<stat>" + _NUMV + r")" + _SEP + _P)),
    ("r", re.compile(r"(?<![A-Za-z])r\s*\(\s*(?P<df1>" + _DF + r")\s*\)\s*=\s*(?P<stat>" + _NUMV + r")" + _SEP + _P)),
    ("chi2", re.compile(
        r"(?:χ\s*2|χ²|chi\s*-?\s*square[d]?|X2)\s*\(\s*(?P<df1>" + _DF + r")\s*(?:,\s*[Nn]\s*=\s*\d+\s*)?\)\s*=\s*(?P<stat>" + _NUMV + r")" + _SEP + _P,
        re.I)),
    # v1.6: df written apart from the statistic, and subscript degrees of freedom
    ("t", re.compile(r"(?<![A-Za-z])t\s*=\s*(?P<stat>" + _NUMV + r")\s*[,;]\s*(?:df|自由度)\s*=\s*(?P<df1>" + _DF + r")\s*[,;]?\s*" + _P)),
    ("F", re.compile(r"(?<![A-Za-z])F\s*_?\s*\{?\s*(?P<df1>\d+)\s*,\s*(?P<df2>\d+(?:\.\d+)?)\s*\}?\s*=\s*(?P<stat>" + _NUMV + r")" + _SEP + _P)),
    ("chi2", re.compile(r"(?:χ2|chi\s*-?\s*square[d]?|X2)\s*=\s*(?P<stat>" + _NUMV + r")\s*[,;]\s*(?:df|自由度)\s*=\s*(?P<df1>" + _DF + r")\s*[,;]?\s*" + _P, re.I)),
    ("r_n", re.compile(r"(?<![A-Za-z])r\s*=\s*(?P<stat>" + _NUMV + r")\s*[,;]\s*[nN]\s*=\s*(?P<df1>\d+)\s*[,;]?\s*" + _P)),
    ("z", re.compile(r"(?<![A-Za-z])[zZ]\s*=\s*(?P<stat>" + _NUMV + r")" + _SEP + _P)),
]


def normalize_stats_text(text):
    """Unify LaTeX math, full-width and typographic variants so one regex set fits all."""
    s = text or ""
    s = re.sub(r"\\chi\s*\^\s*\{?\s*2\s*\}?", "χ2", s)
    s = re.sub(r"\\eta(?![A-Za-z])", "η", s)
    s = re.sub(r"\\(?:leq?|leqslant)\b", "≤", s)
    s = re.sub(r"\\(?:geq?|geqslant)\b", "≥", s)
    s = re.sub(r"\\(?:mathit|mathrm|textit|emph|text)\s*\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\[,;:! ]|~|\$", " ", s)
    s = s.replace("&lt;", "<").replace("&gt;", ">").replace("\\times", "×")
    table = {"（": "(", "）": ")", "＝": "=", "＜": "<", "＞": ">", "，": ",", "；": ";", "−": "-", "–": "-", "Ｐ": "P", "χ²": "χ2"}
    for a, b in table.items():
        s = s.replace(a, b)
    s = re.sub(r"χ\s*\^?\s*2", "χ2", s)
    return s


def _to_float(token):
    token = token.replace(" ", "").replace("−", "-").replace("–", "-").replace("{", "").replace("}", "")
    m = re.match(r"^(\d(?:\.\d+)?)[x×]10\^?-(\d+)$", token)
    if m:
        return float(m.group(1)) * 10 ** -int(m.group(2))
    return float(token.replace("E", "e"))


def _decimals(token):
    token = token.strip()
    if re.search(r"[x×eE]", token):
        return None
    return len(token.split(".", 1)[1]) if "." in token else 0


def extract_reported_tests(text):
    s = normalize_stats_text(text)
    tests, spans = [], []
    for kind, pattern in STAT_PATTERNS:
        for m in pattern.finditer(s):
            if any(a <= m.start() < b for a, b in spans):
                continue  # e.g. "z = ..." inside an already matched test
            stat_token = m.group("stat").replace(" ", "")
            try:
                stat = _to_float(stat_token)
                p_value = _to_float(m.group("p"))
                df1 = float(m.group("df1")) if "df1" in m.groupdict() and m.group("df1") else None
                df2 = float(m.group("df2")) if "df2" in m.groupdict() and m.group("df2") else None
            except (ValueError, IndexError):
                continue
            spans.append((m.start(), m.end()))
            cmp_ = {"≤": "<=", "≥": ">="}.get(m.group("cmp"), m.group("cmp"))
            if kind == "r_n":  # "r = .45, n = 30": df = n - 2
                kind, df1 = "r", df1 - 2
                if df1 < 1:
                    continue
            tests.append({
                "test": kind, "stat": stat, "statDecimals": _decimals(stat_token), "df1": df1, "df2": df2,
                "comparison": cmp_, "p": p_value, "pDecimals": _decimals(m.group("p")),
                "raw": re.sub(r"\s+", " ", m.group(0)).strip(), "offset": m.start(),
            })
    tests.sort(key=lambda t: t["offset"])
    return tests


# ---------------------------------------------------------------------------
# consistency
# ---------------------------------------------------------------------------


def recompute_p(test, chi_square_pvalue):
    kind, x, df1, df2 = test["test"], test["stat"], test["df1"], test["df2"]
    if kind == "t":
        return p_t(x, df1)
    if kind == "F":
        return p_f(x, df1, df2)
    if kind == "r":
        return p_r(x, df1)
    if kind == "chi2":
        return chi_square_pvalue(x, df1)
    return p_z(x)


def p_interval(test, chi_square_pvalue):
    """Recomputed p for the statistic rounded up/down by half a unit of its last decimal."""
    decimals = test["statDecimals"]
    half = 0.5 * 10 ** -(decimals if decimals is not None else 6)
    values = []
    for delta in (-half, 0.0, half):
        variant = dict(test)
        magnitude = abs(test["stat"]) + delta
        if magnitude < 0:
            magnitude = 0.0
        if test["test"] == "r":
            magnitude = min(magnitude, 0.999999)
        variant["stat"] = magnitude
        values.append(recompute_p(variant, chi_square_pvalue))
    return min(values), max(values), values[1]


def _consistent(lo, hi, cmp_, p, p_decimals):
    if cmp_ == "=":
        if p == 0:  # "p = .000" means p < .0005 after rounding
            return lo < 0.0005
        unit = 10 ** -(p_decimals if p_decimals is not None else 6)
        if hi >= p - unit / 2 and lo < p + unit:
            return True  # rounded (±half a unit) or truncated (0.0027 written as 0.002)
        # "P = 0.001" / "P = 0.01" as the smallest value the author prints (software showed .000)
        return p <= 0.01 and abs(p - unit) < unit * 1e-6 and lo < p
    if cmp_ in ("<", "<="):
        return lo < p or (cmp_ == "<=" and lo <= p)
    return hi > p or (cmp_ == ">=" and hi >= p)


def small_p_gap(lo, hi, cmp_, p, alpha=0.05):
    """An exact reported p that misses the recomputed range by little: both far below .01, or within a factor 1.25.
    Never small when the two fall on different sides of alpha (P = 0.049 for a recomputed 0.052-0.055)."""
    if cmp_ != "=":
        return False
    if (p <= alpha <= lo) or (hi < alpha < p):
        return False
    if hi < 0.01:
        return p < 0.01
    return lo / 1.25 <= p <= hi * 1.25


def check_reported_tests(text, source_label, chi_square_pvalue, alpha=0.05):
    findings = []
    for test in extract_reported_tests(text):
        lo, hi, mid = p_interval(test, chi_square_pvalue)
        if any(math.isnan(v) for v in (lo, hi)):
            continue
        cmp_, p = test["comparison"], test["p"]
        if _consistent(lo, hi, cmp_, p, test["pDecimals"]):
            continue
        if test["test"] == "z" and abs(test["stat"]) > 30:
            continue  # "Z = 198.00" is a U / W statistic under the wrong letter, not a z score
        one_tailed_ok = test["test"] in ("t", "z", "r") and _consistent(lo / 2, hi / 2, cmp_, p, test["pDecimals"])
        if cmp_ in ("<", "<="):
            reported_sig = True if p <= alpha else None  # "p < .10" says nothing about the .05 decision
        elif cmp_ == "=":
            reported_sig = p <= alpha
        else:
            reported_sig = False if p >= alpha else None
        # conservative: only a decision error when no rounding of the statistic could explain it
        recomputed_sig = (lo < alpha) if reported_sig else (hi < alpha)
        decision_error = reported_sig is not None and reported_sig != recomputed_sig and not one_tailed_ok
        small = not decision_error and not one_tailed_ok and small_p_gap(lo, hi, cmp_, p)
        severity = "high" if decision_error else ("low" if one_tailed_ok or small else "medium")
        if small:
            note = "按报告的统计量与自由度重算的 p 值与报告值略有出入（不影响显著性结论，多为四舍五入或软件差异）。"
        elif one_tailed_ok:
            note = "按单尾检验可以对上；若文中未说明使用单尾检验，请补充说明或改正。"
        elif decision_error:
            note = "按报告的统计量与自由度重算，显著性结论（α=0.05）与报告的 p 值相反，属于'决策性不一致'。"
        else:
            note = "按报告的统计量与自由度重算的 p 值与报告值不符（已考虑统计量的四舍五入）。"
        findings.append({
            "type": "reported_p_inconsistent",
            "severity": severity,
            "location": f"{source_label}#正文:{test['raw'][:60]}",
            "stat": {
                "test": test["test"], "statistic": test["stat"], "df1": test["df1"], "df2": test["df2"],
                "reported": f"p {cmp_} {p:g}", "recomputedP": round(mid, 6),
                "recomputedRange": [round(lo, 6), round(hi, 6)], "decisionError": decision_error,
                "oneTailedConsistent": one_tailed_ok, "smallGap": small,
            },
            "explanation": note + " 常见原因是统计量、自由度或 p 值的笔误，请对照原始分析输出复核。",
        })
    return findings


# ---------------------------------------------------------------------------
# t / χ² written without degrees of freedom (v1.7): "（t=3.462，P=0.001）", "（χ2=4.865，P=0.027）"
# ---------------------------------------------------------------------------

# the number must end here (no backtracking into it), and a unit is a unit only as a whole word in its own case
_P_UNIT = r"(?![\d.])(?!\s*(?-i:MPa|kPa|Pa|kW|mW|W|N|bar|atm|mmHg|Hz|V|A|J)(?![A-Za-z])|\s*%)"
NODF_PATTERNS = [
    ("t", re.compile(r"(?<![A-Za-z])t\s*值?\s*=\s*(?P<stat>" + _NUMV + r")\s*[,;]\s*" + _P + _P_UNIT)),
    ("chi2", re.compile(r"(?:χ2|chi\s*-?\s*square[d]?|X2)\s*值?\s*=\s*(?P<stat>" + _NUMV + r")\s*[,;]\s*" + _P + _P_UNIT, re.I)),
]
# a "t = …, P = …" pair counts as a test only in a sentence that talks about a comparison (excludes "取 t=10, P=0.5 仿真")
COMPARISON_CONTEXT_RE = re.compile(r"差异|统计学|显著|比较|高于|低于|优于|劣于|无明显|检验|significan|differ|higher|lower|compared|\bthan\b|t-?test",
                                   re.I)


def extract_tests_without_df(text):
    """t / χ² with a P value but no df. Skips anything extract_reported_tests already reads (it carries df)."""
    s = normalize_stats_text(text)
    taken = [(t["offset"], t["offset"] + len(t["raw"]) + 8) for t in extract_reported_tests(text)]
    out = []
    for kind, pattern in NODF_PATTERNS:
        for m in pattern.finditer(s):
            if any(a <= m.start() < b for a, b in taken):
                continue
            start = max(s.rfind("。", 0, m.start()), s.rfind(". ", 0, m.start()), s.rfind(";", 0, m.start())) + 1
            ends = [x for x in (s.find("。", m.end()), s.find(". ", m.end())) if x != -1]
            sentence = s[start:min(ends) if ends else len(s)]
            if kind == "t" and not COMPARISON_CONTEXT_RE.search(sentence):
                continue
            tok = m.group("stat").replace(" ", "")
            try:
                stat, p_value = abs(_to_float(tok)), _to_float(m.group("p"))
            except ValueError:
                continue
            out.append({"test": kind, "stat": stat, "statDecimals": _decimals(tok),
                        "comparison": {"≤": "<=", "≥": ">="}.get(m.group("cmp"), m.group("cmp")),
                        "p": p_value, "pDecimals": _decimals(m.group("p")),
                        "raw": re.sub(r"\s+", " ", m.group(0)).strip(), "offset": m.start()})
    out.sort(key=lambda t: t["offset"])
    return out


def p_bounds_without_df(kind, stat, stat_decimals, chi_square_pvalue):
    """Range of p over every df: t between df = ∞ (z) and df = 2; χ² at least its df = 1 value. Rounding of the statistic included."""
    half = 0.5 * 10 ** -(stat_decimals if stat_decimals is not None else 6)
    hi_stat, lo_stat = stat + half, max(stat - half, 0.0)
    if kind == "t":
        return p_z(hi_stat), p_t(lo_stat, 2)
    return chi_square_pvalue(hi_stat, 1), 1.0


def judge_without_df(kind, stat, stat_decimals, cmp_, p, p_decimals, chi_square_pvalue, alpha=0.05):
    """None when the p fits some df, else (severity, lo, hi, oneTailed)."""
    lo, hi = p_bounds_without_df(kind, stat, stat_decimals, chi_square_pvalue)
    if any(math.isnan(v) for v in (lo, hi)) or _consistent(lo, hi, cmp_, p, p_decimals):
        return None
    one = kind == "t" and _consistent(lo / 2, hi / 2, cmp_, p, p_decimals)
    claimed_sig = cmp_ in ("<", "<=", "=") and p <= alpha
    decision = claimed_sig and lo >= alpha and not one
    return ("high" if decision else "low" if one else "medium"), lo, hi, one


def check_tests_without_df(text, source_label, chi_square_pvalue, alpha=0.05):
    findings = []
    for test in extract_tests_without_df(text):
        verdict = judge_without_df(test["test"], test["stat"], test["statDecimals"], test["comparison"], test["p"],
                                   test["pDecimals"], chi_square_pvalue, alpha)
        if not verdict:
            continue
        severity, lo, hi, one = verdict
        name = "t" if test["test"] == "t" else "χ²"
        if one:
            note = "按单尾检验可以对上；若文中未说明使用单尾检验，请补充说明或改正。"
        elif severity == "high":
            note = f"文中没写自由度，但无论自由度取多少，这个 {name} 值都达不到 α=0.05 的显著水平，与报告的 P 值结论相反。"
        else:
            note = f"文中没写自由度；按所有可能的自由度推算，这个 {name} 值对应的 P 值都落不到报告的 P 值上。"
        findings.append({
            "type": "reported_p_inconsistent",
            "severity": severity,
            "location": f"{source_label}#正文:{test['raw'][:60]}",
            "stat": {"test": test["test"], "statistic": test["stat"], "df1": None, "df2": None, "dfUnknown": True,
                     "reported": f"p {test['comparison']} {test['p']:g}", "pBounds": [round(lo, 6), round(hi, 6)],
                     "decisionError": severity == "high", "oneTailedConsistent": one},
            "explanation": note + (" t 的界限取自由度 2 到无穷大，χ² 的下界取自由度 1，并考虑了统计量的四舍五入。"
                                   "请对照原始分析输出复核统计量或 P 值，并建议补写自由度。"),
        })
    return findings


# ---------------------------------------------------------------------------
# effect sizes implied by an F test (v1.6)
# ---------------------------------------------------------------------------

F_ANY_RE = re.compile(r"(?<![A-Za-z])F\s*(?:\(\s*(?P<a1>\d+)\s*,\s*(?P<a2>\d+(?:\.\d+)?)\s*\)|_?\s*\{?\s*(?P<b1>\d+)\s*,\s*(?P<b2>\d+(?:\.\d+)?)\s*\}?)"
                      r"\s*=\s*(?P<stat>\d+(?:\.\d+)?)")
PARTIAL_ETA_RE = re.compile(r"(?:partial\s*η\s*(?:\^?\s*2|²)|偏\s*η\s*(?:\^?\s*2|²)|η\s*_?\s*\{?\s*p\s*\}?\s*(?:\^?\s*\{?\s*2\s*\}?|²)|"
                            r"η\s*(?:\^?\s*\{?\s*2\s*\}?|²)\s*_?\s*\{?\s*p\b\s*\}?)\s*=\s*(?P<v>0?\.\d+)", re.I)
R2_RE = re.compile(r"(?<![A-Za-zΔ△∆])R\s*(?:\^?\s*\{?\s*2\s*\}?|²)\s*=\s*(?P<v>0?\.\d+)")
R2_SKIP_RE = re.compile(r"(?:adj(?:usted)?\.?|调整(?:后)?的?|校正(?:后)?的?|Δ|△|∆|change|变化|增量|pseudo|伪|Nagelkerke|Cox|McFadden)\s*[-_ ]?\s*$", re.I)


def _sentences_with_offsets(s):
    start = 0
    for m in re.finditer(r"[。；;\n]|\.\s+(?=[A-Z])", s):
        yield start, s[start:m.end()]
        start = m.end()
    yield start, s[start:]


def check_effect_sizes(text, source_label):
    """Partial η² or R² next to F(df1, df2) must equal F·df1 / (F·df1 + df2) within rounding."""
    s = normalize_stats_text(text)
    findings = []
    for _offset, sentence in _sentences_with_offsets(s):
        fs = list(F_ANY_RE.finditer(sentence))
        if len(fs) != 1:
            continue  # several F tests in one sentence: cannot tell which effect size belongs to which
        f = fs[0]
        df1 = float(f.group("a1") or f.group("b1"))
        df2 = float(f.group("a2") or f.group("b2"))
        stat_tok = f.group("stat")
        stat, half = float(stat_tok), 0.5 * 10 ** -_dec(stat_tok)
        sizes = [("partial eta squared", m) for m in PARTIAL_ETA_RE.finditer(sentence)]
        sizes += [("R2", m) for m in R2_RE.finditer(sentence) if not R2_SKIP_RE.search(sentence[max(0, m.start() - 14):m.start()])]
        if len(sizes) != 1:
            continue
        name, m = sizes[0]
        v_tok = m.group("v")
        value, vhalf = float(v_tok), 0.5 * 10 ** -_dec(v_tok)
        implied = lambda x: x * df1 / (x * df1 + df2)  # noqa: E731
        lo, hi = implied(max(stat - half, 0.0)), implied(stat + half)
        if hi >= value - vhalf - 1e-12 and lo <= value + vhalf + 1e-12:
            continue
        where = re.sub(r"\s+", " ", sentence.strip())[:70]  # no backslash inside an f-string: a SyntaxError before Python 3.12
        findings.append({
            "type": "effect_size_inconsistent", "severity": "medium",
            "location": f"{source_label}#正文:{where}",
            "stat": {"effectSize": name, "reported": value, "F": stat, "df1": df1, "df2": df2,
                     "impliedValue": round(implied(stat), 3), "impliedRange": [round(lo, 4), round(hi, 4)]},
            "explanation": ("偏 η² 由 F 和自由度唯一决定：ηp² = F·df1 / (F·df1 + df2)。" if name != "R2" else
                            "回归整体 F 检验与 R² 互相决定：R² = F·df1 / (F·df1 + df2)。")
                           + "按报告的 F 与自由度算出的值与报告值不符（已考虑四舍五入）。常见原因是 F、自由度或效应量抄错，"
                             "或报告的是普通 η²、调整 R²、另一个模型的 R²；请对照原始分析输出复核。",
        })
    return findings


EXACT_P_RE = re.compile(r"(?<![A-Za-z])[pP]\s*=\s*(0?\.\d{2,4})(?!\d)")


def _binom_upper(k, n, prob=0.5):
    return sum(math.comb(n, i) * prob ** i * (1 - prob) ** (n - i) for i in range(k, n + 1))


def check_p_caliper(text, source_label, min_n=8):
    """Exact p values bunched in (.04, .05) versus (.03, .04]: a weak p-hacking signal."""
    values = [float(v) for v in EXACT_P_RE.findall(normalize_stats_text(text))]
    upper = sum(1 for v in values if 0.04 < v < 0.05)
    lower = sum(1 for v in values if 0.03 < v <= 0.04)
    n = upper + lower
    if n < min_n:
        return None
    tail = _binom_upper(upper, n)
    if tail >= 0.05:
        return None
    return {
        "type": "p_value_bunching",
        "severity": "low",
        "location": f"{source_label}#正文全部精确 p 值",
        "stat": {"exactPValues": len(values), "in_0.04_0.05": upper, "in_0.03_0.04": lower, "binomialP": round(tail, 6)},
        "explanation": (
            "精确报告的 p 值在 0.04–0.05 之间明显多于 0.03–0.04 之间。真实效应下 p 值分布通常向小值偏，"
            "在 0.05 下方堆积可能提示选择性报告或反复调整分析（p-hacking）。这是很弱的整体信号，"
            "只用于提醒作者核对是否报告了全部分析、是否事先确定了分析方案。"
        ),
    }


# ---------------------------------------------------------------------------
# two-group summary tables (x̄±s / n(%) with a t / χ² column)
# ---------------------------------------------------------------------------

MEAN_PM_RE = re.compile(r"^\s*([-+−]?\d+(?:\.\d+)?)\s*(?:±|\+/-|\+-)\s*(\d+(?:\.\d+)?)\s*$")
COUNT_PCT_CELL_RE = re.compile(r"^\s*(\d+)\s*[（(]\s*(\d+(?:\.\d+)?)\s*[%％]?\s*[)）]\s*$")
STAT_CELL_RE = re.compile(r"^\s*([-−]?\d+(?:\.\d+)?)\s*[*†‡a-c]*\s*$")
P_CELL_RE = re.compile(r"^\s*(?:[Pp]\s*)?(<=|>=|=|<|>|≤|≥|＜|＞|＝)?\s*(0?\.\d+|1(?:\.0+)?|0)\s*[*†‡]*\s*$")
GROUP_N_RE = re.compile(r"(?<![A-Za-z])[nN]\s*[=＝]\s*(\d{1,3}(?:[,，]\d{3})+(?!\d)|\d+)")


def _group_n(text):
    """n in a header such as "对照组 (n = 45)" or "Non-dispute group (n = 11,640)"; None when absent."""
    m = GROUP_N_RE.search(text or "")
    return int(re.sub(r"[,，]", "", m.group(1))) if m else None


STAT_COL_RE = re.compile(r"^\s*(?:t|χ\s*2|χ²|X2|t\s*/\s*χ\s*2|χ\s*2\s*/\s*t|t\s*/\s*χ²|χ²\s*/\s*t|统计量|统计值|检验值|"
                         r"test\s+statistic|statistic)\s*(?:值)?\s*$", re.I)
P_COL_RE = re.compile(r"^\s*(?:P|p)\s*(?:值|-?\s*value)?\s*$")
SKIP_TABLE_RE = re.compile(r"配对|paired|前后|治疗前|干预前|重复测量|repeated|F\s*值|秩和|Mann|Wilcoxon|Kruskal|中位数|median|"
                           r"M\s*[(（]\s*P\s*25|IQR|四分位|ANOVA|方差分析|Fisher|校正|adjusted|协方差", re.I)
SKIP_STAT_HEADER_RE = re.compile(r"^\s*(?:F|Z|z|U|H|W)\s*(?:值)?\s*$")
STAT_ROW_RE = re.compile(r"^\s*(t|χ\s*2|χ²|X2|t\s*/\s*(?:χ\s*2|χ²|X2)|(?:χ\s*2|χ²|X2)\s*/\s*t|统计值|统计量|检验值)\s*(?:值)?\s*$",
                         re.I)
# v1.7："18/42" 这类“男/女”“有/无”的人数写法；只有 a+b 恰好等于该组例数时才当作 2×2 计数（排除 120/80 mmHg）
RATIO_CELL_RE = re.compile(r"^\s*(\d+)\s*[/∶:]\s*(\d+)\s*$")
P_ROW_RE = re.compile(r"^\s*P\s*(?:值)?\s*$", re.I)


def _dec(token):
    token = token.strip()
    return len(token.split(".", 1)[1]) if "." in token else 0


def t_from_summary(m1, s1, n1, m2, s2, n2, welch=False):
    """Two-sample t from means, SDs and group sizes (Student pooled or Welch)."""
    if welch:
        se = math.sqrt(s1 * s1 / n1 + s2 * s2 / n2)
    else:
        sp2 = ((n1 - 1) * s1 * s1 + (n2 - 1) * s2 * s2) / (n1 + n2 - 2)
        se = math.sqrt(sp2 * (1.0 / n1 + 1.0 / n2))
    return (m1 - m2) / se if se > 0 else float("inf")


def welch_df(s1, n1, s2, n2):
    a, b = s1 * s1 / n1, s2 * s2 / n2
    denom = a * a / (n1 - 1) + b * b / (n2 - 1)
    return (a + b) ** 2 / denom if denom > 0 else n1 + n2 - 2


def t_interval(g1, g2, se_reading=False):
    """Range of |t| over the rounding interval of every input; g = (mean, mean_dec, sd, sd_dec, n)."""
    (m1, dm1, s1, ds1, n1), (m2, dm2, s2, ds2, n2) = g1, g2
    k1, k2 = (math.sqrt(n1), math.sqrt(n2)) if se_reading else (1.0, 1.0)
    hm = 0.5 * 10 ** -dm1 + 0.5 * 10 ** -dm2
    diff = abs(m1 - m2)
    dmin, dmax = max(0.0, diff - hm), diff + hm
    s1lo, s1hi = max(s1 - 0.5 * 10 ** -ds1, 1e-9) * k1, (s1 + 0.5 * 10 ** -ds1) * k1
    s2lo, s2hi = max(s2 - 0.5 * 10 ** -ds2, 1e-9) * k2, (s2 + 0.5 * 10 ** -ds2) * k2
    lows = [abs(t_from_summary(dmin, s1hi, n1, 0.0, s2hi, n2, w)) for w in (False, True)]
    highs = [abs(t_from_summary(dmax, s1lo, n1, 0.0, s2lo, n2, w)) for w in (False, True)]
    mid = abs(t_from_summary(diff, s1 * k1, n1, 0.0, s2 * k2, n2, False))
    return min(lows), max(highs), mid


def chi2_2x2(a, b, c, d, yates=False):
    n = a + b + c + d
    r1, r2, c1, c2 = a + b, c + d, a + c, b + d
    if min(r1, r2, c1, c2) == 0:
        return 0.0
    diff = abs(a * d - b * c)
    if yates:
        diff = max(0.0, diff - n / 2.0)
    return n * diff * diff / (r1 * r2 * c1 * c2)


def _p_cell(text):
    m = P_CELL_RE.match(text or "")
    if not m:
        return None
    cmp_ = {"≤": "<=", "≥": ">=", "＜": "<", "＞": ">", "＝": "=", None: "="}.get(m.group(1), m.group(1))
    return cmp_, float(m.group(2)), _dec(m.group(2))


def _texts(t):
    return [[("" if c.get("spanCopy") else c.get("text", "")) for c in row] for row in t.get("rows", [])]


def _tlabel(source_label, t, r=None, c=None):
    s = "%s#表%d" % (source_label, t.get("index", 0) + 1)
    if t.get("name"):
        s += "(%s)" % t["name"]
    if r is not None:
        s += " 行%d" % (r + 1)
    if c is not None:
        s += " 列%d" % (c + 1)
    return s


def _check_pair(kind, cells, ns, stat_text, p_text, where, chi_square_pvalue, alpha=0.05):
    """Findings for one comparison: cells = (cell1, cell2) texts, ns = (n1, n2)."""
    findings = []
    stat_m = STAT_CELL_RE.match(stat_text or "")
    if not stat_m:
        return findings
    token = stat_m.group(1).replace("−", "-")
    reported, half = abs(float(token)), 0.5 * 10 ** -_dec(token)
    n1, n2 = ns
    if kind == "t":
        g = []
        for cell, n in zip(cells, ns):
            m = MEAN_PM_RE.match(cell)
            mean_tok, sd_tok = m.group(1).replace("−", "-"), m.group(2)
            g.append((float(mean_tok), _dec(mean_tok), float(sd_tok), _dec(sd_tok), n))
        if g[0][2] <= 0 or g[1][2] <= 0:
            return findings
        lo, hi, mid = t_interval(g[0], g[1])
        df = n1 + n2 - 2
        dfs = (df, welch_df(g[0][2], n1, g[1][2], n2))
        p_of = lambda x: p_t(x, df)  # noqa: E731
        fits = hi >= reported - half and lo <= reported + half
        if not fits:
            se_lo, se_hi, se_mid = t_interval(g[0], g[1], se_reading=True)
            if se_hi >= reported - half and se_lo <= reported + half:
                findings.append({
                    "type": "reported_t_inconsistent", "severity": "info", "location": where,
                    "stat": {"cells": list(cells), "n": [n1, n2], "reported": token, "recomputedT": round(mid, 3),
                             "recomputedRange": [round(lo, 3), round(hi, 3)], "fitsIfSE": True},
                    "explanation": "按“均值±标准差”重算的 t 与表中不符，但若 ± 后面是标准误（SE）就对得上。请在表头或表注写明是 SD 还是 SE。",
                })
            else:
                reported_sig = p_of(reported) < alpha
                # a flip only when no rounding of the inputs could give the reported decision
                flip = (reported_sig and p_of(hi) >= alpha) or (not reported_sig and p_of(lo) < alpha)
                findings.append({
                    "type": "reported_t_inconsistent", "severity": "high" if flip else "medium", "location": where,
                    "stat": {"cells": list(cells), "n": [n1, n2], "reported": token, "recomputedT": round(mid, 3),
                             "recomputedRange": [round(lo, 3), round(hi, 3)], "df": df, "significanceFlip": flip},
                    "explanation": ("按表中两组的均值、标准差和例数重算 t（Student 与 Welch 都试过，并考虑每个数字的四舍五入），与报告的 t 值不符。"
                                    + ("重算后 α=0.05 的显著性结论与报告相反。" if flip else "")
                                    + "常见原因是抄错数字、用了配对/校正检验却未说明，或统计量与均值不是同一批数据；请对照原始分析输出复核。"),
                })
        pc = _p_cell(p_text)
        if pc:
            cmp_, p, pdec = pc
            p_lo = min(p_t(reported + half, d) for d in dfs)
            p_hi = max(p_t(max(reported - half, 0.0), d) for d in dfs)
            if not _consistent(p_lo, p_hi, cmp_, p, pdec):
                findings.append({
                    "type": "reported_p_inconsistent", "severity": "low" if small_p_gap(p_lo, p_hi, cmp_, p) else "medium", "location": where + " P",
                    "stat": {"test": "t", "statistic": reported, "df1": df, "reported": f"P {cmp_} {p:g}",
                             "recomputedRange": [round(p_lo, 6), round(p_hi, 6)]},
                    "explanation": "按表中的 t 值和自由度（n1+n2−2，或 Welch 自由度）重算的 P 值与表中 P 不符（已考虑 t 的四舍五入）。",
                })
        return findings
    # chi-square, single-row 2×2
    counts = [_count_cell(cell) for cell in cells]
    a, c = counts
    b, d = n1 - a, n2 - c
    if b < 0 or d < 0:
        return findings
    n = n1 + n2
    expected = [(a + c) * n1 / n, (b + d) * n1 / n, (a + c) * n2 / n, (b + d) * n2 / n]
    if min(expected) < 1:
        return findings
    values = {"pearson": chi2_2x2(a, b, c, d), "yates": chi2_2x2(a, b, c, d, yates=True)}
    if any(abs(v - reported) <= half + 1e-9 for v in values.values()):
        fits = True
    else:
        fits = False
        flip = (chi_square_pvalue(reported, 1) < alpha) != (chi_square_pvalue(values["pearson"], 1) < alpha) and \
               (chi_square_pvalue(reported, 1) < alpha) != (chi_square_pvalue(values["yates"], 1) < alpha)
        near = chi2_small_gap(reported, values.values())
        findings.append({
            "type": "reported_chi2_inconsistent", "severity": "high" if flip else "low" if near else "medium", "location": where,
            "stat": {"cells": list(cells), "n": [n1, n2], "table2x2": [[a, b], [c, d]], "reported": token,
                     "pearson": round(values["pearson"], 3), "yates": round(values["yates"], 3), "significanceFlip": flip,
                     **({"smallGap": True} if near else {})},
            "explanation": ("按表中两组的例数重算 2×2 χ²（Pearson 与连续性校正都试过），与报告的 χ² 值不符。"
                            + ("重算后 α=0.05 的显著性结论与报告相反。" if flip else "")
                            + "请核对例数、n 或统计量；若用的是 Fisher 精确检验或其他校正，请在表注说明。"),
        })
    pc = _p_cell(p_text)
    if pc and fits:
        cmp_, p, pdec = pc
        p_lo = chi_square_pvalue(reported + half, 1)
        p_hi = chi_square_pvalue(max(reported - half, 0.0), 1)
        if not _consistent(p_lo, p_hi, cmp_, p, pdec):
            findings.append({
                "type": "reported_p_inconsistent", "severity": "low" if small_p_gap(p_lo, p_hi, cmp_, p) else "medium", "location": where + " P",
                "stat": {"test": "chi2", "statistic": reported, "df1": 1, "reported": f"P {cmp_} {p:g}",
                         "recomputedRange": [round(p_lo, 6), round(p_hi, 6)]},
                "explanation": "按表中的 χ² 值（自由度 1）重算的 P 值与表中 P 不符（已考虑 χ² 的四舍五入）。",
            })
    return findings


def _count_cell(cell):
    m = COUNT_PCT_CELL_RE.match(cell or "") or RATIO_CELL_RE.match(cell or "")
    return int(m.group(1))


def _kind(c1, c2, ns=None):
    if MEAN_PM_RE.match(c1 or "") and MEAN_PM_RE.match(c2 or ""):
        return "t"
    if COUNT_PCT_CELL_RE.match(c1 or "") and COUNT_PCT_CELL_RE.match(c2 or ""):
        return "chi2"
    if ns:
        ms = [RATIO_CELL_RE.match(c or "") for c in (c1, c2)]
        if all(ms) and all(int(m.group(1)) + int(m.group(2)) == n for m, n in zip(ms, ns)):
            return "chi2"
    return None


def chi2_rx2(rows):
    """Pearson χ² for a k×2 table given as [(count in group 1, count in group 2), ...]; None when expected counts are too small."""
    n1, n2 = sum(r[0] for r in rows), sum(r[1] for r in rows)
    n = n1 + n2
    if n1 <= 0 or n2 <= 0:
        return None
    expected = []
    x = 0.0
    for a, b in rows:
        tot = a + b
        if tot == 0:
            return None
        for obs, col in ((a, n1), (b, n2)):
            e = tot * col / n
            expected.append(e)
            x += (obs - e) ** 2 / e
    if min(expected) < 1 or sum(1 for e in expected if e < 5) > 0.2 * len(expected):
        return None
    return x


CHI2_SMALL_GAP = 0.05


def chi2_small_gap(reported, candidates):
    """The reported chi-square is within 5 % of a recomputed one: a software variant (N-1, likelihood ratio)
    or counts rounded from percentages, not a different result."""
    return any(v > 0 and abs(v - reported) <= CHI2_SMALL_GAP * v for v in candidates)


def _check_block(rows_cells, ns, stat_text, p_text, where, chi_square_pvalue, alpha=0.05):
    """A categorical variable spread over k rows of n(%) (性别 男/女，文化程度 初中/高中/大专): Pearson χ² with df = k−1."""
    stat_m = STAT_CELL_RE.match(stat_text or "")
    if not stat_m:
        return []
    counts = [(_count_cell(c1), _count_cell(c2)) for c1, c2 in rows_cells]
    if (sum(a for a, _b in counts), sum(b for _a, b in counts)) != tuple(ns):
        return []  # categories do not add up to the group sizes (missing category or a sub-item list)
    pearson = chi2_rx2(counts)
    if pearson is None:
        return []
    k = len(counts)
    df = k - 1
    values = {"pearson": pearson}
    if k == 2:
        (a, c), (b, d) = counts
        values["yates"] = chi2_2x2(a, b, c, d, yates=True)
    token = stat_m.group(1).replace("−", "-")
    reported, half = abs(float(token)), 0.5 * 10 ** -_dec(token)
    findings = []
    if not any(abs(v - reported) <= half + 1e-9 for v in values.values()):
        rep_sig = chi_square_pvalue(reported, df) < alpha
        flip = all(rep_sig != (chi_square_pvalue(v, df) < alpha) for v in values.values())
        near = chi2_small_gap(reported, values.values())
        findings.append({
            "type": "reported_chi2_inconsistent", "severity": "high" if flip else "low" if near else "medium", "location": where,
            "stat": {"categories": k, "counts": [list(c) for c in counts], "n": list(ns), "df": df, "reported": token,
                     **{key: round(v, 3) for key, v in values.items()}, "significanceFlip": flip,
                     **({"smallGap": True} if near else {})},
            "explanation": ("按表中各类别的例数重算 %d×2 χ²（自由度 %d%s），与报告的 χ² 值不符。" % (k, df, "，Pearson 与连续性校正都试过" if k == 2 else "")
                            + ("重算后 α=0.05 的显著性结论与报告相反。" if flip else "")
                            + "请核对各类别例数或统计量；若用的是 Fisher 精确检验、趋势检验或秩和检验，请在表注说明。"),
        })
        return findings
    pc = _p_cell(p_text)
    if pc:
        cmp_, p, pdec = pc
        p_lo, p_hi = chi_square_pvalue(reported + half, df), chi_square_pvalue(max(reported - half, 0.0), df)
        if not _consistent(p_lo, p_hi, cmp_, p, pdec):
            findings.append({
                "type": "reported_p_inconsistent", "severity": "low" if small_p_gap(p_lo, p_hi, cmp_, p) else "medium", "location": where + " P",
                "stat": {"test": "chi2", "statistic": reported, "df1": df, "reported": f"P {cmp_} {p:g}",
                         "recomputedRange": [round(p_lo, 6), round(p_hi, 6)]},
                "explanation": "按表中的 χ² 值（自由度 %d = 类别数 − 1）重算的 P 值与表中 P 不符（已考虑 χ² 的四舍五入）。" % df,
            })
    return findings


def _columns_layout(t, grid, source_label, chi_square_pvalue):
    header_rows = 0
    for i, row in enumerate(grid):
        if any(MEAN_PM_RE.match(c or "") or COUNT_PCT_CELL_RE.match(c or "") for c in row[1:]):
            break
        header_rows = i + 1
    if header_rows == 0 or header_rows >= len(grid):
        return []
    ncols = max(len(r) for r in grid)
    heads = [" ".join(grid[r][c] for r in range(header_rows) if c < len(grid[r]) and grid[r][c]) for c in range(ncols)]
    group_cols = [(c, _group_n(h)) for c, h in enumerate(heads)
                  if c > 0 and GROUP_N_RE.search(h) and not re.search(r"合计|总|total|overall|all", h, re.I)]
    stat_cols = [c for c, h in enumerate(heads) if c > 0 and STAT_COL_RE.match(re.sub(r"[（(].*[)）]", "", h))]
    if len(group_cols) != 2 or len(stat_cols) != 1 or any(SKIP_STAT_HEADER_RE.match(h) for h in heads):
        return []
    p_cols = [c for c, h in enumerate(heads) if c > 0 and P_COL_RE.match(h)]
    (c1, n1), (c2, n2) = group_cols
    sc = stat_cols[0]
    pcol = p_cols[0] if p_cols else None
    findings = []
    width = max(c1, c2, sc)

    def count_row(i):
        """Row i is a category row: n(%) in both groups and nothing in the statistic column."""
        row_i = grid[i] if i < len(grid) else None
        return (row_i is not None and width < len(row_i) and COUNT_PCT_CELL_RE.match(row_i[c1] or "")
                and COUNT_PCT_CELL_RE.match(row_i[c2] or "") and not (row_i[sc] or "").strip())

    def p_of(row):
        return row[pcol] if pcol is not None and pcol < len(row) else ""

    r = header_rows
    while r < len(grid):
        row = grid[r]
        if width >= len(row):
            r += 1
            continue
        label = row[0] if row else ""
        if SKIP_TABLE_RE.search(label) or GROUP_N_RE.search(label):
            r += 1  # a row with its own n ("Cervical fracture (n = 12)") is a subgroup: the column n does not apply
            continue
        stat_text = (row[sc] or "").strip()
        # v1.7：多类别变量——变量名一行带统计量（两组格为空），或第一个类别行带统计量，下面 k 行是各类别的 n(%)
        if stat_text and not (row[c1] or "").strip() and not (row[c2] or "").strip():
            end = r + 1
            while count_row(end):
                end += 1
            if 2 <= end - r - 1 <= 6:
                block = [(grid[i][c1], grid[i][c2]) for i in range(r + 1, end)]
                findings += _check_block(block, (n1, n2), stat_text, p_of(row), _tlabel(source_label, t, r, sc), chi_square_pvalue)
            r = max(end, r + 1)
            continue
        kind = _kind(row[c1], row[c2], (n1, n2))
        if not kind or not stat_text:
            r += 1
            continue
        if kind == "chi2" and COUNT_PCT_CELL_RE.match(row[c1] or "") and count_row(r + 1):
            end = r + 1
            while count_row(end):
                end += 1
            if end - r <= 6:
                block = [(grid[i][c1], grid[i][c2]) for i in range(r, end)]
                findings += _check_block(block, (n1, n2), stat_text, p_of(row), _tlabel(source_label, t, r, sc), chi_square_pvalue)
            r = end
            continue
        findings += _check_pair(kind, (row[c1], row[c2]), (n1, n2), row[sc], p_of(row),
                                _tlabel(source_label, t, r, sc), chi_square_pvalue)
        r += 1
    return findings


def _rows_layout(t, grid, source_label, chi_square_pvalue):
    stat_rows = [r for r, row in enumerate(grid) if row and STAT_ROW_RE.match(row[0])]
    if len(stat_rows) != 1:
        return []
    sr = stat_rows[0]
    p_rows = [r for r, row in enumerate(grid) if row and P_ROW_RE.match(row[0])]
    group_rows = [r for r in range(sr) if grid[r] and re.search(r"组|group|arm", grid[r][0], re.I) and not re.search(r"组别|group$", grid[r][0].strip(), re.I)]
    if len(group_rows) != 2:
        return []
    header = grid[0]
    n_col = next((c for c, h in enumerate(header) if re.match(r"^\s*(?:n|N|例数|样本量|人数)\s*$", h or "")), None)
    if n_col is None:
        return []
    ns = []
    for r in group_rows:
        try:
            ns.append(int(float(grid[r][n_col])))
        except (ValueError, IndexError):
            return []
    findings = []
    for c in range(1, len(header)):
        if c == n_col:
            continue
        cells = [grid[r][c] if c < len(grid[r]) else "" for r in group_rows]
        kind = _kind(cells[0], cells[1], tuple(ns))
        if not kind:
            continue
        stat = grid[sr][c] if c < len(grid[sr]) else ""
        p = grid[p_rows[0]][c] if p_rows and c < len(grid[p_rows[0]]) else ""
        findings += _check_pair(kind, tuple(cells), tuple(ns), stat, p, _tlabel(source_label, t, sr, c), chi_square_pvalue)
    return findings


def count_summary_tables(rich_tables):
    """How many tables have the two-group layout that check_summary_tables recomputes (whether or not a finding came out)."""
    count = 0
    for t in rich_tables or []:
        grid = _texts(t)
        if len(grid) < 2:
            continue
        context = " ".join([t.get("caption", ""), t.get("notes", "")] + [c for row in grid[:2] for c in row])
        if SKIP_TABLE_RE.search(context):
            continue
        if _summary_layout(grid):
            count += 1
    return count


def _summary_layout(grid):
    """True when the grid has two group columns with n= and one t/χ² column, or two group rows with an n column and a t/χ² row."""
    header_rows = 0
    for i, row in enumerate(grid):
        if any(MEAN_PM_RE.match(c or "") or COUNT_PCT_CELL_RE.match(c or "") for c in row[1:]):
            break
        header_rows = i + 1
    if 0 < header_rows < len(grid):
        ncols = max(len(r) for r in grid)
        heads = [" ".join(grid[r][c] for r in range(header_rows) if c < len(grid[r]) and grid[r][c]) for c in range(ncols)]
        groups = [c for c, h in enumerate(heads) if c > 0 and GROUP_N_RE.search(h) and not re.search(r"合计|总|total|overall|all", h, re.I)]
        stats = [c for c, h in enumerate(heads) if c > 0 and STAT_COL_RE.match(re.sub(r"[（(].*[)）]", "", h))]
        if len(groups) == 2 and len(stats) == 1:
            return True
    stat_rows = [r for r, row in enumerate(grid) if row and STAT_ROW_RE.match(row[0])]
    return len(stat_rows) == 1 and sum(1 for r in range(stat_rows[0]) if grid[r] and re.search(r"组|group|arm", grid[r][0], re.I)
                                       and not re.search(r"组别|group$", grid[r][0].strip(), re.I)) == 2


def check_summary_tables(rich_tables, source_label, chi_square_pvalue):
    """Recompute t (Student/Welch) and 2×2 χ² from two-group summary tables; skip anything ambiguous."""
    findings = []
    for t in rich_tables or []:
        grid = _texts(t)
        if len(grid) < 2:
            continue
        context = " ".join([t.get("caption", ""), t.get("notes", "")] + [c for row in grid[:2] for c in row])
        if SKIP_TABLE_RE.search(context):
            continue
        found = _columns_layout(t, grid, source_label, chi_square_pvalue)
        if not found:
            found = _rows_layout(t, grid, source_label, chi_square_pvalue)
        findings += found
    return findings


PURE_T_RE = re.compile(r"^\s*t\s*(?:值)?\s*$")
PURE_CHI2_RE = re.compile(r"^\s*(?:χ\s*2|χ²|X2)\s*(?:值)?\s*$", re.I)
TABLE_TEST_CONTEXT_RE = re.compile(r"比较|检验|差异|组|group|vs\.?|versus|compar|differ", re.I)


def check_table_tests_without_df(rich_tables, source_label, chi_square_pvalue, alpha=0.05):
    """v1.7: a table with a plain t or χ² column (or row) and a P column (or row) whose layout the two-group recompute
    cannot read (no n in the header, paired or adjusted tests…): check each P against the bounds over every df."""
    findings, checked = [], 0
    for t in rich_tables or []:
        grid = _texts(t)
        if len(grid) < 2 or _summary_layout(grid):
            continue
        context = " ".join([t.get("caption", "")] + [c for row in grid[:2] for c in row] + [row[0] for row in grid if row])
        if not TABLE_TEST_CONTEXT_RE.search(context):
            continue
        pairs = []  # (kind, stat text, p text, where)
        head = grid[0]
        stat_cols = [(c, "t" if PURE_T_RE.match(h) else "chi2") for c, h in enumerate(head)
                     if c > 0 and (PURE_T_RE.match(h or "") or PURE_CHI2_RE.match(h or ""))]
        p_cols = [c for c, h in enumerate(head) if c > 0 and P_COL_RE.match(h or "")]
        if len(stat_cols) == 1 and len(p_cols) == 1:
            sc, kind = stat_cols[0]
            for r in range(1, len(grid)):
                row = grid[r]
                if max(sc, p_cols[0]) < len(row):
                    pairs.append((kind, row[sc], row[p_cols[0]], _tlabel(source_label, t, r, sc)))
        else:
            stat_rows = [(r, "t" if PURE_T_RE.match(row[0]) else "chi2") for r, row in enumerate(grid)
                         if row and (PURE_T_RE.match(row[0] or "") or PURE_CHI2_RE.match(row[0] or ""))]
            p_rows = [r for r, row in enumerate(grid) if row and P_ROW_RE.match(row[0] or "")]
            if len(stat_rows) == 1 and len(p_rows) == 1:
                sr, kind = stat_rows[0]
                for c in range(1, len(grid[sr])):
                    if c < len(grid[p_rows[0]]):
                        pairs.append((kind, grid[sr][c], grid[p_rows[0]][c], _tlabel(source_label, t, sr, c)))
        cells = [(k, STAT_CELL_RE.match(s or ""), _p_cell(p), w) for k, s, p, w in pairs if (s or "").strip() and (p or "").strip()]
        if not cells or any(m is None or pc is None for _k, m, pc, _w in cells):
            continue  # one unreadable cell means the column is not what we think it is
        for kind, m, pc, where in cells:
            checked += 1
            token = m.group(1).replace("−", "-")
            cmp_, p, pdec = pc
            verdict = judge_without_df(kind, abs(float(token)), _dec(token), cmp_, p, pdec, chi_square_pvalue, alpha)
            if not verdict:
                continue
            severity, lo, hi, one = verdict
            findings.append({
                "type": "reported_p_inconsistent", "severity": severity, "location": where + " P",
                "stat": {"test": kind, "statistic": abs(float(token)), "df1": None, "dfUnknown": True,
                         "reported": f"P {cmp_} {p:g}", "pBounds": [round(lo, 6), round(hi, 6)],
                         "decisionError": severity == "high", "oneTailedConsistent": one},
                "explanation": ("表里没有能确定自由度的例数，按所有可能的自由度推算（t 取自由度 2 到无穷大，χ² 下界取自由度 1），"
                                "这个统计量对应的 P 值都落不到表中的 P 值上。"
                                + ("显著性结论与报告相反。" if severity == "high" else "")
                                + ("按单尾检验可以对上，请在表注说明。" if one else "")),
            })
    return findings, checked


def check_df_vs_sample(text, ledger, source_label):
    """t(df) / r(df) whose df is at least the largest sample size the paper reports anywhere."""
    sizes = [item["n"] for item in ledger or [] if item.get("role") in ("total", "group")]
    if not sizes:
        return []
    largest = max(sizes)
    bad = [{"test": test["raw"], "df": test["df1"]} for test in extract_reported_tests(text)
           if test["test"] in ("t", "r") and test["df1"] is not None and test["df1"] >= largest]
    if not bad:
        return []
    return [{
        "type": "df_exceeds_sample",
        "severity": "medium",
        "location": f"{source_label}#正文统计检验",
        "stat": {"tests": bad[:20], "largestReportedN": largest},
        "explanation": "t 或 r 检验的自由度不小于文中报告的最大样本量（t 检验自由度最多为 n−1 或 n1+n2−2）。"
                       "可能是自由度或样本量写错，或分析用的数据与文中描述的样本不一致。",
    }]
