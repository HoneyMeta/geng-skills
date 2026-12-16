# -*- coding: utf-8 -*-
"""Table arithmetic that must hold (offline, zero dependencies).

  count_percent_mismatch   26(57.8) / 26 (57.8%) / 26/45 (57.8%) that no plausible denominator gives
  table_total_mismatch     a 合计/总计/Total row or column that its addends do not add up to
  table_average_mismatch   a 平均/Average row or Avg column that is not the mean of its cells
  subgroup_sum_mismatch    "共120例，其中男58例、女60例", "120例…分为两组，每组各45例" in one sentence

plus a sample-size ledger (`findings.json["sampleSizes"]`) for the model to compare the n in the
abstract, methods, results and table headers. Whenever the layout is ambiguous (merged headers,
unknown n, mean ± SD cells, ranges) the check is skipped: missed detections, not false alarms.
"""

import re

COUNT_PCT_RE = re.compile(r"^\s*(\d+)\s*(?:/\s*(\d+)\s*)?[（(]\s*(\d+(?:\.\d+)?)\s*[%％]?\s*[)）]\s*$")
N_RE = re.compile(r"(?<![A-Za-z])[nN]\s*[=＝]\s*(\d{1,3}(?:[,，]\d{3})+(?!\d)|\d+)")


def _n_of(m):
    return int(re.sub(r"[,，]", "", m.group(1)))
PLAIN_RE = re.compile(r"^\s*([-+−]?\d+(?:,\d{3})*(?:\.\d+)?)\s*[%％]?\s*$")
MEAN_SD_RE = re.compile(r"±|\+/-|^\s*[-+]?\d+(?:\.\d+)?\s*[（(]\s*\d+(?:\.\d+)?\s*[)）]\s*$")
RANGE_RE = re.compile(r"\d\s*[-–~～至]\s*\d")
TOTAL_LABEL_RE = re.compile(r"^\s*(?:合\s*计|总\s*计|总\s*数|共\s*计|总\s*体|total|sum|overall|all)\s*[:：]?\s*(?:[（(][^)）]*[)）])?\s*$", re.I)
SUBTOTAL_LABEL_RE = re.compile(r"^\s*(?:小\s*计|subtotal)\s*[:：]?\s*$", re.I)
AVG_ROW_RE = re.compile(r"^\s*(?:平均(?:值)?|均值|average|avg\.?|mean)\s*$", re.I)
AVG_COL_RE = re.compile(r"^\s*(?:avg\.?|average|平均(?:值)?)\s*(?:[（(][^)）]*[)）])?\s*$", re.I)
WEIGHTED_RE = re.compile(r"weight|加权|macro|micro|几何|geometric|median|中位", re.I)
PCT_CONTEXT_RE = re.compile(r"[%％]|例\s*[（(]|构成|百分比|比例|率")
STAT_HEADER_RE = re.compile(r"^\s*(?:P|p)(?:\s*值|\s*-?\s*value)?\s*$|^\s*(?:t|F|Z|z|χ\s*2|χ²|X2|OR|HR|RR|β|r)\s*(?:值|/.*)?\s*$|"
                            r"95\s*%|CI|置信|均值|均数|mean|SD|标准差|中位|median|统计量|检验", re.I)
MULTI_SELECT_RE = re.compile(r"多选|可多选|多项选择|不定项|multiple[\s-]+(?:choice|responses?|selections?|answers?)|multi-?select|check\s+all|select\s+all", re.I)
ANOVA_HEADER_RE = re.compile(r"^(?:SS|MS|df|d\.f\.|平方和|均方|自由度|sum\s+of\s+squares?|mean\s+squares?|degrees?\s+of\s+freedom|"
                             r"F\s*(?:值|-?\s*value)?)\.?$", re.I)
NO_SUM_HEADER_RE = re.compile(r"率|比|[%％]|rate|ratio|proportion|percent", re.I)


def _num(text):
    m = PLAIN_RE.match(text or "")
    if not m:
        return None, 0
    raw = m.group(1).replace(",", "").replace("−", "-")
    return float(raw), (len(raw.split(".", 1)[1]) if "." in raw else 0)


def _count_part(text):
    m = COUNT_PCT_RE.match(text or "")
    return (int(m.group(1)), 0) if m else (None, 0)


def _value(text):
    """(value, decimals, kind) for a plain number or the count of 'count(pct)'; kind None when not summable."""
    t = (text or "").strip()
    if not t or t in ("-", "—", "–", "/"):
        return None, 0, "blank"
    c, d = _count_part(t)
    if c is not None:
        return float(c), 0, "count"
    if MEAN_SD_RE.search(t) or RANGE_RE.search(t.lstrip("-−")):
        return None, 0, None
    v, d = _num(t)
    return (v, d, "plain") if v is not None else (None, 0, None)


def _grid(t):
    return [[("" if cell.get("spanCopy") else cell.get("text", "")) for cell in row] for row in t.get("rows", [])]


def _is_data_row(row):
    return any(_value(c)[2] in ("count", "plain") or MEAN_SD_RE.search(c or "") for c in row[1:])


def _header_rows(grid):
    for i, row in enumerate(grid):
        if _is_data_row(row) and not TOTAL_LABEL_RE.match(row[0] if row else ""):
            return i
    return len(grid)


def _col_header(grid, h, c):
    return " ".join(grid[r][c] for r in range(h) if c < len(grid[r]) and grid[r][c])


def _table_label(source_label, t):
    s = "%s#表%d" % (source_label, t.get("index", 0) + 1)
    if t.get("name"):
        s += "(%s)" % t["name"]
    return s


def _fits(count, n, pct, decimals):
    if n <= 0:
        return False
    value = count / n * 100.0
    unit = 10 ** -decimals
    return abs(value - pct) <= unit / 2 + 1e-9 or 0 <= value - pct < unit  # rounded or truncated


def check_count_percent(t, source_label):
    grid = _grid(t)
    if len(grid) < 2:
        return []
    h = _header_rows(grid)
    ncols = max(len(r) for r in grid)
    col_n = {}
    for c in range(ncols):
        m = N_RE.search(_col_header(grid, h, c))
        if m:
            col_n[c] = _n_of(m)
    for r in range(h, len(grid)):
        row = grid[r]
        if row and re.match(r"^\s*(?:n|N|例数|样本量|人数|样本数)\s*$", row[0]):
            for c in range(1, len(row)):
                v, _d = _num(row[c])
                if v is not None and v == int(v) and v > 0:
                    col_n.setdefault(c, int(v))
    total_n = sum(col_n.values()) if len(col_n) >= 2 else None
    caption = (t.get("caption") or "") + " " + " ".join(grid[r][c] for r in range(h) for c in range(len(grid[r])))
    bad = []
    checked = 0
    for r in range(h, len(grid)):
        row = grid[r]
        label = row[0] if row else ""
        # row percentages: every n(%) cell of the row fits the row total (the sum of the counts, or the largest
        # count when one of the cells is the total itself)
        row_cells = [COUNT_PCT_RE.match(cell or "") for cell in row[1:]]
        row_cells = [m for m in row_cells if m and not m.group(2) and int(m.group(1)) > 0]
        row_percent = False
        if len(row_cells) >= 2:
            counts = [int(m.group(1)) for m in row_cells]
            for row_total in (sum(counts), max(counts)):
                if all(_fits(int(m.group(1)), row_total, float(m.group(3)),
                             len(m.group(3).split(".", 1)[1]) if "." in m.group(3) else 0) for m in row_cells):
                    row_percent = True
        for c in range(1, len(row)):
            m = COUNT_PCT_RE.match(row[c] or "")
            if not m:
                continue
            if row_percent and not m.group(2):
                continue
            if m.group(2) and "%" not in row[c] and "％" not in row[c] and int(m.group(2)) > 0:
                ratio = int(m.group(1)) / int(m.group(2))
                rdec = len(m.group(3).split(".", 1)[1]) if "." in m.group(3) else 0
                if abs(ratio - float(m.group(3))) <= 10 ** -rdec:
                    continue  # "42/37 (1.14)": male/female with their ratio, not a count out of a denominator
            explicit = "%" in row[c] or "％" in row[c] or m.group(2)
            if not explicit and not PCT_CONTEXT_RE.search(label + " " + _col_header(grid, h, c) + " " + caption):
                continue  # "45 (12)" may be mean (SD)
            count, den, pct = int(m.group(1)), m.group(2), float(m.group(3))
            decimals = len(m.group(3).split(".", 1)[1]) if "." in m.group(3) else 0
            if pct > 100 or count == 0:
                continue
            if den:
                candidates = [int(den)]
            else:
                candidates = [n for n in (col_n.get(c), total_n) if n]
                if TOTAL_LABEL_RE.match(label) and total_n:
                    candidates.append(total_n)
            if not candidates:
                continue
            checked += 1
            if any(_fits(count, n, pct, decimals) for n in candidates):
                continue
            anchor = candidates[0]
            implied = [n for n in range(max(1, count), max(count + 1, int(anchor * 3) + 2)) if _fits(count, n, pct, decimals)]
            implied.sort(key=lambda n: abs(n - anchor))
            bad.append({"row": r + 1, "col": c + 1, "label": label[:40], "cell": row[c], "denominators": candidates,
                        "explicitDenominator": bool(den),
                        "recomputed": round(count / anchor * 100, decimals + 1), "impliedN": implied[:5],
                        "_fits": {n for n in implied if n <= anchor}, "_grain": 10 ** -decimals / (100 * count)})
    if not bad:
        return []
    # A smaller denominator (valid cases after missing values, a subgroup) explains a cell when it is at least 90% of
    # the column n, when it also fits another mismatched cell of the same row or column, or when it can hardly fit by chance:
    # near N the possible percentages 100*count/N lie 100*count/N^2 apart, so a wrong percentage printed to one unit
    # hits one of them with probability unit*N^2/(100*count). 2 (33.33) for N = 6: 0.2%; 60 (15.2) for N = 395: 100%.
    # Only unexplained cells count towards medium / high.
    def explained(b):
        if b["explicitDenominator"] or not b["_fits"]:
            return False
        return (max(b["_fits"]) >= 0.9 * b["denominators"][0] or min(b["_fits"]) ** 2 * b["_grain"] <= 0.1
                or any(b["_fits"] & other["_fits"] for other in bad if other is not b
                       and (other["col"] == b["col"] or other["row"] == b["row"])))

    hard = [b for b in bad if not explained(b)]
    for b in bad:
        del b["_fits"], b["_grain"]
    return [{
        "type": "count_percent_mismatch",
        "severity": "high" if len(hard) >= 3 else "medium" if hard else "low",
        "location": _table_label(source_label, t),
        "stat": {"cells": bad[:20], "mismatched": len(bad), "checked": checked, "unexplained": len(hard),
                 "smallerDenominatorFits": len(bad) - len(hard)},
        "explanation": ("表中“例数(百分比)”用该列的 n（或表头/合计的样本量）算不出报告的百分比（已考虑四舍五入和截尾）。"
                        + ("但每一处都能用一个更小的分母算出来（impliedN）：多半是按有效样本（去掉缺失值）或亚组人数计算的，"
                           "请在表注写明分母；如果这些变量没有缺失值，就是抄写错误。" if not hard else
                           "多为抄写或计算错误，也可能分母不是该组 n（如有缺失值）；请核对原始数据并在表注说明分母。")),
    }]


def _tolerance(values, decimals, total_decimals, integer_exact):
    if integer_exact:
        return 1e-9
    k = len(values)
    return k * 0.5 * 10 ** -decimals + 0.5 * 10 ** -total_decimals + 1e-9


def _sum_check(values, total, total_decimals, pct_column):
    nums = [v for v, _d in values]
    decimals = max([d for _v, d in values] + [0])
    integer_exact = not pct_column and decimals == 0 and total_decimals == 0 and max(nums + [total]) < 1000
    diff = sum(nums) - total
    return abs(diff) <= _tolerance(nums, decimals, total_decimals, integer_exact), round(sum(nums), max(decimals, total_decimals) + 1)


def check_totals(t, source_label):
    grid = _grid(t)
    if len(grid) < 3:
        return []
    h = _header_rows(grid)
    ncols = max(len(r) for r in grid)
    header_all = (t.get("caption") or "") + " " + " ".join(_col_header(grid, h, c) for c in range(ncols))
    if MULTI_SELECT_RE.search(header_all + " " + (t.get("notes") or "") + " " + " ".join(row[0] for row in grid if row)):
        return []  # multiple-choice items: the total is the number of respondents, the counts add up to more
    if sum(1 for c in range(ncols) if ANOVA_HEADER_RE.match(_col_header(grid, h, c).strip())) >= 2:
        return []  # ANOVA table: Model + its terms + Residual + Lack of fit / Pure error are nested; model_table_check reads it
    bad = []
    # total rows
    block_start = h
    for r in range(h, len(grid)):
        label = grid[r][0] if grid[r] else ""
        if not (TOTAL_LABEL_RE.match(label) or SUBTOTAL_LABEL_RE.match(label)):
            continue
        if SUBTOTAL_LABEL_RE.match(label):
            continue
        rows = [i for i in range(block_start, r) if grid[i] and grid[i][0].strip()]
        plain_rows = [i for i in rows if not SUBTOTAL_LABEL_RE.match(grid[i][0])]
        sub_rows = [i for i in rows if SUBTOTAL_LABEL_RE.match(grid[i][0])]
        for c in range(1, len(grid[r])):
            header = _col_header(grid, h, c)
            if STAT_HEADER_RE.search(header):
                continue
            total, total_d, kind = _value(grid[r][c])
            if kind not in ("count", "plain"):
                continue
            pct_column = bool(NO_SUM_HEADER_RE.search(header)) or "%" in grid[r][c]
            if pct_column and abs(total - 100) > 0.5:
                continue  # a rate column: the total row gives the overall rate, not a sum
            ok_any, sums, usable = False, [], False
            for addend_rows in (plain_rows, sub_rows):
                values = []
                skip = False
                for i in addend_rows:
                    cell = grid[i][c] if c < len(grid[i]) else ""
                    v, d, k = _value(cell)
                    if k == "blank":
                        continue
                    if k is None:
                        skip = True
                        break
                    values.append((v, d))
                if skip or len(values) < 2:
                    continue
                usable = True
                ok, s = _sum_check(values, total, total_d, pct_column)
                sums.append(s)
                ok_any = ok_any or ok
            nested = any(s and abs(s - k * total) <= 1e-6 * max(1.0, abs(s)) for s in sums for k in (2, 3)) and total != 0
            coefficients = total_d > 0 and abs(total) <= 1 and all(s and s > 1 for s in sums) and "%" not in grid[r][c]
            if usable and not ok_any and not nested and not coefficients:  # exactly 2× / 3× the total: the rows above include their own subtotals
                bad.append({"direction": "row", "row": r + 1, "col": c + 1, "column": header[:40], "reported": grid[r][c], "sum": sums[0]})
        block_start = r + 1
    # total columns
    last_header = grid[h - 1] if h >= 1 else []
    for ct, head in enumerate(last_header):
        if ct == 0 or not TOTAL_LABEL_RE.match(head or ""):
            continue
        addend_cols = [c for c in range(1, ct) if not STAT_HEADER_RE.search(_col_header(grid, h, c))
                       and not NO_SUM_HEADER_RE.search(_col_header(grid, h, c))]
        if len(addend_cols) < 2:
            continue
        for r in range(h, len(grid)):
            row = grid[r]
            if ct >= len(row):
                continue
            total, total_d, kind = _value(row[ct])
            if kind not in ("count", "plain"):
                continue
            values, skip = [], False
            for c in addend_cols:
                v, d, k = _value(row[c] if c < len(row) else "")
                if k == "blank":
                    continue
                if k is None:
                    skip = True
                    break
                values.append((v, d))
            if skip or len(values) < 2:
                continue
            ok, s = _sum_check(values, total, total_d, False)
            if not ok:
                bad.append({"direction": "column", "row": r + 1, "col": ct + 1, "label": (row[0] if row else "")[:40],
                            "reported": row[ct], "sum": s})
    if not bad or WEIGHTED_RE.search(header_all) and all(b["direction"] == "column" for b in bad):
        return []
    return [{
        "type": "table_total_mismatch",
        "severity": "medium",
        "location": _table_label(source_label, t),
        "stat": {"cells": bad[:20], "mismatched": len(bad)},
        "explanation": "合计/总计行（列）与各项之和对不上（已考虑四舍五入）。可能是漏列了某一项、合计抄错或某一项数字有误；"
                       "若合计含未列出的“其他/缺失”类别，请在表中补上或在表注说明。",
    }]


def check_averages(t, source_label):
    grid = _grid(t)
    if len(grid) < 2:
        return []
    h = _header_rows(grid)
    ncols = max(len(r) for r in grid)
    context = (t.get("caption") or "") + " " + (t.get("notes") or "") + " " + " ".join(_col_header(grid, h, c) for c in range(ncols))
    if WEIGHTED_RE.search(context):
        return []
    bad = []
    block_start = h
    for r in range(h, len(grid)):
        label = grid[r][0] if grid[r] else ""
        if TOTAL_LABEL_RE.match(label):
            block_start = r + 1
            continue
        if not AVG_ROW_RE.match(label):
            continue
        for c in range(1, len(grid[r])):
            if STAT_HEADER_RE.search(_col_header(grid, h, c)) and not re.search(r"mean|均值", _col_header(grid, h, c), re.I):
                continue
            reported, d = _num(grid[r][c])
            if reported is None:
                continue
            values = []
            for i in range(block_start, r):
                v, _d = _num(grid[i][c] if c < len(grid[i]) else "")
                if v is not None:
                    values.append(v)
            if len(values) < 3 or len(values) < (r - block_start) * 0.6:
                continue
            mean = sum(values) / len(values)
            if abs(mean - reported) > 2 * 10 ** -d + 1e-9:
                bad.append({"direction": "row", "row": r + 1, "col": c + 1, "reported": grid[r][c], "mean": round(mean, d + 2), "n": len(values)})
        block_start = r + 1
    last_header = grid[h - 1] if h >= 1 else []
    if not re.search(r"\bSD\b|标准差|min|max|最小|最大|中位|median", " ".join(last_header), re.I):
        for ca, head in enumerate(last_header):
            if ca == 0 or not AVG_COL_RE.match(head or ""):
                continue
            cols = [c for c in range(1, len(last_header)) if c != ca and not STAT_HEADER_RE.search(_col_header(grid, h, c))]
            for r in range(h, len(grid)):
                row = grid[r]
                reported, d = _num(row[ca] if ca < len(row) else "")
                if reported is None:
                    continue
                values = [v for v, _d in (_num(row[c] if c < len(row) else "") for c in cols) if v is not None]
                if len(values) < 3 or len(values) < len(cols) * 0.6:
                    continue
                mean = sum(values) / len(values)
                if abs(mean - reported) > 2 * 10 ** -d + 1e-9:
                    bad.append({"direction": "column", "row": r + 1, "col": ca + 1, "label": (row[0] if row else "")[:40],
                                "reported": row[ca], "mean": round(mean, d + 2), "n": len(values)})
    if not bad:
        return []
    return [{
        "type": "table_average_mismatch",
        "severity": "low",
        "location": _table_label(source_label, t),
        "stat": {"cells": bad[:20], "mismatched": len(bad)},
        "explanation": "“平均/Average”行（列）与该行（列）各数的算术平均相差超过两个末位单位。若是加权平均或按其他口径计算，"
                       "请在表注说明；否则请核对。",
    }]


def check_table_math(rich_tables, source_label):
    findings = []
    for t in rich_tables or []:
        findings += check_count_percent(t, source_label)
        findings += check_totals(t, source_label)
        findings += check_averages(t, source_label)
    return findings


# ---------------------------------------------------------------------------
# sample sizes in the text
# ---------------------------------------------------------------------------

EXCLUDE_RE = re.compile(r"剔除|排除|脱落|失访|退出|中止|删除|excluded|dropped|lost\s+to|withdr[ae]w|discontinued|attrition", re.I)
CN_UNIT = r"(?:例|名|人|位|只|头)"
SEX_RE = [
    re.compile(r"男(?:性|生)?\s*(\d+)\s*" + CN_UNIT + r"[^\d。；;]{0,8}?女(?:性|生)?\s*(\d+)\s*" + CN_UNIT),
    re.compile(r"女(?:性|生)?\s*(\d+)\s*" + CN_UNIT + r"[^\d。；;]{0,8}?男(?:性|生)?\s*(\d+)\s*" + CN_UNIT),
    re.compile(r"\(\s*(\d+)\s+(?:males?|men|boys)\s*(?:and|,|;)\s*(\d+)\s+(?:females?|women|girls)\s*\)", re.I),
    re.compile(r"\(\s*(\d+)\s+(?:females?|women|girls)\s*(?:and|,|;)\s*(\d+)\s+(?:males?|men|boys)\s*\)", re.I),
]
CN_TOTAL_RE = re.compile(r"(?:共|共计|总计|纳入|选取|选择|收集|收治|入组|招募|募集|调查|随机抽取|抽取)[^。；;，,]{0,24}?(\d+)\s*" + CN_UNIT)
EN_TOTAL_RE = re.compile(r"(?:a\s+total\s+of\s+|total\s+of\s+|we\s+(?:enrolled|recruited|included)\s+|included\s+)?(\d+)\s+"
                         r"(?:participants|patients|subjects|cases|individuals|children|adults|students|respondents|volunteers)\b", re.I)
CN_EACH_RE = re.compile(r"(?:分为|分成|分配到|分配至|分入)([^。；;]{0,40}?)每组(?:各)?\s*(\d+)\s*" + CN_UNIT)
EN_EACH_RE = re.compile(r"(?:into|to)\s+(two|three|four|2|3|4)\s+(?:equal\s+)?groups[^.;]{0,60}?(?:\(\s*n\s*=\s*(\d+)\s+(?:each|per\s+group)|(\d+)\s+(?:in\s+each|per)\s+group|n\s*=\s*(\d+)\s+(?:each|per\s+group))", re.I)
CN_PAIR_RE = re.compile(r"([一-鿿A-Za-z]{1,8}组)\s*(\d+)\s*" + CN_UNIT + r"\s*[，,、；;和及与]\s*([一-鿿A-Za-z]{1,8}组)\s*(\d+)\s*" + CN_UNIT)
WORD_NUM = {"two": 2, "three": 3, "four": 4, "2": 2, "3": 3, "4": 4}


def _sentences(text):
    for part in re.split(r"(?<=[。；;!?！？])|\n|(?<=\.)\s+(?=[A-Z])", text or ""):
        part = part.strip()
        if part:
            yield part


def _first_total(sentence):
    m = CN_TOTAL_RE.search(sentence)
    if m:
        return int(m.group(1)), m.start(1)
    m = EN_TOTAL_RE.search(sentence)
    if m:
        return int(m.group(1)), m.start(1)
    return None, None


def check_subgroup_sums(text, source_label):
    bad = []
    for sentence in _sentences(text):
        if EXCLUDE_RE.search(sentence):
            continue
        total, at = _first_total(sentence)
        if not total:
            continue
        for pattern in SEX_RE:
            m = pattern.search(sentence, at)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if a + b != total:
                    bad.append({"sentence": sentence[:200], "total": total, "parts": [a, b], "sum": a + b, "kind": "sex"})
                break
        m = CN_EACH_RE.search(sentence, at)
        if m:
            span, each = m.group(1), int(m.group(2))
            k = 2 if re.search(r"两组|二组|2\s*组", span) else 3 if re.search(r"三组|3\s*组", span) else span.count("组")
            if k >= 2 and k * each != total:
                bad.append({"sentence": sentence[:200], "total": total, "groups": k, "each": each, "sum": k * each, "kind": "each"})
        m = EN_EACH_RE.search(sentence, at)
        if m:
            k = WORD_NUM[m.group(1).lower()]
            each = int(next(g for g in m.groups()[1:] if g))
            if k * each != total:
                bad.append({"sentence": sentence[:200], "total": total, "groups": k, "each": each, "sum": k * each, "kind": "each"})
        m = CN_PAIR_RE.search(sentence, at)
        if m and not re.search(r"每组", sentence):
            rest = sentence[m.end():]
            if not re.match(r"\s*[，,、；;和及与]\s*[一-鿿A-Za-z]{1,8}组\s*\d+", rest):  # exactly two groups
                a, b = int(m.group(2)), int(m.group(4))
                if a + b != total:
                    bad.append({"sentence": sentence[:200], "total": total, "parts": [a, b], "sum": a + b, "kind": "groups",
                                "groups": [re.sub(r"^(?:分为|分成|其中|包括)", "", m.group(1)), m.group(3)]})
    if not bad:
        return []
    return [{
        "type": "subgroup_sum_mismatch",
        "severity": "medium",
        "location": f"{source_label}#正文样本量",
        "stat": {"sentences": bad[:20], "count": len(bad)},
        "explanation": "同一句里的总样本量与各组（男女、各组）人数之和对不上，且句中没有提到剔除/脱落/失访。"
                       "请核对样本量；若有排除的病例，请写明人数和原因。",
    }]


LEDGER_RE = re.compile(r"(?<![\d.])(\d{1,6})\s*" + CN_UNIT + r"|(?<![A-Za-z])[nN]\s*[=＝]\s*(\d{1,6})|(?<![\d.])(\d{1,6})\s+"
                       r"(?:participants|patients|subjects|cases|individuals|children|adults|students|respondents|volunteers)\b", re.I)
GROUP_HINT_RE = re.compile(r"组|group|arm|each|per\b", re.I)
TOTAL_HINT_RE = re.compile(r"共|总|纳入|选取|收治|入组|招募|enrolled|included|total|recruited|sample", re.I)


def sample_size_ledger(text, rich_tables=(), limit=80):
    ledger, seen = [], set()
    for sentence in _sentences(text):
        for m in LEDGER_RE.finditer(sentence):
            n = int(next(g for g in m.groups() if g))
            if n < 2:
                continue
            before = sentence[max(0, m.start() - 12):m.start()]
            role = ("excluded" if EXCLUDE_RE.search(before + sentence[m.start():m.end() + 6])
                    else "group" if GROUP_HINT_RE.search(before)
                    else "total" if TOTAL_HINT_RE.search(sentence[:m.start()]) else None)
            if role is None:
                continue
            key = (n, role, sentence[:60])
            if key in seen:
                continue
            seen.add(key)
            ledger.append({"n": n, "role": role, "section": "正文", "sentence": sentence[:160]})
            if len(ledger) >= limit:
                return ledger
    for t in rich_tables or []:
        grid = _grid(t)
        h = _header_rows(grid)
        for c in range(max((len(r) for r in grid), default=0)):
            header = _col_header(grid, h, c)
            m = N_RE.search(header)
            if m:
                ledger.append({"n": _n_of(m), "role": "group", "section": t.get("name") or "表%d" % (t.get("index", 0) + 1),
                               "sentence": header[:80]})
    return ledger[:limit]
