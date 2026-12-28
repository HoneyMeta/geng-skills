#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读 PDF 论文：把文字层还原成段落、表格和参考文献条目，写成一份 .docx，后面的检查和 Word 论文走同一条路。

- 表格只读有把握的：有横线的三线表、有框线的表，行列对得齐才收；对不齐的整张放弃，记进 unreadTables，
  不把错位的数字拿去检查。
- 每个词都记着它在 PDF 里的页码和位置（word map），批注版 PDF 靠它把信号标回原处。
- 扫描件没有文字层，直接拒绝：这里不做 OCR。

需要 PyMuPDF（pip install pymupdf）。只读，不改原 PDF。
"""

from __future__ import annotations

import os
import re
import statistics
import sys
import unicodedata
import zipfile
from xml.sax.saxutils import escape

import refs_check

INSTALL_HINT = "读 PDF 需要 PyMuPDF：python -m pip install -U pymupdf"
CAPTION_RE = re.compile(r"^\s*(?:(?:Table|TABLE|Tab\.|Figure|FIGURE|Fig\.?|FIG\.?|Algorithm|ALGORITHM)\s*[A-Z]?\.?\s*(?:\d+|[IVXL]+\b)|(?:续?表|图)\s*[A-Z]?\s*\d+)", re.S)
TABLE_CAPTION_RE = re.compile(r"^\s*(?:(?:Table|TABLE|Tab\.)\s*[A-Z]?\.?\s*(?:\d+|[IVXL]+\b)|续?表\s*[A-Z]?\s*\d+)")
REFERENCES_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?|[IVXL]+\.|[一二三四五六七八九十]+[、.．])?\s*(?:References?|REFERENCES?|Bibliography|BIBLIOGRAPHY|Literature Cited|参\s*考\s*文\s*献)\s*[:：]?\s*$")
AFTER_REFERENCES_RE = re.compile(r"^\s*(?:[A-Z]\.?\s+)?(?:Appendix|APPENDIX|Appendices|APPENDICES|Supplement\w*|SUPPLEMENT\w*|附\s*录|致\s*谢|作者简介)")
ENTRY_START_RE = re.compile(r"^\s*(?:\[\d{1,3}\]|［\d{1,3}］|\d{1,3}\.\s|\(\d{1,3}\)\s)")
ENTRY_NUMBER_RE = re.compile(r"^\s*(?:\[(\d{1,3})\]|［(\d{1,3})］|(\d{1,3})[.)、．]\s|(\d{1,3})\s+(?=[A-Z一-鿿]))")
AUTHOR_START_RE = re.compile(r"^(?:[A-Z][\w'’\-]+(?:\s[A-Z][\w'’\-]+)?(?:,\s*(?:[A-Z]\b|[A-Z][a-z]+)|\s+[A-Z]{1,3}\b[,. ])|(?:van|von|de|del|der|la|le|di)\s[A-Z])")
HEADING_RE = re.compile(r"^\s*(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+\S|[IVX]{1,5}\.\s+\S|第\s*[一二三四五六七八九十\d]+\s*章|[一二三四五六七八九十]{1,3}、|Abstract\b|ABSTRACT\b|摘\s*要|Keywords?\b|关键词|致\s*谢\s*$|附\s*录|结\s*论\s*$|Acknowledg|Conclusions?\s*$|Appendix)")
PAGE_NUMBER_RE = re.compile(r"^(?:[-–—]?\s*\d{1,4}\s*[-–—]?|第\s*\d+\s*页.*|Page\s+\d+(?:\s+of\s+\d+)?|\d+\s*/\s*\d+|[ivxlc]{1,6})$", re.I)
SENTENCE_END_RE = re.compile(r"[.。！？!?:：;；][\"'”’)）\]]*$")
BOLD_FONT_RE = re.compile(r"bold|black|heavy|semibd|demi|medi(?!um)|cmbx|sfbx|-bd|_bd|simhei|heiti", re.I)
NUMBER_RE = re.compile(r"\d")
NUMERIC_CELL_RE = re.compile(r"^[<>≤≥=~≈∼*†‡↑↓+\-−–(\[]*\s*[+\-−–]?\d[\d,]*(?:\.\d+)?|^[<>≤≥=~≈+\-−–(]*\.\d")
TWO_NUMBERS_RE = re.compile(r"^[+\-−]?\d+(?:[.,]\d+)?[%*†‡]*\s+[+\-−]?\d+(?:[.,]\d+)?[%*†‡]*(?:\s|$)")
SQUARED_BEFORE = "χηωεRrmMkKsＲχΧ²"


class PdfError(ValueError):
    """The PDF cannot be read; the message says what to do instead."""


def _fitz():
    try:
        import pymupdf as fitz  # PyMuPDF >= 1.24
    except ImportError:
        try:
            import fitz  # type: ignore
        except ImportError as exc:
            raise PdfError(INSTALL_HINT) from exc
    return fitz


def _open(path):
    fitz = _fitz()
    try:
        fitz.TOOLS.mupdf_display_errors(False)
        doc = fitz.open(path)
    except Exception as exc:  # noqa: BLE001 - MuPDF raises several types
        raise PdfError(f"{os.path.basename(path)}：打不开这个 PDF，可能已损坏（{str(exc)[:120]}）") from exc
    if doc.needs_pass:
        doc.close()
        raise PdfError(f"{os.path.basename(path)}：这个 PDF 有打开密码，请先去掉密码再检查")
    return doc


# ---------------------------------------------------------------------------
# words
# ---------------------------------------------------------------------------

class Word:
    __slots__ = ("text", "x0", "y0", "x1", "y1", "base", "size", "bold", "sup", "page", "block", "order", "glue")

    def __init__(self, text, box, base, size, bold, sup, page, block, order, glue):
        self.text, (self.x0, self.y0, self.x1, self.y1) = text, box
        self.base, self.size, self.bold, self.sup = base, size, bold, sup
        self.page, self.block, self.order, self.glue = page, block, order, glue

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2


class _Sheet:
    """A page as it is read. PyMuPDF gives text and lines in the coordinates of the unrotated page; when most of the
    text runs up or down (a landscape table), everything is turned so that it reads from left to right."""

    def __init__(self, page, turn=0):
        self.page, self.number, self.turn = page, page.number, turn
        before = page.rotation
        page.set_rotation(0)
        self.w, self.h = page.rect.width, page.rect.height
        page.set_rotation(before)
        self.width, self.height = (self.h, self.w) if turn in (90, 270) else (self.w, self.h)

    def point(self, x, y):
        if not self.turn:
            return x, y
        return {0: (x, y), 90: (self.h - y, x), 180: (self.w - x, self.h - y), 270: (y, self.w - x)}[self.turn]

    def direction(self, dx, dy):
        return {0: (dx, dy), 90: (-dy, dx), 180: (-dx, -dy), 270: (dy, -dx)}[self.turn]

    def box(self, box):
        if not self.turn and box[0] <= box[2] and box[1] <= box[3]:
            return box
        (ax, ay), (bx, by) = self.point(box[0], box[1]), self.point(box[2], box[3])
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)

    def original(self, x, y):
        """Back to the coordinates of the unrotated page."""
        return {0: (x, y), 90: (y, self.h - x), 180: (self.w - x, self.h - y), 270: (self.w - y, x)}[self.turn]


def _page_words(sheet, fitz):
    """The words of a page in the PDF's own order; rotated text (arXiv stamp, axis labels, landscape tables) is left out."""
    flags = fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_MEDIABOX_CLIP
    words, rotated = [], {}
    for b_no, block in enumerate(sheet.page.get_text("rawdict", flags=flags)["blocks"]):
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            dx, dy = sheet.direction(*line["dir"])
            if abs(dy) > 0.05 or dx < 0:
                turn = 180 if abs(dy) <= 0.05 else 90 if dy < 0 else 270
                rotated[turn] = rotated.get(turn, 0) + sum(len(s["chars"]) for s in line["spans"])
                continue
            sizes = [s["size"] for s in line["spans"] if s["chars"]]
            main = max(sizes) if sizes else 0
            fresh = True
            for span in line["spans"]:
                bold = bool(span["flags"] & 16) or bool(BOLD_FONT_RE.search(span["font"]))
                size = span["size"]
                chars, box = "", None
                base = sheet.box(span["bbox"])[3]

                def close():
                    nonlocal chars, box, fresh, bold
                    if chars:
                        if any("\U0001d400" <= c <= "\U0001d7ff" for c in chars):  # digits and letters typed as math symbols
                            bold = bold or any("BOLD" in unicodedata.name(c, "") for c in chars)
                            chars = unicodedata.normalize("NFKC", chars)
                        sup = bool(span["flags"] & 1) and size < 0.95 * main
                        last = words[-1] if words and not fresh else None
                        if (last is not None and not sup and not last.sup and DIGITS_RE.match(chars) and DIGITS_RE.match(last.text)
                                and abs(last.base - base) < 0.1 * size and abs(last.size - size) < 0.1 * size and box[0] - last.x1 < 0.2 * size):
                            last.text += chars  # "0", ".", "85" in three fonts are one number
                            last.x1, last.y0, last.y1 = box[2], min(last.y0, box[1]), max(last.y1, box[3])
                            last.bold = last.bold and bold
                            chars, box = "", None
                            return
                        words.append(Word(chars, box, base, size, bold, sup, sheet.number, b_no, len(words), not fresh))
                        fresh = False
                    chars, box = "", None

                for ch in span["chars"]:
                    c, r = ch["c"], sheet.box(ch["bbox"])
                    if c.isspace() or c == "\u200b":
                        close()
                        fresh = True
                        continue
                    # a gap without a space character (tables, justified text)
                    if box and (r[0] - box[2] > 0.22 * size or r[0] < box[0] - size):
                        close()
                        fresh = True
                    chars += c
                    base = sheet.point(*ch["origin"])[1]
                    box = (min(box[0], r[0]), min(box[1], r[1]), max(box[2], r[2]), max(box[3], r[3])) if box else tuple(r)
                close()
    return words, rotated


# ---------------------------------------------------------------------------
# rows, rules, tables
# ---------------------------------------------------------------------------

def _rows(words):
    """Words -> rows by baseline; superscripts and subscripts join the row they overlap most."""
    if not words:
        return []
    main = statistics.median(w.size for w in words)
    rows, small = [], []
    for w in sorted(words, key=lambda w: (w.base, w.x0)):
        if w.sup or w.size < 0.8 * main:
            small.append(w)
            continue
        if rows and abs(w.base - rows[-1]["base"]) <= 0.35 * main:
            rows[-1]["words"].append(w)
        else:
            rows.append({"base": w.base, "words": [w]})
    for row in rows:
        row["y0"], row["y1"] = min(w.y0 for w in row["words"]), max(w.y1 for w in row["words"])
    lone = []
    for w in small:
        best = max(rows, key=lambda r: min(r["y1"], w.y1) - max(r["y0"], w.y0), default=None)
        beside = [r for r in rows if min(r["y1"], w.y1) > max(r["y0"], w.y0) and any(-1 < w.x0 - o.x1 < 0.25 * w.size for o in r["words"])]
        if len(beside) == 1:  # stars and exponents stay with the number they are attached to
            beside[0]["words"].append(w)
            continue
        if best is not None and min(best["y1"], w.y1) - max(best["y0"], w.y0) > 0.3 * (w.y1 - w.y0):
            best["words"].append(w)
        else:
            lone.append(w)
    if lone:
        rows += _rows([_plain_size(w) for w in lone]) if len(lone) < len(words) else [{"base": w.base, "words": [w], "y0": w.y0, "y1": w.y1} for w in lone]
    rows.sort(key=lambda r: r["base"])
    for row in rows:
        row["words"].sort(key=lambda w: w.x0)
    return rows


def _plain_size(word):
    word.sup = False
    return word


def _whole_superscripts(words):
    """The minus sign of 10^-4 often comes from another font and so as a word of its own."""
    out = []
    for w in words:
        last = out[-1] if out else None
        if last is not None and last.sup and w.sup and -1 < w.x0 - last.x1 < 0.25 * w.size and last.page == w.page:
            box = (last.x0, min(last.y0, w.y0), w.x1, max(last.y1, w.y1))
            out[-1] = Word(last.text + w.text, box, last.base, last.size, last.bold, True, last.page, last.block, last.order, last.glue)
        else:
            out.append(w)
    return out


def _join_words(words, in_table=False):
    """Words of one line -> [(text, word)] pieces with the spaces already in place. Footnote marks and superscript citations go."""
    pieces, prev = [], None
    for w in _whole_superscripts(words):
        text = w.text
        if w.sup and re.fullmatch(r"[\d,\-–−+]+", text):
            before = pieces[-1][0].rstrip() if pieces else ""
            if re.search(r"(?:^|[×x·\s])10$", before) and re.fullmatch(r"[+\-–−]?\d{1,3}", text):
                text = "^" + text.replace("−", "-").replace("–", "-")
            elif text == "2" and before and before[-1] in SQUARED_BEFORE:
                pass
            else:
                continue  # footnote mark, affiliation or citation number: not data
        gap = 0 if prev is None else w.x0 - prev.x1
        space = prev is not None and not (w.sup and gap < 0.2 * w.size) and (gap > 0.12 * max(w.size, prev.size) or (not in_table and not w.glue and gap > -0.5))
        if space and prev is not None and _cjk(prev.text[-1:]) and _cjk(text[:1]) and gap < 0.6 * w.size:
            space = False
        pieces.append(((" " if space and pieces else "") + text, w))
        prev = w
    return pieces


def _cjk(ch):
    return bool(ch) and ("一" <= ch <= "鿿" or ch in "，。；：！？、（）“”《》")


def _rules(sheet):
    """Horizontal and vertical rules, pieces on one line joined: [(x0, x1, y)], [(y0, y1, x)]."""
    flat, upright = [], []
    try:
        drawings = sheet.page.get_cdrawings()
    except Exception:  # noqa: BLE001
        return [], []
    for d in drawings:
        for item in d.get("items", []):
            if item[0] == "l":
                (ax, ay), (bx, by) = sheet.point(*item[1]), sheet.point(*item[2])
                if abs(ay - by) < 0.8 and abs(ax - bx) > 6:
                    flat.append((min(ax, bx), max(ax, bx), (ay + by) / 2))
                elif abs(ax - bx) < 0.8 and abs(ay - by) > 4:
                    upright.append((min(ay, by), max(ay, by), (ax + bx) / 2))
            elif item[0] == "re":
                x0, y0, x1, y1 = sheet.box(item[1][:4])
                if y1 - y0 < 2.6 and x1 - x0 > 6:
                    flat.append((x0, x1, (y0 + y1) / 2))
                elif x1 - x0 < 2.6 and y1 - y0 > 4:
                    upright.append((y0, y1, (x0 + x1) / 2))
                elif d.get("type") in ("s", "fs") and x1 - x0 > 30 and y1 - y0 > 10:
                    flat += [(x0, x1, y0), (x0, x1, y1)]
                    upright += [(y0, y1, x0), (y0, y1, x1)]
    return _join_rules(flat), _join_rules(upright)


def _join_rules(rules):
    out = []
    for a, b, pos in sorted(rules, key=lambda r: (round(r[2]), r[0])):
        for r in reversed(out[-40:]):
            if abs(r[2] - pos) <= 1.2 and a <= r[1] + 1.5 and b >= r[0] - 1.5:
                r[0], r[1] = min(r[0], a), max(r[1], b)
                break
        else:
            out.append([a, b, pos])
    return [tuple(r) for r in out]


SIGN_GAP_RE = re.compile(r"(^|[(\[,;/=<>≤≥≈~]\s*)([−\-+])\s+(?=\.?\d)")  # "− .16": a sign set a hair apart from its number
DIGITS_RE = re.compile(r"^[\d.,]+$")


def _is_numeric(text):
    return bool(NUMERIC_CELL_RE.match(text.strip()))


def _cells_of(row, bounds):
    cells = [[] for _ in range(len(bounds) - 1)]
    for w in row["words"]:
        for i in range(len(bounds) - 1):
            if bounds[i] <= w.cx < bounds[i + 1]:
                cells[i].append(w)
                break
    return cells


def _columns(data_rows, x0, x1, gap):
    """Column borders from the white gutters that run through every data row."""
    spans = sorted((w.x0, w.x1) for row in data_rows for w in row["words"] if not w.sup)
    borders, reach = [x0 - 3], None
    for a, b in spans:
        if reach is not None and a - reach >= gap:
            borders.append((a + reach) / 2)
        reach = b if reach is None else max(reach, b)
    return borders + [x1 + 3]


def _text_of(words):
    text = "".join(p for p, _ in _join_words(words, in_table=True)).strip()
    text = re.sub(r"\s*[×x·]\s*10\^(-?\d+)", r"e\1", text)  # 3.2 × 10^-5
    text = SIGN_GAP_RE.sub(r"\1\2", text)
    return re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", text))


def _grid(rows, x0, x1, segments):
    """Rows of words -> table cells, or None when the columns do not line up."""
    size = statistics.median(w.size for row in rows for w in row["words"])
    numeric = [row for row in rows if sum(1 for w in row["words"] if _is_numeric(w.text)) >= 2 and not _group_headings(row, size, segments)]
    if len(numeric) < 2:
        return None
    for factor in (0.62, 0.42, 0.3):
        bounds = _columns(numeric, x0, x1, factor * size)
        bounds = _merge_plus_minus(numeric, bounds)
        n = len(bounds) - 1
        if n < 2:
            continue
        crowded = cells = 0
        for row in numeric:
            for cell in _cells_of(row, bounds):
                text = _text_of(cell)
                if text and NUMBER_RE.search(text):
                    cells += 1
                    crowded += bool(TWO_NUMBERS_RE.match(text))
        if cells and crowded <= 0.03 * cells:
            break
    else:
        return None
    bounds = _side_columns(rows, numeric, bounds, 0.62 * size)
    grid = [_place(row, bounds, size, segments) for row in rows]
    return _lift_between(rows, grid, size)


def _side_columns(rows, numeric, bounds, gap):
    """Columns that only hold cells spanning several rows ("walk", "total 9") never share a row with the numbers beside them."""
    first = rows.index(numeric[0])
    extra = []
    for i in range(len(bounds) - 1):
        def inside(row):
            return [w for w in row["words"] if bounds[i] <= w.x0 and w.x1 <= bounds[i + 1] and not w.sup]
        taken = [(w.x0, w.x1) for row in numeric for w in inside(row)]
        others = [ws for row in rows[first + 1:] if row not in numeric and (ws := inside(row))]
        if not taken or not others:
            continue
        a, b = min(t[0] for t in taken), max(t[1] for t in taken)
        left = [ws[-1].x1 for ws in others if a - ws[-1].x1 >= gap]
        right = [ws[0].x0 for ws in others if ws[0].x0 - b >= gap]
        if len(left) >= 2:
            extra.append((max(left) + a) / 2)
        if len(right) >= 2:
            extra.append((min(right) + b) / 2)
    return sorted(bounds + extra)


def _lift_between(rows, grid, size):
    """A label centred on two rows sits between their baselines; it belongs to the upper one."""
    out, lifted = [], False
    for i, (row, cells) in enumerate(zip(rows, grid)):
        if (out and not lifted and i < len(rows) - 1 and rows[i + 1]["base"] - rows[i - 1]["base"] < 1.6 * size
                and len(cells) == len(out[-1]) and not any(a[0] and b[0] for a, b in zip(cells, out[-1]))):
            out[-1] = [a if a[0] else b for a, b in zip(cells, out[-1])]
            lifted = True
            continue
        out.append(cells)
        lifted = False
    return out


def _chunks(row, size):
    chunks = []
    for w in row["words"]:
        if chunks and w.x0 - chunks[-1][-1].x1 < 0.6 * size:
            chunks[-1].append(w)
        else:
            chunks.append([w])
    return chunks


def _group_headings(row, size, segments):
    """"N = 100 | N = 1000", each over its own short line: headings, although there are numbers in them."""
    below = [(s, e) for s, e, y in segments if 0 <= y - row["base"] <= 0.9 * size]
    if len(below) < 2 or any("." in w.text and _is_numeric(w.text) for w in row["words"]):
        return False
    chunks = [c for c in _chunks(row, size) if any(s - 4 <= c[0].x0 and c[-1].x1 <= e + 4 for s, e in below)]
    return len(chunks) >= 2 and all(sum(1 for c in chunks if s - 4 <= c[0].x0 and c[-1].x1 <= e + 4) <= 1 for s, e in below)


def _merge_plus_minus(rows, bounds):
    """"0.85 | ± 0.03" and "12 | (34.5)" set on their own alignment points belong to one cell."""
    keep = [bounds[0]]
    for i in range(1, len(bounds) - 1):
        firsts, gaps = [], []
        for row in rows:
            left = [w for w in row["words"] if bounds[i - 1] <= w.cx < bounds[i]]
            right = [w for w in row["words"] if bounds[i] <= w.cx < bounds[i + 1]]
            if right:
                firsts.append(right[0].text)
                if left:
                    gaps.append(right[0].x0 - left[-1].x1)
        joined = firsts and (all(t.startswith("±") for t in firsts)
                             or all(re.match(r"^[(（]", t) for t in firsts) and gaps and statistics.median(gaps) < 0.6 * rows[0]["words"][0].size)
        if not joined:
            keep.append(bounds[i])
    return keep + [bounds[-1]]


def _place(row, bounds, size, segments):
    """One row -> [(words, column span)]. A heading that sits over several columns gets a span."""
    n = len(bounds) - 1
    chunks = []
    for chunk in _chunks(row, size):  # "high  low+high": two headings with little room between them
        part = [chunk[0]]
        for a, b in zip(chunk, chunk[1:]):
            if b.x0 - a.x1 >= 0.42 * size and any(a.cx < edge < b.cx for edge in bounds[1:-1]):
                chunks.append(part)
                part = []
            part.append(b)
        chunks.append(part)
    cells = [[[], 1] for _ in range(n)]
    for chunk in chunks:
        a, b = chunk[0].x0, max(w.x1 for w in chunk)
        first = next((i for i in range(n) if a < bounds[i + 1] - 0.5), n - 1)
        last = next((i for i in range(n - 1, -1, -1) if b > bounds[i] + 0.5), 0)
        under = next(((s, e) for s, e, y in segments if s - 4 <= a and b <= e + 4 and 0 <= y - row["base"] <= 0.9 * size), None)
        if under and sum(1 for c in chunks if under[0] - 4 <= c[0].x0 and c[-1].x1 <= under[1] + 4) > 1:
            under = None  # a line under data cells, not under one group heading
        if under and not any(_is_numeric(w.text) and "." in w.text for w in chunk):  # \cmidrule under a group heading
            first = next((i for i in range(n) if under[0] < bounds[i + 1] - 2), first)
            last = next((i for i in range(n - 1, -1, -1) if under[1] > bounds[i] + 2), last)
        if last > first and sum(1 for w in chunk if _is_numeric(w.text)) >= 2 and not under:
            for i, words in enumerate(_cells_of({"words": chunk}, bounds)):  # tight columns: split at the gutters
                cells[i][0] += words
            continue
        if last > first and any(cells[i][0] for i in range(first, last + 1)):
            last = first
        cells[first][0] += chunk
        cells[first][1] = max(cells[first][1], last - first + 1)
    out, skip = [], 0
    for words, span in cells:
        if skip:
            skip -= 1
            if not words:
                continue
        out.append((sorted(words, key=lambda w: w.x0), span if not skip else 1))
        skip = max(skip, span - 1)
    return _fix_width(out, n)


def _fix_width(cells, n):
    width = sum(span for _, span in cells)
    while width > n:
        i = max(range(len(cells)), key=lambda k: cells[k][1])
        if cells[i][1] == 1:
            return cells[:n]
        cells[i] = (cells[i][0], cells[i][1] - 1)
        width -= 1
    return cells + [([], 1)] * (n - width)


def _tabular_gap(words, width):
    """Does the text between two rules look like table rows (several chunks per row) rather than prose?"""
    rows = _rows(list(words))
    if not rows:
        return False
    split = 0
    for row in rows:
        ws = row["words"]
        gaps = [b.x0 - a.x1 for a, b in zip(ws, ws[1:])]
        size = statistics.median(w.size for w in ws)
        if any(g > 0.62 * size for g in gaps) or (len(ws) <= 6 and ws[-1].x1 - ws[0].x0 < 0.6 * width):
            split += 1
    def open_gaps(ws):
        return sum(1 for a, b in zip(ws, ws[1:]) if b.x0 - a.x1 > 1.2 * a.size)
    wide = sum(1 for row in rows if len(row["words"]) >= 7 and open_gaps(row["words"]) < 2 and row["words"][-1].x1 - row["words"][0].x0 > 0.85 * width
               and sum(1 for w in row["words"] if NUMBER_RE.search(w.text)) < 0.3 * len(row["words"]))
    return split >= 0.6 * len(rows) and wide <= 0.5 * len(rows)


def _table_regions(words, flat):
    """Regions between horizontal rules of the same width that hold table rows: [(x0, y0, x1, y1)]."""
    wide = sorted((r for r in flat if r[1] - r[0] >= 70), key=lambda r: r[2])
    groups = []
    for r in wide:
        for g in groups:
            if abs(g[0][0] - r[0]) <= 4 and abs(g[0][1] - r[1]) <= 4:
                if r[2] - g[-1][2] > 1.5:
                    g.append(r)
                break
        else:
            groups.append([r])
    regions = []
    for g in groups:
        x0, x1 = min(r[0] for r in g), max(r[1] for r in g)
        run = []
        for a, b in zip(g, g[1:]):
            inside = [w for w in words if x0 - 3 <= w.cx <= x1 + 3 and a[2] - 1 <= w.cy <= b[2] + 1]
            caption = any(CAPTION_RE.match(" ".join(w.text for w in row["words"][:3])) for row in _rows(list(inside)))
            if inside and not caption and _tabular_gap(inside, x1 - x0):
                run.append((a, b))
                continue
            if run:
                regions.append((x0, run[0][0][2], x1, run[-1][1][2]))
            run = []
        if run:
            regions.append((x0, run[0][0][2], x1, run[-1][1][2]))
    regions.sort(key=lambda r: (r[3] - r[1]) * (r[2] - r[0]), reverse=True)
    kept = []
    for r in regions:
        if not any(_overlap(r, k) > 0.5 for k in kept):
            kept.append(r)
    return kept


def _overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / area if w > 0 and h > 0 and area > 0 else 0


def _boxed_tables(words, flat, upright):
    """Tables whose cells are drawn with lines (Word's default grid): [{box, rows}]."""
    if len(flat) < 3 or len(upright) < 2 or len(flat) + len(upright) > 1500:
        return []
    out = []
    for hs, vs in _line_groups(flat, upright):
        ys, xs = _distinct(r[2] for r in hs), _distinct(r[2] for r in vs)
        if len(ys) < 3 or len(xs) < 2:
            continue
        left, right = min(r[0] for r in hs), max(r[1] for r in hs)
        xs = ([left] if xs[0] - left > 8 else []) + xs + ([right] if right - xs[-1] > 8 else [])  # open left and right sides
        if len(xs) < 3 or len(xs) > 40 or len(ys) > 200:
            continue
        inside = [w for w in words if xs[0] - 1 <= w.cx <= xs[-1] + 1 and ys[0] - 1 <= w.cy <= ys[-1] + 1]

        def wall(x, y):
            return x in (xs[0], xs[-1]) or any(abs(r[2] - x) <= 2 and r[0] - 2 <= y <= r[1] + 2 for r in vs)

        def floor(x, y):
            return any(abs(r[2] - y) <= 2 and r[0] - 2 <= x <= r[1] + 2 for r in hs)

        rows, above = [], {}
        for top, bottom in zip(ys, ys[1:]):
            row, i = [], 0
            while i < len(xs) - 1:
                j = i + 1
                while j < len(xs) - 1 and not wall(xs[j], (top + bottom) / 2):
                    j += 1
                cell = [w for w in inside if xs[i] <= w.cx < xs[j] and top <= w.cy < bottom]
                owner = above.get((i, j))
                if owner is not None and top != ys[0] and not floor((xs[i] + xs[j]) / 2, top):
                    owner += cell  # merged with the cell above
                    row.append(([], j - i))
                else:
                    row.append((cell, j - i))
                    above[(i, j)] = cell
                i = j
            rows.append(row)
        filled = [ws for row in rows for ws, _ in row if ws]
        numeric = [ws for ws in filled if _is_numeric(ws[0].text)]
        stacked = [ws for ws in numeric if len(_rows(list(ws))) > 1]
        if len(filled) < 0.35 * len(rows) * (len(xs) - 1) or len(stacked) > 0.15 * max(1, len(numeric)):
            continue
        rows = [[([w for line in _rows(list(ws)) for w in line["words"]], span) for ws, span in row] for row in rows]
        out.append({"box": (xs[0], ys[0], xs[-1], ys[-1]), "rows": rows})
    return out


def _distinct(values):
    out = []
    for v in sorted(values):
        if not out or v - out[-1] > 3:
            out.append(v)
    return out


def _line_groups(flat, upright):
    """Horizontal and vertical rules that touch each other, group by group."""
    rules = [("h", r) for r in flat] + [("v", r) for r in upright]
    group = list(range(len(rules)))

    def root(i):
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    for i, r in enumerate(flat):
        for k, v in enumerate(upright, len(flat)):
            if r[0] - 2 <= v[2] <= r[1] + 2 and v[0] - 2 <= r[2] <= v[1] + 2:
                group[root(i)] = root(k)
    members = {}
    for i, (kind, r) in enumerate(rules):
        members.setdefault(root(i), ([], []))[0 if kind == "h" else 1].append(r)
    return [m for m in members.values() if len(m[0]) >= 3 and len(m[1]) >= 2]


def _caption_boxes(words):
    boxes, block = [], []
    for w in words + [None]:
        if w is None or block and w.block != block[-1].block:
            rows = _rows(list(block))
            for k, row in enumerate(rows):
                if TABLE_CAPTION_RE.match(" ".join(x.text for x in row["words"][:4])):
                    rest = [x for r in rows[k:] for x in r["words"]]
                    boxes.append((min(x.x0 for x in rest), row["y0"], max(x.x1 for x in rest), max(r["y1"] for r in rows[k:])))
                    break
            block = []
        if w is not None:
            block.append(w)
    return boxes


def _near(region, boxes, above=70, below=45):
    """Is there a box right over or under the region?"""
    x0, y0, x1, y1 = region
    return any(min(x1, b[2]) > max(x0, b[0]) and (-6 <= y0 - b[3] < above or -6 <= b[1] - y1 < below) for b in boxes)


def _unruled_table(words, caption):
    """A table without any lines right under its caption, or None.

    Without rules only the white space says where the columns are, so the test is strict: wide gutters through every
    row, nearly every cell filled, mostly numbers. A row that breaks the pattern in the middle rejects the whole table,
    because half a table would be checked as if it were complete.
    """
    below = [w for w in words if w.y0 >= caption[3] - 1]
    rows = _rows(list(below))
    if len(rows) < 3:
        return None
    size = statistics.median(w.size for w in rows[0]["words"])
    def split(row):
        chunks = [[row["words"][0]]]
        for w in row["words"][1:]:
            if w.sup or w.x0 - chunks[-1][-1].x1 < size:
                chunks[-1].append(w)
            else:
                chunks.append([w])
        return chunks
    def follows(i):
        if i >= len(rows) or CAPTION_RE.match(" ".join(w.text for w in rows[i]["words"][:4])):
            return False
        return rows[i]["base"] - (rows[i - 1]["base"] if i else caption[3]) <= 3.6 * size
    body, i = [], 0
    while follows(i):
        count = len(split(rows[i]))
        label = count == 1 and body and follows(i + 1) and len(split(rows[i + 1])) >= 3 and rows[i]["words"][-1].x1 < body[0]["words"][-1].x0
        if count < 3 and not label:
            break
        body.append(rows[i])
        i += 1
    if follows(i) and follows(i + 1) and len(split(rows[i + 1])) >= 3:
        return None
    full = [row for row in body if len(split(row)) >= 3]
    if len(full) < 3:
        return None
    x0, x1 = min(w.x0 for row in body for w in row["words"]), max(w.x1 for row in body for w in row["words"])
    bounds = _columns(full, x0, x1, size)
    n = len(bounds) - 1
    if n < 3 or any(len(split(row)) < n - (n > 3) for row in full):
        return None
    if any(w.x1 > bounds[1] for row in body if row not in full for w in row["words"]):
        return None
    for row in full:  # two pieces in one column: the columns are an accident
        places = [sum(1 for b in bounds if b <= chunk[0].cx) for chunk in split(row)]
        if len(set(places)) < len(places):
            return None
    cells = [_text_of(cell) for row in full[1:] for cell in _cells_of(row, bounds)[1:]]
    filled = [c for c in cells if c]
    if len(filled) < 4 or any(len(c) > 40 for c in filled) or sum(1 for c in filled if NUMBER_RE.search(c)) < 0.6 * len(filled):
        return None
    grid = [_place(row, bounds, size, []) for row in body]
    return {"box": (x0, body[0]["y0"], x1, body[-1]["y1"]), "rows": grid}


def _page_tables(sheet, words, before):
    """([{box, rows}], [box of a table that could not be read]) for one page.

    A region counts as a table when a table caption stands next to it, or when it continues one: under or beside an
    accepted table, or at the top of the page with the columns of the last table of the page before. Everything else
    between rules is a chart, a formula or a page ornament and stays text.
    """
    flat, upright = _rules(sheet)
    captions = _caption_boxes(words)
    if len(flat) < 2:
        return [t for t in (_unruled_table(words, c) for c in captions) if t], []
    found = _boxed_tables(words, flat, upright)
    for region in _table_regions(words, flat):
        x0, y0, x1, y1 = region
        if any(_overlap(region, t["box"]) > 0.4 for t in found):
            continue
        inside = [w for w in words if x0 - 3 <= w.cx <= x1 + 3 and y0 - 1 <= w.cy <= y1 + 1]
        rows = _rows(list(inside))
        if len(rows) < 2:
            continue
        numeric = sum(1 for w in inside if _is_numeric(w.text))
        grid = _grid(rows, x0, x1, [r for r in flat if y0 < r[2] < y1 and r[1] - r[0] < 0.9 * (x1 - x0)]) if numeric >= 4 else None
        found.append({"box": region, "rows": grid, "words": numeric < 4})
    accepted, waiting = [t for t in found if _near(t["box"], captions)], []
    waiting = [t for t in found if t not in accepted]
    grown = True
    while grown and waiting:
        grown = False
        for t in list(waiting):
            x0, y0, x1, y1 = t["box"]
            beside = any(min(y1, a["box"][3]) - max(y0, a["box"][1]) > 0.6 * (y1 - y0) and max(x0 - a["box"][2], a["box"][0] - x1) < 40 for a in accepted)
            goes_on = y0 < 0.16 * sheet.height and before and t["rows"] and _width(t["rows"]) == before
            if beside or goes_on or _near(t["box"], [a["box"] for a in accepted], 14, 14):
                accepted.append(t)
                waiting.remove(t)
                grown = True
    for c in captions:
        if not any(_near(t["box"], [c]) for t in accepted):
            t = _unruled_table(words, c)
            if t and not any(_overlap(t["box"], a["box"]) > 0 for a in accepted):
                accepted.append(t)
    tables = [t for t in accepted if t["rows"]]
    return tables, [t["box"] for t in accepted if not t["rows"] and not t.get("words")]


def _width(rows):
    return max(sum(span for _, span in row) for row in rows)


# ---------------------------------------------------------------------------
# paragraphs
# ---------------------------------------------------------------------------

def _mask(text):
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", text).strip().lower())


def _lines(words):
    """The rows of one block, each a list of words; a line keeps its own reading order."""
    return [row["words"] for row in _rows(words)]


def _plain(line):
    return "".join(p for p, _ in _join_words(line)).strip()


def _line_numbers(words):
    """The line numbers that submission templates print in the margins (left, right or both)."""
    text = [w for w in words if re.search(r"[A-Za-z一-鿿]{2}", w.text)]
    if len(text) < 30:
        return set()
    lefts, rights = sorted(w.x0 for w in text), sorted(w.x1 for w in text)
    left, right = lefts[len(lefts) // 50], rights[-1 - len(rights) // 50]
    out = set()
    for side in ([w for w in words if w.x1 < left - 2], [w for w in words if w.x0 > right + 2]):
        numbers = sorted((w for w in side if re.fullmatch(r"\d{1,4}", w.text)), key=lambda w: w.cy)
        steps = [int(b.text) - int(a.text) for a, b in zip(numbers, numbers[1:])]
        if len(numbers) >= 5 and sum(1 for s in steps if s == statistics.mode(steps) and s > 0) >= 0.8 * len(steps):
            out |= {w.order for w in numbers}
    return out


def _drop_margins(pages):
    """Remove running heads and page numbers. pages: [(height, [block of lines])]."""
    counts, total = {}, len(pages)
    for height, blocks in pages:
        seen = {_mask(_plain(line)) for block in blocks for line in block if line[0].y0 < 0.11 * height or line[0].y1 > 0.9 * height}
        for key in seen:
            counts[key] = counts.get(key, 0) + 1
    repeated = {k for k, n in counts.items() if len(k) <= 160 and n >= 3 and n >= 0.15 * total}
    dropped = 0
    for _height, blocks in pages:
        for block in blocks:
            kept = []
            for line in block:
                text = _plain(line)
                edge = line[0].y0 < 0.11 * _height or line[0].y1 > 0.9 * _height
                if edge and (_mask(text) in repeated or PAGE_NUMBER_RE.match(text)):
                    dropped += 1
                else:
                    kept.append(line)
            block[:] = kept
    return dropped


class Paragraph:
    """Text plus, for every word, where it stands in the text and in the PDF."""

    def __init__(self):
        self.text, self.words = "", []

    def add_line(self, line):
        pieces = _join_words(line)
        if not pieces:
            return self
        first = pieces[0][0]
        if self.text.endswith("-") and first[:1].islower() and len(self.text) > 1 and self.text[-2].isalpha():
            self.text = self.text[:-1]
        elif self.text and not (_cjk(self.text[-1]) and _cjk(first[:1])) and not self._url_goes_on(first):
            self.text += " "
        for text, word in pieces:
            lead = len(text) - len(text.lstrip())
            start = len(self.text) + lead
            self.text += text
            self.words.append((start, len(self.text), word))
        return self


    def _url_goes_on(self, first):
        """A web address broken over two lines is one word again."""
        if re.search(r"[-/]$", self.text) or re.search(r"\b10\.$", self.text) and re.match(r"\d{4,9}/", first):
            return True
        url = re.search(r"(?:https?://|www\.|10\.\d{4,9}/)\S*$", self.text)
        return bool(url) and (self.text[-1] in "._=?&%#~" or bool(re.match(r"[\w%=&?#~.-]*[/\d_=&%][^\s]*(?:\s|$)", first)))


def _para(lines):
    p = Paragraph()
    for line in lines:
        p.add_line(line)
    return p


COLON_CAPTION_RE = re.compile(r"^\s*\S+\s*\S*\d\S*\s?[:：|]|^\s*\S+\s+[IVXL]+\s*[:：|]")
LABEL_THEN_TITLE_RE = re.compile(r"^\s*(?:[^\W\d]+\.?)\s*(?:[A-Z]?\.?\d+(?:[.\-–]\d+)?[a-z]?|[IVXL]+)\s*(?:[:：|.]|[A-Z一-鿿]|$)")


def _goes_on(text):
    """"… as shown in" at the end of a line: the "Figure 7." that follows is no caption."""
    return len(text) > 25 and bool(re.search(r"(?:[,;(]|\b(?:in|see|and|or|of|to|by|from|with|the|both|than|on|per|cf\.|e\.g\.,?))$", text)) or bool(re.search(r"[（(、，见如由和与及至]$", text))


def _split_block(lines):
    """A block -> paragraphs: a references heading and a caption start their own."""
    out, current = [], []

    def flush():
        nonlocal current
        if current:
            out.append(current)
        current = []

    for line in lines:
        text = _plain(line)
        if REFERENCES_RE.match(text) and len(text) < 40:
            flush()
            out.append([line])
            continue
        caption = CAPTION_RE.match(text) and re.match(r"^\s*\S+\s*\S+?\s*(?:[.:：|]|\s{2}|$)", text)
        if caption and current and (COLON_CAPTION_RE.match(text) or not _goes_on(_plain(current[-1]))):
            flush()
        current.append(line)
    flush()
    return out


def _entry_number(text):
    m = ENTRY_NUMBER_RE.match(text)
    return (int(m.group(1) or m.group(2) or m.group(3) or m.group(4)), "[" if m.group(1) or m.group(2) else "") if m else None


def _reference_starts(lines):
    """Which lines of the reference list start an entry: by running number, hanging indent, spacing, or the author names."""
    texts = [_plain(line) for line in lines]
    best = set()
    for style in ("[", ""):  # "[7] Smith" / "7. Smith" / "7 Smith": only numbers that count up
        wanted, starts = None, set()
        for i, text in enumerate(texts):
            number = _entry_number(text)
            if number and number[1] == style and (wanted is None and number[0] <= 3 or number[0] in (wanted, (wanted or 0) + 1)):
                starts.add(i)
                wanted = number[0] + 1
        if len(starts) > len(best):
            best = starts
    if len(best) >= max(3, len(lines) // 12):
        return best
    # left edge of the column each line stands in
    lefts = {}
    for line in lines:
        lefts.setdefault(line[0].page, []).append(line[0].x0)
    edges = {}
    for page, xs in lefts.items():
        xs = sorted(xs)
        columns = [[xs[0]]]
        for x in xs[1:]:
            if x - columns[-1][0] > 90:
                columns.append([x])
            else:
                columns[-1].append(x)
        edges[page] = [c[0] for c in columns if len(c) >= 2] or [xs[0]]
    offset = [line[0].x0 - max((e for e in edges[line[0].page] if e <= line[0].x0 + 1), default=line[0].x0) for line in lines]
    inside = sum(1 for o in offset if o > 4)
    if inside >= 0.25 * len(lines) and len(lines) - inside >= 0.08 * len(lines):
        return {i for i, o in enumerate(offset) if o <= 2.5}
    steps = [b[0].base - a[0].base if a[0].page == b[0].page and b[0].base > a[0].base else None for a, b in zip(lines, lines[1:])]
    plain = sorted(x for x in steps if x)
    if len(plain) >= 4:
        pitch = plain[len(plain) // 4]
        wide = {i + 1 for i, x in enumerate(steps) if x and x > pitch + 0.75}
        if 0.12 * len(lines) <= len(wide):  # the first line of a column: a new entry when it reads like one
            return {0} | wide | {i + 1 for i, x in enumerate(steps) if x is None and AUTHOR_START_RE.match(texts[i + 1]) and texts[i].endswith(".")}
    return {0} | {i for i in range(1, len(lines)) if AUTHOR_START_RE.match(texts[i]) and re.search(r"(?:[.。)\]]|\d|https?://\S+)$", texts[i - 1])}


def _references_end(lines, i, size):
    """Does line i start what follows the references (an appendix heading in bold or larger type)?"""
    text = _plain(lines[i])
    if AFTER_REFERENCES_RE.match(text) and len(text) < 90:
        return True
    if len(text) > 110 or not re.match(r"(?:[A-Z]\d{0,2}(?:\.\d+)*\.?\s+|\d{1,2}(?:\.\d+)*\.?\s+)?[A-Z一-鿿]", text) or _entry_number(text) and lines[i][0].size < 1.1 * size:
        return False
    words = [w for w in lines[i] if re.search(r"[A-Za-z一-鿿]", w.text)]
    return bool(words) and (min(w.size for w in words) > 1.12 * size or all(w.bold for w in words) and len(text) > 6)


def _reference_paragraphs(lines):
    if not lines:
        return []
    starts, groups = _reference_starts(lines), []
    for i, line in enumerate(lines):
        if i in starts or not groups:
            groups.append([])
        groups[-1].append(line)
    return [_para(g) for g in groups]


def read_pdf(path):
    """{"items": [Paragraph | table dict], "info": {...}}; a table dict has rows of (words, span), page and caption."""
    fitz = _fitz()
    doc = _open(path)
    try:
        pages, tables_by_page, unread, turned, textless, margin_numbers = [], [], [], {}, 0, 0
        for page in doc:
            sheet = _Sheet(page)
            words, rotated = _page_words(sheet, fitz)
            turn = max(rotated, key=rotated.get, default=0)
            if turn and rotated[turn] > 400 and rotated[turn] > 2 * sum(len(w.text) for w in words):  # a landscape table on an upright page
                sheet = turned[page.number] = _Sheet(page, turn)
                words, _ = _page_words(sheet, fitz)
            if sum(len(w.text) for w in words) < 50:
                textless += 1
            numbered = _line_numbers(words)
            margin_numbers += len(numbered)
            words = [w for w in words if w.order not in numbered]
            low = [t for t in (tables_by_page[-1] if tables_by_page else []) if t["box"][3] > 0.6 * page.rect.height]
            tables, bad = _page_tables(sheet, words, _width(low[-1]["rows"]) if low else 0)
            boxes = [t["box"] for t in tables] + bad
            taken = set()
            for t in tables:
                ids = {w.order for row in t["rows"] for ws, _ in row for w in ws}
                t["order"] = min(ids) if ids else 0
                t["page"] = page.number
            for w in words:
                if any(b[0] - 3 <= w.cx <= b[2] + 3 and b[1] - 1 <= w.cy <= b[3] + 1 for b in boxes):
                    taken.add(w.order)
            blocks, last = [], None
            for w in words:
                if w.order in taken:
                    continue
                if w.block != last:
                    blocks.append([])
                    last = w.block
                blocks[-1].append(w)
            pages.append((sheet.height, [_lines(b) for b in blocks]))
            tables_by_page.append(tables)
            unread += [{"page": page.number + 1, "box": [round(v, 1) for v in b], **({"turn": turn} if page.number in turned else {})} for b in bad]
        count = len(pages)
        if count and textless > 0.5 * count:
            raise PdfError(f"{os.path.basename(path)}：{count} 页里有 {textless} 页没有文字层，像是扫描件。这里不做文字识别（OCR），"
                           "请用从 Word / LaTeX 导出的 PDF，或者直接给 .docx / .tex 原稿")
        links = [(page.number, tuple(link["from"]), link["uri"]) for page in doc if page.number not in turned for link in page.get_links() if link.get("uri")]
        meta = dict(doc.metadata or {})
    finally:
        doc.close()
    dropped = _drop_margins(pages)
    items = _assemble(pages, tables_by_page)
    _captions_for_unread(items, unread)
    captions = [p for p in items if isinstance(p, Paragraph) and _is_table_caption(p.text)]
    have = {t["caption"] for t in items if not isinstance(t, Paragraph) and t.get("caption")} | {u["caption"] for u in unread}
    alone = [{"page": p.words[0][2].page + 1, "caption": p.text[:120]} for p in captions if p.text not in have and p.text[:120] not in have]
    listed = [{"page": t["page"] + 1, "label": _table_label(t.get("caption", ""))} for t in items if not isinstance(t, Paragraph)]
    info = {"pages": count, "tables": listed, "tablesRead": sum(len(t) for t in tables_by_page), "tableCaptions": len(captions), "unreadTables": unread, "captionsWithoutTable": alone,
            "turnedPages": [n + 1 for n in turned], "textlessPages": textless, "droppedLines": dropped, "lineNumbers": margin_numbers, "producer": str(meta.get("producer") or "")[:80]}
    return {"items": items, "info": info, "links": links, "turned": turned}


class _Assembler:
    """Blocks in reading order -> paragraphs and tables; the reference list is cut into entries as a whole, not block by block."""

    def __init__(self, right_edges):
        self.items, self.open_para, self.heading = [], None, False
        self.right_edges = right_edges
        self.references, self.floats = None, []  # lines since the references heading; figures and tables set among them

    def add(self, kind, value):
        if self.references is not None:
            if kind == "t":
                self.floats.append(value)
                return
            if CAPTION_RE.match(_plain(value[0])):
                self.floats.append(_para(value))
                return
            size = statistics.median(w.size for line in (self.references or value)[:60] for w in line)
            for i in range(len(value)):
                if _references_end(value, i, size):
                    self.references += value[:i]
                    self.close()
                    value = value[i:]
                    break
            else:
                self.references += value
                return
        if kind == "t":
            self.items.append(value)
        else:
            self._add_block(value)

    def close(self):
        """End of the reference list."""
        self.items += _reference_paragraphs(self.references)
        marker = Paragraph()  # tells split_plain_references where the list ends
        marker.text = "Appendix"
        self.items.append(marker)
        self.items += self.floats
        self.references, self.floats, self.open_para = None, [], None

    def _add_block(self, block):
        parts = _split_block(block)
        for n, lines in enumerate(parts):
            para = _para(lines)
            text = para.text.strip()
            if not text:
                continue
            if REFERENCES_RE.match(text):
                self.items.append(para)
                self.references, self.open_para = [], None
                for part in parts[n + 1:]:
                    self.add("p", part)
                return
            last = self.open_para
            cut = last is not None and CAPTION_RE.match(text) and _goes_on(last.text) and not LABEL_THEN_TITLE_RE.match(text)
            special = not cut and bool(CAPTION_RE.match(text) or HEADING_RE.match(text) and len(text) < 100)
            # a sentence that runs over a column, a page or a figure
            if (last is not None and not SENTENCE_END_RE.search(last.text)
                    and (self._next_line(last, para) or not special and not self.heading and not ENTRY_START_RE.match(text) and _same_size(last, para)
                         and (cut or text[:1].islower() or _cjk(text[:1]) and _cjk(last.text[-1:])))):
                for line in lines:
                    last.add_line(line)
                continue
            self.items.append(para)
            if not special or not CAPTION_RE.match(text):  # a heading goes on only when its line is full
                self.open_para, self.heading = para, special


    def _next_line(self, last, para):
        """The line below a full line, as Word writes them: every line a block of its own ("… 共纳入 / 128 例样本")."""
        a, b, left = last.words[-1][2], para.words[0][2], last.words[0][2].x0
        edge = self.right_edges.get(a.page, 1e9)
        # the line is full, or the next word would not have fitted on it
        full = a.x1 >= edge - 1.3 * a.size or a.x1 >= 0.75 * edge and a.x1 + b.x1 - b.x0 >= edge - 0.3 * a.size
        listed = CAPTION_RE.match(para.text) or ENTRY_START_RE.match(para.text)
        pitch = 1.9 if listed else 2.6  # double-spaced manuscripts
        return a.page == b.page and 0 < b.base - a.base <= pitch * a.size and _same_size(last, para) and full and b.x0 <= left + 1


def _same_size(last, para):
    a, b = last.words[-1][2], para.words[0][2]
    return a.sup or b.sup or abs(a.size - b.size) <= 0.08 * max(a.size, b.size)


def _assemble(pages, tables_by_page):
    edges = {}
    for _height, blocks in pages:
        ends = sorted(line[-1].x1 for block in blocks for line in block)
        if ends:
            edges[next(line[0].page for block in blocks for line in block)] = ends[-1 - len(ends) // 20]
    out = _Assembler(edges)
    for (_height, blocks), tables in zip(pages, tables_by_page):
        queue = [(min(w.order for line in block for w in line), "p", block) for block in blocks if any(block)]
        queue += [(t["order"], "t", t) for t in tables]
        for _order, kind, value in sorted(queue, key=lambda q: q[0]):
            out.add(kind, value)
    if out.references is not None:
        out.close()
    return _captions_first(out.items)


def _box(para):
    words = [w for _, _, w in para.words]
    return min(w.x0 for w in words), min(w.y0 for w in words), max(w.x1 for w in words), max(w.y1 for w in words)


def _captions_first(items):
    """Put every table right behind its own caption (nearest one above, else below), so that titles are never mixed up."""
    captions = [i for i in items if isinstance(i, Paragraph) and TABLE_CAPTION_RE.match(i.text)]
    pairs = []
    for t in (i for i in items if not isinstance(i, Paragraph)):
        x0, y0, x1, y1 = t["box"]
        for c in captions:
            if c.words[0][2].page != t["page"]:
                continue
            cx0, cy0, cx1, cy1 = _box(c)
            if min(x1, cx1) - max(x0, cx0) <= 0:
                continue
            above, below = y0 - cy1, cy0 - y1
            if -6 <= above < 70:
                pairs.append((above, id(c), id(t), c, t))
            elif -6 <= below < 45:
                pairs.append((below + 12, id(c), id(t), c, t))
    used_c, used_t = {}, set()
    for _d, c_id, t_id, c, t in sorted(pairs, key=lambda p: p[0]):
        if c_id not in used_c and t_id not in used_t:
            used_c[c_id] = t
            used_t.add(t_id)
            t["caption"] = c.text
    out = []
    for item in items:
        if isinstance(item, Paragraph):
            out.append(item)
            if id(item) in used_c:
                out.append(used_c[id(item)])
        elif id(item) not in used_t:
            out.append(item)
    return out


def _table_label(caption):
    m = TABLE_CAPTION_RE.match(caption or "")
    return re.sub(r"\s+", " ", m.group(0)).strip() if m else ""


def _is_table_caption(text):
    """A caption, not a sentence that starts with "Table 3 shows"."""
    m = TABLE_CAPTION_RE.match(text)
    if not m or len(text) >= 1500:
        return False
    rest = text[m.end():].lstrip()
    if not rest or rest[0] in ".:：．|–—-":
        return True
    if text.lstrip()[0] in "续表":
        return len(rest) < 80 and not re.match(r"[,，、和与及至~]|(?:给出|显示|列出|展示|报告|汇总|总结|对比|比较|所示|中|为|是|可|的)", rest) and not rest.endswith("。")
    return rest[0].isupper() and text[m.end():m.end() + 1].isspace()


def _captions_for_unread(items, unread):
    for u in unread:
        x0, y0, x1, y1 = u["box"]
        best = None
        for p in items:
            if not isinstance(p, Paragraph) or not TABLE_CAPTION_RE.match(p.text) or p.words[0][2].page + 1 != u["page"]:
                continue
            _x0, cy0, _x1, cy1 = _box(p)
            distance = min(abs(y0 - cy1), abs(cy0 - y1))
            if distance < 70 and (best is None or distance < best[0]):
                best = (distance, p.text)
        u["caption"] = best[1][:120] if best else ""


# ---------------------------------------------------------------------------
# .docx
# ---------------------------------------------------------------------------

_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
_DOC = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>')
_BORDERS = ('<w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>' + "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="999999"/>' for side in
            ("top", "left", "bottom", "right", "insideH", "insideV")) + "</w:tblBorders></w:tblPr>")
_BAD_XML_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _run(text, bold=False):
    return f'<w:r>{"<w:rPr><w:b/></w:rPr>" if bold else ""}<w:t xml:space="preserve">{escape(_BAD_XML_RE.sub("", text))}</w:t></w:r>'


def _cell_text(words):
    """Cell text with, for the word map, one entry over the whole text per word (cells are marked as a whole)."""
    text = _BAD_XML_RE.sub("", _text_of(words))
    return text, [(0, len(text), w) for w in words]


def write_docx(content, out_path):
    """Write the .docx and return the word map: one list per w:p in document order, [(start, end, page, x0, y0, x1, y1)]."""
    links = {}
    for page, box, uri in content["links"]:
        links.setdefault(page, []).append((box, uri))
    targets, wmap, parts = [], [], [_DOC]

    def remember(words):
        wmap.append([(s, e, w.page, round(w.x0, 1), round(w.y0, 1), round(w.x1, 1), round(w.y1, 1)) for s, e, w in words])

    for item in content["items"]:
        if isinstance(item, Paragraph):
            text = _BAD_XML_RE.sub("", item.text)
            extra = []
            for _s, _e, w in item.words:
                for box, uri in links.get(w.page, ()):
                    if box[0] <= w.cx <= box[2] and box[1] <= w.cy <= box[3] and uri not in extra and uri not in text:
                        extra.append(uri)
            hidden = ""
            for uri in extra[:20]:  # a link behind a word ("here"): kept without visible text
                targets.append(uri)
                hidden += f'<w:hyperlink r:id="L{len(targets)}"><w:r><w:t></w:t></w:r></w:hyperlink>'
            parts.append(f"<w:p>{_run(text)}{hidden}</w:p>")
            remember(item.words)
            continue
        cols = max(sum(s for _, s in row) for row in item["rows"])
        parts.append(f'<w:tbl>{_BORDERS}<w:tblGrid>{"<w:gridCol/>" * cols}</w:tblGrid>')
        for row in item["rows"]:
            parts.append("<w:tr>")
            for words, span in row:
                text, mapped = _cell_text(words)
                digits = [w for w in words if NUMBER_RE.search(w.text) and not w.sup]
                bold = bool(digits) and all(w.bold for w in digits)
                props = f'<w:tcPr><w:gridSpan w:val="{span}"/></w:tcPr>' if span > 1 else ""
                parts.append(f'<w:tc>{props}<w:p>{_run(text, bold) if text else ""}</w:p></w:tc>')
                remember(mapped)
            parts.append("</w:tr>")
        parts.append("</w:tbl>")
    parts.append("</w:body></w:document>")
    rels = "".join(f'<Relationship Id="L{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="{escape(u, {chr(34): "&quot;"})}" TargetMode="External"/>'
                   for i, u in enumerate((_BAD_XML_RE.sub("", t) for t in targets), 1))
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/document.xml", "".join(parts))
        if rels:
            z.writestr("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + rels + "</Relationships>")
    return wmap


def convert(path, out_path):
    """PDF -> .docx. Returns {"info", "wordMap", "turned"}; raises PdfError with a message for the user.

    The boxes of the word map are in reading coordinates; `turned` has the _Sheet of every page that was read turned."""
    content = read_pdf(path)
    return {"info": content["info"], "wordMap": write_docx(content, out_path), "turned": content["turned"]}


if __name__ == "__main__":
    print(convert(sys.argv[1], sys.argv[2])["info"])
