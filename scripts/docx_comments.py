#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批注版 Word：给原文 DOCX 的副本加 Word 批注，每条需要处理的信号一条。

- 表格里的信号挂在对应单元格上（行列号与 read_docx 的数法一致：含嵌套表、按 gridSpan 补位）；
  找不到单元格时挂在表题上，再不行挂在表的第一个非空单元格上。
- 正文信号挂在命中的那句话上；那句话跨了超链接、域或复杂格式时，退回整段。
- 模型判读为"可解释"的不批注；没判读的照样批注，并写明"模型尚未判读"。
- 原文件不改：只写副本 <原文件名>.geng-comments.docx。需要 python-docx 1.2 及以上。
"""

from __future__ import annotations

import copy
import hashlib
import os
import re

from legacy_doc import original_stem

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
AUTHOR = "geng-skills"
INITIALS = "GS"
CAPTION_RE = re.compile(r"^\s*(?:续?表|Table|TABLE|Tab\.)\s*[A-Za-z]?\s*\d")
TEXT_KEYS = ("sentence", "entry", "context", "text", "phrase")
TEXT_LIST_KEYS = ("sentences", "missing", "citations", "duplicates", "snippets", "phrases", "captions", "examples", "groups")
FIGURE_CAPTION_RE = re.compile(r"^\s*(?:图|Figure|FIGURE|Fig\.?)\s*[A-Za-z]?\s*\d")
DISCLAIMER = "说明：geng-skills 投稿前自检的参考意见，不构成造假结论；原文件未改动，这是副本。"
SIMPLE_RUN_CHILDREN = {W + "rPr", W + "t", W + "tab", W + "br", W + "cr"}


def comments_name(source):
    return f"{original_stem(source)}.geng-comments.docx"


def _norm(text):
    return re.sub(r"\s+", "", str(text or ""))


def _sha1(path):
    with open(path, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest()


def _grid_span(tc):
    span = tc.find(f"{W}tcPr/{W}gridSpan")
    try:
        return max(1, int(span.get(W + "val"))) if span is not None else 1
    except (TypeError, ValueError):
        return 1


def _cell_grid(tbl):
    """表 -> 行 -> 列的 w:tc（横向合并的单元格按 gridSpan 占多列，与 read_docx 的列号一致）。"""
    grid = []
    for tr in tbl.findall(W + "tr"):
        row = []
        for tc in tr.findall(W + "tc"):
            row.extend([tc] * _grid_span(tc))
        grid.append(row)
    return grid


def _tc_text(tc):
    return " ".join("".join(t.text or "" for t in p.iter(W + "t")) for p in tc.findall(W + "p")).strip()


def _snippets(finding):
    """从 stat 和位置里收集可用来定位正文的句子。"""
    stat = finding.get("stat") or {}
    out = []

    def add(value):
        if isinstance(value, str) and len(_norm(value)) >= 4:
            out.append(value)

    for key in TEXT_KEYS:
        add(stat.get(key))
    for key in TEXT_LIST_KEYS:
        for item in stat.get(key) or []:
            if isinstance(item, dict):
                for sub in ("sentence", "text", "caption", "context"):
                    add(item.get(sub))
                for caption in item.get("captions") or []:
                    add(caption)
            elif isinstance(item, (list, tuple)):  # duplicate_caption_text: groups of captions
                for sub in item:
                    add(sub)
            else:
                add(item)
    tail = str(finding.get("location") or "").split("#", 1)[-1]
    match = re.match(r"正文\s*[:：]\s*(.+)", tail)
    if match:
        add(match.group(1).rstrip("…. "))
    return out


class _Annotator:
    def __init__(self, doc):
        from docx.text.paragraph import Paragraph

        self.doc = doc
        self.Paragraph = Paragraph
        root = doc.element
        # 与 read_docx 一样：document 里按出现顺序数所有 w:tbl（含嵌套表），跳过没有行的
        self.tables = [t for t in root.iter(W + "tbl") if t.findall(W + "tr")]
        in_tables = {p for t in self.tables for p in t.iter(W + "p")}
        body = root.find(W + "body")
        self.body_paras = [p for p in body.iter(W + "p") if p not in in_tables] if body is not None else []
        self.all_paras = list(body.iter(W + "p")) if body is not None else []  # captions can sit in layout tables

    def para(self, p_el):
        return self.Paragraph(p_el, self.doc._body)

    # ---------------------------------------------------------------- anchors
    def runs_of(self, p_el):
        runs = self.para(p_el).runs
        return runs if runs and any(r.text.strip() for r in runs) else None

    def cell_runs(self, tc):
        for p_el in tc.findall(W + "p"):
            runs = self.runs_of(p_el)
            if runs:
                return runs
        return None

    def sentence_runs(self, p_el, snippet):
        """把命中的那句话单独切成几个 run；切不了（超链接、域、复杂格式）返回 None。"""
        paragraph = self.para(p_el)
        runs = paragraph.runs
        text = "".join(r.text for r in runs)
        start = text.find(snippet)
        if start < 0 or not snippet:
            return None
        end = start + len(snippet)
        if not self._split_at(paragraph, end) or not self._split_at(paragraph, start):
            return None
        covered, pos = [], 0
        for run in paragraph.runs:
            length = len(run.text)
            if pos >= start and pos + length <= end and length:
                covered.append(run)
            pos += length
        return covered or None

    def _split_at(self, paragraph, offset):
        from docx.text.run import Run

        pos = 0
        for run in paragraph.runs:
            length = len(run.text)
            if pos == offset or pos + length == offset:
                return True
            if pos < offset < pos + length:
                if any(child.tag not in SIMPLE_RUN_CHILDREN for child in run._r):
                    return False
                text = run.text
                twin = copy.deepcopy(run._r)
                run._r.addnext(twin)
                run.text = text[: offset - pos]
                Run(twin, run._parent).text = text[offset - pos:]
                return True
            pos += length
        return offset == pos

    def table_anchor(self, finding, index):
        if index >= len(self.tables):
            return None
        tbl = self.tables[index]
        grid = _cell_grid(tbl)
        stat = finding.get("stat") or {}
        first = (stat.get("cells") or [None])[0]
        first = first if isinstance(first, dict) else {}
        token = _norm(first.get("cell") or first.get("reported") or (stat.get("reported") if isinstance(stat.get("reported"), str) else ""))
        if finding.get("type") == "raw_p_mismatch":  # written "P 0.021", the cell only says 0.021
            token = re.sub(r"^[Pp](?=[\d.<>＜＞≤≥])", "", token)
        tail = str(finding.get("location") or "").split("#", 1)[-1]
        positions = []
        row_m, col_m = re.search(r"行\s*(\d+)", tail), re.search(r"列\s*(\d+)", tail)
        if row_m and col_m:
            positions.append((int(row_m.group(1)) - 1, int(col_m.group(1)) - 1))
        for source in (first, stat):
            row, col = source.get("row"), source.get("col", source.get("column"))
            if isinstance(row, int) and isinstance(col, int):
                positions.append((row - 1, col - 1))
        for r, c in positions:
            if 0 <= r < len(grid) and 0 <= c < len(grid[r]):
                tc = grid[r][c]
                if (not token or token in _norm(_tc_text(tc))):
                    runs = self.cell_runs(tc)
                    if runs:
                        return runs, "单元格"
        if token:
            for row in grid:
                for tc in dict.fromkeys(row):
                    if token in _norm(_tc_text(tc)):
                        runs = self.cell_runs(tc)
                        if runs:
                            return runs, "单元格"
        if row_m and not col_m:
            r = int(row_m.group(1)) - 1
            if 0 <= r < len(grid):
                for tc in dict.fromkeys(grid[r]):
                    runs = self.cell_runs(tc)
                    if runs:
                        return runs, "该行"
        caption = self.caption_of(tbl)
        if caption is not None:
            return caption, "表题"
        for row in grid:
            for tc in dict.fromkeys(row):
                runs = self.cell_runs(tc)
                if runs:
                    return runs, "表格"
        return None

    def caption_of(self, tbl):
        """表题：表格前面（或后面）最近的非空段落，以"表 N / Table N"开头才算。"""
        for step in ("getprevious", "getnext"):
            sibling, hops = getattr(tbl, step)(), 0
            while sibling is not None and hops < 3:
                if sibling.tag == W + "tbl":
                    break
                if sibling.tag == W + "p":
                    text = "".join(t.text or "" for t in sibling.iter(W + "t"))
                    if text.strip():
                        if CAPTION_RE.match(text):
                            return self.runs_of(sibling)
                        break
                sibling, hops = getattr(sibling, step)(), hops + 1
        return None

    def text_anchor(self, finding):
        tail = str(finding.get("location") or "").split("#", 1)[-1]
        for snippet in _snippets(finding):
            key = _norm(snippet)[:24]
            for p_el in self.body_paras:
                plain = "".join(t.text or "" for t in p_el.iter(W + "t"))
                if key and key in _norm(plain):
                    runs = self.sentence_runs(p_el, snippet.strip()) if snippet.strip() in plain else None
                    if runs:
                        return runs, "句子"
                    runs = self.runs_of(p_el)
                    if runs:
                        return runs, "段落"
        numbers = []
        ref = re.search(r"参考文献\s*第\s*(\d+)\s*条", tail)
        if ref:
            numbers.append(ref.group(1))
        if "参考文献" in tail:  # reference_never_cited: stat.entries
            numbers += [str(n) for n in (finding.get("stat") or {}).get("entries") or [] if isinstance(n, int)]
        for number in numbers:
            pattern = re.compile(r"^\s*[\[［(（]?\s*%s\s*[\]］)）.、]" % number)
            for p_el in self.body_paras:
                plain = "".join(t.text or "" for t in p_el.iter(W + "t"))
                if pattern.match(plain):
                    runs = self.runs_of(p_el)
                    if runs:
                        return runs, "条目"
        kind = re.match(r"\s*([图表])题注", tail)
        if kind:  # caption numbering: the first caption of that kind
            caption_re = FIGURE_CAPTION_RE if kind.group(1) == "图" else CAPTION_RE
            for p_el in self.all_paras:
                plain = "".join(t.text or "" for t in p_el.iter(W + "t"))
                if caption_re.match(plain):
                    runs = self.runs_of(p_el)
                    if runs:
                        return runs, "题注"
        return None

    def document_anchor(self):
        """全文性的信号（P 值堆积、编号跳号找不到题注等）挂在第一个有文字的段落（通常是标题）上。"""
        for p_el in self.body_paras:
            runs = self.runs_of(p_el)
            if runs:
                return runs, "全文"
        return None

    def anchor(self, finding):
        tail = str(finding.get("location") or "").split("#", 1)[-1]
        table = re.match(r"\s*表\s*(\d+)", tail)
        if table:
            found = self.table_anchor(finding, int(table.group(1)) - 1)
            if found:
                return found
        return self.text_anchor(finding) or self.document_anchor()


def _comment_lines(finding, verdict, type_label, sev_label, pairs, first, kind=""):
    level = sev_label.get(finding.get("severity"), "")
    level = level if level in ("", "提示") else level + "风险"
    lines = [f"geng-skills · {level}：{type_label(finding.get('type', ''))}（{finding.get('id', '')}）"]
    if kind in ("全文", "题注"):  # not the exact spot: say what the signal is about
        where = str(finding.get("location") or "").split("#", 1)[-1]
        lines.append(f"范围：{where}（全文性的信号，批注挂在{'标题' if kind == '全文' else '第一个题注'}上）")
    explanation = str(finding.get("explanation") or "")
    lines.append(explanation if len(explanation) <= 160 else explanation[:159] + "…")
    if pairs:
        lines.append(" · ".join(f"{k} {v}" for k, v in pairs))
    previous = finding.get("previous") or {}
    if previous.get("status") == "new":
        lines.append("和上次相比：新出现。")
    elif previous.get("status") == "changed":
        lines.append("和上次相比：数字变了" + (f"（上次判读：{previous['verdict']}）。" if previous.get("verdict") else "。"))
    if verdict.get("verdict"):
        lines.append(f"模型判读{'（沿用上次）' if verdict.get('carried') else ''}：{verdict['verdict']}" + (f"。{verdict['comment']}" if verdict.get("comment") else ""))
    else:
        lines.append("模型尚未判读：这只是脚本信号。")
    if first:
        lines.append(DISCLAIMER)
    return lines


def annotate_docx(source, data, verdicts, out_path, type_label=str, sev_label=None, stat_pairs=None):
    """写批注版副本。返回 {path, comments, unplaced, explained, anchors, sourceUnchanged} 或 {error}。"""
    try:
        import docx
        from docx.document import Document as _Doc
    except ImportError:
        return {"error": '需要 python-docx 1.2 及以上：python -m pip install -U "python-docx>=1.2"'}
    if not hasattr(_Doc, "add_comment"):
        return {"error": '需要 python-docx 1.2 及以上（当前版本没有批注功能）：python -m pip install -U "python-docx>=1.2"'}
    if os.path.abspath(source) == os.path.abspath(out_path):
        return {"error": "批注版不能覆盖原文件"}
    sev_label = sev_label or {}
    before = _sha1(source)
    doc = docx.Document(source)
    annotator = _Annotator(doc)
    vmap = {v.get("id"): v for v in verdicts.get("verdicts", []) if isinstance(v, dict)}
    placed, unplaced, explained, kinds = 0, [], 0, {}
    for finding in sorted(data.get("findings", []), key=lambda f: str(f.get("id", ""))):
        verdict = vmap.get(finding.get("id"), {})
        if str(verdict.get("verdict") or "").strip() == "可解释":
            explained += 1
            continue
        found = annotator.anchor(finding)
        if not found:
            unplaced.append(finding.get("id", ""))
            continue
        runs, kind = found
        pairs = stat_pairs(finding.get("stat")) if stat_pairs else []
        lines = _comment_lines(finding, verdict, type_label, sev_label, pairs, placed == 0, kind)
        comment = doc.add_comment(runs, text=lines[0], author=AUTHOR, initials=INITIALS)
        for line in lines[1:]:
            comment.add_paragraph(line)
        placed += 1
        kinds[kind] = kinds.get(kind, 0) + 1
    doc.save(out_path)
    return {"path": out_path, "comments": placed, "unplaced": unplaced, "explained": explained, "anchors": kinds,
            "sourceUnchanged": _sha1(source) == before}
