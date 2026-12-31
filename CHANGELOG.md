# Changelog

## 1.13.0 (2026-12-31)

The tables of the paper computed again from the raw data, and checks of raw data files with far fewer false alarms. Without `--data-file`
the checks of a paper are unchanged.

- `data --data-file raw.xlsx` now compares every mean ± SD (or SE), median (quartiles) and n (%) of the tables with the raw data, and with them the
  n in the header and the P column (`scripts/raw_match.py`, new, no dependency). Which row is which column, and which column is which
  group, is worked out from the numbers first; names only fill the gaps, so the files need not use the words of the paper. It reads
  one line per case with a group column, one column per group, labelled lines, and columns such as `SBP_pre` / `SBP_post`.
- New signals: `raw_value_mismatch`, `raw_count_mismatch`, `raw_n_mismatch`, `raw_p_mismatch`, `raw_table_mismatch`. `stat.problem` gives the
  reason when it shows:
  - the result of another group or of another row: high;
  - a standard error printed as a standard deviation, extreme values left out, a total that is not weighted by group size: medium;
  - any other difference: medium, high when a mean is off by half a standard deviation or the order of two groups turns round.

  Differences with one cause are one signal. When more than half of a table differs, the whole table is one signal: the file is then
  probably not the one that was analysed. Differences in the last digit are one low signal.
- P values are tried with the Student, Welch, rank-sum, paired t, signed-rank, ANOVA and Kruskal-Wallis tests, and only where the groups themselves
  come out.
- `<out>.rawmap.json` shows which raw column was used for what; what was not found is `null`. Fill it in and pass it back with
  `--data-map`. A column that does not exist is an error, never a guess.
- The report has a new section with the printed and the computed number of every cell; the comments in the Word copy sit on the cell.
- A re-check without the raw data lists these signals as not checked, not as gone.
- `testdoc/rawdata`: an invented paper and its invented data with five planted problems.

Checks of the raw data file itself, rewritten after a run on 167 public data files:

- Benford's law is no longer used there. Ordinary raw data break it: 123 of the 167 files had a signal.
- Terminal digits: each different value counts once; calculated values are skipped; rounding to 0 and 5, readings in steps of 2 and
  averages of a few answers are info.
- Repeated runs: chance is computed from how often the values occur; rising or falling runs are skipped; a baseline copied for the second
  visit is info, records listed twice are medium. More than five such signals in one sheet are cut to five, medium.
- Identical rows: high under different numbers, medium when the labels are identical too (one line entered twice).
- Files with a high signal: 82 before, 13 now; high or medium: 134 before, 31 now. The price, measured with copies planted in invented
  lab data (120 runs each): 4 values pasted lower in a column are found in 88% (99% before), 6 in 95%, a line copied under a new number
  in 98% (100% before). A slight bias of the last digits in a column of 200 values is now hardly ever reported (5%, 71% before).

Measured on 122 public papers with data files: in 63 at least one number came out, in 33 ten or more; 1,594 numbers agree, 21 are
close, 45 differ, and for 6,203 no column was found. The 45 were checked by hand against the data; none was placed wrongly. Then 251
of the agreeing numbers got one wrong digit, one at a time: 62 of 76 counts and 94 of 175 means were marked as different, nearly all
others were listed as not found.

Not covered: regression coefficients, adjusted means, mixed models, numbers in figures, and data spread over sheets that would have to be joined.

## 1.12.0 (2026-12-30)

Several papers checked together: the same numbers or the same picture in two of them. The checks of a single paper are unchanged,
apart from the three points at the end.

- `cross paper1.docx paper2.pdf thesis.docx --out cross.json` (or a folder; formats can be mixed; `scripts/cross_check.py`, new).
  Only the given papers are compared, on this computer. `report --findings cross.json` writes a separate HTML report with both sides
  next to each other (`scripts/cross_report.py`, new).
- `cross_table_overlap`: runs of table numbers that are identical digit for digit (four in a row, or a whole row or column of three),
  also when a column became a row; standard deviations are compared on their own. Runs with too few significant digits and evenly
  spaced ones are only counted. The names next to the numbers decide the severity:
  - different names: high;
  - names that cannot be compared (no header, one Chinese and one English): medium, left to the model;
  - same names: medium when they make up half of a table, otherwise low; one paper's "ours" under a new name in the other: medium;
  - baselines shared by two comparison tables, sample sizes, two versions of one manuscript or a thesis containing the paper: info;
  - medium becomes low when one paper cites the other.
- `cross_image_reuse`: the same file; photos that were resized, cropped or saved again (medium), rotated or mirrored (high); charts and
  drawings saved in another format, size or with other margins (medium). Previews are in `cross_files/_cross_*.png`.
- For every pair the report says whether one cites the other and how many sentences are identical.
- `testdoc/cross`: two invented papers with a rotated photo, a column under another name and a chart that was saved again.
- Single papers: colour bars beside heat maps are no longer compared as photos (two grey bars could count as a rotated copy);
  pictures of a Word file now carry their figure title, so `reusedImages.contexts` is filled as it already was for LaTeX and PDF.

Measured: unrelated public papers gave no signal at all: 65 Word files (2,080 pairs, tables only) and 28 arXiv papers (378 pairs,
194 tables, 904 pictures). Of 300 columns copied
into another table under a new name, 169 were found; the rest were small integers, had few digits or were evenly spaced. Of 270 drawn
charts, each saved again in five ways, 82% were found; 6 of 810 pairs with the same axes and other data were taken for the same chart.

Not found: numbers that were rounded or converted to another unit; charts that were recoloured, cropped or redrawn from the same data.

## 1.11.0 (2026-12-27)

Check a PDF paper directly, with the signals marked in a copy of the PDF.

- PDF input: `data`, `images` and `report` accept `.pdf` (needs PyMuPDF 1.23+). `scripts/pdf_source.py` (new) rebuilds paragraphs,
  captions, tables and the reference list from the positions on the page and writes them to `<name>.converted.docx`; from there on
  every check is the same as for a Word paper.
  - Tables: three-line and boxed tables, grouped headers, labels spanning rows, landscape pages, stars and exponents. A
    captioned table without any lines is read only when its columns line up and it is mostly numbers.
  - Tables whose columns do not line up are never guessed. They are listed in the terminal and in the report ("PDF 里没有检查到的内容")
    and saved as pictures in `<name>.unread_tables/`, so that the model can look at them.
  - Margin line numbers of submission templates, running heads and page numbers are dropped.
  - Scans without a text layer, encrypted and damaged files are refused with a reason.
- Every signal from a PDF has `page`; the report writes the page and the table number used in the paper.
- Annotated PDF (`scripts/pdf_comments.py`, new): `<name>.geng-comments.pdf` highlights the numbers, sentences or entries concerned,
  coloured by severity, with the same notes as the Word comments. Signals on one spot share one mark. The original file is not changed.
- Pictures from a PDF (`scripts/pdf_images.py`, new): embedded originals with reuse counts, strips joined, vector figures
  rendered; repeated logos, small icons and page backgrounds are skipped.
- Fewer false signals, for Word and LaTeX papers as well:
  - references: `[27]–[31]` counts as a range, citations inside tables count as cited, `2019–2045` as a page range and
    `number 1911` as a paper number are not years, the year right after the authors is used (AAAI/ACL style), PNAS Nexus is not PNAS;
  - an appendix after the reference list is now checked like the rest of the text;
  - numbering: captions longer than 220 characters, "Fig 1" without a dot, and "Fig. 3b is …" as a sentence;
    duplicate captions are compared over the full title;
  - "bold is not the best": methods listed again for a second data set are compared within their own block.
- A place that names two tables no longer repeats the file name.
- `testdoc/clinical_paper.pdf`: the sample manuscript exported by Word; it gives the same 13 signals as the `.docx`.
- Python 3.9: `requirements.txt` keeps reportlab below 5.1. Newer versions install on 3.9 but refuse to be imported, so the report
  silently became HTML.
- Tests run on GitHub (Windows, macOS, Linux; Python 3.9 and 3.13).

Measured on arXiv papers against their LaTeX source: in 16 of the 22 comparable papers at least 95% of the extracted number rows
are identical, in the other six 41–86%. Check a signal from a PDF against the page before acting on it, and use the
LaTeX or Word source when there is one.

## 1.10.0 (2026-12-23)

Check a revised paper against the last self-check, and read `.doc` / `.wps` / `.rtf` / `.odt`. The checks themselves are
unchanged: the same paper gives the same signals as 1.9.0.

- Re-check: `data --previous <old findings.json> [--previous-verdicts <old verdicts.json>]` (`scripts/recheck.py`, new). Every
  finding gets `previous.status`:
  - `same`: type, place and numbers unchanged, or only the table, figure or entry number moved (`movedFrom`); the old
    verdict is carried over and marked "沿用上次" in the report;
  - `changed`: the same problem at the same place with other numbers; it needs a new verdict, and the report shows the
    old numbers and the old verdict;
  - `new`.
  Findings that are gone are listed in `recheck.resolved` with their old verdict. The report and the terminal say that this
  only means the script no longer finds them: the author still has to confirm that the numbers were corrected
  against the raw data. Findings of a check that did not run this time (`--verify-refs`, `--fetch-baselines` or
  `--data-file` left out) go to `recheck.notRechecked` and never count as gone.
- Report: a "和上次相比" section (gone, still there, changed, new, not checked this time) and a tag on every signal; the Word
  comments of new and changed signals say so. A report without `--previous` looks as before.
- `report` notices when it is given last time's `verdicts.json`: its ids belong to the old findings, so only the
  carried verdicts are used. Verdicts on references, compared methods and images are not carried over automatically.
- `findings.json` has `toolVersion`; a comparison across versions says that the rules may have changed as well.
- Old formats: `data`, `images` and `report --input` accept `.doc`, `.wps`, `.rtf` and `.odt` (`scripts/legacy_doc.py`, new,
  standard library only). A temporary copy is converted, with macros disabled, by the Microsoft Word, WPS or LibreOffice on
  the computer to `<name>.converted.docx` in the output folder; the original is never opened. macOS's `textutil` is not
  used, because it turns tables into paragraphs and the table checks would silently find nothing. Damaged and
  company-encrypted files are refused with an explanation. The WPS conversion has not been tried on a computer with WPS yet.
- User-Agent `geng-skills/1.10`.

## 1.9.0 (2026-12-20)

A report that reads like a report, the signals marked in the Word file, and one more ANOVA check.

- Report (`geng_check.py report`, HTML and PDF from one view model, `report_view`):
  - no overall score; the top shows the number of high, medium and low script signals and the review progress,
    `判读后：确认问题 x · 需复核 y · 可解释 z`, plus `· 未判读 n` when some are not judged; with no verdicts at all it
    says "模型尚未判读，以下只是脚本筛出的信号，不是结论。";
  - an overview of seven check groups (data, statistics and table arithmetic, references, compared methods, text
    traces, figure and table numbering, images), each "未发现" (checked, nothing found), "未检查（reason）" or the
    counts per risk;
  - signals in three columns (signal / explanation and numbers / verdict), sorted by risk, then confirmed → needs
    review → not judged; `stat` is written out as 2–4 labelled numbers instead of raw JSON (`stat_pairs`);
  - signals judged 可解释 move to a short table at the end; verdict colours red / amber / grey;
  - PDF rows are no longer split across pages (a row taller than a page still may be), section titles do not end a
    page, page numbers in the footer.
- Annotated Word copy (`docx_comments.py`, new): for a `.docx` paper `report` also writes
  `<name>.geng-comments.docx` next to the report, one Word comment per signal (author `geng-skills`), anchored on the
  cell, the sentence, the table caption or the reference entry; caption-number gaps go on the first caption of
  that kind and signals about the whole document (P-value bunching) on the title paragraph, with their scope; signals judged 可解释 are not annotated; the original
  file is not changed (checked by hash). Tables are numbered as `data` reads them (every `w:tbl`, nested ones
  included; `gridSpan` columns). `--input` names the original, `--no-annotate` turns it off. Needs python-docx 1.2 or
  later (optional, added to `requirements.txt`); without it the report is written as before.
- ANOVA tables with effect rows only (`model_table_check.py`): a table with SS, df and MS columns but no error row
  (Type III tables printed without the residual) gets MS = SS/df checked when at least two rows have an integer df;
  `anova_table_inconsistent` with `stat.effectOnly`. On the 158 test documents: 7 more tables read, no new signal.
- User-Agent `geng-skills/1.9`.

## 1.8.0 (2026-12-15)

Fewer false alarms on papers with real clinical and experimental tables. Measured on 88 published open-access papers
(converted to Word): documents with a high signal 49 → 11, with a high or medium one 72 → 48; regression and ANOVA tables
read 33 → 45. On the 48 Word documents of 1.7: high 5 → 2, high or medium 7 → 4. In the 22 regression documents,
planted problems included, no high or medium finding is lost.

- Duplicates (`geng_check.py`): a repeated run has to be informative. `duplicate_information` adds up the significant digits beyond
  the first (at most 3) of every distinct value.
  - blocks: reported from 6 on, or when 15 or more values with 3 or more distinct ones repeat (not row labels in a first
    column); 4–5 with four or more distinct values → info, `stat.expected = "few_digits"`; the rest is counted in
    `stats.duplicatesSkippedLowInformation`, and `data` prints the number;
  - rows: reported from 4 on, or with three distinct values of two or more significant digits; a two-value row with an
    integer (count and percentage) is not;
  - new info reasons in `stat.expected`: `symmetric_matrix`, `ss_equals_ms`, `percent_column`, `overall_column`;
  - cells such as "Stage 1", "Model 2", "Group A (n = 63)" are labels, not numbers.
- Terminal digits: columns spanning fewer than 30 units of the last digit and percentages derived from counts are not
  tested; columns on a 0 or 0/5 grid are info (`stat.coarseGrid`). All fives are still high.
- Reported statistics (`stats_check.py`, `interval_check.py`):
  - `n = 11,640` is 11640 (it was 11); a row with its own n in the label is not recomputed with the column n;
  - a truncated P (0.0468 as 0.04) and the smallest printed P ("P = 0.001" for .000) are consistent; an exact P that is
    off by less than a factor 1.25, or below .01 like the recomputed one, is low with `stat.smallGap` — never when the
    two lie on different sides of .05;
  - χ² within 5 % of a recomputed value and no significance flip → low with `stat.smallGap`;
  - "p < 0.01 and …" is no longer cut to "p < 0.0"; |z| > 30 is skipped (a U or W statistic);
  - OR / HR / RR in a header must be words of their own, and a caption no longer turns an "Estimate" or Cramér's V column
    into a ratio.
- n (%) and totals (`table_math_check.py`):
  - `count_percent_mismatch` is graded by cells that no smaller denominator explains: 3 or more high, 1–2 medium, none low. A smaller
    denominator explains a cell when it is at least 90 % of the column n, when it also fits another mismatched cell of the
    row or column, or when it would fit by chance in at most 10 % of cases; a stated denominator (`24/47 (51.1)`) is
    final. `stat.unexplained`, `stat.smallerDenominatorFits`, `explicitDenominator` per cell;
  - row percentages and ratios (`42/37 (1.14)`) are skipped;
  - totals of ANOVA tables, nested subtotals and decimal "totals" up to 1 (overall reliability) are skipped.
- Regression and ANOVA tables (`model_table_check.py`): headers such as Standard error, t value, F-Value, Degrees of
  Freedom, Prob > |t|; SPSS two-row headers; response-surface ANOVA (Model, Residual, Lack of Fit, Pure Error, Cor Total).
- Numbering: "Supplementary Table 3", "Extended Data Fig. 7" and 附表 3 are not Table 3; "Table 1, 76.7% of …" does
  not refer to a table 76.7.
- User-Agent `geng-skills/1.8`.

## 1.7.0 (2026-12-13)

- Fewer false alarms on honest papers (`geng_check.py`, `refs_check.py`):
  - numbers in the text no longer enter the terminal-digit and Benford tests (section numbers, years,
    hyperparameters and 9x % accuracies flagged almost every real paper as "全文+表格"); terminal digits are tested per
    column (χ², n ≥ 30) and per table with `check_dominant_terminal_digit` (one digit ≥ 50 % of the main values, exact
    binomial × 10, location `#表N`, `stat.scope = "table"`; SDs after ± and percentages in brackets excluded, repeated
    values in a column counted once, skipped when a column of that table already fired; digit 0 is info: padding and
    rounding); Benford per column only (n ≥ 50, span ≥ 2 orders) and in raw-data files;
  - `table_numeric_series` keeps `rowLabels`, `columnHeaders`, `columnRows`, `rowColumns`; a label cell such as
    `CAM++ [14]` whose only number is a citation is text, not 14;
  - cross-table `duplicate_row` is info with `stat.sameEntity = true` when the row labels name the same thing
    (equal after normalising, one is the bracketed alias of the other, or both are Ours / Proposed / 本文 / 所提);
    `duplicate_data_block` is info (`stat.expected`) for integer blocks under count headers (样本数, 例数, Support,
    Samples, #, n, Params, 参数量, Size) or for row blocks of the same entity in different tables; `stat.labels`,
    `stat.columnHeaders`; same-table duplicates and different labels stay high / medium;
  - `check_numeric_citations` skips brackets containing 0 and two-number brackets next to 区间 / 范围 / 之间 / ∈ /
    between / range / within (`[0, 6]`, "范围为[1, 100]").
- t and χ² without degrees of freedom (`stats_check.py`): `check_tests_without_df` reads `t=3.462，P=0.001`,
  `t值=…`, `χ2=…，P=…` (comparison wording required in the sentence for t; P followed by a unit is skipped) and checks
  P against the bounds over every df (t between df = 2 and df = ∞, χ² at least its df = 1 value, with the rounding of
  the statistic): `reported_p_inconsistent` with `stat.dfUnknown`, `stat.pBounds`; high when significance is claimed
  and no df allows it, low when one-tailed fits, else medium. `check_table_tests_without_df` does the same for a plain
  t / χ² column (or row) plus a P column (or row) in tables the two-group recompute cannot read.
  `stats.reportedTestsNoDf`; `data` prints "另有 M 处未写自由度，按上下界核对".
- Baseline-characteristics tables: statistic rows `t/χ2值`, `χ2/t`, `t/χ²`, `统计值`, `统计量`, `检验值`; `a/b` count
  cells (男/女, 有/无) when a + b equals the group n; multi-category variables (a variable row carrying the statistic
  or the first category carrying it, then 2–6 n(%) rows adding up to both group sizes) recomputed as k×2 Pearson χ²
  with df = k − 1 (Yates also tried for k = 2), P at df = k − 1; skipped when an expected count is below 1 or more
  than 20 % are below 5.
- Regression and ANOVA tables, new module `scripts/model_table_check.py`:
  - `regression_row_inconsistent`: Wald = (B/SE)², t or z = B/SE, OR / HR / Exp(B) = e^B, 95 % CI = exp(B ± 1.96·SE),
    P from the Wald (df 1) or t (df between 10 and ∞), interval arithmetic on rounding plus 2 % slack; medium, high on a
    significance flip or three or more rows in one table; β alone is used only with a Wald or OR column, B preferred
    over Beta;
  - `anova_table_inconsistent`: MS = SS/df, F = MS/MS(error) with exactly one error row, P from F(df, df error), total
    SS and df of one-way tables (not with an intercept row);
  - `stats.modelTablesChecked`.
- Images: `split_panels` builds a dark-pixel mask once and takes row / column profiles with Pillow's box resize
  (108-picture manual: 36 s → 12 s, same near-duplicate pair).
- User-Agent `geng-skills/1.7`.

## 1.6.0 (2026-12-12)

- Ratio confidence intervals, new module `scripts/interval_check.py` (text and tables, offline):
  - `ci_p_inconsistent`: OR / HR / RR (and 比值比 / 风险比) with a 90/95/99% CI and a p value; p recomputed from the
    log-scale Wald interval over the rounding of every number (geometric centre also tried, 1.5× slack). high when the
    interval's side of 1 contradicts the p value's side of alpha (`decisionError`), else medium;
  - `ci_bounds_invalid` (medium): lower bound above the upper bound, estimate outside its interval, ratio bound ≤ 0;
  - `ci_asymmetric` (low): estimate far from √(L·U);
  - skipped: credible intervals, bootstrap / exact / profile-likelihood / Firth intervals, P for trend / interaction,
    adjusted p values; "OR (95% CI)" columns and OR + 95% CI column pairs in tables.
- Significance stars, new module `scripts/star_check.py` (only tables whose note defines the stars):
  - `significance_star_mismatch` (medium; high with three or more cells in one table): stars against the P column,
    against `coefficient (SE)` or `(t)` in regression tables (note must say what the brackets hold, N ≥ 100; p taken
    between the normal and a t(30) reading, t(10) with clustered errors), and against r with the stated N (df = N − 2);
  - `correlation_matrix_invalid` (medium): |r| > 1, diagonal other than 1 (unless the note says it holds reliabilities
    or √AVE), mirrored cells that differ.
- `stats_check`: new notations `t = 2.20, df = 28, P = …`, subscript `F2,57 = …`, `χ2 = 4.12, df = 1, P = …`,
  `r = .45, n = 30, p = …` (df = n − 2); `effect_size_inconsistent` (medium): partial η² or R² in the same sentence as
  `F(df1, df2)` must equal F·df1 / (F·df1 + df2) within rounding (plain η², adjusted R², ΔR² skipped); LaTeX `\eta`.
- AI-tool traces: `reference_ai_tool_artifact` (medium, always `verifyFirst`, higher priority) for `utm_source=chatgpt.com`,
  `oaicite`, `contentReference`, `turn0search3`, `【n†source】`, `chatgpt.com/share/`, `perplexity.ai/search` in a
  reference entry; `ai_tool_artifact_in_text` (low) for the same markers in the body.
- Images: zero-dependency metadata scan; each image gets `metadata` {software, markers} and the manifest lists
  `generatorMarkedImages` (IPTC DigitalSourceType trainedAlgorithmicMedia / compositeWithTrainedAlgorithmicMedia in XMP
  or C2PA, Stable Diffusion WebUI `parameters`, ComfyUI `prompt` + `workflow`, a generator name as software). Software
  alone is context; missing metadata proves nothing.
- `stats.summaryTablesChecked` now counts two-group tables checked, not findings. User-Agent `geng-skills/1.6`.

## 1.5.0 (2026-12-08)

- Reference verification, new module `scripts/reference_audit.py`, always run by `data` (offline):
  - every reference entry is parsed (authors, year, title, venue, volume/issue/pages, DOI, arXiv id; GB/T 7714,
    APA, IEEE, Vancouver and Chinese entries, best effort);
  - findings `reference_year_implausible` (year after today; in press / 待刊 may be one year ahead),
    `reference_pages_implausible` (end page before start page, `1123-35` expanded), `reference_doi_malformed`,
    `reference_doi_publisher_mismatch` (venue of one publisher, DOI prefix of another: IEEE, ACM, Nature, Science,
    PNAS, PLOS, Frontiers, APS, JAMA, NEJM, Springer LNCS, MDPI, Elsevier), `reference_arxiv_inconsistent`
    (entry year before the arXiv id's year, or an impossible id), `author_year_citation_unmatched`
    (`Smith et al. (2021)`, `(Smith & Lee, 2021; Wang, 2019)`, `张三等（2021）` with no matching author; only in
    author-year documents) and `citation_year_mismatch`;
  - a reference dossier in `findings.json` (`references`) and `<out>.references.json` (`--references-out`): parsed
    fields, signals, citing sentences, priority and `verifyFirst` (all entries up to 40, else the top 20 plus every
    entry with a signal), placeholder-name flag and retrieval links (doi.org, arXiv, Crossref, Google Scholar,
    百度学术, CNKI);
  - `--today YYYY-MM-DD` to reproduce an old report.
- SKILL.md step 1d: with the user's consent the model verifies the `verifyFirst` entries online with its own
  search tools and writes `referenceVerdicts` (已核实 / 题录有误 / 查无此文（疑似虚构）/ 引用内容与文献不符 /
  无法核实); "已核实" requires the URL actually opened. New reference `references/reference_red_flags.md`.
- Table arithmetic, new module `scripts/table_math_check.py`:
  - `count_percent_mismatch` (n (%) cells vs the column / header / stated n, rounding and truncation allowed,
    `impliedN` lists the n values that would fit; high with three or more cells in one table);
  - `table_total_mismatch` (total rows and columns; subtotal rows; percentage columns only when the total is 100;
    multiple-choice tables skipped) and `table_average_mismatch` (low; weighted means and descriptive SD/min/max
    skipped);
  - `subgroup_sum_mismatch` in the text (sex, "each group", English groups, two-group pairs; sentences that mention
    exclusions or dropouts are skipped);
  - a sample-size ledger `sampleSizes` (every n in the text and table headers with its role and sentence).
- Two-group summary tables (`scripts/stats_check.py`): `reported_t_inconsistent` (mean ± SD and the two n,
  Student and Welch, rounding intervals; a value that only fits as a standard error is an info note with `fitsIfSE`),
  `reported_chi2_inconsistent` (2×2 counts, Pearson and Yates; expected counts below 1 and multi-category rows
  skipped), the table's P column checked as `reported_p_inconsistent`; high when the recomputation flips the
  significance decision. Column layout (two `n=` columns, a statistic column) and row layout (two group rows, an n
  column, t and P rows) are recognised. `df_exceeds_sample`: degrees of freedom larger than any sample size.
- Figure and table numbering, new module `scripts/numbering_check.py` (layout hygiene, at most medium, reported in
  a separate section): `figure_table_ref_missing`, `caption_number_duplicate`, `caption_number_gap` (flat and
  chapter numbering), `caption_never_referenced`, `duplicate_caption_text`, `broken_field_reference` (Word's
  "错误！未找到引用源" / "Error! Reference source not found"); LaTeX `undefined_label_reference`,
  `duplicate_label`, `float_label_unreferenced`.
- Report (PDF and HTML): "参考文献问题" count, a "参考文献核查（离线信号 + 模型逐条核对）" section with a summary
  of the dossier and the model's verdicts, a "图表编号与交叉引用" section kept out of the main risk table; new
  Chinese names for the finding types.
- `references/data_red_flags.md` sections 17–19 (table arithmetic, two-group tables, sample-size ledger);
  `references/report_format.md` updated.
- Example `testdoc/clinical_paper.docx` (two-group clinical paper with planted arithmetic, statistics, numbering and
  reference problems); tests `tests/test_reference_audit.py`, `test_table_math.py`, `test_summary_tables.py`,
  `test_numbering.py` (79 tests in total).
- Crossref / OpenAlex user agent now `geng-skills/1.5`.

## 1.4.0 (2026-11-23)

- Baseline verification (comparison methods checked against their cited sources), new module
  `scripts/baseline_check.py`, always run by `data`:
  - comparison tables are re-parsed with their markup (LaTeX `\textbf` / `\cite` / `\multicolumn` / †*,
    DOCX bold runs, captions and table notes); rows are classified as proposed / baseline / ablation variant,
    and every baseline's citation (`\cite` key, `[12]`, author-year, or "X~\cite{…}" in the text) is resolved
    to its reference entry with DOI, arXiv id, year, title guess and retrieval links;
  - offline findings `best_marked_not_best`, `metric_inconsistent` (F1 vs P/R, bounded metrics, negative SD),
    `baseline_value_inconsistent` (same cited baseline, same column, two tables), `improvement_claim_mismatch`
    (English and Chinese improvement claims vs absolute / relative / averaged differences in the tables);
  - a baseline dossier in `findings.json` (`baselines`) and `<out>.baselines.json` (`--baselines-out`), with
    dataset statistics claimed in the text and code/data links.
- `data --fetch-baselines` (opt-in, network): cited baselines are resolved on arXiv / OpenAlex / Crossref,
  open full text (arXiv HTML, arXiv PDF or open-access PDF via PyMuPDF) is cached in `baseline_sources/`;
  findings `baseline_value_not_in_source`, `baseline_value_differs_from_source` (high when the baseline is
  reported worse than in its source and no re-run is disclosed), `baseline_name_not_in_source`,
  `cited_baseline_not_found`, `baseline_source_abstract_only`, `proposed_results_in_cited_work`,
  `claimed_link_unreachable` (GitHub API / HEAD), `baseline_newer_than_paper` (`--paper-year` or `\date`).
  Polite per-host pacing, `--max-baseline-papers` (default 30), network errors recorded in `fetchErrors`.
- SKILL.md step 1c: the model retrieves the cited papers itself, classifies each baseline (一致 / 基线被压低 /
  设置不同 / 原文无此结果 / 引用张冠李戴 / 无法核实 …) and writes `baselineVerdicts` into `verdicts.json`;
  new reference `references/baseline_red_flags.md`.
- Report: new "对比方法核查" section (PDF and HTML) with a summary of the automated signals; finding types are
  shown with Chinese names.
- Example `testdoc/baseline_paper.tex` (real CIFAR baselines with planted problems); tests in
  `tests/test_baselines.py` (offline, fake fetch).
- Fixes: `\_` in `\bibitem` DOIs; `.bib` entries keep `eprint` / `url`; Crossref user agent now `geng-skills/1.4`.

## 1.3.0 (2026-11-22)

- GRIMMER: `geng_check.py grimmer` tests whether a reported mean and SD can both come from integer data
  (sum parity and minimum sum of squares; sample or population SD; multi-item scales via `--items`).
- Automatic GRIM / GRIMMER on means reported in the text (`M = 3.47, SD = 1.20, n = 20`,
  `3.47 ± 1.20 (n = 20)`, `均分为 3.47（SD = 1.20，n = 20）`), only when the sentence or the two before it
  say the data are integer-valued (Likert, rating, count, 量表, 评分 …), and only when every reading
  (item mean or total, sample or population SD) is impossible. New finding types `grim_inconsistent` and
  `grimmer_inconsistent` (medium; high once the model confirms integer data).
- `text_table_mismatch`: a number in a sentence that cites a table, found in no table (rounding and
  % / fraction allowed), while a table holds the same digits with two neighbours swapped.
- Raw data files: `data --data-file raw.xlsx` (repeatable; .csv / .tsv / .txt / .xlsx, zero
  dependencies). Terminal digits per column (only when the range spans 50+ steps of the last digit),
  Benford per sheet, identical rows with decimals, identical columns (`duplicate_column`), repeated runs in
  continuous columns. ID columns are skipped; spreadsheet trailing zeros are restored per column.

## 1.2.0 (2026-11-12)

- statcheck-style p-value recomputation, p-value bunching, tortured phrases, reference-list checks with
  optional Crossref verification, perceptual near-duplicate image panels.

## 1.1.0 (2026-10-08)

- Fewer false positives in data forensics; image reuse detection in DOCX.
