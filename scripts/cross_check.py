# -*- coding: utf-8 -*-
"""Several papers of one author or group, compared with each other (v1.12).

One paper can look perfectly fine while its Table 2 is the Table 4 of an earlier paper under another label, or its
"model group" photo has already been the "treatment group" somewhere else. This module looks for exactly that:

1. runs of table numbers that appear digit for digit in two papers, whatever the row / column they stand in;
2. whether the labels next to them agree. Same numbers under the same labels are usually the same experiment told twice
   (fine when both papers say so); same numbers under different labels need an explanation;
3. pictures that appear in two papers, also resized, cropped into a figure, rotated or mirrored (needs Pillow).

It finds candidates. Whether a repetition is legitimate (a thesis chapter and its paper, one cohort reported twice, a cited
baseline) is for the reader to judge.
"""

import os
import re
from collections import Counter, defaultdict

MIN_RUN = 4        # consecutive equal values; a whole row / column of 3 counts as well
MIN_INFO = 8       # significant digits beyond the first of each distinct value: 85.2 / 86.1 / 87.3 / 88.4 carry 8
MAX_EXAMPLES = 6   # runs listed per pair of tables
MIN_PICTURE = 100  # px; identical smaller files are logos and icons
SAME_TEXT_SHARE = 0.5   # so many identical sentences: two versions of one manuscript, or a thesis and its paper
SAME_TEXT_MIN = 10

METRIC_RE = re.compile(r"acc|top-?\s?[15]|\bf1|precision|recall|\bauc|\bmap\b|bleu|rouge|\beer\b|error|psnr|ssim|\biou|\brmse|\bmae|score|"
                       r"准确率|精确率|精度|召回率|正确率|错误率|得分", re.I)
GENERIC_LABEL_RE = re.compile(r"^(?:mean|value|values|result|results|avg|average|均值|平均值|数值|结果|值|x̄?±s|mean±sd|均值±标准差|%|n)$", re.I)
CITE_RE = re.compile(r"[\[［]\s*\d[\d\s,，、\-–]*[\]］]|\\cite|et al|\(\s*(?:19|20)\d\d\s*\)|[（(][^()（）]*(?:19|20)\d\d[a-z]?[)）]")
STATISTIC_RE = re.compile(r"^(?:[tfzuh]|χ\s?[2²]|x2|[tz]\s?/\s?χ\s?[2²]|χ\s?[2²]\s?/\s?[tz]|统计量?|检验)\s*(?:值|量|values?|statistics?)?$", re.I)
CJK_RE = re.compile(r"[一-鿿]")
LATIN_WORD_RE = re.compile(r"[A-Za-z]{3,}")


# ---------------------------------------------------------------------------
# labels
# ---------------------------------------------------------------------------

def _bare(label):
    label = CITE_RE.sub(" ", label or "")
    label = re.sub(r"[（(]\s*[nN]\s*[=＝][^()（）]*[)）]|[nN]\s*[=＝]\s*\d+", " ", label)
    return label.strip()


def compare_labels(a, b, same_entity):
    """True / False, or None when it cannot be told (a label is missing, says nothing, or the two are in different languages)."""
    a, b = _bare(a), _bare(b)
    if not a or not b or GENERIC_LABEL_RE.match(re.sub(r"\s+", "", a)) or GENERIC_LABEL_RE.match(re.sub(r"\s+", "", b)):
        return None
    if same_entity(a, b) or (STATISTIC_RE.match(a) and STATISTIC_RE.match(b)):
        return True
    na, nb = (re.sub(r"[^0-9a-z一-鿿αβγδκμ+]+", "", x.lower()) for x in (a, b))
    if na == nb:
        return True
    short, long_ = sorted((na, nb), key=len)
    if len(short) >= (2 if CJK_RE.search(short) else 4) and short in long_ and not re.search(r"\d", long_.replace(short, "", 1)):
        return True
    cjk = [bool(CJK_RE.search(x)) for x in (a, b)]
    if cjk[0] != cjk[1] and LATIN_WORD_RE.search(b if cjk[0] else a):
        return None  # 对照组 / Control: a Chinese thesis and an English paper
    return False


def _relation(run, same_entity, ours_re):
    """How the labels of a repeated run compare: same / different / renamed / unknown."""
    main = compare_labels(run["mainA"], run["mainB"], same_entity)
    items = [compare_labels(x, y, same_entity) for x, y in zip(run["itemsA"], run["itemsB"])]
    yes, no = items.count(True), items.count(False)
    share = yes / (yes + no) if yes + no else None
    pairs = [(run["mainA"], run["mainB"])] + list(zip(run["itemsA"], run["itemsB"]))
    if any(a and b and bool(ours_re.search(a)) != bool(ours_re.search(b)) for a, b in pairs):
        return "renamed"  # "Ours" in the first paper, a method name in the next one
    if main is False:
        if share is not None and share >= 0.5 and (METRIC_RE.search(run["mainA"]) or METRIC_RE.search(run["mainB"])):
            return "unknown"  # "Top-1" and "Accuracy" over the same methods
        return "different"
    if share is None:
        return "same" if main else "unknown"
    return "same" if share >= 0.5 else "different"


# ---------------------------------------------------------------------------
# numbers
# ---------------------------------------------------------------------------

def build_series(tables_series, is_trivial):
    """Every column, SD column and row of a paper as {table, kind, index, values, cells, main, items}."""
    out = []
    for ti, ts in enumerate(tables_series):
        headers, labels = ts.get("columnHeaders") or [], ts.get("rowLabels") or []
        percent = ts.get("percentBracketColumns") or set()

        def header(ci):
            return headers[ci] if ci < len(headers) else ""

        def label(ri):
            return labels[ri] if ri < len(labels) else ""

        first = next((ci for ci, col in enumerate(ts["columns"]) if col), None)
        for ci, col in enumerate(ts["columns"]):
            if len(col) < 3 or is_trivial(col):
                continue
            rows = ts["columnRows"][ci]
            out.append({"table": ti, "kind": "col", "index": ci + 1, "values": [c for _v, c in col], "cells": [(ri, ci) for ri in rows],
                        "main": header(ci), "items": [label(ri) for ri in rows], "setting": ci == 0 and ci == first})
            sds = ts["sdColumns"].get(ci) or []
            if len(sds) >= 3 and len(sds) == len(col) and ci not in percent:
                out.append({"table": ti, "kind": "sd", "index": ci + 1, "values": [c for _v, c in sds], "cells": [(ri, ci, "sd") for ri in rows],
                            "main": header(ci), "items": [label(ri) for ri in rows], "setting": False})
        for ri, row in enumerate(ts["rows"]):
            if len(row) < 2 or is_trivial(row):
                continue
            cols = ts["rowColumns"][ri]
            values, cells, items = [], [], []
            key = list(ts["rowKeys"][ri])
            for (_v, cleaned), ci in zip(row, cols):
                values.append(cleaned)
                cells.append((ri, ci))
                items.append(header(ci))
                key.pop(0)
                if key and key[0].startswith("±"):
                    sd = key.pop(0)[1:]
                    if ci not in percent:  # "24 (51.1%)": the percentage follows from the count
                        values.append(sd)
                        cells.append((ri, ci, "sd"))
                        items.append(header(ci))
            if len(values) >= 3:
                out.append({"table": ti, "kind": "row", "index": ri + 1, "values": values, "cells": cells, "main": label(ri), "items": items, "setting": False})
    return out


def _is_progression(values):
    """12.5, 25, 50, 100 or 298, 308, 318, 328: settings, not measurements."""
    try:
        v = [float(x.replace(",", "")) for x in values]
    except ValueError:
        return False
    steps = [b - a for a, b in zip(v, v[1:])]
    if all(abs(s - steps[0]) <= 1e-9 * max(1.0, abs(steps[0])) for s in steps):
        return True
    if any(x == 0 for x in v):
        return False
    ratios = [b / a for a, b in zip(v, v[1:])]
    if abs(ratios[0] - 1) < 0.1:  # 91.24, 90.17, 89.68: close to each other, not a doubling series
        return False
    return all(abs(r - ratios[0]) <= 0.02 * abs(ratios[0]) for r in ratios)


def matching_runs(series_a, series_b, information):
    """Maximal runs of equal values between two papers."""
    index = defaultdict(list)
    for si, s in enumerate(series_b):
        for i in range(len(s["values"]) - 2):
            window = tuple(s["values"][i:i + 3])
            if len(set(window)) > 1:
                index[window].append((si, i))
    runs, skipped = [], 0
    for a in series_a:
        va = a["values"]
        for i in range(len(va) - 2):
            for si, j in index.get(tuple(va[i:i + 3]), ()):
                b = series_b[si]
                vb = b["values"]
                if i and j and va[i - 1] == vb[j - 1] and len(set(va[i - 1:i + 2])) > 1:
                    continue  # not where the run starts
                n = 3
                while i + n < len(va) and j + n < len(vb) and va[i + n] == vb[j + n]:
                    n += 1
                if n < MIN_RUN and not n == len(va) == len(vb):
                    continue
                values = va[i:i + n]
                info = information(values)
                if len(set(values)) < 3 or info < MIN_INFO or _is_progression(values) or (a["setting"] and b["setting"]):
                    skipped += 1
                    continue
                runs.append({"tableA": a["table"], "tableB": b["table"], "kindA": a["kind"], "kindB": b["kind"], "indexA": a["index"], "indexB": b["index"],
                             "values": values, "info": info, "cellsA": a["cells"][i:i + n], "cellsB": b["cells"][j:j + n], "mainA": a["main"],
                             "mainB": b["main"], "itemsA": a["items"][i:i + n], "itemsB": b["items"][j:j + n]})
    return runs, skipped


KIND_NAME = {"row": "行", "col": "列", "sd": "列（标准差）"}


def _place(kind, index):
    return f"第 {index} {KIND_NAME[kind][0]}" + ("（标准差）" if kind == "sd" else "")


def _numeric_cells(ts):
    return sum(len(col) for col in ts["columns"]) + sum(len(col) for ci, col in ts["sdColumns"].items() if ci not in (ts.get("percentBracketColumns") or ()))


def _has_ours(ts, ours_re):
    return any(ours_re.search(x or "") for x in ts.get("rowLabels") or [])


EXPLAIN = {
    "different": "同一串数在两篇里挂着不同的名目（行名或表头对不上）。不同的样本、分组或指标不会逐位相同，请回到原始记录核对是哪一篇填错或误用了数据。",
    "renamed": "一篇里是“本文方法”，另一篇里换了名字，数值相同。如果后一篇把自己以前的方法当作对比，属正常，应引用前一篇。",
    "unknown": "两篇里有相同的一串数，但表头或行名没法自动比对（语言不同、叫法不同或没有表头）。请对照两张表看是不是同一项内容。",
    "same": "同一项内容在两篇里数值相同，像是同一批样本或同一次实验。两篇都写明来源并互相引用时属正常；没有写明，会被看作重复发表或把一次实验当成两次。",
    "baseline": "两篇的对比表里有相同的基线数值（同一方法、同一数据），通常是引用或沿用同一次测试，列出备查。",
    "count": "相同的是样本数、数据集规模这类整数，名目也一致，通常是同一批样本或同一个数据集，列出备查。",
    "version": "两份文件的正文大量相同（同一篇的两个版本，或小论文收进了学位论文），表格相同是预期的，列出备查。",
}


def compare_tables(a, b, helpers, same_manuscript, cites):
    """One finding per pair of tables that share numbers."""
    runs, skipped = matching_runs(a["series"], b["series"], helpers["information"])
    by_tables = defaultdict(list)
    for run in runs:
        by_tables[(run["tableA"], run["tableB"])].append(run)
    findings = []
    for (ta, tb), group in sorted(by_tables.items()):
        group.sort(key=lambda r: (-r["info"], -len(r["values"])))
        seen_a, seen_b, kept = set(), set(), []
        for run in group:
            ca, cb = set(run["cellsA"]), set(run["cellsB"])
            if not (ca - seen_a and cb - seen_b):
                continue  # the same cells read once along the rows and once down the columns
            run["relation"] = _relation(run, helpers["same_entity"], helpers["ours"])
            run["fresh"] = len(ca - seen_a)
            seen_a |= ca
            seen_b |= cb
            kept.append(run)
        weight = Counter()
        for run in kept:
            weight[run["relation"]] += run["fresh"]
        total = sum(weight.values())
        relation = "different" if weight["different"] * 2 >= total else max((r for r in weight if r != "different"), key=lambda r: (weight[r], r))
        mixed = relation != "different" and weight["different"] > 0
        ts_a, ts_b = a["tables"][ta], b["tables"][tb]
        share = [round(len(seen_a) / max(1, _numeric_cells(ts_a)), 2), round(len(seen_b) / max(1, _numeric_cells(ts_b)), 2)]
        values = [v for run in kept for v in run["values"]]
        labels = [x for run in kept for x in [run["mainA"], run["mainB"]] + run["itemsA"] + run["itemsB"]]
        comparison = (_has_ours(ts_a, helpers["ours"]) and _has_ours(ts_b, helpers["ours"])
                      and not any(helpers["ours"].search(x or "") for x in labels)) or any(CITE_RE.search(x or "") for x in labels)
        reason = relation
        if relation == "different" or mixed:
            counts = all("." not in v for v in values) and all(helpers["count_header"].search(run[m] or "") for run in kept for m in ("mainA", "mainB"))
            severity = "info" if counts else "high" if relation == "different" else "medium"
            reason = "count" if counts else "different" if relation == "different" else relation
        elif same_manuscript:
            severity, reason = "info", "version"
        elif relation == "same" and all("." not in v for v in values):
            severity, reason = "info", "count"
        elif relation == "same" and comparison:
            severity, reason = "info", "baseline"
        elif relation == "same":
            severity = "medium" if max(share) >= 0.5 else "low"
        else:
            severity = "medium"
        if severity == "medium" and cites and not mixed:
            severity = "low"
        examples = [{"placeA": _place(r["kindA"], r["indexA"]), "labelA": r["mainA"], "placeB": _place(r["kindB"], r["indexB"]), "labelB": r["mainB"],
                     "itemsA": r["itemsA"], "itemsB": r["itemsB"], "values": r["values"], "relation": r["relation"]}
                    for r in sorted(kept, key=lambda r: (r["relation"] != "different", -r["info"]))[:MAX_EXAMPLES]]
        findings.append({
            "type": "cross_table_overlap", "severity": severity, "papers": [a["number"], b["number"]],
            "location": f"{a['tag']} {a['table_name'](ta)} ↔ {b['tag']} {b['table_name'](tb)}",
            "stat": {"tableA": ta + 1, "tableB": tb + 1, "sharedValues": len(seen_a), "shareA": share[0], "shareB": share[1], "relation": reason,
                     "runs": len(kept), "examples": examples, **({"citesEachOther": True} if cites else {})},
            "explanation": EXPLAIN[reason] + ("其中有几处名目对不上，请先看这几处。" if mixed and reason != "different" else "")})
    return findings, skipped


# ---------------------------------------------------------------------------
# text: does one paper cite the other, is it the same manuscript
# ---------------------------------------------------------------------------

def _flat(text):
    return re.sub(r"[^0-9a-z一-鿿]+", "", (text or "").lower())


def title_candidates(full_text, latex=""):
    """Lines that may be the title. Author lists and headings do not turn up in somebody's reference list, so no need to pick."""
    m = re.search(r"\\title\s*(?:\[[^\]]*\])?\s*\{((?:[^{}]|\{[^{}]*\})*)\}", latex or "")
    if m:
        lines = [re.sub(r"\\[a-zA-Z]+\*?|[{}~]", " ", m.group(1))]
    else:
        lines = [x.strip() for x in (full_text or "").split("\n") if x.strip()][:25]
        lines += [f"{x} {y}" for x, y in zip(lines, lines[1:])]  # a title broken over two lines
    out = []
    for line in lines:
        flat = _flat(line)
        if (len(flat) >= 10 if CJK_RE.search(flat) else len(flat) >= 25) and len(flat) <= 300:
            out.append(flat)
    return out


def cites(titles, references):
    """Does a reference list contain one of these titles?"""
    refs = [_flat(r) for r in references]
    return any(t in r for t in titles for r in refs)


def sentences(body):
    out = {}
    for s in re.split(r"[。！？!?；;\n]|\.\s", body or ""):
        flat = _flat(s)
        if len(flat) >= (16 if CJK_RE.search(flat) else 45) and not flat.isdigit():
            out.setdefault(flat, re.sub(r"\s+", " ", s).strip())
    return out


def compare_text(a, b):
    sa, sb = a["sentences"], b["sentences"]
    shared = [k for k in sa if k in sb]
    smaller = min(len(sa), len(sb))
    share = round(len(shared) / smaller, 2) if smaller else 0
    return {"sharedSentences": len(shared), "sharedSentenceShare": share, "sharedSentenceExamples": [sa[k][:160] for k in shared[:5]],
            "sameManuscript": len(shared) >= SAME_TEXT_MIN and share >= SAME_TEXT_SHARE}


# ---------------------------------------------------------------------------
# pictures
# ---------------------------------------------------------------------------

def compare_images(papers, out_dir):
    """Pictures that appear in two papers. papers: [{number, tag, images: [manifest item], image_dir}]."""
    findings = []
    by_hash = defaultdict(list)
    paths, group_of, sha_of, title_of = [], {}, {}, {}
    for p in papers:
        for it in p.get("images") or []:
            name = it.get("file")
            if not name or min(it.get("width") or MIN_PICTURE, it.get("height") or MIN_PICTURE) < MIN_PICTURE:
                continue
            if it.get("sha1"):
                by_hash[it["sha1"]].append((p, it))
            shown = it.get("preview") or name
            if os.path.splitext(shown)[1].lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"):
                path = os.path.join(p["image_dir"], shown)
                paths.append(path)
                group_of[path] = p["number"]
                sha_of[path] = it.get("sha1")
                title_of[p["number"], shown] = it.get("refContext", "")
    by_number = {p["number"]: p for p in papers}
    for sha1, uses in sorted(by_hash.items(), key=lambda x: (x[1][0][0]["number"], x[1][0][1]["file"])):
        seen = {}
        for p, it in uses:
            seen.setdefault(p["number"], (p, it))
        if len(seen) < 2:
            continue
        used = [seen[k] for k in sorted(seen)]
        findings.append({
            "type": "cross_image_reuse", "severity": "medium", "papers": [p["number"] for p, _ in used],
            "location": " ↔ ".join(f"{p['tag']} {it['file']}" for p, it in used),
            "stat": {"match": "identical", "files": [{"paper": p["number"], "file": it["file"], "context": it.get("refContext", "")} for p, it in used]},
            "explanation": "同一个图片文件出现在两篇论文里。示意图、装置图沿用并注明出处属正常；实验结果图要确认两处写的是不是同一个样本。"})
    note = None
    try:
        import image_similarity
        pairs = image_similarity.find_near_duplicates(paths, out_dir=out_dir, groups=group_of, prefix="_cross_", skip_same=sha_of)
        known = {frozenset((p[k]["group"], p[k]["file"]) for k in "ab") for p in pairs}
        pairs += [p for p in image_similarity.find_same_charts(paths, group_of, out_dir=out_dir, prefix="_cross_chart_", skip_same=sha_of)
                  if frozenset((p[k]["group"], p[k]["file"]) for k in "ab") not in known]
    except ImportError:
        pairs, note = [], "没有安装 Pillow，只比了完全相同的图片文件"
    for pair in pairs:
        a, b = sorted((pair["a"], pair["b"]), key=lambda x: x["group"])
        turned = pair["transform"] != "identity"
        findings.append({
            "type": "cross_image_reuse", "severity": "high" if turned else "medium", "papers": [a["group"], b["group"]],
            "location": f"{by_number[a['group']]['tag']} {a['file']} ↔ {by_number[b['group']]['tag']} {b['file']}",
            "stat": {"match": "chart" if "moved" in pair else "similar", **{k: pair[k] for k in ("hammingDistance", "moved") if k in pair},
                     "transform": pair["transform"], "preview": pair.get("preview"),
                     "files": [{"paper": x["group"], "file": x["file"], "box": x["box"], "context": title_of.get((x["group"], x["file"]), "")} for x in (a, b)]},
            "explanation": ("两篇论文里有一张图表（或示意图）画的内容相同，只是文件重新保存过。流程图、装置图沿用并注明出处属正常；数据图请确认两处写的是不是同一批数据。" if "moved" in pair else
                            "两篇论文里有一块图旋转或镜像之后几乎相同。正常的沿用不需要翻转，请看对照图并找出原始图片。" if turned else
                            "两篇论文里有一块图几乎相同（可能经过缩放、裁剪或重新保存）。请看对照图：是同一张照片时，确认两处写的是不是同一个样本。")})
    return findings, note


# ---------------------------------------------------------------------------
# all papers
# ---------------------------------------------------------------------------

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}


def compare_papers(papers, helpers, image_out=None):
    """papers: [{number, tag, tables, table_name, series, titles, references, sentences, images?, image_dir?}] -> (findings, pairs, stats)."""
    findings, pairs, skipped = [], [], 0
    for i, a in enumerate(papers):
        for b in papers[i + 1:]:
            info = {"papers": [a["number"], b["number"]], "cites": [cites(b["titles"], a["references"]), cites(a["titles"], b["references"])]}
            info.update(compare_text(a, b))
            found, low = compare_tables(a, b, helpers, info["sameManuscript"], any(info["cites"]))
            skipped += low
            findings += found
            pairs.append(info)
    note = None
    if image_out:
        found, note = compare_images(papers, image_out)
        same = {tuple(p["papers"]) for p in pairs if p["sameManuscript"]}
        for f in found:
            if tuple(f["papers"][:2]) in same and f["severity"] == "medium":
                f["severity"], f["explanation"] = "info", "两份文件的正文大量相同（同一篇的两个版本，或小论文收进了学位论文），图片相同是预期的，列出备查。"
        findings += found
    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["papers"], f["type"]))
    for n, f in enumerate(findings, 1):
        f["id"] = f"cross-{n:04d}"
    for p in pairs:
        mine = [f for f in findings if set(p["papers"]) <= set(f["papers"])]
        p["tableSignals"] = sum(f["type"] == "cross_table_overlap" for f in mine)
        p["imageSignals"] = sum(f["type"] == "cross_image_reuse" for f in mine)
    return findings, pairs, {"skippedLowInformation": skipped, **({"imageNote": note} if note else {})}
