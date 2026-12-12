# -*- coding: utf-8 -*-
"""Significance stars against the numbers beside them (zero dependencies).

Only tables whose note defines the stars are checked ("* p < 0.05, ** p < 0.01",
"***、**、* 分别表示在 1%、5%、10% 的水平上显著", "***, **, and * denote significance at the 1%, 5%
and 10% levels"). A table without such a note is skipped.

significance_star_mismatch (medium; high with three or more cells in one table):
  (a) a P column whose value contradicts the stars in the same row;
  (b) regression tables "0.123*** (0.045)" (or the bracket in the next row) when the note says the
      brackets hold standard errors or t/z values and an N / Observations / 观测值 row (or note) gives
      N >= 100; p is taken between the normal and a t(30) reading (t(10) with clustered errors), so
      only stars that no plausible df can justify are reported;
  (c) correlation tables with a stated N: p from r with df = N - 2.
correlation_matrix_invalid (medium): |r| > 1, a diagonal cell other than 1 (unless the note says
  the diagonal holds reliabilities / sqrt(AVE)), or mirrored cells that differ.

Leads for the author to re-check, not proof of misconduct.
"""

import math
import re

from stats_check import _texts, _tlabel, p_r, p_t, p_z

NUM = r"[-−–]?\s*(?:\d+(?:\.\d+)?|\.\d+)"
THRESH_SINGLE_RE = re.compile(r"(?<!\*)(\*{1,3})(?!\*)\s*(?:表示|代表|denotes?|indicates?|[:：=])?\s*[pP]\s*(?:值)?\s*(?:<|≤|<=|＜)\s*(0?\.\d+|1)")
LIST_SEP = r"\s*(?:[、,，;；/]\s*)?(?:和|及|与|and|or)?\s*"
THRESH_LIST_RE = re.compile(
    r"(?<!\*)(\*{1,3})" + LIST_SEP + r"(\*{1,3})(?:" + LIST_SEP + r"(\*{1,3}))?\s*(?:分别)?\s*(?:表示|代表|为|denote|indicate|represent|are)?[^%％]{0,40}?"
    r"(\d+(?:\.\d+)?)\s*[%％]" + LIST_SEP + r"(\d+(?:\.\d+)?)\s*[%％](?:" + LIST_SEP + r"(\d+(?:\.\d+)?)\s*[%％])?",
    re.I,
)
SE_NOTE_RE = re.compile(r"(?:括号|圆括号|\(\s*\))\s*(?:内|中|里)?\s*(?:的数字|数值)?\s*(?:为|是|表示)?\s*(?:稳健|聚类|异方差稳健)?\s*标准误|"
                        r"standard errors?\s*(?:are|is)?\s*(?:reported|shown|given)?\s*in\s*(?:parenthes|bracket)|"
                        r"\(\s*(?:robust\s+|clustered\s+)?standard errors?\s*\)|标准误\s*(?:在|位于)?\s*括号", re.I)
T_NOTE_RE = re.compile(r"(?:括号|圆括号)\s*(?:内|中|里)?\s*(?:的数字|数值)?\s*(?:为|是|表示)?\s*(?:t|z)\s*(?:值|统计量)|"
                       r"[tz][- ]?(?:statistics?|values?|stats?)\s*(?:are|is)?\s*(?:reported|shown|given)?\s*in\s*(?:parenthes|bracket)", re.I)
CLUSTER_RE = re.compile(r"聚类|cluster", re.I)
N_ROW_RE = re.compile(r"^\s*(?:N|n|Obs\.?|Observations?|No\.\s*of\s*obs\.?|观测值|观测数|观测值数|样本量|样本数|样本容量)\s*$", re.I)
N_TEXT_RE = re.compile(r"(?<![A-Za-z])(?:N|n)\s*[=＝]\s*(\d{2,7})|样本量\s*(?:为|=|＝)?\s*(\d{2,7})|(\d{2,7})\s*(?:名|例|个)\s*(?:被试|样本|受访者|学生|员工)")
COEF_CELL_RE = re.compile(r"^\s*(?P<coef>" + NUM + r")\s*(?P<stars>\*{0,3})\s*(?:[(\[]\s*(?P<se>" + NUM + r")\s*[)\]])?\s*$")
BRACKET_CELL_RE = re.compile(r"^\s*[(\[]\s*(?P<se>" + NUM + r")\s*[)\]]\s*$")
P_HEAD_RE = re.compile(r"^\s*(?:[Pp]|Sig\.?|显著性)\s*(?:值|-?\s*value)?\s*$")
P_CELL_RE = re.compile(r"^\s*(?:[Pp]\s*)?(<=|>=|=|<|>|≤|≥|＜|＞)?\s*(0?\.\d+|1(?:\.0+)?|0)\s*$")
STARRED_RE = re.compile(r"^\s*" + NUM + r"\s*(\*{1,3})\s*$")
CORR_RE = re.compile(r"相关|correlation|Pearson|Spearman", re.I)
DIAG_NOTE_RE = re.compile(r"对角线|diagonal|Cronbach|α|alpha|AVE|信度|平方根|reliabilit", re.I)
ROW_INDEX_RE = re.compile(r"^\s*[(（]?(\d{1,2})[)）.、．]?\s*\S*")
HEAD_INDEX_RE = re.compile(r"^\s*[(（]?(\d{1,2})[)）.．]?\s*$")
CORR_CELL_RE = re.compile(r"^\s*(?P<r>" + NUM + r")\s*(?P<stars>\*{0,3})\s*[a-c†‡]?\s*$")
DASH_RE = re.compile(r"^\s*(?:—|–|-|−|/)?\s*$")


def _clean(text):
    s = text or ""
    for a, b in (("（", "("), ("）", ")"), ("＝", "="), ("＜", "<"), ("−", "-"), ("–", "-"), ("＊", "*"), ("∗", "*"), ("\\*", "*"), ("$", "")):
        s = s.replace(a, b)
    s = re.sub(r"\^\s*\{?\s*(\*{1,3})\s*\}?", r"\1", s)  # LaTeX 0.12^{***}
    return s


def _num(token):
    return float(token.replace(" ", "").replace("−", "-").replace("–", "-"))


def _half(token):
    token = token.replace(" ", "")
    return 0.5 * 10 ** -(len(token.split(".", 1)[1]) if "." in token else 0)


def star_thresholds(text):
    """{1: 0.10, 2: 0.05, 3: 0.01} from a table note, or {} when the note does not define stars."""
    s = _clean(text)
    found = {}
    for m in THRESH_SINGLE_RE.finditer(s):
        found[len(m.group(1))] = float(m.group(2))
    if not found:
        for m in THRESH_LIST_RE.finditer(s):
            stars = [g for g in m.groups()[:3] if g]
            levels = [float(g) / 100 for g in m.groups()[3:] if g]
            if len(stars) != len(levels) or len(stars) < 2:
                continue
            for star, level in zip(stars, levels):
                found[len(star)] = level
            break
    if len(found) < 1:
        return {}
    ordered = sorted(found)
    # more stars must mean a smaller threshold; anything else is a note we do not understand
    if any(found[a] <= found[b] for a, b in zip(ordered, ordered[1:])):
        return {}
    return found


def _claimed(stars, thresholds):
    """(upper, lower): the p interval the stars claim; None for an open side."""
    levels = sorted(thresholds)
    if stars and stars not in thresholds:
        return None
    upper = thresholds[stars] if stars else None
    above = [k for k in levels if k > stars]
    lower = thresholds[above[0]] if above else None
    if not stars:
        lower = thresholds[levels[0]]  # no star: p >= the loosest threshold
    return upper, lower


def _mismatch(p_lo, p_hi, stars, thresholds):
    """'over' (more stars than p allows), 'under' (fewer stars than p deserves) or None."""
    claimed = _claimed(stars, thresholds)
    if claimed is None:
        return None
    upper, lower = claimed
    if upper is not None and p_lo >= upper:
        return "over"
    if lower is not None and p_hi < lower:
        return "under"
    return None


def _table_text(t, grid):
    note_rows = [" ".join(row) for row in grid if row and re.match(r"^\s*(?:注|Notes?|说明|\*)", row[0] or "")]
    return " ".join([t.get("caption", ""), t.get("notes", "")] + note_rows)


def _table_n(grid, text, col=None):
    for row in grid:
        if row and N_ROW_RE.match(row[0] or ""):
            cells = [row[col]] if col is not None and col < len(row) else row[1:]
            for cell in cells:
                m = re.match(r"^\s*([\d,]{2,9})\s*$", cell or "")
                if m:
                    return int(m.group(1).replace(",", ""))
    m = N_TEXT_RE.search(text)
    if m:
        return int(next(g for g in m.groups() if g))
    return None


def _finding(kind, cells, t, source_label, thresholds, explanation, extra=None):
    stat = {"cells": cells[:12], "count": len(cells), "thresholds": {("*" * k): v for k, v in sorted(thresholds.items())}}
    stat.update(extra or {})
    return {
        "type": kind, "severity": "high" if len(cells) >= 3 else "medium",
        "location": _tlabel(source_label, t), "stat": stat, "explanation": explanation,
    }


def _regression_cells(t, grid, thresholds, mode, n, clustered):
    df_low = 10 if clustered else 30
    out = []
    for r, row in enumerate(grid):
        for c in range(1, len(row)):
            m = COEF_CELL_RE.match(_clean(row[c]))
            if not m:
                continue
            coef_tok, bracket_tok = m.group("coef"), m.group("se")
            if bracket_tok is None:
                nxt = grid[r + 1] if r + 1 < len(grid) else None
                b = BRACKET_CELL_RE.match(_clean(nxt[c])) if nxt and c < len(nxt) else None
                if not b:
                    continue
                bracket_tok = b.group("se")
            coef, bracket = abs(_num(coef_tok)), abs(_num(bracket_tok))
            hc, hb = _half(coef_tok), _half(bracket_tok)
            if mode == "se":
                if bracket - hb <= 0:
                    continue
                z_max = (coef + hc) / (bracket - hb)
                z_min = max(0.0, coef - hc) / (bracket + hb)
            else:
                z_max, z_min = bracket + hb, max(0.0, bracket - hb)
            p_lo, p_hi = p_z(z_max), p_t(z_min, df_low)
            stars = len(m.group("stars"))
            kind = _mismatch(p_lo, p_hi, stars, thresholds)
            if kind:
                out.append({"row": r + 1, "column": c + 1, "label": (row[0] or "")[:30], "cell": f"{coef_tok}{'*' * stars} ({bracket_tok})",
                            "pRange": [round(p_lo, 4), round(p_hi, 4)], "problem": "星号多标" if kind == "over" else "星号少标", "n": n})
    return out


def _p_column_cells(t, grid, thresholds):
    heads = grid[0]
    p_cols = [c for c, h in enumerate(heads) if c > 0 and P_HEAD_RE.match(h or "")]
    if not p_cols:
        return []
    pc = p_cols[0]
    out = []
    for r in range(1, len(grid)):
        row = grid[r]
        if pc >= len(row):
            continue
        pm = P_CELL_RE.match(_clean(row[pc]))
        starred = [(c, STARRED_RE.match(_clean(row[c]))) for c in range(1, len(row)) if c != pc]
        starred = [(c, m) for c, m in starred if m]
        if not pm or not starred:
            continue
        cmp_ = {"≤": "<=", "≥": ">=", "＜": "<", "＞": ">", None: "="}.get(pm.group(1), pm.group(1))
        p, half = float(pm.group(2)), _half(pm.group(2))
        if cmp_ == "=":
            p_lo, p_hi = max(0.0, p - half), p + half
        elif cmp_ in ("<", "<="):
            p_lo, p_hi = 0.0, p
        else:
            p_lo, p_hi = p, 1.0
        stars = max(len(m.group(1)) for _c, m in starred)
        kind = _mismatch(p_lo, p_hi, stars, thresholds)
        if kind:
            out.append({"row": r + 1, "column": pc + 1, "label": (row[0] or "")[:30], "cell": f"{'*' * stars} / P {cmp_} {pm.group(2)}",
                        "problem": "星号多标" if kind == "over" else "星号少标"})
    return out


def _correlation_matrix(grid):
    """{(i, j): (token, stars, row, col)} for the numbered matrix part of a correlation table, plus diagonal cells."""
    header = grid[0]
    col_index = {c: int(HEAD_INDEX_RE.match(h).group(1)) for c, h in enumerate(header) if c > 0 and HEAD_INDEX_RE.match(h or "")}
    if len(col_index) < 2:
        return {}, {}
    cells, diag = {}, {}
    for r in range(1, len(grid)):
        row = grid[r]
        m = ROW_INDEX_RE.match(row[0] or "") if row else None
        if not m or not re.match(r"^\s*[(（]?\d{1,2}[)）.、．]", row[0] or ""):
            continue
        i = int(m.group(1))
        for c, j in col_index.items():
            if c >= len(row):
                continue
            text = _clean(row[c])
            if i == j:
                diag[(i, j)] = (text.strip(), r, c)
                continue
            cm = CORR_CELL_RE.match(text)
            if cm:
                cells[(i, j)] = (cm.group("r").replace(" ", ""), len(cm.group("stars")), r, c)
    return cells, diag


def check_star_tables(rich_tables, source_label):
    findings = []
    for t in rich_tables or []:
        grid = [[_clean(c) for c in row] for row in _texts(t)]
        if len(grid) < 2:
            continue
        text = _table_text(t, grid)
        thresholds = star_thresholds(text)
        is_corr = bool(CORR_RE.search(" ".join([t.get("caption", ""), " ".join(grid[0])])))

        if is_corr:
            cells, diag = _correlation_matrix(grid)
            bad = []
            for (i, j), (tok, _stars, r, c) in cells.items():
                if abs(_num(tok)) > 1:
                    bad.append({"row": r + 1, "column": c + 1, "cell": tok, "problem": "|r| > 1"})
            if not DIAG_NOTE_RE.search(text):
                for (i, _j), (tok, r, c) in diag.items():
                    if tok and not DASH_RE.match(tok) and not re.match(r"^\s*1(?:\.0+)?\s*$", tok):
                        bad.append({"row": r + 1, "column": c + 1, "cell": tok, "problem": "对角线不是 1"})
            for (i, j), (tok, _s, r, c) in cells.items():
                other = cells.get((j, i))
                if i < j and other and abs(_num(tok) - _num(other[0])) > _half(tok) + _half(other[0]) + 1e-9:
                    bad.append({"row": r + 1, "column": c + 1, "cell": f"{tok} vs {other[0]}", "problem": "对称位置的相关系数不同"})
            if bad:
                findings.append({
                    "type": "correlation_matrix_invalid", "severity": "medium", "location": _tlabel(source_label, t),
                    "stat": {"cells": bad[:12], "count": len(bad)},
                    "explanation": "相关矩阵在数学上不成立：相关系数绝对值不能超过 1，对角线应为 1（或留空/—），对称位置的两个值应相同。"
                                   "多为抄错数字或把别的统计量填进了矩阵；对角线放的是信度或 AVE 平方根时请在表注说明。",
                })
            n = _table_n(grid, text)
            if thresholds and n and n > 3:
                wrong = []
                for (i, j), (tok, stars, r, c) in cells.items():
                    value = abs(_num(tok))
                    if value >= 1:
                        continue
                    h = _half(tok)
                    p_lo, p_hi = p_r(min(value + h, 0.999999), n - 2), p_r(max(value - h, 0.0), n - 2)
                    kind = _mismatch(p_lo, p_hi, stars, thresholds)
                    if kind:
                        wrong.append({"row": r + 1, "column": c + 1, "cell": f"{tok}{'*' * stars}", "pRange": [round(p_lo, 4), round(p_hi, 4)],
                                      "problem": "星号多标" if kind == "over" else "星号少标"})
                if wrong:
                    findings.append(_finding(
                        "significance_star_mismatch", wrong, t, source_label, thresholds,
                        f"按 N = {n}（df = N − 2）由相关系数重算 p，与星号表示的显著性水平不符（已考虑 r 的四舍五入）。"
                        "请核对 N 是否为该相关的实际样本量（缺失值成对删除时 N 会变小），以及星号或数字是否抄错。",
                        {"n": n, "test": "r"}))
            continue

        if not thresholds:
            continue
        wrong = _p_column_cells(t, grid, thresholds)
        if wrong:
            findings.append(_finding(
                "significance_star_mismatch", wrong, t, source_label, thresholds,
                "同一行的 P 值与星号表示的显著性水平不符。请核对星号或 P 值哪一个抄错了。", {"test": "P column"}))
            continue
        mode = "se" if SE_NOTE_RE.search(text) else "t" if T_NOTE_RE.search(text) else None
        n = _table_n(grid, text)
        if not mode or not n or n < 100:
            continue
        wrong = _regression_cells(t, grid, thresholds, mode, n, bool(CLUSTER_RE.search(text)))
        if wrong:
            findings.append(_finding(
                "significance_star_mismatch", wrong, t, source_label, thresholds,
                ("按系数 / 标准误" if mode == "se" else "按括号里的 t（z）值") + "重算的 p 与星号不符：正态近似和小自由度 t 分布都试过，"
                "并考虑了四舍五入，仍落在星号所示区间之外。请核对星号、系数或括号里的数是否抄错，以及表注写的括号内容是否属实。",
                {"n": n, "brackets": "standard error" if mode == "se" else "t/z value"}))
    return findings
