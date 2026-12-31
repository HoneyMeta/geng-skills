# -*- coding: utf-8 -*-
"""Raw data files behind the paper (.csv / .tsv / .xlsx), zero dependencies.

Raw data hold far more numbers than a paper's tables, so the classic fabrication tests get real
power here, but they also contain things tables do not: ID columns, Likert answers, set-points.
The checks are therefore narrower than for tables:

- terminal digits per column, counted once per different value, only when the range spans at least 50 steps
  of the last digit; calculated values, rounding to 0 and 5, readings in steps of 2 and averages of a few
  answers are recognised and are no signal;
- identical rows, only for rows with several different non-integer values (two respondents giving the same
  Likert answers is normal);
- identical columns (at least 10 values, not constant);
- repeated runs of values, only in continuous columns, told apart by where they stand: the same rows listed
  twice, a baseline copied for the second visit, or measurements that stand under other samples.
Benford's law is not used here: ordinary raw data (ages, scores, lab values) break it all the time.
ID-like columns (named id / no / 编号 …, or unique increasing integers) are left out.
"""

import csv
import io
import math
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

RAW_SUFFIXES = (".csv", ".tsv", ".txt", ".xlsx", ".xlsm")
ID_HEADER_RE = re.compile(r"^\s*(?:id|no\.?|num|index|idx|#|subject|subj|participant|case|sample\s*id|编号|序号|样本号|被试编号|被试|学号)\s*$", re.I)
SS_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"


# ---------------------------------------------------------------------------
# readers
# ---------------------------------------------------------------------------


def _decode(data):
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def read_delimited(path):
    with open(path, "rb") as f:
        text = _decode(f.read())
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = "\t" if path.lower().endswith(".tsv") or sample.count("\t") > sample.count(",") else ","
    rows = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
    return [("sheet1", rows)]


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref or "")
    if not letters:
        return None
    idx = 0
    for ch in letters.group(0):
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def _clean_float_text(raw):
    """Excel stores 0.1+0.2 as 0.30000000000000004; keep what a person would have typed."""
    try:
        value = float(raw)
    except ValueError:
        return raw
    if not math.isfinite(value):
        return raw
    text = format(value, ".15g")
    if "e" in text or "E" in text:
        return raw
    return text


def read_xlsx(path):
    sheets = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.iter(SS_NS + "si"):
                shared.append("".join(t.text or "" for t in si.iter(SS_NS + "t")))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for rel in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")).iter(PKG_REL_NS + "Relationship"):
                rels[rel.get("Id")] = rel.get("Target")
        workbook = ET.fromstring(z.read("xl/workbook.xml"))
        for sheet in workbook.iter(SS_NS + "sheet"):
            target = rels.get(sheet.get(REL_NS + "id"), "")
            target = target.lstrip("/")
            part = target if target.startswith("xl/") else "xl/" + target
            if part not in names:
                continue
            root = ET.fromstring(z.read(part))
            rows = []
            for row in root.iter(SS_NS + "row"):
                cells = {}
                for c in row.findall(SS_NS + "c"):
                    idx = _col_index(c.get("r"))
                    kind = c.get("t")
                    v = c.find(SS_NS + "v")
                    if kind == "s" and v is not None:
                        try:
                            value = shared[int(v.text)]
                        except (ValueError, IndexError):
                            value = ""
                    elif kind == "inlineStr":
                        value = "".join(t.text or "" for t in c.iter(SS_NS + "t"))
                    elif v is not None and v.text is not None:
                        value = v.text if kind in ("str", "b", "e") else _clean_float_text(v.text)
                    else:
                        value = ""
                    if idx is None:
                        idx = len(cells)
                    cells[idx] = value
                if cells:
                    width = max(cells) + 1
                    rows.append([cells.get(i, "") for i in range(width)])
            sheets.append((sheet.get("name") or f"sheet{len(sheets) + 1}", rows))
    return sheets


def read_raw_file(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return read_xlsx(path)
    if ext in (".csv", ".tsv", ".txt"):
        return read_delimited(path)
    raise SystemExit(f"不支持的原始数据文件: {path}（支持 .csv / .tsv / .txt / .xlsx）；.xls 请先另存为 .xlsx")


# ---------------------------------------------------------------------------
# table model
# ---------------------------------------------------------------------------

NUMERIC_CELL_RE = re.compile(r"^\s*[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?\s*%?\s*$")


def _numeric(cell):
    text = (cell or "").strip().replace(",", "") if re.match(r"^\s*[-+]?\d{1,3}(,\d{3})+(\.\d+)?\s*$", cell or "") else (cell or "").strip()
    if not NUMERIC_CELL_RE.match(text):
        return None
    cleaned = text.rstrip("%").strip()
    try:
        return float(cleaned), cleaned
    except ValueError:
        return None


def column_letter(idx):
    out = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        out = chr(65 + rem) + out
    return out


def _decimals(cleaned):
    s = re.split(r"[eE]", cleaned)[0]
    return len(s.split(".", 1)[1]) if "." in s else 0


def sheet_columns(rows):
    """Header names and numeric columns: {col: [(row_index, value, cleaned)]}.

    The first row is a header when most of its non-empty cells are not numbers. Values in a column
    are padded to the column's largest number of decimals: spreadsheets drop trailing zeros (3.40 is
    stored as 3.4), which would otherwise starve the terminal-digit test of zeros.
    """
    header = []
    start = 0
    if rows:
        first = [c for c in rows[0] if (c or "").strip()]
        if first and sum(1 for c in first if _numeric(c) is None) > len(first) / 2:
            header = rows[0]
            start = 1
    columns = defaultdict(list)
    for ri in range(start, len(rows)):
        for ci, cell in enumerate(rows[ri]):
            parsed = _numeric(cell)
            if parsed is not None:
                columns[ci].append((ri, parsed[0], parsed[1]))
    for ci, values in columns.items():
        width = max((_decimals(c) for _r, _v, c in values), default=0)
        if width:
            columns[ci] = [(r, v, c if _decimals(c) == width else f"{v:.{width}f}") for r, v, c in values]
    names = {ci: (header[ci].strip() if ci < len(header) and header[ci] else "") for ci in columns}
    return names, dict(columns), start


def is_id_column(name, values):
    if name and ID_HEADER_RE.match(name):
        return True
    nums = [v for _r, v, _c in values]
    if len(nums) < 5 or any(v != int(v) for v in nums):
        return False
    return len(set(nums)) == len(nums) and all(b > a for a, b in zip(nums, nums[1:]))


def _sig_digits(cleaned):
    return len(re.split(r"[eE]", cleaned.lstrip("+-"))[0].replace(".", "").lstrip("0"))


def is_continuous(values):
    if not values:
        return False
    non_integer = sum(1 for _r, v, c in values if "." in c and v != int(v))
    sig = sorted(_sig_digits(c) for _r, _v, c in values)
    return non_integer >= 0.8 * len(values) and sig[len(sig) // 2] >= 3


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------


COMPUTED_DECIMALS = 6  # more decimals than any instrument prints: the cell holds a calculated number
CHI2_CRIT_7 = 24.32    # chi-square, 7 degrees of freedom, P = 0.001


def raw_terminal_digits(vals, where, helper):
    """Last digits of one column, counted once per different value.

    Public data sets showed what real columns look like: people round to 0 and 5, some instruments read in steps of 2,
    averages of three end in 0, 3 and 7, and a calculated value has no last digit at all. None of that is a signal."""
    if len(vals) < 30:
        return None
    width = max(_decimals(c) for _r, _v, c in vals)
    sig = sorted(_sig_digits(c) for _r, _v, c in vals)
    if width > COMPUTED_DECIMALS or sig[len(sig) // 2] > 7:
        return None
    distinct = {}
    for _r, v, c in vals:
        distinct.setdefault(c, v)
    nums = list(distinct.values())
    if len(nums) < 30 or (max(nums) - min(nums)) * 10 ** width < 50:
        return None
    f = helper([(v, c) for c, v in distinct.items()], where, min_n=30)
    if not f:
        return None
    f["stat"]["source"], f["stat"]["values"] = "raw data", len(vals)
    counts = [f["stat"]["distribution"][str(d)] for d in range(10)]
    total, others = sum(counts), [counts[d] for d in (1, 2, 3, 4, 6, 7, 8, 9)]
    rest = sum(others)
    even = sum(counts[d] for d in (2, 4, 6, 8))
    uniform = not rest or sum((o - rest / 8.0) ** 2 / (rest / 8.0) for o in others) < CHI2_CRIT_7
    reason = ""
    if uniform and counts[0] >= 0.1 * total:
        reason = "末位 0（和 5）偏多，其余各位均匀：读数时取整的习惯，或电子表格里有的数少记了一位，真实数据里很常见。"
    elif sum(counts[d] for d in (1, 3, 5, 7, 9)) <= 0.1 * total and even and counts[0] <= 0.5 * total:
        reason = "末位几乎都是偶数：仪器按 2 个单位一格读数时就是这样。"
    elif sum(sorted(counts)[-5:]) >= 0.95 * total and max(counts) <= 0.5 * total:
        reason = "末位只落在少数几个数字上：几道题或几次测量取平均、按固定系数换算单位时就是这样。"
    if reason and f["severity"] != "info":
        f["severity"], f["explanation"] = "info", reason
    return f


def _chance(run, a, b, same):
    """How many times such a run would turn up by luck, given how often its values occur elsewhere in the two columns."""
    (count_a, n_a), (count_b, n_b) = a, b
    p = 1.0
    for v in run:
        p *= max(1, count_a[v] - 1) / n_a if same else max(count_a[v] / n_a, count_b[v] / n_b)
    return n_a * n_b * (0.5 if same else 1.0) * p


def _monotone(values):
    steps = [b - a for a, b in zip(values, values[1:])]
    return all(d >= 0 for d in steps) or all(d <= 0 for d in steps)


def repeated_runs(columns, min_len=4):
    """[(column a, start a, column b, start b, length)] of runs that repeat, longest first, each only once.

    Left out: runs with fewer than four different values, rising or falling ones (time axes, doses, sorted lists), and
    those that would turn up by chance because the column has few different values."""
    index, freq = defaultdict(list), {}
    for ci, vals in columns.items():
        texts = [c for _r, _v, c in vals]
        freq[ci] = (Counter(texts), len(texts))
        for i in range(len(texts) - min_len + 1):
            window = tuple(texts[i:i + min_len])
            if len(set(window)) >= 3:
                index[window].append((ci, i))
    pairs = set()
    for places in index.values():
        if 2 <= len(places) <= 40:
            for x, a in enumerate(places):
                for b in places[x + 1:]:
                    pairs.add((a, b) if a <= b else (b, a))
    out = []
    for a, b in pairs:
        if ((a[0], a[1] - 1), (b[0], b[1] - 1)) in pairs:
            continue
        ta, tb, k = columns[a[0]], columns[b[0]], min_len
        while a[1] + k < len(ta) and b[1] + k < len(tb) and ta[a[1] + k][2] == tb[b[1] + k][2] and not (a[0] == b[0] and a[1] + k >= b[1]):
            k += 1
        run = ta[a[1]:a[1] + k]
        if a[0] == b[0] and a[1] + k > b[1] or len({c for _r, _v, c in run}) < 4 or _monotone([v for _r, v, _c in run]):
            continue
        if _chance([c for _r, _v, c in run], freq[a[0]], freq[b[0]], a[0] == b[0]) > 0.001:
            continue
        out.append((a[0], a[1], b[0], b[1], k))
    return sorted(out, key=lambda x: (-x[4], x))


def _rows_text(vals, start, length):
    return f"第 {vals[start][0] + 1}–{vals[start + length - 1][0] + 1} 行"


def raw_repeated_blocks(columns, where):
    """Repeated runs of measured values, told apart by where they stand."""
    findings, runs = [], repeated_runs(columns)
    within, across = defaultdict(list), defaultdict(list)
    for run in runs:
        ca, ia, cb, ib, _k = run
        ra, rb = columns[ca][ia][0], columns[cb][ib][0]
        if ca == cb:
            within[(ra, rb - ra)].append(run)
        else:
            across[(ca, cb, ra == rb)].append(run)

    # the same rows again in one or several columns
    done = []
    for (ra, offset), items in sorted(within.items(), key=lambda x: (-sum(r[4] for r in x[1]), x[0])):
        length = max(r[4] for r in items)
        if any(abs(offset - o) <= 1 and a - 1 <= ra <= a + n for a, o, n in done):
            continue
        done.append((ra, offset, length))
        ca, ia, _cb, ib, k = max(items, key=lambda r: r[4])
        vals = columns[ca]
        # columns that repeat here against columns that have values here at all
        present = [c for c, v in columns.items() if sum(1 for r, _v, _c in v if ra <= r < ra + length) >= min(4, length)]
        same = {r[0] for r in items} | {r[0] for (a, o), more in within.items() if o == offset and abs(a - ra) <= 2 for r in more}
        whole = len(present) >= 2 and len(same) >= 0.8 * len(present)
        second_visit = length >= 0.8 * offset
        severity = "info" if second_visit else "medium" if whole else "high"
        text = ("两段首尾相接、整段相同：长格式数据里同一批人第二次随访、基线值照抄一遍时就是这样，通常正常。" if second_visit else
                "这两段记录在几乎所有数值列里都相同，像是同一批记录列了两次（分亚组重列，或重复录入）。请核对有没有重复计入。" if whole else
                "同一段连续测量值在这一列里出现了两次，而别的列并不相同。不同样本的测量值整段一样，很难用巧合解释，请核对是不是复制粘贴。")
        findings.append((severity, {
            "type": "duplicate_data_block", "severity": severity, "location": where(ca),
            "stat": {"block": [c for _r, _v, c in vals[ia:ia + k]][:12], "length": k, "occurrences": 2,
                     "where": [_rows_text(vals, ia, k), _rows_text(vals, ib, k)], "columnsSame": len(same), "columnsPresent": len(present), "source": "raw data"},
            "explanation": text}))

    for (ca, cb, aligned), items in across.items():
        a, b, _c, _d, _e = items[0]
        ca, ia, cb, ib, k = items[0]
        va, vb = {r: c for r, _v, c in columns[ca]}, {r: c for r, _v, c in columns[cb]}
        common = [r for r in va if r in vb]
        equal = sum(1 for r in common if va[r] == vb[r])
        if aligned:
            derived = equal >= 0.5 * max(1, len(common))
            severity = "info" if derived else "medium"
            text = (f"两列有 {equal}/{len(common)} 行相同，多半是由同一列换算、校正或填补来的，通常正常。" if derived else
                    f"两列在连续 {k} 行里逐位相同（一共 {equal}/{len(common)} 行相同）。如果是干预前后或两个不同的指标，请核对是不是漏改了，或把一列抄到了另一列。")
        else:
            severity = "high"
            text = "同一段连续测量值出现在两列的不同行里。不同样本、不同指标的测量值整段一样，很难用巧合解释，请核对是不是复制粘贴。"
        findings.append((severity, {
            "type": "duplicate_data_block", "severity": severity, "location": f"{where(ca)}; {where(cb)}",
            "stat": {"block": [c for _r, _v, c in columns[ca][ia:ia + k]][:12], "length": k, "occurrences": len(items) + 1,
                     "where": [_rows_text(columns[ca], ia, k), _rows_text(columns[cb], ib, k)], "rowsEqual": equal, "rowsCompared": len(common), "source": "raw data"},
            "explanation": text}))
    return _capped([f for _s, f in sorted(findings, key=lambda x: (("high", "medium", "low", "info").index(x[0]), -x[1]["stat"]["length"]))],
                   "这张工作表里这样的重复段一共 {n} 处，只列出最长的 {k} 处。重复到处都是，更像是数据本来的排法（亚组重列、长格式、坐标或分组参数），请先看清表的结构。")


def _capped(findings, text, keep=5):
    """A sheet full of repeats has a structure, not fifty problems: a few examples, and none of them "high"."""
    serious = [f for f in findings if f["severity"] in ("high", "medium")]
    if len(serious) <= keep:
        return serious + [f for f in findings if f["severity"] not in ("high", "medium")][:keep]
    for f in serious[:keep]:
        f["severity"] = "medium"
        f["stat"]["inSheet"] = len(serious)
    serious[0]["explanation"] += text.format(n=len(serious), k=keep)
    return serious[:keep]


def raw_duplicate_rows(rows, data_cols, skip, label, sheet_name):
    """Two lines with the same measurements: a copied subject, or one line entered twice."""
    row_values = defaultdict(list)
    for ci, vals in data_cols.items():
        if ci in skip:
            continue
        for r, v, c in vals:
            row_values[r].append((ci, v, c))
    rowmap = defaultdict(list)
    for r, cells in row_values.items():
        measured = {c for _ci, v, c in cells if v != int(v) and _sig_digits(c) >= 3}
        if len(cells) >= 4 and (len(measured) >= 3 or len(measured) == 2 and len(cells) >= 6):
            rowmap[tuple((ci, c) for ci, _v, c in sorted(cells))].append(r)
    used = set(data_cols)
    findings = []
    for key, hit in rowmap.items():
        if len(hit) < 2:
            continue
        labels = {tuple((c or "").strip() for ci, c in enumerate(rows[r]) if ci not in used) for r in hit}
        twice = len(labels) == 1 and any(x for x in next(iter(labels)))
        findings.append({
            "type": "duplicate_row", "severity": "medium" if twice else "high",
            "location": f"{label}#{sheet_name} 第 " + "、".join(str(r + 1) for r in hit[:8]) + " 行",
            "stat": {"row": [c for _ci, c in key][:20], "occurrences": len(hit), "source": "raw data"},
            "explanation": f"原始数据中有 {len(hit)} 行的 {len(key)} 个数值（含小数）逐位相同。"
                           + ("编号和文字也相同，像是同一条记录录入了两次，请核对有没有重复计入。" if twice else
                              "不同样本/被试的连续测量值完全一致几乎不可能是巧合，常见于复制粘贴行；请核对是否为重复录入。"),
        })
    findings.sort(key=lambda f: (f["severity"] != "high", -len(f["stat"]["row"])))
    return _capped(findings, "这张工作表里一共有 {n} 组相同的行，只列出 {k} 组。这么多组相同，更像是数据本来的排法（分组参数、重复列出的记录），请先看清表的结构。")


def run_raw_data_checks(path, helpers):
    """``helpers`` carries the table checks of geng_check (terminal digits, Benford, duplicate blocks)."""
    label = os.path.basename(path)
    findings = []
    sheets_info = []
    for sheet_name, rows in read_raw_file(path):
        names, columns, start = sheet_columns(rows)
        where = lambda ci: f"{label}#{sheet_name}!{column_letter(ci)}" + (f"({names[ci]})" if names.get(ci) else "")
        data_cols = {ci: vals for ci, vals in columns.items() if not is_id_column(names.get(ci, ""), vals)}
        sheets_info.append({"sheet": sheet_name, "rows": max(0, len(rows) - start), "numericColumns": len(data_cols),
                            "idColumnsSkipped": [column_letter(ci) for ci in columns if ci not in data_cols]})

        # terminal digits per column, only when the range covers >= 50 steps of the last digit
        for ci, vals in sorted(data_cols.items()):
            f = raw_terminal_digits(vals, where(ci), helpers["terminal"])
            if f:
                findings.append(f)

        # identical columns
        duplicate_of = {}
        seq = {ci: tuple(c for _r, _v, c in vals) for ci, vals in data_cols.items() if len(vals) >= 10 and len(set(c for _r, _v, c in vals)) > 1}
        groups = defaultdict(list)
        for ci, key in seq.items():
            groups[key].append(ci)
        for cols in groups.values():
            if len(cols) < 2:
                continue
            for other in cols[1:]:
                duplicate_of[other] = cols[0]
            findings.append({
                "type": "duplicate_column",
                "severity": "medium",
                "location": "; ".join(where(ci) for ci in cols),
                "stat": {"length": len(seq[cols[0]]), "columns": [column_letter(ci) for ci in cols]},
                "explanation": "原始数据里有两列（或多列）数值逐行完全相同。可能是同一变量导出了两次，"
                               "也可能是把一列复制成了另一个变量；请核对这两列是否应当是不同的测量。",
            })

        findings += raw_duplicate_rows(rows, data_cols, duplicate_of, label, sheet_name)

        # repeated runs inside continuous columns
        findings += raw_repeated_blocks({ci: vals for ci, vals in sorted(data_cols.items()) if ci not in duplicate_of and is_continuous(vals)}, where)
    return findings, {"file": label, "sheets": sheets_info}
