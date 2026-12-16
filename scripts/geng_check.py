#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
geng_check.py — geng-skills 论文诚信自检工具（数据取证 + 图像抽取 + 报告生成）

灵感来自 "耿同学" 的学术打假方法：从【数值数据异常】和【图片 PS 痕迹】两个方向，
在投稿前帮作者做一次科研诚信自检（self-check），而不是事后逃避检测。

设计原则（与 ai-check 一致）：
  - 确定性脚本只负责【筛信号】：抽数据、跑统计、抽图片、算哈希；不下"造假"结论。
  - 是否真的有问题，由【模型（含视觉能力）判读】，以避免误报。
  - 零硬依赖：docx 用标准库 zipfile 解析（不需要 python-docx）；PDF 缺 reportlab 时降级出 HTML。

子命令：
  data    从 .docx / .tex / 目录抽取数值表并运行取证统计 -> findings.json
          （同时重算正文报告的 t/F/r/χ2/z 检验 p 值、检查 p 值在 0.05 下方堆积、扭曲短语、
          参考文献编号/重复；加 --verify-refs 时联网到 Crossref 核对 DOI、撤稿声明；
          v1.4 起还做对比方法核查：对比表加粗/指标自洽/提升幅度，写出 baselines.json 档案，
          加 --fetch-baselines 时联网取回被引对比方法的原文并核对数值；
          v1.5 起还做参考文献离线核查（年份/页码/DOI/arXiv/作者–年份引用，写出 references.json 档案）、
          表格算术（例数与百分比、合计、平均、分组人数）、两组汇总表的 t/χ² 重算、图表编号与交叉引用）
  images  从 .docx / .tex / 目录抽取所有图片 + 生成清单 manifest.json（可选缩略图拼版）
  grim    GRIM 自洽检验：给定 均值/样本量/小数位（可选题目数），判断报告均值在数学上是否可能
  sprite  SPRITE-lite：给定 均值/标准差/样本量/取值上下界，判断报告标准差在数学上是否可能
  report  合并 findings.json + 模型给出的 verdicts.json -> report.pdf（缺 reportlab 则 report.html）

用法示例：
  python geng_check.py data   --input paper.docx --out findings.json
  python geng_check.py data   --input paper.tex  --out findings.json
  python geng_check.py images --input paper.docx --out-dir extracted_images --contact-sheet
  python geng_check.py grim   --mean 3.45 --n 20 --decimals 2
  python geng_check.py sprite --mean 2.0 --sd 3.0 --n 20 --min 1 --max 7
  python geng_check.py report --findings findings.json --verdicts verdicts.json --out report.pdf
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime

# Windows 控制台默认可能是 GBK/cp1252，强制 UTF-8 输出，避免中文打印报错。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

SCHEMA_VERSION = 1

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import baseline_check  # noqa: E402
import consistency_check  # noqa: E402
import numbering_check  # noqa: E402
import rawdata_check  # noqa: E402
import reference_audit  # noqa: E402
import refs_check  # noqa: E402
import interval_check  # noqa: E402
import model_table_check  # noqa: E402
import star_check  # noqa: E402
import stats_check  # noqa: E402
import table_math_check  # noqa: E402

# ---------------------------------------------------------------------------
# 数字解析
# ---------------------------------------------------------------------------

# 匹配：可选符号、千分位、整数/小数、科学计数。保留原始字符串以便分析"末位数字"。
NUM_RE = re.compile(r"(?<![\w.])([-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-+]?\d+\.\d+|[-+]?\.\d+|[-+]?\d+)(?:[eE][-+]?\d+)?(?![\w])")


def parse_number(token):
    """把原始 token 解析成 (float值, 清洗后的数字串)；失败返回 None。"""
    raw = token.strip()
    cleaned = raw.replace(",", "")
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return val, cleaned


def normalize_number_text(text):
    """统一 Word/LaTeX 里常见的数字写法：Unicode 负号、全角数字/小数点。"""
    return (text.replace("−", "-").replace("–", "-")
            .translate(str.maketrans("０１２３４５６７８９．", "0123456789.")))


def extract_numbers_from_text(text):
    """返回 [(float, cleaned_str)]。"""
    out = []
    for m in NUM_RE.finditer(normalize_number_text(text)):
        parsed = parse_number(m.group(0))
        if parsed is not None:
            out.append(parsed)
    return out


# 表格单元格里的 "均值 ± 标准差" / "均值 (标准差)" 写法：拆成 (均值, 标准差) 两个数。
_NUM = r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)?\.?\d+(?:[eE][-+]?\d+)?"
MEAN_SD_RE = re.compile(r"^\s*(" + _NUM + r")\s*%?\s*(?:±|\+/-|\+-|\(|（)\s*(" + _NUM + r")\s*%?\s*[)）]?\s*%?\s*$")


def parse_cell_numbers(cell):
    """解析单元格：返回 (主值, 标准差或None)；不是单值/均值±SD 形式时返回 None。"""
    text = normalize_number_text(cell)
    m = MEAN_SD_RE.match(text)
    if m:
        mean, sd = parse_number(m.group(1)), parse_number(m.group(2))
        if mean is not None and sd is not None:
            return mean, sd
    nums = extract_numbers_from_text(text)
    if len(nums) == 1:
        return nums[0], None
    return None


def significant_digit_count(cleaned):
    s = re.split(r"[eE]", cleaned.lstrip("+-"))[0].replace(".", "").lstrip("0")
    return len(s)


def is_year_like(value, cleaned):
    return "." not in cleaned and 1900 <= value <= 2100


def last_significant_digit(cleaned):
    """报告数字的最后一位数字字符（用于末位数字分布检验）。"""
    s = cleaned.lstrip("+-")
    # 去掉科学计数后缀
    s = re.split(r"[eE]", s)[0]
    digits = [c for c in s if c.isdigit()]
    if not digits:
        return None
    return digits[-1]


def first_significant_digit(cleaned):
    """首位非零数字（用于 Benford）。"""
    s = cleaned.lstrip("+-")
    s = re.split(r"[eE]", s)[0]
    for c in s:
        if c.isdigit() and c != "0":
            return c
    return None


def decimal_places(cleaned):
    s = re.split(r"[eE]", cleaned)[0]
    if "." in s:
        return len(s.split(".", 1)[1])
    return 0


# ---------------------------------------------------------------------------
# 卡方 p 值（无 scipy，自带正则化不完全 Gamma）
# ---------------------------------------------------------------------------

def _gammainc_lower_regularized(s, x):
    """正则化下不完全 Gamma P(s, x)，s>0, x>=0。级数 + 连分式。"""
    if x < 0 or s <= 0:
        return 0.0
    if x == 0:
        return 0.0
    if x < s + 1.0:
        # 级数展开
        term = 1.0 / s
        total = term
        n = s
        for _ in range(1000):
            n += 1.0
            term *= x / n
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        return total * math.exp(-x + s * math.log(x) - math.lgamma(s))
    else:
        # 连分式（计算上不完全，再取补）
        tiny = 1e-300
        b = x + 1.0 - s
        c = 1.0 / tiny
        d = 1.0 / b
        h = d
        for i in range(1, 1000):
            an = -i * (i - s)
            b += 2.0
            d = an * d + b
            if abs(d) < tiny:
                d = tiny
            c = b + an / c
            if abs(c) < tiny:
                c = tiny
            d = 1.0 / d
            delta = d * c
            h *= delta
            if abs(delta - 1.0) < 1e-15:
                break
        q = math.exp(-x + s * math.log(x) - math.lgamma(s)) * h
        return 1.0 - q


def chi_square_pvalue(chi2, dof):
    """卡方分布上尾 p 值 = 1 - P(dof/2, chi2/2)。"""
    if chi2 <= 0 or dof <= 0:
        return 1.0
    return 1.0 - _gammainc_lower_regularized(dof / 2.0, chi2 / 2.0)


def chi_square_test(observed_counts, expected_props):
    """observed_counts: list[int]; expected_props: list[float] (sum=1)。返回 (chi2, dof, p)。"""
    n = sum(observed_counts)
    chi2 = 0.0
    for obs, p in zip(observed_counts, expected_props):
        exp = n * p
        if exp > 0:
            chi2 += (obs - exp) ** 2 / exp
    dof = len(observed_counts) - 1
    return chi2, dof, chi_square_pvalue(chi2, dof)


# ---------------------------------------------------------------------------
# docx / latex 解析 -> 表格 + 文本
# ---------------------------------------------------------------------------

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def read_docx(path):
    """返回 (full_text, tables) ；tables 是 list[ list[ list[str] ] ]（表 -> 行 -> 单元格）。零依赖。"""
    import xml.etree.ElementTree as ET

    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)

    def para_text(p):
        # w:t 是文字；w:tab / w:br 当作空格，避免相邻数字被粘成一个（如 "12.3" + "4.5" -> "12.34.5"）
        parts = []
        for el in p.iter():
            if el.tag == W_NS + "t":
                parts.append(el.text or "")
            elif el.tag in (W_NS + "tab", W_NS + "br", W_NS + "cr"):
                parts.append(" ")
        return "".join(parts).strip()

    def cell_text(tc):
        # 只取单元格自己的段落（嵌套表格单独作为一张表处理），段落之间用空格隔开
        return " ".join(t for t in (para_text(p) for p in tc.findall(W_NS + "p")) if t)

    def grid_span(tc):
        span = tc.find(f"{W_NS}tcPr/{W_NS}gridSpan")
        try:
            return max(1, int(span.get(W_NS + "val"))) if span is not None else 1
        except (TypeError, ValueError):
            return 1

    tables = []
    table_paragraphs = set()
    for tbl in root.iter(W_NS + "tbl"):
        table_paragraphs.update(tbl.iter(W_NS + "p"))
        rows = []
        for tr in tbl.findall(W_NS + "tr"):
            cells = []
            for tc in tr.findall(W_NS + "tc"):
                cells.append(cell_text(tc))
                # 横向合并单元格占多列：补空位，保证后面的列不错位
                cells.extend([""] * (grid_span(tc) - 1))
            rows.append(cells)
        if rows:
            tables.append(rows)

    # 正文（不含表格里的段落——表格数字已在 tables 中，避免全文统计重复计数）
    texts = []
    body = root.find(W_NS + "body")
    if body is not None:
        for p in body.iter(W_NS + "p"):
            if p in table_paragraphs:
                continue
            txt = para_text(p)
            if txt:
                texts.append(txt)
    full_text = "\n".join(texts)
    return full_text, tables


TABULAR_ENVS = r"(?:tabular\*?|tabularx|tabulary|longtable|array|tblr|longtblr|talltblr|NiceTabular\*?)"
LATEX_TABULAR_RE = re.compile(r"\\begin\{(" + TABULAR_ENVS + r")\}.*?\\end\{\1\}", re.DOTALL)
LATEX_DISPLAY_MATH_RE = re.compile(
    r"\\begin\{(equation|align|gather|multline|eqnarray|displaymath)(\*?)\}.*?\\end\{\1\2\}"
    r"|\\\[.*?\\\]|\$\$.*?\$\$", re.DOTALL)
# 只用于排版/引用、参数里的数字不是数据的命令：整条连参数删掉
LATEX_NOISE_CMD_RE = re.compile(
    r"\\(?:label|ref|eqref|autoref|cref|Cref|pageref|cite[a-zA-Z]*|includegraphics|input|include|"
    r"url|href|bibliography|bibliographystyle|graphicspath|usepackage|documentclass|setlength|"
    r"addtolength|vspace|hspace|rule|resizebox|scalebox|setcounter|addlinespace|cmidrule|cline|"
    r"arrayrulecolor|rowcolor|cellcolor|columncolor)\*?(?:\([^)]*\))?(?:\s*\[[^\]]*\])*(?:\s*\{[^{}]*\})*")


def _skip_latex_args(s, i):
    """从位置 i 起跳过连续的 [..] / {..} 参数（支持嵌套花括号），返回新位置。"""
    while i < len(s):
        j = i
        while j < len(s) and s[j] in " \t\r\n":
            j += 1
        if j < len(s) and s[j] in "[{":
            close = "]" if s[j] == "[" else "}"
            depth, k = 0, j
            while k < len(s):
                if s[k] == s[j]:
                    depth += 1
                elif s[k] == close:
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            i = k + 1
        else:
            return i
    return i


def _strip_latex(cell):
    s = cell
    # 合并单元格只保留内容，否则 \multicolumn{3}{c}{...} 里的 "3" 会被当成数据
    s = re.sub(r"\\multicolumn\s*\{[^{}]*\}\s*\{[^{}]*\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", s)
    s = re.sub(r"\\multirow\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", s)
    s = re.sub(r"\\textcolor\s*\{[^{}]*\}\s*\{([^{}]*)\}", r"\1", s)
    s = LATEX_NOISE_CMD_RE.sub(" ", s)
    s = re.sub(r"\\pm\b|\\mp\b", "±", s)
    s = re.sub(r"\\(?:textbf|textit|mathbf|mathrm|text|emph|num|SI|si|underline|makecell)\s*\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\$([^$]*)\$", r"\1", s)
    s = re.sub(r"\\[a-zA-Z]+\*?", " ", s)   # 其余命令
    s = s.replace("{", " ").replace("}", " ").replace("\\", " ")
    s = s.replace("~", " ").replace("&nbsp;", " ")
    return s.strip()


def strip_latex_comments(content):
    return re.sub(r"(?<!\\)%.*", "", content)


INPUT_RE = re.compile(r"\\(?:input|include|subfile)\s*\{([^}]+)\}")


def expand_latex_inputs(path, seen=None):
    """读取 .tex 并递归展开 \\input / \\include / \\subfile，返回 (内容, 已读取文件集合)。"""
    seen = set() if seen is None else seen
    real = os.path.realpath(path)
    if real in seen:
        return "", seen
    seen.add(real)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        content = strip_latex_comments(f.read())
    base = os.path.dirname(os.path.abspath(path))

    def repl(m):
        ref = m.group(1).strip()
        for cand in (ref, ref + ".tex"):
            p = os.path.join(base, cand)
            if os.path.isfile(p):
                sub, _ = expand_latex_inputs(p, seen)
                return "\n" + sub + "\n"
        return m.group(0)

    return INPUT_RE.sub(repl, content), seen


def parse_latex_tables(content):
    tables = []
    for m in LATEX_TABULAR_RE.finditer(content):
        block = m.group(0)
        # 去掉 \begin{env}[pos]{width}{colspec} 本身（列格式可能含嵌套花括号，如 {p{3cm}c}）
        head = re.match(r"\\begin\{[^}]*\}", block)
        inner = block[_skip_latex_args(block, head.end()):]
        inner = re.sub(r"\\end\{[^}]*\}\s*$", "", inner)
        rows = []
        for raw_row in re.split(r"\\\\", inner):
            raw_row = re.sub(r"^\s*\[[^\]]*\]", "", raw_row)   # \\[2pt] 的行距参数
            raw_row = re.sub(r"\\hline|\\toprule|\\midrule|\\bottomrule|\\endhead|\\endfirsthead|\\endfoot|\\endlastfoot", "", raw_row)
            raw_row = LATEX_NOISE_CMD_RE.sub(" ", raw_row)
            if not raw_row.strip():
                continue
            cells = [_strip_latex(c) for c in raw_row.split("&")]
            rows.append(cells)
        if rows:
            tables.append(rows)
    return tables


def latex_body_text(content):
    """正文文本：去掉导言区、表格、行间公式和排版命令参数，避免把 0.5\\textwidth、12pt 之类当数据。"""
    m = re.search(r"\\begin\{document\}", content)
    body = content[m.end():] if m else content
    body = LATEX_TABULAR_RE.sub(" ", body)
    body = LATEX_DISPLAY_MATH_RE.sub(" ", body)
    body = LATEX_NOISE_CMD_RE.sub(" ", body)
    body = re.sub(r"\\begin\{[^}]*\}(?:\s*\[[^\]]*\])?", " ", body)
    return body


def read_latex(path):
    content, _ = expand_latex_inputs(path)
    return latex_body_text(content), parse_latex_tables(content)


def find_latex_roots(input_dir):
    tex_files = []
    for dirpath, _, files in os.walk(input_dir):
        for fn in files:
            if fn.lower().endswith(".tex"):
                tex_files.append(os.path.join(dirpath, fn))
    roots = []
    for tf in sorted(tex_files):
        with open(tf, "r", encoding="utf-8", errors="replace") as f:
            if re.search(r"^[^%\n]*\\documentclass", f.read(), re.M):
                roots.append(tf)
    return sorted(tex_files), roots


def load_source(input_path):
    """支持 .docx / .tex / 目录。返回 (full_text, tables, source_label)。

    目录：找到含 \\documentclass 的主文件并展开其 \\input/\\include；没有主文件时读取全部 .tex。
    """
    tables = []
    texts = []
    if os.path.isdir(input_path):
        tex_files, roots = find_latex_roots(input_path)
        if len(roots) > 1:
            print(f"[warn] 目录中有 {len(roots)} 个含 \\documentclass 的主文件："
                  f"{', '.join(os.path.relpath(r, input_path) for r in roots)}。"
                  "旧版/备份稿会造成'重复数据'误报，建议直接把主 .tex 传给 --input。", file=sys.stderr)
        seen = set()
        for tf in (roots or tex_files):
            if os.path.realpath(tf) in seen:
                continue
            content, seen = expand_latex_inputs(tf, seen)
            texts.append(latex_body_text(content))
            tables.extend(parse_latex_tables(content))
        return "\n".join(texts), tables, f"latex-project:{os.path.basename(os.path.normpath(input_path))}"

    ext = os.path.splitext(input_path)[1].lower()
    if ext == ".docx":
        full_text, tables = read_docx(input_path)
        return full_text, tables, os.path.basename(input_path)
    if ext in (".tex", ".txt"):
        full_text, tables = read_latex(input_path)
        return full_text, tables, os.path.basename(input_path)
    raise SystemExit(f"不支持的输入类型: {input_path}（支持 .docx / .tex / 目录）")


# ---------------------------------------------------------------------------
# 把表格转成数值序列（列、行）
# ---------------------------------------------------------------------------

CELL_CITATION_RE = re.compile(r"[\[［]\s*\d{1,4}(?:\s*[-–—~,，、]\s*\d{1,4})*\s*[\]］]")


LABEL_INDEX_RE = re.compile(r"^\s*[A-Za-z一-鿿][A-Za-z一-鿿 _\-]{0,24}?\s*[#＃]?\d{1,3}\s*[:：.]?\s*$")
HEADER_N_RE = re.compile(r"(?<![A-Za-z])[nN]\s*[=＝]\s*\d")


def is_index_label(cell):
    """"Stage 1"、"Model 2"、"模型 3"、"Q4"：一个词加序号，是标签不是数据；"对照组 (n = 45)" 是表头里的例数。"""
    cell = cell or ""
    return bool(LABEL_INDEX_RE.match(cell)) or (bool(HEADER_N_RE.search(cell)) and bool(re.search(r"[A-Za-z一-鿿]{2}", cell)))


def is_cited_label(cell):
    """"CAM++ [14]"、"文献方法[3]" 这类带引用编号的方法名：唯一的数字在方括号里，不是数据。"""
    rest = CELL_CITATION_RE.sub("", cell or "")
    return rest != (cell or "") and bool(re.search(r"[A-Za-z一-鿿]", rest)) and not re.search(r"\d", rest)


def table_numeric_series(table):
    """从一张表抽出每列、每行的数值序列。返回 dict:
    {'columns': [...], 'sdColumns': {列号: [...]}, 'rows': [...], 'rowKeys': [...],
     'rowLabels': [...], 'columnHeaders': [...], 'columnRows': [...], 'rowColumns': [...]}，
    每个序列是 [(float, cleaned_str), ...]。"均值 ± SD" 单元格的均值进 columns/rows，SD 进 sdColumns；
    rowKeys 是整行全部数字（含 SD），用于重复行比对。rowLabels 是每行第一个非数字单元格（方法名、类别名），
    columnHeaders 是表头行（数字单元格不到一半的前几行）在该列的文字；columnRows / rowColumns
    记录列序列每个值来自哪一行、行序列每个值来自哪一列。"""
    # 规整列数
    ncols = max((len(r) for r in table), default=0)
    columns = [[] for _ in range(ncols)]
    column_rows = [[] for _ in range(ncols)]
    sd_columns = defaultdict(list)
    pct_cells = Counter()
    rows = []
    row_keys = []
    row_columns = []
    row_labels = []
    header_cells = [[] for _ in range(ncols)]
    in_header = True
    for ri, r in enumerate(table):
        row_vals = []
        row_key = []
        row_cols = []
        label = ""
        filled = 0
        for ci in range(ncols):
            cell = r[ci] if ci < len(r) else ""
            if cell.strip():
                filled += 1
            parsed = None if is_cited_label(cell) or is_index_label(cell) else parse_cell_numbers(cell)
            if parsed is None:
                if not label and cell.strip():
                    label = cell.strip()
                continue
            main, sd = parsed
            columns[ci].append(main)
            column_rows[ci].append(ri)
            row_vals.append(main)
            row_cols.append(ci)
            row_key.append(main[1])
            if sd is not None:
                sd_columns[ci].append(sd)
                row_key.append("±" + sd[1])
                if "%" in cell or "％" in cell or ("." not in main[1] and "±" not in cell and "+" not in cell):
                    pct_cells[ci] += 1  # "24 (51.1%)" / "24 (51.1)": a count with its percentage, not mean (SD)
        if in_header and filled and len(row_vals) * 2 < filled:
            for ci in range(ncols):
                cell = (r[ci] if ci < len(r) else "").strip()
                if cell and cell not in header_cells[ci]:
                    header_cells[ci].append(cell)
        elif filled:
            in_header = False
        rows.append(row_vals)
        row_keys.append(row_key)
        row_columns.append(row_cols)
        row_labels.append(label)
    return {"columns": columns, "sdColumns": dict(sd_columns), "rows": rows, "rowKeys": row_keys,
            "percentBracketColumns": {ci for ci, k in pct_cells.items() if 2 * k >= len(sd_columns[ci])},
            "rowLabels": row_labels, "columnHeaders": [" ".join(h) for h in header_cells],
            "columnRows": column_rows, "rowColumns": row_columns}


# 同一对象：标签规整后相同、一个是另一个括号里的别名（"CQT + CAM (CAM++)" 与 "CAM++"），或都指本文方法
_CITE_IN_LABEL_RE = re.compile(r"[\[［]\s*\d[\d\s,，、\-–]*[\]］]")
_PAREN_RE = re.compile(r"[(（]([^()（）]*)[)）]")
OURS_LABEL_RE = re.compile(r"\bours\b|\bproposed\b|本文|所提|我们的|本研究", re.I)


def _norm_label(s):
    return re.sub(r"[\s\-_·:：,，.。*†‡§]+", "", s.lower())


def label_aliases(label):
    label = _CITE_IN_LABEL_RE.sub(" ", label or "").strip()
    if not label:
        return set()
    out = {_norm_label(label), _norm_label(_PAREN_RE.sub(" ", label))}
    out.update(_norm_label(m.group(1)) for m in _PAREN_RE.finditer(label))
    return {a for a in out if a}


def same_entity(a, b):
    if not a or not b:
        return False
    if OURS_LABEL_RE.search(a) and OURS_LABEL_RE.search(b):
        return True
    return bool(label_aliases(a) & label_aliases(b))


# 计数类表头：样本数 / Support / n / 参数量 这类整数列在不同表里相同是正常的（同一测试集、同一模型）
COUNT_HEADER_RE = re.compile(r"样本数|样本量|例数|数量|个数|人数|support|samples?\b|^#|^[nN]$|^[nN]\s*[(（=]|params?\b|参数量|\bsize\b|"
                             r"^(?:total|合计|总计|frequency|频数)$|^[nN]\s*[(（]\s*%\s*[)）]$",
                             re.I)


DUP_MIN_INFO = 6      # a repeated block (4+ consecutive values of a column / row) must carry this much to be reported
DUP_MIN_INFO_ROW = 4  # a repeated whole row (88.2 / 83.1 twice; 99.23 / 99.23 / 0.55 twice)
DUP_VALUE_CAP = 3
DUP_LIST_INFO = 4     # from here to DUP_MIN_INFO a block of 4+ different values is listed as info (24, 59, 19, 12 in two tables)
DUP_LONG_RUN = 15     # so many equal values in a row (3+ different ones) are reported however simple they are
SS_HEADER_RE = re.compile(r"^(?:SS|平方和|离均差平方和|(?:type\s+I+\s+)?sum\s+of\s+squares?|adj\.?\s*SS|seq\.?\s*SS)\b", re.I)
MS_HEADER_RE = re.compile(r"^(?:MS|均方|mean\s+squares?|adj\.?\s*MS)\b", re.I)
OVERALL_HEADER_RE = re.compile(r"overall|total|\ball\b|合计|总计|总体|全部|全体", re.I)


def duplicate_information(values):
    """How much a repeated run of reported numbers tells us: the significant digits beyond the first of each distinct
    value (at most 3 per value). 1, 2, 0.001, 20, 60 carry nothing; 88.2 carries 2; 0.530 carries 2; 46.352 carries 3.
    Category codes, df columns, design levels, small counts and rounded p values repeat by themselves in honest
    tables; a run has to be specific before its repetition means anything."""
    total = 0
    for c in set(v for v in values if not v.startswith("±")):
        s = re.split(r"[eE]", c.lstrip("+-"))[0]
        digits = s.replace(".", "").lstrip("0")
        if "." not in s:
            digits = digits.rstrip("0")
        total += min(DUP_VALUE_CAP, max(0, len(digits) - 1))
    return total


def is_trivial_series(series):
    """年份表头、从 0/1 开始步长为 1 的序号列这类天然线性/重复的序列，不参与等差/重复检查。"""
    vals = [(v, c) for (v, c) in series]
    if not vals:
        return True
    if all(is_year_like(v, c) for (v, c) in vals):
        return True
    if all("." not in c for (_v, c) in vals):
        ints = [v for (v, _c) in vals]
        if ints[0] in (0, 1) and all(b - a == 1 for a, b in zip(ints, ints[1:])):
            return True
    return False


# ---------------------------------------------------------------------------
# 取证检查
# ---------------------------------------------------------------------------

def binomial_upper_tail(k, n, p):
    """P(X >= k), X ~ Binomial(n, p)。"""
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1))


def check_terminal_digits(numbers, location, min_n=30, min_n_exact=12):
    """末位数字应近似均匀（耿同学经典：2400 个数据末尾全是 5）。

    只统计至少 2 位有效数字、且不像年份的数：0.5、7 这类单个有效数字的末位本身就不均匀，
    2023 这类年份会让末位 3/4 偏多，都会造成误报。"""
    digits = [last_significant_digit(c) for (v, c) in numbers
              if significant_digit_count(c) >= 2 and not is_year_like(v, c)]
    digits = [d for d in digits if d is not None]
    if len(digits) < min_n_exact:
        return None
    # v1.8：取值太窄的列（0.97–1.00 的信度、1.1–1.9 的标准差）末位数字本来就不均匀：以末位为单位，极差不到 30 个单位的不查
    used = [(v, c) for (v, c) in numbers if significant_digit_count(c) >= 2 and not is_year_like(v, c)]
    places = Counter(decimal_places(c) for _v, c in used).most_common(1)[0][0]
    if (max(v for v, _c in used) - min(v for v, _c in used)) * 10 ** places < 30:
        return None
    counts = Counter(digits)
    observed = [counts.get(str(d), 0) for d in range(10)]
    dist = {str(d): counts.get(str(d), 0) for d in range(10)}
    top_digit, top_count = max(dist.items(), key=lambda kv: kv[1])
    if len(digits) >= min_n:
        chi2, dof, p = chi_square_test(observed, [0.1] * 10)
        method = "chi-square"
    else:
        # 样本太少，卡方近似不可靠：改用"最多的那个末位数字"的精确二项检验（×10 做 Bonferroni 校正）
        chi2, dof = None, None
        p = min(1.0, 10 * binomial_upper_tail(top_count, len(digits), 0.1))
        method = "exact-binomial(dominant digit)"
    severity = "info"
    if p < 1e-6:
        severity = "high"
    elif p < 1e-3:
        severity = "medium"
    elif p < 0.01:
        severity = "low"
    if severity == "info":
        return None
    # v1.8：与整表规则一致——末位以 0 为主是补零/取整，只有 0 和 5 是按 0.5 / 5 的刻度取值（量表、浓度梯度），记 info
    coarse = top_digit == "0" and top_count >= 0.5 * len(digits) or (
        dist["0"] + dist["5"] >= 0.9 * len(digits) and min(dist["0"], dist["5"]) >= 0.2 * len(digits))
    if coarse:
        severity = "info"
    return {
        "type": "terminal_digit_uniformity",
        "severity": severity,
        "location": location,
        "stat": {"n": len(digits), "method": method, "coarseGrid": coarse,
                  "chi2": round(chi2, 3) if chi2 is not None else None, "dof": dof, "pValue": p,
                  "distribution": dist, "dominantDigit": top_digit,
                  "dominantShare": round(top_count / len(digits), 3)},
        "explanation": "末位有效数字偏离均匀分布。真实测量数据的末位数字通常接近均匀；"
                       "强烈偏斜（尤其某位占比过高或呈规律）是数据编造的典型信号。需人工/模型确认是否由单位换算、刻度或四舍五入导致。",
    }


def check_dominant_terminal_digit(numbers, location, min_n=12, share=0.5):
    """整张表里一半以上的数末位相同（耿同学的“末尾全是 5”）。

    一张表混着不同量纲，不做整体卡方，只看“某一位独占一半以上”，用精确二项检验 ×10（Bonferroni）。
    末位 0 偏多几乎总是补零或取整（4.00、95.10、整十的设定值），记为 info，不计入风险。"""
    digits = [last_significant_digit(c) for (v, c) in numbers
              if significant_digit_count(c) >= 2 and not is_year_like(v, c)]
    digits = [d for d in digits if d is not None]
    if len(digits) < min_n:
        return None
    counts = Counter(digits)
    top_digit, top_count = counts.most_common(1)[0]
    if top_count / len(digits) < share:
        return None
    p = min(1.0, 10 * binomial_upper_tail(top_count, len(digits), 0.1))
    severity = "high" if p < 1e-6 else "medium" if p < 1e-3 else "low" if p < 0.01 else None
    if severity is None:
        return None
    zero = top_digit == "0" or (counts.get("0", 0) + counts.get("5", 0) >= 0.9 * len(digits)
                                and min(counts.get("0", 0), counts.get("5", 0)) >= 0.2 * len(digits))
    return {
        "type": "terminal_digit_uniformity",
        "severity": "info" if zero else severity,
        "location": location,
        "stat": {"n": len(digits), "method": "exact-binomial(dominant digit)", "chi2": None, "dof": None, "pValue": p,
                  "distribution": {str(d): counts.get(str(d), 0) for d in range(10)}, "dominantDigit": top_digit,
                  "dominantShare": round(top_count / len(digits), 3), "scope": "table"},
        "explanation": ("这张表里一半以上的数末位是 0，多为补零或取整（4.00、95.10、整十的设定值），通常无需处理。" if zero else
                        "这张表里一半以上的数末位数字相同。真实测量数据的末位数字通常接近均匀，"
                        "需确认是否由刻度、单位换算或取整造成；没有正当原因时是数据编造的典型信号。"),
    }


def check_benford(numbers, location, min_n=50):
    """首位数字 Benford 检验（适用于跨多个数量级的数据）。"""
    firsts = [first_significant_digit(c) for (_v, c) in numbers]
    firsts = [d for d in firsts if d is not None]
    if len(firsts) < min_n:
        return None
    # 数量级跨度判断：Benford 仅在跨度足够时有意义
    vals = [abs(v) for (v, _c) in numbers if v != 0]
    if not vals:
        return None
    span = math.log10(max(vals)) - math.log10(min(vals)) if min(vals) > 0 else 0
    if span < 2:
        return None  # 跨度不足，Benford 不适用
    counts = Counter(firsts)
    observed = [counts.get(str(d), 0) for d in range(1, 10)]
    expected = [math.log10(1 + 1.0 / d) for d in range(1, 10)]
    chi2, dof, p = chi_square_test(observed, expected)
    severity = "info"
    if p < 1e-4:
        severity = "medium"
    elif p < 0.01:
        severity = "low"
    if severity == "info":
        return None
    return {
        "type": "benford_first_digit",
        "severity": severity,
        "location": location,
        "stat": {"n": len(firsts), "chi2": round(chi2, 3), "dof": dof, "pValue": p,
                  "orderSpan": round(span, 2),
                  "observed": {str(d): counts.get(str(d), 0) for d in range(1, 10)}},
        "explanation": "首位数字分布偏离 Benford 定律。横跨多个数量级的自然数据通常服从 Benford；"
                       "显著偏离值得关注，但需排除有界量、单位、人为量纲等正当原因。",
    }


def check_arithmetic_progression(series_vals, location, min_len=5, tol=1e-9):
    """等差数列检测：真实数据极少呈现完美等差。"""
    vals = [v for (v, _c) in series_vals]
    if len(vals) < min_len:
        return None
    diffs = [round(vals[i + 1] - vals[i], 12) for i in range(len(vals) - 1)]
    if not diffs:
        return None
    d0 = diffs[0]
    if abs(d0) < tol:
        return None  # 全相等单独由 duplicate 检查覆盖
    max_dev = max(abs(d - d0) for d in diffs)
    scale = max(abs(x) for x in vals) or 1.0
    if max_dev <= tol or max_dev / scale < 1e-6:
        return {
            "type": "arithmetic_progression",
            "severity": "medium",
            "location": location,
            "stat": {"n": len(vals), "commonDifference": d0,
                      "sample": vals[:8]},
            "explanation": "该数值序列是（近乎）完美的等差数列。实验/统计数据极少天然呈现完美线性，"
                           "可能为人为填充。需确认是否为坐标轴、序号、设定值等正当线性量。",
        }
    return None


def _block_is_expected(occ, length, meta):
    """重复数据块是否属于正常情形：
    - 整数块且每处所在列的表头都是计数类（样本数 / Support / n / 参数量）——同一测试集、同一模型；
    - 都是行序列、分属不同的表、行标签指同一对象——主表与消融表里的同一方法。"""
    if not meta or any(loc not in meta for loc, _i in occ):
        return None
    infos = [meta[loc] for loc, _i in occ]
    block_vals = infos[0]["values"][occ[0][1]:occ[0][1] + length]
    same_table = len({m["table"] for m in infos}) == 1
    kinds = {m["kind"] for m in infos}
    if same_table and kinds == {"row", "col"}:
        return "symmetric_matrix"  # a correlation matrix read along a row and down a column
    if same_table and kinds == {"col"} and len(infos) == 2:
        heads = [(m["header"] or "").strip() for m in infos]
        if any(re.search(r"(?:^|\s)[%％]$|percent|百分比|构成比", h, re.I) for h in heads):
            return "percent_column"  # a count column beside its percentage column when n = 100
        if (SS_HEADER_RE.search(heads[0]) and MS_HEADER_RE.search(heads[1])) or (MS_HEADER_RE.search(heads[0]) and SS_HEADER_RE.search(heads[1])):
            return "ss_equals_ms"  # one degree of freedom: the mean square is the sum of squares
        if any(OVERALL_HEADER_RE.search(h) for h in heads):
            return "overall_column"  # the whole sample next to its largest subgroup
    if all("." not in c for c in block_vals) and all(
            m["kind"] == "col" and COUNT_HEADER_RE.search(m["header"] or "") for m in infos):
        return "count_column"
    if (all(m["kind"] == "row" for m in infos) and len({m["table"] for m in infos}) == len(infos)
            and all(same_entity(a["label"], b["label"]) for a, b in zip(infos, infos[1:]))):
        return "same_entity"
    return None


def check_duplicate_blocks(all_series, min_block=4, covered=None, meta=None, skipped=None):
    """在所有数值序列里寻找重复的数据块（>=min_block 个数完全相同的子序列）。

    重叠的滑动窗口会合并成"最长重复段"，一段重复数据只报一条；
    covered 里的 (位置, 长度) 表示已被 duplicate_row 报过的整行，不再重复报。
    meta（位置 -> 表号/行列/表头/行标签）可选：计数列或同一对象的重复降为 info。"""
    findings = []
    covered = covered or set()
    skipped = skipped if skipped is not None else Counter()
    seqs = {}
    for loc, series in all_series:
        cleaned = [c for (_v, c) in series]
        if len(cleaned) >= min_block:
            seqs[loc] = cleaned
    seen = defaultdict(list)
    for loc, cleaned in seqs.items():
        for i in range(0, len(cleaned) - min_block + 1):
            block = tuple(cleaned[i:i + min_block])
            # 跳过全相同块（重复值另有检查）
            if len(set(block)) == 1:
                continue
            seen[block].append((loc, i))

    # 出现位置集合 -> 窗口；把 (loc,i)->(loc,i+1) 连续的窗口串成一段
    windows = {tuple(sorted(occ)): block for block, occ in seen.items() if len(occ) >= 2}
    for occ, block in windows.items():
        prev = tuple(sorted((loc, i - 1) for loc, i in occ))
        if prev in windows:
            continue  # 不是一段重复的起点
        run = list(block)
        cur = occ
        while True:
            nxt = tuple(sorted((loc, i + 1) for loc, i in cur))
            if nxt not in windows:
                break
            run.append(windows[nxt][-1])
            cur = nxt
        if all((loc, len(run)) in covered and i == 0 for loc, i in occ):
            continue
        information, distinct = duplicate_information(run), len(set(run))
        # a long run counts however simple its numbers are, except in first columns (row labels: ages, doses, categories)
        long_run = (len(run) >= DUP_LONG_RUN and distinct >= 3
                    and not any(((meta or {}).get(loc) or {}).get("column") == 1 for loc, _i in occ))
        weak = information < DUP_MIN_INFO and not long_run
        if weak and not (information >= DUP_LIST_INFO and distinct >= 4):
            skipped["lowInformation"] += 1
            continue
        stat = {"block": run, "length": len(run), "occurrences": len(occ),
                "where": [f"{loc}@idx{i}" for loc, i in occ[:6]]}
        expected = _block_is_expected(occ, len(run), meta) or ("few_digits" if weak else None)
        if meta:
            infos = [meta.get(loc) or {} for loc, _i in occ]
            stat["columnHeaders"] = [m.get("header", "") for m in infos if m.get("kind") == "col"][:6]
            stat["labels"] = [m.get("label", "") for m in infos if m.get("kind") == "row"][:6]
        if expected:
            stat["expected"] = expected
            stat["sameEntity"] = expected == "same_entity"
        findings.append({
            "type": "duplicate_data_block",
            "severity": "info" if expected else "high",
            "location": "; ".join(sorted({loc for loc, _i in occ})),
            "stat": stat,
            "explanation": ("相关矩阵沿行和沿列读到的是同一组数（矩阵对称），属正常情形。" if expected == "symmetric_matrix" else
                            "方差分析表里自由度为 1 的项，均方等于平方和，两列相同属正常情形。" if expected == "ss_equals_ms" else
                            "例数列与百分比列数值相同（该组恰好 100 例时百分比就等于例数），属正常情形。" if expected == "percent_column" else
                            "“全体/合计”列与其中最大的分组数值相同，多为同一批人，列出备查。" if expected == "overall_column" else
                            "重复的数值位数少（小整数或两位数），多为同一批人的例数或巧合，列出备查。" if expected == "few_digits" else
                            "同一段整数在不同表的计数列（样本数 / Support / n / 参数量）里重复，"
                            "通常是同一测试集或同一模型，属正常情形，列出备查。" if expected == "count_column" else
                            "同一方法 / 对象在不同表里出现，数值相同属正常引用（如主表与消融表里的同一行），列出备查。"
                            if expected == "same_entity" else
                            "同一段数值块在多处重复出现。跨样本/跨实验条件出现相同数据块，"
                            "是数据复制粘贴的强信号，'不小心'难以解释。"),
        })
    return findings


def check_duplicate_rows(tables_series, source_label, skipped=None):
    """跨表/表内完全相同的行。≥3 个数值全同 -> high；恰好 2 个数值全同（如消融表两行一模一样）-> medium。
    v1.8：整行的信息量太少（小计数、类别编码、取整的 P 值）不报，见 duplicate_information。"""
    findings = []
    skipped = skipped if skipped is not None else Counter()
    rowmap = defaultdict(list)
    for ti, ts in enumerate(tables_series):
        labels = ts.get("rowLabels") or []
        for ri, (row, key) in enumerate(zip(ts["rows"], ts["rowKeys"])):
            if len(row) >= 2 and len(set(key)) > 1 and not is_trivial_series(row):
                label = labels[ri] if ri < len(labels) else ""
                rowmap[tuple(key)].append((f"{source_label}#表{ti + 1}行{ri + 1}", len(row), ti, label))
    for key, occ in rowmap.items():
        if len(occ) >= 2:
            n_values = occ[0][1]
            labels = [o[3] for o in occ]
            main = [k for k in key if not k.startswith("±")]
            if n_values >= 3:
                weak = duplicate_information(key) < DUP_MIN_INFO_ROW and len({k for k in main if significant_digit_count(k) >= 2}) < 3
            else:  # two values: both must be measurements (a count and its percentage repeat whenever the count does)
                weak = duplicate_information(key) < DUP_MIN_INFO_ROW or any("." not in k for k in main)
            if weak:
                skipped["lowInformation"] += 1
                continue
            # v1.7：分属不同的表、行标签指同一对象（主表的 "CAM++" 与消融表的 "CQT + CAM (CAM++)"、两处 "Ours"）→ 正常引用
            same = (len({o[2] for o in occ}) == len(occ)
                    and all(same_entity(a, b) for a, b in zip(labels, labels[1:])))
            findings.append({
                "type": "duplicate_row",
                "severity": "info" if same else "high" if n_values >= 3 else "medium",
                "location": "; ".join(o[0] for o in occ[:8]),
                "stat": {"row": list(key), "occurrences": len(occ), "labels": labels[:8], "sameEntity": same},
                "explanation": ("同一方法 / 对象在不同表里出现，整行数值相同属正常引用（如主表与消融表里的同一行），列出备查。"
                                if same else
                                f"完全相同的数据行重复出现（{n_values} 个数值全部一致）。"
                                "不同条件/样本/配置的结果逐位相同，需确认是否同一行被复制。"),
            })
    return findings


def check_decimal_consistency(numbers, location, min_n=10):
    """小数位异常一致 / 异常不一致：同一测量列内精度本应一致，出现多种精度
    可能源自不同数据来源拼接或复制粘贴。仅作弱信号（low），常有正当原因（去尾零）。"""
    dps = [decimal_places(c) for (_v, c) in numbers]
    if len(dps) < min_n:
        return None
    decimal_vals = sum(1 for d in dps if d > 0)
    # 整数为主的列（如计数、序号）不适用
    if decimal_vals < len(dps) * 0.6:
        return None
    counts = Counter(dps)
    distinct = len([k for k in counts if k > 0]) + (1 if counts.get(0, 0) else 0)
    mode_dp, mode_count = counts.most_common(1)[0]
    dominant_share = mode_count / len(dps)
    # 只有当精度种类≥3 且没有一个主导精度时才提示（降低误报）
    if distinct >= 3 and dominant_share < 0.7:
        return {
            "type": "decimal_place_inconsistency",
            "severity": "low",
            "location": location,
            "stat": {"n": len(dps), "distinctPrecisions": distinct,
                      "dominantDecimals": mode_dp, "dominantShare": round(dominant_share, 3),
                      "profile": dict(sorted(counts.items()))},
            "explanation": "同一数值列出现多种小数精度且无主导精度。真实测量通常精度一致；"
                           "混杂精度可能由不同来源拼接或复制粘贴造成。注意：去尾零"
                           "（1.50→1.5）、整数与小数混排等也会导致，需人工确认是否有正当原因。",
        }
    return None


def run_data_forensics(full_text, tables, source_label):
    findings = []
    tables_series = [table_numeric_series(t) for t in tables]

    # 收集"命名"序列：表的每列/每行（SD 列单独成序列）；meta 记下表号、表头、行标签，供重复判断用
    all_series = []
    meta = {}
    for ti, ts in enumerate(tables_series):
        headers = ts.get("columnHeaders") or []
        labels = ts.get("rowLabels") or []
        for ci, col in enumerate(ts["columns"]):
            if len(col) >= 3:
                loc = f"{source_label}#表{ti + 1}列{ci + 1}"
                all_series.append((loc, col))
                meta[loc] = {"table": ti, "kind": "col", "header": headers[ci] if ci < len(headers) else "",
                             "label": "", "values": [c for _v, c in col], "column": ci + 1}
        for ci, col in sorted(ts["sdColumns"].items()):
            if len(col) >= 3:
                loc = f"{source_label}#表{ti + 1}列{ci + 1}(SD)"
                all_series.append((loc, col))
                meta[loc] = {"table": ti, "kind": "col", "header": headers[ci] if ci < len(headers) else "", "label": "",
                             "values": [c for _v, c in col], "column": ci + 1,
                             "percent": ci in ts.get("percentBracketColumns", ())}
        for ri, row in enumerate(ts["rows"]):
            if len(row) >= 3:
                loc = f"{source_label}#表{ti + 1}行{ri + 1}"
                all_series.append((loc, row))
                meta[loc] = {"table": ti, "kind": "row", "header": "",
                             "label": labels[ri] if ri < len(labels) else "", "values": [c for _v, c in row]}
    all_series = [(loc, s) for loc, s in all_series if not is_trivial_series(s)]

    # 正文数字只做统计（numberCountText），不再参与末位/Benford：章节号、年份、样本量、超参数、
    # 9x% 的准确率都不是测量值，v1.6 及以前把它们和表格混在一起检验，几乎每篇真实论文都会误报。
    text_numbers = extract_numbers_from_text(
        re.sub(r"\[\d+(?:\s*[-–,，、]\s*\d+)*\]", " ", full_text))
    table_numbers = [pair for ts in tables_series for col in ts["columns"] for pair in col]
    table_numbers += [pair for ts in tables_series for col in ts["sdColumns"].values() for pair in col]

    # 逐列末位（n ≥ 30，卡方）与 Benford（n ≥ 50、跨两个数量级以上）
    digit_tables = set()
    for loc, series in all_series:
        if meta.get(loc, {}).get("kind") != "col" and "(SD)" not in loc:
            continue
        if meta.get(loc, {}).get("percent"):
            continue  # percentages computed from counts: their last digits follow the denominators, not chance
        if len(series) >= 30:
            f = check_terminal_digits(series, loc, min_n=30)
            if f:
                findings.append(f)
                digit_tables.add(loc.rsplit("列", 1)[0])
        f = check_benford(series, loc)
        if f:
            findings.append(f)

    # 整张表：一半以上的数末位相同（“末尾全是 5”）。只用主值，不用 ± 后的 SD 和括号里的百分比；
    # 该表已有列级末位信号时不再重复报。
    for ti, ts in enumerate(tables_series):
        loc = f"{source_label}#表{ti + 1}"
        if loc in digit_tables:
            continue
        # 同一列里重复的值（端口号、设定值、每行都一样的样本量）只算一次
        pooled = [pair for col in ts["columns"] for pair in {c: (v, c) for v, c in col}.values()]
        f = check_dominant_terminal_digit(pooled, loc)
        if f:
            findings.append(f)

    # 等差数列
    for loc, series in all_series:
        f = check_arithmetic_progression(series, loc)
        if f:
            findings.append(f)

    # 小数位异常一致（仅对列，行内常混排不同量纲，误报多）
    for ti, ts in enumerate(tables_series):
        for ci, col in enumerate(ts["columns"]):
            f = check_decimal_consistency(col, f"{source_label}#表{ti + 1}列{ci + 1}")
            if f:
                findings.append(f)

    # 重复行 / 重复数据块（已作为整行报过的不再按数据块重复报）
    dup_skipped = Counter()
    dup_rows = check_duplicate_rows(tables_series, source_label, skipped=dup_skipped)
    covered = set()
    for fd in dup_rows:
        for loc in fd["location"].split("; "):
            covered.add((loc, len([k for k in fd["stat"]["row"] if not k.startswith("±")])))
    findings.extend(dup_rows)
    findings.extend(check_duplicate_blocks(all_series, covered=covered, meta=meta, skipped=dup_skipped))

    # 为每个 finding 附 id
    for i, fd in enumerate(findings, 1):
        fd["id"] = f"data-{i:04d}"

    summary = Counter(fd["severity"] for fd in findings)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "data",
        "source": source_label,
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "stats": {
            "tableCount": len(tables),
            "numberCountText": len(text_numbers),
            "numberCountTables": len(table_numbers),
            "seriesAnalyzed": len(all_series),
            "duplicatesSkippedLowInformation": dup_skipped["lowInformation"],
        },
        "severityCounts": dict(summary),
        "findings": findings,
    }


THEBIBLIOGRAPHY_RE = re.compile(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", re.S)


def load_reference_info(input_path):
    """参考文献 + 正文（不含参考文献）。返回 dict(kind, bodyText, entries, citedKeys)。"""
    if os.path.isdir(input_path):
        tex_files, roots = find_latex_roots(input_path)
        cited, entries, seen = [], [], set()
        for tf in (roots or tex_files):
            content, seen = expand_latex_inputs(tf, seen)
            c, e = refs_check.parse_latex_references(content, os.path.dirname(os.path.abspath(tf)))
            cited.extend(c)
            entries.extend(e)
        return {"kind": "latex", "entries": entries, "citedKeys": cited}
    ext = os.path.splitext(input_path)[1].lower()
    if ext == ".tex":
        content, _ = expand_latex_inputs(input_path)
        cited, entries = refs_check.parse_latex_references(content, os.path.dirname(os.path.abspath(input_path)))
        return {"kind": "latex", "entries": entries, "citedKeys": cited}
    if ext == ".docx":
        full_text, _ = read_docx(input_path)
    else:
        with open(input_path, "r", encoding="utf-8", errors="replace") as f:
            full_text = f.read()
    body, raw_entries = refs_check.split_plain_references(full_text)
    entries = []
    for text in raw_entries:
        doi = refs_check.DOI_RE.search(text)
        entries.append({"text": text, "doi": doi.group(1).rstrip(".") if doi else "", "title": ""})
    return {"kind": "plain", "bodyText": body, "entries": entries, "citedKeys": []}


def check_ai_tool_artifacts_in_text(body, source_label):
    """Citation tokens and tracking parameters that a chat assistant leaves in copied text (v1.6, low)."""
    hits = []
    for m in reference_audit.AI_TOOL_MARKER_RE.finditer(body or ""):
        left, right = max(0, m.start() - 30), min(len(body), m.end() + 30)
        hits.append({"marker": m.group(0)[:60], "context": re.sub(r"\s+", " ", body[left:right]).strip()})
    if not hits:
        return []
    return [{
        "type": "ai_tool_artifact_in_text",
        "severity": "low",
        "location": f"{source_label}#正文",
        "stat": {"count": len(hits), "examples": hits[:10]},
        "explanation": "正文里有从 AI 对话工具复制来的引用标记或跟踪参数（如 oaicite、contentReference、turn0search3、utm_source=chatgpt.com）。"
                       "这本身不是诚信问题，但说明这些段落或引用直接粘贴自 AI 回答：请删掉标记，并核对相应的引用和事实陈述是否有可靠来源。",
    }]


def run_text_checks(full_text, refinfo, source_label, verify_refs=False, mailto=None, fetch=None):
    """正文统计量重算、p 值堆积、扭曲短语、参考文献检查（可选联网核对）。"""
    findings = []
    findings += stats_check.check_reported_tests(full_text, source_label, chi_square_pvalue)
    findings += stats_check.check_tests_without_df(full_text, source_label, chi_square_pvalue)
    caliper = stats_check.check_p_caliper(full_text, source_label)
    if caliper:
        findings.append(caliper)
    findings += refs_check.check_tortured_phrases(full_text, source_label)
    findings += check_ai_tool_artifacts_in_text(refinfo.get("bodyText") if refinfo.get("kind") == "plain" else THEBIBLIOGRAPHY_RE.sub(" ", full_text),
                                                source_label)
    entries = refinfo.get("entries") or []
    if refinfo.get("kind") == "latex":
        findings += refs_check.check_latex_citations(refinfo.get("citedKeys") or [], entries, source_label)
    else:
        findings += refs_check.check_numeric_citations(refinfo.get("bodyText", ""), [e["text"] for e in entries], source_label)
    findings += refs_check.check_duplicate_entries([e["text"] for e in entries], source_label)
    if verify_refs and entries:
        kwargs = {"mailto": mailto}
        if fetch is not None:
            kwargs.update(fetch=fetch, pause=0)
        findings += refs_check.verify_references(entries, source_label, **kwargs)
    return findings


def run_consistency_checks(full_text, number_text, tables, source_label):
    """正文报告的均值/SD/n 的 GRIM/GRIMMER（仅整数数据语境）+ 正文与表格数字是否一致。"""
    findings = consistency_check.check_reported_means(full_text, source_label)
    findings += consistency_check.check_text_vs_tables(number_text, tables, source_label, parse_cell_numbers, extract_numbers_from_text)
    return findings


RAW_DATA_HELPERS = {"terminal": check_terminal_digits, "benford": check_benford, "blocks": check_duplicate_blocks}
BASELINE_HELPERS = {"tabular_re": LATEX_TABULAR_RE, "skip_args": _skip_latex_args, "strip_latex": _strip_latex,
                    "noise_re": LATEX_NOISE_CMD_RE}
REFERENCE_TYPES = {"reference_year_implausible", "reference_pages_implausible", "reference_doi_malformed",
                   "reference_doi_publisher_mismatch", "reference_arxiv_inconsistent", "reference_ai_tool_artifact"}
NUMBERING_TYPES = {"figure_table_ref_missing", "caption_number_duplicate", "caption_number_gap", "caption_never_referenced",
                   "duplicate_caption_text", "broken_field_reference", "undefined_label_reference", "duplicate_label",
                   "float_label_unreferenced"}
BASELINE_TYPES = {"best_marked_not_best", "metric_inconsistent", "baseline_value_inconsistent", "improvement_claim_mismatch",
                  "baseline_value_not_in_source", "baseline_value_differs_from_source", "baseline_name_not_in_source",
                  "cited_baseline_not_found", "baseline_source_abstract_only", "baseline_newer_than_paper",
                  "proposed_results_in_cited_work", "claimed_link_unreachable"}


def _latex_raw_body(content):
    m = re.search(r"\\begin\{document\}", content)
    body = content[m.end():] if m else content
    return THEBIBLIOGRAPHY_RE.sub(" ", body)


def _latex_link_text(body):
    s = re.sub(r"\\href\s*\{([^}]*)\}\s*\{([^}]*)\}", r" \1 \2 ", body)
    s = re.sub(r"\\url\s*\{([^}]*)\}", r" \1 ", s)
    for a, b in (("\\_", "_"), ("\\#", "#"), ("\\%", "%"), ("\\&", "&"), ("\\~{}", "~")):
        s = s.replace(a, b)
    return s


def load_raw_source(input_path, number_text="", refinfo=None):
    """原始标记（LaTeX 源码 / docx 路径与外链），供对比方法核查保留加粗、\\cite、表注等信息。"""
    if not os.path.isdir(input_path) and os.path.splitext(input_path)[1].lower() == ".docx":
        ref_texts = {e.get("text", "") for e in (refinfo or {}).get("entries") or []}
        links = [(u, ctx) for u, ctx in baseline_check.docx_external_links(input_path) if ctx not in ref_texts]
        return {"kind": "docx", "path": input_path, "body": number_text, "linkText": number_text, "extraLinks": links}
    contents = []
    if os.path.isdir(input_path):
        tex_files, roots = find_latex_roots(input_path)
        seen = set()
        for tf in (roots or tex_files):
            if os.path.realpath(tf) in seen:
                continue
            content, seen = expand_latex_inputs(tf, seen)
            contents.append(content)
    else:
        contents.append(expand_latex_inputs(input_path)[0])
    body = "\n".join(_latex_raw_body(c) for c in contents)
    return {"kind": "latex", "contents": contents, "body": body, "linkText": _latex_link_text(body)}


def analyze(input_path, verify_refs=False, mailto=None, fetch=None, data_files=None,
            fetch_baselines=False, baseline_fetch=None, baseline_out_dir=None, max_baseline_papers=30,
            paper_year=None, baseline_pause=1.0, today=None):
    """data 子命令的完整流程：数值取证 + 正文统计量 + 一致性 + 参考文献 + 对比方法核查
    （+ 可选原始数据文件；+ 可选联网取回被引对比方法原文）。"""
    full_text, tables, label = load_source(input_path)
    refinfo = load_reference_info(input_path)
    # 参考文献里的年份、卷期、页码不是数据，不参与末位/Benford 统计
    if refinfo["kind"] == "plain" and refinfo.get("entries"):
        number_text = refinfo["bodyText"]
    else:
        number_text = THEBIBLIOGRAPHY_RE.sub(" ", full_text)
    result = run_data_forensics(number_text, tables, label)
    extra = run_text_checks(full_text, refinfo, label, verify_refs=verify_refs, mailto=mailto, fetch=fetch)
    extra += run_consistency_checks(full_text, number_text, tables, label)
    raw = load_raw_source(input_path, number_text, refinfo)
    # v1.5：表格算术、两组汇总表 t/χ² 重算、样本量台账、图表编号、参考文献离线核查
    rich_tables = baseline_check.load_rich_tables(raw, BASELINE_HELPERS)
    extra += table_math_check.check_table_math(rich_tables, label)
    extra += table_math_check.check_subgroup_sums(number_text, label)
    ledger = table_math_check.sample_size_ledger(number_text, rich_tables)
    extra += stats_check.check_summary_tables(rich_tables, label, chi_square_pvalue)
    nodf_table_findings, nodf_table_checked = stats_check.check_table_tests_without_df(rich_tables, label, chi_square_pvalue)
    extra += nodf_table_findings
    extra += stats_check.check_df_vs_sample(full_text, ledger, label)
    # v1.6：比值类置信区间、显著性星号与相关矩阵、F 检验对应的效应量
    extra += interval_check.check_intervals(number_text, rich_tables, label)
    extra += star_check.check_star_tables(rich_tables, label)
    extra += stats_check.check_effect_sizes(number_text, label)
    # v1.7：回归表（Wald / t / OR / 95%CI 与 B、SE）与方差分析表（MS、F、P、总计）
    model_findings, model_checked = model_table_check.check_model_tables(rich_tables, label, chi_square_pvalue)
    extra += model_findings
    extra += numbering_check.check_numbering(raw, number_text, label)
    ref_body = refinfo.get("bodyText", "") if refinfo.get("kind") == "plain" else raw.get("body", "")
    ref_findings, ref_dossier = reference_audit.audit_references(refinfo.get("entries") or [], ref_body, label, today=today,
                                                                 kind=refinfo.get("kind", "plain"))
    extra += ref_findings
    raw_info = []
    for path in data_files or []:
        raw_findings, info = rawdata_check.run_raw_data_checks(path, RAW_DATA_HELPERS)
        extra += raw_findings
        raw_info.append(info)
    # 对比方法核查（离线信号 + 档案；可选联网核对被引原文）
    b_findings, dossier = baseline_check.analyze_baselines(raw, full_text, number_text, refinfo, label, BASELINE_HELPERS,
                                                           paper_year=paper_year)
    extra += b_findings
    if fetch_baselines:
        extra += baseline_check.fetch_baselines(dossier, label, baseline_out_dir or os.getcwd(), fetch=baseline_fetch,
                                                mailto=mailto, max_papers=max_baseline_papers,
                                                pause=0 if baseline_fetch else baseline_pause)
    findings = result["findings"] + extra
    for i, fd in enumerate(findings, 1):
        fd["id"] = f"data-{i:04d}"
    result["findings"] = findings
    dossier["findingIds"] = [{"id": fd["id"], "type": fd["type"], "severity": fd["severity"], "location": fd["location"]}
                             for fd in findings if fd["type"] in BASELINE_TYPES]
    result["baselines"] = dossier
    ref_ids = {}
    for fd in findings:
        if fd["type"] in REFERENCE_TYPES:
            ref_ids.setdefault(fd["location"], []).append(fd["id"])
    for entry in ref_dossier["entries"]:
        where = f"{label}#参考文献 {entry['key']}" if entry.get("key") else f"{label}#参考文献 第{entry.get('number') or entry['index']}条"
        entry["findingIds"] = ref_ids.get(where, [])
    result["references"] = ref_dossier
    result["sampleSizes"] = ledger
    result["stats"]["comparisonTables"] = len(dossier["tables"])
    result["stats"]["citedBaselines"] = sum(1 for t in dossier["tables"] for b in t["baselines"] if b.get("refs"))
    result["stats"]["baselinesFetchedOnline"] = bool(fetch_baselines)
    result["severityCounts"] = dict(Counter(fd["severity"] for fd in findings))
    result["stats"]["reportedTests"] = len(stats_check.extract_reported_tests(full_text))
    result["stats"]["reportedTestsNoDf"] = len(stats_check.extract_tests_without_df(full_text)) + nodf_table_checked
    result["stats"]["referenceCount"] = len(refinfo.get("entries") or [])
    result["stats"]["referencesVerifiedOnline"] = bool(verify_refs)
    result["stats"]["referencesWithSignals"] = ref_dossier["withSignals"]
    result["stats"]["referencesVerifyFirst"] = ref_dossier["verifyFirstCount"]
    result["stats"]["summaryTablesChecked"] = stats_check.count_summary_tables(rich_tables)
    result["stats"]["modelTablesChecked"] = model_checked
    result["stats"]["reportedMeans"] = len(consistency_check.extract_reported_means(full_text))
    if raw_info:
        result["stats"]["rawDataFiles"] = raw_info
    return result


# ---------------------------------------------------------------------------
# 图片抽取
# ---------------------------------------------------------------------------

def sha1_of(data):
    return hashlib.sha1(data).hexdigest()


R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def docx_media_references(z):
    """统计 document.xml 里每个 media 文件被引用（插入）了几次。

    Word 会把内容完全相同的图片只存一份 media 文件、多处共用同一个关系 ID，
    所以"同一张图在文中用了两次"在 media 目录里看不出来，只能靠引用计数发现。"""
    import xml.etree.ElementTree as ET
    names = set(z.namelist())
    if "word/_rels/document.xml.rels" not in names:
        return {}
    rels = ET.fromstring(z.read("word/_rels/document.xml.rels"))
    rid_to_media = {}
    for rel in rels.iter(PKG_REL_NS + "Relationship"):
        target = rel.get("Target", "")
        if rel.get("TargetMode") == "External" or "media/" not in target:
            continue
        rid_to_media[rel.get("Id")] = "word/" + target.lstrip("/").replace("word/", "", 1)
    counts = Counter()
    root = ET.fromstring(z.read("word/document.xml"))
    for el in root.iter():
        for attr in (R_NS + "embed", R_NS + "id", R_NS + "link"):
            rid = el.get(attr)
            if rid in rid_to_media and (el.tag.endswith("}blip") or el.tag.endswith("}imagedata")):
                counts[rid_to_media[rid]] += 1
    return counts


def extract_images_docx(path, out_dir):
    items = []
    with zipfile.ZipFile(path) as z:
        refs = docx_media_references(z)
        media = [n for n in z.namelist() if n.startswith("word/media/")]
        for n in sorted(media):
            data = z.read(n)
            base = os.path.basename(n)
            out_path = os.path.join(out_dir, base)
            with open(out_path, "wb") as f:
                f.write(data)
            items.append({"file": base, "origin": n, "bytes": len(data), "sha1": sha1_of(data),
                          "references": refs.get(n, 0)})
    return items


INCLUDEGRAPHICS_RE = re.compile(r"\\includegraphics\*?(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}")
GRAPHICSPATH_RE = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^}]*\}\s*)+)\}")


def extract_images_latex(input_path, out_dir):
    if os.path.isdir(input_path):
        tex_files, roots = find_latex_roots(input_path)
        entries = roots or tex_files
        base_dirs = [input_path]
    else:
        entries = [input_path]
        base_dirs = [os.path.dirname(os.path.abspath(input_path))]

    exts = ["", ".pdf", ".png", ".jpg", ".jpeg", ".eps", ".tif", ".tiff", ".gif", ".bmp", ".svg"]
    by_path = {}     # 同一个源文件被多次 \includegraphics 时只抽一次，记录引用次数
    items = []
    used_names = set()
    seen_tex = set()
    for tex in entries:
        if os.path.realpath(tex) in seen_tex:
            continue
        content_nc, seen_tex = expand_latex_inputs(tex, seen_tex)
        tex_dir = os.path.dirname(os.path.abspath(tex))
        graphics_dirs = []
        for gm in GRAPHICSPATH_RE.finditer(content_nc):
            graphics_dirs += [os.path.join(tex_dir, d.strip()) for d in re.findall(r"\{([^}]*)\}", gm.group(1))]
        for m in INCLUDEGRAPHICS_RE.finditer(content_nc):
            ref = m.group(1).strip()
            # 找到附近的 caption 作为上下文
            ctx = ""
            tail = content_nc[m.end():m.end() + 400]
            cm = re.search(r"\\caption\{(.+?)\}", tail, re.DOTALL)
            if cm:
                ctx = _strip_latex(cm.group(1))[:160]
            # 解析实际文件路径（含 \graphicspath）
            resolved = None
            for d in [tex_dir] + graphics_dirs + base_dirs:
                for ext in exts:
                    cand = os.path.join(d, ref + ext)
                    if os.path.isfile(cand):
                        resolved = os.path.realpath(cand)
                        break
                if resolved:
                    break
            if resolved is None:
                items.append({"file": None, "origin": ref, "resolved": False,
                               "refContext": ctx, "bytes": 0, "sha1": None, "references": 1})
                continue
            if resolved in by_path:
                it = by_path[resolved]
                it["references"] += 1
                if ctx:
                    it.setdefault("otherContexts", []).append(ctx)
                continue
            with open(resolved, "rb") as f:
                data = f.read()
            base = os.path.basename(resolved)
            if base in used_names:
                base = f"{len(used_names)}_" + base
            used_names.add(base)
            with open(os.path.join(out_dir, base), "wb") as f:
                f.write(data)
            it = {"file": base, "origin": ref, "resolved": True,
                  "refContext": ctx, "bytes": len(data), "sha1": sha1_of(data), "references": 1}
            by_path[resolved] = it
            items.append(it)
    return items


def render_vector_previews(items, out_dir, dpi=150):
    """PDF 矢量图无法直接看图：装了 PyMuPDF 时把第一页渲染成 PNG 预览，供拼版和模型看图。"""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return 0
    n = 0
    for it in items:
        name = it.get("file")
        if not name or not name.lower().endswith(".pdf"):
            continue
        try:
            with fitz.open(os.path.join(out_dir, name)) as doc:
                pix = doc[0].get_pixmap(dpi=dpi)
                preview = os.path.splitext(name)[0] + ".preview.png"
                pix.save(os.path.join(out_dir, preview))
                it["preview"] = preview
                n += 1
        except Exception:
            continue
    return n


def enrich_dimensions(items, out_dir):
    try:
        from PIL import Image
    except ImportError:
        return
    for it in items:
        if not it.get("file"):
            continue
        p = os.path.join(out_dir, it["file"])
        try:
            with Image.open(p) as im:
                it["width"], it["height"] = im.size
                it["format"] = im.format
        except Exception:
            pass


def build_contact_sheet(items, out_dir, cols=4, thumb=320):
    try:
        from PIL import Image
    except ImportError:
        return None
    imgs = []
    for it in items:
        if not it.get("file"):
            continue
        p = os.path.join(out_dir, it.get("preview") or it["file"])
        try:
            with Image.open(p) as src:
                im = src.convert("RGB")
            im.thumbnail((thumb, thumb))
            imgs.append((it["file"], im))
        except Exception:
            continue
    if not imgs:
        return None
    rows = (len(imgs) + cols - 1) // cols
    pad = 12
    cell_w = thumb + pad
    cell_h = thumb + pad + 18
    sheet = Image.new("RGB", (cols * cell_w + pad, rows * cell_h + pad), "white")
    from PIL import ImageDraw
    draw = ImageDraw.Draw(sheet)
    for idx, (name, im) in enumerate(imgs):
        r, c = divmod(idx, cols)
        x = pad + c * cell_w
        y = pad + r * cell_h
        sheet.paste(im, (x, y))
        draw.text((x, y + thumb + 2), name[:40], fill="black")
    out_path = os.path.join(out_dir, "_contact_sheet.png")
    sheet.save(out_path)
    return out_path


GENERATOR_NAME_RE = re.compile(r"Midjourney|DALL[·.\- ]?E|Stable\s*Diffusion|SDXL|ComfyUI|Automatic1111|NovelAI|Firefly|Imagen|"
                               r"Leonardo\.?Ai|Ideogram|Flux\b|GPT-?4o|gpt-image|即梦|通义万相|文心一格|可灵|Kling", re.I)


def _png_text_chunks(data):
    """{keyword: text} from PNG tEXt / zTXt / iTXt chunks (zero-dependency)."""
    import zlib
    out = {}
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return out
    pos = 8
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IEND":
            break
        if kind not in (b"tEXt", b"zTXt", b"iTXt") or b"\x00" not in body:
            continue
        key, rest = body.split(b"\x00", 1)
        try:
            if kind == b"tEXt":
                text = rest.decode("latin-1")
            elif kind == b"zTXt":
                text = zlib.decompress(rest[1:]).decode("latin-1", "replace")
            else:
                flag, rest = rest[0], rest[2:]
                _lang, rest = rest.split(b"\x00", 1)
                _translated, rest = rest.split(b"\x00", 1)
                text = (zlib.decompress(rest) if flag else rest).decode("utf-8", "replace")
        except Exception:
            continue
        out[key.decode("latin-1", "replace")] = text
    return out


def _exif_software(data):
    """EXIF Software (0x0131) from a JPEG APP1 segment, or ''."""
    i = data.find(b"Exif\x00\x00")
    if i < 0 or i + 14 > len(data):
        return ""
    tiff = data[i + 6:]
    order = "little" if tiff[:2] == b"II" else "big"
    try:
        ifd = int.from_bytes(tiff[4:8], order)
        count = int.from_bytes(tiff[ifd:ifd + 2], order)
        for k in range(count):
            e = ifd + 2 + 12 * k
            tag = int.from_bytes(tiff[e:e + 2], order)
            if tag != 0x0131:
                continue
            n = int.from_bytes(tiff[e + 4:e + 8], order)
            value = tiff[e + 8:e + 12] if n <= 4 else tiff[int.from_bytes(tiff[e + 8:e + 12], order):][:n]
            return value.split(b"\x00", 1)[0].decode("latin-1", "replace").strip()
    except (IndexError, ValueError):
        return ""
    return ""


def image_generator_metadata(data):
    """{software, markers}: provenance metadata that marks an image as AI-generated (v1.6).

    Markers: IPTC DigitalSourceType trainedAlgorithmicMedia / compositeWithTrainedAlgorithmicMedia
    (XMP or C2PA), Stable Diffusion WebUI "parameters" and ComfyUI "prompt"+"workflow" PNG text,
    and a generator name in the software / creator-tool field. The software field alone
    (Photoshop, Matplotlib) is context, not a marker. Missing metadata proves nothing.
    """
    markers, software = [], ""
    texts = _png_text_chunks(data)
    if "parameters" in texts:
        markers.append("png:parameters（Stable Diffusion WebUI 生成参数）")
    if "prompt" in texts and "workflow" in texts:
        markers.append("png:prompt+workflow（ComfyUI 工作流）")
    software = texts.get("Software", "") or _exif_software(data)
    blob = data + "\n".join(texts.values()).encode("utf-8", "replace")
    if b"compositeWithTrainedAlgorithmicMedia" in blob:
        markers.append("IPTC DigitalSourceType: compositeWithTrainedAlgorithmicMedia（含 AI 生成内容的合成图）")
    elif b"trainedAlgorithmicMedia" in blob:
        markers.append("IPTC DigitalSourceType: trainedAlgorithmicMedia（AI 生成）")
    tool = re.search(rb"CreatorTool(?:>|=\")([^<\"]{1,80})", blob)
    creator = tool.group(1).decode("utf-8", "replace").strip() if tool else ""
    for field in (software, creator):
        if field and GENERATOR_NAME_RE.search(field):
            markers.append(f"software: {field[:60]}")
            break
    return {"software": software or creator, "markers": markers}


def run_image_extraction(input_path, out_dir, contact_sheet=False):
    os.makedirs(out_dir, exist_ok=True)
    ext = "" if os.path.isdir(input_path) else os.path.splitext(input_path)[1].lower()
    if ext == ".docx":
        items = extract_images_docx(input_path, out_dir)
        source_label = os.path.basename(input_path)
    else:
        items = extract_images_latex(input_path, out_dir)
        source_label = (os.path.basename(os.path.normpath(input_path))
                        if os.path.isdir(input_path) else os.path.basename(input_path))
    enrich_dimensions(items, out_dir)
    previews = render_vector_previews(items, out_dir)

    # 自动检测 1：完全相同的图片文件（sha1 一致）
    byhash = defaultdict(list)
    for it in items:
        if it.get("sha1"):
            byhash[it["sha1"]].append(it["file"])
    exact_dups = [{"sha1": h, "files": fs} for h, fs in byhash.items() if len(fs) > 1]
    # 自动检测 2：同一个图片文件在文中被插入多次（Word 会把相同图片合并成一个文件，只能靠引用计数发现）
    reused = [{"file": it["file"], "references": it["references"],
               "contexts": [c for c in [it.get("refContext")] + it.get("otherContexts", []) if c]}
              for it in items if it.get("file") and it.get("references", 0) > 1]

    sheet = build_contact_sheet(items, out_dir) if contact_sheet else None

    # 自动检测 4（v1.6）：元数据里的 AI 生成标记（IPTC / C2PA / SD WebUI / ComfyUI）；没有标记不说明什么
    generator_marked = []
    for it in items:
        if not it.get("file"):
            continue
        try:
            with open(os.path.join(out_dir, it["file"]), "rb") as fh:
                meta = image_generator_metadata(fh.read())
        except OSError:
            continue
        if meta["software"] or meta["markers"]:
            it["metadata"] = meta
        if meta["markers"]:
            generator_marked.append({"file": it["file"], "markers": meta["markers"], "software": meta["software"],
                                     "context": it.get("refContext", "")})

    # 自动检测 3：感知哈希近重复（缩放/重存/裁成子图/旋转/镜像后再用），需 Pillow
    near_dups = []
    try:
        import image_similarity
        paths = []
        for it in items:
            name = it.get("preview") or it.get("file")
            if name and os.path.splitext(name)[1].lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"):
                paths.append(os.path.join(out_dir, name))
        near_dups = image_similarity.find_near_duplicates(paths, out_dir=out_dir)
    except ImportError:
        print("[images] 未安装 Pillow，跳过感知哈希近重复检测。", file=sys.stderr)

    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "images",
        "source": source_label,
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "outDir": out_dir,
        "imageCount": sum(1 for it in items if it.get("file")),
        "unresolvedCount": sum(1 for it in items if not it.get("file")),
        "exactDuplicateFiles": exact_dups,
        "reusedImages": reused,
        "nearDuplicates": near_dups,
        "generatorMarkedImages": generator_marked,
        "vectorPreviews": previews,
        "contactSheet": sheet,
        "images": items,
    }
    return manifest


# ---------------------------------------------------------------------------
# GRIM
# ---------------------------------------------------------------------------

def grim_check(mean, n, decimals, items=1):
    """GRIM：报告均值 mean（小数位 decimals）在样本量 n 下是否在数学上可能。

    整数数据（或 items 道整数题的均分）的总和必须是整数，所以真实均值只能是 k/(n*items)。
    判定标准：存在某个 k 使 k/(n*items) 落在报告值的舍入区间 [mean-半个末位, mean+半个末位] 内。
    用区间判断而不是 Python 的 round()，因为 round() 是"银行家舍入"，
    会把 2.125 舍成 2.12，从而把四舍五入报告的 2.13 误判为不一致。"""
    denom = n * items
    half = 0.5 * 10 ** (-decimals)
    eps = 1e-9
    lo = math.ceil((mean - half - eps) * denom)
    hi = math.floor((mean + half + eps) * denom)
    consistent = lo <= hi
    informative = denom < 10 ** decimals
    if consistent:
        note = "均值在数学上可由整数总和得到，GRIM 通过。"
        if not informative:
            note += f"（注意：n×题数={denom} ≥ 10^{decimals}，任何均值都能通过，GRIM 在此不具判别力。）"
    else:
        note = "报告均值无法由任何整数总和在该小数位下还原，GRIM 不一致——可能是笔误或编造。"
    return {
        "mean": mean, "n": n, "items": items, "decimals": decimals,
        "consistent": consistent,
        "informative": informative,
        "impliedSum": lo if consistent else round(mean * denom),
        "note": note,
    }


def sprite_lite(mean, sd, n, vmin, vmax, sample=False):
    """SPRITE-lite：给定 均值/标准差/样本量 与取值上下界，判断报告标准差在数学上是否可能。

    有界数据 [vmin, vmax]、均值固定为 mean 时，总体方差的理论上界为 (mean-vmin)(vmax-mean)
    （由两点分布达到）。样本标准差 (除以 n-1) 还需乘 n/(n-1)。
    若报告 SD 超过该上界，则在数学上不可能——SD 过大无法由该区间内的数据产生。
    """
    if not (vmin <= mean <= vmax):
        return {"consistent": False, "reason": "out_of_bounds",
                "note": f"均值 {mean} 不在取值区间 [{vmin}, {vmax}] 内，本身已不可能。"}
    if n < 2:
        return {"consistent": True, "note": "样本量过小，SPRITE 不适用。"}

    pop_var_max = (mean - vmin) * (vmax - mean)        # 总体方差上界
    factor = n / (n - 1) if sample else 1.0
    sd_max = math.sqrt(max(pop_var_max, 0.0) * factor)  # 样本/总体 SD 上界
    consistent = sd <= sd_max + 1e-9
    return {
        "mean": mean, "sd": sd, "n": n, "min": vmin, "max": vmax,
        "sdInterpretedAs": "sample(n-1)" if sample else "population(n)",
        "maxPossibleSd": round(sd_max, 6),
        "consistent": consistent,
        "note": ("报告标准差不超过该区间/均值下的理论上界，SPRITE-lite 通过（不代表数据真实，只代表 SD 可能）。"
                 if consistent else
                 f"报告标准差 {sd} 超过理论上界 {round(sd_max, 6)}——在该取值区间与均值下数学上不可能，"
                 "强烈提示 SD、均值或样本量有误或被编造。"),
    }


# ---------------------------------------------------------------------------
# 报告生成（reportlab，缺失则 HTML）
# ---------------------------------------------------------------------------

SEV_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
SEV_LABEL = {"high": "高", "medium": "中", "low": "低", "info": "提示"}

# finding type -> 报告里显示的中文名称（type 原名仍以小字附在后面，便于对照 findings.json）
TYPE_LABELS = {
    "terminal_digit_uniformity": "末位数字分布异常",
    "benford_first_digit": "首位数字偏离 Benford",
    "arithmetic_progression": "完美等差数列",
    "duplicate_data_block": "重复数据块",
    "duplicate_row": "重复数据行",
    "duplicate_column": "完全相同的两列",
    "decimal_place_inconsistency": "小数位不一致",
    "reported_p_inconsistent": "p 值与统计量不符",
    "p_value_bunching": "p 值在 0.05 下方堆积",
    "tortured_phrases": "扭曲短语",
    "citation_without_reference": "引用找不到对应文献",
    "reference_never_cited": "文献未被引用",
    "duplicate_reference": "重复的参考文献",
    "reference_doi_not_found": "DOI 不存在",
    "reference_doi_mismatch": "DOI 与标题不符",
    "cited_retracted_work": "引用了撤稿论文",
    "reference_not_found": "文献在 Crossref 查不到",
    "grim_inconsistent": "GRIM 均值不可能",
    "grimmer_inconsistent": "GRIMMER 标准差不可能",
    "text_table_mismatch": "正文与表格数字对调",
    "best_marked_not_best": "加粗的值并非最优",
    "metric_inconsistent": "指标数值自相矛盾",
    "baseline_value_inconsistent": "同一基线跨表数值不同",
    "improvement_claim_mismatch": "提升幅度与表格对不上",
    "baseline_value_not_in_source": "基线数值在原文中找不到",
    "baseline_value_differs_from_source": "基线数值与原文不同",
    "baseline_name_not_in_source": "原文中没有该方法名",
    "cited_baseline_not_found": "被引基线文献查无此文",
    "baseline_source_abstract_only": "基线原文仅有摘要",
    "baseline_newer_than_paper": "基线晚于本文",
    "proposed_results_in_cited_work": "本文结果出现在被引文献中",
    "claimed_link_unreachable": "代码/数据链接失效",
    "reference_year_implausible": "参考文献年份不可能",
    "reference_pages_implausible": "参考文献页码倒置",
    "reference_doi_malformed": "DOI 格式错误",
    "reference_doi_publisher_mismatch": "DOI 与期刊出版社不符",
    "reference_arxiv_inconsistent": "arXiv 编号与年份矛盾",
    "reference_ai_tool_artifact": "参考文献含 AI 对话工具痕迹",
    "ai_tool_artifact_in_text": "正文含 AI 对话工具痕迹",
    "ci_bounds_invalid": "置信区间不成立",
    "ci_p_inconsistent": "置信区间与 P 值不符",
    "ci_asymmetric": "点估计偏离区间中心",
    "significance_star_mismatch": "显著性星号与数值不符",
    "correlation_matrix_invalid": "相关矩阵不成立",
    "effect_size_inconsistent": "效应量与 F 值不符",
    "author_year_citation_unmatched": "作者–年份引用无对应文献",
    "citation_year_mismatch": "引用年份与文献不符",
    "count_percent_mismatch": "例数与百分比对不上",
    "table_total_mismatch": "合计与各项之和不符",
    "table_average_mismatch": "平均值算不出来",
    "subgroup_sum_mismatch": "分组人数与总数不符",
    "reported_t_inconsistent": "表中 t 值与均值/SD 不符",
    "reported_chi2_inconsistent": "表中 χ² 与例数不符",
    "df_exceeds_sample": "自由度超过样本量",
    "regression_row_inconsistent": "回归表一行内数字对不上",
    "anova_table_inconsistent": "方差分析表内部对不上",
    "figure_table_ref_missing": "引用了不存在的图表",
    "caption_number_duplicate": "图表编号重复",
    "caption_number_gap": "图表编号不连续",
    "caption_never_referenced": "图表未被正文引用",
    "duplicate_caption_text": "题注完全相同",
    "broken_field_reference": "Word 交叉引用失效",
    "undefined_label_reference": "\\ref 引用了未定义的标签",
    "duplicate_label": "\\label 重复定义",
    "float_label_unreferenced": "图表标签未被引用",
}


def type_label(t):
    return TYPE_LABELS.get(t, t or "")


BASELINE_VERDICT_COLUMNS = [("table", "表"), ("method", "方法"), ("ref", "引用"), ("column", "指标列"),
                            ("reportedHere", "本文所报"), ("reportedInSource", "原文"), ("verdict", "判读"), ("comment", "说明")]


def baseline_summary(data):
    """一句话概括脚本的对比方法核查（表数、基线数、联网情况、各类信号数）。"""
    dossier = data.get("baselines") or {}
    if not dossier:
        return ""
    tables = dossier.get("tables") or []
    cited = sum(1 for t in tables for b in t.get("baselines", []) if b.get("refs"))
    total = sum(len(t.get("baselines", [])) for t in tables)
    parts = [f"脚本识别出 {len(tables)} 张对比表、{total} 个对比方法（{cited} 个能对应到参考文献）"]
    online = dossier.get("online") or {}
    if online.get("enabled"):
        parts.append(f"联网取回被引原文 {online.get('papersFetched', 0)}/{online.get('papersRequested', 0)} 篇"
                     f"（全文 {online.get('fullText', 0)}、仅摘要 {online.get('abstractOnly', 0)}）")
    else:
        parts.append("未联网核对原文")
    counts = Counter(fd.get("type") for fd in data.get("findings", []) if fd.get("type") in BASELINE_TYPES)
    if counts:
        parts.append("自动信号：" + "、".join(f"{type_label(k)} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))
    else:
        parts.append("没有自动信号")
    return "；".join(parts) + "。"


REFERENCE_VERDICT_COLUMNS = [("ref", "条目"), ("verdict", "判读"), ("source", "来源"), ("comment", "说明")]
REFERENCE_VERDICTS = ("已核实", "题录有误", "查无此文（疑似虚构）", "引用内容与文献不符", "无法核实")


def reference_summary(data, verdicts):
    """一句话概括参考文献核查（条目数、离线信号、模型核对结果）。"""
    dossier = data.get("references") or {}
    if not dossier:
        return ""
    parts = [f"共 {dossier.get('entryCount', 0)} 条参考文献（脚本解析出作者和年份的 {dossier.get('parsedCount', 0)} 条）",
             f"离线信号 {dossier.get('withSignals', 0)} 条",
             f"建议优先核对 {dossier.get('verifyFirstCount', 0)} 条"]
    rv = verdicts.get("referenceVerdicts") or []
    if rv:
        counts = Counter(str(v.get("verdict", "")) for v in rv)
        detail = "、".join(f"{k} {counts[k]}" for k in REFERENCE_VERDICTS if counts.get(k)) or "、".join(f"{k} {v}" for k, v in counts.items())
        parts.append(f"模型已核对 {len(rv)} 条：{detail}")
    else:
        parts.append("模型尚未逐条核对（referenceVerdicts 为空）")
    return "；".join(parts) + "。"


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_report_model(findings_path, verdicts_path):
    data = load_json(findings_path) if findings_path and os.path.isfile(findings_path) else {}
    verdicts = load_json(verdicts_path) if verdicts_path and os.path.isfile(verdicts_path) else {}
    return data, verdicts


def generate_html_report(data, verdicts, out_html, template_path=None):
    rows = []
    findings = data.get("findings", [])
    vmap = {v.get("id"): v for v in verdicts.get("verdicts", [])}
    findings_sorted = sorted(findings, key=lambda f: SEV_ORDER.get(f.get("severity"), 9))
    numbering_rows = []
    for fd in findings_sorted:
        v = vmap.get(fd.get("id"), {})
        verdict = v.get("verdict", "—")
        comment = v.get("comment", "")
        (numbering_rows if fd.get("type") in NUMBERING_TYPES else rows).append(
            f"<tr class='sev-{_html_escape(fd.get('severity',''))}'>"
            f"<td>{_html_escape(fd.get('id',''))}</td>"
            f"<td>{SEV_LABEL.get(fd.get('severity'),'')}</td>"
            f"<td>{_html_escape(type_label(fd.get('type','')))}<br><small>{_html_escape(fd.get('type',''))}</small></td>"
            f"<td>{_html_escape(fd.get('location',''))}</td>"
            f"<td>{_html_escape(fd.get('explanation',''))}<br><small>{_html_escape(json.dumps(fd.get('stat',{}), ensure_ascii=False))}</small></td>"
            f"<td><b>{_html_escape(str(verdict))}</b><br>{_html_escape(comment)}</td>"
            f"</tr>"
        )
    image_rows = []
    for iv in verdicts.get("imageVerdicts", []):
        image_rows.append(
            f"<tr class='sev-{_html_escape(iv.get('severity','info'))}'>"
            f"<td>{_html_escape(iv.get('file',''))}</td>"
            f"<td>{SEV_LABEL.get(iv.get('severity','info'),'')}</td>"
            f"<td>{_html_escape(iv.get('issue',''))}</td>"
            f"<td>{_html_escape(iv.get('comment',''))}</td>"
            f"</tr>"
        )
    baseline_rows = []
    for bv in verdicts.get("baselineVerdicts", []):
        cells = "".join(
            f"<td>{'<b>' if k == 'verdict' else ''}{_html_escape(str(bv.get(k, '') or ''))}{'</b>' if k == 'verdict' else ''}"
            + (f"<br><small>{SEV_LABEL.get(bv.get('severity'), '')}</small>" if k == "verdict" and bv.get("severity") else "")
            + (f"<br><small>{_html_escape(bv.get('source', ''))}</small>" if k == "comment" and bv.get("source") else "")
            + "</td>"
            for k, _h in BASELINE_VERDICT_COLUMNS)
        baseline_rows.append(f"<tr class='sev-{_html_escape(bv.get('severity', 'info'))}'>{cells}</tr>")
    baseline_head = "".join(f"<th>{h}</th>" for _k, h in BASELINE_VERDICT_COLUMNS)
    reference_rows = []
    for rv in verdicts.get("referenceVerdicts", []):
        cells = "".join(
            f"<td>{'<b>' if k == 'verdict' else ''}{_html_escape(str(rv.get(k, '') or ''))}{'</b>' if k == 'verdict' else ''}"
            + (f"<br><small>{SEV_LABEL.get(rv.get('severity'), '')}</small>" if k == "verdict" and rv.get("severity") else "")
            + "</td>"
            for k, _h in REFERENCE_VERDICT_COLUMNS)
        reference_rows.append(f"<tr class='sev-{_html_escape(rv.get('severity', 'info'))}'>{cells}</tr>")
    reference_head = "".join(f"<th>{h}</th>" for _k, h in REFERENCE_VERDICT_COLUMNS)
    rsummary = reference_summary(data, verdicts)
    n_reference_issues = sum(1 for rv in verdicts.get("referenceVerdicts", []) if rv.get("severity") in ("high", "medium", "low"))
    bsummary = baseline_summary(data)
    sev_counts = data.get("severityCounts", {})
    overall = verdicts.get("overallAssessment", "（待模型填写整体结论）")
    n_baseline_issues = sum(1 for bv in verdicts.get("baselineVerdicts", []) if bv.get("severity") in ("high", "medium", "low"))

    html = f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>geng-skills 论文诚信自检报告</title>
<style>
body{{font-family:'Segoe UI',-apple-system,Arial,'Microsoft YaHei',sans-serif;margin:32px;color:#1a1a1a}}
h1{{text-align:center}}
.meta{{background:#f6f7f9;padding:12px 16px;border-radius:8px;margin:16px 0;font-size:14px}}
.cards{{display:flex;gap:12px;margin:16px 0;flex-wrap:wrap}}
.card{{flex:1;min-width:120px;background:#fff;border:1px solid #e4e6eb;border-radius:8px;padding:12px;text-align:center}}
.card .n{{font-size:28px;font-weight:700}}
table{{width:100%;border-collapse:collapse;margin:16px 0;font-size:13px}}
th,td{{border:1px solid #e4e6eb;padding:8px;vertical-align:top;text-align:left}}
th{{background:#f0f2f5}}
.sev-high{{background:#fdecec}}.sev-medium{{background:#fff5e6}}.sev-low{{background:#fffbe6}}
.overall{{background:#eef6ff;border:1px solid #cfe3ff;border-radius:8px;padding:16px;margin:16px 0}}
small{{color:#666}}
.footer{{margin-top:24px;font-size:12px;color:#888;text-align:center}}
</style></head><body>
<h1>geng-skills · 论文诚信自检报告</h1>
<div class="meta">
<b>文档：</b>{_html_escape(str(data.get('source','—')))}
<b>生成时间：</b>{datetime.now().strftime('%Y-%m-%d %H:%M')}
<b>检测类型：</b>数据完整性 + 统计量与表格算术 + 参考文献核查 + 对比方法核查 + 图像取证（投稿前自检）
</div>
<div class="cards">
<div class="card"><div class="n">{sev_counts.get('high',0)}</div>高风险</div>
<div class="card"><div class="n">{sev_counts.get('medium',0)}</div>中风险</div>
<div class="card"><div class="n">{sev_counts.get('low',0)}</div>低风险</div>
<div class="card"><div class="n">{n_baseline_issues}</div>对比方法问题</div>
<div class="card"><div class="n">{n_reference_issues}</div>参考文献问题</div>
<div class="card"><div class="n">{len(verdicts.get('imageVerdicts',[]))}</div>图像问题</div>
</div>
<div class="overall"><b>整体结论：</b><br>{_html_escape(str(overall))}</div>
<h2>数据异常 + 模型判读</h2>
<table><thead><tr><th>ID</th><th>风险</th><th>类型</th><th>位置</th><th>信号说明 / 统计</th><th>模型判读</th></tr></thead>
<tbody>{''.join(rows) if rows else '<tr><td colspan=6>未检出数据异常信号。</td></tr>'}</tbody></table>
<h2>对比方法核查（模型对照被引原文判读）</h2>
<p><small>{_html_escape(bsummary) if bsummary else '本次未做对比方法核查。'}</small></p>
<table><thead><tr>{baseline_head}</tr></thead>
<tbody>{''.join(baseline_rows) if baseline_rows else '<tr><td colspan=8>未核对对比方法，或模型未写入 baselineVerdicts。</td></tr>'}</tbody></table>
<h2>参考文献核查（离线信号 + 模型逐条核对）</h2>
<p><small>{_html_escape(rsummary) if rsummary else '本次未做参考文献核查。'}</small></p>
<table><thead><tr>{reference_head}</tr></thead>
<tbody>{''.join(reference_rows) if reference_rows else '<tr><td colspan=4>模型未写入 referenceVerdicts（未逐条核对参考文献）。</td></tr>'}</tbody></table>
<h2>图表编号与交叉引用（排版类问题，不作为诚信信号）</h2>
<table><thead><tr><th>ID</th><th>风险</th><th>类型</th><th>位置</th><th>说明 / 统计</th><th>模型判读</th></tr></thead>
<tbody>{''.join(numbering_rows) if numbering_rows else '<tr><td colspan=6>未发现图表编号或交叉引用问题。</td></tr>'}</tbody></table>
<h2>图像取证（模型视觉判读）</h2>
<table><thead><tr><th>图片</th><th>风险</th><th>问题</th><th>说明</th></tr></thead>
<tbody>{''.join(image_rows) if image_rows else '<tr><td colspan=4>未发现图像问题或未进行图像判读。</td></tr>'}</tbody></table>
<div class="footer">
本报告为投稿前科研诚信【自检】参考，不构成造假结论，亦不对应任何官方检测系统。<br>
geng-skills · 灵感来自"耿同学"的学术打假 · 开源工具
</div>
</body></html>"""
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(html)
    return out_html


def _html_escape(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


# 中文 TrueType 字体候选（reportlab 不支持 CFF/OTF 轮廓的字体，如 Noto Sans CJK .otf、苹方）
CJK_FONT_CANDIDATES = [
    ("C:/Windows/Fonts/msyh.ttc", "MSYH"),
    ("C:/Windows/Fonts/simhei.ttf", "SimHei"),
    ("C:/Windows/Fonts/simsun.ttc", "SimSun"),
    ("/System/Library/Fonts/STHeiti Medium.ttc", "STHeiti"),
    ("/System/Library/Fonts/STHeiti Light.ttc", "STHeiti"),
    ("/Library/Fonts/Arial Unicode.ttf", "ArialUnicode"),
    ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "ArialUnicode"),
    ("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "WQYMicroHei"),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "WQYZenHei"),
    ("/usr/share/fonts/wqy-microhei/wqy-microhei.ttc", "WQYMicroHei"),
    ("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf", "DroidSansFallback"),
]


def register_cjk_font(pdfmetrics, TTFont):
    """依次尝试 环境变量 GENG_PDF_FONT -> 系统中文 TTF -> reportlab 内置 STSong-Light（任何系统都可用）。"""
    candidates = list(CJK_FONT_CANDIDATES)
    env_font = os.environ.get("GENG_PDF_FONT")
    if env_font:
        candidates.insert(0, (env_font, "GengCustom"))
    for fp, fn in candidates:
        if os.path.isfile(fp):
            try:
                pdfmetrics.registerFont(TTFont(fn, fp))
                return fn
            except Exception:
                continue
    try:
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        return "STSong-Light"
    except Exception:
        return "Helvetica"


def generate_pdf_report(data, verdicts, out_pdf):
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                        TableStyle)
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        return None

    font_name = register_cjk_font(pdfmetrics, TTFont)

    styles = getSampleStyleSheet()
    base = ParagraphStyle("base", parent=styles["Normal"], fontName=font_name, fontSize=8, leading=11)
    title = ParagraphStyle("title", parent=styles["Title"], fontName=font_name, fontSize=18)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontName=font_name, fontSize=12)

    doc = SimpleDocTemplate(out_pdf, pagesize=A4, topMargin=18 * mm, bottomMargin=16 * mm,
                            leftMargin=14 * mm, rightMargin=14 * mm)
    story = []
    story.append(Paragraph("geng-skills · 论文诚信自检报告", title))
    story.append(Spacer(1, 6))
    sev_counts = data.get("severityCounts", {})
    meta = (f"文档：{_html_escape(data.get('source','—'))}　生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}<br/>"
            f"检测类型：数据完整性 + 统计量与表格算术 + 参考文献核查 + 对比方法核查 + 图像取证（投稿前自检）<br/>"
            f"风险统计：高 {sev_counts.get('high',0)}　中 {sev_counts.get('medium',0)}　"
            f"低 {sev_counts.get('low',0)}　对比方法问题 "
            f"{sum(1 for bv in verdicts.get('baselineVerdicts', []) if bv.get('severity') in ('high', 'medium', 'low'))}"
            f"　参考文献问题 {sum(1 for rv in verdicts.get('referenceVerdicts', []) if rv.get('severity') in ('high', 'medium', 'low'))}"
            f"　图像问题 {len(verdicts.get('imageVerdicts',[]))}")
    story.append(Paragraph(meta, base))
    story.append(Spacer(1, 8))
    overall = verdicts.get("overallAssessment", "（待模型填写整体结论）")
    story.append(Paragraph("整体结论", h2))
    story.append(Paragraph(_html_escape(str(overall)), base))
    story.append(Spacer(1, 8))

    # 数据表
    story.append(Paragraph("数据异常 + 模型判读", h2))
    vmap = {v.get("id"): v for v in verdicts.get("verdicts", [])}
    header = ["ID", "风险", "类型", "位置", "信号说明 / 统计", "模型判读"]
    table_data = [[Paragraph(h, base) for h in header]]
    findings_sorted = sorted(data.get("findings", []), key=lambda f: SEV_ORDER.get(f.get("severity"), 9))
    numbering_data = [[Paragraph(h, base) for h in header]]
    for fd in findings_sorted:
        v = vmap.get(fd.get("id"), {})
        stat = json.dumps(fd.get("stat", {}), ensure_ascii=False)
        target = numbering_data if fd.get("type") in NUMBERING_TYPES else table_data
        cells = [
            _html_escape(fd.get("id", "")), SEV_LABEL.get(fd.get("severity"), ""),
            _html_escape(type_label(fd.get("type", ""))) + "<br/><font size=6 color='#666'>" + _html_escape(fd.get("type", "")) + "</font>",
            _html_escape(fd.get("location", "")),
            _html_escape(fd.get("explanation", "")) + "<br/><font size=6 color='#666'>" + _html_escape(stat[:300]) + "</font>",
            "<b>" + _html_escape(str(v.get("verdict", "—"))) + "</b><br/>" + _html_escape(v.get("comment", "")),
        ]
        target.append([Paragraph(c, base) for c in cells])
    if len(table_data) == 1:
        table_data.append([Paragraph("未检出数据异常信号。", base)] + [Paragraph("", base)] * 5)
    t = Table(table_data, colWidths=[18 * mm, 10 * mm, 24 * mm, 30 * mm, 60 * mm, 40 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0d4da")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef0f3")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(t)
    story.append(Spacer(1, 10))

    # 对比方法核查表
    story.append(Paragraph("对比方法核查（模型对照被引原文判读）", h2))
    bsummary = baseline_summary(data)
    story.append(Paragraph(_html_escape(bsummary) if bsummary else "本次未做对比方法核查。", base))
    story.append(Spacer(1, 4))
    bdata = [[Paragraph(h, base) for _k, h in BASELINE_VERDICT_COLUMNS]]
    bstyle = [
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0d4da")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef0f3")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    sev_bg = {"high": "#fdecec", "medium": "#fff5e6", "low": "#fffbe6"}
    for bv in verdicts.get("baselineVerdicts", []):
        row = []
        for k, _h in BASELINE_VERDICT_COLUMNS:
            val = _html_escape(str(bv.get(k, "") or ""))
            if k == "verdict":
                val = "<b>" + val + "</b>" + (("<br/>风险：" + SEV_LABEL.get(bv.get("severity"), "")) if bv.get("severity") else "")
            if k == "comment" and bv.get("source"):
                val += "<br/><font size=6 color='#666'>" + _html_escape(bv["source"]) + "</font>"
            row.append(Paragraph(val, base))
        bdata.append(row)
        if bv.get("severity") in sev_bg:
            bstyle.append(("BACKGROUND", (0, len(bdata) - 1), (-1, len(bdata) - 1), colors.HexColor(sev_bg[bv["severity"]])))
    if len(bdata) == 1:
        bdata.append([Paragraph("未核对对比方法，或模型未写入 baselineVerdicts。", base)] + [Paragraph("", base)] * 7)
        bstyle.append(("SPAN", (0, 1), (-1, 1)))
    bt = Table(bdata, colWidths=[14 * mm, 24 * mm, 13 * mm, 22 * mm, 15 * mm, 28 * mm, 18 * mm, 48 * mm], repeatRows=1)
    bt.setStyle(TableStyle(bstyle))
    story.append(bt)
    story.append(Spacer(1, 10))

    # 参考文献核查表
    story.append(Paragraph("参考文献核查（离线信号 + 模型逐条核对）", h2))
    rsummary = reference_summary(data, verdicts)
    story.append(Paragraph(_html_escape(rsummary) if rsummary else "本次未做参考文献核查。", base))
    story.append(Spacer(1, 4))
    rdata = [[Paragraph(h, base) for _k, h in REFERENCE_VERDICT_COLUMNS]]
    rstyle = [
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0d4da")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef0f3")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    for rv in verdicts.get("referenceVerdicts", []):
        row = []
        for k, _h in REFERENCE_VERDICT_COLUMNS:
            val = _html_escape(str(rv.get(k, "") or ""))
            if k == "verdict":
                val = "<b>" + val + "</b>" + (("<br/>风险：" + SEV_LABEL.get(rv.get("severity"), "")) if rv.get("severity") else "")
            if k == "source":
                val = "<font size=6>" + val + "</font>"
            row.append(Paragraph(val, base))
        rdata.append(row)
        if rv.get("severity") in sev_bg:
            rstyle.append(("BACKGROUND", (0, len(rdata) - 1), (-1, len(rdata) - 1), colors.HexColor(sev_bg[rv["severity"]])))
    if len(rdata) == 1:
        rdata.append([Paragraph("模型未写入 referenceVerdicts（未逐条核对参考文献）。", base)] + [Paragraph("", base)] * 3)
        rstyle.append(("SPAN", (0, 1), (-1, 1)))
    rt = Table(rdata, colWidths=[62 * mm, 26 * mm, 40 * mm, 54 * mm], repeatRows=1)
    rt.setStyle(TableStyle(rstyle))
    story.append(rt)
    story.append(Spacer(1, 10))

    # 图表编号
    story.append(Paragraph("图表编号与交叉引用（排版类问题，不作为诚信信号）", h2))
    if len(numbering_data) == 1:
        numbering_data.append([Paragraph("未发现图表编号或交叉引用问题。", base)] + [Paragraph("", base)] * 5)
    nt = Table(numbering_data, colWidths=[18 * mm, 10 * mm, 24 * mm, 30 * mm, 60 * mm, 40 * mm], repeatRows=1)
    nt.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0d4da")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef0f3")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(nt)
    story.append(Spacer(1, 10))

    # 图像表
    story.append(Paragraph("图像取证（模型视觉判读）", h2))
    iheader = ["图片", "风险", "问题", "说明"]
    idata = [[Paragraph(h, base) for h in iheader]]
    for iv in verdicts.get("imageVerdicts", []):
        idata.append([Paragraph(_html_escape(str(iv.get(k, ""))), base)
                      for k in ("file",)] +
                     [Paragraph(SEV_LABEL.get(iv.get("severity", "info"), ""), base),
                      Paragraph(_html_escape(iv.get("issue", "")), base),
                      Paragraph(_html_escape(iv.get("comment", "")), base)])
    if len(idata) == 1:
        idata.append([Paragraph("未发现图像问题或未进行图像判读。", base)] + [Paragraph("", base)] * 3)
    it = Table(idata, colWidths=[40 * mm, 12 * mm, 50 * mm, 80 * mm], repeatRows=1)
    it.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0d4da")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef0f3")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(it)
    story.append(Spacer(1, 12))
    story.append(Paragraph(
        "本报告为投稿前科研诚信【自检】参考，不构成造假结论，亦不对应任何官方检测系统。"
        "geng-skills · 灵感来自“耿同学”的学术打假 · 开源工具", base))

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont(font_name, 7)
        canvas.drawRightString(A4[0] - 14 * mm, 10 * mm, f"第 {d.page} 页")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out_pdf


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def cmd_data(args):
    if args.verify_refs:
        print("[data] --verify-refs：将把参考文献的 DOI / 条目文本发送到 Crossref 公共 API 核对。", file=sys.stderr)
    if args.fetch_baselines:
        print("[data] --fetch-baselines：将把被引对比方法的 arXiv 编号 / DOI / 标题发送到 arXiv、OpenAlex、Crossref 检索原文，"
              f"最多 {args.max_baseline_papers} 篇，并检查文中代码/数据链接（含 GitHub API）。", file=sys.stderr)
    for path in args.data_file or []:
        if not os.path.isfile(path):
            raise SystemExit(f"找不到原始数据文件: {path}")
    out_dir = os.path.dirname(os.path.abspath(args.out))
    today = None
    if args.today:
        try:
            today = datetime.strptime(args.today, "%Y-%m-%d").date()
        except ValueError:
            raise SystemExit(f"--today 需要 YYYY-MM-DD 格式：{args.today}")
    result = analyze(args.input, verify_refs=args.verify_refs, mailto=args.mailto, data_files=args.data_file,
                     fetch_baselines=args.fetch_baselines, baseline_out_dir=out_dir,
                     max_baseline_papers=args.max_baseline_papers, paper_year=args.paper_year, today=today)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    refs_dossier = result.get("references") or {}
    rpath = args.references_out or os.path.splitext(args.out)[0] + ".references.json"
    if args.references_out or refs_dossier.get("entries"):
        with open(rpath, "w", encoding="utf-8") as f:
            json.dump(refs_dossier, f, ensure_ascii=False, indent=2)
    dossier = result.get("baselines") or {}
    bpath = args.baselines_out or os.path.splitext(args.out)[0] + ".baselines.json"
    if args.baselines_out or dossier.get("tables") or dossier.get("links") or dossier.get("datasetClaims"):
        with open(bpath, "w", encoding="utf-8") as f:
            json.dump(dossier, f, ensure_ascii=False, indent=2)
    print(f"[data] 已分析 {result['stats']['tableCount']} 张表 / "
          f"{result['stats']['numberCountText'] + result['stats']['numberCountTables']} 个数字，"
          f"检出 {len(result['findings'])} 条信号 -> {args.out}")
    sc = result["severityCounts"]
    print(f"       风险：高 {sc.get('high',0)} / 中 {sc.get('medium',0)} / 低 {sc.get('low',0)}")
    low_info = result["stats"].get("duplicatesSkippedLowInformation", 0)
    if low_info:
        print(f"       另有 {low_info} 处低信息量的重复（小整数、类别编码、取整的 P 值）未列出")
    nodf = result["stats"].get("reportedTestsNoDf", 0)
    print(f"       正文统计检验 {result['stats']['reportedTests']} 处已重算 p 值"
          + (f"，另有 {nodf} 处未写自由度，按上下界核对" if nodf else "")
          + f"；参考文献 {result['stats']['referenceCount']} 条"
          + ("（已联网核对）" if result['stats']['referencesVerifiedOnline'] else "（未联网核对，可加 --verify-refs）"))
    if refs_dossier.get("entries"):
        print(f"       参考文献离线核查：{refs_dossier.get('withSignals', 0)} 条有信号，建议优先核对 {refs_dossier.get('verifyFirstCount', 0)} 条"
              f" -> 档案 {rpath}")
    if result.get("sampleSizes"):
        print(f"       样本量台账 {len(result['sampleSizes'])} 处（findings.json 的 sampleSizes），请对照摘要、方法、结果和表头核对")
    for info in result["stats"].get("rawDataFiles", []):
        sheets = "、".join(f"{s['sheet']}（{s['rows']} 行 / {s['numericColumns']} 个数值列）" for s in info["sheets"])
        print(f"       原始数据 {info['file']}：{sheets}")
    if dossier.get("tables") or dossier.get("links") or dossier.get("datasetClaims"):
        online = dossier.get("online") or {}
        line = (f"       对比方法：{result['stats']['comparisonTables']} 张对比表、{result['stats']['citedBaselines']} 个带引用的基线"
                f" -> 档案 {bpath}")
        if online.get("enabled"):
            line += (f"；已联网取回 {online.get('papersFetched', 0)}/{online.get('papersRequested', 0)} 篇"
                     f"（全文 {online.get('fullText', 0)}，仅摘要 {online.get('abstractOnly', 0)}），原文在 "
                     f"{os.path.join(out_dir, 'baseline_sources')}")
        else:
            line += "（未联网核对原文，可加 --fetch-baselines）"
        print(line)


def cmd_images(args):
    manifest = run_image_extraction(args.input, args.out_dir, contact_sheet=args.contact_sheet)
    out_json = os.path.join(args.out_dir, "manifest.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"[images] 抽取 {manifest['imageCount']} 张图片到 {args.out_dir}（清单 {out_json}）")
    if manifest["unresolvedCount"]:
        print(f"         有 {manifest['unresolvedCount']} 个 \\includegraphics 未能定位源文件。")
    if manifest["exactDuplicateFiles"]:
        print(f"         发现 {len(manifest['exactDuplicateFiles'])} 组完全相同的图片文件（sha1 一致）。")
    if manifest["reusedImages"]:
        print(f"         发现 {len(manifest['reusedImages'])} 张图片在文中被插入多次（见 manifest.json 的 reusedImages）。")
    if manifest.get("nearDuplicates"):
        print(f"         感知哈希发现 {len(manifest['nearDuplicates'])} 对近重复区域（可能经缩放/裁剪/旋转/镜像），"
              "对照图见 _near_dup_*.png，需看图确认。")
    if manifest.get("generatorMarkedImages"):
        print(f"         有 {len(manifest['generatorMarkedImages'])} 张图片的元数据带 AI 生成标记（见 manifest.json 的 generatorMarkedImages）。")
    if manifest["vectorPreviews"]:
        print(f"         已把 {manifest['vectorPreviews']} 个 PDF 矢量图渲染为 *.preview.png 供看图。")
    if manifest.get("contactSheet"):
        print(f"         缩略图拼版：{manifest['contactSheet']}")


def cmd_grim(args):
    res = grim_check(args.mean, args.n, args.decimals, items=args.items)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_grimmer(args):
    res = consistency_check.grimmer_check(args.mean, args.sd, args.n, args.decimals, args.sd_decimals,
                                          items=args.items, sample=not args.population)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_sprite(args):
    res = sprite_lite(args.mean, args.sd, args.n, args.min, args.max, sample=not args.population)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_report(args):
    data, verdicts = build_report_model(args.findings, args.verdicts)
    out = args.out
    if out.lower().endswith(".pdf"):
        pdf = generate_pdf_report(data, verdicts, out)
        if pdf:
            print(f"[report] PDF 已生成 -> {pdf}")
            return
        # 降级
        html_out = os.path.splitext(out)[0] + ".html"
        generate_html_report(data, verdicts, html_out, args.template)
        print(f"[report] 未安装 reportlab，已降级生成 HTML -> {html_out}")
    else:
        generate_html_report(data, verdicts, out, args.template)
        print(f"[report] HTML 已生成 -> {out}")


def main():
    ap = argparse.ArgumentParser(description="geng-skills 论文诚信自检工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("data", help="抽取数值并运行取证统计")
    p.add_argument("--input", required=True, help=".docx / .tex / latex 目录")
    p.add_argument("--out", default="findings.json")
    p.add_argument("--verify-refs", action="store_true",
                   help="联网到 Crossref 核对参考文献 DOI 是否存在、标题是否相符、是否被撤稿（需用户同意）")
    p.add_argument("--mailto", help="可选：Crossref / OpenAlex polite pool 的联系邮箱（必须由用户提供，不要编造）")
    p.add_argument("--data-file", action="append", metavar="FILE",
                   help="论文背后的原始数据（.csv / .tsv / .xlsx），可重复；做末位数字、Benford、重复行/列/数据块检查")
    p.add_argument("--fetch-baselines", action="store_true",
                   help="联网到 arXiv / OpenAlex / Crossref 取回被引对比方法的原文并核对数值，检查代码/数据链接（需用户同意）")
    p.add_argument("--max-baseline-papers", type=int, default=30, help="--fetch-baselines 最多检索的被引文献篇数，默认 30")
    p.add_argument("--baselines-out", help="对比方法档案输出路径，默认 <out 文件名>.baselines.json")
    p.add_argument("--paper-year", type=int, help="本文年份（用于提示晚于本文的对比方法；LaTeX 的 \\date 里有年份时自动读取）")
    p.add_argument("--references-out", help="参考文献核查档案输出路径，默认 <out 文件名>.references.json")
    p.add_argument("--today", help="核查参考文献年份时用的“今天”（YYYY-MM-DD），默认系统日期；测试或复现旧报告时用")
    p.set_defaults(func=cmd_data)

    p = sub.add_parser("images", help="抽取图片 + 生成清单")
    p.add_argument("--input", required=True, help=".docx / .tex / latex 目录")
    p.add_argument("--out-dir", default="extracted_images")
    p.add_argument("--contact-sheet", action="store_true", help="生成缩略图拼版（需 Pillow）")
    p.set_defaults(func=cmd_images)

    p = sub.add_parser("grim", help="GRIM 均值自洽检验")
    p.add_argument("--mean", type=float, required=True)
    p.add_argument("--n", type=int, required=True)
    p.add_argument("--decimals", type=int, required=True)
    p.add_argument("--items", type=int, default=1, help="多题量表的题目数（均分=总分/(n×题数)），默认 1")
    p.set_defaults(func=cmd_grim)

    p = sub.add_parser("grimmer", help="GRIMMER：整数数据的均值+标准差能否同时成立")
    p.add_argument("--mean", type=float, required=True)
    p.add_argument("--sd", type=float, required=True)
    p.add_argument("--n", type=int, required=True)
    p.add_argument("--decimals", type=int, required=True, help="均值的小数位数")
    p.add_argument("--sd-decimals", type=int, help="标准差的小数位数（默认同均值）")
    p.add_argument("--items", type=int, default=1, help="多题量表的题目数（报告的是题均分时），默认 1")
    p.add_argument("--population", action="store_true", help="把 SD 当作总体标准差(除以 n)；默认按样本标准差(除以 n-1)")
    p.set_defaults(func=cmd_grimmer)

    p = sub.add_parser("sprite", help="SPRITE-lite 标准差可能性检验（需取值上下界）")
    p.add_argument("--mean", type=float, required=True)
    p.add_argument("--sd", type=float, required=True)
    p.add_argument("--n", type=int, required=True)
    p.add_argument("--min", type=float, required=True, help="取值下界（如量表最小值）")
    p.add_argument("--max", type=float, required=True, help="取值上界（如量表最大值）")
    p.add_argument("--population", action="store_true",
                   help="把 SD 当作总体标准差(除以 n)；默认按样本标准差(除以 n-1)")
    p.set_defaults(func=cmd_sprite)

    p = sub.add_parser("report", help="生成 PDF/HTML 报告")
    p.add_argument("--findings", help="data 子命令产出的 findings.json")
    p.add_argument("--verdicts", help="模型判读结果 verdicts.json")
    p.add_argument("--out", default="report.pdf")
    p.add_argument("--template", help="HTML 模板（可选）")
    p.set_defaults(func=cmd_report)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
