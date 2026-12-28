# -*- coding: utf-8 -*-
"""Figure/table numbering and cross-references (offline, zero dependencies).

These are manuscript-hygiene problems, not integrity signals: they are capped at medium and the
report lists them in their own section. They still matter before submission, because a dangling
"如图3所示" or Word's "错误!未找到引用源" is the first thing a reviewer notices.

DOCX / text:  figure_table_ref_missing, caption_number_duplicate, caption_number_gap,
              caption_never_referenced, duplicate_caption_text, broken_field_reference
LaTeX:        undefined_label_reference, duplicate_label, float_label_unreferenced
"""

import re

KIND = {"图": "图", "figure": "图", "fig": "图", "figs": "图", "figures": "图",
        "表": "表", "table": "表", "tables": "表", "tab": "表"}
CAPTION_RE = re.compile(r"^\s*(图|表|Figure|FIGURE|Fig\.?|FIG\.?|Table|TABLE|Tab\.)\s*(\d+(?:[.\-–]\d+)?)([a-z])?(?=\s|[.:：、．]|$)(.*)$")
# "Figure 3: …" with the notes in the same paragraph is often longer than a sentence about Figure 3
LONG_CAPTION_RE = re.compile(r"^\s*(?:Figure|FIGURE|Fig\.?|FIG\.?|Table|TABLE|Tab\.)\s*\d+(?:[.\-–]\d+)?[a-z]?\s?(?:[:：|]|\.\s|(?<=\s)[A-Z][A-Za-z\-]+\s)")
CONTINUED_RE = re.compile(r"^\s*续\s*表|\(\s*continued\s*\)|\(\s*cont(?:'d|\.)\s*\)|续$", re.I)
REF_ZH_RE = re.compile(r"(图|表)\s*(\d+(?:[.\-–]\d+)?)(?:\s*[(（]?[a-z][)）]?)?(?:\s*([-–—~～至到])\s*(?:图|表)?\s*(\d+(?:[.\-–]\d+)?))?")
REF_EN_RE = re.compile(r"\b(Figs?\.?|Figures?|Tables?|Tab\.)\s*(\d+(?:\.\d+)?)(?:[a-z])?(?:\s*([-–—]|to|and|&|,)\s*(\d+(?:\.\d+)?)(?:[a-z])?)?", re.I)
RANGE_SEP_RE = re.compile(r"^(?:[-–—~～至到]|to)$", re.I)
CITATION_MARK_RE = re.compile(r"[\[［]\s*\d{1,4}(?:\s*[-–—~,，、]\s*\d{1,4})*\s*[\]］]|\\cite|文献|et\s+al\.|\(\s*[A-Z][a-z]+[^)]{0,40}\d{4}\s*\)")
BROKEN_FIELD_RE = re.compile(r"错误\s*[!！]\s*(?:未找到引用源|书签未定义|文档中没有指定样式的文字)|Error!\s*(?:Reference source not found|Bookmark not defined|No text of specified style)", re.I)
# "Supplementary Table 3" / 附表 3 number their own series, not the paper's Table 3
SUPPLEMENT_PREFIX_RE = re.compile(r"(?:supplement(?:ary|al)?|suppl\.?|appendix|additional|extended\s+data|online|附|补充|附录)\s*$", re.I)


def _norm_number(num):
    return re.sub(r"[\-–]", ".", num)


def _number_key(num):
    return tuple(int(x) for x in _norm_number(num).split("."))


def _kind(word):
    return KIND.get(word.lower().rstrip("."), KIND.get(word, None))


def _expand_ref(a, b, sep=""):
    """'2' '4' -> 2,3,4 for a range (图2—图4, Figs. 2–4); 'and' / ',' list both. Chapter numbers only within one chapter."""
    if not b:
        return [a]
    if not RANGE_SEP_RE.match(sep or ""):
        return [a, b]
    ka, kb = _number_key(a), _number_key(b)
    if len(ka) == 1 and len(kb) == 1 and 0 < kb[0] - ka[0] <= 20:
        return [str(n) for n in range(ka[0], kb[0] + 1)]
    if len(ka) == 2 and len(kb) == 2 and ka[0] == kb[0] and 0 < kb[1] - ka[1] <= 20:
        return ["%d.%d" % (ka[0], n) for n in range(ka[1], kb[1] + 1)]
    return [a, b]


def _captions(lines):
    caps = []
    for i, line in enumerate(lines):
        if len(line) > (3000 if LONG_CAPTION_RE.match(line) else 220) or CONTINUED_RE.search(line[:12]) or CONTINUED_RE.search(line):
            continue
        m = CAPTION_RE.match(line)
        if not m:
            continue
        raw_rest = m.group(4)
        rest = raw_rest.strip()
        # "图3所示…" / "图3中可见…" / "Table 2 shows …" are sentences, not captions ("图2.2 中间结果" is a caption)
        if (re.match(r"^(?:所示|显示|表明|可见|给出|列出)", rest) or re.match(r"^(?:中|为|是|的|和|与|及|、)", raw_rest)
                or m.group(1) not in ("图", "表") and re.match(r"^\s+[a-z]{2,}\b", raw_rest)  # "Fig. 3b is the ratio of …"
                or re.match(r"^(?:shows?|lists?|presents?|gives?|summari[sz]es|reports?|and|in|of)\b", rest, re.I)):
            continue
        if len(line) > 80 and re.search(r"[。；]", rest[:-1]):
            continue
        caps.append({"line": i, "kind": _kind(m.group(1)), "number": _norm_number(m.group(2)), "title": re.sub(r"^[.:：、．\s]+", "", rest),
                     "lang": "zh" if m.group(1) in ("图", "表") else "en", "text": line[:160]})
    # a Chinese caption directly followed by its English twin (or the reverse) counts once
    merged = []
    for cap in caps:
        prev = merged[-1] if merged else None
        if prev and prev["kind"] == cap["kind"] and prev["number"] == cap["number"] and prev["lang"] != cap["lang"] and cap["line"] - prev["line"] <= 2:
            continue
        merged.append(cap)
    return merged


def _references(lines, caption_lines):
    refs = []
    for i, line in enumerate(lines):
        if i in caption_lines:
            continue
        for sentence in re.split(r"(?<=[。！？；;])|(?<=\.)\s+(?=[A-Z])", line):
            cited_elsewhere = bool(CITATION_MARK_RE.search(sentence))
            for m in REF_ZH_RE.finditer(sentence):
                if SUPPLEMENT_PREFIX_RE.search(sentence[max(0, m.start() - 20):m.start()]):
                    continue
                for num in _expand_ref(_norm_number(m.group(2)), _norm_number(m.group(4)) if m.group(4) else None, m.group(3)):
                    refs.append({"kind": m.group(1), "number": num, "sentence": sentence.strip()[:160], "elsewhere": cited_elsewhere})
            for m in REF_EN_RE.finditer(sentence):
                kind = _kind(m.group(1))
                if SUPPLEMENT_PREFIX_RE.search(sentence[max(0, m.start() - 20):m.start()]):
                    continue
                second = m.group(4)
                after = sentence[m.end():m.end() + 14]
                if second and (re.match(r"\s*[%％]|\.\d", after) or ("." in second) != ("." in m.group(2))
                               or m.group(3) == "," and re.match(r"\s*(?:(?:of|patients|participants|cases)\b|例)", after)):
                    second = None  # "Table 1, 76.7% of participants": a number of the sentence, not a second table
                if kind:
                    for num in _expand_ref(m.group(2), second, m.group(3)):
                        refs.append({"kind": kind, "number": num, "sentence": sentence.strip()[:160], "elsewhere": cited_elsewhere})
    return refs


def check_text_numbering(text, source_label):
    lines = [line.strip() for line in (text or "").split("\n")]
    findings = []
    broken = [line[:160] for line in lines if BROKEN_FIELD_RE.search(line)]
    if broken:
        findings.append({
            "type": "broken_field_reference", "severity": "medium", "location": f"{source_label}#正文交叉引用",
            "stat": {"count": len(broken), "examples": broken[:10]},
            "explanation": "文中出现 Word 交叉引用失效的提示（“错误!未找到引用源”/“Error! Reference source not found”）。"
                           "对应的图表、题注或书签被删掉或改过；请在 Word 里重新插入交叉引用并更新域（Ctrl+A, F9）。",
        })
    caps = _captions(lines)
    caption_lines = {c["line"] for c in caps}
    refs = _references(lines, caption_lines)
    for kind in ("图", "表"):
        kc = [c for c in caps if c["kind"] == kind]
        if not kc:
            continue  # no captions of that kind: the document's figures may be images with embedded titles
        numbers = {c["number"] for c in kc}
        kr = [r for r in refs if r["kind"] == kind]
        missing = {}
        for r in kr:
            if r["number"] not in numbers and not r["elsewhere"]:
                missing.setdefault(r["number"], r["sentence"])
        if missing:
            findings.append({
                "type": "figure_table_ref_missing", "severity": "medium", "location": f"{source_label}#正文{kind}引用",
                "stat": {"kind": kind, "missing": [{"number": n, "sentence": s} for n, s in sorted(missing.items(), key=lambda kv: _number_key(kv[0]))][:20],
                         "captions": sorted(numbers, key=_number_key)},
                "explanation": f"正文提到的{kind}在文中找不到对应编号的题注：可能删改后没有更新编号，或引用写错。",
            })
        counts = {}
        for c in kc:
            counts.setdefault(c["number"], []).append(c)
        dup = {n: v for n, v in counts.items() if len(v) > 1}
        if dup:
            findings.append({
                "type": "caption_number_duplicate", "severity": "medium", "location": f"{source_label}#{kind}题注",
                "stat": {"kind": kind, "duplicates": [{"number": n, "captions": [c["text"] for c in v][:4]} for n, v in sorted(dup.items(), key=lambda kv: _number_key(kv[0]))][:20]},
                "explanation": f"两个{kind}用了同一个编号。请检查题注编号（Word 建议用“插入题注”自动编号）。",
            })
        keys = sorted({_number_key(n) for n in numbers})
        gaps = []
        flat = [k[0] for k in keys if len(k) == 1]
        if flat:
            gaps += [str(n) for n in range(1, max(flat)) if n not in set(flat)]
        chapters = {}
        for k in keys:
            if len(k) == 2:
                chapters.setdefault(k[0], set()).add(k[1])
        for ch, nums in chapters.items():
            gaps += ["%d.%d" % (ch, n) for n in range(1, max(nums)) if n not in nums]
        if gaps:
            findings.append({
                "type": "caption_number_gap", "severity": "low", "location": f"{source_label}#{kind}题注",
                "stat": {"kind": kind, "missingNumbers": gaps[:20]},
                "explanation": f"{kind}的编号不连续（中间缺号）。可能删了某个{kind}但没有重新编号。",
            })
        referenced = {r["number"] for r in kr}
        if kr:
            never = [c for c in kc if c["number"] not in referenced]
            if never:
                findings.append({
                    "type": "caption_never_referenced", "severity": "low", "location": f"{source_label}#{kind}题注",
                    "stat": {"kind": kind, "captions": [c["text"] for c in never][:20]},
                    "explanation": f"这些{kind}在正文里没有被提到。多数期刊要求每个{kind}都在正文中引用。",
                })
        by_title = {}
        for c in kc:
            title = re.sub(r"\s+", "", c["title"])
            if len(title) >= 4:
                by_title.setdefault(title, []).append(c)
        same = [v for v in by_title.values() if len({c["number"] for c in v}) > 1]
        if same:
            findings.append({
                "type": "duplicate_caption_text", "severity": "low", "location": f"{source_label}#{kind}题注",
                "stat": {"kind": kind, "groups": [[c["text"] for c in v][:4] for v in same][:10]},
                "explanation": f"不同编号的{kind}用了完全相同的题注。可能是复制后忘了改；"
                               + ("请在图像检查（步骤 2）里对比这两张图是不是同一张。" if kind == "图" else "请核对两张表的内容。"),
            })
    return findings


# ---------------------------------------------------------------------------
# LaTeX labels
# ---------------------------------------------------------------------------

LABEL_RE = re.compile(r"\\label\s*\{([^}]*)\}")
REF_RE = re.compile(r"\\(?:ref|eqref|autoref|cref|Cref|pageref|vref|Vref|nameref|subref|cpageref|labelcref|crefrange|Crefrange)\*?\s*\{([^}]*)\}(?:\s*\{([^}]*)\})?")
FLOAT_RE = re.compile(r"\\begin\{(figure\*?|table\*?|sidewaysfigure\*?|sidewaystable\*?|wrapfigure|subfigure)\}(.*?)\\end\{\1\}", re.S)
DEFINITION_RE = re.compile(r"\\(?:re)?newcommand\*?\s*\{?\\[A-Za-z@]+\}?(?:\s*\[[^\]]*\])*\s*\{(?:[^{}]|\{[^{}]*\})*\}|\\def\\[A-Za-z@]+[^{]*\{(?:[^{}]|\{[^{}]*\})*\}")


def _strip_comments(content):
    return re.sub(r"(?<!\\)%.*", "", content)


def check_latex_numbering(contents, source_label):
    text = "\n".join(_strip_comments(c) for c in contents or [])
    text = DEFINITION_RE.sub(" ", text)
    labels = [m.group(1).strip() for m in LABEL_RE.finditer(text)]
    labels = [k for k in labels if k and "#" not in k and "\\" not in k]
    if not labels:
        return []
    refs = []
    for m in REF_RE.finditer(text):
        for group in (m.group(1), m.group(2)):
            if group:
                refs += [k.strip() for k in group.split(",") if k.strip()]
    refs = [k for k in refs if "#" not in k and "\\" not in k]
    defined = set(labels)
    findings = []
    undefined = sorted({k for k in refs if k not in defined})
    if undefined:
        findings.append({
            "type": "undefined_label_reference", "severity": "medium", "location": f"{source_label}#\\ref",
            "stat": {"keys": undefined[:30]},
            "explanation": "\\ref / \\eqref / \\cref 引用的标签没有用 \\label 定义，编译后会显示 ??。可能是标签改名或对应的图表被删除。",
        })
    counts = {}
    for k in labels:
        counts[k] = counts.get(k, 0) + 1
    dup = sorted(k for k, v in counts.items() if v > 1)
    if dup:
        findings.append({
            "type": "duplicate_label", "severity": "medium", "location": f"{source_label}#\\label",
            "stat": {"keys": dup[:30]},
            "explanation": "同一个 \\label 定义了不止一次，引用会指向错误的位置（LaTeX 只给警告）。",
        })
    referenced = set(refs)
    float_labels = []
    for m in FLOAT_RE.finditer(text):
        float_labels += [k.strip() for k in LABEL_RE.findall(m.group(2)) if k.strip()]
    never = sorted({k for k in float_labels if k not in referenced})
    if never and referenced:
        findings.append({
            "type": "float_label_unreferenced", "severity": "low", "location": f"{source_label}#图表 \\label",
            "stat": {"keys": never[:30]},
            "explanation": "这些图表有 \\label 但正文从没有 \\ref 它们。多数期刊要求每个图表都在正文中引用。",
        })
    return findings


def check_numbering(raw, text, source_label):
    if (raw or {}).get("kind") == "latex":
        return check_latex_numbering(raw.get("contents") or [], source_label)
    return check_text_numbering(text, source_label)
