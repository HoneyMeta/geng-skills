# -*- coding: utf-8 -*-
"""Ratio estimates with confidence intervals: OR / HR / RR (and 比值比 / 风险比) (zero dependencies).

For a ratio measure the Wald interval is symmetric on the log scale, so the reported estimate,
interval and p value must agree:

    SE = (ln U - ln L) / (2 * z_level),   z = ln(estimate) / SE,   p = 2 * (1 - Phi(|z|))

Findings
- ci_bounds_invalid (medium): lower bound above the upper bound, estimate outside its interval,
  or a ratio bound of 0 or less.
- ci_p_inconsistent: the p value cannot follow from the interval (rounding of every number allowed).
  high when the interval's side of 1 contradicts the p value's side of alpha (a 95% CI that
  excludes 1 with P >= .05, or one that includes 1 with P < .05), else medium.
- ci_asymmetric (low): the estimate is far from the geometric centre sqrt(L*U) of its interval.

Skipped: credible intervals (可信区间 / credible), bootstrap / exact / profile-likelihood intervals,
P for trend / interaction / heterogeneity (趋势 / 交互 / 异质性) and adjusted / corrected p values.
Leads for the author to re-check, not proof of misconduct: most mismatches are typos.
"""

import math
import re

from stats_check import _consistent, _texts, _tlabel, small_p_gap

MEASURE = r"(?:a?OR|a?HR|a?RR|IRR|PR|SHR|sHR|Exp\s*\(\s*B\s*\)|比值比|优势比|比数比|风险比|危险比|相对危险度|相对风险|发病率比)"
NUM = r"\d+(?:\.\d+)?"
RANGE_SEP = r"(?:-{1,2}|–|—|~|～|to|至|,)"
LEVEL = r"(?P<level>9[059](?:\.\d)?)\s*%\s*(?P<kind>CI|C\.I\.|置信区间|可信区间|confidence interval|credible interval|CrI)"
TEXT_RE = re.compile(
    r"(?<![A-Za-z])(?P<measure>" + MEASURE + r")\s*(?:[:=,]|为|是)?\s*(?P<est>" + NUM + r")\s*[,;]?\s*[(\[]?\s*"
    + LEVEL + r"\s*[:=,]?\s*[(\[]?\s*(?P<lo>" + NUM + r")\s*" + RANGE_SEP + r"\s*(?P<hi>" + NUM + r")\s*[)\]]?",
    re.I,
)
# only a plain P right after the interval: "P for trend", "P_{interaction}", "adjusted P" do not match
P_AFTER_RE = re.compile(r"^[\s,;)\]]*[Pp]\s*(?:值|-?\s*value)?\s*(?P<cmp><=|>=|=|<|>|≤|≥)\s*(?P<p>0?\.\d+|1(?:\.0+)?|0)(?![\d.])")
SKIP_CONTEXT_RE = re.compile(r"bootstrap|自助|exact|精确|profile|轮廓似然|Firth|mid-?p|贝叶斯|Bayes|credible|可信区间|"
                             r"Bonferroni|FDR|Holm|校正后的?\s*P|adjusted\s+p", re.I)
Z_OF_LEVEL = {90.0: 1.6448536, 95.0: 1.9599640, 99.0: 2.5758293}
P_SLACK = 1.5  # Wald CI vs score/likelihood-ratio p: allow a factor of 1.5 beyond rounding
ASYM_LIMIT = 0.25


def _normalize(text):
    s = text or ""
    for a, b in (("（", "("), ("）", ")"), ("＝", "="), ("＜", "<"), ("＞", ">"), ("，", ","), ("；", ";"), ("：", ":"),
                 ("Ｐ", "P"), ("−", "-"), ("％", "%"), ("\\%", "%"), ("$", " "), ("\\,", " "), ("\\;", " ")):
        s = s.replace(a, b)
    s = re.sub(r"\\(?:mathrm|text|textit)\s*\{([^{}]*)\}", r"\1", s)
    return s


def _half(token):
    token = token.strip()
    return 0.5 * 10 ** -(len(token.split(".", 1)[1]) if "." in token else 0)


def _p_of_z(z):
    return math.erfc(abs(z) / math.sqrt(2.0))


def interval_p_range(est, lo, hi, est_tok, lo_tok, hi_tok, z_level):
    """(min p, max p, p at the reported numbers) over the rounding box of estimate and bounds.

    The geometric centre sqrt(L*U) is also tried as the estimate, so an interval computed on the
    log scale around a slightly different point estimate is not flagged.
    """
    he, hl, hh = _half(est_tok), _half(lo_tok), _half(hi_tok)
    lo_min, lo_max = max(lo - hl, 1e-9), lo + hl
    hi_min, hi_max = max(hi - hh, 1e-9), hi + hh
    if hi_min <= lo_max:
        se_min = 1e-9
    else:
        se_min = (math.log(hi_min) - math.log(lo_max)) / (2 * z_level)
    se_max = (math.log(hi_max) - math.log(lo_min)) / (2 * z_level)
    centres = (math.sqrt(lo_min * hi_min), math.sqrt(lo_max * hi_max))
    candidates = [max(est - he, 1e-9), est + he, *centres]
    logs = [abs(math.log(c)) for c in candidates]
    crosses_one = (est - he) <= 1 <= (est + he) or min(centres) <= 1 <= max(centres)
    z_max = max(logs) / max(se_min, 1e-12)
    z_min = 0.0 if crosses_one else min(logs) / se_max
    se = (math.log(hi) - math.log(lo)) / (2 * z_level) if hi > lo > 0 else None
    mid = _p_of_z(math.log(est) / se) if se else float("nan")
    return _p_of_z(z_max), _p_of_z(z_min), mid


def _asymmetry(est, lo, hi, est_tok, lo_tok, hi_tok):
    """Smallest |ln est - centre| / half-width over the rounding box (0 = perfectly symmetric)."""
    he, hl, hh = _half(est_tok), _half(lo_tok), _half(hi_tok)
    best = float("inf")
    for e in (est - he, est, est + he):
        for l_ in (lo - hl, lo, lo + hl):
            for h_ in (hi - hh, hi, hi + hh):
                if min(e, l_, h_) <= 0 or h_ <= l_:
                    continue
                half_width = (math.log(h_) - math.log(l_)) / 2
                best = min(best, abs(math.log(e) - (math.log(h_) + math.log(l_)) / 2) / half_width)
    return best


def _parse_p(tail_text):
    m = P_AFTER_RE.match(tail_text or "")
    if not m:
        return None
    cmp_ = {"≤": "<=", "≥": ">="}.get(m.group("cmp"), m.group("cmp"))
    token = m.group("p")
    return cmp_, float(token), (len(token.split(".", 1)[1]) if "." in token else 0)


def check_interval(measure, est_tok, lo_tok, hi_tok, level, p_info, where, context=""):
    """Findings for one estimate with its interval and (optional) p = (cmp, p, decimals)."""
    try:
        est, lo, hi = float(est_tok), float(lo_tok), float(hi_tok)
    except ValueError:
        return []
    stat = {"measure": measure, "estimate": est, "ci": [lo, hi], "level": level}
    problems = []
    if lo <= 0 or hi <= 0:
        problems.append("比值类指标的区间下限或上限 ≤ 0")
    if lo > hi:
        problems.append("区间下限大于上限")
    elif est < lo - _half(est_tok) - _half(lo_tok) or est > hi + _half(est_tok) + _half(hi_tok):
        problems.append("点估计落在自己的置信区间之外")
    if problems:
        return [{
            "type": "ci_bounds_invalid", "severity": "medium", "location": where, "stat": stat,
            "explanation": "；".join(problems) + "。这在数学上不可能，多为抄错数字或把别的行的区间贴了过来，请对照原始分析输出核对。",
        }]
    z_level = Z_OF_LEVEL.get(level)
    if z_level is None or est <= 0 or hi <= lo:
        return []
    findings = []
    if p_info and not SKIP_CONTEXT_RE.search(context):
        cmp_, p, pdec = p_info
        p_lo, p_hi, mid = interval_p_range(est, lo, hi, est_tok, lo_tok, hi_tok, z_level)
        alpha = round(1 - level / 100.0, 4)
        excludes_one = lo - _half(lo_tok) > 1 or hi + _half(hi_tok) < 1
        includes_one = lo + _half(lo_tok) < 1 < hi - _half(hi_tok)
        if cmp_ == "=":
            reported_sig = p < alpha
        elif cmp_ in ("<", "<="):
            reported_sig = True if p <= alpha else None
        else:
            reported_sig = False if p >= alpha else None
        decision = (excludes_one and reported_sig is False) or (includes_one and reported_sig is True)
        consistent = (_consistent(p_lo / P_SLACK, min(1.0, p_hi * P_SLACK), cmp_, p, pdec)
                      or small_p_gap(p_lo / P_SLACK, min(1.0, p_hi * P_SLACK), cmp_, p))
        if decision or not consistent:
            stat.update({"reported": f"P {cmp_} {p:g}", "recomputedP": round(mid, 4),
                         "recomputedRange": [round(p_lo, 4), round(p_hi, 4)], "decisionError": decision})
            note = (f"{level:g}% 置信区间{'不含' if excludes_one else '包含'} 1，按理 P 应{'<' if excludes_one else '≥'} {alpha:g}，"
                    "但报告的 P 值结论相反（决策性不一致）。" if decision else
                    "按区间宽度反推的 P 值与报告值不符（已考虑每个数字的四舍五入）。")
            findings.append({
                "type": "ci_p_inconsistent", "severity": "high" if decision else "medium", "location": where, "stat": stat,
                "explanation": note + "比值类指标的 Wald 区间在对数尺度上对称，点估计、区间和 P 值互相决定。常见原因是 P 值或区间抄错、"
                               "P 来自另一个模型（如未校正 vs 校正），请对照原始输出复核；若区间来自精确法或 bootstrap，请在文中说明。",
            })
    if not SKIP_CONTEXT_RE.search(context):
        asym = _asymmetry(est, lo, hi, est_tok, lo_tok, hi_tok)
        if asym > ASYM_LIMIT and asym != float("inf"):
            findings.append({
                "type": "ci_asymmetric", "severity": "low", "location": where,
                "stat": {**stat, "geometricCentre": round(math.sqrt(lo * hi), 3), "asymmetry": round(asym, 3)},
                "explanation": "点估计离区间的几何中心 √(L·U) 偏得较多；Wald 区间在对数尺度上应以点估计为中心。"
                               "精确法、轮廓似然或 bootstrap 区间可以不对称；若文中未说明，请核对点估计与区间是否来自同一模型。",
            })
    return findings


def _sentence(text, start, end):
    left = max(text.rfind(ch, 0, start) for ch in "。；;\n") + 1
    right_candidates = [i for i in (text.find(ch, end) for ch in "。；;\n") if i >= 0]
    right = min(right_candidates) if right_candidates else len(text)
    return text[left:right]


def check_text_intervals(text, source_label):
    s = _normalize(text)
    findings = []
    for m in TEXT_RE.finditer(s):
        if re.search(r"credible|可信区间|CrI", m.group("kind"), re.I):
            continue
        sentence = _sentence(s, m.start(), m.end())
        p_info = _parse_p(s[m.end(): m.end() + 60])
        raw = re.sub(r"\s+", " ", s[m.start(): m.end() + 24]).strip()
        findings += check_interval(m.group("measure"), m.group("est"), m.group("lo"), m.group("hi"), float(m.group("level")),
                                   p_info, f"{source_label}#正文:{raw[:70]}", context=sentence)
    return findings


# --------------------------------------------------------------------------- tables

CELL_EST_CI_RE = re.compile(r"^\s*(?P<est>" + NUM + r")\s*[*†‡a-c]*\s*[(\[]\s*(?P<lo>" + NUM + r")\s*" + RANGE_SEP + r"\s*(?P<hi>" + NUM + r")\s*[)\]]\s*[*†‡]*\s*$")
CELL_CI_RE = re.compile(r"^\s*[(\[]?\s*(?P<lo>" + NUM + r")\s*" + RANGE_SEP + r"\s*(?P<hi>" + NUM + r")\s*[)\]]?\s*$")
CELL_NUM_RE = re.compile(r"^\s*(?P<est>" + NUM + r")\s*[*†‡a-c]*\s*$")
HEAD_MEASURE_RE = re.compile(r"(?<![A-Za-z])" + MEASURE + r"(?![A-Za-z])", re.I)
# in running text (caption, notes) the abbreviation must be a word of its own, in capitals: "or", "present", "hrs" are not measures
CONTEXT_MEASURE_RE = re.compile(r"(?<![A-Za-z])(?:a?OR|a?HR|a?RR|IRR|PR|SHR|sHR)(?![A-Za-z])|[Oo]dds\s+ratio|[Hh]azard\s+ratio|"
                                r"[Rr]isk\s+ratio|[Rr]elative\s+risk|Exp\s*\(\s*B\s*\)|比值比|优势比|比数比|风险比|危险比|相对危险度|相对风险|发病率比")
# a column that names its own quantity is not a ratio just because the caption mentions one
OTHER_MEASURE_HEAD_RE = re.compile(r"Cram[ée]r|\bNRI\b|\bIDI\b|\bAUC\b|C-?index|\bICC\b|kappa|κ|\bSMD\b|\bMD\b|difference|"
                                   r"\bmean\b|median|\bβ\b|\bbeta\b|coefficient|correlation|\br\b|R\s*2|R²|η|prevalence|incidence|"
                                   r"sensitivity|specificity|accuracy|%|率|差值|均值|系数", re.I)
HEAD_CI_RE = re.compile(r"(?:(?P<level>9[059](?:\.\d)?)\s*%)?\s*(?:CI|C\.I\.|置信区间)", re.I)
HEAD_P_RE = re.compile(r"^\s*[Pp]\s*(?:值|-?\s*value)?\s*$")
HEAD_SKIP_RE = re.compile(r"可信区间|credible|CrI|trend|趋势|interaction|交互|adjusted\s*p|校正\s*P", re.I)


def _p_cell(text):
    m = re.match(r"^\s*(?:[Pp]\s*)?(<=|>=|=|<|>|≤|≥)?\s*(0?\.\d+|1(?:\.0+)?|0)\s*[*†‡]*\s*$", _normalize(text or ""))
    if not m:
        return None
    cmp_ = {"≤": "<=", "≥": ">=", None: "="}.get(m.group(1), m.group(1))
    return cmp_, float(m.group(2)), (len(m.group(2).split(".", 1)[1]) if "." in m.group(2) else 0)


def check_table_intervals(rich_tables, source_label):
    findings = []
    for t in rich_tables or []:
        grid = [[_normalize(c) for c in row] for row in _texts(t)]
        if len(grid) < 2:
            continue
        context = " ".join([t.get("caption", ""), t.get("notes", "")])
        if SKIP_CONTEXT_RE.search(context):
            continue
        ncols = max(len(r) for r in grid)
        header_rows = 0
        for row in grid[:3]:
            if any(CELL_EST_CI_RE.match(c or "") or CELL_CI_RE.match(c or "") for c in row[1:]):
                break
            header_rows += 1
        if not header_rows or header_rows >= len(grid):
            continue
        heads = [" ".join(grid[r][c] for r in range(header_rows) if c < len(grid[r]) and grid[r][c]) for c in range(ncols)]
        if not any(HEAD_MEASURE_RE.search(h) for h in heads) and not CONTEXT_MEASURE_RE.search(context):
            continue
        p_cols = [c for c, h in enumerate(heads) if HEAD_P_RE.match(h)]
        pairs = []  # (estimate column, ci column or None, level, measure)
        for c, h in enumerate(heads):
            if c == 0 or HEAD_SKIP_RE.search(h):
                continue
            measure = HEAD_MEASURE_RE.search(h) or (None if OTHER_MEASURE_HEAD_RE.search(h) else CONTEXT_MEASURE_RE.search(context))
            level_m = HEAD_CI_RE.search(h)
            level = float(level_m.group("level")) if level_m and level_m.group("level") else 95.0
            if measure and HEAD_CI_RE.search(h):
                pairs.append((c, None, level, measure.group(0)))  # "OR (95% CI)" in one column
            elif measure and c + 1 < ncols and HEAD_CI_RE.search(heads[c + 1]) and not HEAD_MEASURE_RE.search(heads[c + 1]):
                level_m = HEAD_CI_RE.search(heads[c + 1])
                level = float(level_m.group("level")) if level_m.group("level") else 95.0
                pairs.append((c, c + 1, level, measure.group(0)))
        for est_col, ci_col, level, measure in pairs:
            p_col = next((pc for pc in p_cols if pc > (ci_col or est_col)), None)
            for r in range(header_rows, len(grid)):
                row = grid[r]
                if est_col >= len(row):
                    continue
                if ci_col is None:
                    m = CELL_EST_CI_RE.match(row[est_col] or "")
                    if not m:
                        continue
                    est_tok, lo_tok, hi_tok = m.group("est"), m.group("lo"), m.group("hi")
                else:
                    m1 = CELL_NUM_RE.match(row[est_col] or "")
                    m2 = CELL_CI_RE.match(row[ci_col] or "") if ci_col < len(row) else None
                    if not (m1 and m2):
                        continue
                    est_tok, lo_tok, hi_tok = m1.group("est"), m2.group("lo"), m2.group("hi")
                if est_tok == "1" and lo_tok == hi_tok:
                    continue  # reference category "1.00 (ref)"
                p_info = _p_cell(row[p_col]) if p_col is not None and p_col < len(row) else None
                where = _tlabel(source_label, t, r, est_col) + (f" {row[0]}" if row and row[0] else "")
                findings += check_interval(measure, est_tok, lo_tok, hi_tok, level, p_info, where, context=context)
    return findings


def check_intervals(text, rich_tables, source_label):
    return check_text_intervals(text, source_label) + check_table_intervals(rich_tables, source_label)
