#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批注版 PDF：给原文 PDF 的副本加高亮批注，每条需要处理的信号一条；另外给每条信号算出所在页码。

定位沿用批注版 Word 的办法：PDF 先读成 .docx（见 pdf_source），信号在 .docx 里的段落 / 单元格 / 句子，
再按读取时记下的每个词的位置换回 PDF 页面上的矩形。
- 全文性的信号（P 值堆积、编号跳号等）放在第一页左上角的便笺里。
- 模型判读为"可解释"的不批注；原文件不改，只写副本 <原文件名>.geng-comments.pdf。
需要 PyMuPDF 和 python-docx。
"""

from __future__ import annotations

import os
import shutil
import tempfile

import docx_comments
import pdf_source
from legacy_doc import original_stem

W = docx_comments.W
SEVERITIES = ("high", "medium", "low", "info")
COLORS = {"high": (1.0, 0.62, 0.58), "medium": (1.0, 0.80, 0.42), "low": (1.0, 0.94, 0.48), "info": (0.74, 0.87, 1.0)}


def comments_name(source):
    return f"{original_stem(source)}.geng-comments.pdf"


class Locator:
    """信号 -> PDF 页码和矩形。"""

    def __init__(self, docx_path, word_map):
        import docx

        self.doc = docx.Document(docx_path)
        self.annotator = docx_comments._Annotator(self.doc)
        self.paragraphs = list(self.doc.element.iter(W + "p"))
        self.index = {p: i for i, p in enumerate(self.paragraphs)}
        self.word_map = word_map

    def find(self, finding):
        """返回 (挂在什么上, 页号（从 0 起）, [矩形]) 或 None。"""
        found = self.annotator.anchor(finding)
        if not found:
            return None
        runs, kind = found
        covered = {run._r for run in runs}
        p_el = runs[0]._r
        while p_el is not None and p_el.tag != W + "p":
            p_el = p_el.getparent()
        pos, start, end = 0, None, 0
        for r in p_el.iter(W + "r"):
            length = sum(len(t.text or "") for t in r.iter(W + "t"))
            if r in covered:
                start = pos if start is None else start
                end = pos + length
            pos += length
        words = [w for w in self.word_map[self.index[p_el]] if start is not None and w[0] < end and w[1] > start]
        if not words:
            return None
        page = words[0][2]
        return kind, page, _line_boxes([_covered(w, start, end) for w in words if w[2] == page])


def _covered(word, start, end):
    """中文没有空格，一个词块常跨两句；汉字等宽，按字数裁到要标的那几个字。西文词整个标。"""
    s, e, _page, x0, y0, x1, y1 = word
    step = (x1 - x0) / max(1, e - s)
    if step > 0.6 * (y1 - y0):
        x0, x1 = x0 + max(0, start - s) * step, x1 - max(0, e - end) * step
    return x0, y0, x1, y1


def _line_boxes(boxes):
    """一行一个矩形。"""
    lines = []
    for x0, y0, x1, y1 in boxes:
        if lines:
            a = lines[-1]
            if min(a[3], y1) - max(a[1], y0) > 0.4 * min(a[3] - a[1], y1 - y0) and x0 >= a[0] - 2:
                lines[-1] = (a[0], min(a[1], y0), max(a[2], x1), max(a[3], y1))
                continue
        lines.append((x0, y0, x1, y1))
    return lines


def add_pages(findings, docx_path, word_map):
    """给每条信号写上 page（从 1 起）；全文性的信号没有页码。没装 python-docx 时跳过。"""
    try:
        locator = Locator(docx_path, word_map)
    except ImportError:
        return 0
    done = 0
    for finding in findings:
        found = locator.find(finding)
        if found and found[0] != "全文":
            finding["page"] = found[1] + 1
            done += 1
    return done


def annotate_pdf(source, data, verdicts, out_path, type_label=str, sev_label=None, stat_pairs=None):
    """写批注版副本。返回 {path, comments, unplaced, explained, anchors, sourceUnchanged} 或 {error}。"""
    try:
        import docx  # noqa: F401
    except ImportError:
        return {"error": '需要 python-docx：python -m pip install -U "python-docx>=1.2"'}
    if os.path.abspath(source) == os.path.abspath(out_path):
        return {"error": "批注版不能覆盖原文件"}
    sev_label = sev_label or {}
    before = docx_comments._sha1(source)
    work = tempfile.mkdtemp(prefix="geng-pdf-")
    try:
        path = os.path.join(work, "source.docx")
        converted = pdf_source.convert(source, path)
        locator = Locator(path, converted["wordMap"])
        doc = pdf_source._open(source)
    except pdf_source.PdfError as exc:
        return {"error": str(exc)}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    vmap = {v.get("id"): v for v in verdicts.get("verdicts", []) if isinstance(v, dict)}
    placed, unplaced, explained, kinds, spots = 0, [], 0, {}, {}
    for finding in sorted(data.get("findings", []), key=lambda f: str(f.get("id", ""))):
        verdict = vmap.get(finding.get("id"), {})
        if str(verdict.get("verdict") or "").strip() == "可解释":
            explained += 1
            continue
        found = locator.find(finding)
        if not found:
            unplaced.append(finding.get("id", ""))
            continue
        kind, page_no, boxes = found
        pairs = stat_pairs(finding.get("stat")) if stat_pairs else []
        text = "\n".join(docx_comments._comment_lines(finding, verdict, type_label, sev_label, pairs, placed == 0, kind))
        if kind == "全文":
            text = text.replace("批注挂在标题上", "便笺放在第一页左上角")
            page_no, boxes = 0, [("note", placed)]
        # 同一处的几条信号合成一条批注，不叠好几层颜色
        spot = spots.setdefault((page_no, tuple(boxes)), {"texts": [], "severity": "info"})
        spot["texts"].append(text)
        spot["severity"] = min(spot["severity"], finding.get("severity"), key=lambda s: SEVERITIES.index(s) if s in SEVERITIES else 9)
        placed += 1
        kinds[kind] = kinds.get(kind, 0) + 1
    notes = 0
    try:
        for (page_no, boxes), spot in spots.items():
            page = doc[page_no]
            if boxes[0][0] == "note":
                mark = page.add_text_annot(_point(page, 10, 12 + 22 * notes) * page.derotation_matrix, "", icon="Note")
                notes += 1
            else:
                mark = page.add_highlight_annot(quads=[_quad(box, converted["turned"].get(page_no)) for box in boxes])
            mark.set_colors(stroke=COLORS[spot["severity"]])
            mark.set_info(title=docx_comments.AUTHOR, content="\n\n".join(spot["texts"]))
            mark.update()
        doc.save(out_path, garbage=1, deflate=True)
    except (RuntimeError, ValueError) as exc:  # permissions, damaged pages
        return {"error": f"写不了批注：{exc}"}
    finally:
        doc.close()
    return {"path": out_path, "comments": placed, "unplaced": unplaced, "explained": explained, "anchors": kinds,
            "sourceUnchanged": docx_comments._sha1(source) == before}


def _quad(box, sheet):
    """PyMuPDF 的批注用未旋转页面的坐标；横排的页是转正了读的，四个角要转回去，方向也跟着文字走。"""
    fitz = pdf_source._fitz()
    x0, y0, x1, y1 = box
    corners = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
    return fitz.Quad(*[fitz.Point(*(sheet.original(*c) if sheet else c)) for c in corners])


def _point(page, x, y):
    fitz = pdf_source._fitz()
    return fitz.Point(page.rect.x0 + x, page.rect.y0 + y)
