---
name: geng-skills
description: >-
  论文投稿前的科研诚信自检（self-check）。从【数值数据异常】【报告统计量】【表格算术】【参考文献】【对比方法】【图像 PS 痕迹】
  几个方向，检查 LaTeX / Word / PDF 论文中的常见问题信号——末位数字异常、Benford 偏离、等差数列、重复数据块/行、
  GRIM/GRIMMER 均值与标准差不自洽、正文与表格数字不一致、用原始数据（xlsx/csv）重算表格里的均值/标准差/例数/P 值、原始数据里的重复行列、t/F/r/χ2/z 检验的 p 值对不上、p 值在 0.05 下方堆积、扭曲短语、引用编号与参考文献不符、
  表格里 n(%) 与样本量对不上、合计/均值算不出来、分组人数加起来不等于总数、两组比较表（均值±SD、n(%)）的 t/χ2 按汇总数据重算不符、自由度超过样本量、
  OR/HR/RR 的置信区间与 P 值互相矛盾、显著性星号与系数/标准误/相关系数对不上、相关矩阵不成立（|r|>1）、偏 η²/R² 与 F 值不符、
  没写自由度的 t/χ2（t=3.462，P=0.001）按所有可能的自由度核对、一般资料表多类别变量的 χ2、回归表 Wald/OR/95%CI 与 B、SE 不符、方差分析表 MS/F/P 算不通、
  参考文献年份/页码/DOI/arXiv 编号自相矛盾、作者–年份引用对不上、参考文献或正文里残留 AI 对话工具痕迹（utm_source=chatgpt.com 等）
  （并由模型逐条联网核对可疑文献是否真实存在）、图片元数据里的 AI 生成标记、图表编号重复/跳号/引用了不存在的图表，
  虚构/错误 DOI 和被撤稿文献（可选联网）；对比表里加粗却不是最优、P/R/F1 自相矛盾、提升幅度算不出来，
  并由模型亲自检索被引的对比方法（baseline）原文，核对基线数值是否被压低、引用是否张冠李戴、文献是否虚构、
  代码链接是否失效（可选联网取回原文）；以及图片的复制重用（含旋转/镜像/缩放后的近重复）、拼接、
  克隆/涂抹等痕迹——最终导出 PDF 报告。也能把几篇论文放在一起互查，找出两篇里都出现的同一串数据、同一张图。
  灵感来自"耿同学"的学术打假方法。当用户要检查论文数据/图片/对比实验是否有造假或虚报风险、做投稿前诚信自查、
  要生成数据完整性/图像取证报告，改完论文后想和上次的自检结果对比，或想知道几篇论文之间有没有重复用的数据和图片时使用。
license: MIT
compatibility: Python 3.9+. 数据与文本检查零依赖；Pillow（图片尺寸/拼版/近重复检测）、reportlab（PDF 报告）、python-docx 1.2+（Word 批注版副本）、PyMuPDF 1.23+（检查 PDF 论文时必需；也用于矢量图预览、被引论文 PDF 转文本）均为可选；--verify-refs 需要联网访问 api.crossref.org；--fetch-baselines 需要联网访问 export.arxiv.org / arxiv.org、api.openalex.org、api.crossref.org、api.github.com 及文中的代码/数据链接。两者都必须先征得用户同意。
---

# geng-skills · 论文诚信自检

> 灵感来自"耿同学"的学术打假。"耿"既是致敬，也取"耿直"之意。
> 本 skill 面向**作者本人的投稿前自检**：在被别人打假之前，先用同样的方法检查自己的论文。
> 它**不下"造假"结论**——脚本只负责筛信号，是否有问题由你（模型，含视觉能力）判读。

## 适用场景

- 用户给出 `.docx` / `.doc` / `.wps` / `.pdf` / `.tex` 文件或 LaTeX 工程目录，想检查数据/图片是否有造假风险。
- 用户想在投稿/送审前做一次科研诚信自查。
- 用户想要一份数据完整性 + 图像取证的 PDF 报告。
- 用户按上次的报告改完了论文，想知道哪些问题没了、哪些还在（v1.10：见步骤 5）。
- 用户有两篇以上的论文（自己的几篇、学位论文和小论文、课题组的几篇），想知道有没有重复用的数据和图片（v1.12：见步骤 6）。
- 用户想确认对比实验里引用的基线数值是否与原文一致、有没有虚报（v1.4：对比方法核查）。
- 用户想确认参考文献是否真实存在、题录是否正确，或检查临床/社科论文里两组比较表的数字算不算得上（v1.5）。
- 用户想检查回归表的星号、OR/HR 的置信区间、相关矩阵、效应量是否和数字对得上（v1.6）。
- 用户的临床/社科论文用“t=3.462，P=0.001”这种不写自由度的写法、一般资料表、Logistic/Cox/线性回归表或方差分析表，想知道数字算不算得通（v1.7）。

## 核心原则（务必遵守）

1. **脚本筛信号，模型下判断。** `geng_check.py` 输出的是*候选异常*（带统计量），不是结论。
   你必须逐条判读，区分"真问题"与"正当原因"（单位换算、刻度、序号、四舍五入、有界量等），避免误报。
2. **图像判读用你自己的视觉能力。** 脚本只把图片抽出来 + 算哈希 + 拼缩略图。
   是否有 PS 痕迹/复制重用，由你直接看图思考，**不要**依赖任何 CV 库。
3. **定位是"自检"，不是"洗稿/逃避检测"。** 报告措辞中立，提示作者复核原始数据，不教人掩盖造假。
4. **不修改原文。** 只读输入，所有产物写到独立文件/目录。
5. **不冒充任何官方系统。** 报告须注明"仅供投稿前自检参考，不构成造假结论"。

## 工作流

### 步骤 0 · 环境
脚本零硬依赖即可跑数据检查（docx 用标准库解析）。可选增强：
```
pip install -r requirements.txt   # Pillow（图片尺寸/拼版）、reportlab（PDF）、PyMuPDF（可选）
```
缺 `reportlab` 时报告自动降级为 HTML；缺 `Pillow` 时跳过尺寸/拼版但仍能抽图；
缺 `PyMuPDF` 时不能检查 PDF 论文，LaTeX 的 PDF 矢量图不渲染预览（仍会抽出原文件）。

### 步骤 1 · 数据取证
```
python scripts/geng_check.py data --input <paper.docx|paper.pdf|paper.tex|latex_dir> --out findings.json
```
`.doc` / `.wps` / `.rtf` / `.odt`（v1.10）直接传给 `--input` 即可：脚本用电脑上的 Word、WPS 或 LibreOffice 把副本转成
`<原文件名>.converted.docx`，写在 `--out` 所在目录（可能要一两分钟），原文件不动。转换失败时把提示转告用户，请用户另存为 `.docx`；不要自己改用别的工具转换。

**PDF 论文（v1.11，需要 PyMuPDF）**也直接传给 `--input`。**用户手里有 `.tex` 或 `.docx` 原稿时，请用原稿**：PDF 里没有表格结构，
行列是按位置重新拼出来的。脚本把正文、表格、题注、参考文献读成 `<原文件名>.converted.docx`（写在 `--out` 所在目录），后面的检查都一样：
- 每条 finding 带 `page`（PDF 第几页）。位置里的 `#表N` 只数读出来的表，**不一定是论文里的 Table N**；论文里的表号在
  `convertedFrom.pdf.tables[N-1].label`，报告里会写成“（PDF 第 14 页，原文 TABLE XI）”。对用户说话时用论文里的表号和页码。
- **没读成的表格没有检查**：行列对不齐的表（`convertedFrom.pdf.unreadTables`）和有题注却没找到表格的页（`captionsWithoutTable`）
  会在终端和报告里列出来，并渲染成图片放在 `<原文件名>.unread_tables/`。请逐张打开看，按上面同样的规则（合计、百分比、重复行、加粗）人工核对，
  把看到的问题写进 `overallAssessment`；没看就如实说这几张表没有检查。
- 信号先对照 PDF 原文再判读：PDF 读错行列也会产生信号，数字和原文不一致时判"可解释"并写明"PDF 读取有误"。
- 没有文字层的扫描件、加密的 PDF 会直接拒绝并说明原因；不要自己 OCR 后再送检，OCR 认错的数字会变成假信号。

产出 `findings.json`，每条 finding 含 `type / severity / location / stat / explanation`。
LaTeX 多文件工程请直接把**主 .tex** 传给 `--input`（会自动展开 `\input` / `\include`）；
传目录时若发现多个含 `\documentclass` 的文件（旧版/备份稿），脚本会告警——它们会互相造成"重复数据"误报。
表格中的"均值 ± SD"/"均值 (SD)"单元格会拆开，SD 单独成列（位置标为 `列N(SD)`）参与检查。
检查项见 [references/data_red_flags.md](references/data_red_flags.md)：
末位数字均匀性、Benford、等差数列、重复数据块、重复行、小数位异常不一致（弱信号）。
v1.7 起**正文数字不参与**末位/Benford 检验（章节号、年份、超参数、9x% 的准确率不是测量值，混在一起几乎每篇都误报）：
末位数字逐列查（n ≥ 30，卡方），另外整张表一半以上的数末位相同时报（精确二项检验 ×10，位置写成 `#表N`，`stat.scope="table"`；
末位都是 0 的多为补零/取整，只给 info）；Benford 只查单列（n ≥ 50、跨两个数量级以上），v1.13 起不再用于原始数据文件。
重复行、重复数据块会带上行标签和表头（`stat.labels`、`stat.columnHeaders`）：分属不同的表、行标签指同一对象（主表的 `CAM++` 与
消融表的 `CQT + CAM (CAM++)`、两处 `Ours`/`本文方法`）记为 info（`stat.sameEntity=true`）；整数块且所在列都是样本数 / Support / n / 参数量
这类计数列的也记为 info（`stat.expected="count_column"`）。同表重复、标签不同的重复仍按 high/medium 报。
v1.8 起重复片段要有足够的有效数字才报：小整数、类别编码、取整 P 值的重复只计数（`stats.duplicatesSkippedLowInformation`），不列出；
对称的相关矩阵、自由度为 1 的 SS = MS、"全体"列与最大分组相同等给 info（`stat.expected` 写明原因）。
参考文献里的年份、卷期、页码不参与末位/Benford 统计。

同一次 `data` 还会做以下文本检查（零依赖、离线）：
- `reported_p_inconsistent`：正文里写全的 `t(df)=…, p…`、`F(df1, df2)=…`、`r(df)=…`、`χ2(df)=…`、`z=…`
  按统计量和自由度重算 p 值（已考虑统计量四舍五入），对不上就报；显著性结论反转（决策性不一致）为 high，
  只有按单尾才对得上为 low。支持 LaTeX 写法与中文全角写法（`t（28）＝2.20，P＜0.05`）。
  没写自由度的 `t=3.462，P=0.001`、`χ2=4.865，P=0.027`（v1.7）按所有可能的自由度核对：t 的 P 值必在自由度 2 与无穷大之间，
  χ2 的 P 值不小于自由度 1 时的值；落在界外才报（`stat.dfUnknown=true`、`stat.pBounds`），怎么取自由度都不显著却报显著为 high，
  只有按单尾才对得上为 low。t 要求同一句有“差异/比较/显著/高于”等比较用语，P 后面跟单位（MPa、kW…）的不算。
  `stats.reportedTestsNoDf` 是这样核对的处数（含表格）。F、r 没写自由度没有可靠的界，不查。
- `p_value_bunching`：精确 p 值在 0.04–0.05 明显多于 0.03–0.04（弱信号，low）。
- `tortured_phrases`：洗稿工具产生的"扭曲短语"（如 profound learning = deep learning）。
- `citation_without_reference` / `reference_never_cited` / `duplicate_reference`：
  正文引用编号超出参考文献列表、列表条目从未被引用、同一文献列了两次；LaTeX 检查未定义的 `\cite` key。
  含 0 的方括号（`[0, 6]`）和前后有“区间/范围/之间/∈/between/range”的两数方括号（v1.7）是数学区间，不算引用。
- `grim_inconsistent` / `grimmer_inconsistent`（medium）：正文里 `M = 3.47, SD = 1.20, n = 20`、`3.47 ± 1.20（n = 20）`、
  `均分为 3.47（SD = 1.20，n = 20）` 这类报告，**只在**该句或前两句说明是整数数据（李克特/量表/评分/计数）时检验；
  单题均分/多题均分、样本/总体标准差都试过仍不可能才报。你要确认变量确实是整数数据：是就按 high，
  是连续数据（反应时、比例、体重）就判"可解释"。
- `text_table_mismatch`（medium）：提到表格的句子里有个数（如 95.3）在所有表格里都找不到，而表格里恰有相邻两位对调的数（93.5），
  多为抄写笔误；请作者核对哪个是对的。

**表格算术与样本量（v1.5，离线）**——详见 [references/data_red_flags.md](references/data_red_flags.md) 第 17–19 节：
- `count_percent_mismatch`：`24(51.1)` 这类 n(%) 单元格，按表头/分组的 n（或 `24/47(51.1)` 里写明的分母）算出来的百分比对不上
  （已容忍四舍五入和截尾）。`impliedN` 给出能让这个百分比成立的样本量——若正好是"该组 n 减去缺失值"且表注说明了按有效样本计算，
  判"可解释"。v1.8 起按"有没有更小的分母能解释"定级：没有的 ≥3 处为 high、1–2 处为 medium（`stat.unexplained`），
  都能解释的为 low（提醒作者写明分母）。按行合计算的百分比和 `42/37 (1.14)` 这类男女比不查。
- `table_total_mismatch`（medium）：标"合计/总计/Total"的行或列不等于各项之和；构成比（%）列只在合计写 100 时检查；
  表头写"多选"的不查；有小计行时按小计核对；方差分析表的 Total 行不在此列（由 `anova_table_inconsistent` 核对）。
- `table_average_mismatch`（low）：标"平均/均值/Mean"的行或列不等于各项均值（"加权"、描述统计里的 SD/最小值/最大值不查）。
- `subgroup_sum_mismatch`（medium）：正文"共纳入 120 例……男 70 例、女 52 例"、"分为两组，每组 45 例"这类分组人数加起来不等于总数；
  句子里写了剔除/失访/脱落的不查。
- `reported_t_inconsistent` / `reported_chi2_inconsistent`：两组比较表（均值 ± SD + 两组 n，或 n(%) 两行两列）按汇总数据重算
  t（Student 与 Welch 都试）或 χ2（Pearson 与 Yates 都试），报告值落在所有合理读法之外才报；
  重算改变显著性结论时为 high，否则 medium。若把"±"后面的数当成标准误（SE）才对得上，会给 info 并写 `fitsIfSE`——
  请核对表注是 SD 还是 SE。表里 P 列与报告统计量对不上时另给 `reported_p_inconsistent`。
  带 `stat.smallGap=true` 的条目（v1.8，low）多为软件算法或取整差异，且不改变显著性结论，默认判"可解释"。
  v1.7 起还认：统计量行写成 `t/χ2值`、`χ2/t`、`t/χ²`、`统计值`、`检验值`；`18/42` 这类“男/女”“有/无”人数（两数之和恰好等于该组 n 才算，
  `120/80` 这种血压不算）；多类别变量（变量名一行带统计量、下面 2–6 行各类别 n(%)，或第一个类别行带统计量）按 Pearson χ2、
  自由度 k−1 重算（k=2 时也试 Yates），各类别加起来必须等于两组 n，期望频数 <1 或超过 20% 小于 5 时不查（`stat.categories`、`stat.df`）。
  表里有单独的 t 或 χ2 列（行）和 P 列（行）、却认不出两组 n 的（如治疗前后比较），按上面的自由度上下界核对 P。
- `regression_row_inconsistent`（v1.7，`scripts/model_table_check.py`）：Logistic / Cox / 线性回归表的每一行用 B 和 SE 重算
  Wald=(B/SE)²、t 或 z=B/SE、OR/HR/Exp(B)=e^B、95%CI=exp(B±1.96·SE)，以及 P（Wald 按自由度 1，t 取自由度 10 到无穷大之间）；
  每个输入都按四舍五入区间计算并留 2% 余量。显著性结论反转或同表 ≥3 行对不上为 high，否则 medium（`stat.issues` 列出哪几格）。
  只有“β”而没有 Wald/OR 列的表（线性回归的标准化系数）不查；同时有 B 和 Beta 时用 B。稳健标准误、标准化系数会让它对不上——请判“可解释”并建议表注写明。
- `anova_table_inconsistent`（v1.7）：方差分析表 MS=SS/df、F=MS/MS误差（必须恰好有一个组内/误差/残差行）、P 按 F(df, df误差) 重算，
  单因素表另核总计的 SS 与 df；有截距行的不核总计，重复测量（多个误差项）不查。
  v1.8 起还能读响应面表（Design-Expert：Model、Residual、Lack of Fit、Pure Error、Cor Total）、SPSS 两行表头的回归表，以及 Standard error、
  t value、F-Value、Degrees of Freedom 等表头。`stats.modelTablesChecked` 是读到的回归/方差分析表数。
- `df_exceeds_sample`（medium）：正文 `t(df)`、`F(df1, df2)` 的自由度超过了全文能找到的最大样本量。

**区间、星号与效应量（v1.6，离线）**——详见 [references/data_red_flags.md](references/data_red_flags.md) 第 20–22 节：
- `ci_p_inconsistent`：正文或表格里 `OR = 1.52 (95% CI 1.10–2.10), P = 0.21`、`HR 0.80（95%CI 0.62～1.03），P＝0.03`、
  “OR (95% CI)”列 + P 列，按对数尺度的 Wald 区间反推 P。区间不含 1 却 P ≥ 0.05（或含 1 却 P < 0.05）为 high（决策性不一致），
  只是数值对不上为 medium（已考虑四舍五入并留 1.5 倍余量）。`ci_bounds_invalid`（medium）：下限大于上限、点估计在区间外、比值的界 ≤ 0。
  `ci_asymmetric`（low）：点估计远离 √(L·U)。可信区间、bootstrap/精确法区间、P for trend/交互、校正后 P 不查。
- `significance_star_mismatch`：表注定义了星号（`*p<0.05`、`***、**、* 分别表示 1%、5%、10% 水平显著`）的表才查——
  P 列与星号矛盾；回归表 `0.123*** (0.045)`（表注须写明括号内是标准误或 t/z 值，且 N/观测值 ≥ 100；正态与 t(30) 两种读法都对不上才报）；
  写了 N 的相关表按 df = N−2 由 r 重算。同表 ≥3 处为 high，否则 medium。星号多标、少标都会列出。
- `correlation_matrix_invalid`（medium）：相关矩阵里 |r| > 1、对角线不是 1（表注说明对角线是信度/AVE 平方根的不查）、对称位置的值不同。
- `effect_size_inconsistent`（medium）：同一句里的偏 η²（ηp²、partial η²）或回归 R² 与 `F(df1, df2)` 不符（ηp² = R² = F·df1/(F·df1+df2)）；
  普通 η²、调整 R²、ΔR² 不查。
- 统计量新写法：`t = 2.20, df = 28, P = 0.36`、`F2,57 = 3.15`（下标自由度）、`χ2 = 4.12, df = 1`、`r = .45, n = 30`（df = n−2）也会重算 p。
- `ai_tool_artifact_in_text`（low）：正文里有 `oaicite`、`contentReference[…]`、`turn0search3`、`utm_source=chatgpt.com` 这类从 AI 对话工具复制来的痕迹。
  不是诚信问题本身，但说明这些段落/引用直接粘贴自 AI 回答，提醒作者删掉并核对来源。
- `sampleSizes`：findings.json 里的**样本量台账**——全文和表头出现的每个 n（总数/分组/剔除）及所在句子。请你对照摘要、方法、
  结果、表头看样本量前后是否一致（如摘要 120 例、方法 118 例、表头 n=60+62），脚本不对台账下结论。

**图表编号与交叉引用（v1.5，离线，排版类）**：`figure_table_ref_missing`（正文"见图 5"但没有图 5）、`caption_number_duplicate`、
`caption_number_gap`（图 1、2、4）、`caption_never_referenced`、`duplicate_caption_text`、`broken_field_reference`
（Word 里"错误！未找到引用源"）；LaTeX 另查 `undefined_label_reference`、`duplicate_label`、`float_label_unreferenced`。
这些最高 medium，在报告里单独成节，**不作为诚信信号**；只提醒作者修正。"附表 3""Supplementary Table 3"自成编号，不当作表 3（v1.8）。

**原始数据文件（可选，先问用户有没有）**：如果用户有论文背后的原始数据（`.xlsx / .csv / .tsv`），一起传进来：
```
python scripts/geng_check.py data --input <...> --out findings.json --data-file raw.xlsx [--data-file other.csv]
```
原始数据只在本地读取，不会上传。`.xls` 请用户先另存为 `.xlsx`。会做两件事：

1. **查数据文件本身**：末位数字（逐列）、含小数的重复行（`duplicate_row`）、逐行相同的两列（`duplicate_column`）、连续数据列里的重复片段
   （`duplicate_data_block`）。编号列自动跳过；位置写成 `文件#工作表!列(列名)`，行号与 Excel 里一致。
   v1.13 起取整、按 2 读数、几次取平均、长格式里照抄的基线值这些常见情况会认出来，只列为 info；同一张工作表里重复很多时只举 5 处，先看清表的结构再判读。
2. **用原始数据重算论文表格里的数**（v1.13）：均值 ± 标准差、中位数（四分位数）、例数（%）、表头的 n，以及两组或多组比较的 P 值。
   表里的哪一行、哪一列对应原始数据的哪一列、哪个组，由脚本先按数值推断，再用名称补充。结果在 `findings.json` 的 `rawMatch`，报告里多一节“和原始数据核对”。

重算后对不上的信号（类型以 `raw_` 开头），`stat.problem` 写明是哪一种：
- `other_group` / `other_row`（high）：和另一组、同一组另一行的结果完全相同，像是填串或复制后忘了改；
- `se_as_sd`：± 后面是标准误，表里却写标准差；`se_unstated`（low）：是标准误但没有写明；
- `excluded`：去掉几个极端值才对得上（`stat.dropped` 是哪几个）——查方法里有没有写剔除标准；
- `unweighted`：合计列是各组均值的简单平均；`value` / `mean` / `spread` / `count`：其他的数值不同；
- `raw_p_mismatch`：各组的均值、标准差都对得上，P 却用哪种常见检验都得不到；`raw_n_mismatch`：表头的 n 和原始数据不同；
- `raw_table_mismatch`：整张表一半以上不同，多半给的不是最终分析用的那份数据，先问用户。

**判读前先核对对应关系**：看 `stat.source`（用了哪一列、哪个组）和 `stat.basis`。“按数值对应”有别的数字佐证，比较可靠；
“按名称对应”只是名称像，要打开原始数据确认。对应错了就判“可解释”并写明原因。缺失值、纳入范围、校正协变量都会造成差别，逐条想清楚再写。

**没对上的行列**写在 `<out 文件名>.rawmap.json` 里，值是 `null`。没对上不等于有问题，常见原因是论文用了换算、合并或亚组后的数。
打开原始数据看列名和说明，把**有把握的**补上（写法见文件里的 `_说明` 和 `files`），再查一次：
```
python scripts/geng_check.py data --input <...> --out findings.json --data-file raw.xlsx --data-map findings.rawmap.json
```
没有把握的留着 `null`，并告诉用户哪几行没有核对。**不要为了让数字对上去挑列**：按含义找对应的列，对不上就如实报告。

**联网核对参考文献（可选，先征得用户同意）**：
```
python scripts/geng_check.py data --input <...> --out findings.json --verify-refs [--mailto 用户提供的邮箱]
```
会把参考文献的 DOI 和条目文本发送到 Crossref 公共 API：DOI 不存在（`reference_doi_not_found`，
可能是虚构/幻觉引用或 DOI 抄错）、DOI 与标题不符（`reference_doi_mismatch`）、被引论文有撤稿/撤回/关注声明
（`cited_retracted_work`）、无 DOI 的英文条目在 Crossref 找不到（`reference_not_found`，low，书籍/会议常查不到）。
不要替用户编造 `--mailto`。

正文里写全 `M / SD / n` 的整数数据已自动做了 GRIM/GRIMMER；写法不规范（n 在别的段落、表格里的均值 ± SD 配表头的 n）时，
对可疑者手动补跑 GRIM / GRIMMER / SPRITE-lite：
```
# GRIM：报告均值在该样本量+小数位下是否数学上可能（多题量表均分加 --items 题数）
python scripts/geng_check.py grim   --mean 3.45 --n 20 --decimals 2

# GRIMMER：整数数据的均值和标准差能否同时成立（SD 默认按样本标准差，--population 按总体；多题均分加 --items）
python scripts/geng_check.py grimmer --mean 3.00 --sd 0.85 --n 5 --decimals 2

# SPRITE-lite：有界数据（量表/百分比等）的报告标准差是否超过理论上界
python scripts/geng_check.py sprite --mean 2.0 --sd 3.0 --n 20 --min 1 --max 7
```
手动的 GRIM / GRIMMER / SPRITE-lite 是"失误无法解释"的数学不可能型硬信号（前提是数据确为整数/有界），发现不一致按 high 处理。
GRIM 输出 `informative=false` 时（n×题数 ≥ 10^小数位）任何均值都能通过，不要把"通过"当作证据。

### 步骤 1b · 参考文献离线信号（v1.5，自动）

`data` 会逐条解析参考文献（作者、年份、题名、刊名、卷期页、DOI、arXiv 编号），在 `findings.json` 旁写出**参考文献核查档案**
`<out 文件名>.references.json`（也在 findings.json 的 `references` 字段）。离线信号：
- `reference_year_implausible`（medium）：年份晚于今天（已注明 in press / 待发表的允许晚一年）。复现旧报告时用 `--today YYYY-MM-DD`。
- `reference_pages_implausible`（low）：起止页倒置或跨度不合常理。
- `reference_doi_malformed`（medium）：DOI 格式不可能成立（前缀不是 10.xxxx、含空格或中文标点）。
- `reference_doi_publisher_mismatch`（medium）：刊名是某出版社的期刊（如 IEEE Trans.），DOI 却是另一家出版社的前缀（如 10.1016 Elsevier）。
- `reference_arxiv_inconsistent`（low；编号不可能存在时 medium）：arXiv 编号的年月与条目年份矛盾，或编号本身不可能存在。
- `author_year_citation_unmatched`（medium）：作者–年份制论文里，正文 `Smith et al. (2021)`、`(Smith, 2021)`、`张三等（2021）`
  在参考文献里找不到这个作者（全文 ≥5 处作者–年份引用且 ≥5 条能解析的条目时才查）。
- `citation_year_mismatch`（low）：作者对得上但年份对不上。
- `reference_ai_tool_artifact`（medium，v1.6）：条目里有 `utm_source=chatgpt.com`、`oaicite`、`turn0search3`、`chatgpt.com/share/` 等
  AI 对话工具痕迹。该条目一定 `verifyFirst`，且排序靠前：AI 检索或生成后直接粘贴的条目最容易题录错误或根本不存在。

档案里每条文献有 `signals`、`citedIn`（引用它的正文句子）、`priority` / `priorityRank`、`verifyFirst`、`stockNames`
（作者全是 Smith、Doe、张三、李四这类示例/占位人名，只作排序参考）以及 `retrieval` 检索链接
（doi.org、arXiv、Crossref、Google Scholar、百度学术、CNKI）。

### 步骤 1d · 模型逐条核对参考文献（v1.5，需联网，先征得用户同意）

虚构引用（尤其是 AI 写作工具编出来的"看起来很像"的文献）是现在最常见的诚信问题之一，离线规则抓不全。
征得用户同意后，**用你自己的网页检索/抓取工具**核对 `verifyFirst=true` 的条目（≤40 条时就是全部；多于 40 条时为有离线信号的条目加优先级前 20），
详见 [references/reference_red_flags.md](references/reference_red_flags.md)：
1. 按 `retrieval` 里的链接或题名检索，找到**出版社页面、DOI 落地页、arXiv、CNKI/万方/百度学术、作者主页**等一手来源。
2. 逐项比对作者、题名、刊名、年份、卷期页、DOI；再看 `citedIn` 句子说的内容与该文献是否相符。
3. 判读为：`已核实` / `题录有误`（文献存在但作者、年份、卷期、DOI 等写错）/ `查无此文（疑似虚构）`（多个检索源都找不到，
   或 DOI 指向完全不同的文章）/ `引用内容与文献不符`（文献存在，但正文说它得出的结论它没有）/ `无法核实`（检索不到但不能排除存在，如内部报告、未上网的中文图书）。
4. 写进 `verdicts.json` 的 `referenceVerdicts`（见步骤 3）。**"已核实"必须在 `source` 里写你实际打开过的链接，不能凭记忆**；
   凭印象"应该有这篇"不算核实，写"无法核实"。不联网时整段跳过，在整体结论里说明"参考文献未逐条联网核对"。

### 步骤 1c · 对比方法核查（Baseline verification，v1.4）

`data` 已经离线做了对比表检查，并在 `findings.json` 旁写出**对比方法档案** `<out 文件名>.baselines.json`
（也在 findings.json 的 `baselines` 字段）：每张对比表的列与指标方向、本文方法行、每个对比方法的数值/引用/对应参考文献/
复现声明、检索链接，以及正文里的数据集描述（样本数、类别数、划分）和代码/数据链接。离线信号：
- `best_marked_not_best`（medium）：加粗的值不是本列最好（按表头 ↑/↓ 和指标名判断方向）；
- `metric_inconsistent`（medium/low）：F1 不在 P、R 之间或偏离 2PR/(P+R)、准确率等有界指标超过 100% 或量纲混乱、标准差为负；
- `baseline_value_inconsistent`（medium）：同一个被引对比方法在两张表的同一列数值不同；
- `improvement_claim_mismatch`（low）：正文"提升了 3.2 个百分点 / improves by 3.2%"在表里任何一对数都算不出来。

**联网取回被引原文（可选，先征得用户同意）**：
```
python scripts/geng_check.py data --input <...> --out findings.json --fetch-baselines [--max-baseline-papers 30] [--mailto 用户提供的邮箱]
```
会把被引对比方法的 arXiv 编号 / DOI / 标题发到 arXiv、OpenAlex、Crossref 检索，把能公开获取的全文（arXiv HTML/PDF、开放获取 PDF）
存到 `findings.json` 同目录的 `baseline_sources/*.txt`，并检查文中代码/数据链接（含 GitHub API）。不要替用户编造 `--mailto`。新增信号：
`baseline_value_not_in_source`（本文给该基线的数在原文全文里找不到）、`baseline_value_differs_from_source`（原文有该方法的结果行但数不同；
本文把基线报得更差时为 high）、`baseline_name_not_in_source`、`cited_baseline_not_found`（疑似虚构引用）、`baseline_source_abstract_only`、
`proposed_results_in_cited_work`（本文结果出现在被引文献里，high）、`claimed_link_unreachable`、`baseline_newer_than_paper`。
已声明复现/重新运行（†、表注、正文）的基线，找不到原文数值时降为 info。

**然后你亲自核对**（详见 [references/baseline_red_flags.md](references/baseline_red_flags.md)）：
1. 读档案。按优先级逐个看对比方法：有信号的、每张表里**最强的基线**、决定"本文最优"的那一列。打开 `baseline_sources/` 里的原文；
   没有原文或只有摘要、而你有网页检索/抓取工具时，**自己去找原文**（arXiv、OpenReview、ACL Anthology、CVF 开放获取、出版社页面）。
   在原文里找**同一数据集、同一划分、同一指标、同一设置**（骨干网络、预训练、额外数据、输入尺寸、shot 数等）的结果，记下表号和版本。
2. 判读为：一致 / 基线被压低 / 基线被抬高 / 设置不同（不可直接比） / 原文无此结果 / 引用张冠李戴 / 无法核实。
   先排除正当解释：作者重新运行过并已说明、划分或协议不同、top-1 与 top-5、macro 与 micro、错误率与准确率、arXiv v1 与正式版数字不同、四舍五入。
3. 再筛查：同一基准上明显更强、在本文之前已发表的公认结果被遗漏（只有能确证并写出来源时才提）；不公平比较（本文用更大骨干、额外数据却没说明）；
   `datasetClaims` 里的数据集统计与原始数据集论文/官方页面不符或自相矛盾；代码链接失效或是空仓库；本文结果照搬被引文献。
4. 写进 `verdicts.json` 的 `baselineVerdicts`（见步骤 3）。**绝不编造原文数值**：没找到就写"无法核实"。

不联网时，档案里的 `retrieval` 链接和你自己的检索能力同样可以完成第 1–4 步；做不了就在整体结论里说明"对比方法未核对原文"。

### 步骤 2 · 图像抽取 + 视觉判读
```
python scripts/geng_check.py images --input <...> --out-dir extracted_images --contact-sheet
```
产出 `extracted_images/`（所有图片）、`manifest.json`（清单 + 尺寸 + sha1 + 引用次数 +
`exactDuplicateFiles` + `reusedImages` + `nearDuplicates`）、`_contact_sheet.png`（缩略图拼版，便于横向比对）、
`_near_dup_*.png`（每对近重复区域并排对照，第二张已按检测到的旋转/镜像方向摆正）。
LaTeX 的 PDF 矢量图在装了 PyMuPDF 时会渲染出 `*.preview.png`，看预览图即可。
PDF 论文（v1.11）抽出的是嵌在里面的原图，文件名 `pNNN_MM.png` 里是页码；被切成条的图会拼回一张，图题旁边的矢量图渲染成图片，
重复出现的 logo、小图标和整页背景跳过（`skippedImages`）。

然后**你亲自看图**：逐张打开 `extracted_images/` 下的图片（以及拼版图），按
[references/image_red_flags.md](references/image_red_flags.md) 的清单判断：
- western blot / 凝胶条带的复制重用（同条带跨图、跨样本、旋转/翻转后再用）
- 拼接缝、背景不连续、克隆/图章/涂抹痕迹、异常锐利或重复的纹理
- 显微/流式/统计图中重复出现的区域

`manifest.json` 里三类脚本自动给出的信号，优先核对：
- `nearDuplicates`（需 Pillow）：把每张图按空白分隔切成子图，只看照片类子图（blot、凝胶、显微、照片；
  折线/柱状图会被跳过），用 256 位差值哈希在 8 种旋转/镜像下两两比对，能发现缩放、重新保存、
  裁进拼图、旋转或镜像后再用的子图，`sameFigure=true` 表示同一张图内部的两块子图相似。
  **一定要打开对应的 `_near_dup_*.png` 看图确认**：相邻切片、同一样本的正当重复展示也会相似。
- `exactDuplicateFiles`：sha1 完全一致的不同图片文件。
- `reusedImages`：同一个图片文件在文中被插入多次（Word 会把相同图片只存一份，docx 里的"一图多用"只能靠它发现），
  附各处图注（Word 论文 v1.12 起才有；图注离图片太远或不以"图 N / Figure N"开头时为空）；核对它们是否被当成了不同样本/条件。
- `generatorMarkedImages`（v1.6）：元数据里带 AI 生成标记的图片——IPTC DigitalSourceType `trainedAlgorithmicMedia` /
  `compositeWithTrainedAlgorithmicMedia`（XMP 或 C2PA）、Stable Diffusion WebUI 的 `parameters`、ComfyUI 的 `prompt`+`workflow`、
  软件字段是 Midjourney/DALL·E/Firefly 等生成器。每张图的 `metadata.software` 只作背景（Photoshop、Matplotlib 不算标记）。
  有标记的图要问作者：是示意图（须在图注说明 AI 生成）还是被当作实验结果？**没有标记什么也说明不了**：元数据很容易被删掉，
  截图、重新保存、插入 Word 都会丢失。

### 步骤 3 · 汇总判读为 verdicts.json
把你对数据信号和图片的判读写成 `verdicts.json`：
```json
{
  "overallAssessment": "一句话整体结论，给作者的复核建议。",
  "verdicts": [
    {"id": "data-0001", "verdict": "需复核|确认问题|可解释", "comment": "为什么"}
  ],
  "imageVerdicts": [
    {"file": "image1.png", "severity": "high|medium|low|info", "issue": "疑似重复使用", "comment": "依据"}
  ],
  "baselineVerdicts": [
    {"table": "Table 2", "method": "ResNet-50", "ref": "[12]", "column": "CIFAR-10 Acc",
     "reportedHere": "91.2", "reportedInSource": "93.0 (Table 3, arXiv v2)", "source": "https://arxiv.org/abs/…",
     "verdict": "基线被压低|一致|基线被抬高|设置不同（不可直接比）|原文无此结果|引用张冠李戴|无法核实",
     "severity": "high|medium|low|info", "comment": "依据：原文哪张表、什么设置"}
  ],
  "referenceVerdicts": [
    {"ref": "[7] Smith J, et al. 2021", "verdict": "已核实|题录有误|查无此文（疑似虚构）|引用内容与文献不符|无法核实",
     "source": "https://doi.org/…（实际打开过的链接）", "severity": "high|medium|low|info", "comment": "哪一项不符、在哪里查的"}
  ]
}
```
`verdicts[].id` 对应 `findings.json` 里的 finding id。未列出的 finding 视为"未单独判读"。
`baselineVerdicts` 每个核对过的对比方法一行（一致的也写，severity 用 info），数据集描述、代码链接问题也可以写在这里（`table` 写"正文"）。
`referenceVerdicts` 每条核对过的文献一行：已核实用 info；题录有误一般 low（DOI 指错文章为 medium）；
查无此文（疑似虚构）为 high；引用内容与文献不符为 medium；无法核实为 info。

### 步骤 4 · 生成报告
```
python scripts/geng_check.py report --findings findings.json --verdicts verdicts.json --out report.pdf [--input paper.docx]
```
得到 `report.pdf`：信号个数（高/中/低）与判读进度、整体结论、七类检查概览（"未发现"与"未检查"分开）、逐条信号与模型判读、
判读为"可解释"的信号、对比方法核查、参考文献核查、图表编号（排版类）、图像判读、免责声明。
无 reportlab 时自动产出 `report.html`。报告格式见 [references/report_format.md](references/report_format.md)。

原文是 Word 时，同一步还会在报告旁边写一份**批注版副本** `<原文件名>.geng-comments.docx`：每条信号是一条 Word 批注，
挂在对应的单元格、句子、表题或参考文献条目上；判读为"可解释"的不批注；原文件不动。原文默认按 findings.json 里的文件名
在当前目录和 findings.json 所在目录找，找不到时用 `--input` 指定；不需要时加 `--no-annotate`。需要 `python-docx>=1.2`，
没装时报告照常生成，终端会提示未生成批注版。把两个文件都交给用户：报告看全貌，批注版在 Word 里逐条改。
原文是 PDF 时（v1.11），批注版是 `<原文件名>.geng-comments.pdf`：对应的数字、句子或条目加上按风险着色的高亮，点开是同样的批注；
全文性的信号放在第一页左上角的便签里。任何 PDF 阅读器都能看，原文件不动。
**判读要先写完再生成报告**：没写 verdicts.json 时报告开头会写"模型尚未判读，以下只是脚本筛出的信号"，批注也会注明"尚未判读"。

### 步骤 5 · 改完再查（v1.10）
用户改完论文、手里有上次的 `findings.json`（最好还有 `verdicts.json`）时：
```
python scripts/geng_check.py data --input <修改稿> --out findings2.json --previous findings.json --previous-verdicts verdicts.json
```
输出文件用新名字，不要覆盖上次的。上次用过 `--verify-refs`、`--fetch-baselines`、`--data-file` 的，这次也要加（联网的仍须先征得同意），
否则那几类信号只能列为"本次没查"。每条 finding 带 `previous.status`：
- `same`：没变（或只是表号、条目号移动了）。有上次判读的自动沿用，**不用重写**；要改判时在新的 verdicts 里写这一条即可。
- `changed`：同一处的数字变了。`previous` 里有上次的数字和判读，请重新判读：是改对了一部分，还是改出了新问题。
- `new`：新出现。先看是不是修改引入的。

然后写一份**新的** `verdicts2.json`（`id` 对应 `findings2.json`；上次的 verdicts.json 编号对不上，直接传给 `report` 会被忽略），只写还没有判读的
和要改判的信号，加上这次的 `overallAssessment`。参考文献、对比方法、图片的判读不会自动沿用：仍然成立的，从上次的文件里抄过来。
最后照步骤 4 用 `findings2.json` 和 `verdicts2.json` 生成报告，里面会多一节"和上次相比"。
`recheck.resolved` 是不再出现的信号。**不要直接说"已改正"**：逐条看修改稿的对应位置，分清是数字按原始数据改对了，还是那句话、那张表被删了，
或换了写法让脚本读不到；后两种要告诉用户问题并没有解决。只改数字去凑检验、没有原始数据支持的，也要指出来。

### 步骤 6 · 几篇论文互查（v1.12，单独使用，不用先做步骤 1–4）
```
python scripts/geng_check.py cross 论文1.docx 论文2.pdf 学位论文.docx --out cross.json      # 也可以给一个文件夹；只比数字加 --no-images
python scripts/geng_check.py report --findings cross.json --verdicts cross_verdicts.json --out cross_report.html
```
格式可以混用（Word、PDF、LaTeX 主文件或工程目录、旧格式）；文件夹里的 `.docx/.pdf/…` 每个算一篇，内容相同的文件只算一篇，
`.converted.docx` 和 `.geng-comments.*` 自动跳过。全部在本地比，只比用户给的这几篇，**没有和已发表的论文库比**，要对用户说清楚。

`cross.json` 有：`papers`（读到几张表、几张图；PDF 里没读成的表写在 `gaps`，这些表没有比）、
`pairs`（每两篇：`cites` 谁引用了谁、`sharedSentences` 逐字相同的句子数、`sameManuscript` 像是同一篇的两个版本或小论文收进了学位论文）、`findings`：
- `cross_table_overlap`：两篇的表里有逐位相同的一串数（连续 4 个以上，或整行整列 3 个以上，有效数字要够多；行变成列也认得，标准差单独比）。
  `stat.examples` 里两篇的位置、名目和数字上下对应。`stat.relation`：
  `different`（名目对不上，**high**）、`unknown`（没有表头，或一篇中文一篇英文，没法自动比，medium）、`same`（名目相同，占到一张表的一半以上为 medium，否则 low）、
  `renamed`（一篇的"本文方法"在另一篇里换了名字，medium）、`baseline` / `count` / `version`（引用的基线、样本数、同一篇的两个版本，info）。
  两篇有引用关系的，medium 降为 low（`stat.citesEachOther`）。
- `cross_image_reuse`：两篇里有相同的图。`stat.match`：`identical`（同一个文件）、`similar`（照片类，缩放、裁剪、重新保存；
  `stat.transform` 不是 `identity` 说明转过方向，**high**）、`chart`（图表或示意图，换了格式、大小或边距）。对照图在 `cross_files/_cross_*.png`，第二张已经转正。

**你来判断**，写 `cross_verdicts.json`（格式同步骤 3，只用 `overallAssessment` 和 `verdicts`，`id` 是 `cross-0001` 这样的编号）：
1. 先看 `different` 和转过方向的图片。打开两篇的原表、原图，核对名目、单位、样本量、分组：
   - 名目确实不同（不同指标、不同动物、不同处理）而数值逐位相同 → 确认问题。写清两边各是什么，请作者找原始记录。**不要猜哪一篇是对的**。
   - 只是叫法不同（TNF-α 与 肿瘤坏死因子-α、Model 与 模型组）→ 按"名目相同"判断。
2. `unknown` 逐条自己比对名目，结论归到"名目不同"或"名目相同"。
3. 名目相同：看两篇有没有写明是同一批样本、同一次实验，有没有互相引用。写明了 → 可解释；没写明 → 需复核，提醒作者注明来源，
   否则会被看作重复发表，或把一次实验当成两次。
4. 图片一定要看对照图和两边的图题。流程图、装置图、示意图沿用并注明出处 → 可解释；同一张实验照片或数据图代表不同样本、不同条件 → 确认问题。
   坐标轴相同、曲线很接近的两张图偶尔会被当成同一张，看清楚再写。
5. 学位论文收了自己的小论文、后一篇沿用前一篇的基线或方法图，都是正常的，前提是写明了。

每条说明写成一两句话：两边各是什么、哪里对不上、作者要去查什么。没看过的不要写判读，报告会显示"未判读"。
对话里告诉用户时用论文的文件名和表号，不要只说"论文 1、论文 2"。

## 严重度判读尺度（建议）

- **high**：跨样本重复数据块/重复行（≥3 个数值，行标签不同；原始数据里含小数的重复行）、表里的数等于原始数据里另一组或另一行的结果、用原始数据重算后显著性结论相反、末位数字极端偏斜（p<1e-6）、已确认是整数数据的 GRIM/GRIMMER 不一致、SPRITE-lite 标准差不可能、
  报告 p 值的显著性结论与统计量矛盾（含没写自由度时怎么取都不显著）、按汇总数据重算 t/χ2 改变了显著性结论、同一张表 ≥3 处 n(%) 对不上、
  回归表或方差分析表重算后显著性反转、回归表同表 ≥3 行对不上、
  经联网核对查无此文（疑似虚构）的参考文献、引用了已撤稿论文、
  对比方法的数值经核对原文确认被压低且未声明重新运行、本文结果与被引文献的结果雷同且非本人前作、
  图片像素级重复使用或同一图片代表不同条件（含旋转/镜像后再用）、
  两篇论文里同一串数挂着不同的名目、同一张照片转了方向又用在另一篇 → 强烈建议复核。
- **medium**：完美等差数列、Benford 显著偏离、两个数值完全相同的重复行（如消融表两行一致）、可疑拼接缝、
  p 值与统计量不符、多个扭曲短语、DOI 不存在或与标题不符、正文引用编号超出参考文献列表、
  正文与表格数字对调、原始数据两列完全相同、表里的数和原始数据算出来的不同（标准误写成标准差、剔除了极端值没有写明、例数不同）、加粗的不是最优、F1 超出 P/R 范围、同一基线跨表数值不同、
  基线数值在原文找不到、被引基线文献查无此文、声称可获取的代码链接失效、
  表格合计对不上、分组人数之和不等于总数、自由度超过样本量、t/χ2 重算不符但不改变结论、回归表 Wald/OR/CI 或方差分析表 F 对不上但不改变结论、
  参考文献年份晚于今天、DOI 格式错误或与刊物出版社不符、作者–年份引用在文献列表里找不到、引用内容与文献不符 → 需要解释。
- **low / info**：小数位异常不一致、轻度偏离，多半有正当原因（如去尾零），提醒留意即可；
  同一方法在主表与消融表的重复行、各表相同的样本数列、末位都是 0 的表（info，列出备查）；
  提升幅度对不上、设置不同但未注明、只拿到摘要的基线、已声明复现的基线数值不同、
  表格均值行对不上、参考文献页码/arXiv 年份矛盾、引用年份笔误、题录小错；图表编号类问题一律只作排版提醒。

不要仅因为"数据很整齐""图片很干净"就判高风险；也不要放过"不小心无法解释"的硬信号——
这正是耿同学的判断准则：图片可能误用，但不可能"不小心 PS"；数据相似到那种程度，也不是失误能解释的。

## 限制

- 图像只在一篇之内，或步骤 6 里用户给的几篇之间比对，不和已发表的论文库比（那需要外部数据库，如 ImageTwin、Proofig）。
  篇内的近重复检测只看照片类子图；子图内部的局部克隆（一小块区域被复制）仍要靠看图。
- p 值重算覆盖正文中写全统计量和自由度的检验、没写自由度的 t / χ2（只能按自由度上下界核对，抓不到小的出入）、
  能认出两组和各组 n 的比较表（均值 ± SD、n(%)、`a/b` 计数、多类别变量）、回归表和方差分析表；
  多组均值比较表、只写 `p < 0.05` 的结果、没写自由度的 F 和 r 无法检查。配对设计的表会被当成独立样本重算——遇到配对/自身前后对照请判"可解释"。
- 末位数字只查表格和原始数据，Benford 只查表格：只写在正文里的数据（如逐个列出的测量值）v1.7 起不再参与。
- 表格算术只在表头/行名写明"合计/平均/n="时检查；百分比的分母按表头 n 推断，按有效样本或亚组算的会给出 `impliedN` 供你判断。
- 用原始数据重算只覆盖均值 ± 标准差（标准误）、中位数（四分位数）、例数（%）和组间比较的 P 值；回归系数、校正后的均值、混合模型、图里的数算不了。多个文件、多张工作表可以一起给，但不会跨表拼接。
- 参考文献解析对中文、GB/T 7714、APA、IEEE、Vancouver 常见格式是尽力而为；格式不规范的条目可能解析不出作者或年份（`parsed=false`），
  这些条目不触发离线信号，但仍在档案里供你核对。离线规则抓不到"格式完美但根本不存在"的文献，那要靠步骤 1d 联网核对。
- Crossref 收录以外的文献（多数中文期刊、书籍、学位论文、网页）联网也核对不了，查不到≠不存在。
- 数据检查依赖能从 docx 表格 / LaTeX `tabular` 中解析出数值；图片里的数据、公式渲染的数值无法读取。
- PDF 里的表格靠横线、列间空白和文字位置重建，没有横线的表只有紧跟在表题下面、列对得很齐、以数字为主时才读，其余的和全是文字的表读不出来（会列出，不会猜）；上标形式的引用编号（`结果¹²`）不用于引用核对；
  挨得很近的两个列标题可能留在同一格。扫描件不支持。有原稿时用原稿查得更全。
- 正文 GRIM/GRIMMER 只覆盖同一句里写明 n 的报告；正文与表格的比对只抓相邻数字对调这类笔误，不判断数字含义。
- 对比方法核查只覆盖能对应到参考文献的基线。付费墙论文、扫描版 PDF、数字只出现在图里的结果，脚本核对不了，要靠你检索或请作者核对；
  排行榜（Papers with Code 等）的数字可能与论文不同，以论文原文为准并注明版本；PDF 抽出的文本会丢表格结构，"原文同一行"只是近似；
  方法名换了叫法时可能漏检或误报"原文中没有该方法名"；多数中文期刊没有开放全文。
- 多篇互查（步骤 6）的数字要逐位相同才算，改过小数位、换算过单位的比不出来；图表只有整张沿用时才认得出，换了配色、截取一部分、
  用同一批数据重画的认不出来；正文句子只数逐字相同的，不是查重。
- "和上次相比"（步骤 5）只比较两次脚本信号，不判断改得对不对；两次用的版本不同时，增减也可能来自规则变化（`recheck.notes`）。
- 所有"造假"判断都需人工/模型确认；本工具只提供线索与报告。
