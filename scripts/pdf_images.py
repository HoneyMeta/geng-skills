#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 PDF 里取图：嵌入的位图按原始数据取出，矢量画的图按图题附近的绘图区域渲染成 PNG。

- 同一张位图在文中放了几次，数它被放置的次数（references）。
- 每页都出现的 logo、很小的图标、整页背景不取。
- 被导出软件切成条的图，合起来渲染成一张。
- 读不成的表格另外渲染成图片（render_unread），给模型和人对照着看。
"""

from __future__ import annotations

import hashlib
import os
import re
from collections import Counter, defaultdict

import pdf_source

FIGURE_RE = re.compile(r"^\s*(?:(?:Figure|FIGURE|Fig\.?|FIG\.?|Scheme|Plate)\s*[A-Z]?\.?\s*(?:\d+|[IVXL]+\b)|(?:附?图)\s*[A-Z]?\s*\d+)")
TABLE_RE = re.compile(r"^\s*(?:(?:Table|TABLE|Tab\.)\s*[A-Z]?\.?\s*(?:\d+|[IVXL]+\b)|续?表\s*[A-Z]?\s*\d+)")
WEB_FORMATS = {"png", "jpeg", "jpg", "bmp", "gif", "tiff"}
CELL = 4  # points per grid cell when drawings are grouped


def _captions(page):
    return [((b[0], b[1], b[2], b[3]), re.sub(r"\s+", " ", b[4]).strip()) for b in page.get_text("blocks") if b[6] == 0 and FIGURE_RE.match(b[4])]


def _caption_for(box, captions, reach=60):
    best = None
    for c, text in captions:
        if min(box[2], c[2]) - max(box[0], c[0]) <= 0:
            continue
        below, above = c[1] - box[3], box[1] - c[3]
        distance = below if below >= -8 else above + 15 if above >= -8 else None
        if distance is not None and distance < reach and (best is None or distance < best[0]):
            best = (distance, text)
    return best[1] if best else ""


def _components(boxes, page_rect):
    """Group drawing operations that touch (within one grid cell) into figures: [(box, number of operations)]."""
    cols, rows = int(page_rect.width / CELL) + 2, int(page_rect.height / CELL) + 2
    owner, parent = {}, []

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    kept = []
    for box in boxes:
        x0, y0, x1, y1 = (max(0, box[0] - page_rect.x0), max(0, box[1] - page_rect.y0), min(page_rect.width, box[2] - page_rect.x0), min(page_rect.height, box[3] - page_rect.y0))
        if x1 < x0 or y1 < y0 or (x1 - x0) * (y1 - y0) > 0.85 * page_rect.width * page_rect.height:
            continue
        me = len(parent)
        parent.append(me)
        kept.append(box)
        a, b, c, d = int(x0 / CELL), int(x1 / CELL), int(y0 / CELL), int(y1 / CELL)
        edge = [(i, j) for i in range(a, b + 1) for j in ({c, d} if b - a > 2 and d - c > 2 else range(c, d + 1))]
        if b - a > 2 and d - c > 2:
            edge += [(i, j) for i in (a, b) for j in range(c, d + 1)]
        for i, j in edge:
            if 0 <= i < cols and 0 <= j < rows:
                other = owner.get((i, j))
                if other is None:
                    owner[(i, j)] = me
                else:
                    parent[root(me)] = root(other)
    groups = {}
    for i, box in enumerate(kept):
        r = root(i)
        g = groups.get(r)
        groups[r] = [min(g[0], box[0]), min(g[1], box[1]), max(g[2], box[2]), max(g[3], box[3]), g[4] + 1] if g else [*box, 1]
    return merge_near([(tuple(g[:4]), g[4]) for g in groups.values()])


def merge_near(groups, gap=9):
    """Axis, legend and panels of one figure rarely touch: join groups a few points apart."""
    groups = [list(g) for g in groups if g[1] >= 3 or min(g[0][2] - g[0][0], g[0][3] - g[0][1]) > 12]
    if len(groups) > 400:
        return [tuple(g) for g in groups]
    changed = True
    while changed:
        changed = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                a, b = groups[i][0], groups[j][0]
                if a[0] - gap <= b[2] and b[0] - gap <= a[2] and a[1] - gap <= b[3] and b[1] - gap <= a[3]:
                    groups[i] = [(min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])), groups[i][1] + groups[j][1]]
                    del groups[j]
                    changed = True
                    break
            if changed:
                break
    return [tuple(g) for g in groups]


def _strips(places):
    """Placements on one page that tile a rectangle (same width, stacked without a gap) -> list of groups."""
    groups = []
    for place in sorted(places, key=lambda p: (round(p["box"][0]), p["box"][1])):
        last = groups[-1][-1]["box"] if groups else None
        box = place["box"]
        if last and abs(last[0] - box[0]) < 1 and abs(last[2] - box[2]) < 1 and abs(box[1] - last[3]) < 1.2 and box[3] - box[1] < 0.6 * (box[2] - box[0]):
            groups[-1].append(place)
        else:
            groups.append([place])
    return groups


def extract_images_pdf(path, out_dir, dpi=200):
    """返回 (items, 跳过的 logo / 图标数)。items 的字段与 docx / LaTeX 的相同，另有 page 和 rendered。"""
    fitz = pdf_source._fitz()
    doc = pdf_source._open(path)
    items, skipped = [], 0
    try:
        places, on_pages = [], defaultdict(set)
        for page in doc:
            page.set_rotation(0)  # text, drawings and pictures in the same coordinates
            whole = page.rect.width * page.rect.height
            for info in page.get_image_info(xrefs=True):
                box, xref = info["bbox"], info.get("xref") or 0
                on_pages[xref].add(page.number)
                width, height = box[2] - box[0], box[3] - box[1]
                places.append({"page": page.number, "box": box, "xref": xref, "small": width < 24 or height < 24 or min(info["width"], info["height"]) < 40,
                               "background": width * height > 0.92 * whole})
        repeated = {x for x, pages in on_pages.items() if x and len(pages) >= 3 and len(pages) > 0.3 * len(doc)}
        by_page = defaultdict(list)
        for place in places:
            if place["xref"] in repeated or place["background"]:
                skipped += 1
                continue
            by_page[place["page"]].append(place)
        captions = {page.number: _captions(page) for page in doc}
        by_xref, names = {}, Counter()

        def name(page_no, ext):
            names[page_no] += 1
            return f"p{page_no + 1:03d}_{names[page_no]:02d}.{ext}"

        def save(data, page_no, ext, box, **extra):
            file = name(page_no, ext)
            with open(os.path.join(out_dir, file), "wb") as fh:
                fh.write(data)
            item = {"file": file, "origin": f"PDF 第 {page_no + 1} 页", "bytes": len(data), "sha1": hashlib.sha1(data).hexdigest(), "references": 1,
                    "refContext": _caption_for(box, captions[page_no])[:160], "page": page_no + 1, **extra}
            items.append(item)
            return item

        def render(page_no, box):
            page = doc[page_no]
            return page.get_pixmap(dpi=dpi, clip=fitz.Rect(*box) & page.rect).tobytes("png")

        covered = defaultdict(list)
        for page_no in sorted(by_page):
            for group in _strips(by_page[page_no]):
                box = (min(p["box"][0] for p in group), min(p["box"][1] for p in group), max(p["box"][2] for p in group), max(p["box"][3] for p in group))
                if (len(group) == 1 and group[0]["small"]) or box[2] - box[0] < 24 or box[3] - box[1] < 24:
                    skipped += len(group)
                    continue
                covered[page_no].append(box)
                xref = group[0]["xref"]
                if len(group) > 1 or not xref:
                    save(render(page_no, box), page_no, "png", box, rendered="strips" if len(group) > 1 else "inline")
                    continue
                if xref in by_xref:
                    item = by_xref[xref]
                    item["references"] += 1
                    item.setdefault("otherContexts", []).append(_caption_for(box, captions[page_no])[:160] or f"PDF 第 {page_no + 1} 页")
                    continue
                raw = doc.extract_image(xref)
                ext = (raw.get("ext") or "").lower()
                if raw.get("image") and ext in WEB_FORMATS:
                    by_xref[xref] = save(raw["image"], page_no, ext, box)
                else:  # JPEG 2000, JBIG2 and the like
                    by_xref[xref] = save(render(page_no, box), page_no, "png", box, rendered="format")
        for page in doc:
            figures = captions[page.number]
            if not figures:
                continue
            boxes = [box for kind, box in page.get_bboxlog() if kind in ("fill-path", "stroke-path", "fill-shade")]
            if len(boxes) < 8:
                continue
            tables = [b[:4] for b in page.get_text("blocks") if b[6] == 0 and TABLE_RE.match(b[4])]
            for box, count in _components(boxes, page.rect):
                width, height = box[2] - box[0], box[3] - box[1]
                if count < 8 or width < 60 or height < 40:
                    continue
                if any(_overlap(box, c) > 0.5 * width * height for c in covered[page.number]):
                    continue
                caption = _caption_for(box, figures, reach=90)
                if not caption or any(abs(box[1] - t[3]) < 14 and min(box[2], t[2]) > max(box[0], t[0]) for t in tables):
                    continue
                grown = (box[0] - 12, box[1] - 10, box[2] + 8, box[3] + 12)  # tick labels sit outside the axes
                save(render(page.number, grown), page.number, "png", box, rendered="vector")
    finally:
        doc.close()
    items.sort(key=lambda it: it["file"])
    return items, skipped


def _overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0


def render_unread(path, info, out_dir, dpi=150, limit=40):
    """把没读成的表格（和表题下面没有读到表的页）渲染成 PNG，路径写进 info；返回写了几张。"""
    todo = [(u, u["page"], u["box"]) for u in info.get("unreadTables") or []]
    pages = {}
    for item in info.get("captionsWithoutTable") or []:  # where the table starts is not known: the whole page
        if item["page"] not in pages:
            pages[item["page"]] = {"page": item["page"]}
        item["pageImage"] = item["page"]
    if not todo and not pages:
        return 0
    fitz = pdf_source._fitz()
    os.makedirs(out_dir, exist_ok=True)
    doc = pdf_source._open(path)
    written = 0
    try:
        for n, (item, page_no, box) in enumerate(todo[:limit], 1):
            page = doc[page_no - 1]
            page.set_rotation(item.get("turn", 0))  # upright, in the coordinates the table was read in
            clip = fitz.Rect(box[0] - 6, box[1] - 28, box[2] + 6, box[3] + 10) & page.rect
            file = os.path.join(out_dir, f"p{page_no:03d}_table_{n:02d}.png")
            page.get_pixmap(dpi=dpi, clip=clip).save(file)
            item["image"] = file
            written += 1
        images = {}
        for page_no in sorted(pages)[: max(0, limit - written)]:
            file = os.path.join(out_dir, f"p{page_no:03d}_page.png")
            doc[page_no - 1].get_pixmap(dpi=dpi).save(file)
            images[page_no] = file
            written += 1
    finally:
        doc.close()
    for item in info.get("captionsWithoutTable") or []:
        item.pop("pageImage", None)
        if item["page"] in images:
            item["image"] = images[item["page"]]
    return written
