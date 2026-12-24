# 报告格式规范

`geng_check.py report` 合并 `findings.json`（脚本筛出的数据信号）与 `verdicts.json`（模型判读）
生成报告。优先 PDF（reportlab），无 reportlab 时降级 HTML。

## 版面（v1.10）

报告给作者自己看，先回答"有几处、判读到哪了"，再逐条给细节。HTML 与 PDF 用同一个视图模型（`report_view`），内容一致。

1. **抬头**：小字 `geng-skills · 论文诚信自检报告`，标题是文档名；下面一行生成时间与检测类型（旧格式原稿另写"原稿 用 Word 转成 .docx 检测"）。
2. **结论区**（左右两栏）：
   - 左：脚本筛出的高 / 中 / 低风险信号**个数**（来自 `findings.json` 的 `severityCounts`），没有总分；
   - 右第一行是判读进度：`判读后：确认问题 x · 需复核 y · 可解释 z`，有没判读的再加 `· 未判读 n`；
     一条都没判读时写"模型尚未判读，以下只是脚本筛出的信号，不是结论。"（橙色）；
   - 右第二行是整体结论（`verdicts.overallAssessment`）。
3. **各项检查概览**：七类检查各一行，写检查范围和结果。结果是"未发现"（查过、没有信号）、"未检查（原因）"（这次没有查，
   如没有识别出对比表、未做图像判读），或各风险的个数（如"高 1 · 中 3"）。七类：
   数据完整性、统计量与表格算术、参考文献、对比方法、文字痕迹、图表编号与交叉引用、图像。
   参考文献、对比方法、图像三类的计数含模型在 `referenceVerdicts` / `baselineVerdicts` / `imageVerdicts` 里给的风险。
   用了 `--previous` 时，这里多一节**和上次相比**（v1.10）：一行计数 `不再出现 a · 仍在 b · 数字变了 c · 新出现 d（· 本次没查 e）`，
   一句提醒（不再出现不等于改对了），不再出现的信号表 `信号 / 上次的说明 / 上次的判读`，以及"本次没查，不算已解决"表（写明缺哪个选项）。
   第 4、8 项里每条信号带"新出现 / 数字变了 / 仍在"标签；数字变了的写出上次的数字和判读；沿用的判读写成"需复核（沿用上次）"。
   判读进度后面加"（其中 n 条沿用上次）"。
4. **数据异常 + 模型判读**：三列 `信号 / 说明与数字 / 模型判读`。
   - 信号列：风险标签、中文类型名、位置（去掉文件名），小字 `id · type`；
   - 说明与数字：`explanation`，下面一行用中文写 2–4 个关键数字（`stat` 里的报告值、重算值、处数等），**不贴原始 JSON**；
   - 模型判读：确认问题（红）、需复核（橙）、可解释（灰）、未判读（灰），下面是判读说明；
   - 先按风险、再按判读（确认问题 → 需复核 → 未判读）排序；左边框按风险着色。
5. **已判读为可解释**：判读为"可解释"的信号移到这里，一张三列小表 `ID / 类型与位置 / 判读说明`；没有就省略。
6. **对比方法核查**：一句脚本摘要，再列 `表 / 方法与引用 / 指标列 / 本文所报 / 原文 / 判读（含风险） / 说明（含原文链接）`。
7. **参考文献核查**：一句摘要（条目数、解析出作者和年份的条数、离线信号条数、建议优先核对条数、模型已核对条数及各判读计数），
   再列 `条目 / 判读（含风险） / 来源 / 说明`。
8. **图表编号与交叉引用**（排版类问题，不作为诚信信号）：列同第 4 项；没有这类 finding 时整节省略。
   这类 finding（`figure_table_ref_missing`、`caption_number_*`、`*_label*` 等）不进第 4、5 项。
9. **图像取证**（`verdicts.imageVerdicts`）：列 `图片 / 风险 / 问题 / 说明`。
10. **免责声明**（必须）：
   > 本报告为投稿前科研诚信【自检】参考，不构成造假结论，亦不对应任何官方检测系统。

不用加粗表达层级，层级靠字号和颜色。

## PDF 技术要求

- 用 `reportlab` 直接生成，不依赖 LibreOffice / Office。
- A4，页边距 16 mm；中文字体自动探测（msyh / SimHei / SimSun 等），找不到用内置 STSong-Light。
- 表头跨页重复（`repeatRows=1`）；表格行不跨页拆开，只有一行比一页还高时才允许拆；小节标题不落在页底（`CondPageBreak`）。
- 只有页脚：左边报告名与文档名，右边页码。

## Word 批注版（v1.9）

原文是 `.docx` 时，`report` 另写 `<原文件名>.geng-comments.docx`（与报告同目录），原文件不动（写之前后各算一次 sha1 核对）。

- 每条 finding 一条批注，作者 `geng-skills`（缩写 GS）。批注内容：`geng-skills · 中风险：类型（id）`、说明、关键数字、
  和上次相比新出现或数字变了的写明，模型判读（没判读写"模型尚未判读：这只是脚本信号。"，沿用的写"沿用上次"）；第一条批注末尾附免责声明。
- 判读为"可解释"的不批注。
- 定位顺序：表格信号先找位置里的"行 r 列 c"或 `stat.cells[0]` 的行列（核对单元格文字含报告值），再按报告值在全表里找，
  再找该行，再找表题（表格前后以"表 N / Table N"开头的段落），最后挂在表格第一个非空单元格。
  表格按 document.xml 里 `w:tbl` 出现的顺序编号（含嵌套表），横向合并的单元格按 `gridSpan` 占多列，与 `data` 读表一致。
  正文信号按 `stat` 里的句子、条目或位置里"正文:"后面的文字找到段落，能切开的把批注范围缩到那句话；
  "参考文献 第 N 条"和从未被引用的条目（`stat.entries`）挂在以 `[N]` 开头的段落上；题注编号类信号找不到具体题注时挂在第一个同类题注上。
  全文性的信号（P 值堆积、找不到具体位置的）挂在第一个有文字的段落（通常是标题）上，批注里写明"范围：…（全文性的信号）"。
  文档里一段文字都没有时才不批注，终端列出 id。
- 需要 `python-docx>=1.2`；没有时报告照常生成，终端提示未生成批注版。`--no-annotate` 关闭，`--input` 指定原文。

## 降级要求

无 reportlab 时输出 HTML，并在终端明确提示"已降级生成 HTML"。HTML 与 PDF 内容相同。

## verdicts.json 约定

```json
{
  "overallAssessment": "string",
  "verdicts": [
    {"id": "data-0001", "verdict": "需复核|确认问题|可解释", "comment": "string"}
  ],
  "imageVerdicts": [
    {"file": "image1.png", "severity": "high|medium|low|info", "issue": "string", "comment": "string"}
  ],
  "baselineVerdicts": [
    {"table": "Table 2", "method": "ResNet-50", "ref": "[12]", "column": "CIFAR-10 Acc",
     "reportedHere": "91.2", "reportedInSource": "93.0 (Table 3, arXiv v2)", "source": "https://arxiv.org/abs/…",
     "verdict": "一致|基线被压低|基线被抬高|设置不同（不可直接比）|原文无此结果|引用张冠李戴|无法核实",
     "severity": "high|medium|low|info", "comment": "string"}
  ],
  "referenceVerdicts": [
    {"ref": "[7] Smith J, Lee K. 2021", "verdict": "已核实|题录有误|查无此文（疑似虚构）|引用内容与文献不符|无法核实",
     "source": "https://…（实际打开过的链接）", "severity": "high|medium|low|info", "comment": "string"}
  ]
}
```
`verdicts[].id` 必须对应 `findings.json` 中的 finding id；未列出的 finding 在报告里判读列显示"未判读"。
`verdicts[].verdict` 只用"确认问题 / 需复核 / 可解释"三种；"可解释"的信号移到报告后面的小表，也不进批注版。
`baselineVerdicts[].reportedInSource` 只能写在原文中亲眼找到的数值，找不到写"无法核实"，不要编造。
数据集描述、代码链接等非表格问题也可以写进 `baselineVerdicts`（`table` 写"正文"）。
`referenceVerdicts[].verdict` 为"已核实"时 `source` 必须是实际打开过的链接；判读标准见 [reference_red_flags.md](reference_red_flags.md)。
