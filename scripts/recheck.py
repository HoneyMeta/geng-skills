# -*- coding: utf-8 -*-
"""recheck.py — 改完再查：把这次的 findings 和上次的逐条对上（v1.10）。

只比较两次脚本输出，不判断改得对不对。每条 finding 得到 previous = {status, id, …}：
  same     类型、位置、数字都没变（或只是表号/条目号移动了）：上次的判读可以沿用
  changed  同一位置同一类问题，数字变了：要重新判读，附上次的判读供参考
  new      上次没有
上次有、这次没有的进 recheck.resolved（"不再出现"）；这次根本没做那项检查的（没联网、没给原始数据文件）
进 recheck.notRechecked，不算已解决。
"""

import json
import os
import re
from collections import Counter
from difflib import SequenceMatcher

# 只有联网时才会出现的信号
VERIFY_REFS_TYPES = {"reference_doi_not_found", "reference_doi_mismatch", "cited_retracted_work", "reference_not_found"}
FETCH_BASELINES_TYPES = {
    "baseline_newer_than_paper", "baseline_name_not_in_source", "baseline_value_differs_from_source", "baseline_value_not_in_source",
    "proposed_results_in_cited_work", "claimed_link_unreachable", "cited_baseline_not_found", "baseline_source_abstract_only",
}

NUMBERED_RE = re.compile(r"(表|图|第|Table|Figure|Fig\.)\s*\d+", re.I)

NOTE = "“不再出现”只说明这次没有检出：请确认是对照原始数据改正的，而不是改了写法、删掉了内容。"


def _label_free(text, source):
    """去掉文件名：两版论文的文件名通常不同。"""
    return str(text or "").replace(f"{source}#", "#") if source else str(text or "")


def _exact(finding, source):
    stat = _label_free(json.dumps(finding.get("stat"), ensure_ascii=False, sort_keys=True), source)
    return finding.get("type"), _label_free(finding.get("location"), source), stat


def _loose(finding, source):
    """忽略表号、图号、条目号：前面插了一张表，后面的编号都会变。说明文字也要一致，避免把两个问题认成一个。"""
    kind, _location, stat = _exact(finding, source)
    explanation = _label_free(finding.get("explanation"), source)
    return kind, NUMBERED_RE.sub(r"\1N", stat), NUMBERED_RE.sub(r"\1N", explanation)


def _place(finding, source):
    return finding.get("type"), _label_free(finding.get("location"), source)


def _loose_place(finding, source):
    kind, location = _place(finding, source)
    return kind, NUMBERED_RE.sub(r"\1N", location)


def _details(finding, source):
    """stat 里够具体的值（单元格、句子、条目……），用来确认换了表号的两条说的是同一处。"""
    stat = finding.get("stat")
    values = []
    for value in stat.values() if isinstance(stat, dict) else []:
        values += value if isinstance(value, list) else [value]
    texts = {_label_free(json.dumps(value, ensure_ascii=False, sort_keys=True), source) for value in values}
    return {text for text in texts if len(text) >= 8}


def _not_run(finding, data, source):
    """这次没有做能产生这条信号的检查时，返回原因。"""
    stats = data.get("stats") or {}
    if finding.get("type") in VERIFY_REFS_TYPES and not stats.get("referencesVerifiedOnline"):
        return "本次没有联网核对参考文献（--verify-refs）"
    if finding.get("type") in FETCH_BASELINES_TYPES and not stats.get("baselinesFetchedOnline"):
        return "本次没有联网取回对比方法原文（--fetch-baselines）"
    if str(finding.get("type") or "").startswith("raw_") and not stats.get("rawDataFiles"):
        return "本次没有给原始数据，没有和它核对（--data-file）"
    head = str(finding.get("location") or "").split("#", 1)[0]
    if head != source and re.search(r"\.(?:csv|tsv|xlsx)$", head, re.I):
        if head not in {info.get("file") for info in stats.get("rawDataFiles") or []}:
            return f"本次没有检查原始数据 {head}（--data-file）"
    return ""


def compare(data, previous, previous_verdicts=None, previous_path=""):
    """给 data['findings'] 的每一条加 previous，写 data['recheck'] 并返回它。"""
    source, old_source = str(data.get("source") or ""), str(previous.get("source") or "")
    findings = data.get("findings") or []
    remaining = list(previous.get("findings") or [])
    verdicts = {v.get("id"): v for v in (previous_verdicts or {}).get("verdicts") or [] if isinstance(v, dict)}

    def info(status, old, **extra):
        verdict = verdicts.get(old.get("id"), {})
        entry = {"status": status, "id": old.get("id"), "severity": old.get("severity"),
                 "verdict": str(verdict.get("verdict") or "").strip(), "comment": str(verdict.get("comment") or "")}
        return {**entry, **extra}

    def match(key, status, share_details=False):
        pool = {}
        for old in remaining:
            pool.setdefault(key(old, old_source), []).append(old)
        for finding in findings:
            olds = pool.get(key(finding, source))
            if finding.get("previous") or not olds:
                continue
            if share_details:
                details = _details(finding, source)
                candidates = [old for old in olds if details & _details(old, old_source)]
            else:
                candidates = olds
            if not candidates:
                continue
            text = str(finding.get("explanation") or "")
            old = max(candidates, key=lambda item: SequenceMatcher(None, text, str(item.get("explanation") or ""), autojunk=False).ratio()) if len(candidates) > 1 else candidates[0]
            olds.remove(old)
            remaining.remove(old)
            extra = {}
            if _place(finding, source) != _place(old, old_source):
                extra["movedFrom"] = _label_free(old.get("location"), old_source).lstrip("#")
            if status == "changed":
                extra["stat"] = old.get("stat")
                extra["explanation"] = old.get("explanation")
            finding["previous"] = info(status, old, **extra)

    for finding in findings:
        finding.pop("previous", None)
    match(_exact, "same")
    match(_loose, "same")
    match(_place, "changed")
    match(_loose_place, "changed", share_details=True)
    for finding in findings:
        finding.setdefault("previous", {"status": "new"})

    resolved, not_rechecked = [], []
    for old in remaining:
        entry = {"id": old.get("id"), "type": old.get("type"), "severity": old.get("severity"),
                 "location": _label_free(old.get("location"), old_source).lstrip("#"), "explanation": old.get("explanation"),
                 "verdict": str(verdicts.get(old.get("id"), {}).get("verdict") or "").strip(),
                 "comment": str(verdicts.get(old.get("id"), {}).get("comment") or "")}
        reason = _not_run(old, data, old_source)
        if reason:
            not_rechecked.append({**entry, "reason": reason})
        else:
            resolved.append(entry)
    counts = Counter(finding["previous"]["status"] for finding in findings)
    notes = []
    old_version, version = previous.get("toolVersion"), data.get("toolVersion")
    if old_version != version:
        notes.append(f"上次用的是 geng-skills {old_version or '1.9 或更早'}，这次是 {version}：检查规则有变化时，信号的增减不全是论文改动造成的。")
    data["recheck"] = {
        "previousFindings": os.path.basename(str(previous_path)) if previous_path else "",
        "previousSource": old_source,
        "previousGeneratedAt": previous.get("generatedAt"),
        "previousVerdicts": bool(verdicts),
        "counts": {"same": counts["same"], "changed": counts["changed"], "new": counts["new"],
                   "resolved": len(resolved), "notRechecked": len(not_rechecked)},
        "carriedVerdicts": sum(1 for f in findings if f["previous"]["status"] == "same" and f["previous"].get("verdict")),
        "resolved": resolved,
        "notRechecked": not_rechecked,
        "notes": notes,
    }
    return data["recheck"]


def with_carried(data, verdicts):
    """verdicts 加上可以沿用的上次判读（只限没变的信号；这次写了判读的以这次为准）。"""
    entries = [v for v in verdicts.get("verdicts") or [] if isinstance(v, dict)]
    judged = {v.get("id") for v in entries if str(v.get("verdict") or "").strip()}
    carried = []
    for finding in data.get("findings") or []:
        old = finding.get("previous") or {}
        if old.get("status") == "same" and old.get("verdict") and finding.get("id") not in judged:
            carried.append({"id": finding.get("id"), "verdict": old["verdict"], "comment": old.get("comment", ""), "carried": True})
    if not carried:
        return verdicts
    replaced = {v["id"] for v in carried}
    return {**verdicts, "verdicts": [v for v in entries if v.get("id") not in replaced] + carried}


def summary_text(recheck):
    c = recheck["counts"]
    text = f"不再出现 {c['resolved']} · 仍在 {c['same']} · 数字变了 {c['changed']} · 新出现 {c['new']}"
    return text + (f" · 本次没查 {c['notRechecked']}" if c["notRechecked"] else "")
