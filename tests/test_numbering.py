# -*- coding: utf-8 -*-
"""v1.5 figure/table numbering and cross-references, the clinical example, and regressions on testdoc."""
import datetime
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import geng_check as g  # noqa: E402
import numbering_check as nc  # noqa: E402

TESTDOC = os.path.join(os.path.dirname(__file__), "..", "testdoc")
TODAY = datetime.date(2026, 12, 8)
V15_TYPES = (g.REFERENCE_TYPES | g.NUMBERING_TYPES | {
    "author_year_citation_unmatched", "citation_year_mismatch", "count_percent_mismatch", "table_total_mismatch",
    "table_average_mismatch", "subgroup_sum_mismatch", "reported_t_inconsistent", "reported_chi2_inconsistent", "df_exceeds_sample"})


def _types(findings):
    return sorted(f["type"] for f in findings)


def test_docx_numbering_positives():
    text = "\n".join([
        "如图3所示，观察组疗效更好。结果见表1和表2。",
        "Error! Reference source not found. 显示了流程。",
        "图1 研究流程",
        "图1 疗效比较",
        "图4 随访结果",
        "表1 基线资料",
        "表2 不良反应",
        "表3 基线资料",
    ])
    found = {f["type"]: f for f in nc.check_text_numbering(text, "p.docx")}
    assert set(found) == {"broken_field_reference", "figure_table_ref_missing", "caption_number_duplicate", "caption_number_gap",
                          "caption_never_referenced", "duplicate_caption_text"}
    assert found["figure_table_ref_missing"]["stat"]["missing"][0]["number"] == "3"
    assert found["caption_number_duplicate"]["stat"]["duplicates"][0]["number"] == "1"
    gaps = [f for f in nc.check_text_numbering(text, "p.docx") if f["type"] == "caption_number_gap"]
    assert gaps[0]["stat"]["missingNumbers"] == ["2", "3"]
    assert all(f["severity"] in ("medium", "low") for f in found.values())


def test_docx_numbering_negatives():
    text = "\n".join([
        "如图1所示，流程分三步；图2—图3给出结果。Table 1 lists the data.",
        "文献[5]的图7给出了类似结果。Smith et al. (2020) 的图9 也一样。",
        "图1 研究流程",
        "Figure 1 Study flow",
        "图2 结果A",
        "图3 结果B",
        "表1 基线资料",
        "Table 1 Baseline characteristics",
        "续表1",
        "表1 (continued)",
        "图3所示的趋势在亚组中也成立。",
    ])
    assert nc.check_text_numbering(text, "p.docx") == []


def test_chapter_numbers():
    text = "\n".join(["见图2.1和图2.3。", "图2-1 结构", "图2-3 结果", "图2.2 中间"])
    assert nc.check_text_numbering(text, "p.docx") == [f for f in nc.check_text_numbering(text, "p.docx") if f["type"] == "caption_never_referenced"]
    text = "\n".join(["见图2.1和图2.3。", "图2.1 结构", "图2.3 结果"])
    gaps = [f for f in nc.check_text_numbering(text, "p.docx") if f["type"] == "caption_number_gap"]
    assert gaps and gaps[0]["stat"]["missingNumbers"] == ["2.2"]


def test_latex_labels():
    tex = r"""
\newcommand{\figref}[1]{Fig.~\ref{#1}}
\begin{document}
See Fig.~\ref{fig:a}, Table~\ref{tab:missing} and \cref{fig:a,fig:b}.
\begin{figure}\includegraphics{a}\caption{A}\label{fig:a}\end{figure}
\begin{figure}\includegraphics{b}\caption{B}\label{fig:b}\end{figure}
\begin{table}\caption{C}\label{tab:c}\end{table}
\section{Intro}\label{sec:intro}\label{sec:intro}
% \ref{commented:out}
\end{document}
"""
    found = {f["type"]: f for f in nc.check_latex_numbering([tex], "p.tex")}
    assert found["undefined_label_reference"]["stat"]["keys"] == ["tab:missing"]
    assert found["duplicate_label"]["stat"]["keys"] == ["sec:intro"]
    assert found["float_label_unreferenced"]["stat"]["keys"] == ["tab:c"]
    assert nc.check_latex_numbering([r"See \ref{x}."], "p.tex") == []  # no labels at all: skip


def test_clinical_example_finds_every_planted_problem():
    res = g.analyze(os.path.join(TESTDOC, "clinical_paper.docx"), today=TODAY)
    types = _types(res["findings"])
    for expected in ("subgroup_sum_mismatch", "count_percent_mismatch", "table_total_mismatch", "reported_t_inconsistent",
                     "figure_table_ref_missing", "caption_number_duplicate", "reference_doi_publisher_mismatch",
                     "reference_year_implausible", "reference_pages_implausible", "reference_arxiv_inconsistent",
                     "citation_year_mismatch"):
        assert expected in types, (expected, types)
    assert res["references"]["entryCount"] == 3 and res["references"]["withSignals"] == 3
    assert {(item["n"], item["role"]) for item in res["sampleSizes"]} >= {(120, "total"), (45, "group")}
    t_finding = next(f for f in res["findings"] if f["type"] == "reported_t_inconsistent")
    assert t_finding["stat"]["reported"] == "9.276"


def test_new_checks_add_nothing_to_the_existing_examples():
    for name in ("test_paper.docx", "test_paper.tex"):
        res = g.analyze(os.path.join(TESTDOC, name), today=TODAY)
        assert [f for f in res["findings"] if f["type"] in V15_TYPES] == [], name
    res = g.analyze(os.path.join(TESTDOC, "baseline_paper.tex"), today=TODAY)
    new = [f for f in res["findings"] if f["type"] in V15_TYPES]
    # the one real problem: Table~\ref{tab:ablation} is never cited in that paper
    assert [(f["type"], f["stat"]["keys"]) for f in new] == [("float_label_unreferenced", ["tab:ablation"])]
    assert res["references"]["entryCount"] == 7 and res["references"]["withSignals"] == 0


def test_report_has_reference_and_numbering_sections():
    res = g.analyze(os.path.join(TESTDOC, "clinical_paper.docx"), today=TODAY)
    verdicts = {"overallAssessment": "测试", "referenceVerdicts": [
        {"ref": "[2] 张伟 … 2027", "verdict": "查无此文（疑似虚构）", "source": "https://xueshu.baidu.com/", "severity": "high", "comment": "年份晚于今天"},
        {"ref": "[3] Wang L, Li M", "verdict": "无法核实", "source": "", "severity": "info", "comment": ""}]}
    with tempfile.TemporaryDirectory() as d:
        html_path = g.generate_html_report(res, verdicts, os.path.join(d, "r.html"))
        page = open(html_path, encoding="utf-8").read()
        assert "参考文献核查" in page and "查无此文（疑似虚构）" in page and "模型已核对 2 条" in page
        assert "图表编号与交叉引用" in page
        main_table = page.split("<h2>对比方法核查")[0]
        assert "caption_number_duplicate" not in main_table  # hygiene issues are listed in their own section
        pdf = g.generate_pdf_report(res, verdicts, os.path.join(d, "r.pdf"))
        if pdf:
            assert os.path.getsize(pdf) > 2000
    summary = g.reference_summary(res, {})
    assert "共 3 条参考文献" in summary and "尚未逐条核对" in summary
    json.dumps(res, ensure_ascii=False)  # the whole result stays JSON-serialisable
