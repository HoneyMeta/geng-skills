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
> **New in v1.6: intervals, stars and effect sizes, plus AI-tool traces.** `OR = 1.52 (95% CI 1.10–2.10), P = 0.21`
> (an interval and a p value that contradict each other), `0.050*** (0.045)` (three stars on a non-significant
> coefficient), |r| > 1 in a correlation matrix, and partial η² or R² that do not follow from F are recomputed from
> the numbers. References carrying `utm_source=chatgpt.com` or `oaicite` are checked first, and images whose metadata
> marks them as AI-generated (IPTC, C2PA, Stable Diffusion) are listed. [Read more →](#-what-it-checks)
>
> v1.5: the AI verifies references online; t and χ² recomputed from two-group tables; table arithmetic; sample-size
> ledger; figure and table numbering.

> The name honours 耿同学 (Geng), whose public investigations of research misconduct inspired this tool. It is
> meant for authors checking their own work, never for hiding misconduct.

geng-skills is a pre-submission research-integrity **self-check** skill for AI assistants (Claude Code, Codex,
OpenCode, Cursor, GitHub Copilot…). It reads LaTeX (`.tex` or a project folder) and Word (`.docx`) papers and
produces a PDF report. Deterministic scripts flag candidate problems; the AI model reviews each one (including
looking at the images) and writes the verdicts. Nothing in the report is a finding of misconduct.

<p align="center">
  <img src="docs/assets/architecture-en.webp" alt="How geng-skills works: input, deterministic scripts flag signals, the AI model reviews them, PDF report" width="100%" />
</p>

## 📸 Sample report

![geng-skills sample report](docs/assets/sample-report.png)

> A report generated for a test manuscript with fabricated data and a retouched t-SNE plot: risk table (data signals +
> model review), image forensics, overall conclusion and disclaimer. The report is in Chinese.

## 🚀 Install and use

Install by telling your AI assistant:

> **Install the skill at https://github.com/HoneyMeta/geng-skills**

Then: **"Use geng-skills to check my paper for data and image integrity problems"** (add "and verify the
references online" to let the AI look up the references itself and, with `--verify-refs`, query Crossref, "and check the compared methods against their original papers
online" to allow `--fetch-baselines`, or "the raw data is in data/raw.xlsx" to check the data file too).
Optional dependencies: `pip install -r requirements.txt`.

## 🔍 What it checks

- **Numbers in tables and text**: terminal-digit uniformity, Benford's law, perfect arithmetic sequences,
  duplicated data blocks and rows, GRIM and SPRITE-lite (on request). Reference-list years and page numbers are
  excluded from the digit statistics.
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
- **Raw data files** (new in v1.3): pass the `.xlsx` / `.csv` behind the paper with `--data-file`. Columns get
  terminal-digit tests (only when their range is wide enough), the sheet gets Benford, and identical rows with
  decimals, identical columns and repeated runs in continuous columns are reported. ID columns are skipped, and
  rows of Likert answers that happen to match are not flagged.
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
- **Images**: every figure is extracted; byte-identical files, the same image inserted twice, and (new in v1.2)
  perceptual-hash near-duplicates: figures are split into panels and photo-like panels are compared under
  8 rotations/mirrorings, so resized, re-saved, cropped, rotated or mirrored reuse is found. Side-by-side preview
  images are written for the model to inspect.

## ⚠️ Limits

Image comparison is within the paper only (no cross-paper database such as ImageTwin or Proofig);
p-value recomputation needs the full statistic and degrees of freedom in the text, or a two-group table with known
group sizes (multi-group ANOVA tables and paired t tests are not covered); offline reference checks cannot catch a
well-formatted reference to a work that does not exist, which is what the AI's online check is for; Crossref verification only
covers works registered with Crossref, so "not found" means "check by hand", not "does not exist". Baseline
verification only covers baselines that cite a reference; paywalled papers, scanned PDFs and numbers shown only
in figures cannot be checked by the script, and text extracted from PDFs loses table structure, so a "differs
from source" signal always needs a look at the original.

## 📄 License

MIT
