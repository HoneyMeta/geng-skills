# -*- coding: utf-8 -*-
"""Near-duplicate image detection inside one paper (requires Pillow).

sha1 only finds byte-identical files. Reused panels are usually re-saved, resized, cropped
into a multi-panel figure, rotated or mirrored. This module:

1. splits every figure into panels along blank gutters (rows, then columns);
2. keeps photo-like panels only (blots, gels, micrographs, photos): line and bar charts
   share layouts and would match each other, so low-entropy panels are skipped;
3. computes a 256-bit difference hash for each panel and compares every pair of panels
   (also within the same figure) under the 8 rotations/mirrorings;
4. writes a side-by-side image for each candidate pair so the model can look at it.

Between papers (v1.12) charts are compared too, see find_same_charts.

A hash match is a lead for visual inspection, not proof of duplication.
"""

import math
import os

HASH_SIZE = 16          # 16x16 = 256-bit dHash
MAX_DISTANCE = 30       # <= ~12% differing bits
MIN_PANEL = 64          # px, smaller pieces are labels or icons
MIN_ENTROPY = 4.5       # bits; photo-like content
GUTTER_LEVEL = 235      # grey level that counts as blank
MAX_PANELS_PER_IMAGE = 48
MAX_PAIRS = 30

TRANSFORMS = ["identity", "rot90", "rot180", "rot270", "flipH", "flipV", "transpose", "transverse"]


def _transform(img, name):
    from PIL import Image

    ops = {
        "identity": None,
        "rot90": Image.Transpose.ROTATE_90,
        "rot180": Image.Transpose.ROTATE_180,
        "rot270": Image.Transpose.ROTATE_270,
        "flipH": Image.Transpose.FLIP_LEFT_RIGHT,
        "flipV": Image.Transpose.FLIP_TOP_BOTTOM,
        "transpose": Image.Transpose.TRANSPOSE,
        "transverse": Image.Transpose.TRANSVERSE,
    }
    op = ops[name]
    return img if op is None else img.transpose(op)


def dhash_bits(gray):
    from PIL import Image

    small = gray.resize((HASH_SIZE + 1, HASH_SIZE), Image.Resampling.LANCZOS)
    px = small.tobytes()
    width = HASH_SIZE + 1
    value = 0
    for row in range(HASH_SIZE):
        for col in range(HASH_SIZE):
            value = (value << 1) | (1 if px[row * width + col] > px[row * width + col + 1] else 0)
    return value


def entropy(gray):
    hist = gray.histogram()
    total = float(sum(hist)) or 1.0
    return -sum((h / total) * math.log2(h / total) for h in hist if h)


def is_colour_bar(gray):
    """The scale beside a heat map: it only changes along its length, so any two of them look alike (v1.12)."""
    from PIL import Image

    w, h = gray.size
    if max(w, h) < 3 * min(w, h):
        return False
    inner = gray.crop((w // 6, h // 6, w - w // 6, h - h // 6))  # without the frame and its ticks
    lying = inner if w > h else inner.transpose(Image.Transpose.ROTATE_90)
    small = lying.resize((16, 8), Image.Resampling.BOX).tobytes()
    columns = [small[i::16] for i in range(16)]
    steps = [b - a for a, b in zip((sum(c) / 8 for c in columns), (sum(c) / 8 for c in columns[1:]))]
    return all(max(c) - min(c) <= 8 for c in columns) and (min(steps) > -3 or max(steps) < 3)


def _segments(profile, min_len):
    """Runs of non-blank positions in a 0/1 profile, merged across tiny gaps."""
    runs, start = [], None
    for i, busy in enumerate(profile + [0]):
        if busy and start is None:
            start = i
        elif not busy and start is not None:
            if i - start >= min_len:
                runs.append((start, i))
            start = None
    return runs


def split_panels(gray):
    """Boxes (left, top, right, bottom) of panels separated by blank gutters."""
    from PIL import Image

    w, h = gray.size
    # v1.7: row/column darkness with Pillow's C resize instead of a Python loop per pixel (about 15 times faster).
    mask = gray.point(lambda v: 255 if v < GUTTER_LEVEL else 0).convert("F")
    limit = 0.02 * 255

    def profile(image, size):
        small = image.resize(size, Image.BOX)
        data = small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata()
        return [1 if value > limit else 0 for value in data]

    boxes = []
    for top, bottom in _segments(profile(mask, (1, h)), MIN_PANEL):
        for left, right in _segments(profile(mask.crop((0, top, w, bottom)), (w, 1)), MIN_PANEL):
            boxes.append((left, top, right, bottom))
    return boxes[:MAX_PANELS_PER_IMAGE]


def collect_panels(image_paths):
    """[(file, box, gray_panel)] for photo-like panels, plus the whole image when it is photo-like."""
    from PIL import Image

    panels = []
    for path in image_paths:
        try:
            with Image.open(path) as im:
                im.load()
                gray = im.convert("L")
        except Exception:
            continue
        w, h = gray.size
        if w < MIN_PANEL or h < MIN_PANEL:
            continue
        boxes = split_panels(gray)
        if (0, 0, w, h) not in boxes and len(boxes) != 1:
            boxes = [(0, 0, w, h)] + boxes
        for box in boxes:
            crop = gray.crop(box)
            if entropy(crop) < MIN_ENTROPY or is_colour_bar(crop):
                continue
            panels.append((path, box, crop))
    return panels


def _contains(outer, inner):
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def find_near_duplicates(image_paths, out_dir=None, max_distance=MAX_DISTANCE, groups=None, prefix="_near_dup_", skip_same=None):
    """Candidate pairs of near-identical panels, best matches first.

    groups (path -> paper) compares only panels of different papers; skip_same (path -> sha1) leaves out pairs of identical
    files, which the caller has already reported."""
    panels = collect_panels(image_paths)
    hashes = []
    for path, box, crop in panels:
        hashes.append({name: dhash_bits(_transform(crop, name)) for name in TRANSFORMS})
    pairs = []
    for i in range(len(panels)):
        for j in range(i + 1, len(panels)):
            a_path, a_box, _ = panels[i]
            b_path, b_box, _ = panels[j]
            if a_path == b_path and (_contains(a_box, b_box) or _contains(b_box, a_box)):
                continue  # a panel and the figure that contains it
            if groups and groups[a_path] == groups[b_path]:
                continue
            if skip_same and skip_same.get(a_path) and skip_same[a_path] == skip_same.get(b_path):
                continue
            base = hashes[i]["identity"]
            best = min(((bin(base ^ hashes[j][name]).count("1"), name) for name in TRANSFORMS))
            if best[0] <= max_distance:
                pairs.append({
                    "a": {"file": os.path.basename(a_path), "box": list(a_box), **({"group": groups[a_path]} if groups else {})},
                    "b": {"file": os.path.basename(b_path), "box": list(b_box), **({"group": groups[b_path]} if groups else {})},
                    "hammingDistance": best[0],
                    "transform": best[1],
                    "sameFigure": a_path == b_path,
                    "_i": i, "_j": j,
                })
    pairs.sort(key=lambda p: p["hammingDistance"])
    # one report per panel pair region: drop pairs whose panels were already matched
    kept, used = [], set()
    for pair in pairs:
        key = (pair["_i"], pair["_j"])
        if pair["_i"] in used and pair["_j"] in used:
            continue
        used.update(key)
        kept.append(pair)
        if len(kept) >= MAX_PAIRS:
            break
    if out_dir:
        for index, pair in enumerate(kept, 1):
            pair["preview"] = _write_pair_preview(panels[pair["_i"]][2], panels[pair["_j"]][2], pair["transform"], out_dir, index, prefix=prefix)
    for pair in kept:
        pair.pop("_i", None)
        pair.pop("_j", None)
    return kept


# ---------------------------------------------------------------------------
# charts of different papers (v1.12)
# ---------------------------------------------------------------------------

CHART_GRID = 192        # charts are compared on a 192x192 grid after the white margin is cut off
CHART_SHIFT = 2         # grid cells a line may move when a chart is saved again
CHART_MOVED = 0.01      # share of the drawing that may lie elsewhere
CHART_SHADE = 18        # largest difference in grey level (of 255) of one spot from everything around the same place
CHART_TINTED = 0.07     # share of the picture whose grey level may change a little (by 5 or more): a heat map with other values
CHART_MIN_SIDE = 100    # px


def _on_white(im):
    from PIL import Image

    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        im = im.convert("RGBA")
        page = Image.new("RGBA", im.size, "white")
        page.alpha_composite(im)
        im = page
    return im.convert("L")


def chart_print(gray):
    """What find_same_charts compares, or None for pictures without a readable drawing (photos, dark or empty pictures)."""
    from PIL import Image, ImageChops, ImageFilter

    box = gray.point(lambda v: 255 if v < GUTTER_LEVEL else 0).getbbox()
    if not box or min(box[2] - box[0], box[3] - box[1]) < CHART_MIN_SIDE or entropy(gray) >= MIN_ENTROPY + 1:
        return None
    ink = ImageChops.invert(gray.crop(box))
    grid = ink.resize((CHART_GRID, CHART_GRID), Image.Resampling.LANCZOS if ink.width > CHART_GRID else Image.Resampling.BICUBIC)
    limit = grid.getextrema()[1] * 0.25
    marks = grid.point(lambda v: 255 if v > limit else 0)
    count = marks.histogram()[255]
    if not 0.005 <= count / CHART_GRID ** 2 <= 0.7:
        return None
    shade = ink.resize((64, 64), Image.Resampling.BOX).filter(ImageFilter.BoxBlur(1))
    return {"marks": marks, "near": marks.filter(ImageFilter.MaxFilter(2 * CHART_SHIFT + 1)), "count": count, "ratio": ink.width / ink.height,
            "shade": shade, "low": shade.filter(ImageFilter.MinFilter(3)), "high": shade.filter(ImageFilter.MaxFilter(3))}


def chart_distance(a, b):
    """(share of the drawing that lies elsewhere, largest grey level difference, share of the picture with another grey level)
    of two prints, None when the shapes differ."""
    from PIL import ImageChops

    if abs(math.log(a["ratio"] / b["ratio"])) > 0.05:
        return None
    moved = max(ImageChops.subtract(x["marks"], y["near"]).histogram()[255] / x["count"] for x, y in ((a, b), (b, a)))
    change = None
    for x, y in ((a, b), (b, a)):
        for part in (ImageChops.subtract(x["shade"], y["high"]), ImageChops.subtract(y["low"], x["shade"])):
            change = part if change is None else ImageChops.lighter(change, part)
    return moved, change.getextrema()[1], sum(change.histogram()[5:]) / 64 ** 2


def find_same_charts(image_paths, groups, out_dir=None, prefix="_chart_", skip_same=None):
    """Charts and drawings that two papers share although the file was saved again (other size, stronger compression, wider margin).

    Charts of one layout look alike to a perceptual hash, so the drawing itself is compared: every line has to be in the same
    place. Turned or cropped charts are not found. Returns pairs in the form of find_near_duplicates."""
    from PIL import Image

    prints = []
    for path in image_paths:
        try:
            with Image.open(path) as im:
                im.load()
                gray = _on_white(im)
        except Exception:
            continue
        mark = chart_print(gray)
        if mark:
            prints.append((path, gray, mark))
    pairs = []
    for i, (a_path, a_gray, a) in enumerate(prints):
        for b_path, b_gray, b in prints[i + 1:]:
            if groups[a_path] == groups[b_path] or (skip_same and skip_same.get(a_path) and skip_same[a_path] == skip_same.get(b_path)):
                continue
            distance = chart_distance(a, b)
            if distance is None or distance[0] > CHART_MOVED or distance[1] > CHART_SHADE or distance[2] > CHART_TINTED:
                continue
            pairs.append((distance[0], a_path, a_gray, b_path, b_gray))
    pairs.sort(key=lambda p: p[0])
    found = []
    for index, (moved, a_path, a_gray, b_path, b_gray) in enumerate(pairs[:MAX_PAIRS], 1):
        pair = {"a": {"file": os.path.basename(a_path), "box": [0, 0, *a_gray.size], "group": groups[a_path]},
                "b": {"file": os.path.basename(b_path), "box": [0, 0, *b_gray.size], "group": groups[b_path]}, "moved": round(moved, 4), "transform": "identity"}
        if out_dir:
            pair["preview"] = _write_pair_preview(a_gray, b_gray, "identity", out_dir, index, prefix=prefix)
        found.append(pair)
    return found


def _write_pair_preview(a, b, transform, out_dir, index, height=320, prefix="_near_dup_"):
    from PIL import Image

    b_aligned = _transform(b, transform) if transform != "identity" else b
    # the hash compared A with transform(B); show B undone so both look alike
    tiles = []
    for img in (a, b_aligned):
        scale = height / img.size[1]
        tiles.append(img.resize((max(1, int(img.size[0] * scale)), height)))
    sheet = Image.new("L", (tiles[0].size[0] + tiles[1].size[0] + 16, height), 255)
    sheet.paste(tiles[0], (0, 0))
    sheet.paste(tiles[1], (tiles[0].size[0] + 16, 0))
    name = f"{prefix}{index:02d}.png"
    sheet.save(os.path.join(out_dir, name))
    return name
