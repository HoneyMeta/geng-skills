"""Regression and ANOVA tables (v1.7): recompute what the other cells of the same row already fix.

- Regression rows (logistic / Cox / linear): Wald = (B/SE)², t or z = B/SE, Exp(B) / OR / HR = e^B,
  95% CI = exp(B ± 1.96·SE), and P from the Wald (df = 1) or from t (between df = 10 and df = ∞).
- One-way / factorial ANOVA tables: MS = SS/df, F = MS / MS(error), P from F(df, df_error),
  and for one-way tables SS and df of the total row.
- Effect-only tables (v1.9; e.g. "Type III" tables that list the effects but no error row): only MS = SS/df,
  since F and P need the error term. Tables with several error rows (repeated measures) stay skipped.

Every recomputation uses the rounding interval of each input plus 2 % slack, so only clear disagreements are
reported. Findings: regression_row_inconsistent, anova_table_inconsistent.
"""
import math
import re

import stats_check

SLACK = 0.02
NUM_RE = re.compile(r"^\s*([-−–]?\d+(?:\.\d+)?)\s*[*†‡a-c]*\s*$")
CI_RE = re.compile(r"^\s*[(（\[]?\s*([-−]?\d+(?:\.\d+)?)\s*(?:~|～|-|–|—|,|，|to)\s*([-−]?\d+(?:\.\d+)?)\s*[)）\]]?\s*$")

B_HEAD_RE = re.compile(r"^(?:B|b|回归系数|系数|coef(?:ficient)?s?|estimate|估计值|偏回归系数)$", re.I)
BETA_HEAD_RE = re.compile(r"^(?:β|beta|标准化(?:回归)?系数|标准化β|standardi[sz]ed\s*(?:β|beta|coefficient))$", re.I)
SE_HEAD_RE = re.compile(r"^(?:SE|S\.E\.?|s\.e\.?|std\.?\s*err(?:or)?|standard\s+error|标准误|SE值|sx̄?)$", re.I)
WALD_HEAD_RE = re.compile(r"^(?:wald(?:\s*(?:χ\s*2|χ²|chi-?square))?|wald\s*值|wald\s*χ2值)$", re.I)
T_HEAD_RE = re.compile(r"^t(?:\s*值|\s*[-‐]?\s*(?:values?|ratio|statistics?|stat\.?))?$", re.I)
Z_HEAD_RE = re.compile(r"^[zZ]\s*值?$")
OR_HEAD_RE = re.compile(r"^(?:OR|HR|RR|exp\s*\(\s*(?:B|β)\s*\)|e\s*\^?\s*(?:B|β))(?:\s*值)?$", re.I)
CI_HEAD_RE = re.compile(r"95\s*%\s*CI|95\s*%\s*置信区间|95\s*%\s*可信区间|置信区间|confidence\s+interval", re.I)
P_HEAD_RE = re.compile(r"^(?:P|p)\s*(?:值|[-‐]?\s*value)?$|^sig\.?$|^显著性$|^Pr\s*\(|^(?:Prob|Pr)\s*>\s*\|?\s*[tFzp]\s*\|?$|^Wald\s+p[-‐]?\s*value$", re.I)

SS_HEAD_RE = re.compile(r"^(?:SS|平方和|离均差平方和|sum\s+of\s+squares|type\s+III\s+(?:SS|sum\s+of\s+squares)|III\s*[类型]平方和)$", re.I)
DF_HEAD_RE = re.compile(r"^(?:df\.?|d\.f\.?|degrees?\s+of\s+freedom|num(?:erator)?\s*df|自由度|ν|v)$", re.I)
MS_HEAD_RE = re.compile(r"^(?:MS|均方|mean\s+squares?)$", re.I)
F_HEAD_RE = re.compile(r"^F(?:\s*值|\s*[-‐]?\s*(?:values?|ratio|tests?|statistics?))?$", re.I)
ERROR_ROW_RE = re.compile(r"组内|误差|残差|error|within|residual", re.I)
TOTAL_ROW_RE = re.compile(r"^(?:总计|总变异|合计|总和|总|total|cor(?:rected)?\.?\s+total|校正的总计|总离差)$", re.I)
MODEL_ROW_RE = re.compile(r"^(?:model|regression|模型|回归)$", re.I)
LACK_OF_FIT_RE = re.compile(r"lack[\s\-‐]*of[\s\-‐]*fit|失拟", re.I)
PURE_ERROR_RE = re.compile(r"pure\s+error|纯误差|净误差", re.I)


def _head_row(grid):
    """Header texts per column. SPSS prints two header rows ("Unstandardized Coefficients" over "B", "Std. Error"):
    when the second row holds no number, its cell names the column and the first row is only the group title."""
    head = list(grid[0])
    if len(grid) > 2 and not any(_num(c) for c in grid[1]) and any((c or "").strip() for c in grid[1][1:]):
        second = grid[1]
        head = [(second[c] if c < len(second) and (second[c] or "").strip() else head[c]) for c in range(len(head))]
        return head, 2
    return head, 1
INTERCEPT_RE = re.compile(r"截距|常数|intercept|constant", re.I)


def _strip_head(h):
    h = re.sub(r"[（(][^()（）]*[)）]$", "", (h or "").strip())
    return re.sub(r"\s+", " ", h).strip()


def _num(cell):
    m = NUM_RE.match(cell or "")
    if not m:
        return None
    tok = m.group(1).replace("−", "-").replace("–", "-")
    dec = len(tok.split(".", 1)[1]) if "." in tok else 0
    return float(tok), 0.5 * 10 ** -dec


def _widen(lo, hi):
    return lo - SLACK * abs(lo), hi + SLACK * abs(hi)


def _fits(value_half, lo, hi):
    v, h = value_half
    lo, hi = _widen(lo, hi)
    return v + h >= lo and v - h <= hi


def _ratio_range(b, se):
    """Range of |B|/SE over the rounding intervals of B and SE."""
    (bv, bh), (sv, sh) = b, se
    s_lo, s_hi = max(sv - sh, 1e-12), sv + sh
    b_lo, b_hi = max(abs(bv) - bh, 0.0), abs(bv) + bh
    return b_lo / s_hi, b_hi / s_lo


def _find(head, pattern):
    return [c for c, h in enumerate(head) if pattern.match(_strip_head(h))]


def _regression_columns(head):
    cols = {}
    for key, pat in (("b", B_HEAD_RE), ("beta", BETA_HEAD_RE), ("se", SE_HEAD_RE), ("wald", WALD_HEAD_RE),
                     ("t", T_HEAD_RE), ("z", Z_HEAD_RE), ("or", OR_HEAD_RE), ("p", P_HEAD_RE)):
        found = _find(head, pat)
        if len(found) == 1:
            cols[key] = found[0]
        elif len(found) > 1:
            return None  # two coefficient blocks side by side (models 1 and 2): too ambiguous
    ci = [c for c, h in enumerate(head) if CI_HEAD_RE.search(h or "")]
    if len(ci) == 1:
        cols["ci"] = ci[0]
    if "se" not in cols:
        return None
    if "b" not in cols:
        # "β" alone is the raw coefficient only in logistic / Cox tables (with Wald or OR); in a linear table it is standardised
        if "beta" in cols and ("wald" in cols or "or" in cols):
            cols["b"] = cols["beta"]
        else:
            return None
    if not any(k in cols for k in ("wald", "t", "z", "or")):
        return None
    return cols


def _check_regression(t, grid, source_label, chi_square_pvalue, alpha=0.05):
    head, first = _head_row(grid)
    cols = _regression_columns(head)
    if not cols and first == 2:  # the second row was a section title, not a header
        head, first = list(grid[0]), 1
        cols = _regression_columns(head)
    if not cols:
        return [], False
    bad_rows = []
    for r in range(first, len(grid)):
        row = grid[r]
        get = lambda key: _num(row[cols[key]]) if key in cols and cols[key] < len(row) else None  # noqa: E731
        b, se = get("b"), get("se")
        if b is None or se is None or se[0] <= 0:
            continue
        z_lo, z_hi = _ratio_range(b, se)
        issues, flip = [], False
        w = get("wald")
        if w is not None and not _fits(w, z_lo ** 2, z_hi ** 2):
            issues.append({"cell": "Wald", "reported": w[0], "recomputed": round((b[0] / se[0]) ** 2, 3)})
        for key, name in (("t", "t"), ("z", "z")):
            v = get(key)
            if v is not None and not _fits((abs(v[0]), v[1]), z_lo, z_hi):
                issues.append({"cell": name, "reported": v[0], "recomputed": round(b[0] / se[0], 3)})
        o = get("or")
        if o is not None:
            lo, hi = math.exp(b[0] - b[1]), math.exp(b[0] + b[1])
            if not _fits(o, lo, hi):
                issues.append({"cell": "OR/Exp(B)", "reported": o[0], "recomputed": round(math.exp(b[0]), 3)})
        if "ci" in cols and "or" in cols and cols["ci"] < len(row):
            m = CI_RE.match(row[cols["ci"]] or "")
            if m:
                bounds = []
                for g in (1, 2):
                    tok = m.group(g).replace("−", "-")
                    bounds.append((float(tok), 0.5 * 10 ** -(len(tok.split(".", 1)[1]) if "." in tok else 0)))
                (bv, bh), (sv, sh) = b, se
                lows = [math.exp(bb - 1.96 * ss) for bb in (bv - bh, bv + bh) for ss in (sv - sh, sv + sh)]
                highs = [math.exp(bb + 1.96 * ss) for bb in (bv - bh, bv + bh) for ss in (sv - sh, sv + sh)]
                if not _fits(bounds[0], min(lows), max(lows)) or not _fits(bounds[1], min(highs), max(highs)):
                    issues.append({"cell": "95%CI", "reported": row[cols["ci"]].strip(),
                                   "recomputed": "%.3f~%.3f" % (math.exp(bv - 1.96 * sv), math.exp(bv + 1.96 * sv))})
        pc = stats_check._p_cell(row[cols["p"]]) if "p" in cols and cols["p"] < len(row) else None
        if pc:
            cmp_, p, pdec = pc
            if "t" in cols and "wald" not in cols:
                p_lo, p_hi = stats_check.p_z(z_hi), stats_check.p_t(z_lo, 10)
            else:
                p_lo, p_hi = chi_square_pvalue(z_hi ** 2, 1), chi_square_pvalue(z_lo ** 2, 1)
            if not stats_check._consistent(p_lo, p_hi, cmp_, p, pdec) and not stats_check.small_p_gap(p_lo, p_hi, cmp_, p):
                issues.append({"cell": "P", "reported": f"P {cmp_} {p:g}", "recomputedRange": [round(p_lo, 6), round(p_hi, 6)]})
                claimed_sig = cmp_ in ("<", "<=", "=") and p <= alpha
                flip = (claimed_sig and p_lo >= alpha) or (cmp_ in ("=", ">", ">=") and p > alpha and p_hi < alpha)
        if issues:
            bad_rows.append((r, row[0] if row else "", issues, flip))
    findings = []
    many = len(bad_rows) >= 3
    for r, label, issues, flip in bad_rows:
        cells = "、".join(i["cell"] for i in issues)
        findings.append({
            "type": "regression_row_inconsistent",
            "severity": "high" if flip or many else "medium",
            "location": stats_check._tlabel(source_label, t, r) + (f" {label}" if label else ""),
            "stat": {"variable": label, "B": _num(grid[r][cols["b"]])[0], "SE": _num(grid[r][cols["se"]])[0],
                     "issues": issues, "significanceFlip": flip, "rowsInconsistentInTable": len(bad_rows)},
            "explanation": (f"按同一行的回归系数和标准误重算，{cells} 对不上（Wald=(B/SE)²，t 或 z=B/SE，OR=e^B，"
                            "95%CI=exp(B±1.96·SE)，已考虑每个数字的四舍五入并留 2% 余量）。"
                            + ("重算后 α=0.05 的显著性结论与报告相反。" if flip else "")
                            + ("同一张表里有 3 行及以上对不上。" if many else "")
                            + "请对照统计软件的原始输出复核；若表中是标准化系数或稳健标准误，请在表注说明。"),
        })
    return findings, True


def _anova_columns(head):
    cols = {}
    for key, pat in (("ss", SS_HEAD_RE), ("df", DF_HEAD_RE), ("ms", MS_HEAD_RE), ("f", F_HEAD_RE), ("p", P_HEAD_RE)):
        found = _find(head, pat)
        if len(found) == 1:
            cols[key] = found[0]
    if "df" not in cols or "f" not in cols or ("ss" not in cols and "ms" not in cols):
        return None
    return cols


def _check_anova(t, grid, source_label, alpha=0.05):
    head, first = _head_row(grid)
    cols = _anova_columns(head)
    if not cols and first == 2:
        cols = _anova_columns(grid[0])
    if not cols:
        return [], False
    rows = [(r, grid[r]) for r in range(1, len(grid)) if grid[r]]
    errors = [(r, row) for r, row in rows if ERROR_ROW_RE.search(row[0] or "")]
    # response-surface tables (Design-Expert): Model, its terms, Residual, Lack of Fit, Pure Error, Cor Total.
    # Every term is tested against the Residual; Lack of Fit against Pure Error; Total = Model + Residual.
    lof = [(r, row) for r, row in rows if LACK_OF_FIT_RE.search(row[0] or "")]
    pure = [(r, row) for r, row in errors if PURE_ERROR_RE.search(row[0] or "")]
    rsm = len(pure) == 1 and len(errors) == 2
    if rsm:
        errors = [e for e in errors if e[0] != pure[0][0]]

    def get(row, key):
        return _num(row[cols[key]]) if key in cols and cols[key] < len(row) else None

    if not errors:
        return _check_effect_only(t, rows, cols, get, source_label)
    if len(errors) != 1:
        return [], False  # repeated-measures tables have several error terms
    er, erow = errors[0]

    df_err = get(erow, "df")
    if df_err is None or df_err[0] <= 0:
        return [], False
    ms_err = get(erow, "ms")
    ss_err = get(erow, "ss")
    if ms_err is None and ss_err is not None:
        ms_err = (ss_err[0] / df_err[0], ss_err[1] / df_err[0])
    issues = []
    effects = []
    flip = False
    for r, row in rows:
        if r == er or TOTAL_ROW_RE.match((row[0] or "").strip()) or INTERCEPT_RE.search(row[0] or ""):
            continue
        if PURE_ERROR_RE.search(row[0] or "") or LACK_OF_FIT_RE.search(row[0] or ""):
            continue
        df, ss, ms, f = get(row, "df"), get(row, "ss"), get(row, "ms"), get(row, "f")
        if df is None or df[0] <= 0:
            continue
        effects.append((r, row, df, ss))
        label = row[0]
        if ss is not None and ms is not None and not _fits(ms, (ss[0] - ss[1]) / df[0], (ss[0] + ss[1]) / df[0]):
            issues.append({"row": label, "cell": "MS", "reported": ms[0], "recomputed": round(ss[0] / df[0], 3)})
        num = ms if ms is not None else ((ss[0] / df[0], ss[1] / df[0]) if ss is not None else None)
        if f is not None and num is not None and ms_err is not None and ms_err[0] > 0:
            lo = max(num[0] - num[1], 0.0) / (ms_err[0] + ms_err[1])
            hi = (num[0] + num[1]) / max(ms_err[0] - ms_err[1], 1e-12)
            if not _fits(f, lo, hi):
                issues.append({"row": label, "cell": "F", "reported": f[0], "recomputed": round(num[0] / ms_err[0], 3)})
            pc = stats_check._p_cell(row[cols["p"]]) if "p" in cols and cols["p"] < len(row) else None
            if pc:
                cmp_, p, pdec = pc
                fv, fh = f
                p_lo = stats_check.p_f(fv + fh, df[0], df_err[0])
                p_hi = stats_check.p_f(max(fv - fh, 0.0), df[0], df_err[0])
                if not stats_check._consistent(p_lo, p_hi, cmp_, p, pdec) and not stats_check.small_p_gap(p_lo, p_hi, cmp_, p):
                    issues.append({"row": label, "cell": "P", "reported": f"P {cmp_} {p:g}",
                                   "recomputedRange": [round(p_lo, 6), round(p_hi, 6)]})
                    claimed_sig = cmp_ in ("<", "<=", "=") and p <= alpha
                    flip = flip or (claimed_sig and p_lo >= alpha)
    totals = [(r, row) for r, row in rows if TOTAL_ROW_RE.match((row[0] or "").strip())]
    models = [e for e in effects if MODEL_ROW_RE.match((e[1][0] or "").strip())]
    if len(models) == 1 and len(effects) > 1:
        effects = models  # Total = Model + Residual; the other rows are the terms inside the model
    if len(effects) == 1 and len(totals) == 1 and not any(INTERCEPT_RE.search(row[0] or "") for _r, row in rows):
        _r, trow = totals[0]
        (_er, _row, df_b, ss_b) = effects[0]
        df_t, ss_t = get(trow, "df"), get(trow, "ss")
        if df_t is not None and abs(df_t[0] - (df_b[0] + df_err[0])) > 1e-9:
            issues.append({"row": trow[0], "cell": "df", "reported": df_t[0], "recomputed": df_b[0] + df_err[0]})
        if ss_t is not None and ss_b is not None and ss_err is not None:
            half = ss_b[1] + ss_err[1]
            if not _fits(ss_t, ss_b[0] + ss_err[0] - half, ss_b[0] + ss_err[0] + half):
                issues.append({"row": trow[0], "cell": "SS", "reported": ss_t[0], "recomputed": round(ss_b[0] + ss_err[0], 3)})
    if not issues:
        return [], True
    where = "、".join(f"{i['row']} {i['cell']}" for i in issues[:6])
    return [{
        "type": "anova_table_inconsistent",
        "severity": "high" if flip or len(issues) >= 3 else "medium",
        "location": stats_check._tlabel(source_label, t),
        "stat": {"issues": issues, "dfError": df_err[0], "significanceFlip": flip},
        "explanation": (f"方差分析表内部对不上：{where}（MS=SS/df，F=MS/MS误差，P 按 F(df, df误差) 重算，"
                        "单因素表另核总计的 SS 与 df，已考虑四舍五入并留 2% 余量）。"
                        + ("重算后 α=0.05 的显著性结论与报告相反。" if flip else "")
                        + "请对照统计软件的原始输出复核。"),
    }], True


def _check_effect_only(t, rows, cols, get, source_label):
    """An ANOVA table without an error row (effects only): F and P cannot be recomputed, MS = SS/df can."""
    if "ss" not in cols or "ms" not in cols:
        return [], False
    issues, checked = [], 0
    for _r, row in rows:
        df, ss, ms = get(row, "df"), get(row, "ss"), get(row, "ms")
        if df is None or ss is None or ms is None or df[0] <= 0 or df[0] != int(df[0]):
            continue
        checked += 1
        if not _fits(ms, (ss[0] - ss[1]) / df[0], (ss[0] + ss[1]) / df[0]):
            issues.append({"row": row[0], "cell": "MS", "reported": ms[0], "recomputed": round(ss[0] / df[0], 3)})
    if checked < 2:
        return [], False  # one row with SS, df and MS is too little to call this an ANOVA table
    if not issues:
        return [], True
    where = "、".join(f"{i['row']} {i['cell']}" for i in issues[:6])
    return [{
        "type": "anova_table_inconsistent",
        "severity": "medium",
        "location": stats_check._tlabel(source_label, t),
        "stat": {"issues": issues, "effectOnly": True, "rowsChecked": checked},
        "explanation": (f"方差分析表内部对不上：{where}（均方应等于平方和除以自由度，已考虑四舍五入并留 2% 余量）。"
                        "这张表没有误差行，F 和 P 无法重算，只核了均方。请对照统计软件的原始输出复核。"),
    }], True


def check_model_tables(rich_tables, source_label, chi_square_pvalue):
    """Returns (findings, number of regression / ANOVA tables read)."""
    findings, checked = [], 0
    for t in rich_tables or []:
        grid = stats_check._texts(t)
        if len(grid) < 2:
            continue
        found, read = _check_regression(t, grid, source_label, chi_square_pvalue)
        if not read:
            found, read = _check_anova(t, grid, source_label)
        findings += found
        checked += int(read)
    return findings, checked
