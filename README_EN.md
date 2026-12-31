<div align="center">

<img src="docs/assets/banner-en.gif" alt="geng-skills: pre-submission research-integrity self-check" width="100%" />

<h3>Check your own paper before someone else does.</h3>

<p>A pre-submission research-integrity self-check skill for AI assistants: data forensics, p-value recomputation,
reference and baseline checks, image near-duplicates, and a PDF report.<br/>
<b>Scripts only flag signals; the AI model reviews them.</b></p>

[![Stars](https://img.shields.io/github/stars/HoneyMeta/geng-skills?style=flat-square&logo=github&color=yellow)](https://github.com/HoneyMeta/geng-skills/stargazers)
[![Release](https://img.shields.io/github/v/release/HoneyMeta/geng-skills?style=flat-square&color=blue)](https://github.com/HoneyMeta/geng-skills/releases)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)](requirements.txt)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-Claude%20Code%20%7C%20Codex%20%7C%20OpenCode-10B981?style=flat-square)](SKILL.md)
[![License](https://img.shields.io/github/license/HoneyMeta/geng-skills?style=flat-square)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/HoneyMeta/geng-skills?style=flat-square)](https://github.com/HoneyMeta/geng-skills/commits)

[中文](README.md) · **English**

[Install and use](#-install-and-use) · [What it checks](#-what-it-checks) · [Sample report](#-sample-report) · [Limits](#️-limits)

</div>

> [!TIP]
> **New in v1.13: the tables computed again from the raw data.** Give it the raw data (Excel or CSV) together with the paper, and
> every mean, standard deviation, median, count and P value in the tables is computed again. What differs is marked, with the reason
> where it shows: a standard error printed as a standard deviation, two extreme values left out, a number copied from the
> row above. The data are read on your computer only. [See it →](#the-tables-computed-again-from-the-raw-data)
>
> v1.12: several of your own papers checked together for the same run of numbers and the same picture. [See it →](#several-papers-together)
>
> v1.11: PDF papers can be checked directly, with page numbers and an annotated copy with highlights; tables that do not
> line up are never guessed, they are listed and saved as pictures for the AI.
>
> v1.10: check a revised paper against the last result (gone, still there, changed, new); `.doc`, `.wps`, `.rtf` and `.odt`
> papers can be checked directly.
>
> v1.9: a redesigned report with signal counts and review progress, and an annotated Word copy with each signal as a comment.
>
> v1.8: fewer false alarms on clinical and experimental tables. Measured on 88 published open-access
> papers, the number with a high-risk signal fell from 49 to 11, and with a high or medium one from 72 to 48; in the 22
> regression documents, planted problems included, no high or medium signal was lost. Repeated numbers now have to be specific before they are
> reported (small integers, category codes and rounded P values are counted, not listed); an n (%) cell is first tried
> with the valid or subgroup n; `n = 11,640` is no longer read as 11; small gaps in P and χ² from rounding or
> truncation are low, unless they cross 0.05. Response-surface ANOVA tables and SPSS two-row regression headers are
> now read. What remains is still a lead, not a conclusion. [Read more →](#-what-it-checks)
>
> v1.7: no digit tests on prose; t and χ² without degrees of freedom; baseline, regression and ANOVA tables.
> v1.6: intervals, stars and effect sizes; AI-tool traces in references and images.

> The name honours 耿同学 (Geng), whose public investigations of research misconduct inspired this tool. It is
> meant for authors checking their own work, never for hiding misconduct.

geng-skills is a pre-submission research-integrity **self-check** skill for AI assistants (Claude Code, Codex,
OpenCode, Cursor, GitHub Copilot…). It reads LaTeX (`.tex` or a project folder) and Word (`.docx`, `.doc`, also `.wps`, `.rtf`, `.odt`) and PDF papers and
produces a PDF report. Deterministic scripts flag candidate problems; the AI model reviews each one (including
looking at the images) and writes the verdicts. Nothing in the report is a finding of misconduct.

<p align="center">
  <img src="docs/assets/architecture-en.webp" alt="How geng-skills works: input, deterministic scripts flag signals, the AI model reviews them, PDF report" width="100%" />
</p>

## 📸 Sample report

![geng-skills sample report](docs/assets/sample-report.png?v=20261220)

> The first two pages of the PDF report for the test manuscript [testdoc/clinical_paper.docx](testdoc/clinical_paper.docx),
> which has planted problems (table arithmetic, duplicate figure numbers, a fabricated reference). It opens with the
> number of script signals, the review progress and the overall conclusion, then an overview of the seven check groups
> ("not run" kept apart from "nothing found"), then each signal with its explanation, key numbers and the model's
> verdict; signals judged explainable come last. A Word paper also gets an annotated copy with the same signals as
> comments. The report is in Chinese.

A PDF paper gets a copy with highlights; click one to read the note (red high, orange medium, yellow low):

![annotated PDF](docs/assets/annotated-pdf.png)

> [testdoc/clinical_paper.pdf](testdoc/clinical_paper.pdf) is the same manuscript exported by Word; it gives exactly the
> same signals as the Word file.

### The tables computed again from the raw data

With the raw data there is no need to guess:

![paper and raw data compared](docs/assets/raw-data-check.png)

> From an invented paper with invented data in [testdoc/rawdata](testdoc/rawdata). Below each number is what the raw data give: green is the same,
> red is different. In red here: two extreme values left out (5.14 for 5.94), one person counted in the wrong row, a number copied from the row above,
> standard errors printed as standard deviations, and a P value of 0.021 that should be 0.333. Which row belongs to which column is worked
> out by the script; a row it cannot place is listed, not guessed.

### Several papers together

Each paper looks fine on its own; the repetition only shows side by side:

![cross-paper report](docs/assets/cross-report.png)

> From two invented papers in [testdoc/cross](testdoc/cross). Top: a tissue photo turned by 180° is the liver of the high-dose
> group in one paper and the lung of the model group in the other. Bottom: the same means and standard deviations are TNF-α in
> one and IL-1β in the other. A third signal, a survival curve that was saved again, is not in the picture.

## 🚀 Install and use

Install by telling your AI assistant:

> **Install the skill at https://github.com/HoneyMeta/geng-skills**

Then: **"Use geng-skills to check my paper for data and image integrity problems"** (add "and verify the
references online" to let the AI look up the references itself and, with `--verify-refs`, query Crossref, "and check the compared methods against their original papers
online" to allow `--fetch-baselines`, or "the raw data is in data/raw.xlsx" to have the tables computed again and the data file checked).
After revising: **"Use geng-skills to check the revised paper v2.docx again and compare it with the last result"**. A signal that
is gone only means the script no longer finds it; make sure the number was corrected against the raw data. By hand:
`geng_check.py data --input v2.docx --out findings2.json --previous findings.json --previous-verdicts verdicts.json`.

Several papers: **"Use geng-skills to check the papers in the folder papers together for reused data and pictures"**. A thesis that
contains its own papers, or a baseline taken over from the earlier paper, is legitimate; papers that cite each other get a
lower severity, and the AI judges each case and says why. By hand:
`geng_check.py cross paper1.docx paper2.pdf thesis.docx --out cross.json` (files of any supported format, or a folder), then
`geng_check.py report --findings cross.json --verdicts cross_verdicts.json --out cross_report.html`.

Optional dependencies: `pip install -r requirements.txt` (Pillow, reportlab, python-docx for the annotated Word copy,
PyMuPDF). For a `.docx` paper the report step also writes `<name>.geng-comments.docx`, a copy with every signal as a
Word comment; for a `.pdf` it writes `<name>.geng-comments.pdf` with highlights. `--no-annotate` turns it off. PDF papers
need PyMuPDF. If you have the LaTeX or Word source, use it: a PDF holds no table structure, so rows and columns are
rebuilt from positions and less can be checked.

## 🔍 What it checks

- **Numbers in tables**: terminal-digit uniformity, Benford's law, perfect arithmetic sequences,
  duplicated data blocks and rows, GRIM and SPRITE-lite (on request). Since v1.7 numbers in the text (section
  numbers, years, hyperparameters) no longer enter the digit tests: columns get the χ² test, and a whole table is
  flagged when one final digit takes half of its values ("they all end in 5"). Duplicates carry their row labels
  and column headers; the same method in two tables and identical count columns (n, Support, Params) are listed as
  info only. Since v1.8 a repeated run needs enough significant digits to be reported; repeats of small integers,
  category codes and rounded P values are only counted.
- **Reported statistics** (new in v1.2): `t(28) = 2.20, p = .036`, `F(2, 57) = …`, `r(48) = …`, `χ2(1) = …` and
  `z = …` are recomputed from the statistic and degrees of freedom, statcheck-style, allowing for rounding.
  A flipped significance decision is high risk; a result that only matches a one-tailed test is low. Chinese
  full-width and LaTeX notation are supported. A pile-up of exact p values just below .05 is reported as a weak
  p-hacking signal.
- **Text and references** (new in v1.2): tortured phrases left by paraphrasing tools ("profound learning" for
  deep learning), citation numbers beyond the reference list, uncited and duplicated entries, undefined LaTeX
  `\cite` keys. With `--verify-refs` (only after the user agrees) DOIs are checked on the Crossref API: DOI not
  found, DOI that belongs to a different title, cited work with a retraction or expression-of-concern notice.
  This helps catch fabricated (hallucinated) references.
- **Table arithmetic and two-group tables** (new in v1.5): `24 (51.1)` cells whose percentage cannot come from the
  group's n (the n values that would fit are listed), total rows/columns that are not the sum of their parts
  (multiple-choice tables and percentage columns not totalling 100 are skipped), mean rows that are not the mean,
  and group sizes in the text that do not add up to the total ("120 patients … 45 in each group"). Two-group
  comparison tables are recomputed from the summary data: **t** from mean ± SD and the two n (Student and Welch) and
  **χ²** from 2×2 counts (Pearson and Yates), allowing for rounding; only values outside every reading are flagged,
  and a flipped significance decision is high risk. A value that only fits if `±` is a standard error gets a
  separate info note. Degrees of freedom larger than any sample size in the paper are flagged, and a **sample-size
  ledger** (`sampleSizes`: every n with its sentence) lets the AI compare the abstract, methods, results and tables.
- **Intervals, stars and effect sizes** (new in v1.6): for OR / HR / RR the estimate, the 95% CI and the p value
  determine each other on the log scale. An interval that excludes 1 with P ≥ 0.05 (or includes 1 with P < 0.05) is
  high risk; other mismatches, a lower bound above the upper one and an estimate outside its interval are flagged too,
  in the text and in "OR (95% CI)" tables. Where a table note defines the stars, they must agree with the P column,
  with `coefficient (SE)` (N ≥ 100; normal and small-df t readings both tried) or with r and the stated N. Correlation
  matrices with |r| > 1, a diagonal other than 1 or mirrored cells that differ are flagged, and partial η² or R² must
  follow from the `F(df1, df2)` in the same sentence. `t = 2.20, df = 28`, `F2,57 = 3.15` and `r = .45, n = 30` are
  now recomputed as well.
- **Tests without degrees of freedom, baseline tables, regression and ANOVA tables** (new in v1.7):
  `（t=3.462，P=0.001）` and `（χ2=4.865，P=0.027）`, the usual form in Chinese journals, are checked against the
  p-value bounds over every possible df (t between df = 2 and df = ∞, χ² at least its df = 1 value); a p that no df
  can give is flagged, high when it claims significance that no df allows. Plain t or χ² columns in tables get the
  same check. Baseline-characteristics tables are read with a `t/χ2值` / `统计值` row, `18/42` counts and
  multi-category variables (χ² with k − 1 df). Regression tables (logistic, Cox, linear) are recomputed row by row:
  Wald = (B/SE)², t = B/SE, OR = e^B, 95% CI = exp(B ± 1.96·SE) and P. ANOVA tables: MS = SS/df,
  F = MS/MS(error), P, and the total row of one-way tables; tables with effect rows only (no error row) get MS = SS/df
  (v1.9).
- **AI-tool traces** (new in v1.6): reference entries carrying `utm_source=chatgpt.com`, `oaicite` or `turn0search3`
  are flagged and checked first (entries pasted from a chatbot answer are the likeliest to be wrong or not exist);
  such markers in the body text get a note. Images whose metadata marks them as AI-generated (IPTC
  `trainedAlgorithmicMedia`, C2PA, Stable Diffusion / ComfyUI parameters) are listed in `generatorMarkedImages`;
  missing metadata proves nothing.
- **Reference verification** (new in v1.5): every entry is parsed offline (GB/T 7714, APA, IEEE, Vancouver,
  best effort) and checked for years after today, reversed page ranges, malformed DOIs, **DOI prefixes that belong
  to a different publisher** than the journal (an IEEE journal with an Elsevier DOI), arXiv ids that contradict the
  year or cannot exist, and author–year citations (`Smith et al. (2021)`, `张三等（2021）`) with no matching entry or
  a different year. The dossier (`findings.references.json`) ranks the entries for checking and gives retrieval
  links; **the AI then verifies them online** with its own search tools and records 已核实 (verified, with the URL it
  opened) / 题录有误 (entry wrong) / 查无此文 (not found, possibly fabricated) / 引用内容与文献不符 (misattributed) /
  无法核实 (cannot verify) in `referenceVerdicts`.
- **Figure and table numbering** (new in v1.5, layout only): references to figures or tables that do not exist,
  duplicate or skipped caption numbers, captions never referenced, Word's "Error! Reference source not found",
  undefined or duplicate LaTeX labels. Reported in a separate section, not as integrity signals.
- **Consistency between numbers** (new in v1.3): `M = 3.47, SD = 1.20, n = 20` in the text gets **GRIM and
  GRIMMER** tests when the nearby text says the variable is integer-valued (Likert/rating scale, counts). It is only
  flagged if it is impossible under every reading (item mean or total, sample or population SD). A number in a
  sentence that cites a table, found in no table while a table holds the same digits with two neighbours swapped
  (95.3 vs 93.5), is flagged as a likely typo. `geng_check.py grimmer` runs GRIMMER by hand.
- **The tables computed again from the raw data** (new in v1.13): pass the `.xlsx` / `.csv` behind the paper with `--data-file`. Mean ± SD,
  median (quartiles), n (%), the n in the header and the P values of group comparisons are computed again. Which row belongs to which column
  is worked out from the numbers, so the names need not agree with the paper. Reasons it recognises: a standard error printed as a standard deviation, extreme
  values left out, the result of another group or row, a total that is not weighted by group size, one wrong digit. P values are tried with
  the t, Welch, rank-sum, paired, ANOVA and Kruskal-Wallis tests. Rows it could not place are `null` in
  `findings.rawmap.json`; the AI fills in what it is sure of and passes the file back with `--data-map`.
- **The raw data files themselves** (new in v1.3, rules rewritten in v1.13): terminal digits per column, identical rows with decimals, identical
  columns and repeated runs. ID columns, Likert answers, rounding, readings in steps of two and a baseline copied for the
  second visit are not flagged. On 167 public data files, the number with a high-risk signal fell from 82 to 13.
- **Comparison methods / baselines** (new in v1.4): comparison tables are re-read with their markup. Bold values
  that are not the best of their column, F1 outside [min(P, R), max(P, R)] or far from 2PR/(P+R), bounded metrics
  above 100 %, the same cited baseline with different values in two tables, and improvement claims ("improves …
  by 3.2 %", "提升了 3.2 个百分点") that no pair of table rows reproduces are flagged. A baseline dossier
  (`findings.baselines.json`) lists every baseline with its values, its citation resolved to the reference entry,
  retrieval links, the dataset statistics claimed in the text, and code/data links; **the AI then retrieves the cited
  papers itself** and checks each number against the original (same dataset, split, metric and setting).
  With `--fetch-baselines` (only after the user agrees) the cited papers are looked up on arXiv, OpenAlex and
  Crossref, open full text is cached in `baseline_sources/`, and the script reports values not found in or
  different from the source (high when the paper reports the baseline worse than its source), method names
  missing from the cited work, cited baselines that cannot be found anywhere (possibly fabricated), the
  proposed method's own numbers appearing in a cited paper, and dead code/data links. Disclosed re-runs (†,
  table notes, "we re-implemented …") are downgraded to info. The report gets a "对比方法核查" table from the
  model's `baselineVerdicts`.
- **Several papers together** (new in v1.12): runs of table numbers that are identical digit for digit in two papers (also when a
  column became a row; standard deviations are compared on their own) and pictures used in both. What matters is whether the
  names agree: the same numbers as TNF-α in one paper and IL-1β in the other are high risk; under the same name they are
  usually one experiment told twice, which both papers should say; cited baselines, sample sizes and two versions of one
  manuscript are only listed. Photos are found after resizing, saving again, rotating and mirroring; line, bar and heat-map
  charts after a change of format, size or margin.
- **Images**: every figure is extracted; byte-identical files, the same image inserted twice, and (new in v1.2)
  perceptual-hash near-duplicates: figures are split into panels and photo-like panels are compared under
  8 rotations/mirrorings, so resized, re-saved, cropped, rotated or mirrored reuse is found. Side-by-side preview
  images are written for the model to inspect. Panel splitting runs in Pillow's C code since v1.7, about 3 times
  faster on a document with a hundred figures.

## ⚠️ Limits

Images and numbers are compared within one paper or between the papers you give, never with published literature (that needs
a database such as ImageTwin or Proofig);
p-value recomputation needs the full statistic and degrees of freedom in the text, a t or χ² without df (bounds
only, so small errors pass), a two-group table with known group sizes, or a regression or ANOVA table (multi-group
mean tables and paired t-test summaries are not covered); digit tests read tables and raw data only, Benford's law tables only; offline reference checks cannot catch a
well-formatted reference to a work that does not exist, which is what the AI's online check is for; Crossref verification only
covers works registered with Crossref, so "not found" means "check by hand", not "does not exist". Baseline
verification only covers baselines that cite a reference; paywalled papers, scanned PDFs and numbers shown only
in figures cannot be checked by the script, and text extracted from PDFs loses table structure, so a "differs
from source" signal always needs a look at the original. The comparison with the last check compares script signals
only and does not judge whether a correction is right. Old formats need Word, WPS or LibreOffice on the computer; the
WPS conversion has not been tried on a computer with WPS yet.

Raw data: only means with SD or SE, medians, counts and P values of group comparisons are computed again, not regression coefficients, adjusted
means, mixed models or numbers in figures, and sheets are not joined. Tried on 122 public papers with data files: 63 had at least one number that
came out, 33 had ten or more; for the rest the data were incomplete or the printed numbers were converted or pooled. Of 251 agreeing numbers with one digit changed at random, 156 were marked;
nearly all others were listed as not found. When numbers
differ, first make sure that the file is the one used for the final analysis. The checks of the file itself look for copying; carefully invented data in which every
value is different are not found.

Several papers: numbers must be identical digit for digit (rounded or converted values are missed); runs shorter than four values
(three for a whole row or column), numbers with few digits and evenly spaced ones are not reported. Charts are recognised only
when the whole picture was reused, not when it was recoloured, cropped or redrawn from the same data. When one paper names things
in Chinese and the other in English, the AI decides whether they are the same. Unrelated public papers were compared pair by
pair without a false signal: 65 Word files (2,080 pairs, tables only) and 28 arXiv papers (378 pairs, 904 pictures). Of 270 drawn charts, each saved again in five ways, 82% were
found; 6 of 810 pairs with the same axes but other data were taken for the same chart, so look at the preview before
believing a chart signal.

PDF papers: scans without a text layer are refused (no OCR). A table without rules is read only when it stands right
under its caption, lines up well and is mostly numbers; text-only tables are not read; every table that was not read is
listed. Superscript citation numbers are not used for the citation checks. Compared row by row with the LaTeX source of
arXiv papers, 16 of the 22 comparable papers had at least 95% of the extracted number rows identical to the source; the other
six had 41–86%, partly because their source uses custom macros, partly because the tables are complicated. Check a
signal from a PDF against the page before acting on it.

## 📄 License

MIT
