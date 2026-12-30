# -*- coding: utf-8 -*-
"""HTML report of `geng_check.py cross`: what several papers have in common, with the numbers side by side (v1.12)."""

import base64
import os

EXTRA_STYLE = """
.papers td:first-child,.pairs td:first-child{font-weight:600}
.case{border:1px solid var(--line);border-left-width:3px;border-radius:4px;padding:14px 18px;margin:0 0 14px;break-inside:avoid}
.case.high{border-left-color:var(--high)}.case.medium{border-left-color:var(--medium)}.case.low{border-left-color:var(--low)}.case.info{border-left-color:#ADB5BD}
.case .where{font-weight:600;margin:6px 0 2px}
.case .why{margin:0 0 10px}
.twin{overflow-x:auto;margin:0 0 10px}
.twin table{table-layout:auto;width:auto;min-width:60%}
.twin td,.twin th{padding:5px 12px;white-space:nowrap;font-size:13px}
.twin td.side{white-space:normal;min-width:190px;max-width:300px}
.twin td.num{font-variant-numeric:tabular-nums;font-weight:600;text-align:right}
.twin th{text-align:right}.twin th.side{text-align:left}
.twin tr.items td{border-bottom:0;padding-bottom:0;color:var(--muted);font-size:12px;text-align:right;font-weight:400;white-space:normal;max-width:130px}
.twin tr.items td.side{text-align:left}
.shot img{max-width:100%;border:1px solid var(--line);border-radius:4px;display:block}
.shot+.minor{margin-top:8px}
.judge{border-top:1px solid var(--line);padding-top:9px;margin-top:4px}
"""
MAX_VALUES = 10
TURNED = {"rot90": "旋转 90°", "rot180": "旋转 180°", "rot270": "旋转 270°", "flipH": "左右镜像", "flipV": "上下镜像", "transpose": "旋转加镜像", "transverse": "旋转加镜像"}


def _picture(folder, name):
    path = os.path.join(folder, name or "")
    if not name or not os.path.isfile(path):
        return ""
    with open(path, "rb") as fh:
        return "data:image/png;base64," + base64.b64encode(fh.read()).decode("ascii")


def _twin(example, tag_a, tag_b, h):
    values = example["values"][:MAX_VALUES]
    more = len(example["values"]) - len(values)
    rows = []
    for tag, place, label, items in ((tag_a, example["placeA"], example["labelA"], example["itemsA"]), (tag_b, example["placeB"], example["labelB"], example["itemsB"])):
        items = items[:MAX_VALUES]
        if any(items):
            rows.append('<tr class="items"><td class="side"></td>' + "".join(f"<td>{h(x)[:60]}</td>" for x in items) + ("<td></td>" if more else "") + "</tr>")
        rows.append(f'<tr><td class="side">{h(tag)}<div class="minor">{h(place)}{("：" + h(label)) if label else ""}</div></td>'
                    + "".join(f'<td class="num">{h(v)}</td>' for v in values) + (f'<td class="minor">还有 {more} 个</td>' if more else "") + "</tr>")
    return f'<div class="twin"><table><tbody>{"".join(rows)}</tbody></table></div>'


def render(data, verdicts, tools):
    """tools: the pieces of the single-paper report (h, table, style, sev_tag, sev_colors, muted, verdict_colors, verdict_names, disclaimer, now)."""
    h, table = tools["h"], tools["table"]
    vmap = {v.get("id"): v for v in verdicts.get("verdicts", []) if isinstance(v, dict)}
    papers = data.get("papers") or []
    tag = {p["number"]: f"论文 {p['number']}" for p in papers}
    findings = data.get("findings") or []
    main = [f for f in findings if f["severity"] != "info"]
    listed = [f for f in findings if f["severity"] == "info"]
    counts = {s: sum(f["severity"] == s for f in findings) for s in ("high", "medium", "low")}
    judged = [v for v in vmap.values() if v.get("verdict") and any(f["id"] == v.get("id") for f in findings)]
    if judged:
        line = "判读后：" + " · ".join(f"{name} {sum(v['verdict'] == name for v in judged)}" for name in tools["verdict_names"])
        left = sum(1 for f in main if not vmap.get(f["id"], {}).get("verdict"))
        line += f" · 未判读 {left}" if left else ""
    else:
        line = "没有发现两篇之间重复的数据或图片。" if not findings else "模型尚未判读，以下只是脚本筛出的信号，不是结论。"
    overall = str(verdicts.get("overallAssessment") or "").strip()
    nums = "".join(f'<div><b style="color:{tools["sev_colors"][s][0] if counts[s] else tools["muted"]}">{counts[s]}</b><span>{tools["sev_tag"][s]}</span></div>' for s in counts)

    paper_rows = []
    for p in papers:
        gaps = "".join(f'<div class="minor">{h(g)}</div>' for g in p.get("gaps") or [])
        images = "没有比" if p.get("images") is None else str(p["images"])
        paper_rows.append(f"<tr><td>{tag[p['number']]}</td><td>{h(p['name'])}{gaps}</td><td>{p['tables']}</td><td>{images}</td></tr>")
    pair_rows = []
    for p in data.get("pairs") or []:
        a, b = p["papers"]
        cited = [f"论文 {x} 引用了论文 {y}" for x, y, yes in ((a, b, p["cites"][0]), (b, a, p["cites"][1])) if yes]
        shared = p.get("sharedSentences") or 0
        text = f"{shared} 句逐字相同" + (f"（占较短一篇的 {round(p['sharedSentenceShare'] * 100)}%）" if shared else "")
        text += '<div class="minor">像是同一篇的两个版本，或小论文收进了学位论文</div>' if p.get("sameManuscript") else ""
        pair_rows.append(f"<tr><td>{tag[a]} 和 {tag[b]}</td><td>{'；'.join(cited) or '没有找到互相引用'}</td><td>{text}</td><td>{p['tableSignals']}</td><td>{p['imageSignals']}</td></tr>")

    cases = []
    for f in main:
        v = vmap.get(f["id"], {})
        stat = f.get("stat") or {}
        names = [tag.get(n, "") for n in f["papers"]]
        body = ""
        if f["type"] == "cross_table_overlap":
            body = "".join(_twin(x, names[0], names[1], h) for x in stat.get("examples") or [])
            hidden = (stat.get("runs") or 0) - len(stat.get("examples") or [])
            body += (f'<p class="minor">共 {stat["sharedValues"]} 个数相同，占{names[0]} 这张表的 {round(stat["shareA"] * 100)}%、{names[1]} 这张表的 {round(stat["shareB"] * 100)}%'
                     + (f"；另有 {hidden} 段没有列出" if hidden > 0 else "") + "。</p>")
        else:
            src = _picture(data.get("imageDir") or "", stat.get("preview"))
            body = f'<div class="shot"><img alt="两篇论文里的对应图块" src="{src}"></div>' if src else ""
            if src and stat.get("transform") in TURNED:
                body += f'<p class="minor">两张原图相差：{TURNED[stat["transform"]]}。上面右边一张已经转到同一方向。</p>'
            context = "<br>".join(f"{tag.get(x['paper'], '')}：{h(x['context'])}" for x in stat.get("files") or [] if x.get("context"))
            body += f'<p class="minor">{context}</p>' if context else ""
        verdict = str(v.get("verdict") or "未判读")
        judge = (f'<div class="judge"><span class="verdict" style="color:{tools["verdict_colors"].get(v.get("verdict") or "", tools["muted"])}">{h(verdict)}</span>'
                 + (f' <span class="comment">{h(v["comment"])}</span>' if v.get("comment") else "") + "</div>")
        cases.append(f'<div class="case {f["severity"]}" id="{h(f["id"])}"><span class="tag {f["severity"]}">{tools["sev_tag"][f["severity"]]}</span> <span class="fid">{h(f["id"])}</span>'
                     f'<div class="where">{h(f["location"])}</div><p class="why">{h(f["explanation"])}</p>{body}{judge}</div>')
    sections = [
        '<section class="block"><h2>比了哪几篇</h2>' + table([("", "12%"), ("文件", ""), ("读到的表", "12%"), ("图片", "10%")], paper_rows, "papers") + "</section>",
        '<section class="block"><h2>两两对照</h2>' + table([("", "20%"), ("引用", ""), ("正文", "28%"), ("表格信号", "11%"), ("图片信号", "11%")], pair_rows, "pairs") + "</section>",
        "<section class=\"block\"><h2>两篇里都出现的数据和图片<small>先看名目对不上的</small></h2>" + ("".join(cases) or '<p class="lead">没有需要复核的信号。</p>') + "</section>"]
    if listed:
        rows = [f"<tr><td class=\"fid\">{h(f['id'])}</td><td>{h(f['location'])}</td><td>{h(vmap.get(f['id'], {}).get('comment') or f['explanation'])}</td></tr>" for f in listed]
        sections.append(f'<section class="block"><h2>列出备查（{len(listed)} 条）<small>通常属正常</small></h2>' + table([("ID", "13%"), ("位置", "42%"), ("说明", "")], rows) + "</section>")
    notes = ["数字只比表格里逐位相同的，改过小数位、换算过单位的比不出来。图片能认出原样使用、重新保存、缩放和加了白边的，照片类还能认出旋转和镜像；"
             "换了配色、只截取一部分的图表认不出来。"]
    if data.get("stats", {}).get("imageNote"):
        notes.append(data["stats"]["imageNote"] + "。")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>geng-skills 多篇互查报告</title>
<style>{tools['style']}{EXTRA_STYLE}</style></head><body><main class="page">
<div class="eyebrow">geng-skills · 多篇互查报告</div>
<h1>{len(papers)} 篇论文之间的重复数据和图片</h1>
<div class="meta"><span>生成时间 <b>{h(tools['now'])}</b></span></div>
<section class="hero">
<div class="counts"><div class="label">脚本筛出的信号</div><div class="nums">{nums}</div></div>
<div class="side"><p class="verdict-line{'' if judged or not findings else ' pending'}">{h(line)}</p>
<p class="overall{'' if overall else ' empty'}"><b>整体结论：</b>{h(overall or '（模型尚未写整体结论）')}</p></div>
</section>
{''.join(sections)}
<footer class="closing">{''.join(f'<p>{h(n)}</p>' for n in notes)}<p>{h(tools['disclaimer'])}</p><p>geng-skills · 灵感来自"耿同学"的学术打假 · 开源工具</p></footer>
</main></body></html>
"""
