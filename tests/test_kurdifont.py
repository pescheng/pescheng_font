"""Automatic tests:  python -m pytest tests"""
import io
import os
import zipfile

import pytest
from fontTools.ttLib import TTFont

from kurdifont import ConversionError, Options, convert
from kurdifont.legacy import convert_docx, convert_text
from kurdifont.preview import bidi_runs

HERE = os.path.dirname(__file__)
TAJAWAL = os.path.join(HERE, "fonts", "Tajawal-Regular.ttf")
KURDISH = "پچژڤڕڵۆێەیکگھ"


def shape(path, text, lang="ckb"):
    hb = pytest.importorskip("uharfbuzz")
    face = hb.Face(hb.Blob.from_file_path(path))
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    buf.language = lang
    hb.shape(hb.Font(face), buf, {})
    order = TTFont(path, lazy=True).getGlyphOrder()
    return [order[i.codepoint] for i in buf.glyph_infos]


@pytest.fixture(scope="module")
def converted(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("out") / "TajawalKurdish-Regular.ttf")
    rep = convert(TAJAWAL, out, Options(), log=lambda *a: None)
    return out, rep


def test_all_kurdish_letters_present(converted):
    out, rep = converted
    cmap = TTFont(out).getBestCmap()
    assert all(ord(c) in cmap for c in KURDISH)
    assert rep.new_glyph_count > 30


def test_self_test_passes(converted):
    pytest.importorskip("uharfbuzz")
    from kurdifont.verify import verify
    out, _ = converted
    assert verify(TAJAWAL, out) == []


def test_arabic_unchanged(converted):
    out, _ = converted
    text = "اللغة العربية لا إله إلا الله"
    assert shape(TAJAWAL, text, "ar") == shape(out, text, "ar")


def test_kurdish_heh_only_in_kurdish(converted):
    out, _ = converted
    assert any("06BE" in g for g in shape(out, "شاه", "ckb"))
    assert not any("06BE" in g for g in shape(out, "شاه", "ar"))


def test_kurmanji_latin(converted):
    out, _ = converted
    cmap = TTFont(out).getBestCmap()
    assert all(ord(c) in cmap for c in "ÇçÊêÎîŞşÛû")


def test_names_and_license(converted):
    out, rep = converted
    assert TTFont(out)["name"].getBestFamilyName() == "Tajawal Kurdish"
    assert rep.license.kind.startswith("SIL Open Font License")


def test_arabic_yeh_dotless_in_kurdish(converted):
    out, _ = converted
    assert any("06CC" in g for g in shape(out, "بي", "ckb"))
    assert not any("06CC" in g for g in shape(out, "بي", "ar"))


def test_dotted_kurdish_yeh_is_repaired(tmp_path):
    """A font whose ی is just its ي (dots at the end of words) gets a dotless ی."""
    bad = str(tmp_path / "Dotted.ttf")
    f = TTFont(TAJAWAL)
    for t in f["cmap"].tables:
        if t.isUnicode():
            t.cmap[0x06CC] = t.cmap[0x064A]
    f.save(bad)
    out = str(tmp_path / "Fixed.ttf")
    rep = convert(bad, out, Options(latin=False), log=lambda *a: None)
    assert [l.status for l in rep.letters if l.cp == 0x06CC] == ["added"]
    fixed = TTFont(out)
    gs, cmap = fixed.getGlyphSet(), fixed.getBestCmap()

    def contours(name):
        from fontTools.pens.recordingPen import DecomposingRecordingPen
        p = DecomposingRecordingPen(gs)
        gs[name].draw(p)
        return sum(op == "closePath" for op, _ in p.value)
    assert contours(cmap[0x06CC]) == contours(cmap[0x0649])        # like ى: no dots
    assert contours(shape(out, "بی")[0]) < contours(shape(out, "بي", "ar")[0])


def test_pescheng_numbering(tmp_path):
    from kurdifont.webapi import convert_api
    store = {}
    r1 = convert_api({"numbering": store, "latin": False}, TAJAWAL, "Tajawal-Regular.ttf",
                     out_dir=str(tmp_path / "a"))
    assert r1["family"] == "Pescheng 01" and r1["outname"] == "Pescheng01-Regular.ttf"
    store = r1["numbering"]
    store["map"]["otherfamily"] = 1
    store["map"]["tajawal"] = 2
    r2 = convert_api({"numbering": store, "latin": False}, TAJAWAL, "Tajawal-Regular.ttf",
                     out_dir=str(tmp_path / "b"))
    assert r2["family"] == "Pescheng 02"        # the same family keeps its number
    name = TTFont(r2["paths"]["font"])["name"]
    assert name.getDebugName(6) == "Pescheng02-Regular"
    r3 = convert_api({"naming": "suffix", "latin": False}, TAJAWAL, "Tajawal-Regular.ttf",
                     out_dir=str(tmp_path / "c"))
    assert r3["family"] == "Tajawal Kurdish"


def test_right_joiners_have_no_initial_forms(converted):
    """ە must not join the next letter, even in Photoshop (which applies any
    'init' substitution the font offers)."""
    out, _ = converted
    f = TTFont(out)
    ae = f.getBestCmap()[0x06D5]
    t = f["GSUB"].table
    joining = {i for fr in t.FeatureList.FeatureRecord if fr.FeatureTag in ("init", "medi")
               for i in fr.Feature.LookupListIndex}
    for i in joining:
        for st in t.LookupList.Lookup[i].SubTable:
            st = getattr(st, "ExtSubTable", st)
            assert ae not in (getattr(st, "mapping", None) or {})


def test_restricted_font_is_refused(tmp_path):
    f = TTFont(TAJAWAL)
    f["OS/2"].fsType = 2
    src = str(tmp_path / "r.ttf")
    f.save(src)
    with pytest.raises(ConversionError):
        convert(src, str(tmp_path / "o.ttf"), Options(), log=lambda *a: None)
    convert(src, str(tmp_path / "o.ttf"), Options(allow_restricted=True), log=lambda *a: None)


def test_cff_font(tmp_path):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    src = TTFont(TAJAWAL)
    gs, order = src.getGlyphSet(), src.getGlyphOrder()
    cs = {}
    for g in order:
        p = T2CharStringPen(src["hmtx"][g][0], gs)
        gs[g].draw(p)
        cs[g] = p.getCharString()
    fb = FontBuilder(src["head"].unitsPerEm, isTTF=False)
    fb.setupGlyphOrder(order)
    fb.setupCFF("TajawalCFF-Regular", {}, cs, {})
    src["CFF "] = fb.font["CFF "]
    for t in ("glyf", "loca", "fpgm", "prep", "cvt ", "gasp"):
        if t in src:
            del src[t]
    src["maxp"].tableVersion = 0x00005000
    src.sfntVersion = "OTTO"
    p = str(tmp_path / "cff.otf")
    src.save(p)
    out = str(tmp_path / "cff-k.otf")
    convert(p, out, Options(), log=lambda *a: None)
    f = TTFont(out)
    assert "CFF " in f and all(ord(c) in f.getBestCmap() for c in KURDISH)


def test_legacy_text():
    assert convert_text("ئةمرِؤ رِؤذيَكى خؤشة", "alik") == "ئەمڕۆ ڕۆژێکی خۆشە"
    assert convert_text("ثيَنووس و طولَ", "alik") == "پێنووس و گوڵ"


def _docx(runs):
    body = "".join(
        f'<w:p><w:r><w:rPr><w:rFonts w:ascii="{f}" w:cs="{f}"/></w:rPr><w:t>{t}</w:t></w:r></w:p>'
        for t, f in runs)
    doc = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w='
           '"http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
           + body + "</w:body></w:document>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


def test_legacy_docx_keeps_real_arabic(tmp_path):
    src, dst = tmp_path / "a.docx", tmp_path / "b.docx"
    src.write_bytes(_docx([("ثيَنووس", "Ali_K_Samik"), ("الثلج", "Arial")]))
    stats = convert_docx(str(src), str(dst), new_font="Noto Naskh Arabic")
    xml = zipfile.ZipFile(dst).read("word/document.xml").decode()
    assert stats["converted"] == 1
    assert "پێنووس" in xml and "الثلج" in xml and "Noto Naskh Arabic" in xml


def test_bidi_numbers_in_kurdish():
    runs, rtl = bidi_runs("ساڵی ٢٠٢٦ — Kurdîstan")
    assert rtl and runs[-1] == ("ساڵی ", True)


def test_desktop_server_end_to_end():
    """The desktop app's local API converts a font exactly like the CLI."""
    import base64
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from kurdifont.app import Handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}"
    assert b"Pescheng Font" in urllib.request.urlopen(url + "/").read()
    body = json.dumps({"name": "Tajawal-Regular.ttf", "opts": {},
                       "font": base64.b64encode(open(TAJAWAL, "rb").read()).decode()}).encode()
    r = json.loads(urllib.request.urlopen(urllib.request.Request(url + "/api/convert", body)).read())
    httpd.shutdown()
    assert r["r"]["family"].startswith("Pescheng ") and r["r"]["count"] > 30
    font = TTFont(io.BytesIO(base64.b64decode(r["files"]["font"])))
    assert all(ord(c) in font.getBestCmap() for c in KURDISH)
