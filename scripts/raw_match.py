# -*- coding: utf-8 -*-
"""Recompute the paper's tables from the raw data (offline, zero dependencies).

``data --data-file raw.xlsx`` already looks at the raw file on its own. This module puts the two side
by side: which column and which group of the raw data stand behind "12.3 ± 1.8" in table 2, and does
the number come out of them.

The correspondence is not given, so it is inferred, in this order:

1. every column, column within a group, and labelled row of the raw file becomes a *sample* (n, mean,
   SD, quartiles);
2. cells of the paper whose mean and SD both equal those of a sample vote for "this row is that
   variable, that column is that group". Precise numbers hardly ever agree by chance; how likely it is
   is estimated from the number of near misses, and imprecise cells count for less;
3. names fill the gaps ("年龄(岁)" = "age", "对照组" = "Control").

Only a cell whose row and column are both settled is compared, and only then can it be reported as
different. Everything else is listed as "not found". The model can settle the rest with a map file.
"""

import bisect
import json
import math
import os
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache

import rawdata_check
import stats_check

MAX_SAMPLES = 60000
MAX_COLUMNS = 400
MAX_LEVELS = 12
MAX_LABEL_ROWS = 3000
ALL = ("all",)

PM_RE = re.compile(r"^\s*([-+−–]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:±|\+/-|\+-)\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*[%％]?\s*"
                   r"(?:[(（]\s*[nN]\s*=\s*(\d+)\s*[)）])?\s*(?:[*＊#†‡§¶△▲☆★&$^]|(?<![A-Za-z])[a-zA-Z](?:\s*,?\s*[a-zA-Z]){0,3}(?![A-Za-z])|[,，;；]|\d(?=\s*$)(?<=[)*#\s]\d))*\s*$")
PAREN_RE = re.compile(r"^\s*([-+−]?\d+(?:,\d{3})*(?:\.\d+)?)\s*[（(]\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*[)）]\s*[*＊#†‡a-d]*\s*$")
MEDIAN_RE = re.compile(r"^\s*([-+−]?\d+(?:\.\d+)?)\s*[（(\[]\s*([-+−]?\d+(?:\.\d+)?)\s*(?:[,，;；~～–—]|-|to|至)\s*([-+−]?\d+(?:\.\d+)?)\s*[)）\]]\s*[*＊#†‡a-d]*\s*$")
COUNT_RE = re.compile(r"^\s*(\d+)\s*(?:/\s*(\d+)\s*)?[（(]\s*(\d+(?:\.\d+)?)\s*[%％]?\s*[)）]\s*[*＊#†‡a-d]*\s*$")
PLAIN_RE = re.compile(r"^\s*([-+−]?\d+(?:,\d{3})*(?:\.\d+)?)\s*[*＊#†‡a-d]*\s*$")

MEAN_HEAD_RE = re.compile(r"^(?:mean|means|m|average|avg\.?|x̄|均值|平均值|平均数|均数)$", re.I)
SD_HEAD_RE = re.compile(r"^(?:sd|s\.d\.|std\.?|std\.?\s*dev(?:iation)?\.?|standard\s+deviation|s|标准差)$", re.I)
SE_HEAD_RE = re.compile(r"^(?:se|sem|s\.e\.(?:m\.)?|std\.?\s*err(?:or)?|standard\s+error(?:\s+of\s+(?:the\s+)?mean)?|标准误)$", re.I)
N_HEAD_RE = re.compile(r"^(?:n|no\.?|例数|样本量|人数|样本数)$", re.I)
SD_WORD_RE = re.compile(r"\bS\.?D\b|standard\s+deviation|标准差|[x\-]\s*±\s*s\b", re.I)
SE_WORD_RE = re.compile(r"\bS\.?E\.?M?\b|standard\s+error|标准误", re.I)
MEAN_SD_PAREN_RE = re.compile(r"mean\s*[（(]\s*(?:SD|s\.d\.|standard\s+deviation)|均[值数]\s*[（(]\s*标准差|M\s*[（(]\s*SD", re.I)
MEDIAN_WORD_RE = re.compile(r"median|IQR|quartile|中位|四分位|P\s*25", re.I)
RANGE_WORD_RE = re.compile(r"\brange\b|min|max|95\s*%|\bCI\b|置信|范围|最[大小]", re.I)
TOTAL_RE = re.compile(r"^(?:total|all|overall|whole|entire|全体|合计|总计|总体|总)", re.I)
SUMMARY_ROW_RE = re.compile(r"^\s*(?:mean|means|average|avg\.?|sd|s\.d\.|std\.?(?:\s*dev\.?(?:iation)?)?|stdev|standard\s+(?:deviation|error)|se|sem|s\.e\.m?\.?|"
                            r"n|count|sum|total|min(?:imum)?|max(?:imum)?|median|variance|cv|p(?:\s*-?\s*value)?|t-?test|"
                            r"均值|平均值?|平均数|标准差|标准误|合计|总计|总和|最小值|最大值|中位数|方差|例数)\s*[:：=]?\s*(?:[±+/（(].*)?$", re.I)
GROUP_NAME_RE = re.compile(r"group|treat|arm|condition|genotype|diagnos|status|sex|gender|time|visit|dose|组|处理|分组|性别|时间|剂量|类型|class|type|cohort|strain|site", re.I)

SYNONYMS = [
    ("age", "年龄", "ageyears", "ageyr", "ageinyears"), ("sex", "gender", "性别"), ("male", "男", "男性", "m", "man", "men", "males", "boy", "boys"),
    ("female", "女", "女性", "f", "woman", "women", "females", "girl", "girls"), ("height", "身高", "bodyheight"),
    ("weight", "体重", "bodyweight", "bw", "bodymass"), ("bmi", "体质指数", "体重指数", "bodymassindex", "体质量指数"),
    ("sbp", "收缩压", "systolicbloodpressure", "systolicbp"), ("dbp", "舒张压", "diastolicbloodpressure", "diastolicbp"),
    ("hr", "heartrate", "心率"), ("control", "对照", "ctrl", "con", "cg", "controls", "ctl"),
    ("treatment", "treated", "intervention", "experimental", "experiment", "experimentalgroup", "eg", "tg", "ig", "试验", "实验", "观察", "干预", "治疗"),
    ("model", "模型"), ("sham", "假手术"), ("placebo", "安慰剂"), ("normal", "正常", "blank", "空白"), ("patient", "patients", "患者", "case", "cases"),
    ("healthy", "healthycontrol", "healthycontrols", "hc", "健康", "健康对照"), ("wt", "wildtype", "野生型"),
    ("pre", "before", "baseline", "治疗前", "干预前", "pretest", "基线"), ("post", "after", "治疗后", "干预后", "posttest"),
    ("bmi", "bodymassindexkgm2"), ("duration", "病程"), ("education", "受教育年限", "文化程度"),
]
_SYN = {}
for _i, _words in enumerate(SYNONYMS):
    for _w in _words:
        _SYN.setdefault(_w, set()).add(_i)


# ---------------------------------------------------------------------------
# names
# ---------------------------------------------------------------------------


def _fold(text):
    return unicodedata.normalize("NFKC", str(text or "")).lower().replace("−", "-")


@lru_cache(maxsize=None)
def norm_name(text):
    """A label without unit, n = …, footnote marks, 组/group and punctuation."""
    t = _fold(text)
    t = re.sub(r"[（(\[][^)）\]]*[)）\]]", " ", t)
    t = re.sub(r"\bn\s*=\s*\d+", " ", t)
    t = re.split(r"[,，;；/]\s*(?=(?:mean|n|%|median|x|均|例|中位|m\b|kg|cm|mm|year|yr|岁|月))", t)[0]
    t = re.sub(r"\b(?:the|group|groups|mean|sd|score|scores|level|levels|of|years?|yrs?)\b", " ", t)
    t = re.sub(r"[^0-9a-zα-ωа-я㐀-鿿+<>=≥≤.]+", "", t)
    t = re.sub(r"(?<=[㐀-鿿])(?:组|得分|评分|水平)$", "", t)
    return t.strip(".") or re.sub(r"[^0-9a-z㐀-鿿]+", "", _fold(text))


@lru_cache(maxsize=None)
def _words(text):
    return frozenset(w for w in re.findall(r"[a-z]+|\d+|[㐀-鿿]", _fold(text)) if w not in ("the", "of", "group"))


@lru_cache(maxsize=200000)
def name_similarity(a, b):
    """1 same name, 0.95 same meaning, 0.7 one contains the other, 0.6 most words shared, 0 otherwise."""
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if _SYN.get(na, set()) & _SYN.get(nb, set()):
        return 0.95
    short, long_ = sorted((na, nb), key=len)
    cjk = bool(re.search(r"[㐀-鿿]", short))
    if len(short) >= (2 if cjk else 4) and short in long_ and not short.isdigit():
        return 0.7
    wa, wb = _words(a), _words(b)
    if len(wa) >= 2 and len(wb) >= 2 and len(wa & wb) / len(wa | wb) >= 0.6:
        return 0.6
    return 0.0


# ---------------------------------------------------------------------------
# raw file -> samples
# ---------------------------------------------------------------------------


class Sample:
    __slots__ = ("values", "rows", "ref", "n", "mean", "sd", "views", "_q")

    def __init__(self, values, rows, ref):
        self.values, self.rows, self.ref = values, rows, ref
        self.n = len(values)
        self.mean = math.fsum(values) / self.n
        self.sd = math.sqrt(math.fsum((v - self.mean) ** 2 for v in values) / (self.n - 1)) if self.n > 1 else 0.0
        self.views = []  # [(variable key, group key)]
        self._q = None

    def quartiles(self):
        if self._q is None:
            self._q = quantiles(self.values, "inc")
        return self._q


class RawBook:
    """Samples of all raw files, with the names behind every variable and group key."""

    def __init__(self):
        self.samples = []
        self.by_view = defaultdict(list)
        self.var_names, self.group_names, self.group_family = {ALL: "全部"}, {ALL: "全部"}, {ALL: ALL}
        self.var_source, self.group_source = {}, {}
        self.categories = []  # (variable key, column name, {row: level}, ref, sheet key)
        self.sheet_groups = {}  # (sheet key, group key) -> set of rows
        self.files, self.truncated = [], False
        self.columns = {}  # "raw.xlsx#Sheet1!C" -> (block, column index)

    def add(self, sample, views):
        if len(self.samples) >= MAX_SAMPLES:
            self.truncated = True
            return
        self.samples.append(sample)
        for var, group in views:
            sample.views.append((var, group))
            self.by_view[(var, group)].append(sample)

    def index(self):
        usable = [s for s in self.samples if s.n >= 2 and s.sd > 0]
        usable.sort(key=lambda s: s.mean)
        self._sorted, self._means = usable, [s.mean for s in usable]
        self._by_median = self._medians = None

    def near(self, lo, hi):
        return self._sorted[bisect.bisect_left(self._means, lo):bisect.bisect_right(self._means, hi)]

    def near_median(self, lo, hi):
        if self._by_median is None:
            self._by_median = sorted(self._sorted, key=lambda s: s.quartiles()[1])
            self._medians = [s.quartiles()[1] for s in self._by_median]
        return self._by_median[bisect.bisect_left(self._medians, lo):bisect.bisect_right(self._medians, hi)]


def _cell_number(cell):
    parsed = rawdata_check._numeric(cell)
    return parsed[0] if parsed else None


def split_blocks(rows):
    """Row ranges of the separate tables of a sheet: a blank row followed by a text row starts a new one."""
    blocks, start, blank = [], None, True
    for i, row in enumerate(rows + [[]]):
        filled = [c for c in row if (c or "").strip()]
        if not filled:
            blank = True
            continue
        numbers = sum(1 for c in filled if _cell_number(c) is not None)
        if blank and (start is None or (numbers == 0 and len(filled) >= 2)):
            if start is not None:
                blocks.append((start, i))
            start = i
        blank = False
    if start is not None:
        blocks.append((start, len(rows)))
    return blocks


class Block:
    """One table of a raw sheet: header lines, columns with their numbers and labels."""

    def __init__(self, label, sheet, number, rows, start, end):
        self.label, self.sheet, self.start, self.end = label, sheet, start, end
        self.key = (label, sheet, number)
        body = start
        while body < end and body - start < 6:
            filled = [c for c in rows[body] if (c or "").strip()]
            numbers = sum(1 for c in filled if _cell_number(c) is not None)
            if filled and numbers and numbers >= 0.25 * len(filled):
                break
            if filled and numbers == 0 and body > start and len(filled) < 2 and any(_cell_number(c) is not None for c in (rows[body + 1] if body + 1 < end else [])):
                break
            body += 1
        self.body = body if body < end else start
        head = [r for r in rows[start:self.body] if sum(1 for c in r if (c or "").strip()) >= 1]
        titles = [r for r in head if sum(1 for c in r if (c or "").strip()) == 1 and len(head) > 1]
        self.title = " ".join((c or "").strip() for r in titles for c in r if (c or "").strip())
        head = [r for r in head if r not in titles][-3:] or head[-1:]
        width = max((len(r) for r in rows[start:end]), default=0)
        self.names, self.tops = {}, {}
        filled_rows = []
        for k, r in enumerate(head):
            line, last = [], ""
            for c in range(width):
                text = (r[c] if c < len(r) else "") or ""
                text = text.strip()
                if text:
                    last = text
                line.append(text or (last if k < len(head) - 1 else ""))  # merged upper headers reach to the right
            filled_rows.append(line)
        for c in range(width):
            texts = [line[c] for line in filled_rows if line[c]]
            self.names[c] = texts[-1] if texts else ""
            self.tops[c] = " ".join(texts[:-1])
        self.numbers, self.texts = defaultdict(list), defaultdict(list)
        self.summary_rows = self._summary_rows(rows, end)
        for i in range(self.body, end):
            if i in self.summary_rows:
                continue
            for c, cell in enumerate(rows[i]):
                text = (cell or "").strip()
                if not text:
                    continue
                value = _cell_number(cell)
                if value is not None:
                    self.numbers[c].append((i, value, text))
                self.texts[c].append((i, text))
        self.number_rows = {i for col in self.numbers.values() for i, _v, _t in col}
        self.width = width
        self._cats = None

    def _summary_rows(self, rows, end):
        """Lines under the data that hold their mean, SD, n …: by their label, or because they equal the mean of all above."""
        out = set()
        for i in range(self.body, end):
            texts = [c for c in rows[i] if (c or "").strip() and _cell_number(c) is None]
            if texts and len(texts) <= 2 and any(SUMMARY_ROW_RE.match(t) for t in texts):
                out.add(i)
        last = [i for i in range(self.body, end) if i not in out and any((c or "").strip() for c in rows[i])]
        for i in last[-6:]:
            hits = tried = 0
            for c in range(max((len(rows[k]) for k in last), default=0)):
                value = _cell_number(rows[i][c]) if c < len(rows[i]) else None
                above = [v for k in last if k < i and c < len(rows[k]) for v in [_cell_number(rows[k][c])] if v is not None]
                if value is None or len(above) < 3 or len(set(above)) < 2:
                    continue
                tried += 1
                text = rows[i][c].strip()
                unit = 10.0 ** -(len(text.split(".", 1)[1]) if "." in text else 0)
                hits += abs(math.fsum(above) / len(above) - value) <= max(unit / 2, 1e-9 * abs(value)) and "." in text
            if hits and hits >= max(1, 0.6 * tried) and (hits >= 2 or "." in text and len(text.split(".", 1)[1]) >= 4):
                out.update(k for k in last if k >= i)
                break
        return out if len(out) < len(last) else set()

    def ref(self, c, rows=None):
        col = rawdata_check.column_letter(c)
        tail = f"{col}{min(rows) + 1}:{col}{max(rows) + 1}" if rows else col
        return f"{self.label}#{self.sheet}!{tail}"

    def numeric_columns(self):
        out = []
        for c in range(self.width):
            nums = self.numbers.get(c, [])
            if len(nums) >= 2 and len(nums) >= 0.6 * len(self.texts.get(c, [])):
                if not rawdata_check.is_id_column(self.names.get(c, ""), nums):
                    out.append(c)
        return out[:MAX_COLUMNS]

    def category_columns(self):
        """{column: {row: level}} for columns that can divide the rows into groups."""
        if self._cats is None:
            self._cats = self._category_columns()
        return self._cats

    def _category_columns(self):
        out = {}
        rows = list(range(self.body, self.end))
        for c in range(self.width):
            cells = self.texts.get(c, [])
            if len(cells) < 2:
                continue
            levels = {i: re.sub(r"\.0+$", "", t) for i, t in cells}
            if len(cells) <= 0.6 * len(rows) and not self.numbers.get(c):
                filled, last = {}, None  # the group name stands only on its first row
                for i in rows:
                    last = levels.get(i, last)
                    if last is not None and i in self.number_rows:
                        filled[i] = last
                levels = filled
            sizes = Counter(levels.values())
            if 2 <= len(sizes) <= MAX_LEVELS and len(levels) >= 4 and max(sizes.values()) >= 2 and len(levels) >= 1.5 * len(sizes):
                if any(len(k) > 60 for k in sizes):
                    continue
                numeric = all(_cell_number(k) is not None for k in sizes)
                if numeric and (len(sizes) > 6 or any("." in k for k in sizes)):
                    continue
                out[c] = levels
        return out

    def ranked_categories(self, cats):
        def rank(c):
            text_valued = any(_cell_number(v) is None for v in list(cats[c].values())[:20])
            return (0 if GROUP_NAME_RE.search(self.names.get(c, "")) else 1, 0 if text_valued else 1, c)
        return sorted(cats, key=rank)


TIME_WORDS = ("治疗前", "治疗后", "干预前", "干预后", "术前", "术后", "训练前", "训练后", "实验前", "实验后", "用药前", "用药后", "前测", "后测", "基线", "随访",
              "pretest", "posttest", "baseline", "followup", "follow-up", "before", "after", "pre", "post")


def split_name(name):
    """[(variable part, condition part)] of a column name such as "SBP_pre", "治疗后SBP", "ALT T2"."""
    text = re.sub(r"\s+", " ", _fold(name)).strip()
    out = []
    for word in TIME_WORDS:
        m = re.match(rf"^{word}[\s_\-.]*(.+)$", text) if text.startswith(word) else re.match(rf"^(.+?)[\s_\-.(（]*{word}[)）]?$", text)
        if m and re.sub(r"[^0-9a-z㐀-鿿]", "", m.group(1)):
            out.append((m.group(1).strip(" _-.(（"), word))
            break
    parts = [x for x in re.split(r"[_\s\-./()（）]+", text) if x]
    if len(parts) >= 2:
        out.append((" ".join(parts[:-1]), parts[-1]))
        out.append((" ".join(parts[1:]), parts[0]))
    m = re.match(r"^(.*[a-z㐀-鿿])(\d{1,2}|t\d|[tdw]\d{1,2})$", text)
    if m:
        out.append((m.group(1), m.group(2)))
    return list(dict.fromkeys(out))


def _wide_names(block, numeric):
    """{column: [(stem, condition)]} where the condition divides at least one stem and the stem has two or more conditions."""
    found = {c: split_name(block.names.get(c, "")) for c in numeric}
    conditions = defaultdict(set)
    for items in found.values():
        for stem, cond in items:
            conditions[stem].add(cond)
    shared = Counter(cond for conds in conditions.values() if len(conds) >= 2 for cond in conds)
    return {c: [(stem, cond) for stem, cond in items if len(conditions[stem]) >= 2 and (cond in TIME_WORDS or shared[cond] >= 2)][:2]
            for c, items in found.items()}


def _group_key(block, c, level):
    name = norm_name(block.names.get(c, ""))
    family = ("by", name) if name else ("by", block.key, c)
    return family + (_fold(level).strip(),), family


def _load_block(book, block):
    sheet_var = ("sheet",) + block.key
    book.var_names[sheet_var] = " ".join(x for x in (block.title, block.sheet) if x)
    book.var_source[sheet_var] = f"{block.label}#{block.sheet}"
    cats = block.category_columns()
    order = block.ranked_categories(cats)
    for c in range(block.width):
        book.columns.setdefault(f"{block.label}#{block.sheet}!{rawdata_check.column_letter(c)}", (block, c))
    singles, pairs = order[:12], order[:6]
    group_rows = {ALL: None}
    for c in singles:
        by_level = defaultdict(set)
        for i, level in cats[c].items():
            by_level[level].add(i)
        for level, rows in by_level.items():
            key, family = _group_key(block, c, level)
            book.group_names[key], book.group_family[key] = level, family
            book.group_source[key] = {"column": block.ref(c), "name": block.names.get(c, ""), "value": level}
            group_rows[key] = rows
            book.sheet_groups[(block.key, key)] = rows
    for x, c1 in enumerate(pairs):
        for c2 in pairs[x + 1:]:
            both = defaultdict(set)
            for i, l1 in cats[c1].items():
                if i in cats[c2]:
                    both[(l1, cats[c2][i])].add(i)
            if len(both) > 24:
                continue
            for (l1, l2), rows in both.items():
                (k1, f1), (k2, f2) = _group_key(block, c1, l1), _group_key(block, c2, l2)
                key, family = ("and", k1, k2), ("and", f1, f2)
                book.group_names[key], book.group_family[key] = f"{l1} {l2}", family
                book.group_source[key] = {"column": f"{block.ref(c1)} × {block.ref(c2)}", "name": "", "value": f"{l1} × {l2}"}
                group_rows[key] = rows
                book.sheet_groups[(block.key, key)] = rows
    for c, levels in cats.items():
        var = ("col",) + block.key + (c,)
        book.categories.append((var, block.names.get(c, ""), levels, block.ref(c), block.key))

    numeric = block.numeric_columns()
    wide = _wide_names(block, numeric)
    for c in numeric:
        var = ("col",) + block.key + (c,)
        name = block.names.get(c, "")
        book.var_names[var] = " ".join(x for x in (block.tops.get(c, ""), name) if x) or block.ref(c)
        book.var_source[var] = block.ref(c)
        cells = {i: v for i, v, _t in block.numbers[c]}
        for group, rows in group_rows.items():
            picked = [(i, v) for i, v in cells.items() if rows is None or i in rows]
            if len(picked) < 2:
                continue
            views = [(var, group)]
            if group[0] == "and":  # the group stands in the column head, the visit or sex in the row label
                for mine, other in ((group[1], group[2]), (group[2], group[1])):
                    wvar = ("with", var, other)
                    if wvar not in book.var_names:
                        book.var_names[wvar] = f"{book.var_names[var]} {book.group_names[other]}"
                        book.var_source[wvar] = f"{block.ref(c)}，{(book.group_source[other]['name'] or '分类')} = {book.group_names[other]}"
                    views.append((wvar, mine))
            for stem, cond in wide.get(c, ()):
                svar, skey = ("stem",) + block.key + (stem,), ("cond", cond)
                book.var_names[svar], book.group_names[skey], book.group_family[skey] = stem, cond, ("cond",)
                book.var_source[svar] = f"{block.label}#{block.sheet}"
                book.group_source[skey] = {"column": block.ref(c), "name": cond, "value": ""}
                if group is ALL:
                    views.append((svar, skey))
                elif group[0] != "and":
                    both = ("and", skey, group)
                    book.group_names[both] = f"{book.group_names[group]} {cond}"
                    book.group_family[both] = ("and", ("cond",), book.group_family[group])
                    book.group_source[both] = book.group_source[group]
                    wvar = ("with", svar, group)
                    book.var_names[wvar], book.var_source[wvar] = f"{stem} {book.group_names[group]}", book.var_source[svar]
                    views += [(svar, both), (wvar, skey)]
            if group is ALL and name:
                key = ("head", norm_name(name) or name)
                book.group_names[key], book.group_family[key] = name, ("head",)
                book.group_source[key] = {"column": block.ref(c), "name": name, "value": ""}
                views.append((sheet_var, key))
                top = block.tops.get(c, "")
                if top:
                    tvar = ("top",) + block.key + (norm_name(top) or top,)
                    book.var_names[tvar], book.var_source[tvar] = top, f"{block.label}#{block.sheet}"
                    views.append((tvar, key))
                    tkey = ("tophead", norm_name(top) or top)
                    hvar = ("headvar", norm_name(name) or name)
                    book.group_names[tkey], book.group_family[tkey] = top, ("tophead",)
                    book.group_source[tkey] = {"column": block.ref(c), "name": top, "value": ""}
                    book.var_names[hvar], book.var_source[hvar] = name, f"{block.label}#{block.sheet}"
                    views.append((hvar, tkey))
                hvar = ("headvar", norm_name(name) or name)
                skey = ("tab", norm_name(block.sheet) or block.sheet)
                book.var_names[hvar] = name
                book.var_source.setdefault(hvar, f"{block.label}（各工作表的同名列）")
                book.group_names[skey], book.group_family[skey] = block.sheet, ("tab",)
                book.group_source[skey] = {"column": f"{block.label}#{block.sheet}", "name": block.sheet, "value": ""}
                views.append((hvar, skey))
            book.add(Sample([v for _i, v in picked], [i for i, _v in picked], block.ref(c, [i for i, _v in picked])), views)

    # labelled rows: "Control | 1.2 | 1.3 | 1.1"
    if 3 <= len(numeric) <= 60 and block.end - block.body <= MAX_LABEL_ROWS:
        replicate = defaultdict(list)
        row_values, row_labels = defaultdict(list), defaultdict(list)
        for c in numeric:
            for r, v, _t in block.numbers[c]:
                row_values[r].append((c, v))
        for c in range(numeric[0]):
            for r, t in block.texts.get(c, []):
                if _cell_number(t) is None:
                    row_labels[r].append(t)
        for i in sorted(row_values):
            values, labels = row_values[i], row_labels.get(i)
            if len(values) < 3 or not labels:
                continue
            replicate[tuple(labels[:2])].append((i, values))
        for labels, hits in replicate.items():
            values = [v for _i, vals in hits for _c, v in vals]
            rows = [i for i, _vals in hits]
            key = ("row", norm_name(labels[-1]) or labels[-1])
            book.group_names[key], book.group_family[key] = labels[-1], ("row",)
            ref = f"{block.label}#{block.sheet}!第 {'、'.join(str(r + 1) for r in rows[:6])} 行"
            book.group_source[key] = {"column": ref, "name": labels[-1], "value": ""}
            views = [(sheet_var, key)]
            if len(labels) == 2:
                lvar = ("rowvar",) + block.key + (norm_name(labels[0]) or labels[0],)
                book.var_names[lvar], book.var_source[lvar] = labels[0], f"{block.label}#{block.sheet}"
                views.append((lvar, key))
            else:
                rvar = ("rowvar",) + block.key + (norm_name(labels[0]) or labels[0],)
                book.var_names[rvar], book.var_source[rvar] = labels[0], ref
                views.append((rvar, ALL))
            book.add(Sample(values, rows, ref), views)


def load_book(paths):
    book = RawBook()
    for path in paths:
        label = os.path.basename(path)
        info = {"file": label, "sheets": []}
        for sheet, rows in rawdata_check.read_raw_file(path):
            blocks = []
            for number, (start, end) in enumerate(split_blocks(rows)):
                block = Block(label, sheet, number, rows, start, end)
                if len(blocks) < 40:
                    blocks.append(block)
                    _load_block(book, block)
            info["sheets"].append({"sheet": sheet, "blocks": blocks})
        book.files.append(info)
    book.index()
    return book


# ---------------------------------------------------------------------------
# paper tables -> cells
# ---------------------------------------------------------------------------


def _tok(text):
    return text.replace(",", "").replace("−", "-").replace("–", "-").lstrip("+")


def _dec(token):
    return len(token.split(".", 1)[1]) if "." in token else 0


class Cell:
    __slots__ = ("r", "c", "kind", "tokens", "text", "n")

    def __init__(self, r, c, kind, tokens, text, n=None):
        self.r, self.c, self.kind, self.tokens, self.text, self.n = r, c, kind, tokens, text, n


class PaperTable:
    """Summary cells of one table (mean ± SD, median (Q1, Q3), n (%)) with their labels."""

    def __init__(self, t):
        self.table = t
        grid = self.grid = [[("" if cell.get("spanCopy") else cell.get("text", "")) for cell in row] for row in t.get("rows", [])]
        full = [[cell.get("text", "") for cell in row] for row in t.get("rows", [])]
        self.width = max((len(r) for r in grid), default=0)
        context = " ".join([t.get("caption", ""), t.get("notes", "")] + [c for row in grid[:3] for c in row])
        self.says_sd, self.says_se = bool(SD_WORD_RE.search(context)), bool(SE_WORD_RE.search(context))
        paren_sd = bool(MEAN_SD_PAREN_RE.search(context))
        medians = bool(MEDIAN_WORD_RE.search(context))
        self.head_rows = self._head_rows(grid)
        self.heads = {}
        for c in range(self.width):
            parts = []
            for r in range(self.head_rows):
                text = full[r][c].strip() if c < len(full[r]) else ""
                if text and text not in parts:
                    parts.append(text)
            self.heads[c] = " ".join(parts)
        self.last_head = {c: next((grid[r][c].strip() for r in range(self.head_rows - 1, -1, -1) if c < len(grid[r]) and grid[r][c].strip()), "")
                          for c in range(self.width)}
        self.labels, self.section = {}, {}
        section = ""
        for r in range(self.head_rows, len(grid)):
            row = grid[r]
            filled = [c for c in row if c.strip()]
            label = row[0].strip() if row else ""
            if label and len(filled) == 1:
                section = label
            self.labels[r] = label or (full[r][0].strip() if full[r] else "")
            self.section[r] = section if section != label else ""
        self.cells = []
        pairs = {}
        for c in range(1, self.width - 1):
            if MEAN_HEAD_RE.match(self.last_head.get(c, "")) and (SD_HEAD_RE.match(self.last_head.get(c + 1, "")) or SE_HEAD_RE.match(self.last_head.get(c + 1, ""))):
                pairs[c] = "se" if SE_HEAD_RE.match(self.last_head.get(c + 1, "")) else "sd"
        self.pair_kind = set(pairs.values())
        n_col = next((c for c in range(1, self.width) if N_HEAD_RE.match(self.last_head.get(c, ""))), None)
        self.n_col = n_col
        for r in range(self.head_rows, len(grid)):
            row = grid[r]
            row_n = None
            if n_col is not None and n_col < len(row) and re.match(r"^\s*\d+\s*$", row[n_col]):
                row_n = int(row[n_col])
            label_medians = bool(MEDIAN_WORD_RE.search(self.labels[r] + " " + self.section[r]))
            label_paren = bool(MEAN_SD_PAREN_RE.search(self.labels[r] + " " + self.section[r]))
            for c in range(1, len(row)):
                text = row[c]
                if not text.strip():
                    continue
                n = row_n or stats_check._group_n(self.heads.get(c, "")) or stats_check._group_n(self.labels[r])
                m = PM_RE.match(text)
                if m:
                    self.cells.append(Cell(r, c, "msd", (_tok(m.group(1)), _tok(m.group(2))), text.strip(), int(m.group(3)) if m.group(3) else n))
                    continue
                m = MEDIAN_RE.match(text)
                if m and (medians or label_medians) and not RANGE_WORD_RE.search(self.labels[r] + self.last_head.get(c, "")):
                    self.cells.append(Cell(r, c, "med", tuple(_tok(g) for g in m.groups()), text.strip(), n))
                    continue
                if c in pairs and c + 1 < len(row):
                    a, b = PLAIN_RE.match(text), PLAIN_RE.match(row[c + 1])
                    if a and b:
                        self.cells.append(Cell(r, c, "msd", (_tok(a.group(1)), _tok(b.group(1))), f"{a.group(1)} ± {b.group(1)}", n))
                    continue
                m = PAREN_RE.match(text)
                if m and (paren_sd or label_paren) and not re.search(r"[%％]|\bn\b\s*[（(]", self.labels[r]):
                    if not (float(_tok(m.group(1))).is_integer() and "." not in m.group(1) and "." in m.group(2)
                            and re.search(r"[%％]", self.heads.get(c, "") + self.section[r])):
                        self.cells.append(Cell(r, c, "msd", (_tok(m.group(1)), _tok(m.group(2))), text.strip(), n))
                        continue
                m = COUNT_RE.match(text)
                if m and ("." in m.group(3) or re.search(r"[%％]", text + self.labels[r] + self.heads.get(c, "") + self.section[r])):
                    self.cells.append(Cell(r, c, "cnt", (m.group(1), m.group(3), m.group(2)), text.strip(), int(m.group(2)) if m.group(2) else n))

    @staticmethod
    def _head_rows(grid):
        for i, row in enumerate(grid):
            hits = [c for c in row[1:] if c.strip()]
            if any(PM_RE.match(c) or MEDIAN_RE.match(c) or COUNT_RE.match(c) for c in hits):
                return i
            numbers = sum(1 for c in hits if PLAIN_RE.match(c))
            if i and hits and numbers >= 0.5 * len(hits):
                return i
        return len(grid)

    def where(self, source_label, r=None, c=None):
        return stats_check._tlabel(source_label, self.table, r, c)

    def row_name(self, r):
        return self.labels.get(r) or ""


# ---------------------------------------------------------------------------
# comparing one cell with one sample
# ---------------------------------------------------------------------------


def _fits(value, token):
    """The value rounds (or truncates) to the printed token."""
    shown, unit = float(token), 10.0 ** -_dec(token)
    eps = 1e-9 * max(1.0, abs(value))
    if abs(value - shown) <= unit / 2 + eps:
        return True
    return abs(value) >= abs(shown) - eps and abs(value) - abs(shown) < unit - eps and value * shown >= 0  # truncated


def quantiles(values, method):
    s, n = sorted(values), len(values)
    out = []
    for q in (0.25, 0.5, 0.75):
        if method == "inc":  # Excel QUARTILE.INC, R type 7, numpy
            pos = (n - 1) * q
        elif method == "exc":  # SPSS, GraphPad, R type 6
            pos = min(max((n + 1) * q - 1, 0), n - 1)
        else:  # medians of the two halves
            half = s[: n // 2], s[(n + 1) // 2:]
            part = s if q == 0.5 else (half[0] if q < 0.5 else half[1]) or s
            pos = (len(part) - 1) / 2.0
            lo = int(math.floor(pos))
            out.append((part[lo] + part[min(lo + 1, len(part) - 1)]) / 2.0 if pos != lo else part[lo])
            continue
        lo = int(math.floor(pos))
        out.append(s[lo] + (s[min(lo + 1, n - 1)] - s[lo]) * (pos - lo))
    return out  # Q1, median, Q3


def match_kind(cell, sample):
    """'sd' / 'popsd' / 'se' / 'median' when the cell is what this sample gives, else None."""
    if cell.kind == "msd":
        mean, spread = cell.tokens
        if not _fits(sample.mean, mean):
            return None
        if _fits(sample.sd, spread):
            return "sd"
        if _fits(sample.sd * math.sqrt((sample.n - 1) / sample.n), spread):
            return "popsd"
        if _fits(sample.sd / math.sqrt(sample.n), spread) and float(spread) > 0:
            return "se"
        return None
    if cell.kind == "med":
        for method in ("inc", "exc", "half"):
            q1, med, q3 = quantiles(sample.values, method)
            if _fits(med, cell.tokens[0]) and _fits(q1, cell.tokens[1]) and _fits(q3, cell.tokens[2]):
                return "median"
        # IQR written as the distance is not a pair; other definitions differ in the last digits only
    return None


NEAR = 20  # units of the last digit


def cell_matches(cell, book):
    """([(sample, kind)], weight): every sample that gives this cell, and how much one such match is worth
    (3 = practically never by chance, 0 = could easily be chance)."""
    centre = float(cell.tokens[0])
    unit = 10.0 ** -_dec(cell.tokens[0])
    if cell.kind == "msd":
        found = [(s, k) for s in book.near(centre - 1.01 * unit, centre + 1.01 * unit) for k in [match_kind(cell, s)] if k]
        spread, sunit = float(cell.tokens[1]), 10.0 ** -_dec(cell.tokens[1])
        hits = {id(s) for s, _k in found}
        near = sum(1 for s in book.near(centre - NEAR * unit, centre + NEAR * unit)
                   if id(s) not in hits and abs(s.sd - spread) <= NEAR * sunit)
        chance = (near + 1) / (2.0 * NEAR + 1) ** 2
        # few digits: 5 ± 1 is met by many samples whatever the neighbourhood looks like
        digits = sum(len(re.sub(r"\D", "", t).lstrip("0")) for t in cell.tokens)
        weight = min(3.0, max(0.0, -math.log10(min(1.0, chance))), max(0.0, digits - 2.0))
        return found, weight
    found, near = [], 0
    shown = [float(t) for t in cell.tokens]
    # 21.0 (20.0, 22.0) carries no more than 21 (20, 22)
    step = 10.0 ** -max(len(t.rstrip("0").split(".", 1)[1]) if "." in t else 0 for t in cell.tokens)
    for s in book.near_median(centre - NEAR * step - unit, centre + NEAR * step + unit):
        q1, med, q3 = s.quartiles()
        if abs(q1 - shown[1]) > NEAR * step + unit or abs(q3 - shown[2]) > NEAR * step + unit:
            continue
        if match_kind(cell, s):
            found.append((s, "median"))
        else:
            near += 1
    chance = (near + 1) / (2.0 * NEAR + 1) ** 2
    digits = sum(len(re.sub(r"\D", "", t).strip("0")) for t in cell.tokens)
    return found, min(3.0, max(0.0, -math.log10(min(1.0, chance))), max(0.0, digits - 3.0))


# ---------------------------------------------------------------------------
# which row is which variable, which column is which group
# ---------------------------------------------------------------------------


class Mapping:
    def __init__(self, rows_are, rows, cols, score):
        self.rows_are, self.rows, self.cols, self.score = rows_are, rows, cols, score
        # rows / cols: {index: (key, basis, strength)}; basis "numbers" / "names" / "map"
        self.cells = {}  # {(r, c): (variable key, group key)} given in the map file
        self.counted = {}  # {r: {"column": …, "value": …}} what an n (%) row counts
        self.counted_given = set()  # rows of `counted` that come from the map file

    def view(self, r, c):
        if (r, c) in self.cells:
            return self.cells[(r, c)]
        a, b = self.rows.get(r), self.cols.get(c)
        if not a or not b:
            return None
        return (a[0], b[0]) if self.rows_are == "variables" else (b[0], a[0])

    def ready(self, r, c):
        return (r, c) in self.cells or bool(_settled(self.rows.get(r)) and _settled(self.cols.get(c)))

    def by_name(self, r, c):
        """Only a name connects this cell with the raw data."""
        return (r, c) not in self.cells and any(x and x[1] == "names" for x in (self.rows.get(r), self.cols.get(c)))


def _settled(item):
    return bool(item) and (item[1] in ("names", "map") or item[2] >= 2.5)


STRONG_NAME = 0.95


def _best_name(label, keys, names):
    scored = sorted(((name_similarity(label, names.get(k, "")), k) for k in keys), key=lambda x: -x[0])
    if scored and scored[0][0] > 0 and (len(scored) == 1 or scored[1][0] < scored[0][0]):
        return scored[0]
    return 0.0, None


def infer_mapping(table, book, matches):
    """The reading (rows = variables or rows = groups, one family of groups) that explains most cells."""
    cells = [cell for cell in table.cells if cell.kind != "cnt"]
    if not cells:
        return _groups_by_name(table, book)
    best = None
    for rows_are in ("variables", "groups"):
        votes = defaultdict(lambda: defaultdict(dict))  # family -> group line -> group key -> {variable line: (weight, {var})}
        for cell in cells:
            found, weight = matches[(cell.r, cell.c)]
            vline, gline = (cell.r, cell.c) if rows_are == "variables" else (cell.c, cell.r)
            for sample, _kind in found:
                w = weight * (0.5 if cell.n and sample.n > cell.n else 1.0)
                for var, group in sample.views:
                    slot = votes[book.group_family[group]][gline].setdefault(group, {})
                    old = slot.get(vline)
                    slot[vline] = (max(w, old[0]) if old else w, (old[1] if old else set()) | {var})
        whole = votes.pop(ALL, {})
        smaller = set()  # columns that state fewer cases than the whole file has
        for cell in cells:
            sizes = [s.n for s, _k in matches[(cell.r, cell.c)][0] for _v, g in s.views if g == ALL]
            if cell.n and sizes and min(sizes) > cell.n:
                smaller.add(cell.c if rows_are == "variables" else cell.r)
        families = list(votes) or [ALL]
        for family in families:
            lines = {}
            for gline in set(votes.get(family, {})) | set(whole):
                options = dict(votes.get(family, {}).get(gline, {}))
                label = table.heads.get(gline, "") if rows_are == "variables" else table.row_name(gline)
                total_like = bool(TOTAL_RE.match(norm_name(label) or label))
                if gline not in smaller or total_like:
                    options.update(whole.get(gline, {}))
                ranked = []
                for group, support in options.items():
                    total = sum(w for w, _v in support.values())
                    sim = name_similarity(label, book.group_names.get(group, "")) if group != ALL else (0.95 if total_like else 0.0)
                    ranked.append((total + 1.5 * sim, total, sim, group))
                ranked.sort(key=lambda x: (-x[0], str(x[3])))
                if ranked and ranked[0][1] > 0:
                    lines[gline] = ranked[0]
            # one group cannot stand behind two columns unless the variables differ: keep the better one
            used = {}
            for gline, item in sorted(lines.items(), key=lambda x: -x[1][0]):
                if item[3] not in used:
                    used[item[3]] = gline
            whole_lines = [g for g, item in lines.items() if item[3] == ALL]
            if len(whole_lines) > 1:  # "baseline | 6 months | 12 months" with one raw column each: no single group
                named = [g for g in whole_lines if lines[g][2] >= STRONG_NAME]
                used[ALL] = named[0] if len(named) == 1 else None
            lines = {g: item for g, item in lines.items() if used.get(item[3]) == g}
            if not lines:
                continue
            mapping = _settle(table, book, matches, cells, rows_are, family, lines)
            if mapping and (best is None or mapping.score > best.score + 1e-9):
                best = mapping
    named = _by_names(table, book, cells)
    if named and (best is None or named.score > best.score):
        best = named
    return best


def _groups_by_name(table, book):
    """A table of n (%) only: the groups can only be told by their names, and all of them must be."""
    columns = sorted({cell.c for cell in table.cells})
    families = defaultdict(list)
    for key, family in book.group_family.items():
        if key != ALL and family[0] == "by":
            families[family].append(key)
    for _family, keys in sorted(families.items(), key=lambda x: str(x[0])):
        groups = {}
        for c in columns:
            label = table.heads.get(c, "")
            sim, key = _best_name(label, keys, book.group_names)
            if sim >= STRONG_NAME:
                groups[c] = (key, "names", 2.0)
            elif TOTAL_RE.match(norm_name(label) or label):
                groups[c] = (ALL, "names", 2.0)
        if len(groups) == len(columns) and sum(1 for g in groups.values() if g[0] != ALL) >= 2:
            return Mapping("variables", {}, groups, 0.0)
    return None


def _settle(table, book, matches, cells, rows_are, family, lines):
    groups = {g: item[3] for g, item in lines.items()}
    by_var = defaultdict(list)
    for cell in cells:
        vline, gline = (cell.r, cell.c) if rows_are == "variables" else (cell.c, cell.r)
        by_var[vline].append((cell, gline))
    variables = {}
    for vline, items in by_var.items():
        tally = defaultdict(float)
        for cell, gline in items:
            if gline not in groups:
                continue
            found, weight = matches[(cell.r, cell.c)]
            for var in {v for s, _k in found for v, g in s.views if g == groups[gline]}:
                tally[var] += weight
        label = table.row_name(vline) if rows_are == "variables" else table.heads.get(vline, "")
        if tally:
            ranked = sorted(((w + 1.5 * name_similarity(label, book.var_names.get(v, "")), w, v) for v, w in tally.items()), key=lambda x: (-x[0], str(x[2])))
            same_name = name_similarity(label, book.var_names.get(ranked[0][2], "")) >= STRONG_NAME
            variables[vline] = (ranked[0][2], "names" if same_name and ranked[0][1] < 1.0 else "numbers", ranked[0][1] + (3.0 if same_name else 0.0))
    # support of a group line = matched cells that agree with the chosen variables
    support = defaultdict(float)
    score = 0.0
    for cell in cells:
        vline, gline = (cell.r, cell.c) if rows_are == "variables" else (cell.c, cell.r)
        if vline in variables and gline in groups:
            found, weight = matches[(cell.r, cell.c)]
            if any((variables[vline][0], groups[gline]) in s.views for s, _k in found):
                support[gline] += weight
                score += weight + 0.01
    settled = {}
    for gline, item in lines.items():
        strength = support[gline] + (2.0 if item[2] >= STRONG_NAME else 0.0)
        if support[gline] > 0:
            settled[gline] = (item[3], "numbers", strength)
    if not settled:
        return None
    _single_matches(table, book, matches, by_var, variables, settled, support)
    # group lines without any match: by name within the same family
    known = {k for k, f in book.group_family.items() if f == family} - {v[0] for v in settled.values()}
    glines = {(cell.c if rows_are == "variables" else cell.r) for cell in cells}
    for gline in glines - set(settled):
        label = table.heads.get(gline, "") if rows_are == "variables" else table.row_name(gline)
        sim, key = _best_name(label, known, book.group_names)
        if sim >= STRONG_NAME:
            settled[gline] = (key, "names", 2.0)
    # variables without any match: by name among the variables that have these groups
    present = {v for (v, g) in book.by_view if g in {x[0] for x in settled.values()}} - {v[0] for v in variables.values()}
    for vline in set(by_var) - set(variables):
        label = table.row_name(vline) if rows_are == "variables" else table.heads.get(vline, "")
        sim, key = _best_name(label, present, book.var_names)
        if sim >= STRONG_NAME:
            variables[vline] = (key, "names", 2.0)
    rows, cols = (variables, settled) if rows_are == "variables" else (settled, variables)
    return Mapping(rows_are, rows, cols, score)


def _place(var):
    """(sheet and block, column number, reading) of a variable that is a column of the raw data."""
    if var[0] == "with":
        return _place(var[1])[:2] + (var[2],) if var[1][0] == "col" else None
    return (var[1:4], var[4], None) if var[0] == "col" else None


def _single_matches(table, book, matches, by_var, variables, settled, support):
    """A line of which only one number comes out, in a table whose groups are certain.

    With two groups and one wrong number that is all there can be. The match counts when it is rare among the samples of
    that group, and when something else speaks for the column: the other cell has the right mean or the right SD, or the
    column stands in the raw data next to the one of the neighbouring line."""
    sure = {v: item for v, item in variables.items() if _settled(item)}
    for vline, (var, basis, strength) in list(variables.items()):
        if basis != "numbers" or strength >= 2.5:
            continue
        hits, others = [], []
        for cell, gline in by_var[vline]:
            if gline not in settled:
                continue
            group = settled[gline][0]
            found, weight = matches[(cell.r, cell.c)]
            if any((var, group) in s.views for s, _k in found):
                hits.append((cell, group, support[gline] - weight, {v for s, _k in found for v, g in s.views if g == group}))
            else:
                others.append((cell, group))
        if len(hits) != 1 or not others or hits[0][2] < 4.0 or len(hits[0][3]) != 1 or hits[0][0].kind != "msd":
            continue
        cell, group = hits[0][:2]
        shown, spread = (float(t) for t in cell.tokens)
        unit, sunit = (10.0 ** -_dec(t) for t in cell.tokens)
        near = sum(1 for s in book.near(shown - NEAR * unit, shown + NEAR * unit) if abs(s.sd - spread) <= NEAR * sunit and any(g == group for _v, g in s.views))
        digits = sum(len(re.sub(r"\D", "", t).lstrip("0")) for t in cell.tokens)
        if near > 5 or digits < 4:
            continue
        half_right = False
        for other, ogroup in others:
            for sample in book.by_view.get((var, ogroup), []) if other.kind == "msd" else ():
                parts = [(other.tokens[0], sample.mean), (other.tokens[1], sample.sd)]
                if any(_fits(value, token) and len(re.sub(r"\D", "", token).lstrip("0")) >= 2 for token, value in parts):
                    half_right = True
        here, beside = _place(var), False
        for step in (-1, 1):
            line = next((v for v in (vline + step, vline + 2 * step) if v in sure), None)
            there = _place(sure[line][0]) if line is not None else None
            if here and there and here[0] == there[0] and here[2] == there[2] and 0 < (there[1] - here[1]) * step <= 2:
                beside = True
        if half_right or beside:
            variables[vline] = (var, "numbers", 2.5)


def _by_names(table, book, cells):
    """No number agrees: the reading rests on names alone and needs at least two groups and one variable."""
    best = None
    for rows_are in ("variables", "groups"):
        vlabels = {cell.r: table.row_name(cell.r) for cell in cells} if rows_are == "variables" else {cell.c: table.heads.get(cell.c, "") for cell in cells}
        glabels = {cell.c: table.heads.get(cell.c, "") for cell in cells} if rows_are == "variables" else {cell.r: table.row_name(cell.r) for cell in cells}
        families = defaultdict(list)
        for key, family in book.group_family.items():
            if key != ALL and family[0] in ("by", "head"):
                families[family].append(key)
        for family, keys in families.items():
            groups = {}
            for line, label in glabels.items():
                sim, key = _best_name(label, keys, book.group_names)
                if sim >= STRONG_NAME:
                    groups[line] = (key, "names", 2.0)
            if len(groups) < 2 or len(groups) < len(glabels):
                continue
            present = {v for (v, g) in book.by_view if g in {x[0] for x in groups.values()}}
            variables = {}
            for line, label in vlabels.items():
                sim, key = _best_name(label, present, book.var_names)
                if sim >= STRONG_NAME:
                    variables[line] = (key, "names", 2.0)
            if variables:
                score = 0.001 * len(variables)
                rows, cols = (variables, groups) if rows_are == "variables" else (groups, variables)
                if best is None or score > best.score:
                    best = Mapping(rows_are, rows, cols, score)
    return best


# ---------------------------------------------------------------------------
# what is wrong with a cell that does not come out
# ---------------------------------------------------------------------------

SCALES = (1000.0, 100.0, 10.0, 0.1, 0.01, 0.001)


def scaled(sample, k):
    out = Sample.__new__(Sample)
    out.values, out.rows, out.ref, out.views, out._q = [v * k for v in sample.values], sample.rows, sample.ref, [], None
    out.n, out.mean, out.sd = sample.n, sample.mean * k, sample.sd * k
    return out


def without_extremes(cell, sample, limit=3):
    """Leaving out up to `limit` of the smallest / largest values gives the printed numbers: (kind, dropped values)."""
    if sample.n < 5:
        return None
    pairs = sorted(sample.values)
    for k in range(1, min(limit, (sample.n - 3)) + 1):
        for low in range(0, k + 1):
            rest = pairs[low:sample.n - (k - low)]
            part = Sample(rest, [0], "")
            if part.sd > 0 and match_kind(cell, part) in ("sd", "median"):
                return pairs[:low] + pairs[sample.n - (k - low):]
    return None


def _between_neighbours(values, q, token):
    """Every definition of a quartile gives a value next to position n·q."""
    s, n = sorted(values), len(values)
    pos, unit = (n - 1) * q, 10.0 ** -_dec(token)
    lo, hi = max(0, int(math.floor(pos)) - 1), min(n - 1, int(math.ceil(pos)) + 1)
    return s[lo] - unit <= float(token) <= s[hi] + unit


def _one_digit_apart(token, value):
    """The printed token and the recomputed value differ in one digit or by two neighbouring digits swapped."""
    shown = f"{value:.{_dec(token)}f}"
    a, b = token.lstrip("-"), shown.lstrip("-")
    if len(a) != len(b) or a == b or len(re.sub(r"\D", "", a)) < 3:
        return False
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    if len(diff) == 1:
        return True
    return len(diff) == 2 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]


def fmt(value, token):
    return f"{value:.{_dec(token)}f}"


def recomputed_text(cell, sample, se=False):
    if cell.kind == "med":
        q1, med, q3 = quantiles(sample.values, "inc")
        return f"{fmt(med, cell.tokens[0])} ({fmt(q1, cell.tokens[1])}, {fmt(q3, cell.tokens[2])})"
    spread = sample.sd / math.sqrt(sample.n) if se else sample.sd
    return f"{fmt(sample.mean, cell.tokens[0])} ± {fmt(spread, cell.tokens[1])}"


def _units_off(value, token):
    return abs(value - float(token)) / 10.0 ** -_dec(token)


def judge_cell(cell, samples, table, siblings, weight=3.0, whole=False):
    """{status, note, …} for a cell whose variable and group are settled.

    samples: the raw samples of this variable and group; siblings: [(name, [samples])] of the other groups."""
    for sample in samples:
        kind = match_kind(cell, sample)
        if kind in ("sd", "median"):
            return {"status": "match", "sample": sample}
        if kind == "popsd":
            return {"status": "match", "sample": sample, "note": "用的是除以 n 的总体标准差"}
        if kind == "se":
            if table.says_se or "se" in table.pair_kind:
                return {"status": "match", "sample": sample, "note": "标准误"}
            if table.says_sd or "sd" in table.pair_kind:
                return {"status": "differ", "sample": sample, "problem": "se_as_sd", "note": "± 后面是标准误，表里写的是标准差"}
            return {"status": "match", "sample": sample, "note": "± 后面是标准误，表里没有写明", "unstated": True}
    sample = samples[0]
    if cell.n:
        sample = min(samples, key=lambda s: abs(s.n - cell.n))
    if cell.kind == "msd":
        spreads = [sample.sd]
        if table.says_se or not table.says_sd:
            spreads.append(sample.sd / math.sqrt(sample.n))
        spread = min(spreads, key=lambda s: _units_off(s, cell.tokens[1]))
        off_mean, off_spread = abs(sample.mean - float(cell.tokens[0])), abs(spread - float(cell.tokens[1]))
        if _units_off(sample.mean, cell.tokens[0]) <= 1.51 and _units_off(spread, cell.tokens[1]) <= 1.51:
            return {"status": "close", "sample": sample, "note": "只差最后一位"}
        if off_mean <= 0.01 * spread and off_spread <= 0.01 * spread:
            return {"status": "close", "sample": sample, "note": "差别不到标准差的 1%"}
    else:
        parts = [min(_units_off(quantiles(sample.values, m)[i], cell.tokens[j]) for m in ("inc", "exc", "half")) for j, i in ((0, 1), (1, 0), (2, 2))]
        if max(parts) <= 1.51:
            return {"status": "close", "sample": sample, "note": "只差最后一位"}
        if parts[0] <= 0.51 and all(_between_neighbours(sample.values, q, cell.tokens[j]) for q, j in ((0.25, 1), (0.75, 2))):
            return {"status": "close", "sample": sample, "note": "中位数一致，四分位数的算法不同"}
    for name, others in siblings if weight >= 1.5 else ():
        if any(match_kind(cell, s) in ("sd", "median") for s in others):
            return {"status": "differ", "sample": sample, "problem": "other_group", "other": name, "note": f"这是“{name}”的数"}
    if whole and cell.kind == "msd" and len(siblings) >= 2 and not _fits(sample.mean, cell.tokens[0]):
        if _fits(math.fsum(others[0].mean for _n, others in siblings) / len(siblings), cell.tokens[0]):
            return {"status": "differ", "sample": sample, "problem": "unweighted", "note": "等于各组均值的简单平均"}
    dropped = without_extremes(cell, sample) if weight >= 2.0 else None
    if dropped:
        values = "、".join(f"{v:g}" for v in dropped)
        return {"status": "differ", "sample": sample, "problem": "excluded", "dropped": [round(v, 6) for v in dropped],
                "note": f"去掉 {len(dropped)} 个最大或最小的值（{values}）后正好对得上"}
    out = {"status": "differ", "sample": sample, "problem": "value"}
    if cell.kind == "msd":
        mean_ok, sd_ok = _fits(sample.mean, cell.tokens[0]), _fits(sample.sd, cell.tokens[1])
        if mean_ok:
            out["problem"], out["note"] = "spread", "均值一致，标准差不同"
        elif sd_ok:
            out["problem"], out["note"] = "mean", "标准差一致，均值不同"
        bad = [(t, v) for t, v, ok in ((cell.tokens[0], sample.mean, mean_ok), (cell.tokens[1], sample.sd, sd_ok)) if not ok]
        if len(bad) == 1 and _one_digit_apart(*bad[0]):
            out["typo"] = True
            out["note"] = (out.get("note", "") + "，像是抄错了一位数字").lstrip("，")
    return out


# ---------------------------------------------------------------------------
# tests on the raw values
# ---------------------------------------------------------------------------


def _norm_sf2(z):
    return stats_check.p_z(z)


def _ranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks, ties, i = [0.0] * len(values), 0.0, 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2.0 + 1
        t = j - i + 1
        ties += t ** 3 - t
        i = j + 1
    return ranks, ties


def _exact_rank_sum(n1, n2, u):
    """Two-sided exact P of Mann-Whitney U (no ties)."""
    counts = [1] + [0] * (n1 * n2)
    for i in range(1, n1 + 1):  # product of (1 - q^(n2+i)) / (1 - q^i)
        for k in range(n1 * n2, n2 + i - 1, -1):
            counts[k] -= counts[k - n2 - i]
        for k in range(i, n1 * n2 + 1):
            counts[k] += counts[k - i]
    total = math.comb(n1 + n2, n1)
    tail = sum(counts[: int(min(u, n1 * n2 - u)) + 1])
    return min(1.0, 2.0 * tail / total)


def _exact_signed_rank(n, w):
    top = n * (n + 1) // 2
    counts = [1] + [0] * top
    for i in range(1, n + 1):
        for k in range(top, i - 1, -1):
            counts[k] += counts[k - i]
    return min(1.0, 2.0 * sum(counts[: int(min(w, top - w)) + 1]) / 2 ** n)


def test_p_values(groups, chi_square_pvalue, paired=False):
    """{test name: P} of the usual tests for two or more lists of numbers."""
    out = {}
    k = len(groups)
    if any(len(g) < 2 for g in groups):
        return out
    stats = [(math.fsum(g) / len(g), Sample(g, [0], "").sd, len(g)) for g in groups]
    if k == 2:
        (m1, s1, n1), (m2, s2, n2) = stats
        if s1 > 0 or s2 > 0:
            out["t 检验"] = stats_check.p_t(abs(stats_check.t_from_summary(m1, s1, n1, m2, s2, n2)), n1 + n2 - 2)
            if s1 > 0 and s2 > 0:
                out["Welch t 检验"] = stats_check.p_t(abs(stats_check.t_from_summary(m1, s1, n1, m2, s2, n2, welch=True)), stats_check.welch_df(s1, n1, s2, n2))
        ranks, ties = _ranks(list(groups[0]) + list(groups[1]))
        n = n1 + n2
        u = sum(ranks[:n1]) - n1 * (n1 + 1) / 2.0
        var = n1 * n2 / 12.0 * ((n + 1) - ties / (n * (n - 1)))
        if var > 0:
            d = abs(u - n1 * n2 / 2.0)
            out["秩和检验"] = _norm_sf2(d / math.sqrt(var))
            out["秩和检验（连续性校正）"] = _norm_sf2(max(0.0, d - 0.5) / math.sqrt(var))
            if not ties and n1 * n2 <= 2500:
                out["秩和检验（精确）"] = _exact_rank_sum(n1, n2, u)
        if paired and n1 == n2:
            diff = [a - b for a, b in zip(*groups)]
            d = Sample(diff, [0], "")
            if d.sd > 0:
                out["配对 t 检验"] = stats_check.p_t(abs(d.mean) / (d.sd / math.sqrt(d.n)), d.n - 1)
            nz = [x for x in diff if x]
            if len(nz) >= 3:
                ranks, ties = _ranks([abs(x) for x in nz])
                w, m = sum(r for r, x in zip(ranks, nz) if x > 0), len(nz)
                var = m * (m + 1) * (2 * m + 1) / 24.0 - ties / 48.0
                dist = abs(w - m * (m + 1) / 4.0)
                out["符号秩检验"] = _norm_sf2(dist / math.sqrt(var))
                if not ties and m <= 60:
                    out["符号秩检验（精确）"] = _exact_signed_rank(m, w)
        return out
    total = sum(n for _m, _s, n in stats)
    grand = math.fsum(m * n for m, _s, n in stats) / total
    between = math.fsum(n * (m - grand) ** 2 for m, _s, n in stats) / (k - 1)
    within = math.fsum((n - 1) * s * s for _m, s, n in stats)
    if within > 0 and total > k:
        out["单因素方差分析"] = stats_check.p_f(between / (within / (total - k)), k - 1, total - k)
    flat = [v for g in groups for v in g]
    ranks, ties = _ranks(flat)
    h, at = 0.0, 0
    for g in groups:
        h += sum(ranks[at: at + len(g)]) ** 2 / len(g)
        at += len(g)
    h = 12.0 / (total * (total + 1)) * h - 3 * (total + 1)
    correction = 1 - ties / (total ** 3 - total)
    if correction > 0:
        out["Kruskal-Wallis 检验"] = chi_square_pvalue(max(0.0, h / correction), k - 1)
    return out


def judge_p(text, candidates, alpha=0.05):
    """('ok' / 'flip' / 'other', nearest test) for a printed P and the P values of the usual tests."""
    parsed = stats_check._p_cell(text)
    if not parsed or not candidates:
        return None
    sign, p, dec = parsed
    half = 0.5 * 10 ** -dec
    nearest = min(candidates, key=lambda k: abs(candidates[k] - p))
    for name, value in candidates.items():
        if sign == "=" and (abs(value - p) <= max(half, 0.05 * p) + 1e-12):
            return "ok", name
        if sign in ("<", "<=") and value <= p + half * 0.02:
            return "ok", name
        if sign in (">", ">=") and value >= p - half * 0.02:
            return "ok", name
    if sign in ("<", "<="):
        reported = True if p <= alpha else None
    elif sign in (">", ">="):
        reported = False if p >= alpha else None
    else:
        reported = p < alpha
    if reported is not None and all((v < alpha) != reported for v in candidates.values()):
        margin = min(abs(math.log(max(v, 1e-12) / alpha)) for v in candidates.values())
        return ("flip" if margin > 0.1 else "other"), nearest
    return "other", nearest


# ---------------------------------------------------------------------------
# the check
# ---------------------------------------------------------------------------


def _basis_text(mapping, r, c):
    if (r, c) in mapping.cells or any(x and x[1] == "map" for x in (mapping.rows.get(r), mapping.cols.get(c))):
        return "按给定的对应关系"
    return "按名称对应" if mapping.by_name(r, c) else "按数值对应"


def _source_text(book, view, sample):
    var, group = view
    src = book.group_source.get(group)
    if group == ALL or not src or not src.get("value"):
        return sample.ref
    return f"{book.var_source.get(var, sample.ref)}，{src.get('name') or src['column'].split('!')[-1]} = {src['value']}"


def load_map(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except OSError as exc:
        raise SystemExit(f"对应关系文件打不开: {path}（{exc.strerror}）")
    except ValueError as exc:
        raise SystemExit(f"对应关系文件不是完整的 JSON: {path}（{exc}）")
    if not isinstance(data, dict) or not isinstance(data.get("tables"), list):
        raise SystemExit(f"对应关系文件格式不对: {path}（需要 {{\"tables\": [...]}}，照 data 生成的 .rawmap.json 填）")
    return data


def _map_ref(book, ref):
    if ref not in book.columns:
        near = [k for k in book.columns if k.split("#")[0] == str(ref).split("#")[0]][:3]
        raise SystemExit(f"对应关系文件里的列找不到: {ref}" + (f"（写法如 {near[0]}）" if near else ""))
    return book.columns[ref]


MAP_LINE_RE = re.compile(r"^\s*(?:行|row)\s*(\d+)|^\s*(?:列|col(?:umn)?)\s*(\d+)", re.I)
MAP_CELL_RE = re.compile(r"^\s*(?:行|row)\s*(\d+)\s*(?:列|col(?:umn)?)\s*(\d+)", re.I)


def _line_key(table, side, index):
    """"行5 收缩压" / "列3 对照组 (n=45)": the number makes it unique, the text is for the reader."""
    if side == "columns":
        return f"列{index + 1} {table.heads.get(index, '')}".strip()
    return f"行{index + 1} " + " · ".join(x for x in (table.section.get(index, ""), table.row_name(index)) if x)


def mapping_from_file(table, book, entry, mapping):
    """The model's answers go on top of what was inferred. A value given in the file wins; null and "auto" leave things as they are."""
    rows_are = entry.get("rowsAre") or (mapping.rows_are if mapping else "variables")
    if rows_are not in ("variables", "groups"):
        raise SystemExit("对应关系文件里 rowsAre 只能是 variables 或 groups")
    if mapping is None or mapping.rows_are != rows_are:
        mapping = Mapping(rows_are, {}, {}, 0.0)
    where = f"对应关系文件，表 {entry.get('table')}"

    def variable(ref):
        block, c = _map_ref(book, ref)
        return ("col",) + block.key + (c,)

    def group(spec):
        if spec == "all":
            return ALL
        if not isinstance(spec, dict):
            raise SystemExit(f"{where}: 分组要写成 {{\"column\": \"文件#工作表!列\", \"value\": \"组的取值\"}} 或 \"all\"，不能是 {spec}")
        block, c = _map_ref(book, spec.get("column", ""))
        value = str(spec.get("value", "")).strip()
        if value == "":
            return ("head", norm_name(block.names.get(c, "")) or block.names.get(c, ""))
        key, _family = _group_key(block, c, re.sub(r"\.0+$", "", value))
        if key not in book.group_names:
            raise SystemExit(f"{where}: {spec.get('column')} 里没有取值 {value}")
        return key

    for side, target in (("rows", mapping.rows), ("columns", mapping.cols)):
        is_var = (side == "rows") == (rows_are == "variables")
        lines = sorted(table.labels) if side == "rows" else sorted(table.heads)
        for label, spec in (entry.get(side) or {}).items():
            if not spec or spec == "auto":
                continue
            m = MAP_LINE_RE.match(label)
            line = int(m.group(1) or m.group(2)) - 1 if m else next(
                (k for k in lines if (table.row_name(k) if side == "rows" else table.heads[k]) == label), None)
            if line not in lines:
                raise SystemExit(f"{where} 里没有这一{'行' if side == 'rows' else '列'}: {label}")
            if side == "rows" and is_var and isinstance(spec, dict):  # an n (%) row: which value of which column it counts
                _map_ref(book, spec.get("column", ""))
                mapping.counted[line] = {"column": spec["column"], "value": re.sub(r"\.0+$", "", str(spec.get("value", "")).strip())}
                mapping.counted_given.add(line)
                continue
            key = variable(spec) if is_var else group(spec)
            if not (target.get(line) and target[line][0] == key and _settled(target[line])):
                target[line] = (key, "map", 5.0)
    for label, spec in (entry.get("cells") or {}).items():
        m = MAP_CELL_RE.match(label)
        if not m or not spec:
            raise SystemExit(f"{where}: cells 要写成 {{\"行5 列3\": \"文件#工作表!列\"}}，不能是 {label}")
        spec = spec if isinstance(spec, dict) else {"column": spec}
        view = (variable(spec.get("column", "")), group(spec["group"]) if spec.get("group") else ALL)
        if not book.by_view.get(view):
            raise SystemExit(f"{where}: {label} 指定的列和分组里没有两个以上的数")
        mapping.cells[(int(m.group(1)) - 1, int(m.group(2)) - 1)] = view
    return mapping


def map_template(tables, book, mappings):
    """What was matched and what was not, in the form --data-map reads."""
    files = []
    for info in book.files:
        sheets = []
        for sheet in info["sheets"]:
            columns = []
            for block in sheet["blocks"]:
                cats = block.category_columns()
                numeric = set(block.numeric_columns())
                for c in range(block.width):
                    if c not in cats and c not in numeric:
                        continue
                    item = {"column": block.ref(c), "name": " ".join(x for x in (block.tops.get(c, ""), block.names.get(c, "")) if x)}
                    if c in cats:
                        item["values"] = dict(Counter(cats[c].values()))
                    if c in numeric:
                        item["n"] = len(block.numbers[c])
                    columns.append(item)
            sheets.append({"sheet": sheet["sheet"], "columns": columns[:200]})
        files.append({"file": info["file"], "sheets": sheets})

    def text(kind, item):
        """null = not matched; "auto" = matched in a way that is not one plain column."""
        if not _settled(item):
            return None
        key = item[0]
        if kind == "variable":
            return book.var_source.get(key) if key[0] == "col" else "auto"
        if key == ALL:
            return "all"
        source = book.group_source.get(key) or {}
        return {"column": source.get("column"), "value": source.get("value", "")} if key[0] in ("by", "head") else "auto"

    out = []
    for table, mapping in zip(tables, mappings):
        by_rows = not mapping or mapping.rows_are == "variables"
        counts = {c.r for c in table.cells if c.kind == "cnt"}
        rows = {}
        for r in sorted({c.r for c in table.cells}):
            if r in counts and by_rows:
                rows[_line_key(table, "rows", r)] = mapping.counted.get(r) if mapping else None
            else:
                rows[_line_key(table, "rows", r)] = text("variable" if by_rows else "group", mapping.rows.get(r) if mapping else None)
        out.append({
            "table": table.table.get("index", 0) + 1, "caption": table.table.get("caption", "")[:200], "rowsAre": "variables" if by_rows else "groups",
            "rows": rows, "columns": {_line_key(table, "columns", c): text("group" if by_rows else "variable", mapping.cols.get(c) if mapping else None)
                                      for c in sorted({c.c for c in table.cells})},
            "cells": {},
        })
    return {"_说明": ["null 是脚本没对上的行和列，\"auto\" 是脚本已经对上、不用管的。把 null 改成原始数据里的列（写法见 files），再用 --data-map 传回来重查；真的没有对应数据的留着 null。",
                   "变量写 \"文件#工作表!列\"；例数（百分比）那种行写 {\"column\": \"文件#工作表!列\", \"value\": \"要数的取值\"}。",
                   "分组写 {\"column\": \"文件#工作表!列\", \"value\": \"组的取值\"}；原始数据里一列就是一组时 value 留空；全体写 \"all\"。",
                   "一行的几个数在原始数据里各占一列时（治疗前、治疗后各一列），写在 cells 里：{\"行5 列3\": \"文件#工作表!列\"}，"
                   "只算其中一组时写 {\"column\": \"…\", \"group\": {\"column\": \"…\", \"value\": \"…\"}}。"],
            "tables": out, "files": files}


def _counts(table, book, mapping, source_label):
    """n (%) cells against the category columns: {(r, c): result}; needs settled group columns."""
    results = {}
    if not mapping or mapping.rows_are != "variables":
        return results
    groups = {c: item for c, item in mapping.cols.items() if _settled(item)}
    rows = defaultdict(list)
    for cell in table.cells:
        if cell.kind == "cnt" and cell.c in groups:
            rows[cell.r].append(cell)
    waiting, taken = [], {}

    def settle(r, cells, option, basis):
        _same, _sim, level, name, ref, got, size = option
        taken[(ref, level)] = r
        mapping.counted.setdefault(r, {"column": ref, "value": level})
        for cell in cells:
            count, total = got[cell.c], size[cell.c]
            pct = 100.0 * count / total if total else 0.0
            shown = int(cell.tokens[0])
            ok = count == shown
            result = {"status": "match" if ok else "differ", "problem": "" if ok else "count", "raw": f"{count} ({pct:.{_dec(cell.tokens[1])}f})", "n": total,
                      "source": f"{ref}（{name}）= {level}", "basis": basis, "count": count}
            if not ok and shown and count % shown == 0 and _fits(pct, cell.tokens[1]):
                result.update(status="match", problem="", note=f"原始数据里每人 {count // shown} 行")
            results[(cell.r, cell.c)] = result

    for r, cells in rows.items():
        label, section = table.row_name(r), table.section.get(r, "")
        options = []
        given = mapping.counted[r] if r in mapping.counted_given else None
        for var, name, levels, ref, sheet_key in book.categories:
            if given and given["column"] != ref:
                continue
            members = {}
            for cell in cells:
                key = groups[cell.c][0]
                rows_of = set(levels) if key == ALL else book.sheet_groups.get((sheet_key, key))
                own = [book.group_source.get(k, {}).get("column") for k in ((key,) if key[0] != "and" else key[1:])]
                if rows_of is None or ref in own:  # the column that makes the groups cannot be counted within them
                    break
                members[cell.c] = [levels[i] for i in rows_of if i in levels]
            if len(members) < len(cells):
                continue
            for level in set(levels.values()):
                if given and _fold(level) != _fold(given["value"]):
                    continue
                got = {c: sum(1 for x in vals if x == level) for c, vals in members.items()}
                size = {c: len(vals) for c, vals in members.items()}
                same = sum(1 for cell in cells if got[cell.c] == int(cell.tokens[0]))
                sim_level = name_similarity(label, level) if _cell_number(level) is None else 0.0
                sim_name = max(name_similarity(section, name) if section else 0.0, name_similarity(label, name))
                options.append((same, sim_level + sim_name, level, name, ref, got, size))
        if not options:
            if given:
                raise SystemExit(f"对应关系文件: {given['column']} 里没有取值 {given['value']}，或这一列和分组不在同一张工作表")
            continue
        options.sort(key=lambda x: (-x[0], -x[1], str(x[2])))
        full = [o for o in options if o[0] == len(cells)]
        pick, basis = None, ""
        if given:
            pick, basis = options[0], "按给定的对应关系"
        elif full and (len(cells) >= 2 or full[0][1] >= STRONG_NAME):
            pick, basis = full[0], "按数值对应"
        else:
            named = [o for o in options if name_similarity(label, o[2]) >= STRONG_NAME or (o[1] >= 1.6)]
            named.sort(key=lambda x: (-x[1], -x[0]))
            if named and (len(named) == 1 or named[1][1] < named[0][1]):
                pick, basis = named[0], "按名称对应"
        if pick:
            settle(r, cells, pick, basis)
        else:
            waiting.append((r, cells, options))
    # a row that comes out in all groups but one, next to rows that settle the category column: the value nobody else uses
    for r, cells, options in waiting:
        near = {ref for (ref, _level), rr in taken.items() if abs(rr - r) <= 6 and table.section.get(rr) == table.section.get(r)
                and all(results[(cell.r, cell.c)]["status"] == "match" for cell in rows[rr])}
        close = [o for o in options if o[4] in near and (o[4], o[2]) not in taken and len(cells) >= 2 and o[0] == len(cells) - 1
                 and any(cell.tokens[0] != "0" and o[5][cell.c] == int(cell.tokens[0]) for cell in cells)]
        if len(close) == 1:
            settle(r, cells, close[0], "按数值对应")
    return results


PROBLEM_TEXT = {
    "se_as_sd": "± 后面的数是标准误，表注写的却是标准差。标准误总比标准差小，会让数据看起来比实际更集中。",
    "excluded": "用全部数据算不出这个数，去掉少数极端值后才正好对得上。如果确实剔除了数据，请在方法里写明剔除标准和个数。",
    "other_group": "这个数和原始数据里另一个组的结果相同，两组的数可能填反或填串了。",
    "other_row": "这个数和同一组另一行的结果完全相同，多半是复制了旁边一行却忘了改。",
    "unweighted": "合计一列的均值等于各组均值的简单平均，没有按各组人数加权。各组人数不等时，这样算出来的不是全体的均值。",
    "value": "按原始数据重算的结果和表里不同，四舍五入解释不了。",
    "mean": "标准差和原始数据一致，均值不同。",
    "spread": "均值和原始数据一致，标准差不同。",
    "count": "按原始数据数出来的例数和表里不同。",
}
PROBLEM_NAMES = {"se_as_sd": "标准误写成了标准差", "excluded": "去掉极端值才对得上", "other_group": "和另一组的结果相同", "other_row": "和另一行的结果相同", "value": "数值不同", "mean": "均值不同",
                 "spread": "标准差不同", "count": "例数不同", "unweighted": "合计没有按人数加权", "close": "只差最后一位或算法不同", "se_unstated": "没写明是标准误"}
CAUTION = "先确认对应的列、分组和纳入范围没有弄错，再请作者说明。"


def check_raw_match(rich_tables, paths, source_label, chi_square_pvalue, data_map=None):
    """(findings, trace) — trace goes to findings.json["rawMatch"] and to the report."""
    book = load_book(paths)
    findings, trace, tables, mappings = [], [], [], []
    wanted = {int(e.get("table", 0)): e for e in (data_map or {}).get("tables", []) if isinstance(e, dict)}
    for t in rich_tables or []:
        table = PaperTable(t)
        if not table.cells:
            continue
        number = t.get("index", 0) + 1
        matches = {(cell.r, cell.c): cell_matches(cell, book) for cell in table.cells if cell.kind != "cnt"}
        mapping = infer_mapping(table, book, matches)
        if number in wanted:
            mapping = mapping_from_file(table, book, wanted[number], mapping)
        tables.append(table)
        mappings.append(mapping)
        entry, found = _check_table(table, book, mapping, matches, source_label, chi_square_pvalue)
        trace.append(entry)
        findings += found
    totals = Counter()
    for entry in trace:
        totals.update(entry["counts"])
    return findings, {
        "files": [info["file"] for info in book.files], "tables": trace, "counts": dict(totals), "truncated": book.truncated,
        "template": map_template(tables, book, mappings) if tables else None,
    }


def _row_scale(table, book, mapping, cells):
    """A unit change that makes at least two cells of one variable come out (g and mg, 0.45 and 45 %)."""
    for k in SCALES:
        hits = 0
        for cell in cells:
            samples = book.by_view.get(mapping.view(cell.r, cell.c) or (), [])
            if any(match_kind(cell, scaled(s, k)) for s in samples):
                hits += 1
        if hits >= 2 and hits >= 0.5 * len(cells):
            return k
    return None


def _doubtful_lines(table, book, mapping, results):
    """Columns whose group was guessed from numbers alone, with too little to show for it."""
    out = []
    if not mapping:
        return out
    by_column = mapping.rows_are == "variables"
    for line, item in (mapping.cols if by_column else mapping.rows).items():
        if item[1] != "numbers":
            continue
        label = table.heads.get(line, "") if by_column else table.row_name(line)
        if name_similarity(label, book.group_names.get(item[0], "")) >= STRONG_NAME or item[0] == ALL and TOTAL_RE.match(norm_name(label) or label):
            continue
        used = [res for (r, c), res in results.items() if (c if by_column else r) == line]
        good = sum(1 for res in used if res["status"] != "differ")
        n, sizes = stats_check._group_n(label), [res["n"] for res in used]
        if good < 2 or len(used) - good > good or (n and sizes and not 0.7 * n <= max(sizes) <= 1.3 * n):
            out.append(line)
    return out


def _check_table(table, book, mapping, matches, source_label, chi_square_pvalue):
    findings, results = [], {}
    lines = defaultdict(list)
    for cell in table.cells:
        if cell.kind != "cnt" and mapping:
            lines[cell.r if mapping.rows_are == "variables" else cell.c].append(cell)
    for _line, cells in lines.items():
        ready = [cell for cell in cells if mapping.ready(cell.r, cell.c) and book.by_view.get(mapping.view(cell.r, cell.c))]
        scale = None
        if ready and not any(match_kind(cell, s) for cell in ready for s in book.by_view[mapping.view(cell.r, cell.c)]):
            scale = _row_scale(table, book, mapping, ready)
        for cell in ready:
            view = mapping.view(cell.r, cell.c)
            samples = book.by_view[view]
            siblings = []
            for other in ready:
                if other is not cell:
                    oview = mapping.view(other.r, other.c)
                    if oview != view:
                        siblings.append((book.group_names.get(oview[1], ""), book.by_view[oview]))
            if scale:
                samples = [scaled(s, scale) for s in samples]
                siblings = [(name, [scaled(s, scale) for s in group]) for name, group in siblings]
            result = judge_cell(cell, samples, table, siblings, matches[(cell.r, cell.c)][1], view[1] == ALL)
            sample = result["sample"]
            if result["status"] == "differ" and mapping.by_name(cell.r, cell.c) and sample.sd > 0 and cell.kind == "msd":
                # same name but another scale altogether: probably another quantity, not a wrong number
                if abs(sample.mean - float(cell.tokens[0])) > 3 * max(sample.sd, float(cell.tokens[1])) and not result.get("dropped"):
                    continue
            if scale:
                result["note"] = "；".join(x for x in (result.get("note", ""), f"单位换算 ×{scale:g}") if x)
            result.update(raw=recomputed_text(cell, sample, se=result.get("note", "").startswith("标准误") or result.get("unstated", False)),
                          n=sample.n, source=_source_text(book, view, sample), basis=_basis_text(mapping, cell.r, cell.c), view=view)
            results[(cell.r, cell.c)] = result
    for line in _doubtful_lines(table, book, mapping, results):
        for cell in table.cells:
            if (cell.c if mapping.rows_are == "variables" else cell.r) == line and (results.get((cell.r, cell.c)) or {}).get("status") == "differ":
                del results[(cell.r, cell.c)]
        target = mapping.cols if mapping.rows_are == "variables" else mapping.rows
        target[line] = target[line][:2] + (0.0,)  # no longer good enough to compare counts, n and P with
    # a cell outside the mapping whose numbers are found in the raw data all the same
    for cell in table.cells:
        if cell.kind == "cnt" or (cell.r, cell.c) in results:
            continue
        found, weight = matches[(cell.r, cell.c)]
        if found and weight >= 2.5:
            sample = found[0][0]
            results[(cell.r, cell.c)] = {"status": "match", "sample": sample, "raw": recomputed_text(cell, sample, se=found[0][1] == "se"), "n": sample.n,
                                         "source": _source_text(book, sample.views[0], sample), "basis": "按数值对应", "loose": True}
    counted = _counts(table, book, mapping, source_label)
    if mapping and not mapping.rows and not mapping.counted_given and 2 * sum(1 for res in counted.values() if res["status"] == "match") <= len(counted):
        counted, mapping.counted, mapping.cols = {}, {}, {}  # only the group names agree and hardly a number: another data set
    results.update(counted)

    _mark_other_rows(table, mapping, matches, results)

    compared = [res for res in results.values() if not res.get("loose")]
    differ = [res for res in compared if res["status"] == "differ"]
    where = table.where(source_label)
    size_findings = _check_group_sizes(table, book, mapping, results, source_label)
    # most of the table is different: another data set or another selection, one signal instead of dozens
    if len(differ) >= 6 and len(differ) > 0.5 * len(compared):
        examples = []
        for cell in table.cells:
            res = results.get((cell.r, cell.c))
            if res and res["status"] == "differ" and len(examples) < 6:
                examples.append({"row": table.row_name(cell.r), "column": table.heads.get(cell.c, ""), "reported": cell.text, "recomputed": res["raw"]})
        findings.append({
            "type": "raw_table_mismatch", "severity": "medium", "location": where,
            "stat": {"mismatched": len(differ), "comparedCells": len(compared), "examples": examples, "rawFile": "、".join(i["file"] for i in book.files)},
            "explanation": f"这张表能对应到原始数据的 {len(compared)} 个数里，有 {len(differ)} 个和重算结果不同。差得这么多，更像是数据版本、纳入排除标准或"
                           "缺失值处理不同，而不是个别数字抄错。请确认给的是不是最终分析用的那份数据。",
        })
    else:
        close, single = [], defaultdict(list)
        for cell in table.cells:
            res = results.get((cell.r, cell.c))
            if not res or res.get("loose"):
                continue
            if res["status"] == "close":
                close.append((cell, res))
            if res["status"] != "differ":
                continue
            if cell.c in size_findings and cell.n and res["n"] > cell.n:  # other people are in there: no wonder the number differs
                size_findings[cell.c]["stat"].setdefault("cells", []).append(f"{table.row_name(cell.r)}：{cell.text} / {res['raw']}")
                continue
            line = cell.c if mapping.rows_are == "variables" else -cell.r
            key = (line, res["problem"])
            if res["problem"] == "se_as_sd":  # one habit for the whole table
                key = ("table", res["problem"])
            elif res["problem"] == "count":  # 男 one more, 女 one fewer: the same slip
                key = (line, res["problem"], res["source"].rsplit("= ", 1)[0])
            single[key].append(_cell_finding(table, book, mapping, cell, res, results, source_label))
        for key, items in single.items():
            enough = 2 if key[0] == "table" or len(key) == 3 else 4
            findings += items if len(items) < enough else [_folded(key[0], key[1], items)]
        if close:
            findings.append({
                "type": "raw_value_mismatch", "severity": "low", "location": where,
                "stat": {"problem": "close", "count": len(close),
                         "cells": [f"{table.row_name(c.r)}：{c.text} / {r['raw']}" for c, r in close[:6]]},
                "explanation": f"有 {len(close)} 个数和按原始数据重算的结果只差最后一位，或四分位数的算法不同。多半是分步四舍五入或软件差异，通常不用改，按同一种算法统一即可。",
            })
        unstated = [cell for cell in table.cells if (results.get((cell.r, cell.c)) or {}).get("unstated")]
        if len(unstated) >= 2:
            findings.append({
                "type": "raw_value_mismatch", "severity": "low", "location": where,
                "stat": {"problem": "se_unstated", "count": len(unstated), "cells": [c.text for c in unstated[:6]]},
                "explanation": "按原始数据重算，这张表 ± 后面的数是标准误，但表题、表头和表注都没有写明，读者会当成标准差。请写明是 SE 还是 SD。",
            })
    for finding in size_findings.values():
        cells = finding["stat"].get("cells")
        if cells:
            finding["explanation"] += f"这一列有 {len(cells)} 个数和重算结果不同，多半也是这个原因，不再逐个列出。"
    findings += size_findings.values()
    p_results, p_findings = _check_p(table, book, mapping, results, source_label, chi_square_pvalue)
    findings += p_findings

    rows = []
    for r in sorted({cell.r for cell in table.cells}):
        cells = []
        for cell in table.cells:
            if cell.r != r:
                continue
            res = results.get((cell.r, cell.c))
            item = {"column": cell.c + 1, "head": table.heads.get(cell.c, ""), "paper": cell.text, "status": res["status"] if res else "missing"}
            if res:
                item.update({"raw": res["raw"], "n": res["n"], "source": res["source"], "basis": res["basis"]})
                if res.get("note"):
                    item["note"] = res["note"]
            cells.append(item)
        row = {"row": r + 1, "label": " · ".join(x for x in (table.section.get(r, ""), table.row_name(r)) if x), "cells": cells}
        if r in p_results:
            row["p"] = p_results[r]
        rows.append(row)
    counts = Counter(c["status"] for row in rows for c in row["cells"])
    entry = {"table": table.table.get("index", 0) + 1, "name": table.table.get("name", ""), "caption": table.table.get("caption", "")[:200],
             "counts": {k: counts.get(k, 0) for k in ("match", "close", "differ", "missing")}, "rows": rows}
    return entry, findings


def _folded(line, problem, items):
    """Several cells with the same difference have one cause: one signal, placed at the first of them."""
    stats = [f["stat"] for f in items]
    place = "同一张表" if line == "table" else "同一列" if line > 0 else "同一行"
    if line == "table":
        names = [x["row"] + "，" + re.sub(r"\s*[（(]\s*n\s*=\s*\d+\s*[)）]", "", x["column"], flags=re.I) for x in stats]
    else:
        names = [x["row"] if line > 0 else x["column"] for x in stats]
    stat = {"problem": problem, "count": len(items), "basis": stats[0]["basis"], "source": stats[0]["source"],
            "cells": [f"{name}：{x['reported']} / {x['recomputed']}" for name, x in zip(names, stats)]}
    if line != "table":
        stat["column" if line > 0 else "row"] = stats[0]["column" if line > 0 else "row"]
    return {
        "type": items[0]["type"], "severity": min((f["severity"] for f in items), key=("high", "medium", "low").index),
        "location": f"{items[0]['location']} 等 {len(items)} 处", "stat": stat,
        "explanation": f"{place}里有 {len(items)} 个数是同一种差别，应当是同一个原因。" + PROBLEM_TEXT[problem] + CAUTION,
    }


def _mark_other_rows(table, mapping, matches, results):
    """A wrong cell that is, to the last digit, the result of another row of the same group: copied and not changed."""
    if not mapping:
        return
    by_column = mapping.rows_are == "variables"
    cells = {(cell.r, cell.c): cell for cell in table.cells}
    for (r, c), res in results.items():
        cell = cells[(r, c)]
        if res["status"] != "differ" or cell.kind == "cnt" or res["problem"] in ("other_group", "se_as_sd") or matches[(r, c)][1] < 2.0:
            continue
        for (rr, cc), other in results.items():
            if (rr, cc) == (r, c) or (cc != c if by_column else rr != r) or other.get("loose") or other.get("sample") is None:
                continue
            if match_kind(cell, other["sample"]) in ("sd", "median"):
                name = table.row_name(rr) if by_column else table.heads.get(cc, "")
                res.update(problem="other_row", other=name, note=f"这是“{name}”的数")
                res.pop("dropped", None)
                break


def _cell_finding(table, book, mapping, cell, res, results, source_label):
    sample = res.get("sample")
    problem = res["problem"]
    severity = "medium"
    flip = False
    if problem in ("other_group", "other_row"):
        severity = "high"
    elif sample is not None and cell.kind == "msd" and problem in ("value", "mean") and not res.get("typo"):
        if abs(sample.mean - float(cell.tokens[0])) >= 0.5 * sample.sd > 0:
            severity = "high"
        # the order of two groups turns round
        for other in table.cells:
            if other is cell or other.kind != "msd":
                continue
            same_line = other.r == cell.r if mapping.rows_are == "variables" else other.c == cell.c
            ores = results.get((other.r, other.c))
            if same_line and ores and ores.get("sample") is not None:
                paper = float(cell.tokens[0]) - float(other.tokens[0])
                raw = sample.mean - ores["sample"].mean
                if paper * raw < 0:
                    flip = True
    if flip:
        severity = "high"
    if res["basis"] == "按名称对应" and severity == "high" and problem == "value":
        severity = "medium"
    stat = {"problem": problem, "reported": cell.text, "recomputed": res["raw"], "n": res["n"], "source": res["source"], "basis": res["basis"],
            "row": table.row_name(cell.r), "column": table.heads.get(cell.c, "")}
    if cell.n and cell.n != res["n"]:
        stat["reportedN"] = cell.n
    if flip:
        stat["orderFlip"] = True
    if res.get("dropped"):
        stat["dropped"] = res["dropped"]
    if res.get("other"):
        stat["sameAs"] = res["other"]
    text = PROBLEM_TEXT[problem]
    if res.get("typo"):
        text += "只差一位数字，像是抄写笔误。"
    if flip:
        text += "两组谁高谁低也和原始数据相反。"
    if cell.n and cell.n != res["n"]:
        text += f"表里写 n = {cell.n}，原始数据里这一组有 {res['n']} 个值。"
    backed = problem == "count" and any(r == cell.r and other["status"] == "match" for (r, _c), other in results.items())
    if res["basis"] == "按名称对应" and not backed:
        text += "这一行或这一列只是名称对得上，没有别的数字佐证。"
    return {"type": "raw_count_mismatch" if problem == "count" else "raw_value_mismatch", "severity": severity,
            "location": table.where(source_label, cell.r, cell.c), "stat": stat, "explanation": text + CAUTION}


def _check_group_sizes(table, book, mapping, results, source_label):
    """{column: finding}: n in the header against the number of rows the group has in the raw data."""
    findings = {}
    if not mapping or mapping.rows_are != "variables":
        return findings
    for c, item in sorted(mapping.cols.items()):
        n = stats_check._group_n(table.heads.get(c, ""))
        if not n or not _settled(item):
            continue
        used = [res for (r, cc), res in results.items() if cc == c and res.get("view")]
        sizes = []
        for res in used:
            var, group = res["view"]
            if var[0] == "col":
                block_key = var[1:4]
                rows = book.sheet_groups.get((block_key, group))
                sizes.append(len(rows) if rows else res["n"])
            else:
                sizes.append(res["n"])
        if not sizes or n in sizes or any(res["n"] == n for res in used):
            continue
        size = Counter(sizes).most_common(1)[0][0]
        findings[c] = {
            "type": "raw_n_mismatch", "severity": "medium" if size > n else "low", "location": table.where(source_label, table.head_rows - 1, c) + " n",
            "stat": {"reportedN": n, "n": size, "column": table.heads.get(c, ""), "source": (book.group_source.get(item[0]) or {}).get("column", "")},
            "explanation": f"表头写 n = {n}，原始数据里这一组" + (f"有 {size} 个。多出来的是不是被剔除了？请写明剔除的人数和原因。" if size > n else
                                                          f"只有 {size} 个有值。请在表注里写明缺失了几个、怎么处理的。"),
        }
    return findings


REPEAT_RE = re.compile(r"time|visit|period|phase|stage|session|week|month|day|时间|时点|访视|阶段|周|月|前后", re.I)


def _repeated(book, group):
    """The two groups are the same people measured twice (visit 1 / visit 2, 治疗前 / 治疗后)."""
    source = book.group_source.get(group) or {}
    level = _fold(book.group_names.get(group, ""))
    return bool(REPEAT_RE.search(str(source.get("name", "")))) or any(level.startswith(w) for w in TIME_WORDS)


def _check_p(table, book, mapping, results, source_label, chi_square_pvalue):
    """The P column against the usual tests on the raw values."""
    out, findings = {}, []
    if not mapping or mapping.rows_are != "variables":
        return out, findings
    p_cols = [c for c in range(1, table.width) if stats_check.P_COL_RE.match(table.last_head.get(c, ""))]
    if len(p_cols) != 1:
        return out, findings
    context = " ".join([table.table.get("caption", ""), table.table.get("notes", "")])
    adjusted = bool(re.search(r"adjust|covari|ANCOVA|mixed|regression|校正|调整|协方差|混合|重复测量|repeated", context, re.I))
    by_row, judged = defaultdict(list), []
    for cell in table.cells:
        by_row[cell.r].append(cell)
    for r, cells in by_row.items():
        text = table.grid[r][p_cols[0]] if p_cols[0] < len(table.grid[r]) else ""
        cells = [cell for cell in cells if cell.c < p_cols[0] and not (mapping.cols.get(cell.c) and mapping.cols[cell.c][0] == ALL)]
        if not text.strip() or len(cells) < 2 or any(cell.kind == "cnt" for cell in cells):
            continue
        res = [results.get((cell.r, cell.c)) for cell in cells]
        if any(x is None or x.get("loose") or x.get("sample") is None or x["status"] not in ("match", "close") for x in res):
            continue  # P is only worth checking when the groups themselves come out
        groups = [x["sample"].values for x in res]
        rows = [x["sample"].rows for x in res]
        repeated = _repeated(book, res[0]["view"][1])  # two columns side by side may be pairs or just two groups: both are tried
        paired = len(groups) == 2 and len(groups[0]) == len(groups[1]) and (rows[0] == rows[1] or repeated)
        candidates = test_p_values(groups, chi_square_pvalue, paired=paired)
        paired = paired and repeated
        verdict = judge_p(text, candidates)
        if not verdict:
            continue
        kind, name = verdict
        if kind != "ok":  # show the test this kind of table is usually made with
            usual = (["符号秩检验"] if paired else []) + ["秩和检验", "Kruskal-Wallis 检验"] if cells[0].kind == "med" else (["配对 t 检验"] if paired else []) + ["t 检验", "单因素方差分析"]
            name = next((k for k in usual if k in candidates), name)
        out[r] = {"paper": text.strip(), "status": "match" if kind == "ok" else "differ", "test": name, "raw": f"{candidates[name]:.3g}"}
        judged.append((r, kind, name, text.strip(), candidates))
    wrong = [x for x in judged if x[1] != "ok"]
    fine = len(judged) - len(wrong)
    if len(wrong) >= 3 and len(wrong) > fine:  # another test was used: that is one question, not one per row
        flips = [x for x in wrong if x[1] == "flip"]
        cells = [f"{table.row_name(r)}：P {text} / {candidates[name]:.3g}（{name}）" for r, _k, name, text, candidates in flips + [x for x in wrong if x[1] != "flip"]]
        findings.append({
            "type": "raw_p_mismatch", "severity": "low", "location": table.where(source_label, None, p_cols[0]) + " P",
            "stat": {"count": len(wrong), "compared": len(judged), "flips": len(flips), "cells": cells[:8]},
            "explanation": f"各组的均值和标准差都能从原始数据算出来，但 {len(judged)} 个 P 值里有 {len(wrong)} 个用常见的检验得不到"
                           + (f"，其中 {len(flips)} 个显著性结论相反" if flips else "")
                           + "。多半是用了别的检验（校正协变量、混合模型、比较变化量等）。请在表注写明每一列 P 用的是什么检验、比的是什么。",
        })
        return out, findings
    for r, kind, name, text, candidates in wrong:
        if kind != "flip" and not fine:
            continue
        shown = "；".join(f"{k} {v:.3g}" for k, v in candidates.items())
        severity = "low" if kind != "flip" else "medium" if adjusted or fine < 2 else "high"
        findings.append({
            "type": "raw_p_mismatch", "severity": severity, "location": table.where(source_label, r, p_cols[0]) + " P",
            "stat": {"reported": text if text.lower().startswith("p") else f"P {text}", "recomputed": f"{candidates[name]:.3g}（{name}）",
                     "decisionError": kind == "flip", "row": table.row_name(r), "allTests": shown, "othersReproduced": fine},
            "explanation": ("各组的均值和标准差都能从原始数据算出来，但表里的 P 值用常见的检验都得不到"
                            + ("，而且显著性结论相反" if kind == "flip" else "") + f"（{shown}）。"
                            + (f"同一张表另外 {fine} 个 P 值都能重算出来。" if fine else "")
                            + "如果这一行用的是校正协变量、混合模型、单尾或其他检验，请在表注写明；否则请对照软件输出复核。"),
        })
    return out, findings


STATUS_MARK = {"match": "✓", "close": "≈", "differ": "✗", "missing": "—"}


def report_tables(raw_match):
    """What the report shows: every table that has a number behind it, paper value and recomputed value next to each other."""
    out = []
    for entry in (raw_match or {}).get("tables") or []:
        counts = entry.get("counts") or {}
        if not (counts.get("match") or counts.get("close") or counts.get("differ")):
            continue
        heads = {}
        for row in entry["rows"]:
            for cell in row["cells"]:
                heads.setdefault(cell["column"], cell.get("head", ""))
        columns = sorted(heads)[:6]
        rows, hidden = [], 0
        for row in entry["rows"]:
            cells = {cell["column"]: cell for cell in row["cells"]}
            if all(cells.get(c, {}).get("status", "missing") == "missing" for c in columns):
                hidden += 1
                continue
            rows.append({"label": row["label"], "cells": [cells.get(c) for c in columns], "p": row.get("p")})
        # at most 40 rows, in the order of the paper; the rows that differ are never the ones left out
        first = sorted(range(len(rows)), key=lambda i: not (any(c and c["status"] == "differ" for c in rows[i]["cells"]) or (rows[i]["p"] or {}).get("status") == "differ"))
        shown = [rows[i] for i in sorted(first[:40])]
        caption = entry.get("caption", "")
        numbered = re.match(r"\s*(?:表|table|tab\.?)\s*[\dA-Z]", caption, re.I)
        out.append({"title": caption if numbered else " ".join(x for x in (f"表{entry['table']}", caption) if x), "heads": [heads[c] for c in columns],
                    "rows": shown, "more": len(rows) - len(shown), "hidden": hidden, "counts": counts, "hasP": any(r["p"] for r in rows)})
    return out


def summary_text(raw_match):
    c = (raw_match or {}).get("counts") or {}
    text = f"对得上 {c.get('match', 0)} 个 · 不同 {c.get('differ', 0)} 个"
    if c.get("close"):
        text += f" · 只差最后一位或算法不同 {c['close']} 个"
    return text + (f" · 没找到对应的列 {c['missing']} 个" if c.get("missing") else "")
