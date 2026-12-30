"""v1.12: `cross`, several papers compared with each other."""

import json
import os
import random
import sys
import zipfile
from xml.sax.saxutils import escape

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import cross_check as c  # noqa: E402
import cross_report  # noqa: E402
import geng_check as g  # noqa: E402

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def write_docx(path, blocks, media=()):
    """blocks: strings are paragraphs, lists of rows are tables; media: [(name, bytes)] each inserted once."""
    def para(text):
        return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'

    body = []
    for b in blocks:
        if isinstance(b, str):
            body.append(para(b))
        else:
            body.append("<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{para(x)}</w:tc>" for x in row) + "</w:tr>" for row in b) + "</w:tbl>")
    rels = []
    for i, (name, _data) in enumerate(media, 1):
        body.append(f'<w:p><w:r><w:drawing><a:blip xmlns:a="urn:a" r:embed="rId{i}"/></w:drawing></w:r></w:p>')
        rels.append(f'<Relationship Id="rId{i}" Type="{R}/image" Target="media/{name}"/>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}" xmlns:r="{R}"><w:body>{"".join(body)}</w:body></w:document>')
        z.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(rels)}</Relationships>')
        for name, data in media:
            z.writestr(f"word/media/{name}", data)
    return str(path)


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["geng_check.py", *map(str, args)])
    g.main()


def cross(monkeypatch, tmp_path, *papers, images=False):
    out = tmp_path / "cross.json"
    run(monkeypatch, "cross", *papers, "--out", out, *([] if images else ["--no-images"]))
    return json.loads(out.read_text(encoding="utf-8"))


MODEL = ["12.37", "45.82", "103.6", "8.914", "27.45"]
ROWS = ["TNF-α", "IL-6", "ALT", "MDA", "SOD"]


def table(head, *columns, rows=ROWS):
    return [["指标", *head]] + [[r, *(col[i] for col in columns)] for i, r in enumerate(rows)]


def table_signals(data):
    return [f for f in data["findings"] if f["type"] == "cross_table_overlap"]


# --- tables ---------------------------------------------------------------------------


def test_same_numbers_under_another_group_name_are_high(monkeypatch, tmp_path):
    a = write_docx(tmp_path / "a.docx", ["论文甲", table(["正常组", "模型组"], ["5.21", "11.03", "38.7", "3.122", "61.38"], MODEL)])
    b = write_docx(tmp_path / "b.docx", ["论文乙", table(["对照组", "高剂量组"], ["6.18", "13.77", "41.9", "2.874", "58.06"], MODEL)])
    data = cross(monkeypatch, tmp_path, a, b)
    (f,) = table_signals(data)
    assert (f["severity"], f["stat"]["relation"], f["stat"]["sharedValues"], f["papers"]) == ("high", "different", 5, [1, 2])
    (x,) = f["stat"]["examples"]
    assert (x["labelA"], x["labelB"], x["values"], x["itemsA"]) == ("模型组", "高剂量组", MODEL, ROWS)
    assert "a.docx" in f["location"] and "b.docx" in f["location"] and f["id"] == "cross-0001"


def test_a_column_that_became_a_row_is_found(monkeypatch, tmp_path):
    a = write_docx(tmp_path / "a.docx", [table(["正常组", "模型组"], ["5.21", "11.03", "38.7", "3.122", "61.38"], MODEL)])
    b = write_docx(tmp_path / "b.docx", [[["细胞系", "A549", "H1299", "HeLa", "MCF-7", "U2OS"], ["化合物 9", *MODEL], ["化合物 12", "3.32", "9.41", "77.5", "6.118", "19.03"]]])
    (f,) = table_signals(cross(monkeypatch, tmp_path, a, b))
    assert f["severity"] == "high"
    assert (f["stat"]["examples"][0]["placeA"], f["stat"]["examples"][0]["placeB"]) == ("第 3 列", "第 2 行")


def test_same_labels_are_medium_and_low_once_one_paper_cites_the_other(monkeypatch, tmp_path):
    title = "黄芩苷对脂多糖诱导小鼠急性肺损伤的保护作用"
    normal = ["5.21", "11.03", "38.7", "3.122", "61.38"]
    a = write_docx(tmp_path / "a.docx", [title, table(["正常组", "模型组 (n = 10)"], normal, MODEL)])
    b = write_docx(tmp_path / "b.docx", ["另一篇", table(["正常组", "模型组"], normal, MODEL)])
    (f,) = table_signals(cross(monkeypatch, tmp_path, a, b))
    assert (f["severity"], f["stat"]["relation"]) == ("medium", "same")
    b = write_docx(tmp_path / "b2.docx", ["另一篇", table(["正常组", "模型组"], normal, MODEL), "参考文献", f"[1] 张三, 李四. {title}[J]. 中国药理学通报, 2024, 40(3): 11-18."])
    data = cross(monkeypatch, tmp_path, a, b)
    assert data["pairs"][0]["cites"] == [False, True]
    assert table_signals(data)[0]["severity"] == "low"


def test_standard_deviations_alone_are_compared_too(monkeypatch, tmp_path):
    sd = ["1.237", "4.582", "0.361", "0.891"]
    rows = ROWS[:4]
    a = write_docx(tmp_path / "a.docx", [table(["模型组"], [f"{m} ± {s}" for m, s in zip(["12.351", "45.822", "10.334", "8.914"], sd)], rows=rows)])
    b = write_docx(tmp_path / "b.docx", [table(["给药组"], [f"{m} ± {s}" for m, s in zip(["10.127", "39.418", "9.702", "7.365"], sd)], rows=rows)])
    (f,) = table_signals(cross(monkeypatch, tmp_path, a, b))
    assert "标准差" in f["stat"]["examples"][0]["placeA"] and f["stat"]["examples"][0]["values"] == sd


@pytest.mark.parametrize("values", [
    ["12.5", "25", "50", "100", "200"],          # doses
    ["298.15", "308.15", "318.15", "328.15"],    # temperatures
    ["1", "2", "0", "1", "3"],                   # small counts
    ["0.001", "0.01", "0.05", "0.001", "0.05"],  # rounded P values
])
def test_settings_and_simple_numbers_are_not_reported(monkeypatch, tmp_path, values):
    rows = ROWS[:len(values)]
    a = write_docx(tmp_path / "a.docx", [table(["x"], values, rows=rows)])
    b = write_docx(tmp_path / "b.docx", [table(["y"], values, rows=rows)])
    assert cross(monkeypatch, tmp_path, a, b)["findings"] == []


def test_cited_baselines_and_dataset_sizes_are_only_listed(monkeypatch, tmp_path):
    def comparison(ours):
        return [["Method", "Acc", "P", "R", "F1"], ["ResNet [3]", "91.24", "90.17", "89.68", "89.92"], ["ViT [7]", "93.51", "92.86", "92.13", "92.49"], ["Ours", *ours]]
    data_table = [["Dataset", "Nodes", "Edges", "Features"], ["Cora", "2708", "5429", "1433"], ["Citeseer", "3327", "4732", "3703"]]
    a = write_docx(tmp_path / "a.docx", [comparison(["95.12", "94.77", "94.31", "94.54"]), data_table])
    b = write_docx(tmp_path / "b.docx", [comparison(["96.03", "95.48", "95.22", "95.35"]), data_table])
    found = table_signals(cross(monkeypatch, tmp_path, a, b))
    assert sorted((f["severity"], f["stat"]["relation"]) for f in found) == [("info", "baseline"), ("info", "count")]


def test_ours_becomes_a_named_baseline(monkeypatch, tmp_path):
    a = write_docx(tmp_path / "a.docx", [[["方法", "Acc", "P", "R", "F1"], ["本文方法", "95.12", "94.77", "94.31", "94.54"]]])
    b = write_docx(tmp_path / "b.docx", [[["方法", "Acc", "P", "R", "F1"], ["FooNet", "95.12", "94.77", "94.31", "94.54"], ["本文方法", "96.03", "95.48", "95.22", "95.35"]]])
    (f,) = table_signals(cross(monkeypatch, tmp_path, a, b))
    assert (f["severity"], f["stat"]["relation"]) == ("medium", "renamed")


def test_chinese_and_english_labels_are_left_to_the_reader(monkeypatch, tmp_path):
    a = write_docx(tmp_path / "a.docx", [table(["模型组"], MODEL, rows=["肿瘤坏死因子", "白介素", "谷丙转氨酶", "丙二醛", "超氧化物歧化酶"])])
    b = write_docx(tmp_path / "b.docx", [[["Index", "Model group"]] + [[n, v] for n, v in zip(["TNF", "Interleukin", "Alanine", "Malondialdehyde", "Dismutase"], MODEL)]])
    (f,) = table_signals(cross(monkeypatch, tmp_path, a, b))
    assert (f["severity"], f["stat"]["relation"]) == ("medium", "unknown")


def test_labels():
    def same(a, b):
        return c.compare_labels(a, b, g.same_entity)
    assert same("模型组 (n = 10)", "模型组") and same("CAM++ [14]", "CAM++") and same("Control group", "control")
    assert same("t值", "t/χ²值") and same("统计值", "χ2") and same("t值", "模型组") is False
    assert same("模型组", "给药组") is False and same("Model 1", "Model 12") is False and same("A549", "H1299") is False
    assert same("对照组", "Control") is None and same("", "对照组") is None and same("Mean", "Control") is None


# --- text ------------------------------------------------------------------------------


def test_two_versions_of_one_manuscript(monkeypatch, tmp_path):
    body = [f"第{i}批样本在同样的条件下处理以后测量了各项指标并且记录了全部原始读数{i}。" for i in range(14)]
    t = table(["正常组", "模型组"], ["5.21", "11.03", "38.7", "3.122", "61.38"], MODEL)
    a = write_docx(tmp_path / "a.docx", [*body, t])
    b = write_docx(tmp_path / "b.docx", [*body[:12], "这一句是新写的，和另一份文件里的任何一句都不一样，用来占位。", t])
    data = cross(monkeypatch, tmp_path, a, b)
    assert data["pairs"][0]["sameManuscript"] and data["pairs"][0]["sharedSentences"] == 12
    assert [(f["severity"], f["stat"]["relation"]) for f in table_signals(data)] == [("info", "version")]


def test_latex_title_is_found_in_the_other_bibliography():
    titles = c.title_candidates("", r"\title[short]{A \textbf{Sparse} Attention Network\\ for Underwater Targets}")
    assert c.cites(titles, ["J. Doe. A sparse attention network for underwater targets. In Proc. X, 2025."])
    assert not c.cites(titles, ["J. Doe. Another attention network for underwater targets. In Proc. X, 2025."])
    assert not c.cites(c.title_candidates("Introduction\n摘要\n2025"), ["Introduction to algorithms, 摘要, 2025"])


# --- pictures --------------------------------------------------------------------------


def photo(seed, size=(420, 320)):
    image = pytest.importorskip("PIL.Image")
    draw_mod = pytest.importorskip("PIL.ImageDraw")
    blur = pytest.importorskip("PIL.ImageFilter")
    rng = random.Random(seed)
    im = image.new("L", size, 120)
    draw = draw_mod.Draw(im)
    for _ in range(260):
        x, y, r = rng.randrange(size[0]), rng.randrange(size[1]), rng.randrange(6, 34)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=rng.randrange(10, 230))
    return im.filter(blur.GaussianBlur(2)).convert("RGB")


def png(im):
    import io
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def test_pictures_across_papers(monkeypatch, tmp_path):
    image = pytest.importorskip("PIL.Image")
    one, two, three = photo(1), photo(2), photo(3)
    icon = png(one.resize((60, 45)))
    turned = one.transpose(image.Transpose.ROTATE_180).resize((640, 488))
    a = write_docx(tmp_path / "a.docx", ["甲"], media=[("image1.png", png(one)), ("image2.png", png(two)), ("image3.png", icon)])
    b = write_docx(tmp_path / "b.docx", ["乙"], media=[("image1.png", png(three)), ("image2.png", png(two)), ("image3.png", icon), ("image4.png", png(turned))])
    data = cross(monkeypatch, tmp_path, a, b, images=True)
    found = [f for f in data["findings"] if f["type"] == "cross_image_reuse"]
    assert sorted((f["severity"], f["stat"]["match"]) for f in found) == [("high", "similar"), ("medium", "identical")]
    similar = next(f for f in found if f["stat"]["match"] == "similar")
    assert similar["stat"]["transform"] == "rot180"
    assert [x["file"] for x in similar["stat"]["files"]] == ["image1.png", "image4.png"]
    assert os.path.isfile(os.path.join(data["imageDir"], similar["stat"]["preview"]))
    assert [p["images"] for p in data["papers"]] == [3, 4]

    page = tmp_path / "报告.html"
    verdicts = tmp_path / "v.json"
    verdicts.write_text(json.dumps({"verdicts": [{"id": similar["id"], "verdict": "确认问题", "comment": "旋转了 180° 的<同一张>照片"}], "overallAssessment": "先核对图片。"}, ensure_ascii=False), encoding="utf-8")
    run(monkeypatch, "report", "--findings", tmp_path / "cross.json", "--verdicts", verdicts, "--out", tmp_path / "报告.pdf")
    html = page.read_text(encoding="utf-8")
    assert "data:image/png;base64," in html and "旋转了 180° 的&lt;同一张&gt;照片" in html and "先核对图片。" in html
    assert "确认问题 1" in html and "未判读 1" in html


def chart(values, kind="line", size=(900, 600)):
    """Same axes and texts every time, only the data differ."""
    image = pytest.importorskip("PIL.Image")
    draw_mod = pytest.importorskip("PIL.ImageDraw")
    im = image.new("RGB", size, "white")
    draw = draw_mod.Draw(im)
    draw.rectangle((90, 40, 860, 520), outline="black", width=2)
    for k in range(6):
        draw.line((80, 40 + 96 * k, 90, 40 + 96 * k), fill="black", width=2)
        draw.text((50, 34 + 96 * k), str(100 - 20 * k), fill="black")
    draw.text((430, 560), "Time (days)", fill="black")
    step = 740 // len(values)
    points = [(110 + step * i, 520 - v * 4.8) for i, v in enumerate(values)]
    if kind == "line":
        draw.line(points, fill=(31, 119, 180), width=3)
    elif kind == "bar":
        for x, y in points:
            draw.rectangle((x, y, x + step * 0.6, 520), fill=(31, 119, 180))
    else:  # matrix: the shade of a cell is the value
        for i, v in enumerate(values):
            shade = 255 - int(v * 2)
            draw.rectangle((110 + step * i, 60, 110 + step * (i + 1), 500), fill=(shade, shade, 255), outline="black")
    return im


def saved_again(im, scale=0.6, margin=40):
    import io
    image = pytest.importorskip("PIL.Image")
    page = image.new("RGB", (im.width + 2 * margin, im.height + margin), "white")
    page.paste(im, (margin, margin // 2))
    out = io.BytesIO()
    page.resize((int(page.width * scale), int(page.height * scale))).save(out, "JPEG", quality=70)
    return out.getvalue()


@pytest.mark.parametrize("kind", ["line", "bar", "matrix"])
def test_a_chart_saved_again_is_found_and_other_data_in_the_same_axes_is_not(monkeypatch, tmp_path, kind):
    one, two = chart([12, 35, 41, 58, 66, 71, 80], kind), chart([15, 28, 47, 52, 69, 63, 88], kind)
    a = write_docx(tmp_path / "a.docx", ["甲"], media=[("image1.png", png(one))])
    b = write_docx(tmp_path / "b.docx", ["乙"], media=[("image1.jpg", saved_again(one)), ("image2.png", png(two))])
    data = cross(monkeypatch, tmp_path, a, b, images=True)
    (f,) = [f for f in data["findings"] if f["type"] == "cross_image_reuse"]
    assert (f["severity"], f["stat"]["match"]) == ("medium", "chart") and "重新保存" in f["explanation"]
    assert [x["file"] for x in f["stat"]["files"]] == ["image1.png", "image1.jpg"]
    assert os.path.isfile(os.path.join(data["imageDir"], f["stat"]["preview"]))


def test_dark_and_empty_pictures_are_not_charts():
    image = pytest.importorskip("PIL.Image")
    import image_similarity
    assert image_similarity.chart_print(image.new("L", (400, 300), 255)) is None
    assert image_similarity.chart_print(image.new("L", (400, 300), 20)) is None
    assert image_similarity.chart_print(chart([1, 50, 99]).convert("L")) is not None


def test_colour_bars_are_not_compared(tmp_path):
    image = pytest.importorskip("PIL.Image")
    import image_similarity
    bar = image.linear_gradient("L").resize((90, 700))
    assert image_similarity.is_colour_bar(bar) and image_similarity.is_colour_bar(bar.transpose(image.Transpose.ROTATE_90))
    assert not image_similarity.is_colour_bar(photo(4, (700, 90)).convert("L"))
    bar.save(tmp_path / "a.png")
    bar.transpose(image.Transpose.ROTATE_90).resize((900, 100)).save(tmp_path / "b.png")
    assert image_similarity.find_near_duplicates([str(tmp_path / "a.png"), str(tmp_path / "b.png")]) == []


def test_repeated_pictures_inside_one_paper_are_not_a_cross_signal(tmp_path):
    pytest.importorskip("PIL.Image")
    import image_similarity
    paths = []
    for name, seed in (("p1a.png", 1), ("p1b.png", 1), ("p2.png", 5)):
        photo(seed).save(tmp_path / name)
        paths.append(str(tmp_path / name))
    assert len(image_similarity.find_near_duplicates(paths)) == 1
    assert image_similarity.find_near_duplicates(paths, groups={paths[0]: 1, paths[1]: 1, paths[2]: 2}) == []


# --- command line ------------------------------------------------------------------------


def test_a_folder_of_papers_and_what_is_left_out(monkeypatch, tmp_path, capsys):
    folder = tmp_path / "论文"
    folder.mkdir()
    for i, name in enumerate(["a.docx", "b.docx", "a.converted.docx", "b.geng-comments.docx", "~$a.docx"]):
        write_docx(folder / name, [f"第 {i} 份"])
    (folder / "说明.txt").write_text("x", encoding="utf-8")
    names = [os.path.basename(p) for p in g.cross_inputs([str(folder)])]
    assert names == ["a.docx", "b.docx"]
    (tmp_path / "c.docx").write_bytes((folder / "a.docx").read_bytes())
    assert len(g.cross_inputs([str(folder), str(tmp_path / "c.docx")])) == 2
    assert "只算一篇" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="两篇以上"):
        g.cross_inputs([str(folder / "a.docx")])
    with pytest.raises(SystemExit, match="找不到文件"):
        g.cross_inputs([str(tmp_path / "none.docx"), str(folder / "a.docx")])


def test_latex_folder_counts_as_one_paper(monkeypatch, tmp_path):
    rows = r" \\ ".join(f"{r} & {v}" for r, v in zip(ROWS, MODEL))
    for name, head in (("p1", "Model"), ("p2", "Treated")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "main.tex").write_text(
            "\\documentclass{article}\\begin{document}\\begin{table}\\caption{x}\\begin{tabular}{ll} Item & %s \\\\ %s \\\\ \\end{tabular}\\end{table}\\end{document}" % (head, rows), encoding="utf-8")
    data = cross(monkeypatch, tmp_path, tmp_path / "p1", tmp_path / "p2")
    assert [p["name"] for p in data["papers"]] == ["p1", "p2"]
    assert [f["severity"] for f in table_signals(data)] == ["high"]


def test_report_without_signals_and_with_long_runs(monkeypatch, tmp_path):
    a = write_docx(tmp_path / "a.docx", ["甲", table(["x"], MODEL)])
    b = write_docx(tmp_path / "b.docx", ["乙", table(["y"], ["1.11", "9.27", "33.4", "0.517", "80.06"])])
    cross(monkeypatch, tmp_path, a, b)
    run(monkeypatch, "report", "--findings", tmp_path / "cross.json", "--out", tmp_path / "r.html")
    html = (tmp_path / "r.html").read_text(encoding="utf-8")
    assert "没有发现两篇之间重复的数据或图片" in html and "没有需要复核的信号" in html
    x = {"values": [f"{i}.37" for i in range(14)], "placeA": "第 2 列", "placeB": "第 3 列", "labelA": "<b>", "labelB": "", "itemsA": [""] * 14, "itemsB": [""] * 14}
    twin = cross_report._twin(x, "论文 1", "论文 2", g._h)
    assert "还有 4 个" in twin and "&lt;b&gt;" in twin


def test_sample_papers(monkeypatch, tmp_path):
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "testdoc", "cross")
    pytest.importorskip("PIL.Image")
    data = cross(monkeypatch, tmp_path, folder, images=True)
    assert [p["name"] for p in data["papers"]] == ["liver.docx", "lung.docx"] and data["pairs"][0]["sharedSentences"] == 0
    assert [(f["severity"], f["stat"].get("match") or f["stat"]["relation"]) for f in data["findings"]] == [("high", "similar"), ("high", "different"), ("medium", "chart")]
    photo, numbers, chart = data["findings"]
    assert photo["stat"]["transform"] == "rot180" and [x["context"][:3] for x in photo["stat"]["files"]] == ["图 1", "图 1"]
    assert numbers["stat"]["sharedValues"] == 10 and "生存曲线" in chart["stat"]["files"][1]["context"]
    run(monkeypatch, "report", "--findings", tmp_path / "cross.json", "--out", tmp_path / "r.html")
    html = (tmp_path / "r.html").read_text(encoding="utf-8")
    assert html.count("data:image/png") == 2 and "两张原图相差：旋转 180°" in html and "论文 2：图 1 模型组小鼠肺组织" in html


def test_titles_of_pictures_in_a_word_file(tmp_path):
    docx = pytest.importorskip("docx")
    from PIL import Image
    pics = []
    for i in range(4):
        Image.new("RGB", (60 + i, 60), (40 * i, 90, 120)).save(tmp_path / f"{i}.png")
        pics.append(str(tmp_path / f"{i}.png"))
    doc = docx.Document()
    for i, text in ((0, "(a) 对照组"), (1, "图 1 两组比较"), (2, "这一段是正文，" * 12), (0, "Figure 2. Reused"), (3, "")):
        doc.add_picture(pics[i])
        doc.add_paragraph(text)
    doc.save(str(tmp_path / "x.docx"))
    items = {i["width"]: i for i in g.run_image_extraction(str(tmp_path / "x.docx"), str(tmp_path / "out"), near_duplicates=False)["images"]}
    assert items[60]["refContext"] == "图 1 两组比较" == items[61]["refContext"] and items[60]["otherContexts"] == ["Figure 2. Reused"]
    assert not any("refContext" in items[w] for w in (62, 63))


def test_version():
    assert g.TOOL_VERSION == "1.12.0"
