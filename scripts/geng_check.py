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
          表格算术（例数与百分比、合计、平均、分组人数）、两组汇总表的 t/χ² 重算、图表编号与交叉引用；
          v1.10 起可以改完再查：--previous 上次的 findings.json [--previous-verdicts 上次的 verdicts.json]，
          .doc / .wps / .rtf / .odt 先用本机的 Word、WPS 或 LibreOffice 转成 .docx 再查；
          v1.11 起可以直接查 .pdf，要装 PyMuPDF，没读成的表格会列出来并渲染成图片；
          v1.13 起给了 --data-file 就用原始数据重算论文表格里的均值、标准差、中位数、例数和 P 值，
          没对上的行列写进 .rawmap.json，补好后用 --data-map 传回来）
  cross   几篇论文放在一起比：同一串数据、同一张图是否在两篇里都出现（v1.12）-> cross.json
  images  从 .docx / .tex / .pdf / 目录抽取所有图片 + 生成清单 manifest.json（可选缩略图拼版）
  grim    GRIM 自洽检验：给定 均值/样本量/小数位（可选题目数），判断报告均值在数学上是否可能
  sprite  SPRITE-lite：给定 均值/标准差/样本量/取值上下界，判断报告标准差在数学上是否可能
  report  合并 findings.json + 模型给出的 verdicts.json -> report.pdf（缺 reportlab 则 report.html）

用法示例：
  python geng_check.py data   --input paper.docx --out findings.json
  python geng_check.py data   --input paper.tex  --out findings.json
  python geng_check.py data   --input paper.pdf  --out findings.json
  python geng_check.py data   --input paper.docx --out findings.json --data-file raw.xlsx
  python geng_check.py cross  paper1.docx paper2.pdf thesis.docx --out cross.json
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
TOOL_VERSION = "1.13.0"

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import baseline_check  # noqa: E402
import consistency_check  # noqa: E402
import cross_check  # noqa: E402
import cross_report  # noqa: E402
import docx_comments  # noqa: E402
import legacy_doc  # noqa: E402
import numbering_check  # noqa: E402
import pdf_comments  # noqa: E402
import pdf_images  # noqa: E402
import pdf_source  # noqa: E402
import raw_match  # noqa: E402
import rawdata_check  # noqa: E402
import recheck  # noqa: E402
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
    raise SystemExit(f"不支持的输入类型: {input_path}（支持 .docx / .doc / .wps / .rtf / .odt / .pdf / .tex / 目录）")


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
        "toolVersion": TOOL_VERSION,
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
    tables = []
    if ext == ".docx":
        full_text, tables = read_docx(input_path)
    else:
        with open(input_path, "r", encoding="utf-8", errors="replace") as f:
            full_text = f.read()
    body, raw_entries = refs_check.split_plain_references(full_text)
    entries = []
    for text in raw_entries:
        doi = refs_check.DOI_RE.search(text)
        entries.append({"text": text, "doi": doi.group(1).rstrip(".") if doi else "", "title": ""})
    return {"kind": "plain", "bodyText": body, "entries": entries, "citedKeys": [],
            "tableText": "\n".join(" | ".join(map(str, row)) for table in tables for row in table)}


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
        findings += refs_check.check_numeric_citations(refinfo.get("bodyText", ""), [e["text"] for e in entries], source_label,
                                                       table_text=refinfo.get("tableText", ""))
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
            paper_year=None, baseline_pause=1.0, today=None, data_map=None):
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
    if data_files:  # v1.13：表格里的数能不能从原始数据算出来
        match_findings, result["rawMatch"] = raw_match.check_raw_match(rich_tables, data_files, label, chi_square_pvalue, data_map)
        extra += match_findings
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


W_P = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
W_T = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
FIGURE_TITLE_RE = re.compile(r"(?:附?图|(?:Supplementary\s+|Extended\s+Data\s+)?Fig(?:ure)?s?\.?)\s*[A-Za-z]?\d", re.I)


def docx_media_references(z):
    """统计 document.xml 里每个 media 文件被引用（插入）了几次，并找出各处的图题 -> (次数, {media: [图题]})。

    Word 会把内容完全相同的图片只存一份 media 文件、多处共用同一个关系 ID，
    所以"同一张图在文中用了两次"在 media 目录里看不出来，只能靠引用计数发现。
    图题取图片所在段落或后面几段里第一个以"图 N / Figure N"开头的（中间隔着别的正文就不认）。"""
    import xml.etree.ElementTree as ET
    names = set(z.namelist())
    if "word/_rels/document.xml.rels" not in names:
        return {}, {}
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
    titles, waiting = defaultdict(list), []
    for p in root.iter(W_P):
        shown = [rid_to_media[el.get(R_NS + a)] for el in p.iter() if el.tag.endswith(("}blip", "}imagedata")) for a in ("embed", "id") if el.get(R_NS + a) in rid_to_media]
        waiting += [name for name in shown if name not in waiting]
        text = re.sub(r"\s+", " ", "".join(t.text or "" for t in p.iter(W_T))).strip()
        if FIGURE_TITLE_RE.match(text):
            for name in waiting:
                if text[:160] not in titles[name]:
                    titles[name].append(text[:160])
            waiting = []
        elif len(text) > 60:   # 子图说明（"(a) 对照组"）很短，长段落就是正文了
            waiting = []
    return counts, titles


def extract_images_docx(path, out_dir):
    items = []
    with zipfile.ZipFile(path) as z:
        refs, titles = docx_media_references(z)
        media = [n for n in z.namelist() if n.startswith("word/media/")]
        for n in sorted(media):
            data = z.read(n)
            base = os.path.basename(n)
            out_path = os.path.join(out_dir, base)
            with open(out_path, "wb") as f:
                f.write(data)
            item = {"file": base, "origin": n, "bytes": len(data), "sha1": sha1_of(data), "references": refs.get(n, 0)}
            if titles.get(n):
                item["refContext"] = titles[n][0]
                if titles[n][1:]:
                    item["otherContexts"] = titles[n][1:]
            items.append(item)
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


def run_image_extraction(input_path, out_dir, contact_sheet=False, near_duplicates=True):
    os.makedirs(out_dir, exist_ok=True)
    ext = "" if os.path.isdir(input_path) else os.path.splitext(input_path)[1].lower()
    skipped = 0
    if ext == ".docx":
        items = extract_images_docx(input_path, out_dir)
        source_label = os.path.basename(input_path)
    elif ext == ".pdf":
        try:
            items, skipped = pdf_images.extract_images_pdf(input_path, out_dir)
        except pdf_source.PdfError as exc:
            raise SystemExit(str(exc))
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
        near_dups = image_similarity.find_near_duplicates(paths, out_dir=out_dir) if near_duplicates else []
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
        "skippedImages": skipped,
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
    "raw_value_mismatch": "表里的数和原始数据算出来的不同",
    "raw_count_mismatch": "例数和原始数据数出来的不同",
    "raw_n_mismatch": "样本数和原始数据不同",
    "raw_p_mismatch": "P 值用原始数据算不出来",
    "raw_table_mismatch": "整张表和原始数据对不上",
    "cross_table_overlap": "两篇论文的表里有相同的数",
    "cross_image_reuse": "两篇论文里有相同的图",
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


# ---------------------------------------------------------------------------
# 报告视图（HTML 与 PDF 共用）：结论区、七组概览、信号表、各核查表
# ---------------------------------------------------------------------------

REPORT_INK = "#1F2933"
REPORT_MUTED = "#6B7280"
REPORT_LINE = "#E3E7ED"
REPORT_SOFT = "#F6F7F9"
REPORT_ACCENT = "#24406B"
SEV_COLORS = {"high": ("#C92A2A", "#FFF0F0"), "medium": ("#D9730D", "#FFF4E6"),
              "low": ("#2F9E44", "#EBF7EE"), "info": ("#6B7280", "#F1F3F5")}
SEV_TAG = {"high": "高风险", "medium": "中风险", "low": "低风险", "info": "提示"}
FINDING_VERDICTS = ("确认问题", "需复核", "可解释")
VERDICT_ORDER = {"确认问题": 0, "需复核": 1, "": 2, "可解释": 3}
# "可解释" 不等于 "通过"，所以用灰色而不是绿色
VERDICT_COLORS = {"确认问题": "#C92A2A", "需复核": "#D9730D", "可解释": "#6B7280", "": "#9CA3AF"}
REPORT_SCOPE = "数据完整性 + 统计量与表格算术 + 参考文献核查 + 对比方法核查 + 图像取证（投稿前自检）"
DISCLAIMER = "本报告为投稿前科研诚信【自检】参考，不构成造假结论，亦不对应任何官方检测系统。"

# 七组：报告里的概览按这个顺序，每个 finding type 必须属于其中一组（测试里有检查）
CHECK_GROUPS = [
    ("data", "数据完整性", "末位数字、首位数字、等差数列、重复数据、小数位、GRIM / GRIMMER；给了原始数据时重算表格",
     {"raw_value_mismatch", "raw_count_mismatch", "raw_n_mismatch", "raw_p_mismatch", "raw_table_mismatch",
      "terminal_digit_uniformity", "benford_first_digit", "arithmetic_progression", "duplicate_data_block", "duplicate_row",
      "duplicate_column", "decimal_place_inconsistency", "grim_inconsistent", "grimmer_inconsistent"}),
    ("stats", "统计量与表格算术", "p 值、t / χ²、置信区间、星号、相关矩阵、效应量、例数与百分比、合计与均值、回归和方差分析表",
     {"reported_p_inconsistent", "p_value_bunching", "ci_bounds_invalid", "ci_p_inconsistent", "ci_asymmetric",
      "significance_star_mismatch", "correlation_matrix_invalid", "effect_size_inconsistent", "count_percent_mismatch",
      "table_total_mismatch", "table_average_mismatch", "subgroup_sum_mismatch", "reported_t_inconsistent",
      "reported_chi2_inconsistent", "df_exceeds_sample", "regression_row_inconsistent", "anova_table_inconsistent",
      "text_table_mismatch"}),
    ("references", "参考文献", "引用与文献对应、题录、DOI、撤稿；模型逐条核对",
     {"citation_without_reference", "reference_never_cited", "duplicate_reference", "reference_doi_not_found",
      "reference_doi_mismatch", "cited_retracted_work", "reference_not_found", "author_year_citation_unmatched",
      "citation_year_mismatch"} | REFERENCE_TYPES),
    ("baselines", "对比方法", "对比表里的基线数值、加粗、提升幅度；被引原文核对", set(BASELINE_TYPES)),
    ("text", "文字痕迹", "扭曲短语、AI 对话工具痕迹", {"tortured_phrases", "ai_tool_artifact_in_text"}),
    ("numbering", "图表编号与交叉引用", "排版类问题，不作为诚信信号", set(NUMBERING_TYPES)),
    ("images", "图像", "模型看图判读：重复使用、拼接、AI 生成标记", set()),
]
GROUP_OF_TYPE = {t: key for key, _name, _scope, types in CHECK_GROUPS for t in types}

# stat 里常见字段的中文名；没有中文名的字段不显示（除非一个都没有，才退回原名）
STAT_LABELS = {
    "reported": "报告值", "recomputed": "重算值", "recomputedRange": "重算范围", "recomputedT": "重算 t",
    "recomputedP": "重算 p", "statistic": "统计量", "test": "检验", "pValue": "p", "pBounds": "p 范围",
    "chi2": "χ²", "F": "F", "df": "自由度", "df1": "自由度 1", "df2": "自由度 2", "dof": "自由度", "dfError": "误差自由度",
    "n": "例数", "significanceFlip": "显著性反转", "decisionError": "显著性结论改变", "oneTailedConsistent": "按单侧可成立",
    "count": "处数", "mismatched": "对不上的处数", "occurrences": "出现次数", "cells": "单元格", "cell": "单元格",
    "label": "行", "labels": "行标签", "row": "行", "column": "列", "columns": "列", "table": "表", "method": "方法",
    "kind": "类别", "file": "文件", "doi": "DOI", "dominantShare": "最常见数字占比", "dominantDigit": "最常见数字",
    "missing": "缺少", "missingNumbers": "缺少的编号", "captions": "题注", "duplicates": "重复", "citations": "引用",
    "referenceCount": "文献条数", "issues": "问题", "examples": "示例", "keys": "标签", "values": "数值", "value": "数值",
    "claimed": "文中声称", "sentence": "句子", "sentences": "句子", "year": "年份", "paperYear": "本文年份",
    "sourceYear": "原文年份", "title": "标题", "status": "状态", "commonDifference": "公差", "length": "长度",
    "sameEntity": "同一对象", "distinctPrecisions": "小数位种类", "dominantDecimals": "主要小数位",
    "asymmetry": "不对称度", "effectSize": "效应量", "impliedValue": "推算值", "impliedRange": "推算范围",
    "binomialP": "二项检验 p", "groups": "组数", "phrases": "短语", "sd": "标准差", "problem": "问题",
    "observed": "观测值", "unit": "单位", "total": "合计", "sum": "各项之和", "each": "每组", "mean": "均值",
    "denominators": "可能的分母", "impliedN": "推算例数", "entries": "条目", "undefinedKeys": "未定义标签",
    "crossrefTitle": "Crossref 标题", "notice": "撤稿声明", "phrase": "短语", "suggestion": "常见说法",
    "B": "B", "SE": "SE", "variable": "变量", "url": "链接", "pages": "页码", "entry": "条目", "venue": "期刊",
    "venueBrand": "出版社", "expectedPrefixes": "应有 DOI 前缀", "arxivId": "arXiv 编号", "arxivYear": "arXiv 提交年份",
    "reportedN": "表里的 n", "source": "原始数据位置", "dropped": "去掉的值", "sameAs": "和谁相同", "basis": "对应依据", "allTests": "各种检验", "comparedCells": "对应上的个数",
    "compared": "核对的个数", "flips": "结论相反", "entryYear": "条目年份", "citation": "引用", "number": "编号", "today": "今天", "similarity": "相似度",
}
STAT_ITEM_KEYS = ("label", "cell", "reported", "recomputed", "total", "each", "sum", "column", "number", "citation", "sentence", "problem", "row")


def _fmt_stat_value(value, width=48):
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return f"{value:.4g}"
    if isinstance(value, (int, str)):
        text = str(value)
        return text if len(text) <= width else text[: width - 1] + "…"
    if isinstance(value, (list, tuple)) and all(isinstance(v, (int, float, str, bool)) for v in value):
        shown = "、".join(_fmt_stat_value(v, 20) for v in list(value)[:4])
        return shown + (f" 等 {len(value)} 个" if len(value) > 4 else "")
    return ""


def stat_pairs(stat, limit=4):
    """finding.stat -> 2–4 个 (中文名, 值)；列表型字段写处数并举第一处。"""
    if not isinstance(stat, dict):
        return []
    if stat.get("problem") in raw_match.PROBLEM_NAMES and stat.get("cells"):  # several cells with one cause: show two of them
        return ([("论文 / 重算", _fmt_stat_value(c, 64)) for c in stat["cells"][:2]] + [("处数", str(stat.get("count", len(stat["cells"]))))]
                + ([("原始数据位置", _fmt_stat_value(stat["source"]))] if stat.get("source") else []))[:limit]
    if stat.get("problem") in raw_match.PROBLEM_NAMES:  # an internal code: say it in words, and the numbers first
        stat = {**{k: stat[k] for k in ("reported", "recomputed", "n", "reportedN", "source") if k in stat}, **stat,
                "problem": raw_match.PROBLEM_NAMES[stat["problem"]]}
    pairs, raw = [], []
    for key, value in stat.items():
        label = STAT_LABELS.get(key)
        if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            first = value[0]
            keys = [k for k in STAT_ITEM_KEYS if k in first and _fmt_stat_value(first[k], 30) != ""][:3]
            if len(value) == 1:  # one item: its fields are the pairs
                pairs.extend((STAT_LABELS.get(k, k), _fmt_stat_value(first[k], 40)) for k in keys)
                continue
            bits = [f"{STAT_LABELS.get(k, k)} {_fmt_stat_value(first[k], 30)}" for k in keys]
            text = f"{len(value)} 处" + ("；第一处：" + " · ".join(bits) if bits else "")
            (pairs if label else raw).append((label or key, text))
            continue
        shown = _fmt_stat_value(value)
        if shown == "":
            continue
        (pairs if label else raw).append((label or key, shown))
    return (pairs or raw)[:limit]


def short_location(location, source=""):
    text = str(location or "")
    if "#" in text:
        head, tail = text.split("#", 1)
        if not source or os.path.basename(head) == os.path.basename(str(source)) or head.endswith((".docx", ".tex")):
            return tail.replace("; " + head + "#", "; ")
    return text


def page_label(finding, data):
    """PDF：信号在第几页，表格再带上论文里的表号（没读成的表不计数，"表 3" 未必是论文的 Table 3）。"""
    info = (data.get("convertedFrom") or {}).get("pdf")
    if not info or not finding.get("page"):
        return ""
    m = re.match(r"\s*表\s*(\d+)", str(finding.get("location") or "").split("#", 1)[-1])
    tables = info.get("tables") or []
    label = tables[int(m.group(1)) - 1].get("label", "") if m and 0 < int(m.group(1)) <= len(tables) else ""
    return f"（PDF 第 {finding['page']} 页{('，原文 ' + label) if label else ''}）"


def _group_status(key, data, verdicts, findings):
    """(状态, 各风险计数, 备注)：状态是 found / none / unchecked。"""
    counts = Counter(fd.get("severity") for fd in findings if GROUP_OF_TYPE.get(fd.get("type")) == key)
    extra = {"references": "referenceVerdicts", "baselines": "baselineVerdicts", "images": "imageVerdicts"}.get(key)
    for item in (verdicts.get(extra) or []) if extra else []:
        if item.get("severity") in ("high", "medium", "low"):
            counts[item["severity"]] += 1
    has_data = bool(data)
    if key == "references":
        checked = has_data and bool((data.get("references") or {}).get("entryCount") or (data.get("stats") or {}).get("referenceCount")
                                    or counts or verdicts.get("referenceVerdicts"))
        note = "" if checked else "文中没有识别出参考文献"
    elif key == "baselines":
        dossier = data.get("baselines") or {}
        checked = bool(dossier.get("tables") or dossier.get("links") or verdicts.get("baselineVerdicts") or counts)
        note = "" if checked else "没有识别出对比表"
        if checked and not verdicts.get("baselineVerdicts"):
            note = "模型未对照被引原文核对"
    elif key == "images":
        checked = bool(verdicts.get("imageVerdicts"))
        note = "" if checked else "未做图像判读"
    else:
        checked, note = has_data, ("" if has_data else "没有 findings.json")
    total = sum(counts[s] for s in ("high", "medium", "low", "info"))
    status = "unchecked" if not checked else ("found" if total else "none")
    return status, {s: counts.get(s, 0) for s in ("high", "medium", "low", "info")}, note


def resolved_severity(items):
    counts = Counter(item.get("severity") for item in items)
    return " · ".join(f"{SEV_LABEL[s]} {counts[s]}" for s in ("high", "medium", "low", "info") if counts[s])


def recheck_view(data):
    """报告"和上次相比"一节；没有 --previous 时是 None。"""
    info = data.get("recheck")
    if not info:
        return None

    def row(item):
        return {"id": item.get("id", ""), "typeLabel": type_label(item.get("type", "")), "location": item.get("location", ""),
                "severity": item.get("severity") if item.get("severity") in SEV_COLORS else "info",
                "explanation": item.get("explanation", ""), "verdict": item.get("verdict", ""), "comment": item.get("comment", ""),
                "reason": item.get("reason", "")}

    resolved = sorted((row(item) for item in info.get("resolved") or []), key=lambda r: (SEV_ORDER.get(r["severity"], 9), r["id"]))
    return {"summary": recheck.summary_text(info), "resolved": resolved, "resolvedSeverity": resolved_severity(resolved),
            "notRechecked": [row(item) for item in info.get("notRechecked") or []],
            "previous": info.get("previousSource") or "", "previousDate": str(info.get("previousGeneratedAt") or "")[:10],
            "notes": [recheck.NOTE] + list(info.get("notes") or [])}


CHANGE_TAGS = {"new": "新出现", "changed": "数字变了", "same": "仍在"}


def report_view(data, verdicts):
    verdicts = recheck.with_carried(data, verdicts)
    findings = list(data.get("findings", []))
    vmap = {v.get("id"): v for v in verdicts.get("verdicts", []) if isinstance(v, dict)}
    source = str(data.get("source") or "")
    rows = []
    for fd in findings:
        v = vmap.get(fd.get("id"), {})
        verdict = str(v.get("verdict") or "").strip()
        rows.append({
            "id": fd.get("id", ""), "type": fd.get("type", ""), "typeLabel": type_label(fd.get("type", "")),
            "severity": fd.get("severity", "info") if fd.get("severity") in SEV_COLORS else "info",
            "location": short_location(fd.get("location", ""), source) + page_label(fd, data), "explanation": fd.get("explanation", ""),
            "pairs": stat_pairs(fd.get("stat")), "verdict": verdict, "comment": str(v.get("comment") or ""),
            "carried": bool(v.get("carried")), "change": change_tag(fd), "before": change_before(fd),
            "group": GROUP_OF_TYPE.get(fd.get("type"), "stats"),
        })
    rows.sort(key=lambda r: (SEV_ORDER.get(r["severity"], 9), VERDICT_ORDER.get(r["verdict"], 2), r["id"]))
    numbering = [r for r in rows if r["group"] == "numbering"]
    main = [r for r in rows if r["group"] != "numbering"]
    judged_ids = [r for r in rows if r["verdict"]]
    tally = Counter(r["verdict"] if r["verdict"] in FINDING_VERDICTS else "其他" for r in judged_ids)
    groups = []
    for key, name, scope, _types in CHECK_GROUPS:
        status, counts, note = _group_status(key, data, verdicts, findings)
        groups.append({"key": key, "name": name, "scope": scope, "status": status, "counts": counts, "note": note})
    sev_counts = data.get("severityCounts") or {}
    return {
        "document": (data.get("convertedFrom") or {}).get("name") or (os.path.basename(source) if source else "—"),
        "converter": "" if (data.get("convertedFrom") or {}).get("pdf") else (data.get("convertedFrom") or {}).get("converter") or "",
        "gaps": pdf_gaps(data.get("convertedFrom")),
        "recheck": recheck_view(data),
        "rawMatch": raw_match.report_tables(data.get("rawMatch")),
        "rawMatchSummary": raw_match.summary_text(data.get("rawMatch")) if data.get("rawMatch") else "",
        "rawMatchFiles": "、".join((data.get("rawMatch") or {}).get("files") or []),
        "carried": sum(1 for r in rows if r["carried"]),
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "counts": {s: int(sev_counts.get(s, 0) or 0) for s in ("high", "medium", "low")},
        "judged": bool(judged_ids),
        "tally": {k: tally.get(k, 0) for k in FINDING_VERDICTS},
        "unjudged": sum(1 for r in rows if not r["verdict"]),
        "overall": str(verdicts.get("overallAssessment") or "").strip(),
        "groups": groups,
        "signals": [r for r in main if r["verdict"] != "可解释"],
        "explained": [r for r in main if r["verdict"] == "可解释"],
        "numbering": numbering,
        "baselineSummary": baseline_summary(data),
        "baselines": list(verdicts.get("baselineVerdicts") or []),
        "referenceSummary": reference_summary(data, verdicts),
        "references": list(verdicts.get("referenceVerdicts") or []),
        "images": list(verdicts.get("imageVerdicts") or []),
        "hasFindings": bool(data),
    }


def change_tag(finding):
    return CHANGE_TAGS.get((finding.get("previous") or {}).get("status"), "")


def change_before(finding):
    """数字变了的信号：上次的关键数字和判读。"""
    old = finding.get("previous") or {}
    if old.get("status") != "changed":
        return ""
    now = dict(stat_pairs(finding.get("stat"), limit=50))
    pairs = [(k, v) for k, v in stat_pairs(old.get("stat"), limit=50) if now.get(k) != v][:3]
    bits = [" · ".join(f"{k} {v}" for k, v in pairs)] if pairs else []
    if old.get("verdict"):
        bits.append(f"判读 {old['verdict']}")
    return "上次：" + "；".join(bits) if bits else ""


def verdict_line(view):
    """结论区第二行：判读进度。没判读时明说"以下只是脚本信号"。"""
    if not view["judged"]:
        return "模型尚未判读，以下只是脚本筛出的信号，不是结论。"
    t = view["tally"]
    text = f"判读后：确认问题 {t['确认问题']} · 需复核 {t['需复核']} · 可解释 {t['可解释']}"
    text += f"（其中 {view['carried']} 条沿用上次）" if view.get("carried") else ""
    return text + (f" · 未判读 {view['unjudged']}" if view["unjudged"] else "")


def group_result_text(group):
    if group["status"] == "unchecked":
        return "未检查" + (f"（{group['note']}）" if group["note"] else "")
    if group["status"] == "none":
        return "未发现" + (f"（{group['note']}）" if group["note"] else "")
    c = group["counts"]
    parts = [f"{SEV_LABEL[s]} {c[s]}" for s in ("high", "medium", "low", "info") if c[s]]
    return " · ".join(parts) + (f"（{group['note']}）" if group["note"] else "")


HTML_STYLE = """
:root{--ink:#1F2933;--muted:#6B7280;--line:#E3E7ED;--soft:#F6F7F9;--accent:#24406B;
 --high:#C92A2A;--high-t:#FFF0F0;--medium:#D9730D;--medium-t:#FFF4E6;--low:#2F9E44;--low-t:#EBF7EE;--info:#6B7280;--info-t:#F1F3F5}
*{box-sizing:border-box}
html{background:#ECEFF3}
body{margin:0;color:var(--ink);font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC","Segoe UI",Arial,sans-serif;font-size:14px;line-height:1.7}
.page{max-width:960px;margin:28px auto;background:#fff;padding:36px 52px 32px;box-shadow:0 1px 2px rgba(15,23,42,.06),0 10px 30px rgba(15,23,42,.06)}
.eyebrow{font-size:12px;color:var(--muted);letter-spacing:.04em}
h1{font-size:23px;line-height:1.4;margin:6px 0 8px;font-weight:650;padding-bottom:12px;border-bottom:2px solid var(--accent);overflow-wrap:anywhere}
.meta{color:var(--muted);font-size:12.5px;display:flex;flex-wrap:wrap;gap:2px 18px}
.meta b{color:var(--ink);font-weight:500}
.hero{display:grid;grid-template-columns:250px 1fr;margin-top:22px;border:1px solid var(--line);border-radius:6px}
.hero .counts{padding:16px 20px;background:var(--soft);border-right:1px solid var(--line);border-radius:6px 0 0 6px}
.hero .counts .label{font-size:12.5px;color:var(--muted)}
.hero .nums{display:flex;gap:18px;margin-top:6px}
.hero .nums div{text-align:left}
.hero .nums b{display:block;font-size:34px;line-height:1.1;font-weight:700;font-variant-numeric:tabular-nums}
.hero .nums span{font-size:12px;color:var(--muted)}
.hero .side{padding:16px 22px}
.verdict-line{font-weight:600;margin:0 0 8px}
.verdict-line.pending{color:#8A4B00}
.overall{margin:0;white-space:pre-wrap}
.overall.empty{color:var(--muted)}
.block{margin-top:28px}
h2{font-size:16px;font-weight:650;margin:0 0 10px;padding-bottom:7px;border-bottom:1px solid var(--line)}
h2 small{font-size:12px;font-weight:400;color:var(--muted);margin-left:8px}
table{width:100%;border-collapse:collapse;table-layout:fixed}
th{text-align:left;font-size:12px;font-weight:500;color:var(--muted);padding:6px 10px;border-bottom:1px solid var(--line);background:var(--soft)}
td{padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}
tr{break-inside:avoid;page-break-inside:avoid}
.tag{display:inline-block;font-size:12px;line-height:1.5;padding:1px 8px;border-radius:3px;font-weight:600;white-space:nowrap}
.tag.high{color:var(--high);background:var(--high-t)}.tag.medium{color:var(--medium);background:var(--medium-t)}
.tag.low{color:var(--low);background:var(--low-t)}.tag.info{color:var(--info);background:var(--info-t)}
.groups td.result{font-weight:600}
.groups td.result.none{color:var(--muted);font-weight:400}
.groups td.result.unchecked{color:#9CA3AF;font-weight:400;font-style:italic}
.groups .scope{color:var(--muted);font-size:12.5px}
table.signals td{padding:11px 12px}
table.signals td.what{border-left:3px solid var(--line)}
table.signals tr.high td.what{border-left-color:var(--high)}table.signals tr.medium td.what{border-left-color:var(--medium)}
table.signals tr.low td.what{border-left-color:var(--low)}table.signals tr.info td.what{border-left-color:#ADB5BD}
.tname{font-weight:600;margin-top:4px}
.loc{font-size:12.5px;color:#4B5563}
.fid{font-size:11.5px;color:#9CA3AF}
.kv{margin-top:6px}
.kv span{display:inline-block;font-size:12px;background:#F1F3F5;border-radius:3px;padding:0 6px;margin:2px 4px 0 0;color:#374151}
.kv span i{font-style:normal;color:var(--muted);margin-right:4px}
.verdict{font-weight:650}
.change{display:inline-block;font-size:11.5px;line-height:1.5;padding:0 7px;margin-left:5px;border:1px solid var(--line);border-radius:3px;color:var(--muted);white-space:nowrap}
.change.on{color:var(--accent);border-color:var(--accent)}
.recheck-line{font-weight:600;margin:0 0 6px}
h3{font-size:13.5px;font-weight:600;margin:18px 0 6px}
table.raw td{padding:6px 10px;font-variant-numeric:tabular-nums}
table.raw td.differ{background:var(--high-t)}
table.raw .calc{font-size:12px;color:var(--muted)}
table.raw .calc.differ{color:var(--high);font-weight:600}
table.raw .calc.match b{color:var(--low);font-weight:600}
.comment{font-size:13px;color:#374151;margin-top:3px}
.minor{color:var(--muted);font-size:12px}
.lead{margin:0 0 10px;color:#374151}
.closing{margin-top:32px;padding-top:12px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
.closing p{margin:3px 0}
a{color:var(--accent)}
@media (max-width:760px){.page{margin:0;padding:22px 18px;box-shadow:none}.hero{grid-template-columns:1fr}.hero .counts{border-right:0;border-bottom:1px solid var(--line)}}
@page{size:A4;margin:14mm}
@media print{html{background:#fff}.page{margin:0;padding:0;max-width:none;box-shadow:none}h2{break-after:avoid}
 .tag,.kv span,th,.hero .counts{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""


def _h(s):
    return _html_escape(s).replace('"', "&quot;")


def _html_table(head, rows, cls=""):
    th = "".join(('<th style="width:%s">' % w if w else "<th>") + _h(t) + "</th>" for t, w in head)
    return f"<table class=\"{cls}\"><thead><tr>{th}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def _html_signal_row(r):
    pairs = "".join(f"<span><i>{_h(k)}</i>{_h(v)}</span>" for k, v in r["pairs"])
    verdict = (r["verdict"] or "未判读") + ("（沿用上次）" if r["carried"] else "")
    color = VERDICT_COLORS.get(r["verdict"], VERDICT_COLORS[""])
    change = f"<span class=\"change{'' if r['change'] == '仍在' else ' on'}\">{r['change']}</span>" if r["change"] else ""
    return (f"<tr class=\"{r['severity']}\" id=\"{_h(r['id'])}\">"
            f"<td class=\"what\"><span class=\"tag {r['severity']}\">{SEV_TAG[r['severity']]}</span>{change}"
            f"<div class=\"tname\">{_h(r['typeLabel'])}</div><div class=\"loc\">{_h(r['location'])}</div>"
            f"<div class=\"fid\">{_h(r['id'])} · {_h(r['type'])}</div></td>"
            f"<td>{_h(r['explanation'])}" + (f"<div class=\"kv\">{pairs}</div>" if pairs else "")
            + (f"<div class=\"minor\">{_h(r['before'])}</div>" if r["before"] else "") + "</td>"
            f"<td><div class=\"verdict\" style=\"color:{color}\">{_h(verdict)}</div>"
            + (f"<div class=\"comment\">{_h(r['comment'])}</div>" if r["comment"] else "") + "</td></tr>")


def _sev_cell(item):
    sev = item.get("severity") if item.get("severity") in SEV_COLORS else ""
    return f"<span class=\"tag {sev}\">{SEV_TAG[sev]}</span>" if sev else ""


def _html_raw_table(t):
    """One table of the paper: what is printed, and below it what the raw data give."""
    def cell(c):
        if not c:
            return "<td></td>"
        status = c.get("status", "missing")
        if status == "missing":
            return f"<td>{_h(c['paper'])}<div class=\"calc\">没找到对应的列</div></td>"
        note = f"（{c['note']}）" if c.get("note") and status != "match" else ""
        title = f"{c.get('source', '')}，n = {c.get('n', '')}，{c.get('basis', '')}" + (f"，{c['note']}" if c.get("note") else "")
        text = "<b>✓</b> 算出来相同" if status == "match" else f"{raw_match.STATUS_MARK[status]} 算出来 {_h(c['raw'])}{_h(note)}"
        return f"<td class=\"{status}\" title=\"{_h(title)}\">{_h(c['paper'])}<div class=\"calc {status}\">{text}</div></td>"

    def p_cell(p):
        if not p:
            return "<td></td>"
        text = f"<b>✓</b> {_h(p['test'])}" if p["status"] == "match" else f"✗ 算出来 {_h(p['raw'])}（{_h(p['test'])}）"
        return f"<td class=\"{p['status']}\">{_h(p['paper'])}<div class=\"calc {p['status']}\">{text}</div></td>"

    share = f"{round(74 / max(1, len(t['heads']) + t['hasP']))}%"
    head = [("", "26%")] + [(h, share) for h in t["heads"]] + ([("P", share)] if t["hasP"] else [])
    rows = [f"<tr><td>{_h(r['label'])}</td>{''.join(cell(c) for c in r['cells'])}{p_cell(r['p']) if t['hasP'] else ''}</tr>" for r in t["rows"]]
    more = "；".join(x for x in (f"还有 {t['more']} 行没有列出" if t["more"] else "", f"另有 {t['hidden']} 行在原始数据里没找到对应的列" if t["hidden"] else "") if x)
    return f"<h3>{_h(t['title'])}</h3>" + _html_table(head, rows, "raw") + (f"<p class=\"minor\">{more}</p>" if more else "")


def generate_html_report(data, verdicts, out_html, template_path=None):
    view = report_view(data, verdicts)
    c = view["counts"]
    nums = "".join(f"<div><b style=\"color:{SEV_COLORS[s][0] if c[s] else REPORT_MUTED}\">{c[s]}</b><span>{SEV_TAG[s]}</span></div>"
                   for s in ("high", "medium", "low"))
    overall = view["overall"]
    group_rows = [
        f"<tr><td>{_h(g['name'])}<div class=\"scope\">{_h(g['scope'])}</div></td>"
        f"<td class=\"result {g['status']}\">{_h(group_result_text(g))}</td></tr>" for g in view["groups"]]
    sections = []
    sections.append("<section class=\"block\"><h2>各项检查概览<small>“未发现”是查过没有信号，“未检查”是这次没有查</small></h2>"
                    + _html_table([("检查项", "62%"), ("结果", "")], group_rows, "groups")
                    + (f"<p class=\"recheck-line\">PDF 里没有检查到的内容，请对照原文看：</p>" + "".join(f"<p class=\"minor\">{_h(line)}</p>" for line in view["gaps"])
                       if view["gaps"] else "") + "</section>")
    again = view["recheck"]
    if again:
        body = [f"<p class=\"recheck-line\">{_h(again['summary'])}</p>"] + [f"<p class=\"minor\">{_h(note)}</p>" for note in again["notes"]]
        if again["resolved"]:
            rows = [f"<tr><td><span class=\"tag {r['severity']}\">{SEV_TAG[r['severity']]}</span><div class=\"tname\">{_h(r['typeLabel'])}</div>"
                    f"<div class=\"loc\">{_h(r['location'])}</div></td><td>{_h(r['explanation'])}</td>"
                    f"<td>{_h(r['verdict'] or '未判读')}" + (f"<div class=\"comment\">{_h(r['comment'])}</div>" if r["comment"] else "") + "</td></tr>"
                    for r in again["resolved"]]
            body.append(_html_table([("不再出现的信号", "30%"), ("上次的说明", "44%"), ("上次的判读", "")], rows))
        if again["notRechecked"]:
            rows = [f"<tr><td>{_h(r['typeLabel'])}<div class=\"minor\">{_h(r['location'])}</div></td><td>{_h(r['reason'])}</td><td>{_h(r['verdict'] or '未判读')}</td></tr>"
                    for r in again["notRechecked"]]
            body.append(_html_table([("本次没查，不算已解决", "38%"), ("原因", "36%"), ("上次的判读", "")], rows))
        when = f"上次：{again['previous']}" + (f"，{again['previousDate']}" if again["previousDate"] else "")
        sections.append(f"<section class=\"block\"><h2>和上次相比<small>{_h(when)}</small></h2>{''.join(body)}</section>")
    signal_head = [("信号", "30%"), ("说明与数字", "44%"), ("模型判读", "")]
    sections.append("<section class=\"block\"><h2>数据异常 + 模型判读<small>先按风险、再按判读排序</small></h2>"
                    + (_html_table(signal_head, [_html_signal_row(r) for r in view["signals"]], "signals") if view["signals"]
                       else "<p class=\"lead\">未检出需要复核的信号。</p>") + "</section>")
    if view["rawMatchSummary"]:
        sections.append(f"<section class=\"block\"><h2>和原始数据核对<small>{_h(view['rawMatchFiles'])}</small></h2>"
                        f"<p class=\"recheck-line\">{_h(view['rawMatchSummary'])}</p>"
                        "<p class=\"minor\">哪一行对应原始数据的哪一列是脚本推断的，鼠标停在数字上可以看到出处。没找到对应的列不等于有问题。</p>"
                        + "".join(_html_raw_table(t) for t in view["rawMatch"]) + "</section>")
    if view["explained"]:
        rows = [f"<tr><td class=\"fid\">{_h(r['id'])}</td><td>{_h(r['typeLabel'])}<div class=\"minor\">{_h(r['location'])}</div></td>"
                f"<td>{_h(r['comment'])}{'<div class=minor>沿用上次判读</div>' if r['carried'] else ''}</td></tr>" for r in view["explained"]]
        sections.append(f"<section class=\"block\"><h2>已判读为可解释（{len(rows)} 条）<small>可解释不等于没有问题，只是这次不需要改</small></h2>"
                        + _html_table([("ID", "12%"), ("类型 / 位置", "38%"), ("判读说明", "")], rows) + "</section>")
    baseline_rows = []
    for bv in view["baselines"]:
        source = bv.get("source") or ""
        link = f"<div class=\"minor\"><a href=\"{_h(source)}\">{_h(source)}</a></div>" if source.startswith("http") else (
            f"<div class=\"minor\">{_h(source)}</div>" if source else "")
        baseline_rows.append(
            f"<tr><td>{_h(bv.get('table', ''))}</td><td>{_h(bv.get('method', ''))}<div class=\"minor\">{_h(bv.get('ref', ''))}</div></td>"
            f"<td>{_h(bv.get('column', ''))}</td><td>{_h(bv.get('reportedHere', ''))}</td><td>{_h(bv.get('reportedInSource', ''))}</td>"
            f"<td><div class=\"verdict\">{_h(bv.get('verdict', ''))}</div>{_sev_cell(bv)}</td><td>{_h(bv.get('comment', ''))}{link}</td></tr>")
    sections.append("<section class=\"block\"><h2>对比方法核查（模型对照被引原文判读）</h2>"
                    f"<p class=\"lead\">{_h(view['baselineSummary'] or '本次未做对比方法核查。')}</p>"
                    + (_html_table([("表", "9%"), ("方法 / 引用", "15%"), ("指标列", "11%"), ("本文所报", "10%"), ("原文", "13%"),
                                    ("判读", "13%"), ("说明", "")], baseline_rows) if baseline_rows
                       else "<p class=\"minor\">未核对对比方法，或模型未写入 baselineVerdicts。</p>") + "</section>")
    reference_rows = [
        f"<tr><td>{_h(rv.get('ref', ''))}</td><td><div class=\"verdict\">{_h(rv.get('verdict', ''))}</div>{_sev_cell(rv)}</td>"
        f"<td class=\"minor\">{_h(rv.get('source', ''))}</td><td>{_h(rv.get('comment', ''))}</td></tr>" for rv in view["references"]]
    sections.append("<section class=\"block\"><h2>参考文献核查（离线信号 + 模型逐条核对）</h2>"
                    f"<p class=\"lead\">{_h(view['referenceSummary'] or '本次未做参考文献核查。')}</p>"
                    + (_html_table([("条目", "30%"), ("判读", "18%"), ("来源", "22%"), ("说明", "")], reference_rows) if reference_rows
                       else "<p class=\"minor\">模型未写入 referenceVerdicts（未逐条核对参考文献）。</p>") + "</section>")
    if view["numbering"]:
        sections.append(f"<section class=\"block\"><h2>图表编号与交叉引用<small>排版类问题，不作为诚信信号</small></h2>"
                        + _html_table(signal_head, [_html_signal_row(r) for r in view["numbering"]], "signals") + "</section>")
    image_rows = [
        f"<tr><td>{_h(iv.get('file', ''))}</td><td>{_sev_cell(iv)}</td><td>{_h(iv.get('issue', ''))}</td><td>{_h(iv.get('comment', ''))}</td></tr>"
        for iv in view["images"]]
    sections.append("<section class=\"block\"><h2>图像取证（模型视觉判读）</h2>"
                    + (_html_table([("图片", "24%"), ("风险", "12%"), ("问题", "24%"), ("说明", "")], image_rows) if image_rows
                       else "<p class=\"minor\">未发现图像问题或未进行图像判读。</p>") + "</section>")
    converted = f"<span>原稿 <b>用 {_h(view['converter'])} 转成 .docx 检测</b></span>" if view["converter"] else ""
    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>geng-skills 论文诚信自检报告 · {_h(view['document'])}</title>
<style>{HTML_STYLE}</style></head><body><main class="page">
<div class="eyebrow">geng-skills · 论文诚信自检报告</div>
<h1>{_h(view['document'])}</h1>
<div class="meta"><span>生成时间 <b>{_h(view['generated'])}</b></span><span>检测类型 <b>{_h(REPORT_SCOPE)}</b></span>{converted}</div>
<section class="hero">
<div class="counts"><div class="label">脚本筛出的信号</div><div class="nums">{nums}</div></div>
<div class="side"><p class="verdict-line{'' if view['judged'] else ' pending'}">{_h(verdict_line(view))}</p>
<p class="overall{'' if overall else ' empty'}"><b>整体结论：</b>{_h(overall or '（模型尚未写整体结论）')}</p></div>
</section>
{''.join(sections)}
<footer class="closing"><p>{_h(DISCLAIMER)}</p><p>geng-skills · 灵感来自"耿同学"的学术打假 · 开源工具</p></footer>
</main></body></html>
"""
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(html)
    return out_html


def generate_pdf_report(data, verdicts, out_pdf):
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import CondPageBreak, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        from reportlab.platypus.doctemplate import LayoutError
        from reportlab.platypus.flowables import HRFlowable
    except ImportError:
        return None

    font_name = register_cjk_font(pdfmetrics, TTFont)
    number_font = "Helvetica-Bold"
    view = report_view(data, verdicts)
    page_w, _page_h = A4
    doc = SimpleDocTemplate(out_pdf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=15 * mm, bottomMargin=18 * mm,
                            title="geng-skills · 论文诚信自检报告", author="geng-skills")
    width = doc.width - 12  # the frame keeps 6 pt padding on each side
    color = colors.HexColor
    ink, muted, line, soft, accent = color(REPORT_INK), color(REPORT_MUTED), color(REPORT_LINE), color(REPORT_SOFT), color(REPORT_ACCENT)
    base = ParagraphStyle("gbase", fontName=font_name, fontSize=8.8, leading=13.2, textColor=ink, alignment=TA_LEFT, wordWrap="CJK")
    eyebrow = ParagraphStyle("geyebrow", parent=base, fontSize=7.8, leading=10, textColor=muted)
    title = ParagraphStyle("gtitle", parent=base, fontSize=16, leading=21)
    meta = ParagraphStyle("gmeta", parent=base, fontSize=7.8, leading=11.2, textColor=muted)
    h2s = ParagraphStyle("gh2", parent=base, fontSize=11.5, leading=15)
    cell = ParagraphStyle("gcell", parent=base, fontSize=8.1, leading=11.8)
    small = ParagraphStyle("gsmall", parent=base, fontSize=7.3, leading=10.4, textColor=muted)
    th = ParagraphStyle("gth", parent=base, fontSize=7.4, leading=9.6, textColor=muted)
    lead = ParagraphStyle("glead", parent=cell, textColor=color("#374151"))

    def esc(s):
        return _html_escape(s).replace("\n", "<br/>")

    def p(text, style=cell):
        return Paragraph(esc(text), style)

    def tag(sev):
        ink_hex, tint = SEV_COLORS[sev]
        t = Table([[Paragraph(f'<font color="{ink_hex}">{SEV_TAG[sev]}</font>', ParagraphStyle("gtag", parent=cell, fontSize=7.4, leading=9.6, alignment=1))]],
                  colWidths=[13 * mm], hAlign="LEFT")
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), color(tint)), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("ROUNDEDCORNERS", [2, 2, 2, 2])]))
        return t

    def h2(text, note="", need=32 * mm):
        extra = f'<font size="7.4" color="{REPORT_MUTED}">&nbsp;&nbsp;{esc(note)}</font>' if note else ""
        return [CondPageBreak(need), Spacer(1, 6 * mm), Paragraph(esc(text) + extra, h2s),
                HRFlowable(width="100%", thickness=0.6, color=line, spaceBefore=3, spaceAfter=5)]

    split_rows = [0]  # keep table rows whole; fall back to splitting a row only if one is taller than a page

    def grid(head, rows, fractions, edges=None):
        table = LongTable([[p(h, th) for h in head]] + rows, colWidths=[width * f for f in fractions], repeatRows=1, hAlign="LEFT",
                          splitInRow=split_rows[0])
        cmds = [("BACKGROUND", (0, 0), (-1, 0), soft), ("LINEBELOW", (0, 0), (-1, -1), 0.5, line), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]
        for index, edge in enumerate(edges or [], start=1):
            if edge:
                cmds.append(("LINEBEFORE", (0, index), (0, index), 2.4, color(edge)))
        table.setStyle(TableStyle(cmds))
        return table

    def signal_rows(rows):
        out, edges = [], []
        for r in rows:
            badge = [p(r["change"], ParagraphStyle("gchg", parent=small, textColor=muted if r["change"] == "仍在" else accent))] if r["change"] else []
            what = [tag(r["severity"]), Spacer(1, 2.5), *badge, p(r["typeLabel"]), p(r["location"], ParagraphStyle("gloc", parent=small, textColor=color("#4B5563"))),
                    p(f"{r['id']} · {r['type']}", ParagraphStyle("gid", parent=small, fontSize=6.6, textColor=color("#9CA3AF")))]
            body = [p(r["explanation"])]
            if r["pairs"]:
                body += [Spacer(1, 2), Paragraph("&nbsp;&nbsp;·&nbsp;&nbsp;".join(f'<font color="{REPORT_MUTED}">{esc(k)}</font> {esc(v)}' for k, v in r["pairs"]), small)]
            if r["before"]:
                body.append(p(r["before"], small))
            vcolor = VERDICT_COLORS.get(r["verdict"], VERDICT_COLORS[""])
            judge = [Paragraph(f'<font color="{vcolor}">{esc((r["verdict"] or "未判读") + ("（沿用上次）" if r["carried"] else ""))}</font>', ParagraphStyle("gv", parent=cell, fontSize=8.6))]
            if r["comment"]:
                judge.append(p(r["comment"], ParagraphStyle("gcm", parent=cell, textColor=color("#374151"))))
            out.append([what, body, judge])
            edges.append(SEV_COLORS[r["severity"]][0])
        return out, edges

    def raw_table(t):
        good, bad = SEV_COLORS["low"][0], SEV_COLORS["high"][0]

        def under(status, text):
            return Paragraph(f'<font color="{bad if status == "differ" else REPORT_MUTED}">{esc(text)}</font>', small)

        def cell_of(c):
            if not c:
                return p("")
            if c.get("status", "missing") == "missing":
                return [p(c["paper"]), under("missing", "没找到对应的列")]
            if c["status"] == "match":
                return [p(c["paper"]), Paragraph(f'<font color="{good}">算出来相同</font>', small)]
            note = f"（{c['note']}）" if c.get("note") else ""
            return [p(c["paper"]), under(c["status"], f"算出来 {c['raw']}{note}")]

        def p_of(item):
            if not item:
                return p("")
            if item["status"] == "match":
                return [p(item["paper"]), Paragraph(f'<font color="{good}">{esc(item["test"])}</font>', small)]
            return [p(item["paper"]), under("differ", f"算出来 {item['raw']}（{item['test']}）")]

        columns = len(t["heads"]) + (1 if t["hasP"] else 0)
        rows = [[p(r["label"])] + [cell_of(c) for c in r["cells"]] + ([p_of(r["p"])] if t["hasP"] else []) for r in t["rows"]]
        edges = [bad if any(c and c["status"] == "differ" for c in r["cells"]) or (r["p"] or {}).get("status") == "differ" else "" for r in t["rows"]]
        more = "；".join(x for x in (f"还有 {t['more']} 行没有列出" if t["more"] else "", f"另有 {t['hidden']} 行在原始数据里没找到对应的列" if t["hidden"] else "") if x)
        return [CondPageBreak(30 * mm), Spacer(1, 3 * mm), p(t["title"]), Spacer(1, 1.2 * mm),
                grid([""] + t["heads"] + (["P"] if t["hasP"] else []), rows, [0.26] + [0.74 / columns] * columns, edges)] + ([p(more, small)] if more else [])

    def make_story():
        story = [p("geng-skills · 论文诚信自检报告", eyebrow), Spacer(1, 1.5 * mm), p(view["document"], title),
                 HRFlowable(width="100%", thickness=1.3, color=accent, spaceBefore=3, spaceAfter=4),
                 Paragraph(f'生成时间 <font color="{REPORT_INK}">{esc(view["generated"])}</font>&nbsp;&nbsp;&nbsp;&nbsp;'
                           f'检测类型 <font color="{REPORT_INK}">{esc(REPORT_SCOPE)}</font>'
                           + (f'&nbsp;&nbsp;&nbsp;&nbsp;原稿 <font color="{REPORT_INK}">用 {esc(view["converter"])} 转成 .docx 检测</font>' if view["converter"] else ""), meta)]
        c = view["counts"]
        nums = Table([[Paragraph(f'<font name="{number_font}" size="22" color="{SEV_COLORS[s][0] if c[s] else REPORT_MUTED}">{c[s]}</font>',
                                 ParagraphStyle("gnum", parent=base, leading=25)) for s in ("high", "medium", "low")],
                      [p(SEV_TAG[s], small) for s in ("high", "medium", "low")]], colWidths=[17 * mm] * 3, hAlign="LEFT")
        nums.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                  ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        left = [p("脚本筛出的信号", small), Spacer(1, 2 * mm), nums]
        vline_color = REPORT_INK if view["judged"] else "#8A4B00"
        right = [Paragraph(f'<font color="{vline_color}">{esc(verdict_line(view))}</font>', ParagraphStyle("gvl", parent=cell, fontSize=9.2, leading=13)),
                 Spacer(1, 2 * mm),
                 Paragraph(f'<font color="{REPORT_MUTED}">整体结论：</font>' + esc(view["overall"] or "（模型尚未写整体结论）"), cell)]
        hero = Table([[left, right]], colWidths=[60 * mm, width - 60 * mm])
        hero.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, line), ("LINEAFTER", (0, 0), (0, 0), 0.6, line), ("BACKGROUND", (0, 0), (0, 0), soft),
                                  ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                                  ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
        story += [Spacer(1, 5 * mm), hero]

        story += h2("各项检查概览", "“未发现”是查过没有信号，“未检查”是这次没有查")
        group_rows = []
        for g in view["groups"]:
            result_color = {"found": REPORT_INK, "none": REPORT_MUTED, "unchecked": "#9CA3AF"}[g["status"]]
            group_rows.append([[p(g["name"]), p(g["scope"], small)],
                               Paragraph(f'<font color="{result_color}">{esc(group_result_text(g))}</font>', cell)])
        story.append(grid(["检查项", "结果"], group_rows, [0.62, 0.38]))
        if view["gaps"]:
            story += [Spacer(1, 2.5 * mm), p("PDF 里没有检查到的内容，请对照原文看：", cell)] + [p("· " + line_text, small) for line_text in view["gaps"]]

        again = view["recheck"]
        if again:
            story += h2("和上次相比", f"上次：{again['previous']}" + (f"，{again['previousDate']}" if again["previousDate"] else ""))
            story.append(p(again["summary"], ParagraphStyle("grl", parent=cell, fontSize=9.2, leading=13)))
            story += [p(note, small) for note in again["notes"]]
            if again["resolved"]:
                rows = [[[tag(r["severity"]), Spacer(1, 2.5), p(r["typeLabel"]), p(r["location"], small)], p(r["explanation"]),
                         [p(r["verdict"] or "未判读")] + ([p(r["comment"], small)] if r["comment"] else [])] for r in again["resolved"]]
                story += [Spacer(1, 2 * mm), grid(["不再出现的信号", "上次的说明", "上次的判读"], rows, [0.3, 0.44, 0.26])]
            if again["notRechecked"]:
                rows = [[[p(r["typeLabel"]), p(r["location"], small)], p(r["reason"]), p(r["verdict"] or "未判读")] for r in again["notRechecked"]]
                story += [Spacer(1, 2 * mm), grid(["本次没查，不算已解决", "原因", "上次的判读"], rows, [0.38, 0.36, 0.26])]

        story += h2("数据异常 + 模型判读", "先按风险、再按判读排序")
        if view["signals"]:
            rows, edges = signal_rows(view["signals"])
            story.append(grid(["信号", "说明与数字", "模型判读"], rows, [0.3, 0.44, 0.26], edges))
        else:
            story.append(p("未检出需要复核的信号。", lead))
        if view["rawMatchSummary"]:
            story += h2("和原始数据核对", view["rawMatchFiles"])
            story.append(p(view["rawMatchSummary"], ParagraphStyle("grm", parent=cell, fontSize=9.2, leading=13)))
            story.append(p("哪一行对应原始数据的哪一列是脚本推断的，出处见 findings.json 的 rawMatch。没找到对应的列不等于有问题。", small))
            for t in view["rawMatch"]:
                story += raw_table(t)
        if view["explained"]:
            story += h2(f"已判读为可解释（{len(view['explained'])} 条）", "可解释不等于没有问题，只是这次不需要改")
            story.append(grid(["ID", "类型 / 位置", "判读说明"],
                              [[p(r["id"], small), [p(r["typeLabel"]), p(r["location"], small)], [p(r["comment"])] + ([p("沿用上次判读", small)] if r["carried"] else [])] for r in view["explained"]],
                              [0.12, 0.38, 0.5]))

        story += h2("对比方法核查（模型对照被引原文判读）")
        story.append(p(view["baselineSummary"] or "本次未做对比方法核查。", lead))
        if view["baselines"]:
            rows, edges = [], []
            for bv in view["baselines"]:
                sev = bv.get("severity") if bv.get("severity") in SEV_COLORS else ""
                judge = [p(bv.get("verdict", ""))] + ([tag(sev)] if sev else [])
                note = [p(bv.get("comment", ""))] + ([p(bv.get("source", ""), small)] if bv.get("source") else [])
                rows.append([p(bv.get("table", "")), [p(bv.get("method", "")), p(bv.get("ref", ""), small)], p(bv.get("column", "")),
                             p(bv.get("reportedHere", "")), p(bv.get("reportedInSource", "")), judge, note])
                edges.append(SEV_COLORS[sev][0] if sev else "")
            story += [Spacer(1, 2 * mm), grid(["表", "方法 / 引用", "指标列", "本文所报", "原文", "判读", "说明"], rows,
                                              [0.09, 0.15, 0.11, 0.1, 0.13, 0.13, 0.29], edges)]
        else:
            story.append(p("未核对对比方法，或模型未写入 baselineVerdicts。", small))

        story += h2("参考文献核查（离线信号 + 模型逐条核对）")
        story.append(p(view["referenceSummary"] or "本次未做参考文献核查。", lead))
        if view["references"]:
            rows, edges = [], []
            for rv in view["references"]:
                sev = rv.get("severity") if rv.get("severity") in SEV_COLORS else ""
                rows.append([p(rv.get("ref", "")), [p(rv.get("verdict", ""))] + ([tag(sev)] if sev else []), p(rv.get("source", ""), small), p(rv.get("comment", ""))])
                edges.append(SEV_COLORS[sev][0] if sev else "")
            story += [Spacer(1, 2 * mm), grid(["条目", "判读", "来源", "说明"], rows, [0.3, 0.18, 0.22, 0.3], edges)]
        else:
            story.append(p("模型未写入 referenceVerdicts（未逐条核对参考文献）。", small))

        if view["numbering"]:
            story += h2("图表编号与交叉引用", "排版类问题，不作为诚信信号")
            rows, edges = signal_rows(view["numbering"])
            story.append(grid(["信号", "说明与数字", "模型判读"], rows, [0.3, 0.44, 0.26], edges))

        story += h2("图像取证（模型视觉判读）")
        if view["images"]:
            rows = [[p(iv.get("file", "")), tag(iv.get("severity")) if iv.get("severity") in SEV_COLORS else p(""), p(iv.get("issue", "")), p(iv.get("comment", ""))]
                    for iv in view["images"]]
            story.append(grid(["图片", "风险", "问题", "说明"], rows, [0.24, 0.12, 0.24, 0.4]))
        else:
            story.append(p("未发现图像问题或未进行图像判读。", small))

        story += h2("说明", need=20 * mm)
        story += [p(DISCLAIMER, small), p('geng-skills · 灵感来自"耿同学"的学术打假 · 开源工具', small)]
        return story

    document = view["document"]
    short = document if len(document) <= 40 else document[:39] + "…"

    def draw_page(canvas_obj, doc_obj):
        canvas_obj.saveState()
        left_x, right_x, y = doc_obj.leftMargin + 6, page_w - doc_obj.rightMargin - 6, 10 * mm
        canvas_obj.setStrokeColor(line)
        canvas_obj.setLineWidth(0.5)
        canvas_obj.line(left_x, y + 4.5, right_x, y + 4.5)
        canvas_obj.setFont(font_name, 7.2)
        canvas_obj.setFillColor(muted)
        canvas_obj.drawString(left_x, y - 1, f"geng-skills · 论文诚信自检报告 · {short}")
        canvas_obj.drawRightString(right_x, y - 1, f"第 {doc_obj.page} 页")
        canvas_obj.restoreState()

    try:
        doc.build(make_story(), onFirstPage=draw_page, onLaterPages=draw_page)
    except LayoutError:
        split_rows[0] = 1
        doc = SimpleDocTemplate(out_pdf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=15 * mm, bottomMargin=18 * mm,
                                title="geng-skills · 论文诚信自检报告", author="geng-skills")
        doc.build(make_story(), onFirstPage=draw_page, onLaterPages=draw_page)
    return out_pdf


PDF_CONVERTER = "PyMuPDF"


def is_pdf(path):
    return not os.path.isdir(path) and str(path).lower().endswith(".pdf")


def read_pdf_input(path, out_dir):
    """PDF 读成一份 .docx（标题、段落、表格），后面的检查照旧；没读成的表格渲染成图片，留给人和模型看。"""
    if not os.path.isfile(path):
        raise SystemExit(f"找不到文件: {path}")
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, legacy_doc.converted_name(path))
    try:
        result = pdf_source.convert(path, target)
        info = result["info"]
        pdf_images.render_unread(path, info, os.path.join(out_dir, f"{legacy_doc.original_stem(path)}.unread_tables"))
    except pdf_source.PdfError as exc:
        raise SystemExit(str(exc))
    print(f"[pdf] {os.path.basename(path)}：{info['pages']} 页，读出 {info['tablesRead']} 张表 -> {target}")
    return target, {"name": os.path.basename(path), "path": os.path.abspath(path), "converter": PDF_CONVERTER, "pdf": info, "wordMap": result["wordMap"]}


def pdf_gaps(converted):
    """PDF 里没有检查到的内容，一条一行；都读到时是空列表。"""
    info = (converted or {}).get("pdf") or {}

    def where(items):
        shown = [f"第 {i['page']} 页" + (f"《{re.sub(chr(92) + 's+', ' ', i['caption'])[:40]}》" if i.get("caption") else "") for i in items[:12]]
        return "、".join(shown) + (f" 等 {len(items)} 处" if len(items) > 12 else "")

    lines = []
    if info.get("unreadTables"):
        lines.append(f"{len(info['unreadTables'])} 张表的行列没有对齐成功，没有检查：{where(info['unreadTables'])}")
    if info.get("captionsWithoutTable"):
        lines.append(f"{len(info['captionsWithoutTable'])} 个表题下面没有读到数字表（多半是纯文字表）：{where(info['captionsWithoutTable'])}")
    if info.get("textlessPages"):
        lines.append(f"{info['textlessPages']} 页几乎没有文字（整页是图或扫描件），没有读")
    return lines


def readable_input(path, out_dir):
    """旧格式先转成 .docx（写到 out_dir，不动原文件）。返回 (可读的路径, {name, path, converter} 或 None)。

    macOS 自带的 textutil 会把表格拆成段落，表格检查就全漏了，所以不用它。
    """
    if is_pdf(path):
        return read_pdf_input(path, out_dir)
    if os.path.isdir(path) or not legacy_doc.is_legacy(path):
        return path, None
    tools = [tool for tool in legacy_doc.available_converters() if tool[0] != "textutil"]
    try:
        result = legacy_doc.convert_to_docx(path, out_dir, converters=tools)
    except legacy_doc.ConversionError as exc:
        raise SystemExit(str(exc))
    how = "沿用上次转好的副本" if result["reused"] else f"已用 {result['converter']} 转成 .docx" if result["converter"] != "copy" else "内容就是 .docx"
    print(f"[convert] {os.path.basename(path)}：{how} -> {result['path']}")
    converter = result["converter"] if result["converter"] != "copy" else ""
    return result["path"], {"name": os.path.basename(path), "path": result["original"], "converter": converter}


def load_previous(args):
    """--previous / --previous-verdicts 的内容；先读，免得查完才发现路径写错。"""
    if not args.previous:
        if args.previous_verdicts:
            raise SystemExit("--previous-verdicts 要和 --previous（上次的 findings.json）一起用")
        return None, None
    loaded = []
    for path in (args.previous, args.previous_verdicts):
        try:
            loaded.append(load_json(path) if path else {})
        except (OSError, ValueError) as exc:
            raise SystemExit(f"读不了上次的结果 {path}：{exc}")
    if not isinstance(loaded[0], dict) or not isinstance(loaded[0].get("findings"), list):
        raise SystemExit(f"{args.previous} 不是 data 子命令写出的 findings.json")
    return loaded[0], loaded[1] if isinstance(loaded[1], dict) else {}


def file_sha1(path):
    with open(path, "rb") as fh:
        return sha1_of(fh.read())


def cmd_data(args):
    previous, previous_verdicts = load_previous(args)
    if args.verify_refs:
        print("[data] --verify-refs：将把参考文献的 DOI / 条目文本发送到 Crossref 公共 API 核对。", file=sys.stderr)
    if args.fetch_baselines:
        print("[data] --fetch-baselines：将把被引对比方法的 arXiv 编号 / DOI / 标题发送到 arXiv、OpenAlex、Crossref 检索原文，"
              f"最多 {args.max_baseline_papers} 篇，并检查文中代码/数据链接（含 GitHub API）。", file=sys.stderr)
    for path in args.data_file or []:
        if not os.path.isfile(path):
            raise SystemExit(f"找不到原始数据文件: {path}")
    if args.data_map and not args.data_file:
        raise SystemExit("--data-map 要和 --data-file（原始数据）一起用")
    data_map = raw_match.load_map(args.data_map) if args.data_map else None
    out_dir = os.path.dirname(os.path.abspath(args.out))
    today = None
    if args.today:
        try:
            today = datetime.strptime(args.today, "%Y-%m-%d").date()
        except ValueError:
            raise SystemExit(f"--today 需要 YYYY-MM-DD 格式：{args.today}")
    source, converted = readable_input(args.input, out_dir)
    result = analyze(source, verify_refs=args.verify_refs, mailto=args.mailto, data_files=args.data_file,
                     fetch_baselines=args.fetch_baselines, baseline_out_dir=out_dir,
                     max_baseline_papers=args.max_baseline_papers, paper_year=args.paper_year, today=today, data_map=data_map)
    if converted:
        word_map = converted.pop("wordMap", None)
        result["convertedFrom"] = converted
        if word_map:
            pdf_comments.add_pages(result["findings"], source, word_map)
    if previous is not None:
        again = recheck.compare(result, previous, previous_verdicts, args.previous)
        if args.previous_verdicts:
            again["previousVerdictsSha1"] = file_sha1(args.previous_verdicts)
    template = (result.get("rawMatch") or {}).pop("template", None)
    map_path = os.path.splitext(args.out)[0] + ".rawmap.json"
    if template:
        with open(map_path, "w", encoding="utf-8") as f:
            json.dump(template, f, ensure_ascii=False, indent=2)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    again = result.get("recheck")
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
    gaps = pdf_gaps(converted)
    for line in gaps:
        print(f"       PDF：{line}")
    if gaps:
        folder = os.path.join(out_dir, f"{legacy_doc.original_stem(args.input)}.unread_tables")
        print(f"       PDF：上面这些脚本没有检查，请对照原文看" + (f"；已渲染成图片 -> {folder}" if os.path.isdir(folder) else ""))
    sc = result["severityCounts"]
    print(f"       风险：高 {sc.get('high',0)} / 中 {sc.get('medium',0)} / 低 {sc.get('low',0)}")
    if again:
        todo = len(result["findings"]) - again["carriedVerdicts"]
        print(f"       和上次相比：{recheck.summary_text(again)}")
        print(f"       {again['carriedVerdicts']} 条没变的沿用上次判读，还要判读 {todo} 条" if again["previousVerdicts"]
              else "       没有给 --previous-verdicts，上次的判读没有带过来")
        for note in again["notes"]:
            print(f"       注意：{note}")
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
    if template:
        print(f"       和原始数据核对表格里的数：{raw_match.summary_text(result['rawMatch'])}")
        if result["rawMatch"]["counts"].get("missing"):
            print(f"       没找到对应的行和列写在 {map_path}：补上原始数据里的列名，再加 --data-map 重查")
        if result["rawMatch"]["truncated"]:
            print("       注意：原始数据的列和分组太多，只核对了一部分")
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


PAPER_EXTENSIONS = (".docx", ".doc", ".wps", ".rtf", ".odt", ".pdf", ".tex")
OWN_OUTPUT_RE = re.compile(r"^~\$|\.converted\.docx$|\.geng-comments\.(?:docx|pdf)$", re.I)


def cross_inputs(paths):
    """命令行里的文件和文件夹 -> 论文路径。装着论文的文件夹展开成里面的文件；LaTeX 工程目录算一篇。"""
    out = []
    for path in paths:
        if not os.path.exists(path):
            raise SystemExit(f"找不到文件: {path}")
        if os.path.isdir(path):
            names = sorted(n for n in os.listdir(path) if not OWN_OUTPUT_RE.search(n) and os.path.isfile(os.path.join(path, n)))
            files = [n for n in names if os.path.splitext(n)[1].lower() in PAPER_EXTENSIONS]
            if any(n.lower().endswith(".tex") for n in files) or not files:
                out.append(path)
            else:
                out += [os.path.join(path, n) for n in files]
        else:
            out.append(path)
    seen, unique = {}, []
    for path in out:
        key = os.path.realpath(path) if os.path.isdir(path) else file_sha1(path)
        if key in seen:
            print(f"[cross] {path} 和 {seen[key]} 是同一个文件，只算一篇。", file=sys.stderr)
            continue
        seen[key] = path
        unique.append(path)
    if len(unique) < 2:
        raise SystemExit("cross 要两篇以上的论文：python scripts/geng_check.py cross 论文1.docx 论文2.pdf，或给一个装着论文的文件夹")
    return unique


def load_cross_paper(number, path, folder, with_images):
    """读一篇论文，整理成 cross_check.compare_papers 要的样子。"""
    os.makedirs(folder, exist_ok=True)
    source, converted = readable_input(path, folder)
    full_text, tables, _label = load_source(source)
    refinfo = load_reference_info(source)
    raw = load_raw_source(source, refinfo=refinfo)
    rich = baseline_check.load_rich_tables(raw, BASELINE_HELPERS)
    pdf_tables = ((converted or {}).get("pdf") or {}).get("tables") or []

    def table_name(ti):
        bits = [pdf_tables[ti].get("label"), f"PDF 第 {pdf_tables[ti]['page']} 页"] if ti < len(pdf_tables) else [rich[ti].get("name")] if len(rich) == len(tables) else []
        bits = [b for b in bits if b]
        return f"第 {ti + 1} 张表" + (f"（{'，'.join(bits)}）" if bits else "")

    name = os.path.basename(os.path.normpath(path))
    series = [table_numeric_series(t) for t in tables]
    body = refinfo["bodyText"] if refinfo["kind"] == "plain" and refinfo.get("entries") else THEBIBLIOGRAPHY_RE.sub(" ", full_text)
    paper = {"number": number, "name": name, "path": os.path.abspath(path), "tag": f"论文 {number}《{name if len(name) <= 40 else name[:28] + '…' + name[-10:]}》",
             "tables": series, "table_name": table_name, "series": cross_check.build_series(series, is_trivial_series),
             "titles": cross_check.title_candidates(full_text, "\n".join(raw.get("contents") or [])),
             "references": [" ".join(filter(None, (e.get("title"), e.get("text")))) for e in refinfo.get("entries") or []],
             "sentences": cross_check.sentences(body), "gaps": pdf_gaps(converted), "images": None, "image_dir": folder}
    if with_images:
        paper["images"] = run_image_extraction(path if is_pdf(path) else source, folder, near_duplicates=False)["images"]
    return paper


def cmd_cross(args):
    paths = cross_inputs(args.papers)
    base = os.path.splitext(os.path.abspath(args.out))[0] + "_files"
    os.makedirs(base, exist_ok=True)
    papers = []
    for number, path in enumerate(paths, 1):
        stem = re.sub(r'[\\/:*?"<>|\s]+', "_", os.path.splitext(os.path.basename(os.path.normpath(path)))[0])[:40]
        papers.append(load_cross_paper(number, path, os.path.join(base, f"{number:02d}_{stem}"), not args.no_images))
    helpers = {"information": lambda values: duplicate_information([v.lstrip("±") for v in values]), "same_entity": same_entity, "ours": OURS_LABEL_RE,
               "count_header": COUNT_HEADER_RE}
    findings, pairs, stats = cross_check.compare_papers(papers, helpers, image_out=None if args.no_images else base)
    result = {
        "schemaVersion": SCHEMA_VERSION, "toolVersion": TOOL_VERSION, "kind": "cross", "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "papers": [{"number": p["number"], "name": p["name"], "path": p["path"], "tables": len(p["tables"]),
                    "images": None if p["images"] is None else sum(1 for i in p["images"] if i.get("file")), "gaps": p["gaps"], "files": p["image_dir"]} for p in papers],
        "pairs": pairs, "imageDir": base, "stats": stats, "severityCounts": dict(Counter(f["severity"] for f in findings)), "findings": findings}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    sc = result["severityCounts"]
    print(f"[cross] 比了 {len(papers)} 篇，检出 {len(findings)} 条信号 -> {args.out}")
    print(f"        风险：高 {sc.get('high', 0)} / 中 {sc.get('medium', 0)} / 低 {sc.get('low', 0)}，另有 {sc.get('info', 0)} 条列出备查")
    for p in result["papers"]:
        print(f"        论文 {p['number']} {p['name']}：{p['tables']} 张表" + ("" if p["images"] is None else f"，{p['images']} 张图"))
        for line in p["gaps"]:
            print(f"               PDF：{line}")
    for p in pairs:
        a, b = p["papers"]
        if p["sameManuscript"]:
            print(f"        论文 {a} 和论文 {b} 有 {p['sharedSentences']} 句正文逐字相同：像是同一篇的两个版本，或小论文收进了学位论文。查改稿请用 data --previous。")
    if stats.get("imageNote"):
        print(f"        {stats['imageNote']}。")
    if any(f["type"] == "cross_image_reuse" for f in findings):
        print(f"        图片对照在 {base}（_cross_*.png），需看图确认。")


def cmd_images(args):
    source, converted = (args.input, None) if is_pdf(args.input) else readable_input(args.input, args.out_dir)
    manifest = run_image_extraction(source, args.out_dir, contact_sheet=args.contact_sheet)
    if converted:
        manifest["convertedFrom"] = converted
    out_json = os.path.join(args.out_dir, "manifest.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"[images] 抽取 {manifest['imageCount']} 张图片到 {args.out_dir}（清单 {out_json}）")
    if manifest.get("skippedImages"):
        print(f"         跳过 {manifest['skippedImages']} 处 logo、小图标或整页背景。")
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


def annotation_source(args, data):
    """批注版要用的原文 DOCX：--input，否则按 findings.json 里的文件名在当前目录和 findings 所在目录找。"""
    made_from = data.get("convertedFrom") or {}
    if made_from.get("pdf"):  # 查的是 PDF，表格序号按 PDF 数，批注也写在 PDF 上
        if args.input and not is_pdf(args.input):
            print("[report] 这份 findings.json 查的是 PDF，批注写在 PDF 上；要 Word 批注版，请用 data --input 原文.docx 重新查")
        for candidate in (args.input, made_from.get("path"), os.path.join(os.path.dirname(os.path.abspath(args.findings or ".")), made_from.get("name") or "")):
            if candidate and is_pdf(candidate) and os.path.isfile(candidate):
                return candidate
        return None
    if args.input:
        if is_pdf(args.input):
            print("[report] 这份 findings.json 查的不是 PDF，没有写批注版 PDF")
            return None
        return readable_input(args.input, os.path.dirname(os.path.abspath(args.out)))[0] if os.path.isfile(args.input) else None
    name = str(data.get("source") or "")
    if not name.lower().endswith(".docx"):
        return None
    for candidate in (name, os.path.join(os.path.dirname(os.path.abspath(args.findings or ".")), name)):
        if os.path.isfile(candidate):
            return candidate
    return None


def write_annotated_copy(args, data, verdicts):
    if args.no_annotate or not data.get("findings"):
        return None
    source = annotation_source(args, data)
    if not source:
        if (data.get("convertedFrom") or {}).get("pdf"):
            print("[report] 没找到原文 PDF，未生成批注版（加 --input 原文.pdf）")
        elif str(data.get("source") or "").lower().endswith(".docx") or args.input and not is_pdf(args.input):
            print("[report] 没找到原文 DOCX，未生成批注版（加 --input 原文.docx）")
        return None
    pdf = is_pdf(source)
    if not pdf and not source.lower().endswith(".docx"):
        return None
    writer, annotate = (pdf_comments, pdf_comments.annotate_pdf) if pdf else (docx_comments, docx_comments.annotate_docx)
    out = os.path.join(os.path.dirname(os.path.abspath(args.out)), writer.comments_name(source))
    result = annotate(source, data, recheck.with_carried(data, verdicts), out, type_label=type_label, sev_label=SEV_LABEL, stat_pairs=stat_pairs)
    if result.get("error"):
        print(f"[report] 未生成批注版：{result['error']}")
        return result
    line = f"[report] 批注版 {'PDF' if pdf else 'Word'} -> {result['path']}（批注 {result['comments']} 条"
    if result["explained"]:
        line += f"；判读为可解释的 {result['explained']} 条不批注"
    if result["unplaced"]:
        line += f"；未能定位 {len(result['unplaced'])} 条：{'、'.join(result['unplaced'][:8])}"
    print(line + "）")
    return result


def write_cross_report(args, data, verdicts):
    """多篇互查的报告只出 HTML：两篇的数字要并排看，浏览器里可以打印成 PDF。"""
    out = os.path.splitext(args.out)[0] + ".html"
    tools = {"h": _h, "table": _html_table, "style": HTML_STYLE, "sev_tag": SEV_TAG, "sev_colors": SEV_COLORS, "muted": REPORT_MUTED, "verdict_colors": VERDICT_COLORS,
             "verdict_names": FINDING_VERDICTS, "disclaimer": DISCLAIMER, "now": datetime.now().strftime("%Y-%m-%d %H:%M")}
    with open(out, "w", encoding="utf-8") as f:
        f.write(cross_report.render(data, verdicts, tools))
    print(f"[report] 多篇互查报告 -> {out}" + ("（只有网页版，要 PDF 可以在浏览器里打印）" if args.out.lower().endswith(".pdf") else ""))


def cmd_report(args):
    data, verdicts = build_report_model(args.findings, args.verdicts)
    if data.get("kind") == "cross":
        return write_cross_report(args, data, verdicts)
    old_sha1 = (data.get("recheck") or {}).get("previousVerdictsSha1")
    if old_sha1 and args.verdicts and os.path.isfile(args.verdicts) and file_sha1(args.verdicts) == old_sha1:
        # 编号是按上次的 findings 写的，直接套用会张冠李戴
        print("[report] 给的 verdicts.json 是上次的，编号和这次的信号对不上：只沿用没变的信号的判读，新的判读和整体结论请另写一份。")
        verdicts = {key: value for key, value in verdicts.items() if key not in ("verdicts", "overallAssessment")}
    out = args.out
    if out.lower().endswith(".pdf"):
        pdf = generate_pdf_report(data, verdicts, out)
        if pdf:
            print(f"[report] PDF 已生成 -> {pdf}")
        else:  # 降级
            html_out = os.path.splitext(out)[0] + ".html"
            generate_html_report(data, verdicts, html_out, args.template)
            print(f"[report] 未安装 reportlab，已降级生成 HTML -> {html_out}")
    else:
        generate_html_report(data, verdicts, out, args.template)
        print(f"[report] HTML 已生成 -> {out}")
    write_annotated_copy(args, data, verdicts)


def main():
    ap = argparse.ArgumentParser(description="geng-skills 论文诚信自检工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("data", help="抽取数值并运行取证统计")
    p.add_argument("--input", required=True, help=".docx / .doc / .wps / .rtf / .odt / .pdf / .tex / latex 目录（旧格式先转成 .docx；PDF 要装 PyMuPDF）")
    p.add_argument("--out", default="findings.json")
    p.add_argument("--previous", metavar="FINDINGS_JSON", help="改完再查：上次的 findings.json，标出不再出现 / 仍在 / 数字变了 / 新出现的信号")
    p.add_argument("--previous-verdicts", metavar="VERDICTS_JSON", help="上次的 verdicts.json：没变的信号沿用上次判读")
    p.add_argument("--verify-refs", action="store_true",
                   help="联网到 Crossref 核对参考文献 DOI 是否存在、标题是否相符、是否被撤稿（需用户同意）")
    p.add_argument("--mailto", help="可选：Crossref / OpenAlex polite pool 的联系邮箱（必须由用户提供，不要编造）")
    p.add_argument("--data-file", action="append", metavar="FILE",
                   help="论文背后的原始数据（.csv / .tsv / .xlsx），可重复；查末位数字、重复行/列/数据块，并重算论文表格里的数")
    p.add_argument("--data-map", metavar="JSON", help="论文表格和原始数据的对应关系：把上次生成的 <out 文件名>.rawmap.json 里的 null 补上再传回来")
    p.add_argument("--fetch-baselines", action="store_true",
                   help="联网到 arXiv / OpenAlex / Crossref 取回被引对比方法的原文并核对数值，检查代码/数据链接（需用户同意）")
    p.add_argument("--max-baseline-papers", type=int, default=30, help="--fetch-baselines 最多检索的被引文献篇数，默认 30")
    p.add_argument("--baselines-out", help="对比方法档案输出路径，默认 <out 文件名>.baselines.json")
    p.add_argument("--paper-year", type=int, help="本文年份（用于提示晚于本文的对比方法；LaTeX 的 \\date 里有年份时自动读取）")
    p.add_argument("--references-out", help="参考文献核查档案输出路径，默认 <out 文件名>.references.json")
    p.add_argument("--today", help="核查参考文献年份时用的“今天”（YYYY-MM-DD），默认系统日期；测试或复现旧报告时用")
    p.set_defaults(func=cmd_data)

    p = sub.add_parser("cross", help="几篇论文放在一起比：重复的表格数据和图片")
    p.add_argument("papers", nargs="+", metavar="PAPER", help="两篇以上的论文（格式同 data），或装着论文的文件夹")
    p.add_argument("--out", default="cross.json")
    p.add_argument("--no-images", action="store_true", help="只比表格，不比图片")
    p.set_defaults(func=cmd_cross)

    p = sub.add_parser("images", help="抽取图片 + 生成清单")
    p.add_argument("--input", required=True, help=".docx / .doc / .wps / .rtf / .odt / .pdf / .tex / latex 目录（旧格式先转成 .docx；PDF 要装 PyMuPDF）")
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
    p.add_argument("--findings", help="data 子命令产出的 findings.json，或 cross 产出的 cross.json")
    p.add_argument("--verdicts", help="模型判读结果 verdicts.json")
    p.add_argument("--out", default="report.pdf")
    p.add_argument("--template", help="HTML 模板（可选）")
    p.add_argument("--input", help="原文 Word 或 PDF：用来写批注版（默认按 findings.json 里的文件名找）")
    p.add_argument("--no-annotate", action="store_true", help="不写批注版（<原文件名>.geng-comments.docx 或 .pdf）")
    p.set_defaults(func=cmd_report)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
