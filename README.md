<div align="center">

<img src="docs/assets/banner-zh.gif" alt="geng-skills：论文投稿前的科研诚信自检" width="100%" />

<h3>在被别人打假之前，先用同样的方法检查自己的论文</h3>

<p>投稿前科研诚信自检 Skill：读 LaTeX / Word / PDF 论文，做数据取证、p 值重算、参考文献与对比方法核查、图像近重复检测，<br/>
<b>脚本只筛信号，AI 模型负责判读</b>，最后导出一份 PDF 报告。</p>

[![Stars](https://img.shields.io/github/stars/HoneyMeta/geng-skills?style=flat-square&logo=github&color=yellow)](https://github.com/HoneyMeta/geng-skills/stargazers)
[![Release](https://img.shields.io/github/v/release/HoneyMeta/geng-skills?style=flat-square&color=blue)](https://github.com/HoneyMeta/geng-skills/releases)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)](requirements.txt)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-Claude%20Code%20%7C%20Codex%20%7C%20OpenCode-10B981?style=flat-square)](SKILL.md)
[![License](https://img.shields.io/github/license/HoneyMeta/geng-skills?style=flat-square)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/HoneyMeta/geng-skills?style=flat-square)](https://github.com/HoneyMeta/geng-skills/commits)

**中文** · [English](README_EN.md) · [Gitee 镜像](https://gitee.com/honeymeta/geng-skills)

[安装](#-安装) · [使用](#-使用) · [能查什么](#-能查什么) · [检查项一览](#-检查项一览) · [限制](#️-限制)

</div>

> [!TIP]
> **v1.12「几篇一起查」**：把自己的几篇论文（或学位论文和小论文）放在一起比，找出两篇里都出现的同一串数据、同一张图。
> 同一串数在两篇里挂着不同的名目，或者照片转了方向、曲线图重新保存后又用了一次，都会并排列出来。只比你给的这几篇，比对在本地完成。
> [效果图 →](#几篇论文放在一起查)
>
> v1.11：PDF 论文直接查，写明页码，另存一份带高亮的批注版 PDF；行列对不齐的表格不硬猜，单独列出来并截图让 AI 看。
> v1.10：改完再查一遍，报告写明哪些信号不再出现、哪些还在、哪些变了；`.doc`、`.wps`、`.rtf`、`.odt` 可以直接检查。
> v1.9：报告重新排版，开头是风险个数和判读进度；Word 论文另有批注版副本，每条信号挂在原文对应位置。
> v1.8：临床表和实验表少报假警（88 篇公开论文实测，高风险 49 → 11 篇）。
> v1.7：正文数字不参与末位检验；没写自由度的 t / χ²、一般资料表、回归表与方差分析表。
> v1.6：置信区间与 P 值、显著性星号、相关矩阵、效应量与 F 值；参考文献与图片里的 AI 工具痕迹。

> 灵感来自["耿同学"的学术打假](https://zhuanlan.zhihu.com/p/2040725903106385012)。
> "耿"既是致敬，也取**耿直**之意。本工具面向作者本人自查，**不教任何人掩盖造假**。

<p align="center">
  <img src="docs/assets/architecture-zh.webp" alt="geng-skills 工作流程：输入 → 确定性脚本筛信号 → AI 模型判读 → PDF 报告" width="100%" />
</p>

## 📸 报告示例

![geng-skills 检测报告示例](docs/assets/sample-report.png?v=20261220)

> 上图是 PDF 报告的前两页，来自仓库里的测试稿 [testdoc/clinical_paper.docx](testdoc/clinical_paper.docx)（故意埋了表格算错、编号重复、
> 虚构参考文献等问题）。开头是脚本筛出的信号个数、模型判读进度和整体结论；接着是七类检查的概览（"未检查"和"未发现"分开写）；
> 然后是逐条信号：说明、关键数字、模型判读，判读为"可解释"的单列在后面。
> Word 论文还会得到一份批注版副本，同样的信号挂在原文对应位置。

PDF 论文的批注版用高亮标出对应的数字和句子，点开就是说明（橙色为中风险，黄色为低风险，红色为高风险）：

![批注版 PDF 示例](docs/assets/annotated-pdf.png)

> 同一份测试稿用 Word 导出的 [testdoc/clinical_paper.pdf](testdoc/clinical_paper.pdf)，查出的信号和 Word 版完全相同。

### 几篇论文放在一起查

单看一篇没有问题，放在一起才看得出来：

![多篇互查报告示例](docs/assets/cross-report.png)

> 来自 [testdoc/cross](testdoc/cross) 里的两篇虚构论文：一张组织照片转了 180° 后换了器官和组别，一列均值和标准差换了指标名。
> 还有一条是重新保存过的生存曲线，图里没有截到。

## 📦 安装

本 skill 面向 AI 编程助手（Claude Code / Codex / OpenCode / Cursor / GitHub Copilot 等）。直接对你的 AI 说：

> **安装 https://github.com/HoneyMeta/geng-skills 这个技能**

国内连 GitHub 不稳定时，把地址换成 Gitee 镜像（内容与 GitHub 同步）：**安装 https://gitee.com/honeymeta/geng-skills 这个技能**。

AI 会把本仓库拉取到它的 skills 目录，装好后重启客户端即可生效。
也可以手动用通用的 skills 安装器：`npx skills add HoneyMeta/geng-skills`。

可选增强依赖（图片处理与近重复检测 + PDF 报告 + PDF 矢量图预览）：

```bash
pip install -r requirements.txt   # Pillow（图片）、reportlab（PDF）、python-docx（批注版）、PyMuPDF（检查 PDF 论文时必需）；其余缺失会自动降级
```
> 数据与文本检查零依赖即可运行（Python 3.9+，docx 用标准库解析）。

## 🚀 使用

安装后，把论文（`.docx` / `.doc` / `.wps` / `.pdf` / `.tex` / LaTeX 工程目录）交给 AI，然后说：

> **使用 geng-skills 这个技能** 检查我这篇论文有没有数据/图像造假风险

AI 会按技能流程自动：抽数据跑取证统计、重算正文 p 值、检查参考文献 → 核对对比方法（找被引原文对数值）→ 抽图片、跑近重复检测并用视觉判读 PS 痕迹 → 生成 PDF 报告。
Word 论文还会多一份批注版副本 `论文.geng-comments.docx`，在 Word 里打开就能看到每条信号挂在哪个单元格、哪句话上（原文件不会被改动）。
PDF 论文得到的是 `论文.geng-comments.pdf`。有 LaTeX 或 Word 原稿时请给原稿：PDF 里没有表格结构，行列是按位置拼出来的，查得不如原稿全。

按报告改完以后，再查一遍：

> **使用 geng-skills 再查一遍修改稿 论文v2.docx，和上次的结果比一比**

报告会写明哪些信号不再出现、仍在、数字变了、新出现，没变的沿用上次判读。“不再出现”只说明脚本这次没有检出，
请确认是对照原始数据改正的，而不是改了写法或删掉了内容。

想看几篇论文之间有没有重复的数据和图片（投稿前和自己以前的论文比、学位论文和小论文比、课题组内部自查）：

> **使用 geng-skills 把 papers 文件夹里的几篇论文放在一起查，看看有没有重复用的数据和图片**

学位论文收了自己的小论文、后一篇沿用前一篇的基线，都是正常的重复。两篇之间有引用的，脚本会降低风险等级；有没有写明来源、算不算问题，由 AI 逐条判断并说明理由。

有原始数据（Excel / CSV）的话，一起给它：

> **使用 geng-skills 检查这篇论文，原始数据在 data/raw.xlsx**

想顺便核对参考文献是否真实存在、有没有引用已撤稿论文，可以说：

> **使用 geng-skills 检查这篇论文，并联网核对参考文献**

联网核对时，AI 会用它自己的检索工具逐条查可疑的参考文献（出版社页面、DOI、arXiv、CNKI、百度学术等），
判读为"已核实 / 题录有误 / 查无此文（疑似虚构）/ 引用内容与文献不符 / 无法核实"，"已核实"必须附它实际打开过的链接；
加 `--verify-refs` 时脚本还会把 DOI 和条目文字发送到 Crossref 公共 API。不说就不会联网。

想让它把对比实验里引用的方法逐个拿原文核对，可以说：

> **使用 geng-skills 检查这篇论文，并联网核对对比方法的原文**

这会把被引对比方法的 arXiv 编号 / DOI / 标题发送到 arXiv、OpenAlex、Crossref，取回能公开获取的原文，
并访问文中的代码/数据链接（含 GitHub API）。不联网时，AI 也会用档案里的检索链接和它自己的检索能力去核对。

<details>
<summary>手动运行底层脚本（一般无需，AI 会自动调用）</summary>

```bash
# 1) 数据取证 + p 值重算 + 参考文献检查（--verify-refs 时联网核对 DOI/撤稿）
python scripts/geng_check.py data   --input paper.tex  --out findings.json [--verify-refs]
# 2) 抽取图片（之后由 AI 看图判读）
python scripts/geng_check.py images --input paper.docx --out-dir extracted_images --contact-sheet
# 1b) 同时检查原始数据（可重复）
python scripts/geng_check.py data   --input paper.docx --out findings.json --data-file raw.xlsx
#     参考文献离线核查档案自动写到 findings.references.json；复现旧报告时可加 --today 2026-12-08
# 1c) 对比方法核查：联网取回被引原文（档案在 findings.baselines.json，原文在 baseline_sources/）
python scripts/geng_check.py data   --input paper.tex  --out findings.json --fetch-baselines [--max-baseline-papers 30]
# 1d) 改完再查：和上次的结果对比，没变的信号沿用上次判读
python scripts/geng_check.py data   --input paper_v2.docx --out findings2.json --previous findings.json --previous-verdicts verdicts.json
# 3) GRIM / GRIMMER / SPRITE-lite（按需）
python scripts/geng_check.py grim   --mean 3.45 --n 20 --decimals 2          # 多题量表加 --items 5
python scripts/geng_check.py grimmer --mean 3.00 --sd 0.85 --n 5 --decimals 2
python scripts/geng_check.py sprite --mean 2.0 --sd 3.0 --n 20 --min 1 --max 7
# 4) 生成报告（合并 AI 判读 verdicts.json）
python scripts/geng_check.py report --findings findings.json --verdicts verdicts.json --out report.pdf --input paper.docx
#    另写批注版 paper.geng-comments.docx；原文是 PDF 时为 .geng-comments.pdf（不要可加 --no-annotate）
# 5) 几篇论文互查（可以混用各种格式，也可以给文件夹；--no-images 只比数字），报告是网页版
python scripts/geng_check.py cross  paper1.docx paper2.pdf thesis.docx --out cross.json
python scripts/geng_check.py report --findings cross.json --verdicts cross_verdicts.json --out cross_report.html
```
</details>

完整工作流、判读尺度与各检查项含义见 [SKILL.md](SKILL.md) 与 [references/](references/)。

## ✨ 能查什么

支持 **LaTeX**（`.tex` / 工程目录）、**Word**（`.docx`）与 **PDF**（v1.11），从以下几个方向检查常见问题信号，最终导出 **PDF 报告**：

- **数值数据异常**：末位数字分布、Benford 定律、完美等差数列、重复数据块、重复行、GRIM 均值自洽、SPRITE-lite 标准差可能性。
  v1.7 起只查表格和原始数据：正文里的章节号、年份、超参数不是测量值，不再参与末位数字和 Benford；整张表一半以上的数末位相同
  （"末尾全是 5"）单独检验。重复行、重复数据块带上行标签和表头——同一方法出现在主表和消融表、各表相同的样本数 / Support 列只列为 info。
  v1.8 起重复片段要有足够的有效数字才报，小整数、类别编码、取整 P 值的重复只计数。
- **数字前后一致**（v1.3 新增）：正文里 `M = 3.47, SD = 1.20, n = 20` 这类报告，如果上下文说明是量表/评分/计数这类整数数据，
  自动做 **GRIM + GRIMMER**（均值和标准差能否由整数数据得到）；正文引用表格的数字与表格**相邻两位对调**（95.3 写成 93.5）会被指出。
- **原始数据文件**（v1.3 新增）：把论文背后的 `.xlsx` / `.csv` 用 `--data-file` 一起交给它，逐列查末位数字、Benford、
  重复行、完全相同的两列、重复数据片段；编号列、量表答案这类天然会重复的数据有专门的防误报规则。
- **报告的统计量**（v1.2 新增）：正文里 `t(28) = 2.20, p = .036` 这类结果按统计量和自由度**重算 p 值**（类似 statcheck），
  对不上就报，显著性结论反转的标为高风险；还会提示 p 值在 0.05 下方异常堆积（p-hacking 弱信号）。支持中文全角写法和 LaTeX 写法。
- **表格算术与两组比较表**（v1.5 新增）：`24(51.1)` 这类 n(%) 按该组 n 算不出来、合计行/列不等于各项之和、均值行算不上、
  正文"共 120 例……两组各 45 例"加起来不等于总数；两组比较表（均值 ± SD 或 n(%)）按汇总数据**重算 t（Student/Welch）和 χ²（含 Yates 校正）**，
  报告值落在所有合理读法之外才报，改变显著性结论的标为高风险；`±` 后面其实是标准误时会单独提示。另有自由度超过样本量的检查和**样本量台账**
  （全文每个 n 及所在句子，供 AI 对照摘要、方法、结果、表头）。
- **区间、星号与效应量**（v1.6 新增）：OR / HR / RR 的点估计、95% 置信区间和 P 值互相决定——区间不含 1 却 P ≥ 0.05（或反过来）
  标为高风险，数值对不上、下限大于上限、点估计在区间外也会指出（正文和“OR (95% CI)”表格都查）。表注定义了星号的表格里，
  星号要和 P 列、`系数 (标准误)` 或相关系数 + N 重算的 p 对得上；相关矩阵 |r| > 1、对角线不是 1、对称位置不同会被指出；
  同一句里的偏 η²、R² 要和 `F(df1, df2)` 对得上。`t = 2.20, df = 28`、`F2,57 = 3.15`、`r = .45, n = 30` 这类写法也会重算 p。
- **没写自由度的检验、一般资料表、回归与方差分析表**（v1.7 新增）：`（t=3.462，P=0.001）`、`（χ2=4.865，P=0.027）` 这种中文期刊最常见、
  不写自由度的写法，按所有可能的自由度给出 P 的上下界，落在界外才报，怎么取自由度都不显著却报显著为高风险；表格里单独的 t / χ² 列同样处理。
  一般资料表认得 `t/χ2值`、`统计值` 行、`18/42`（男/女、有/无）人数，性别、文化程度这类多类别变量按 k−1 个自由度重算 χ²。
  Logistic / Cox / 线性回归表逐行用 B 和 SE 重算 Wald、t、OR、95%CI 和 P；方差分析表核对 MS = SS/df、F = MS/MS误差、P 和单因素表的总计。
- **AI 工具痕迹**（v1.6 新增）：参考文献里带 `utm_source=chatgpt.com`、`oaicite`、`turn0search3` 的条目单独标出并优先核对
  （AI 检索后直接粘贴的条目最容易出错或不存在）；正文残留这类标记也会提示。图片元数据里带 AI 生成标记的
  （IPTC `trainedAlgorithmicMedia`、C2PA、Stable Diffusion / ComfyUI 生成参数）列在 `generatorMarkedImages`——没有标记什么也说明不了。
- **参考文献核查**（v1.5 新增）：离线查出年份晚于今天、页码倒置、DOI 格式错误、**DOI 前缀与刊物出版社不符**（IEEE 期刊配了 Elsevier 的 DOI）、
  arXiv 编号与年份矛盾、作者–年份引用（`Smith et al. (2021)`、`张三等（2021）`）在文献列表里找不到或年份不对；
  脚本给每条文献排好核对优先级和检索链接，**AI 逐条联网核对**是否真实存在、题录是否正确、引用内容是否属实。
- **图表编号**（v1.5 新增，排版类）：正文提到不存在的图表、图表编号重复或跳号、从未被引用的图表、Word 里"错误！未找到引用源"、
  LaTeX 未定义或重复的 `\label`。报告里单独成节，不算诚信信号。
- **文本与参考文献**（v1.2 新增）：洗稿工具留下的"扭曲短语"（如 profound learning = deep learning）、正文引用编号超出参考文献列表、
  从未被引用或重复的条目；可选 `--verify-refs` 联网到 Crossref 核对 **DOI 是否存在、与标题是否相符、被引论文是否已撤稿**，
  用来发现 AI 幻觉生成的虚构引用。
- **对比方法核查**（v1.4 新增）：对比表里**加粗却不是最优**的数、P/R/F1 自相矛盾、准确率超过 100%、同一基线在两张表数值不同、
  正文"提升了 3.2 个百分点"在表里**算不出来**；脚本把每个对比方法、它引用的文献、数据集描述和代码链接整理成档案，
  **AI 亲自检索被引的原文**，核对基线数值是否被压低、引用是否张冠李戴、文献是否虚构。
  可选 `--fetch-baselines` 联网到 arXiv / OpenAlex / Crossref 自动取回原文（arXiv HTML/PDF、开放获取 PDF），
  逐个查本文报的数在原文里有没有，并检查文中的代码/数据链接能否打开。
- **几篇论文互查**（v1.12 新增）：两篇以上的论文放在一起，找出表格里逐位相同的一串数（行变成列也认得，标准差单独比）和相同的图片。
  重点看**名目对不对得上**：同一串数在一篇里叫 TNF-α、在另一篇里叫 IL-1β，标为高风险；名目相同的多半是同一次实验，提醒写明来源；
  引用的基线、样本数、同一篇的两个版本只列出备查。照片类能认出缩放、重新保存、旋转、镜像；折线图、柱状图、热图能认出换了格式、大小或边距的。
- **图像 PS 痕迹**：抽取全部图片 + sha1 完全重复 + "一图多用"引用计数 + **感知哈希近重复检测**（v1.2 新增：
  把拼图切成子图，能发现缩放、重新保存、旋转、镜像后再用的子图，并生成并排对照图）+ 缩略图拼版，
  最终由 **AI 模型用视觉能力**判读复制重用、拼接、克隆/涂抹等痕迹。v1.7 切分子图改用 Pillow 的 C 实现，一百多张图的文档快约 3 倍。

> 设计哲学（与 [ai-check-skills](https://github.com/HoneyMeta/ai-check-skills) 一致）：
> **确定性脚本只筛信号，AI 模型负责判读**，以避免误报。脚本不下"造假"结论。

## 🧭 为什么是 skill 而不是普通脚本

耿同学的工作流本质就是"**确定性统计/查重筛信号 + 人判断**"。这与 AI agent skill 的范式完全吻合：
脚本抽数据、跑统计、抽图片 → 模型判读（含看图）→ 生成报告。把它产品化、前置到投稿前，就是本 skill。

## 📋 检查项一览

| 方向 | 检查 | 信号 |
|---|---|---|
| 数据 | 末位数字均匀性 | 逐列卡方偏离；整张表一半以上的数末位相同（如 2400 个末位全 5）用精确二项检验；正文数字不参与（v1.7） |
| 数据 | Benford 首位数字 | 跨数量级的单列数据（n ≥ 50）首位偏离 |
| 数据 | 等差数列 | 测量列呈完美线性 |
| 数据 | 重复数据块 / 行 | 跨样本复制粘贴（"均值 ± SD"中的 SD 也参与比对）；同一方法跨表、计数列相同只列为 info（v1.7）；小整数、编码、取整 P 值的重复只计数（v1.8） |
| 数据 | 小数位异常不一致 | 同列精度混杂（弱信号） |
| 数据 | GRIM | 报告均值数学上不可能（支持多题量表） |
| 数据 | SPRITE-lite | 有界数据的报告标准差超理论上界 |
| 一致性 | 正文 GRIM / GRIMMER | 整数数据（量表/计数）报告的均值、标准差与 n 数学上不可能（所有读法都试过才报） |
| 一致性 | 正文与表格 | 提到表格的句子里的数字在表里找不到，表里却有相邻两位对调的数 |
| 原始数据 | xlsx / csv | 末位数字（只查取值范围够宽的列）、Benford、含小数的重复行、完全相同的两列、连续数据里的重复片段 |
| 统计量 | p 值重算 | t / F / r / χ2 / z 的报告 p 值与统计量、自由度不符；显著性反转为高风险 |
| 统计量 | p 值堆积 | 精确 p 值在 0.04–0.05 明显多于 0.03–0.04（弱信号） |
| 文本 | 扭曲短语 | 洗稿工具把术语换成字面同义词（profound learning、irregular woodland…） |
| 参考文献 | 编号与列表 | 引用编号超出列表、条目从未被引用、重复条目、LaTeX 未定义的 `\cite`；`[0, 6]`、"范围为[1, 100]"不算引用（v1.7） |
| 参考文献 | 联网核对（可选） | DOI 不存在 / 与标题不符、被引论文已撤稿或有关注声明 |
| 参考文献 | 题录自洽（v1.5） | 年份晚于今天、页码倒置、DOI 格式错误、DOI 前缀与出版社不符、arXiv 编号与年份矛盾 |
| 参考文献 | 作者–年份引用（v1.5） | 正文 `Smith et al. (2021)` / `张三等（2021）` 在文献列表里找不到，或年份对不上 |
| 参考文献 | AI 逐条核对（v1.5） | 已核实 / 题录有误 / 查无此文（疑似虚构）/ 引用内容与文献不符 / 无法核实，"已核实"必须附链接 |
| 表格算术（v1.5） | n(%) 与 n | 百分比按该组 n 算不出来（给出能成立的 n）；没有更小的分母能解释的同表 ≥3 处为高风险，都能解释的为低风险（v1.8） |
| 表格算术（v1.5） | 合计 / 均值 | 合计行或列 ≠ 各项之和（多选题、构成比不足 100 的已排除）、均值行 ≠ 各项均值 |
| 表格算术（v1.5） | 分组人数 | 正文男/女、各组人数之和 ≠ 总数（写了剔除/失访的不查） |
| 统计量（v1.5） | 两组比较表 | 均值 ± SD + 两组 n 重算 t、2×2 计数重算 χ²，所有读法都对不上才报；按标准误才对得上另行提示 |
| 统计量（v1.5） | 自由度与样本量 | `t(df)`、`F(df1, df2)` 的自由度超过全文最大样本量 |
| 统计量（v1.6） | 置信区间与 P | OR / HR / RR 的区间与 P 值矛盾（区间含不含 1 与是否显著相反为高风险）、区间不成立、点估计偏离区间中心 |
| 统计量（v1.6） | 显著性星号 | 表注定义了星号时，星号与 P 列、系数/标准误（N ≥ 100）、相关系数 + N 重算的 p 不符；同表 ≥3 处为高风险 |
| 统计量（v1.6） | 相关矩阵 | |r| > 1、对角线不是 1、对称位置的值不同 |
| 统计量（v1.6） | 效应量 | 偏 η²、R² 与同一句的 F(df1, df2) 不符 |
| 统计量（v1.7） | 没写自由度 | `t=3.462，P=0.001`、`χ2=4.865，P=0.027` 的 P 落在所有自由度给出的上下界之外；怎么取都不显著却报显著为高风险；表格的 t / χ² 列同样处理 |
| 统计量（v1.7） | 一般资料表 | `t/χ2值`、`统计值` 行，`18/42` 人数，多类别变量按 k−1 自由度重算 χ² |
| 统计量（v1.7） | 回归表 | Wald=(B/SE)²、t=B/SE、OR=e^B、95%CI=exp(B±1.96·SE)、P；显著性反转或同表 ≥3 行为高风险 |
| 统计量（v1.7） | 方差分析表 | MS=SS/df、F=MS/MS误差、P，单因素表的总计 SS 与 df；响应面表（v1.8）；只列效应行、没有误差行的表只核对 MS=SS/df（v1.9） |
| 参考文献（v1.6） | AI 工具痕迹 | 条目里有 `utm_source=chatgpt.com`、`oaicite`、`turn0search3` 等，必定优先核对；正文残留另行提示 |
| 排版（v1.5） | 图表编号 | 引用了不存在的图表、编号重复/跳号、从未被引用、"错误！未找到引用源"、LaTeX 未定义/重复的 label |
| 对比方法 | 对比表 | 加粗却不是本列最优、F1 不在 P/R 之间、有界指标超过 100%、同一基线跨表数值不同 |
| 对比方法 | 提升幅度 | 正文"提升 3.2 个百分点 / improves by 3.2%"与表中任何一对数（绝对差、相对变化）都对不上 |
| 对比方法 | 联网核对原文（可选） | 基线数值在原文找不到或与原文不同（报得更差为高风险）、原文没有该方法名、被引文献查无此文、本文结果出现在被引文献里、代码/数据链接失效 |
| 对比方法 | AI 核查 | 原文同设置下的数值、设置是否可比、遗漏更强的公认结果、不公平比较、数据集统计与原始数据集不符 |
| 图像 | 完全重复文件 | sha1 一致（脚本自动） |
| 图像 | 一图多用 | 同一图片文件在文中插入多次（脚本自动，docx 靠引用计数） |
| 图像 | 近重复子图 | 感知哈希，覆盖缩放、重存、裁进拼图、旋转、镜像（脚本自动，需看图确认） |
| 图像 | 复制/拼接/克隆/涂抹 | AI 视觉判读 |
| 图像（v1.6） | AI 生成标记 | 元数据里的 IPTC `trainedAlgorithmicMedia`、C2PA、Stable Diffusion / ComfyUI 参数、生成器软件名（没有标记不说明什么） |
| 多篇互查（v1.12） | 表格数据 | 两篇的表里有逐位相同的一串数：名目不同为高风险；名目相同为中或低风险；引用的基线、样本数、同一篇的两个版本只列出备查 |
| 多篇互查（v1.12） | 图片 | 同一图片文件；照片缩放、裁剪、重新保存（中风险）、旋转或镜像后再用（高风险）；图表换格式、大小、边距后再用（中风险） |

## 📤 输出

- `findings.json` — 数据、统计量、表格算术、数字一致性、文本与参考文献、图表编号、原始数据文件、对比方法的信号
  （type / severity / location / stat / explanation），以及样本量台账 `sampleSizes`；加 `--previous` 时每条信号带 `previous`（没变 / 变了 / 新出现），
  不再出现的和这次没查的在 `recheck` 里。
- `<原文件名>.converted.docx`（v1.10，仅旧格式原稿）— 从 `.doc` / `.wps` / `.rtf` / `.odt` 转出来的副本，检查和批注都基于它。
  PDF 论文（v1.11）也会生成这份副本，方便核对脚本把表格读成了什么样；批注写在 PDF 上。
- `<原文件名>.unread_tables/`（v1.11，仅 PDF）— 没读成的表格截图。这些表脚本没有检查，由 AI 看图核对。
- `findings.references.json` — 参考文献核查档案：每条文献的解析结果、离线信号、引用它的正文句子、核对优先级、检索链接。
- `findings.baselines.json` — 对比方法档案：对比表、本文方法与各基线的数值、引用与对应文献、检索链接、数据集描述、代码/数据链接；
  加 `--fetch-baselines` 时还有原文解析结果与逐个数值的核对，原文文本在 `baseline_sources/`。
- `extracted_images/` + `manifest.json` — 全部图片、尺寸、sha1、引用次数、完全重复分组（`exactDuplicateFiles`）、
  一图多用（`reusedImages`）、近重复子图（`nearDuplicates`，附 `_near_dup_*.png` 对照图）、元数据带 AI 生成标记的图片（`generatorMarkedImages`）、缩略图拼版；
  LaTeX 的 PDF 矢量图另有 `*.preview.png`。
- `report.pdf`（或降级 `report.html`）— 信号个数与判读进度、整体结论、七类检查概览、逐条信号（说明 + 关键数字 + 模型判读）、
  判读为可解释的信号、对比方法核查、参考文献核查、图表编号（排版类）、图像判读、免责声明。
- `cross.json` 和 `cross_files/`（v1.12，仅多篇互查）— 每对论文的引用关系、相同句子数、重复的数据和图片，以及并排对照图 `_cross_*.png`；
  报告是单独的网页 `cross_report.html`，两篇的数字上下对齐，要 PDF 可以在浏览器里打印。
- `<原文件名>.geng-comments.docx`（v1.9，仅 Word 原文）— 批注版副本：每条信号是一条批注，挂在对应的单元格、句子、表题或参考文献条目上；
  判读为"可解释"的不批注；原文件不动。需要 `python-docx>=1.2`，没有时报告照常生成，只是提示未生成批注版。
- `<原文件名>.geng-comments.pdf`（v1.11，仅 PDF 原文）— 批注版副本：对应的数字、句子或条目加高亮，点开是同样的说明；原文件不动。

## ⚠️ 限制

- 图像和数据只在一篇之内、或你给的几篇之间比对，不和已发表的论文库比（那需要 ImageTwin、Proofig 等外部数据库）；
  篇内的近重复检测只看照片类子图，子图内部的局部克隆仍靠看图。
- 多篇互查的数字要逐位相同才算，改过小数位、换算过单位的比不出来；少于 4 个（整行整列为 3 个）、位数太少或等间隔的数不报。
  图表只有整张沿用时才认得出，换了配色、截取一部分、用同一批数据重画的认不出来；两篇的名目一个中文一个英文时，由 AI 判断是不是同一项。
  拿互不相关的公开论文两两比过：65 篇 Word 稿（2080 对，只有表格）和 28 篇 arXiv 论文（378 对，904 张图），没有误报；
  另画 270 张图表，各换 5 种方式保存，认出 82%；
  坐标轴相同、数据不同的图，810 对里有 6 对被当成同一张，所以图表信号请看对照图确认。
- “和上次相比”只比较两次脚本信号，不判断改得对不对；两版用的 geng-skills 版本不同时，信号增减也可能来自规则变化（报告会提示）。
- PDF 论文：没有文字层的扫描件不支持；没有横线的表只有列对得很齐、以数字为主时才读，纯文字表不读，没读成的都会列出来；
  上标形式的引用编号不用于引用核对。拿有 LaTeX 源码的 arXiv 论文逐行比对过表格：能比对的 22 篇里，16 篇读出来的数字行 95% 以上与源码一致，
  另外 6 篇在 41%–86%（有的是源码用了自定义宏比不上，有的是表格确实复杂）。所以 PDF 查出的信号请先对照原文。
- 旧格式要靠电脑上的 Word、WPS 或 LibreOffice 转换；WPS 的转换还没在装了 WPS 的电脑上实测。
- 依赖能从表格 / `tabular` 解析出数值；图片里的数据无法读取。
- 正文 GRIM/GRIMMER 只检查同一句写明 n、且上下文说明是整数数据的报告；正文与表格只比对相邻数字对调这类笔误。
- p 值重算覆盖正文写全统计量和自由度的检验、没写自由度的 t / χ²（只能按上下界核对，小的出入抓不到）、能认出两组和各组 n 的比较表、
  回归表和方差分析表；多组均值比较表、配对 t 检验的汇总表、只写 `p < 0.05` 的结果无法检查。
- 末位数字与 Benford 只查表格和原始数据文件，只写在正文里的数据不查。
- 参考文献解析对 GB/T 7714、APA、IEEE、Vancouver 常见格式是尽力而为；离线规则抓不到"格式完美但根本不存在"的文献，那要靠 AI 联网逐条核对。
- 联网核对只覆盖 Crossref 收录的文献；多数中文期刊、书籍、学位论文、网页查不到属正常，查不到≠不存在。
- 对比方法核查只覆盖能对应到参考文献的基线；付费墙论文、扫描版 PDF、只画在图里的结果脚本核对不了，要靠 AI 检索或作者核对；
  PDF 抽出的文本会丢表格结构，"与原文不同"必须看原文确认。
- 所有结论需人工/模型确认；本工具只提供线索与报告，**不构成造假认定**，也不对应任何官方检测系统。

## 📄 License

MIT
