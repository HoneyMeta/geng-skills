# -*- coding: utf-8 -*-
"""v1.11: PDF papers (tables, landscape pages, references, pictures, annotated copy) and the false positives they brought to light."""
import json
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
sys.path.insert(0, SCRIPTS)

import baseline_check  # noqa: E402
import geng_check  # noqa: E402
import numbering_check  # noqa: E402
import pdf_source  # noqa: E402
import reference_audit  # noqa: E402
import refs_check  # noqa: E402

fitz = pytest.importorskip("fitz")
CLI = os.path.join(SCRIPTS, "geng_check.py")


class Sheet:
    """Draws paper-like pages: lines of text at given places, rules, tables."""

    def __init__(self, width=595, height=842):
        self.doc, self.size = fitz.open(), (width, height)
        self.new_page()

    def new_page(self, width=None, height=None):
        self.page = self.doc.new_page(width=width or self.size[0], height=height or self.size[1])
        self.y = 80

    def text(self, text, x=72, y=None, size=10, font="helv", step=13, **kw):
        if y is None:
            y, self.y = self.y, self.y + step
        self.page.insert_text((x, y), text, fontsize=size, fontname=font, **kw)

    def para(self, text, size=10):
        for line in text.split("\n"):
            self.text(line, size=size)
        self.y += 8

    def rule(self, x0, x1, y, width=0.8):
        self.page.draw_line((x0, y), (x1, y), width=width)

    def table(self, rows, xs, right=None, x0=72, bold=(), step=14):
        """A three-line table; xs = left edge of every column."""
        right = right or xs[-1] + 60
        self.rule(x0, right, self.y - 10, 1.2)
        for r, row in enumerate(rows):
            for c, (x, cell) in enumerate(zip(xs, row)):
                if cell:
                    self.text(cell, x=x, y=self.y, font="hebo" if (r, c) in bold else "helv")
            if r == 0:
                self.rule(x0, right, self.y + 4)
            self.y += step
        self.rule(x0, right, self.y - 9, 1.2)
        self.y += 14

    def save(self, path):
        self.doc.save(str(path))
        self.doc.close()
        return str(path)


BODY = ("We study fault diagnosis under changing load and report results on three public data sets,\n"
        "following the usual protocol with five random seeds and the same training budget for all.")
RESULTS = [["Method", "Accuracy (%)", "Precision (%)", "Recall (%)", "F1 (%)"],
           ["CNN [1]", "91.25", "90.84", "91.02", "90.93"],
           ["ResNet [2]", "93.47", "93.12", "92.88", "93.00"],
           ["Transformer [3]", "94.06", "93.75", "93.91", "93.83"],
           ["Ours", "95.32", "95.10", "94.96", "92.41"]]
REFERENCES = ["[1] A. Smith and B. Jones, Convolutional networks for bearing fault diagnosis, Mech. Syst. Signal Process.,", "vol. 138, pp. 1-15, 2020.",
              "[2] C. Brown, Residual learning for machine health monitoring, IEEE Access, vol. 9, pp. 2019-2045, 2021.",
              "[3] D. White, Attention models for vibration signals, Sensors, vol. 22, no. 3, p. 425, 2022."]


def make_paper(path, extra=None):
    s = Sheet()
    s.text("Fault diagnosis with multi-scale features", size=16, step=30)
    s.para(BODY)
    s.para("Table 1 compares our method with published ones [1]-[3]. The groups differ (t(38) = 2.10, p = 0.012).")
    s.text("Table 1: Results on the test set.")
    s.y += 8
    s.table(RESULTS, [76, 180, 270, 360, 440], bold={(4, 1), (4, 2), (4, 3), (4, 4)})
    s.para(BODY)
    if extra:
        extra(s)
    s.text("References", size=13, step=20)
    for line in REFERENCES:
        s.text(line)
    return s.save(path)


def tables_of(path):
    return [[[pdf_source._text_of(words) for words, _span in row] for row in item["rows"]]
            for item in pdf_source.read_pdf(path)["items"] if not isinstance(item, pdf_source.Paragraph)]


def paragraphs_of(path):
    return [item.text for item in pdf_source.read_pdf(path)["items"] if isinstance(item, pdf_source.Paragraph)]


def run(*args, cwd=None, ok=True):
    out = subprocess.run([sys.executable, CLI, *map(str, args)], capture_output=True, text=True, encoding="utf-8", cwd=cwd,
                         env={**os.environ, "PYTHONUTF8": "1"})
    assert (out.returncode == 0) == ok, out.stdout + out.stderr
    return out.stdout + out.stderr


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------

def test_paper_is_read_into_paragraphs_table_and_references(tmp_path):
    path = make_paper(tmp_path / "paper.pdf")
    assert tables_of(path) == [RESULTS]
    paragraphs = paragraphs_of(path)
    assert "following the usual protocol" in next(p for p in paragraphs if p.startswith("We study"))  # one paragraph, not two lines
    start = paragraphs.index("References")
    entries = [p for p in paragraphs[start + 1:] if p != "Appendix"]
    assert len(entries) == 3 and entries[0].endswith("vol. 138, pp. 1-15, 2020.")


def test_same_signals_as_the_word_version(tmp_path):
    docx = pytest.importorskip("docx")
    doc = docx.Document()
    for text in ("Fault diagnosis", BODY.replace("\n", " "), "Table 1 compares our method with published ones [1]-[3]. The groups differ (t(38) = 2.10, p = 0.012).",
                 "Table 1: Results on the test set."):
        doc.add_paragraph(text)
    table = doc.add_table(len(RESULTS), 5)
    for r, row in enumerate(RESULTS):
        for c, cell in enumerate(row):
            table.cell(r, c).paragraphs[0].add_run(cell).bold = r == 4 and c > 0
    doc.add_paragraph("References")
    for entry in (REFERENCES[0] + " " + REFERENCES[1], REFERENCES[2], REFERENCES[3]):
        doc.add_paragraph(entry)
    doc.save(tmp_path / "paper.docx")
    path = make_paper(tmp_path / "paper.pdf")
    pdf_source.convert(path, str(tmp_path / "from_pdf.docx"))
    word = geng_check.analyze(str(tmp_path / "paper.docx"))["findings"]
    pdf = geng_check.analyze(str(tmp_path / "from_pdf.docx"))["findings"]
    assert [(f["type"], f["severity"]) for f in pdf] == [(f["type"], f["severity"]) for f in word]
    assert {"reported_p_inconsistent", "metric_inconsistent"} <= {f["type"] for f in pdf}


def test_landscape_table_is_turned_and_read(tmp_path):
    rows = [["Design", "Bias", "RMSE", "Size"]] + [[f"D{i}", f"-0.{i}12", f"0.0{i}7", f"0.9{i}1"] for i in range(1, 9)]
    s = Sheet()
    s.para(BODY)
    s.new_page()
    # text that runs from bottom to top: x on the sheet = distance from the left edge, going up
    def up(text, along, down):
        s.page.insert_text((down, 842 - along), text, fontsize=10, rotate=90)
    up("Table 1: Known threshold: bias, RMSE and size of the tests in all of the eight designs we consider here.", 100, 90)
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            up(cell, [104, 200, 300, 400][c], 120 + 14 * r)
    for down in (108, 124, 120 + 14 * len(rows) - 9):
        s.page.draw_line((down, 842 - 100), (down, 842 - 460))
    for i in range(6):
        up("Notes: the number of replications is one thousand and the nominal level is five per cent throughout.", 100, 280 + 14 * i)
    path = s.save(tmp_path / "landscape.pdf")
    content = pdf_source.read_pdf(path)
    assert content["info"]["turnedPages"] == [2] and not content["info"]["unreadTables"]
    assert tables_of(path) == [rows]


def test_margin_line_numbers_and_running_heads_are_dropped(tmp_path):
    s = Sheet()
    for page in range(4):
        if page:
            s.new_page()
        s.text("Under review as a conference paper", y=40, size=8)
        for n in range(20):
            y = 80 + 13 * n
            s.text(str(page * 20 + n + 1), x=40, y=y, size=7)
            s.text(f"Line {'abcdefghijklmnopqrst'[n]} of the text on this page talks about bearings and nothing else of note", y=y)
        s.text(str(page + 1), x=300, y=815, size=9)
    path = s.save(tmp_path / "review.pdf")
    content = pdf_source.read_pdf(path)
    text = "\n".join(p.text for p in content["items"])
    assert content["info"]["lineNumbers"] == 80
    assert "Under review" not in text and not any(ch.isdigit() for ch in text)


def test_signs_exponents_and_group_headings(tmp_path):
    s = Sheet()
    s.para(BODY)
    s.text("Table 1: Effects.")
    s.y += 8
    top = s.y
    s.rule(72, 420, top - 10)
    s.text("N = 100", x=190, y=top)
    s.text("N = 1000", x=330, y=top)
    s.rule(170, 270, top + 4, 0.4)
    s.rule(300, 420, top + 4, 0.4)
    for x, cell in zip((76, 175, 235, 305, 370), ("Variable", "Coef.", "P", "Coef.", "P")):
        s.text(cell, x=x, y=top + 16)
    s.rule(72, 420, top + 20)
    for r, row in enumerate((("Age", "0.52", "3.1", "0.61", "2.7"), ("Dose", "0.16", "1.4", "0.18", "1.9"), ("Site", "0.33", "2.2", "0.29", "2.4"))):
        y = top + 34 + 14 * r
        for c, (x, cell) in enumerate(zip((76, 183, 235, 313, 370), row)):
            if c in (1, 3) and r == 1:
                s.text("-", x=x - 5.5, y=y)  # the sign stands a hair apart from its number
            s.text(cell, x=x, y=y)
    s.rule(72, 420, top + 34 + 14 * 3 - 9)
    s.y = top + 120
    s.para(BODY)
    rows = tables_of(s.save(tmp_path / "signs.pdf"))[0]
    assert rows[0] == ["", "N = 100", "N = 1000"]
    assert rows[3] == ["Dose", "-0.16", "1.4", "-0.18", "1.9"]


def test_table_that_does_not_line_up_is_listed_not_guessed(tmp_path):
    s = Sheet()
    s.para(BODY)
    s.text("Table 1: A table with ragged columns.")
    s.y += 8
    s.rule(72, 420, s.y - 10)
    for r in range(8):
        x = 80 + 7 * r
        for c in range(6):
            s.text(f"{r + 1}{c}.{r}{c}", x=x, y=s.y)
            x += 31 + (r * c) % 9
        s.y += 14
    s.rule(72, 420, s.y - 9)
    s.y += 14
    s.para(BODY)
    s.save(tmp_path / "ragged.pdf")
    out = run("data", "--input", tmp_path / "ragged.pdf", "--out", tmp_path / "findings.json")
    info = json.loads((tmp_path / "findings.json").read_text(encoding="utf-8"))["convertedFrom"]["pdf"]
    assert info["tablesRead"] == 0 and len(info["unreadTables"]) == 1
    assert info["unreadTables"][0]["caption"].startswith("Table 1") and os.path.getsize(info["unreadTables"][0]["image"]) > 500
    assert "没有检查" in out and "第 1 页" in out
    run("report", "--findings", tmp_path / "findings.json", "--out", tmp_path / "report.html")
    assert "PDF 里没有检查到的内容" in (tmp_path / "report.html").read_text(encoding="utf-8")


PLAIN = [["Group", "Patients", "Mean score", "P"], ["Control", "45", "3.12 ± 0.85", "0.806"], ["Treated", "44", "4.56 ± 1.02", "0.671"],
         ["Placebo", "46", "3.41 ± 0.90", "0.020"]]


def draw_plain(s, rows, xs, step=26):
    for row in rows:
        for x, cell in zip(xs, row):
            if cell:
                s.text(cell, x=x, y=s.y)
        s.y += step


def test_captioned_table_without_any_rules(tmp_path):
    """Word's plain table style: no lines at all, only the columns."""
    s = Sheet()
    s.para(BODY)
    s.text("Table 1 Scores of the three groups", step=26)
    draw_plain(s, PLAIN, [72, 190, 300, 420])
    s.text("Table 2 Adverse events", step=26)
    draw_plain(s, [["Type", "Cases", "Share (%)"], ["Nausea", "12", "30.0"], ["Rash", "17", "42.5"], ["Total", "40", "100.0"]], [72, 230, 380])
    s.para(BODY)
    path = s.save(tmp_path / "plain.pdf")
    assert tables_of(path) == [PLAIN, [["Type", "Cases", "Share (%)"], ["Nausea", "12", "30.0"], ["Rash", "17", "42.5"], ["Total", "40", "100.0"]]]
    assert not any("Placebo" in p for p in paragraphs_of(path))


@pytest.mark.parametrize("spoil", ["words", "column", "middle"])
def test_doubtful_table_without_rules_is_left_alone(tmp_path, spoil):
    rows = [list(r) for r in PLAIN]
    if spoil == "words":  # a table of descriptions
        rows = [[re.sub(r"[\d.±]+", "text", c) for c in r] for r in rows]
    s = Sheet()
    s.text("Table 1 Scores of the three groups", step=26)
    if spoil == "column":  # nothing lines up
        for i, row in enumerate(rows):
            draw_plain(s, [row], [72, 170 + 45 * i, 290 + 40 * i, 400 + 30 * i])
    elif spoil == "middle":  # a line across the columns: the rest would be lost without a word
        draw_plain(s, rows, [72, 190, 300, 420])
        s.text("The following groups were added after the protocol had been changed in the second year", step=26)
        draw_plain(s, rows[1:], [72, 190, 300, 420])
    else:
        draw_plain(s, rows, [72, 190, 300, 420])
    s.para(BODY)
    s.save(tmp_path / "plain.pdf")
    run("data", "--input", tmp_path / "plain.pdf", "--out", tmp_path / "f.json")
    info = json.loads((tmp_path / "f.json").read_text(encoding="utf-8"))["convertedFrom"]["pdf"]
    assert info["tablesRead"] == 0 and len(info["captionsWithoutTable"]) == 1


def test_sample_paper_gives_the_same_signals_as_pdf_and_as_word(tmp_path):
    """testdoc/clinical_paper.pdf is clinical_paper.docx exported by Microsoft Word."""
    found = []
    for name in ("clinical_paper.docx", "clinical_paper.pdf"):
        out = tmp_path / (name + ".json")
        run("data", "--input", os.path.join(HERE, "..", "testdoc", name), "--out", out)
        found.append(sorted((f["type"], f["severity"]) for f in json.loads(out.read_text(encoding="utf-8"))["findings"]))
    assert found[0] == found[1] and len(found[0]) >= 13


def test_lines_of_a_double_spaced_manuscript_are_joined(tmp_path):
    s = Sheet()
    for line in ("The study was carried out between January and June and we enrolled a total of", "120 patients, who were randomly assigned to two groups of the same size and then",
                 "Followed for one year."):
        s.text(line, size=12.8, step=30)
    assert any("total of 120 patients" in p for p in paragraphs_of(s.save(tmp_path / "double.pdf")))


def test_place_drops_every_file_name():
    assert geng_check.short_location("a.docx#表10行8; a.docx#表9行8") == "表10行8; 表9行8"


def test_chart_axes_are_not_a_table(tmp_path):
    s = Sheet()
    s.para(BODY)
    for i in range(5):
        s.rule(72, 420, s.y + 20 * i, 0.3)
        s.text(f"0.{i} 1.{i} 2.{i} 3.{i}", y=s.y + 20 * i + 12)
    s.y += 130
    s.text("Figure 1: Loss over time.")
    assert tables_of(s.save(tmp_path / "chart.pdf")) == []


@pytest.mark.parametrize("style", ["hanging", "spaced"])
def test_unnumbered_references_are_cut_into_entries(tmp_path, style):
    entries = [("Belrose, N.; and Cotterell, R. 2023. Perfect linear concept erasure in closed form for", "language models. In Advances in Neural Information Processing Systems."),
               ("Guo, C.; and Weinberger, K. 2017. On calibration of modern neural networks and their", "confidence. In International Conference on Machine Learning, 1321-1330."),
               ("Tham, Y.; and Cheng, C. 2014. Global prevalence of a disease and projections of its", "burden through 2040. Ophthalmology, 121(11): 2081-2090."),
               ("Wang, X.; and Summers, R. 2017. A hospital-scale database and benchmarks for weakly", "supervised classification. In CVPR, 2097-2106.")]
    s = Sheet()
    s.para(BODY)
    s.text("References", size=13, step=20)
    for first, second in entries:
        s.text(first)
        s.text(second, x=82 if style == "hanging" else 72)
        s.y += 0 if style == "hanging" else 4
    s.y += 20
    s.text("A Proofs", size=14, step=20)
    s.para("The proof follows from Table 7 by induction on the number of samples in the set.")
    path = s.save(tmp_path / "refs.pdf")
    pdf_source.convert(path, str(tmp_path / "refs.docx"))
    info = geng_check.load_reference_info(str(tmp_path / "refs.docx"))
    assert [e["text"][:6] for e in info["entries"]] == ["Belros", "Guo, C", "Tham, ", "Wang, "]
    assert "The proof follows" in info["bodyText"] and "Ophthalmology" not in info["bodyText"]
    years = [e["year"] for e in reference_audit.audit_references(info["entries"], info["bodyText"], "x")[1]["entries"]]
    assert years == [2023, 2017, 2014, 2017]


def test_caption_and_sentence_about_a_figure():
    assert pdf_source._is_table_caption("Table 3: Results")
    assert pdf_source._is_table_caption("TABLE IV\nRESULTS")
    assert pdf_source._is_table_caption("表3 消融实验结果")
    assert not pdf_source._is_table_caption("Table 3 shows the results")
    assert not pdf_source._is_table_caption("表3给出了消融实验的结果。")


# ---------------------------------------------------------------------------
# files that cannot be read
# ---------------------------------------------------------------------------

def test_scan_password_and_damage_are_refused_with_a_reason(tmp_path):
    scan = fitz.open()
    for _ in range(2):
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 280), 0)
        pix.clear_with(230)
        scan.new_page().insert_image(fitz.Rect(0, 0, 595, 842), pixmap=pix)
    scan.save(tmp_path / "scan.pdf")
    assert "文字层" in run("data", "--input", tmp_path / "scan.pdf", "--out", tmp_path / "f.json", ok=False)
    make_paper(tmp_path / "open.pdf")
    locked = fitz.open(tmp_path / "open.pdf")
    locked.save(tmp_path / "locked.pdf", encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    assert "密码" in run("data", "--input", tmp_path / "locked.pdf", "--out", tmp_path / "f.json", ok=False)
    (tmp_path / "broken.pdf").write_bytes(b"not a pdf at all")
    assert "broken.pdf" in run("data", "--input", tmp_path / "broken.pdf", "--out", tmp_path / "f.json", ok=False)
    assert not (tmp_path / "f.json").exists()


def test_missing_pymupdf_says_what_to_install(monkeypatch, tmp_path):
    make_paper(tmp_path / "paper.pdf")
    monkeypatch.setitem(sys.modules, "fitz", None)
    monkeypatch.setitem(sys.modules, "pymupdf", None)
    with pytest.raises(SystemExit) as error:
        geng_check.readable_input(str(tmp_path / "paper.pdf"), str(tmp_path / "out"))
    assert "pymupdf" in str(error.value).lower()


# ---------------------------------------------------------------------------
# report and annotated copy
# ---------------------------------------------------------------------------

def test_annotated_pdf_marks_the_right_words(tmp_path):
    pytest.importorskip("docx")
    path = make_paper(tmp_path / "paper.pdf")
    before = open(path, "rb").read()
    out = run("data", "--input", path, "--out", tmp_path / "findings.json")
    data = json.loads((tmp_path / "findings.json").read_text(encoding="utf-8"))
    assert "读出 1 张表" in out and data["convertedFrom"]["name"] == "paper.pdf" and "wordMap" not in data["convertedFrom"]
    assert all(f["page"] == 1 for f in data["findings"])
    metric = next(f for f in data["findings"] if f["type"] == "metric_inconsistent")
    p_value = next(f for f in data["findings"] if f["type"] == "reported_p_inconsistent")
    skipped = [f for f in data["findings"] if f["id"] not in (metric["id"], p_value["id"])]
    (tmp_path / "verdicts.json").write_text(json.dumps({"verdicts": [{"id": f["id"], "verdict": "可解释"} for f in skipped]}), encoding="utf-8")
    out = run("report", "--findings", tmp_path / "findings.json", "--verdicts", tmp_path / "verdicts.json", "--out", tmp_path / "report.html")
    assert "批注版 PDF" in out
    assert open(path, "rb").read() == before
    html = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "PDF 第 1 页" in html and "原文 Table 1" in html and "转成 .docx" not in html
    page = fitz.open(tmp_path / "paper.geng-comments.pdf")[0]
    marks = {mark.info["content"]: " ".join(w[4] for w in page.get_text("words", clip=mark.rect)) for mark in page.annots()}
    assert len(marks) == 2
    assert any(metric["id"] in k and text == "Ours" for k, text in marks.items()), marks  # the row, as in the Word copy
    assert any(p_value["id"] in k and "t(38)" in text for k, text in marks.items())


def test_signals_on_one_spot_share_one_mark(tmp_path):
    pytest.importorskip("docx")
    import pdf_comments
    path = make_paper(tmp_path / "paper.pdf")
    findings = [{"id": f"data-000{i}", "type": "x", "severity": s, "location": "p#表1行5列5", "explanation": f"note {i}", "stat": {}}
                for i, s in enumerate(("low", "high"), 1)] + [{"id": "data-0003", "type": "y", "severity": "info", "location": "p#全文", "explanation": "whole", "stat": {}}]
    result = pdf_comments.annotate_pdf(path, {"findings": findings}, {}, str(tmp_path / "out.pdf"))
    assert result["comments"] == 3 and result["sourceUnchanged"] and not result["unplaced"]
    page = fitz.open(tmp_path / "out.pdf")[0]  # the marks die with the page object
    marks = list(page.annots())
    assert len(marks) == 2
    shared = next(m for m in marks if m.type[1] == "Highlight")
    assert "note 1" in shared.info["content"] and "note 2" in shared.info["content"]
    assert [round(v, 2) for v in shared.colors["stroke"]] == [round(v, 2) for v in pdf_comments.COLORS["high"]]


def test_findings_of_a_word_file_do_not_go_on_a_pdf(tmp_path):
    docx = pytest.importorskip("docx")
    doc = docx.Document()
    doc.add_paragraph("The groups differ (t(38) = 2.10, p = 0.012).")
    doc.save(tmp_path / "paper.docx")
    run("data", "--input", tmp_path / "paper.docx", "--out", tmp_path / "findings.json")
    make_paper(tmp_path / "other.pdf")
    out = run("report", "--findings", tmp_path / "findings.json", "--out", tmp_path / "report.html", "--input", tmp_path / "other.pdf")
    assert "没有写批注版 PDF" in out and not (tmp_path / "other.geng-comments.pdf").exists()


# ---------------------------------------------------------------------------
# pictures
# ---------------------------------------------------------------------------

def test_pictures_reuse_logo_and_vector_figure(tmp_path):
    image = pytest.importorskip("PIL.Image")
    image.effect_noise((300, 200), 70).convert("RGB").save(tmp_path / "blot.png")
    image.effect_noise((120, 60), 40).convert("RGB").save(tmp_path / "logo.png")
    s = Sheet()
    logo = blot = 0
    for page in range(5):
        if page:
            s.new_page()
        logo = s.page.insert_image(fitz.Rect(500, 20, 560, 50), filename=str(tmp_path / "logo.png") if not logo else None, xref=logo)
        s.para(BODY)
        if page in (1, 3):
            blot = s.page.insert_image(fitz.Rect(100, 200, 400, 400), filename=str(tmp_path / "blot.png") if not blot else None, xref=blot)
            s.text(f"Figure {page}: Western blot of group {page}.", y=415)
        if page == 4:
            for i in range(12):
                s.page.draw_rect(fitz.Rect(120 + 20 * i, 380 - 12 * i, 134 + 20 * i, 380), fill=(0.2, 0.4, 0.7))
            s.rule(110, 370, 380)
            s.text("Figure 4: Bars.", y=400)
    s.save(tmp_path / "pictures.pdf")
    out = run("images", "--input", tmp_path / "pictures.pdf", "--out-dir", tmp_path / "images")
    manifest = json.loads((tmp_path / "images" / "manifest.json").read_text(encoding="utf-8"))
    raster = [i for i in manifest["images"] if not i.get("rendered")]
    vector = [i for i in manifest["images"] if i.get("rendered") == "vector"]
    assert len(raster) == 1 and raster[0]["references"] == 2 and raster[0]["page"] == 2 and "group 1" in raster[0]["refContext"]
    assert len(vector) == 1 and vector[0]["page"] == 5 and vector[0]["refContext"].startswith("Figure 4")
    assert manifest["skippedImages"] == 5 and "跳过 5 处" in out
    assert manifest["reusedImages"][0]["references"] == 2


# ---------------------------------------------------------------------------
# false positives that the comparison of PDF and LaTeX brought to light; Word papers had them too
# ---------------------------------------------------------------------------

def types_of(findings):
    return [f["type"] for f in findings]


def test_paper_number_is_not_a_year():
    entry = "Jane Doe and John Roe. Blobs for parallel reconstruction. In Annual Meeting of the Society, number 1911. ISMRM, 2024."
    assert reference_audit.parse_reference(entry)["year"] == 2024


def test_page_range_is_not_a_year():
    for entry, year in (("Hadidi N, Feghhi E. Spurious alignment. Neural Comput. 2022 Dec;53(4):2019–2045.", 2022),
                        ("Tham, Y.; and Cheng, C. 2014. Global prevalence. Ophthalmology, 121(11): 2081–2090.", 2014),
                        ("Smith J. A study of 2D shapes. J Test. 2021;12:2030-2041.", 2021)):
        findings, dossier = reference_audit.audit_references([{"text": entry}], "", "x")
        assert dossier["entries"][0]["year"] == year and "reference_year_implausible" not in types_of(findings)


def test_citation_ranges_and_citations_in_tables_count():
    entries = [f"[{i}] Author {i}. Title {i}." for i in range(1, 7)]
    body = "Earlier work [1]–[4] covers this."
    assert types_of(refs_check.check_numeric_citations(body, entries, "x")) == ["reference_never_cited"]
    assert refs_check.check_numeric_citations(body, entries, "x")[0]["stat"]["entries"] == [5, 6]
    assert refs_check.check_numeric_citations(body, entries, "x", table_text="HANet [5] | 0.91\nEGAFNet [6] | 0.93") == []


def test_appendix_after_the_references_is_checked_but_thanks_are_not():
    text = "正文见表1。\n参考文献\n[1] 张三. 题目[J]. 刊名, 2020.\n附录A 补充结果\n表5 补充实验\n致谢\n感谢 2019 级同学\n攻读学位期间发表的论文\n[1] 某文, 2021."
    body, entries = refs_check.split_plain_references(text)
    assert entries == ["[1] 张三. 题目[J]. 刊名, 2020."]
    assert "表5 补充实验" in body and "2019 级" not in body and "2021" not in body


def test_long_captions_and_sentences_about_figures():
    long_note = "Mean and standard deviation over five seeds; higher is better. " * 5
    text = "\n".join(["As Figure 1 and Fig 2 show, it works. See Table 1.", "Figure 1: Overview. " + long_note, "Fig 2. Details. " + long_note, "Table 1 Long-tail entities against head entities. " + long_note,
                      "Fig. 2b is the ratio of the two."])
    assert numbering_check.check_text_numbering(text, "x") == []
    twins = "\n".join(["Figures 1 and 2 agree.", "Figure 1: Boxplots of the estimated score at three years on the test sets for the first cohort with thirty per cent missing values, MAR",
                       "Figure 2: Boxplots of the estimated score at three years on the test sets for the first cohort with thirty per cent missing values, MNAR"])
    assert numbering_check.check_text_numbering(twins, "x") == []


def test_methods_listed_again_for_a_second_dataset_are_compared_within_it(tmp_path):
    docx = pytest.importorskip("docx")
    doc = docx.Document()
    doc.add_paragraph("Table 1. PSNR on two recordings.")
    rows = [("Method", "PSNR"), ("OursNet (ours)", "33.90"), ("w/o nodes", "31.23"), ("w/o refiner", "33.04"), ("OursNet (ours)", "26.10"), ("w/o nodes", "22.59"), ("w/o refiner", "25.70")]
    table = doc.add_table(len(rows), 2)
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            table.cell(r, c).paragraphs[0].add_run(cell).bold = c == 1 and r in (1, 4)
    doc.save(tmp_path / "blocks.docx")
    assert "best_marked_not_best" not in types_of(geng_check.analyze(str(tmp_path / "blocks.docx"))["findings"])


def test_pnas_nexus_is_not_pnas():
    assert reference_audit.venue_brand("PNAS Nexus")[0] is None
    assert reference_audit.venue_brand("PNAS")[0] == "PNAS"


def test_version():
    assert geng_check.TOOL_VERSION == "1.11.0"
