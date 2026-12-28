# -*- coding: utf-8 -*-
"""Reference-list audit (offline, zero dependencies).

AI-written papers often carry invented or garbled references: a real-looking journal with an
impossible year, a DOI from the wrong publisher, an arXiv id that postdates the year it is cited
with, author-year citations that match no entry. Crossref cannot see most Chinese journals, so
these checks look only at the text of each entry and the body that cites it.

Findings (all leads to re-check, never proof):
  reference_year_implausible       year after today (+1 allowed for in press / 待刊)
  reference_pages_implausible      end page before start page (after expanding 1123-35)
  reference_doi_malformed          something labelled DOI that is not a DOI
  reference_doi_publisher_mismatch DOI prefix contradicts a publisher brand in the venue
  reference_arxiv_inconsistent     arXiv id newer than the year the entry gives (or an impossible id)
  author_year_citation_unmatched   "Smith et al. (2021)" with no entry for that surname (author-year papers)
  citation_year_mismatch           the surname is in the list, but with another year

The dossier (`findings.json["references"]`, `<out>.references.json`) lists every entry with its
parsed fields, signals, citing sentences, retrieval links and a priority, so the model can verify
the riskiest entries itself (SKILL step 1d). The script never goes online.
"""

import re
import urllib.parse
from datetime import date

# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------

NUM_PREFIX_RE = re.compile(r"^\s*(?:\[\s*(\d{1,4})\s*\]|［\s*(\d{1,4})\s*］|(\d{1,4})[.、．]\s+|\(\s*(\d{1,4})\s*\)\s*)")
TYPE_CODE_RE = re.compile(r"\[(J|C|M|D|R|S|P|N|A|G|Z|EB|DB|CP|DS|CM)(?:/OL)?\]", re.I)
YEAR_RE = re.compile(r"(?<![\d.\-/])((?:18|19|20)\d\d)([a-z])?(?!\d)")
# "Tham, Y.; and Cheng, C. 2014. Global prevalence … through 2040." (ACL / AAAI / ACM): the year right after the authors
AFTER_AUTHORS_YEAR_RE = re.compile(r"[^\d“”\"]{3,300}?[.\w]\s((?:18|19|20)\d\d)([a-z])?\.\s+(?=\S.{10})")
APA_YEAR_RE = re.compile(r"\(\s*((?:18|19|20)\d\d)([a-z])?(?:\s*,\s*[A-Za-z]+\.?(?:\s+\d{1,2})?)?\s*\)")
ARXIV_RE = re.compile(r"(?:arXiv\s*[:：]?\s*|arxiv\.org/(?:abs|pdf)/)(\d{2})(\d{2})\.(\d{4,5})(v\d+)?", re.I)
ARXIV_OLD_RE = re.compile(r"(?:arXiv\s*[:：]?\s*|arxiv\.org/(?:abs|pdf)/)([a-z\-]+(?:\.[A-Z]{2})?)/(\d{2})(\d{2})(\d{3})", re.I)
DOI_LABEL_RE = re.compile(r"(?:\bdoi\s*[:：]\s*|\bDOI\s+|(?:dx\.)?doi\.org/)([^\s,;，；]+)", re.I)
DOI_FREE_RE = re.compile(r"\b(10\.\d{4,9}/[^\s,;\"'<>\]}，；]+)")
VALID_DOI_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9<>\[\]+#%]+$")
URL_RE = re.compile(r"https?://[^\s,，；;]+")
IN_PRESS_RE = re.compile(r"in\s+press|forthcoming|accepted|online\s+first|early\s+access|待刊|已录用|录用|网络首发|优先出版", re.I)
VOL_ISSUE_RE = re.compile(r"(?<![\d.])(\d{1,4})\s*[(（]\s*(\d{1,4}(?:\s*[-–/]\s*\d{1,4})?|S\d{0,2}|Suppl\.?\s*\d*)\s*[)）]")
VOL_WORD_RE = re.compile(r"\bvol\.?\s*(\d{1,4})(?:\s*,\s*no\.?\s*(\d{1,4}))?", re.I)
PAGES_RE = re.compile(
    r"(?P<lead>\bpp?\.\s*|[:：]\s*|,\s*)(?P<a>[A-Za-z]?\d{1,6})\s*(?:[-–—~]{1,2}|－)\s*(?P<b>[A-Za-z]?\d{1,6})(?=\s*(?:[.,;。]|$|\s))")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
SENTENCE_END_RE = re.compile(r"[.．。]\s+|[.．。]$")
NAME_AHEAD_RE = re.compile(r"^(?:[A-Z]\.|(?:and|&)\s|[A-Z][a-z'\-]+(?:\s*[.,，;]|\s+(?:and|&)\s|\s+[A-Z]\.|\s+[A-Z][a-z'\-]+\s*[,，]))")
BOUNDARY_RE = re.compile(r"(?<!\bal)(?<!\b[A-Z])(?<!\bet)[.!?](?=\s)|[。！？\n]")

# Traces a chat assistant leaves in copied text: ChatGPT search links and citation tokens (v1.6)
AI_TOOL_MARKER_RE = re.compile(
    r"utm_source=chatgpt\.com|utm_source=openai|:?contentReference\[oaicite:\d+\](?:\{index=\d+\})?|oaicite|"
    r"\bturn\d+(?:search|view|news|file|fetch|image)\d+\b|【\d+(?::\d+)?†[^】]*】|chatgpt\.com/share/|perplexity\.ai/search",
    re.I,
)

STOCK_NAMES = {
    "smith", "johnson", "williams", "doe", "roe",
    "张三", "李四", "王五", "赵六", "张伟", "王芳", "李娜", "刘洋", "王磊", "李强",
}


def _clean(s):
    return re.sub(r"\s+", " ", s or "").strip(" .,;，；。")


def _strip_number(raw):
    m = NUM_PREFIX_RE.match(raw or "")
    if not m:
        return raw or "", None
    number = next((g for g in m.groups() if g), None)
    return raw[m.end():], int(number) if number else None


def _lang(text):
    cjk = len(CJK_RE.findall(text))
    return "zh" if cjk >= 2 and cjk / max(1, len(re.sub(r"\s", "", text))) > 0.15 else "en"


def _author_segment(body):
    """Text before the title: APA '(2020)', IEEE '"Title"', or the first full stop after the names."""
    m = APA_YEAR_RE.search(body)
    if m and m.start() <= 300 and not re.search(r"[\"“]", body[:m.start()]):
        return body[:m.start()]
    m = re.match(r"^(.{2,300}?)[,，]?\s*[\"“]", body)
    if m:
        return m.group(1)
    for stop in SENTENCE_END_RE.finditer(body):
        before = body[:stop.start()]
        if stop.start() > 300:
            break
        word = re.findall(r"[A-Za-z\u00C0-\u024F'\-]+$", before)
        word = word[0] if word else ""
        abbreviation = word and (len(word) <= 2 and word[:1].isupper() or word.lower() in ("al", "jr", "eds", "ed", "st", "dr"))
        # "J. Smith, \u2026" (initial before the surname) continues the names; "Williams B. Title" / "et al. Title" ends them
        if abbreviation and NAME_AHEAD_RE.match(body[stop.end():]):
            continue
        return before
    return ""


def _split_authors(segment):
    parts = re.split(r"\s*(?:[,，;；、]|\band\b|&)\s*", segment or "")
    authors = [_clean(p) for p in parts if _clean(p) and not re.fullmatch(r"(?:et\s+al\.?|等|[A-Z]\.?(?:\s*[A-Z]\.?)*)", _clean(p))]
    return authors[:30]


def _title_after(body, segment):
    rest = body[len(segment):].lstrip(" .,，。．")
    m = re.match(r"^\(\s*(?:18|19|20)\d\d[a-z]?[^)]*\)\s*[.,]?\s*", rest)
    if m:
        rest = rest[m.end():]
    m = re.match(r"^[\"“](.+?)[,，]?[\"”]", rest)
    if m:
        return _clean(m.group(1)), rest[m.end():]
    m = re.match(r"^(.+?)(?:\[[A-Z]{1,2}(?:/OL)?\]|[.．。]\s|$)", rest)
    if m:
        return _clean(m.group(1)), rest[m.end():]
    return "", rest


def _venue(body, title_rest, type_code_match):
    """Journal / proceedings name, or '' when the style is not recognised."""
    if type_code_match is not None:
        after = body[type_code_match.end():]
        after = re.sub(r"^\s*(?:[.．。]|//)\s*", "", after)
        m = re.match(r"^(.+?)(?:\s*[,，.．。:：]\s*(?:\d|vol|\()|[,，]\s*(?:18|19|20)\d\d|$)", after, re.I)
        return _clean(m.group(1)) if m else ""
    rest = (title_rest or "").lstrip(" .,，")
    rest = re.sub(r"^(?:in\s*:?\s+|//\s*)", "", rest, flags=re.I)
    # abbreviated venues ("Proc. IEEE Conf.", "Adv Neural Inf Process Syst.") contain dots: stop at the year or numbers
    m = re.match(r"^(.+?)(?:\s*[,，;]\s*(?:vol\b|no\b|pp\b|\d)|\s*[.,;]?\s*(?:18|19|20)\d\d|\s*[,，]\s*[A-Z][a-z]+\s+\d|$)", rest, re.I)
    return _clean(m.group(1)) if m else ""


def _expand_end(start, end):
    if len(end) < len(start):
        end = start[:len(start) - len(end)] + end
    return end


def parse_reference(raw, index=None, key=None):
    body, number = _strip_number(raw)
    body = body.strip()
    work = body
    doi, doi_malformed = "", ""
    for m in DOI_LABEL_RE.finditer(body):
        candidate = m.group(1).rstrip(".。)")
        if VALID_DOI_RE.match(candidate):
            doi = doi or candidate
        elif not doi_malformed:
            doi_malformed = candidate
    if not doi:
        m = DOI_FREE_RE.search(body)
        if m:
            doi = m.group(1).rstrip(".。)")
            doi_malformed = "" if VALID_DOI_RE.match(doi) else doi_malformed
    arxiv = ARXIV_RE.search(body)
    arxiv_old = ARXIV_OLD_RE.search(body) if not arxiv else None
    urls = URL_RE.findall(body)
    for pattern in (DOI_LABEL_RE, DOI_FREE_RE, ARXIV_RE, ARXIV_OLD_RE, URL_RE):
        work = pattern.sub(lambda m: " " * len(m.group(0)), work)

    type_match = TYPE_CODE_RE.search(work)
    year, year_suffix = None, ""
    apa = APA_YEAR_RE.search(work) or AFTER_AUTHORS_YEAR_RE.match(work)
    if apa and re.search(r"\b(?:number|no\.?|paper|article|abstract|in|by|through|until|since)\s$", work[:apa.start(1)], re.I):
        apa = None  # "In ISMRM Annual Meeting, number 1911. ISMRM, 2024"
    if apa and apa.start(1) <= 300:
        year, year_suffix = int(apa.group(1)), apa.group(2) or ""
    else:
        found = list(YEAR_RE.finditer(work))
        # "53(4):2019–2045": page numbers, not years
        candidates = [m for m in found if not re.match(r"\s*[-–—]\s*\d", work[m.end():]) and not re.search(r"\d\s*[-–—]\s*$", work[:m.start()])] or found
        if type_match is not None:
            after = [m for m in candidates if m.start() > type_match.end()]
            pick = after[0] if after else (candidates[-1] if candidates else None)
        else:
            vancouver = [m for m in candidates if re.match(r"\s*(?:[A-Z][a-z]{2,8}\.?(?:\s\d{1,2})?)?\s*;", work[m.end():])]
            pick = vancouver[0] if vancouver else (candidates[-1] if candidates else None)
        if pick:
            year, year_suffix = int(pick.group(1)), pick.group(2) or ""

    segment = _author_segment(body)
    authors = _split_authors(segment)
    title, title_rest = _title_after(body, segment) if segment else ("", body)
    venue = _venue(body, title_rest, type_match)

    volume = issue = ""
    m = VOL_ISSUE_RE.search(work)
    if m:
        volume, issue = m.group(1), re.sub(r"\s+", "", m.group(2))
    else:
        m = VOL_WORD_RE.search(work)
        if m:
            volume, issue = m.group(1), m.group(2) or ""

    pages = None
    for m in PAGES_RE.finditer(work):
        a, b = m.group("a"), m.group("b")
        pa, pb = re.match(r"([A-Za-z]?)(\d+)", a), re.match(r"([A-Za-z]?)(\d+)", b)
        if pa.group(1).lower() != (pb.group(1).lower() or pa.group(1).lower()):
            continue
        sa, sb = pa.group(2), pb.group(2)
        if m.group("lead").strip() == "," and len(sa) == 4 and len(sb) == 4 and sa[:2] in ("19", "20") and sb[:2] in ("19", "20"):
            continue  # "2019-2020" after a comma is a year range
        pages = {"raw": f"{a}-{b}", "start": int(sa), "end": int(_expand_end(sa, sb))}
        break

    if arxiv:
        arxiv_id = f"{arxiv.group(1)}{arxiv.group(2)}.{arxiv.group(3)}"
        arxiv_info = {"id": arxiv_id, "yy": int(arxiv.group(1)), "mm": int(arxiv.group(2)), "seqDigits": len(arxiv.group(3))}
    elif arxiv_old:
        arxiv_id = f"{arxiv_old.group(1)}/{arxiv_old.group(2)}{arxiv_old.group(3)}{arxiv_old.group(4)}"
        yy = int(arxiv_old.group(2))
        arxiv_info = {"id": arxiv_id, "yy": yy, "mm": int(arxiv_old.group(3)), "seqDigits": 3, "old": True}
    else:
        arxiv_id, arxiv_info = "", None

    return {
        "index": index if index is not None else number,
        "number": number,
        "key": key,
        "raw": (raw or "")[:600],
        "lang": _lang(body),
        "authorsText": _clean(segment)[:300],
        "authors": authors[:12],
        "authorCount": len(authors),
        "year": year,
        "yearSuffix": year_suffix,
        "title": title[:300],
        "venue": venue[:200],
        "typeCode": type_match.group(1).upper() if type_match else "",
        "volume": volume,
        "issue": issue,
        "pages": pages["raw"] if pages else "",
        "_pages": pages,
        "doi": doi,
        "_doiMalformed": doi_malformed,
        "arxivId": arxiv_id,
        "_arxiv": arxiv_info,
        "url": urls[0] if urls else "",
        "inPress": bool(IN_PRESS_RE.search(body)),
        "parsed": bool(year and segment),
    }


# ---------------------------------------------------------------------------
# DOI prefix vs publisher brand in the venue
# ---------------------------------------------------------------------------

MDPI_JOURNALS = {
    "sensors", "remote sensing", "applied sciences", "electronics", "energies", "sustainability", "materials",
    "molecules", "mathematics", "entropy", "symmetry", "algorithms", "information", "future internet", "drones",
    "water", "agriculture", "agronomy", "animals", "nutrients", "cancers", "cells", "biomedicines", "healthcare",
    "diagnostics", "international journal of environmental research and public health",
    "international journal of molecular sciences", "int j environ res public health", "int j mol sci", "appl sci",
    "remote sens",
}
ELSEVIER_JOURNALS = {
    "pattern recognition", "pattern recognition letters", "neurocomputing", "expert systems with applications",
    "information sciences", "knowledge-based systems", "neural networks", "medical image analysis",
    "the lancet", "lancet", "cell", "computers & education", "computers and education", "applied energy",
    "journal of cleaner production", "science of the total environment", "journal of hazardous materials",
}
# (label, venue regex or exact set, accepted prefixes)
PUBLISHER_BRANDS = [
    ("IEEE/ACM", re.compile(r"\bIEEE\s*/\s*ACM\b|\bACM\s*/\s*IEEE\b"), {"10.1109", "10.1145"}),
    ("IEEE", re.compile(r"\bIEEE\s+(?:Trans(?:actions)?|Access|J(?:ournal)?|Sens(?:ors)?\s+J|Signal\s+Process(?:ing)?\s+Lett|"
                        r"Geosci(?:ence)?\s+Remote|Robot(?:ics)?\s+Autom|Internet\s+Things|Wireless\s+Commun|Commun(?:ications)?\s+(?:Lett|Mag)|"
                        r"Comput(?:er)?\s+Graph)\b|\bProc(?:eedings)?\.?\s+(?:of\s+)?(?:the\s+)?IEEE\b|\bIEEE\s*/\s*CVF\b"), {"10.1109"}),
    ("ACM", re.compile(r"\bACM\s+(?:Trans(?:actions)?|Comput(?:ing)?\s+Surv(?:eys)?|J(?:ournal)?)\b|"
                       r"\bCommun(?:ications)?\.?\s+(?:of\s+)?(?:the\s+)?ACM\b|\bJ(?:ournal)?\.?\s+(?:of\s+)?(?:the\s+)?ACM\b"), {"10.1145"}),
    ("Nature", re.compile(r"^Nature(?:\s+(?:Communications|Medicine|Methods|Genetics|Biotechnology|Materials|Physics|Chemistry|"
                          r"Neuroscience|Machine\s+Intelligence|Electronics|Energy|Photonics|Nanotechnology|Cell\s+Biology|"
                          r"Climate\s+Change|Sustainability|Human\s+Behaviour|Reviews\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?))?$|"
                          r"^Nat\.?\s+(?:Commun|Med|Methods|Genet|Biotechnol|Mater|Phys|Chem|Neurosci|Mach\.?\s+Intell|Electron)\.?$", re.I), {"10.1038"}),
    ("Science", re.compile(r"^Science(?:\s+(?:Advances|Translational\s+Medicine|Robotics|Immunology|Signaling))?$|^Sci\.?\s+(?:Adv|Transl\.?\s+Med|Robot)\.?$", re.I), {"10.1126"}),
    ("PNAS", re.compile(r"\bPNAS\b(?!\s+Nexus)|Proceedings\s+of\s+the\s+National\s+Academy\s+of\s+Sciences|Proc\.?\s+Natl\.?\s+Acad\.?\s+Sci", re.I), {"10.1073"}),
    ("PLOS", re.compile(r"\bPLo?S\s+(?:ONE|One|Biology|Medicine|Genetics|Pathogens|Computational|Neglected)", re.I), {"10.1371"}),
    ("Frontiers", re.compile(r"^Front(?:iers)?\.?\s+(?:in\s+)?[A-Z]", re.I), {"10.3389"}),
    ("Physical Review", re.compile(r"\bPhys(?:ical)?\.?\s+Rev(?:iew)?\.?\b(?!\s+of\s+Modern)", re.I), {"10.1103"}),
    ("JAMA", re.compile(r"^JAMA\b", re.I), {"10.1001"}),
    ("NEJM", re.compile(r"\bNEJM\b|New\s+England\s+Journal\s+of\s+Medicine|^N\.?\s+Engl\.?\s+J\.?\s+Med", re.I), {"10.1056"}),
    ("arXiv", re.compile(r"^arXiv(?:\s+preprint)?$", re.I), {"10.48550"}),
    ("Springer LNCS", re.compile(r"Lecture\s+Notes\s+in\s+Computer\s+Science", re.I), {"10.1007"}),
    ("MDPI", MDPI_JOURNALS, {"10.3390"}),
    ("Elsevier", ELSEVIER_JOURNALS, {"10.1016"}),
]


def venue_brand(venue):
    v = _clean(venue)
    if not v:
        return None, None
    low = v.lower()
    for label, pattern, prefixes in PUBLISHER_BRANDS:
        if isinstance(pattern, set):
            if low in pattern:
                return label, prefixes
        elif pattern.search(v):
            return label, prefixes
    return None, None


# ---------------------------------------------------------------------------
# author-year citations in the body
# ---------------------------------------------------------------------------

_SURNAME = r"[A-Z][A-Za-z\u00C0-\u024F'’\-]+"
NARRATIVE_RE = re.compile(r"(?<![A-Za-z])(" + _SURNAME + r")(?:\s+et\s+al\.?|\s+(?:and|&)\s+" + _SURNAME + r")?\s*[(（]\s*((?:19|20)\d\d)([a-z])?\s*[)）]")
PAREN_RE = re.compile(r"[(（]([^()（）]{4,200})[)）]")
PAREN_ITEM_RE = re.compile(r"^\s*(?:e\.g\.,?\s*|see\s+|cf\.\s*)?(" + _SURNAME + r")(?:\s+et\s+al\.?|\s+(?:and|&)\s+" + _SURNAME + r")?\s*,?\s*((?:19|20)\d\d)([a-z])?\s*$")
CN_SURNAMES = set("王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤常温康施文牛樊葛邢安齐易乔伍庞颜倪庄聂章鲁岳翟殷詹申欧耿关兰焦俞左柳甘祝包宁尚符舒阮柯纪梅童凌毕单季裴霍涂成苗谷盛曲翁冉骆蓝路游辛靳管柴蒙鲍华喻祁蒲房滕屈饶解牟艾尤阳时穆农司卓古吉缪简车项连芦麦褚娄窦戚岑景党宫费卜冷晏席卫米柏宗瞿桂全佟应臧闵苟邬边卞姬师和仇栾隋商刁沙荣巫寇桑郎甄丛仲虞敖巩明佘池查麻苑迟邝")
CN_YEAR_RE = re.compile(r"[(（]\s*((?:19|20)\d\d)([a-z])?\s*[)）]")
NOT_NAMES = {
    "table", "figure", "fig", "eq", "equation", "section", "chapter", "appendix", "in", "the", "this", "since", "from",
    "until", "version", "model", "phase", "stage", "year", "spring", "summer", "autumn", "fall", "winter", "covid",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
    "december", "after", "before", "during", "by", "of", "and", "or", "for", "with", "at", "on", "to", "as", "per",
    "act", "law", "census", "survey", "report", "guidelines", "standard", "iso", "who", "un",
}
CN_NOT_NAMES = {"本文", "我们", "截至", "截止", "自从", "从而", "其中", "研究", "报告", "统计", "年度", "数据", "调查", "规划", "标准", "指南"}


def find_author_year_citations(text):
    """[(surname, year, suffix, sentence)] for 'Smith et al. (2021)', '(Wang and Li, 2019; Lee, 2020)', '张三等（2021）'."""
    s = text or ""
    found = []
    for m in NARRATIVE_RE.finditer(s):
        name = m.group(1)
        if name.lower() in NOT_NAMES:
            continue
        found.append((name, int(m.group(2)), m.group(3) or "", m.start()))
    for m in PAREN_RE.finditer(s):
        for part in re.split(r"\s*[;；]\s*", m.group(1)):
            item = PAREN_ITEM_RE.match(part)
            if item and item.group(1).lower() not in NOT_NAMES:
                found.append((item.group(1), int(item.group(2)), item.group(3) or "", m.start()))
    for m in CN_YEAR_RE.finditer(s):
        # read the name backwards from "（2021）": drop 等/等人/和李四/与李四, then a 3- or 2-character name
        head = re.sub(r"(?:等人?|[和与及][一-鿿]{2,3})\s*$", "", s[max(0, m.start() - 12):m.start()].rstrip())
        name = None
        for size in (3, 2):
            cand = head[-size:]
            if len(cand) == size and CJK_RE.fullmatch(cand[0]) and all(CJK_RE.match(ch) for ch in cand) and cand[0] in CN_SURNAMES:
                name = cand
                break
        if not name or name in CN_NOT_NAMES:
            continue
        found.append((name, int(m.group(1)), m.group(2) or "", m.start()))
    out, seen = [], set()
    for name, year, suffix, pos in sorted(found, key=lambda x: x[3]):
        key = (name, year, suffix, pos)
        if key in seen:
            continue
        seen.add(key)
        out.append({"surname": name, "year": year, "suffix": suffix, "sentence": _sentence_at(s, pos)})
    return out


def _sentence_at(text, pos, limit=180):
    start, end = 0, len(text)
    for m in BOUNDARY_RE.finditer(text):
        if m.end() <= pos:
            start = m.end()
        else:
            end = m.end()
            break
    return re.sub(r"\s+", " ", text[start:end]).strip()[:limit]


def _name_in_authors(surname, entry):
    hay = entry.get("authorsText") or entry.get("raw", "")[:120]
    if CJK_RE.search(surname):
        return surname in hay or (len(surname) >= 2 and surname[:1] in hay[:2] and surname in entry.get("raw", "")[:60])
    return re.search(r"(?<![A-Za-z])" + re.escape(surname) + r"(?![A-Za-z])", hay, re.I) is not None


# ---------------------------------------------------------------------------
# audit
# ---------------------------------------------------------------------------

CITE_NUM_RE = re.compile(r"[\[［]\s*(\d{1,4}(?:\s*[-–—~,，、]\s*\d{1,4})*)\s*[\]］]")
LATEX_CITE_KEYS_RE = re.compile(r"\\(?:[a-zA-Z]*cite[a-zA-Z]*)\*?(?:\s*\[[^\]]*\]){0,2}\s*\{([^}]*)\}")


def _expand(group):
    nums = []
    for part in re.split(r"\s*[,，、]\s*", group):
        rng = re.split(r"\s*[-–—~]\s*", part)
        try:
            if len(rng) == 2:
                a, b = int(rng[0]), int(rng[1])
                if 0 < a <= b and b - a <= 60:
                    nums.extend(range(a, b + 1))
            elif rng[0]:
                nums.append(int(rng[0]))
        except ValueError:
            continue
    return nums


def _citing_sentences(body, entries, kind):
    """{entry position: [sentences]} for numeric [n] or LaTeX \\cite{key} citations."""
    out = {}
    if not body:
        return out
    if kind == "latex":
        by_key = {e.get("key"): i for i, e in enumerate(entries) if e.get("key")}
        for m in LATEX_CITE_KEYS_RE.finditer(body):
            for k in m.group(1).split(","):
                i = by_key.get(k.strip())
                if i is not None and len(out.setdefault(i, [])) < 3:
                    sentence = _sentence_at(body, m.start())
                    if sentence not in out[i]:
                        out[i].append(sentence)
        return out
    by_number = {}
    for i, e in enumerate(entries):
        by_number.setdefault(e.get("number") or (i + 1), i)
    for m in CITE_NUM_RE.finditer(body):
        for n in _expand(m.group(1)):
            i = by_number.get(n)
            if i is not None and len(out.setdefault(i, [])) < 3:
                sentence = _sentence_at(body, m.start())
                if sentence not in out[i]:
                    out[i].append(sentence)
    return out


def _retrieval(entry):
    query = entry.get("title") or re.sub(r"^\s*\[?\d+[\].、]?\s*", "", entry.get("raw", ""))[:200]
    q = urllib.parse.quote(query)
    links = {}
    if entry.get("doi"):
        links["doi"] = "https://doi.org/" + entry["doi"]
    if entry.get("arxivId"):
        links["arxiv"] = "https://arxiv.org/abs/" + entry["arxivId"]
    links["crossref"] = "https://search.crossref.org/search/works?q=" + q + "&from_ui=yes"
    links["scholar"] = "https://scholar.google.com/scholar?q=" + q
    links["baiduXueshu"] = "https://xueshu.baidu.com/s?wd=" + q
    if entry.get("lang") == "zh":
        links["cnki"] = "https://kns.cnki.net/kns8s/defaultresult/index?kw=" + q
    return links


def _label(source_label, entry, position):
    if entry.get("key"):
        return f"{source_label}#参考文献 {entry['key']}"
    return f"{source_label}#参考文献 第{entry.get('number') or position + 1}条"


def audit_references(entries, body_text, source_label, today=None, kind="plain"):
    """entries: refinfo entries ([{text, doi, key?, ...}]). Returns (findings, dossier)."""
    today = today or date.today()
    parsed = []
    for i, e in enumerate(entries or []):
        p = parse_reference(e.get("text", ""), index=i + 1, key=e.get("key"))
        if not p["doi"] and e.get("doi"):
            p["doi"] = e["doi"]
        if not p["arxivId"] and e.get("eprint") and re.match(r"^\d{4}\.\d{4,5}", e["eprint"]):
            ep = e["eprint"]
            p["arxivId"] = ep
            p["_arxiv"] = {"id": ep, "yy": int(ep[:2]), "mm": int(ep[2:4]), "seqDigits": len(ep.split(".")[1].split("v")[0])}
        if not p["url"] and e.get("url"):
            p["url"] = e["url"]
        parsed.append(p)

    findings = []
    signals = {i: [] for i in range(len(parsed))}

    def add(i, type_, severity, stat, explanation):
        signals[i].append(type_)
        findings.append({"type": type_, "severity": severity, "location": _label(source_label, parsed[i], i),
                         "stat": stat, "explanation": explanation})

    for i, p in enumerate(parsed):
        if p["year"] and p["year"] > today.year and not (p["inPress"] and p["year"] == today.year + 1):
            add(i, "reference_year_implausible", "medium", {"year": p["year"], "today": today.isoformat(), "entry": p["raw"][:200]},
                "参考文献的出版年份晚于今天，不可能已经发表（标注 in press / 待刊 的次年除外）。可能是年份笔误，也可能是虚构或 AI 生成的文献。")
        pages = p["_pages"]
        if pages and pages["end"] < pages["start"]:
            add(i, "reference_pages_implausible", "low", {"pages": pages["raw"], "entry": p["raw"][:200]},
                "页码范围的结束页小于起始页（已按 1123-35 这种简写补全后比较）。请核对页码；编造的文献常出现这类错误。")
        if p["_doiMalformed"]:
            add(i, "reference_doi_malformed", "medium", {"doi": p["_doiMalformed"][:120], "entry": p["raw"][:200]},
                "标为 DOI 的内容不符合 DOI 格式（应为 10.xxxx/…）。请到 doi.org 或期刊官网核对；DOI 抄错或编造都会这样。")
        if p["doi"]:
            brand, prefixes = venue_brand(p["venue"])
            prefix = p["doi"].split("/", 1)[0]
            if brand and prefix not in prefixes:
                add(i, "reference_doi_publisher_mismatch", "medium",
                    {"doi": p["doi"], "venue": p["venue"], "venueBrand": brand, "expectedPrefixes": sorted(prefixes)},
                    f"期刊/会议名属于 {brand}，但 DOI 前缀 {prefix} 不是它的（应为 {'/'.join(sorted(prefixes))}）。"
                    "请核对 DOI：可能抄成了另一篇文献的 DOI，或条目是拼凑出来的。期刊换出版社的少数情况除外。")
        tool = AI_TOOL_MARKER_RE.search(" ".join([p["raw"], p.get("url") or "", (entries[i] or {}).get("url") or ""]))
        if tool:
            add(i, "reference_ai_tool_artifact", "medium", {"marker": tool.group(0)[:80], "entry": p["raw"][:200]},
                "条目里有从 AI 对话工具复制来的痕迹（如 utm_source=chatgpt.com、oaicite、turn0search3）。这说明条目可能是由 AI 检索或生成后"
                "直接粘贴的：请打开原文逐项核对作者、题名、年份和出处，确认文献真实存在且支持文中的引述，再删掉这些痕迹。")
        ax = p["_arxiv"]
        if ax:
            yy, mm = ax["yy"], ax["mm"]
            ax_year = (1900 + yy if yy >= 91 else 2000 + yy)
            impossible = (
                mm < 1 or mm > 12
                or (not ax.get("old") and (ax_year < 2007 or (ax_year == 2007 and mm < 4)))
                or (not ax.get("old") and ax["seqDigits"] == 4 and (ax_year, mm) >= (2015, 1))
                or (not ax.get("old") and ax["seqDigits"] == 5 and (ax_year, mm) < (2015, 1))
                or (ax_year, mm) > (today.year, today.month)
            )
            if impossible:
                add(i, "reference_arxiv_inconsistent", "medium", {"arxivId": ax["id"], "entryYear": p["year"], "impossibleId": True},
                    "arXiv 编号不可能存在（月份不对、编号位数与年份不符或晚于今天）。请核对编号，编造的 arXiv 编号常有这种破绽。")
            elif p["year"] and p["year"] < ax_year:
                add(i, "reference_arxiv_inconsistent", "low", {"arxivId": ax["id"], "arxivYear": ax_year, "entryYear": p["year"]},
                    f"条目给出的年份 {p['year']} 早于 arXiv 编号对应的提交时间 {ax_year} 年，论文不可能在提交前发表。请核对年份或编号。")

    # author-year citations
    citations = find_author_year_citations(body_text)
    parsed_ok = [p for p in parsed if p["year"]]
    author_year_doc = len(citations) >= 5 and len(parsed_ok) >= 5
    unmatched, wrong_year = [], []
    for c in citations:
        holders = [(i, p) for i, p in enumerate(parsed) if p["year"] and _name_in_authors(c["surname"], p)]
        if any(p["year"] == c["year"] and (not c["suffix"] or not p["yearSuffix"] or p["yearSuffix"] == c["suffix"]) for _i, p in holders):
            continue
        if holders:
            wrong_year.append({"citation": f"{c['surname']} ({c['year']}{c['suffix']})", "sentence": c["sentence"],
                               "entries": [{"entry": p.get("key") or p.get("number") or i + 1, "year": p["year"]} for i, p in holders[:3]]})
            for i, _p in holders[:3]:
                signals[i].append("citation_year_mismatch")
        elif author_year_doc:
            unmatched.append({"citation": f"{c['surname']} ({c['year']}{c['suffix']})", "sentence": c["sentence"]})
    if unmatched:
        findings.append({"type": "author_year_citation_unmatched", "severity": "medium", "location": f"{source_label}#正文引用",
                         "stat": {"citations": unmatched[:20], "count": len(unmatched)},
                         "explanation": "正文的作者–年份引用在参考文献列表里找不到这个作者：可能漏列、拼写不一致，或引用了不存在的文献。"})
    if wrong_year:
        findings.append({"type": "citation_year_mismatch", "severity": "low", "location": f"{source_label}#正文引用",
                         "stat": {"citations": wrong_year[:20], "count": len(wrong_year)},
                         "explanation": "正文引用的作者在参考文献里有，但年份对不上。多为年份笔误或版本不同（预印本与正式版），也可能引错了文献。"})

    # dossier
    cited_in = _citing_sentences(body_text, parsed, kind)
    for c in citations:
        for i, p in enumerate(parsed):
            if p["year"] == c["year"] and _name_in_authors(c["surname"], p) and len(cited_in.setdefault(i, [])) < 3 and c["sentence"] not in cited_in[i]:
                cited_in[i].append(c["sentence"])
    dossier_entries = []
    for i, p in enumerate(parsed):
        sig = signals[i]
        stock = bool(p["authors"]) and all(
            (a.split()[0].lower() if not CJK_RE.search(a) else a) in STOCK_NAMES or (a.split()[-1].lower() in STOCK_NAMES if a.split() else False)
            for a in p["authors"]
        )
        score = 3 * len(sig)
        score += 2 if not (p["doi"] or p["arxivId"] or p["url"]) else 0
        score += 1 if p["year"] and p["year"] >= today.year - 3 else 0
        score += 2 if not p["parsed"] else 0
        score += 1 if stock else 0
        entry = {k: v for k, v in p.items() if not k.startswith("_")}
        entry.update({"signals": sig, "citedIn": cited_in.get(i, []), "priority": score, "stockNames": stock,
                      "retrieval": _retrieval(p)})
        dossier_entries.append(entry)
    order = sorted(range(len(dossier_entries)), key=lambda k: (-dossier_entries[k]["priority"], k))
    limit = len(order) if len(order) <= 40 else 20
    first = set(order[:limit])
    for rank, k in enumerate(order, 1):
        dossier_entries[k]["priorityRank"] = rank
        dossier_entries[k]["verifyFirst"] = bool(dossier_entries[k]["signals"]) or k in first
    dossier = {
        "today": today.isoformat(),
        "kind": kind,
        "entryCount": len(parsed),
        "parsedCount": sum(1 for p in parsed if p["parsed"]),
        "withSignals": sum(1 for i in signals if signals[i]),
        "authorYearCitations": len(citations),
        "authorYearDocument": author_year_doc,
        "verifyFirstCount": sum(1 for e in dossier_entries if e["verifyFirst"]),
        "entries": dossier_entries,
        "note": "脚本只做离线文本检查，不联网。verifyFirst=true 的条目请模型用自己的检索工具逐条核对（SKILL 步骤 1d），"
                "结果写进 verdicts.json 的 referenceVerdicts；'已核实' 必须附来源链接。",
    }
    return findings, dossier
