# -*- coding: utf-8 -*-
"""v1.5 reference audit: impossible years/pages, DOI format and prefix, arXiv ids, author-year citations."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import reference_audit as ra  # noqa: E402

TODAY = datetime.date(2026, 12, 8)
SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "geng_check.py")


def _audit(refs, body="", today=TODAY):
    return ra.audit_references([{"text": r, "doi": ""} for r in refs], body, "p.docx", today=today)


def _types(findings):
    return sorted(f["type"] for f in findings)


GENUINE = [
    "[1] He K, Zhang X, Ren S, et al. Deep residual learning for image recognition[C]//Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition. 2016: 770-778.",
    "[2] LeCun Y, Bengio Y, Hinton G. Deep learning[J]. Nature, 2015, 521(7553): 436-444. DOI: 10.1038/nature14539.",
    "[3] 周志华. 机器学习[M]. 北京: 清华大学出版社, 2016.",
    "[4] Krizhevsky A, Sutskever I, Hinton G E. ImageNet classification with deep convolutional neural networks[J]. Communications of the ACM, 2017, 60(6): 84-90. doi:10.1145/3065386",
    "[5] Ren S, He K, Girshick R, et al. Faster R-CNN[J]. IEEE Transactions on Pattern Analysis and Machine Intelligence, 2017, 39(6): 1137-1149. DOI: 10.1109/TPAMI.2016.2577031.",
    "[6] Kingma D P, Ba J. Adam: A method for stochastic optimization[J]. arXiv preprint arXiv:1412.6980, 2014.",
    "[7] Brown T, Mann B, Ryder N, et al. Language models are few-shot learners. Adv Neural Inf Process Syst. 2020;33:1877-901.",
    "[8] Smith, J. A., & Lee, B. (2019). Sleep and memory consolidation. Frontiers in Psychology, 10, 1234. https://doi.org/10.3389/fpsyg.2019.01234",
    "[9] Zhang, Y., Wang, L., & Li, H. (2023). Remote sensing of urban heat islands. Remote Sensing, 15(3), 812. https://doi.org/10.3390/rs15030812",
    "[10] 王飞跃. 平行系统方法与复杂系统的管理和控制[J]. 控制与决策, 2004, 19(5): 485-489.",
    "[11] Wang X, Chen Y. Something accepted[J]. Journal of X, 2027, in press.",
    "[12] Hochreiter S, Schmidhuber J. Long short-term memory[J]. Neural Computation, 1997, 9(8): 1735-1780.",
]


def test_parse_common_styles():
    gbt = ra.parse_reference(GENUINE[1])
    assert (gbt["year"], gbt["venue"], gbt["pages"], gbt["doi"], gbt["volume"], gbt["issue"]) == (2015, "Nature", "436-444", "10.1038/nature14539", "521", "7553")
    assert gbt["authors"] == ["LeCun Y", "Bengio Y", "Hinton G"] and gbt["title"] == "Deep learning"
    apa = ra.parse_reference(GENUINE[7])
    assert apa["year"] == 2019 and apa["venue"] == "Frontiers in Psychology" and apa["doi"] == "10.3389/fpsyg.2019.01234"
    vancouver = ra.parse_reference(GENUINE[6])
    assert vancouver["year"] == 2020 and vancouver["venue"] == "Adv Neural Inf Process Syst" and vancouver["title"] == "Language models are few-shot learners"
    ieee = ra.parse_reference('[4] K. He, X. Zhang, S. Ren, and J. Sun, "Deep residual learning for image recognition," in Proc. IEEE Conf. Comput. Vis. Pattern Recognit., 2016, pp. 770-778.')
    assert ieee["authors"] == ["K. He", "X. Zhang", "S. Ren", "J. Sun"] and ieee["year"] == 2016 and ieee["venue"].startswith("Proc. IEEE")
    zh = ra.parse_reference(GENUINE[2])
    assert zh["lang"] == "zh" and zh["authors"] == ["周志华"] and zh["typeCode"] == "M" and zh["year"] == 2016


def test_genuine_references_give_no_findings():
    body = "He et al. (2016) 提出残差网络。LeCun et al. (2015) 综述了深度学习 (Kingma and Ba, 2014; Brown et al., 2020)。周志华（2016）。"
    findings, dossier = _audit(GENUINE, body)
    assert findings == []
    assert dossier["parsedCount"] == len(GENUINE)


def test_year_pages_doi_and_arxiv_signals_each_with_a_clean_twin():
    bad = [
        "[1] Smith J, Johnson A. Deep learning for outcome prediction[J]. IEEE Transactions on Medical Imaging, 2020, 39(4): 1123-1135. doi:10.1016/j.media.2020.101693",
        "[2] 张伟, 王芳. 临床疗效预测研究[J]. 中华医学杂志, 2028, 103(12): 945-1001.",
        "[3] 刘洋. 某方法研究[J]. 计算机学报, 2021, 44(2): 945-901.",
        "[4] Wang L, Li M. A study of something. arXiv:2305.12345, 2021.",
        "[5] Lee K. Another study[J]. Pattern Recognition, 2022, 120: 108-120. DOI: 10.1016/ j.patcog",
        "[6] Chen R. Impossible preprint. arXiv:2313.01234, 2023.",
    ]
    findings, dossier = _audit(bad)
    by_entry = {}
    for f in findings:
        by_entry.setdefault(f["location"].split("第")[-1], []).append(f["type"])
    assert by_entry["1条"] == ["reference_doi_publisher_mismatch"]
    assert by_entry["2条"] == ["reference_year_implausible"]
    assert by_entry["3条"] == ["reference_pages_implausible"]
    assert by_entry["4条"] == ["reference_arxiv_inconsistent"]
    assert by_entry["5条"] == ["reference_doi_malformed"]
    assert by_entry["6条"] == ["reference_arxiv_inconsistent"]
    assert next(f for f in findings if "6条" in f["location"])["stat"]["impossibleId"] is True
    clean = [
        "[1] Smith J, Johnson A. Deep learning for outcome prediction[J]. IEEE Transactions on Medical Imaging, 2020, 39(4): 1123-1135. doi:10.1109/TMI.2020.2971234",
        "[2] 张伟, 王芳. 临床疗效预测研究[J]. 中华医学杂志, 2026, 103(12): 945-1001.",
        "[3] 刘洋. 某方法研究[J]. 计算机学报, 2021, 44(2): 945-91.",
        "[4] Wang L, Li M. A study of something. arXiv:2305.12345, 2023.",
        "[5] Lee K. Another study[J]. Pattern Recognition, 2022, 120: 108-120. DOI: 10.1016/j.patcog.2021.108120",
        "[6] Chen R. Possible preprint. arXiv:2312.01234, 2023.",
    ]
    assert _audit(clean)[0] == []
    # the same entry is fine once 'today' has moved on
    assert _audit([bad[1]], today=datetime.date(2028, 3, 1))[0] == []
    assert dossier["entries"][1]["signals"] == ["reference_year_implausible"]


def test_author_year_checks():
    refs = [
        "[1] Smith J, Johnson A. Title one[J]. Journal A, 2020, 1(1): 1-10.",
        "[2] Wang L, Li M. Title two[J]. Journal B, 2019, 2(1): 11-20.",
        "[3] Brown K. Title three[J]. Journal C, 2018, 3(1): 21-30.",
        "[4] Garcia P, Lopez Q. Title four[J]. Journal D, 2017, 4(1): 31-40.",
        "[5] 张三, 李四. 标题五[J]. 期刊E, 2016, 5(1): 41-50.",
    ]
    body = ("Smith et al. (2021) found X. Prior work (Wang and Li, 2019; Brown, 2018) agrees. "
            "Garcia and Lopez (2017) disagree. 张三等（2016）提出了方法。Miller et al. (2015) reported Y.")
    findings, dossier = _audit(refs, body)
    types = {f["type"]: f for f in findings}
    assert set(types) == {"citation_year_mismatch", "author_year_citation_unmatched"}
    assert [c["citation"] for c in types["citation_year_mismatch"]["stat"]["citations"]] == ["Smith (2021)"]
    assert [c["citation"] for c in types["author_year_citation_unmatched"]["stat"]["citations"]] == ["Miller (2015)"]
    assert dossier["authorYearDocument"] is True
    # Table 2 (2021), months and a numeric-style paper do not count as author-year citations
    assert ra.find_author_year_citations("See Table (2021) and January (2020).") == []
    numeric_body = "Miller et al. (2015) reported Y [1]."
    findings, dossier = _audit(refs, numeric_body)
    assert findings == [] and dossier["authorYearDocument"] is False


def test_dossier_priority_links_and_citing_sentences():
    refs = [
        "[1] Smith J, Johnson A, Williams B. Fabricated study[J]. Journal of Things, 2027, 5(1): 30-20.",
        "[2] Real A. Real study[J]. Nature, 2015, 521(7553): 436-444. DOI: 10.1038/nature14539.",
    ]
    body = "如文献[1]所述，该方法有效。另见[1-2]。"
    _f, dossier = _audit(refs, body)
    first, second = dossier["entries"]
    assert first["priorityRank"] == 1 and first["priority"] > second["priority"]
    assert first["stockNames"] is True and first["verifyFirst"] is True
    assert len(first["citedIn"]) == 2 and "如文献[1]所述" in first["citedIn"][0]
    assert second["retrieval"]["doi"] == "https://doi.org/10.1038/nature14539"
    assert "scholar.google.com" in first["retrieval"]["scholar"]
    assert not any(k.startswith("_") for k in first)


def _docx(path, paragraphs):
    body = "".join('<w:p><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % p for p in paragraphs)
    doc = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           "<w:body>%s</w:body></w:document>" % body)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", doc)


def test_cli_writes_references_dossier_with_fixed_today():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "p.docx")
        _docx(path, ["引言", "已有研究表明该方法有效[1]。", "参考文献",
                     "[1] 张伟, 王芳. 临床疗效预测研究[J]. 中华医学杂志, 2027, 103(12): 945-1001."])
        out = os.path.join(d, "findings.json")
        run = lambda today: subprocess.run([sys.executable, SCRIPT, "data", "--input", path, "--out", out, "--today", today],  # noqa: E731
                                           capture_output=True, text=True, encoding="utf-8")
        assert run("2026-12-08").returncode == 0
        data = json.load(open(out, encoding="utf-8"))
        assert [f["type"] for f in data["findings"]] == ["reference_year_implausible"]
        dossier = json.load(open(os.path.join(d, "findings.references.json"), encoding="utf-8"))
        assert dossier["entries"][0]["findingIds"] == [data["findings"][0]["id"]]
        assert dossier["entries"][0]["citedIn"] == ["已有研究表明该方法有效[1]。"]
        assert run("2027-06-01").returncode == 0
        assert json.load(open(out, encoding="utf-8"))["findings"] == []
        assert run("12/08/2026").returncode != 0
