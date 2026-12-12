# -*- coding: utf-8 -*-
"""v1.6: ratio confidence intervals, significance stars and correlation matrices, new statistic notations,
effect sizes implied by F, AI-tool traces in references and text, AI-generator image metadata."""
import datetime
import html
import json
import os
import subprocess
import sys
import tempfile
import zipfile
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import geng_check as g  # noqa: E402
import interval_check as ic  # noqa: E402
import reference_audit as ra  # noqa: E402
import star_check as sc  # noqa: E402
import stats_check as st  # noqa: E402

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "geng_check.py")


def table(rows, caption="", notes="", index=0):
    return {"index": index, "name": None, "caption": caption, "notes": notes, "rows": [[{"text": c} for c in r] for r in rows]}


def kinds(findings):
    return [(f["type"], f["severity"]) for f in findings]


# --------------------------------------------------------------------------- intervals


def test_ratio_interval_and_p_value():
    found = ic.check_text_intervals("Smoking was associated with the outcome (OR = 1.52, 95% CI 1.10–2.10, P = 0.21).", "p.docx")
    assert kinds(found) == [("ci_p_inconsistent", "high")]
    assert abs(found[0]["stat"]["recomputedP"] - 0.011) < 0.001 and found[0]["stat"]["decisionError"]
    assert ic.check_text_intervals("OR = 1.52 (95% CI 1.10–2.10), P = 0.011", "p.docx") == []

    hr = ic.check_text_intervals("HR 0.80 (95% CI 0.62–1.03), P = 0.03", "p.docx")
    assert kinds(hr) == [("ci_p_inconsistent", "high")] and abs(hr[0]["stat"]["recomputedP"] - 0.085) < 0.001
    medium = ic.check_text_intervals("OR = 1.52 (95% CI 1.10–2.10), P = 0.04", "p.docx")
    assert kinds(medium) == [("ci_p_inconsistent", "medium")]


def test_interval_bounds_chinese_notation_and_skips():
    assert kinds(ic.check_text_intervals("OR 0.95 (95% CI 1.02–1.30)", "p.docx")) == [("ci_bounds_invalid", "medium")]
    assert kinds(ic.check_text_intervals("RR = 1.20 (95% CI 0 - 1.60)", "p.docx")) == [("ci_bounds_invalid", "medium")]
    cn = ic.check_text_intervals("吸烟者发生结局的风险更高，OR=1.52，95%CI（1.10～2.10），P＝0.21。", "p.docx")
    assert kinds(cn) == [("ci_p_inconsistent", "high")]
    assert ic.check_text_intervals("OR = 1.52 (95% CI 1.10–2.10), P for trend = 0.21", "p.docx") == []
    assert ic.check_text_intervals("OR = 1.52 (95% credible interval 1.10–2.10), P = 0.21", "p.docx") == []
    assert ic.check_text_intervals("OR = 1.52 (95% CI 1.10–2.10, bootstrap), P = 0.21", "p.docx") == []
    asym = ic.check_text_intervals("HR = 3.00 (95% CI 1.10-4.00)", "p.docx")
    assert kinds(asym) == [("ci_asymmetric", "low")]


def test_interval_tables_both_layouts():
    one_col = table([["变量", "OR (95% CI)", "P"], ["吸烟", "1.52 (1.10-2.10)", "0.21"], ["饮酒", "1.20 (0.90-1.60)", "0.21"],
                     ["年龄", "1.00 (ref)", ""]], caption="表2 多因素 logistic 回归")
    found = ic.check_table_intervals([one_col], "p.docx")
    assert kinds(found) == [("ci_p_inconsistent", "high")] and "行2" in found[0]["location"]
    two_col = table([["Variable", "HR", "95% CI", "P value"], ["Age", "0.80", "0.62-1.03", "0.03"], ["Sex", "1.20", "0.90-1.60", "0.21"]])
    assert kinds(ic.check_table_intervals([two_col], "p.docx")) == [("ci_p_inconsistent", "high")]


# --------------------------------------------------------------------------- stars


REG_NOTE = "注：*** p<0.01, ** p<0.05, * p<0.1。括号内为稳健标准误。"


def test_regression_stars():
    rows = [["变量", "(1)", "(2)"], ["X", "0.050***", "0.123***"], ["", "(0.045)", "(0.045)"], ["控制变量", "是", "是"], ["N", "500", "500"]]
    found = sc.check_star_tables([table(rows, notes=REG_NOTE)], "p.docx")
    assert kinds(found) == [("significance_star_mismatch", "medium")]
    cell = found[0]["stat"]["cells"][0]
    assert cell["cell"] == "0.050*** (0.045)" and 0.25 < cell["pRange"][0] < 0.29
    rows[1][1] = "0.050"
    assert sc.check_star_tables([table(rows, notes=REG_NOTE)], "p.docx") == []
    # no note defining the stars: nothing is checked
    assert sc.check_star_tables([table(rows)], "p.docx") == []
    # small N: not checked
    small = [r[:] for r in rows]
    small[1][1], small[4] = "0.050***", ["N", "60", "60"]
    assert sc.check_star_tables([table(small, notes=REG_NOTE)], "p.docx") == []


def test_three_wrong_cells_are_high_and_list_style_note():
    rows = [["Variable", "(1)", "(2)", "(3)"], ["X", "0.05***", "0.04***", "0.03***"], ["", "(0.05)", "(0.05)", "(0.05)"], ["Observations", "1,200", "1,200", "1,200"]]
    note = "Standard errors in parentheses. ***, **, and * denote significance at the 1%, 5%, and 10% levels, respectively."
    found = sc.check_star_tables([table(rows, notes=note)], "p.docx")
    assert kinds(found) == [("significance_star_mismatch", "high")] and found[0]["stat"]["count"] == 3


def test_correlation_stars_and_invalid_matrix():
    rows = [["变量", "M", "SD", "1", "2", "3"], ["1. 工作投入", "3.2", "0.8", "1", "", ""],
            ["2. 组织支持", "3.5", "0.7", ".12**", "1", ""], ["3. 离职意向", "2.9", "0.9", ".26**", "1.08", "1"]]
    found = sc.check_star_tables([table(rows, caption="表2 描述统计与相关系数", notes="注：N = 100；* p < 0.05，** p < 0.01。")], "p.docx")
    by_type = {f["type"]: f for f in found}
    assert by_type["correlation_matrix_invalid"]["stat"]["cells"][0]["problem"] == "|r| > 1"
    stars = by_type["significance_star_mismatch"]["stat"]["cells"]
    assert [c["cell"] for c in stars] == [".12**"] and 0.2 < stars[0]["pRange"][0] < 0.26
    mirrored = [["", "1", "2"], ["1. A", "1", ".30"], ["2. B", ".35", "1"]]
    assert sc.check_star_tables([table(mirrored, caption="Correlations")], "p.docx")[0]["type"] == "correlation_matrix_invalid"
    alpha_diag = [["", "1", "2"], ["1. A", ".87", ""], ["2. B", ".35", ".91"]]
    assert sc.check_star_tables([table(alpha_diag, caption="Correlations", notes="Cronbach's α on the diagonal.")], "p.docx") == []


def test_p_column_against_stars():
    rows = [["变量", "t", "P"], ["年龄", "2.35*", "0.21"], ["性别", "3.10**", "0.002"]]
    found = sc.check_star_tables([table(rows, notes="注：* P<0.05，** P<0.01")], "p.docx")
    assert kinds(found) == [("significance_star_mismatch", "medium")] and found[0]["stat"]["cells"][0]["label"] == "年龄"


# --------------------------------------------------------------------------- notations and effect sizes


def test_new_statistic_notations():
    found = st.check_reported_tests("t = 2.20, df = 28, P = 0.36", "p.docx", g.chi_square_pvalue)
    assert kinds(found) == [("reported_p_inconsistent", "high")] and abs(found[0]["stat"]["recomputedP"] - 0.036) < 0.001
    tests = st.extract_reported_tests("F2,57 = 3.15, p = .05; χ2 = 4.12, df = 1, P = 0.04; r = .45, n = 30, p = .013")
    assert [(t["test"], t["df1"], t["df2"]) for t in tests] == [("F", 2, 57), ("chi2", 1, None), ("r", 28, None)]
    assert st.check_reported_tests("χ2 = 4.12, df = 1, P = 0.04; r = .45, n = 30, p = .013", "p.docx", g.chi_square_pvalue) == []


def test_effect_sizes_implied_by_f():
    assert st.check_effect_sizes("F(2, 57) = 3.15, p = .05, ηp2 = .10", "p.docx") == []
    found = st.check_effect_sizes("F(2, 57) = 3.15, p = .05, ηp2 = .25", "p.docx")
    assert kinds(found) == [("effect_size_inconsistent", "medium")] and found[0]["stat"]["impliedValue"] == 0.1
    r2 = st.check_effect_sizes("The model explained a quarter of the variance, R2 = .25, F(3, 96) = 4.10, p = .009.", "p.docx")
    assert r2[0]["stat"]["impliedValue"] == 0.114
    assert st.check_effect_sizes("调整 R2 = .09, F(3, 96) = 4.10", "p.docx") == []
    assert st.check_effect_sizes("F(2, 57) = 3.15, p = .05, η2 = .25", "p.docx") == []
    assert st.check_effect_sizes(r"$F(2, 57) = 3.15$, $\eta_p^2 = .25$", "p.docx")[0]["stat"]["impliedValue"] == 0.1


# --------------------------------------------------------------------------- AI-tool traces


def test_reference_with_chatgpt_link_is_flagged_and_verified_first():
    refs = [
        "[1] LeCun Y, Bengio Y, Hinton G. Deep learning[J]. Nature, 2015, 521(7553): 436-444. DOI: 10.1038/nature14539.",
        "[2] Wang L. Urban heat islands in 2025[EB/OL]. https://example.org/report?utm_source=chatgpt.com, 2025.",
    ]
    findings, dossier = ra.audit_references([{"text": r, "doi": ""} for r in refs], "", "p.docx", today=datetime.date(2026, 12, 12))
    assert kinds(findings) == [("reference_ai_tool_artifact", "medium")]
    second = dossier["entries"][1]
    assert second["signals"] == ["reference_ai_tool_artifact"] and second["verifyFirst"] and second["priorityRank"] == 1


def test_ai_tool_marker_in_body_text():
    found = g.check_ai_tool_artifacts_in_text("已有研究表明土地流转提高了效率 :contentReference[oaicite:3]{index=3}，但样本有限。", "p.docx")
    assert kinds(found) == [("ai_tool_artifact_in_text", "low")]
    assert g.check_ai_tool_artifacts_in_text("本文讨论 ChatGPT 在教学中的应用。", "p.docx") == []


# --------------------------------------------------------------------------- image metadata


def _png(chunks):
    def chunk(kind, body):
        return len(body).to_bytes(4, "big") + kind + body + zlib.crc32(kind + body).to_bytes(4, "big")
    ihdr = (1).to_bytes(4, "big") + (1).to_bytes(4, "big") + bytes([8, 0, 0, 0, 0])
    raw = zlib.compress(b"\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + b"".join(chunk(k, b) for k, b in chunks) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


def test_image_generator_markers():
    sd = g.image_generator_metadata(_png([(b"tEXt", b"parameters\x00a lab mouse, Steps: 30, Sampler: Euler a")]))
    assert sd["markers"] and "parameters" in sd["markers"][0]
    xmp = ('<x:xmpmeta><rdf:Description Iptc4xmpExt:DigitalSourceType='
           '"http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"/></x:xmpmeta>').encode()
    itxt = g.image_generator_metadata(_png([(b"iTXt", b"XML:com.adobe.xmp\x00\x00\x00\x00\x00" + xmp)]))
    assert any("trainedAlgorithmicMedia" in m for m in itxt["markers"])
    plot = g.image_generator_metadata(_png([(b"tEXt", b"Software\x00Matplotlib version3.8.0, https://matplotlib.org/")]))
    assert plot == {"software": "Matplotlib version3.8.0, https://matplotlib.org/", "markers": []}
    assert g.image_generator_metadata(b"\xff\xd8\xff\xe0 plain jpeg") == {"software": "", "markers": []}


# --------------------------------------------------------------------------- end to end


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _para(text):
    return '<w:p><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % html.escape(text, quote=False)


def _tbl(rows):
    cells = lambda row: "".join("<w:tc>%s</w:tc>" % _para(c) for c in row)  # noqa: E731
    return "<w:tbl>%s</w:tbl>" % "".join("<w:tr>%s</w:tr>" % cells(r) for r in rows)


def test_data_command_runs_the_new_checks():
    body = "".join([
        _para("表1 两组基线比较"),
        _tbl([["项目", "观察组(n=45)", "对照组(n=45)", "t/χ2值", "P值"], ["年龄(岁)", "56.32±8.41", "55.87±8.96", "0.246", "0.806"]]),
        _para("多因素分析显示吸烟与结局相关（OR = 1.52，95% CI 1.10–2.10，P = 0.21）。"),
        _para("表2 回归结果"),
        _tbl([["变量", "(1)"], ["X", "0.050***"], ["", "(0.045)"], ["N", "500"]]),
        _para(REG_NOTE),
    ])
    doc = '<?xml version="1.0"?><w:document xmlns:w="%s"><w:body>%s</w:body></w:document>' % (W, body)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "p.docx")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", doc)
        out = os.path.join(d, "findings.json")
        run = subprocess.run([sys.executable, SCRIPT, "data", "--input", path, "--out", out, "--today", "2026-12-12"],
                             capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stderr
        data = json.load(open(out, encoding="utf-8"))
        types = {f["type"] for f in data["findings"]}
        assert {"ci_p_inconsistent", "significance_star_mismatch"} <= types
        assert data["stats"]["summaryTablesChecked"] == 1
