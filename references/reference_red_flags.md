# 参考文献核查 · 判读参考（v1.5）

参考文献是论文里最容易"编"、也最容易被查的部分。审稿人、编辑和打假者常用的一招，就是挑几条文献去检索：
查无此文、DOI 指向别的文章、作者和年份对不上，都会让整篇论文的可信度大打折扣。
AI 写作工具编出来的文献尤其"像真的"——作者是常见名、题名贴合主题、刊名真实，只是这篇文章不存在。

本 skill 分两层：
1. **离线信号**（`data` 自动做，零依赖）：只看条目本身和正文，找自相矛盾之处。
2. **模型逐条核对**（SKILL 步骤 1d，需联网，先征得用户同意）：你用自己的检索工具去找原文，写 `referenceVerdicts`。

离线信号抓不到"格式完美但根本不存在"的文献，第 2 层才是关键。

---

## 1. 离线信号

| type | 含义 | 严重度 |
|---|---|---|
| `reference_year_implausible` | 出版年份晚于今天（标注 in press / 待刊 / forthcoming 的次年除外） | medium |
| `reference_pages_implausible` | 结束页小于起始页（`1123-35` 这类简写已补全后比较） | low |
| `reference_doi_malformed` | 标为 DOI 的内容不是 `10.xxxx/…` 格式 | medium |
| `reference_doi_publisher_mismatch` | 刊名属于某出版社（IEEE、ACM、Nature、Science、PNAS、PLOS、Frontiers、APS、JAMA、NEJM、Springer LNCS、MDPI、Elsevier 等），DOI 前缀却属于另一家 | medium |
| `reference_ai_tool_artifact` | 条目里有 AI 对话工具的痕迹：`utm_source=chatgpt.com`、`oaicite`、`turn0search3`、`chatgpt.com/share/`、`perplexity.ai/search`（v1.6） | medium，必定 verifyFirst |
| `reference_arxiv_inconsistent` | 条目年份早于 arXiv 编号的提交年份（low）；编号本身不可能存在，如月份 13、位数与年份不符、晚于今天（medium） | low / medium |
| `author_year_citation_unmatched` | 正文作者–年份引用（`Smith et al. (2021)`、`(Smith & Lee, 2021; Wang, 2019)`、`张三等（2021）`）在文献列表里找不到这个作者；全文 ≥5 处作者–年份引用且 ≥5 条可解析条目才查 | medium |
| `citation_year_mismatch` | 作者对得上，年份对不上 | low |

已有的 `citation_without_reference`、`reference_never_cited`、`duplicate_reference` 以及 `--verify-refs` 的 Crossref 检查不变，
见 [data_red_flags.md](data_red_flags.md) 第 12 节。

**判读要点**：
- 年份晚于今天：先确认用户给的"今天"（`findings.json` → `references.today`）。复现旧报告时用 `--today` 指定日期。
  预印本已接收但条目没写 in press 的，判"可解释"并建议补注。
- DOI 与出版社不符：先排除合作出版（如 IEEE/IET、Springer 代管的学会期刊）、会议论文集换了出版方、刊名只是缩写相似。
  真正的问题通常是 DOI 从另一条文献复制过来的——打开 doi.org 一看便知。
- arXiv 年份矛盾：条目写正式发表年份而 arXiv 编号更晚，是不可能的；条目写正式年份而 arXiv 编号更早，是正常的（先挂 arXiv 再发表）。
- 作者–年份引用找不到：先排除拼写变体（Mueller / Müller、中文拼音姓名的顺序）、团体作者、"et al." 后面接的是第二作者。

---

## 2. 档案（`<out>.references.json`）

```json
{
  "today": "2026-12-08", "kind": "plain|latex", "entryCount": 42, "parsedCount": 39,
  "withSignals": 3, "authorYearCitations": 0, "authorYearDocument": false, "verifyFirstCount": 23,
  "entries": [
    {"index": 7, "number": "7", "key": null, "raw": "…", "lang": "en|zh",
     "authors": ["Smith J", "Lee K"], "authorCount": 2, "year": 2021, "title": "…", "venue": "…",
     "volume": "12", "issue": "3", "pages": "45-67", "doi": "10.…", "arxivId": "", "url": "", "inPress": false, "parsed": true,
     "signals": ["reference_doi_publisher_mismatch"], "citedIn": ["正文中引用它的句子"],
     "priority": 6, "priorityRank": 1, "verifyFirst": true, "stockNames": false,
     "retrieval": {"doi": "https://doi.org/…", "crossref": "…", "scholar": "…", "baiduXueshu": "…", "cnki": "…（中文条目）"},
     "findingIds": ["data-0012"]}
  ]
}
```

`priority` 的来源：每个离线信号 +3；没有 DOI/arXiv/URL +2；近三年发表 +1；解析不出作者或年份 +2；作者全是示例/占位人名（Smith、Doe、张三、李四）+1。
条目 ≤40 条时全部 `verifyFirst=true`；多于 40 条时为有信号的条目加优先级前 20 条。

---

## 3. 模型逐条核对（步骤 1d）

**前提**：用户同意你联网检索。不同意就跳过本节，在整体结论里写"参考文献未逐条联网核对"。

对每条 `verifyFirst=true` 的条目：
1. **找一手来源**。先用 `retrieval.doi`（有 DOI 时）；再按题名检索：英文用 Crossref、Google Scholar、出版社/会议官网、arXiv、
   Semantic Scholar、OpenReview、ACL Anthology、CVF Open Access、PubMed；中文用 CNKI、万方、维普、百度学术、期刊官网。
   排行榜、博客、二手综述的转引不算一手来源。
2. **逐项比对**：作者（顺序、拼写）、题名、刊名/会议、年份、卷期、页码、DOI。记下不符的项。
3. **看引用是否属实**：读 `citedIn` 里的句子，对照原文摘要（能拿到全文时看正文）——正文说"X 等证明了 A"，原文真的证明了 A 吗？
4. **判读**：

| verdict | 什么时候用 | 建议 severity |
|---|---|---|
| `已核实` | 在一手来源找到这篇文献，题录基本一致（标点、大小写、缩写差异不算） | info |
| `题录有误` | 文献存在，但作者、年份、卷期页或 DOI 写错 | low；DOI 指向别的文章 medium |
| `查无此文（疑似虚构）` | 至少两个检索源都找不到；或 DOI 指向完全无关的文章且按题名也找不到；或刊物当年根本没有这一卷期 | high |
| `引用内容与文献不符` | 文献存在，但正文归给它的结论、数据或方法它并没有 | medium |
| `无法核实` | 检索不到但不能排除存在：内部报告、会议摘要集、未上网的中文图书和学位论文、标准、网页已失效 | info |

5. **写进 `verdicts.json`**：
```json
"referenceVerdicts": [
  {"ref": "[7] Smith J, Lee K. 2021", "verdict": "查无此文（疑似虚构）",
   "source": "https://search.crossref.org/…；https://scholar.google.com/…（实际检索过的链接）",
   "severity": "high", "comment": "Crossref、Google Scholar 按题名均无结果；所列 DOI 10.1016/j.xxx 指向一篇无关的化学论文。"}
]
```

**铁律**：
- `已核实` 的 `source` 必须是你**这一次实际打开过**的页面链接。凭记忆"这篇我知道"不算核实。
- 找不到就写 `无法核实` 或 `查无此文（疑似虚构）`，不要猜测"可能是哪篇"然后当作已核实。
- 不要把条目里的 DOI 链接本身当来源，除非你打开它看到了对应的文章。
- 只核对、不改写：建议作者怎么改写进 `comment`，不要替作者生成新的参考文献条目。

---

## 4. 常见的"编造文献"特征（排序参考，不单独作证据）

- 题名与论文主题贴合得过于完美，却在任何数据库都检索不到；
- 作者是常见名的组合，且与该领域的真实研究者对不上；
- 真实刊名 + 不存在的卷期（如某刊那年只出到第 6 期，条目写第 11 期），或页码超出该期实际页数；
- DOI 前缀属于别的出版社，或 DOI 指向完全不同领域的文章；
- arXiv 编号的年月与条目年份矛盾，或编号不存在；
- 一组相邻条目格式高度一致、都没有 DOI、都是近两三年的。

这些特征只能提高核对优先级，判读必须以检索结果为准。
