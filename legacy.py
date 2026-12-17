"""Old non-Unicode Kurdish fonts (Ali-K, Ali-Web, Dylan, Zarnegar).

* text:  convert .txt / .docx written with these fonts into Unicode Kurdish
* fonts: turn an Ali-K-style font into a real Unicode Kurdish font

Conversion tables: AsoSoft Kurdish Text Normalizer (MIT licence)
  Copyright (C) 2019 Aso Mahmudi, Hadi Veisi, Mohammad MohammadAmini, Hawre Hosseini
  https://github.com/AsoSoft/AsoSoft-Library
"""
from __future__ import annotations

import re
import zipfile
from typing import Dict, List, Optional, Tuple

KU = "ئابپتجچحخدرڕزژسشعغفڤقکگلڵمنوۆەهھیێأإآثذصضطظكيىةڎۊؤ" + "\u064B-\u065F"

TABLES: Dict[str, List[str]] = {
    "alik": [
        "لاَ|لآ|لاً", "ڵا",
        "لً|لَ|لأ", "ڵ",
        "ة", "ە",
        "ه" + "(?!([ئابپتجچحخدرڕزژسشعغفڤقکگلڵمنوۆەهھیێأإآثذصضطظكيىةڎۊؤ]|$))", "هـ",
        "ض", "چ",
        "ث", "پ",
        "ظ", "ڤ",
        "ط", "گ",
        "ك", "ک",
        "ىَ|يَ|یَ|آ", "ێ",
        "رِ", "ڕ",
        "ؤ|وَ", "ۆ",
        "ي|ى", "ی",
        "ء", "\u200Cو",
        "ِ", "",
        "ذ", "ژ",
    ],
    "aliweb": [
        "لاَ|لآ|لاً", "ڵا",
        "لَ|پ", "ڵ",
        "ة", "ە",
        "ه", "ھ",
        "رِ|أ", "ڕ",
        "ؤ|وَ", "ۆ",
        "يَ|یَ", "ێ",
        "ص", "ێ",
        "ي", "ی",
        "ط", "ڭ",
        "گ", "ط",
        "ڭ", "گ",
        "ض", "چ",
        "ث", "پ",
        "ظ", "ڤ",
        "ْ|ُ", "",
        "ى", "*",
        "ك", "ک",
        "ذ", "ژ",
    ],
    "dylan": [
        "لإ|لأ|لآ", "ڵا",
        "ؤ|وَ", "ۆ",
        "ة", "ە",
        "ض", "ڤ",
        "ص", "ڵ",
        "ث", "ێ",
        "ؤ", "ۆ",
        "ه", "ھ",
        "ك", "ک",
        "ي|ى", "ی",
        "ذ", "ڕ",
    ],
    "zarnegar": [
        "لاٌ", "ڵا",
        "ى|ي", "ی",
        "یٌ", "ێ",
        "ه\u200C", "ە",
        "ه" + f"(?=([^{KU}ـ]|$))", "ە",
        "لٌ", "ڵ",
        "رٍ", "ڕ",
        "وٌ", "ۆ",
    ],
}
ENCODINGS = {"alik": "Ali-K", "aliweb": "Ali-Web", "dylan": "Dylan", "zarnegar": "Zarnegar"}
# font names that identify each legacy encoding inside documents
FONT_PATTERNS = {
    "alik": re.compile(r"^ali[ _-]?k|_k_|\bali_?k", re.I),
    "aliweb": re.compile(r"ali[ _-]?web", re.I),
    "dylan": re.compile(r"dylan|dilan", re.I),
    "zarnegar": re.compile(r"zarnegar", re.I),
}
_COMPILED = {k: [(re.compile(v[i]), v[i + 1]) for i in range(0, len(v), 2)] for k, v in TABLES.items()}


def detect_encoding(font_name: str) -> Optional[str]:
    for enc in ("aliweb", "alik", "dylan", "zarnegar"):
        if FONT_PATTERNS[enc].search(font_name or ""):
            return enc
    return None


def convert_text(text: str, encoding: str = "alik") -> str:
    for pat, rep in _COMPILED[encoding]:
        text = pat.sub(rep, text)
    return text


# ---------------------------------------------------------------------------
# .docx documents
# ---------------------------------------------------------------------------
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_RUN = re.compile(r"<w:r\b[^>]*>.*?</w:r>", re.S)
_RFONTS = re.compile(r"<w:rFonts\b[^>]*/>")
_T = re.compile(r"(<w:t\b[^>]*>)(.*?)(</w:t>)", re.S)
_ATTR = re.compile(r'w:(ascii|hAnsi|cs|eastAsia)="([^"]*)"')


def _xml_unescape(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def _xml_escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _default_font(z: zipfile.ZipFile) -> str:
    try:
        styles = z.read("word/styles.xml").decode("utf-8")
    except KeyError:
        return ""
    m = _RFONTS.search(styles)
    if not m:
        return ""
    attrs = dict(_ATTR.findall(m.group(0)))
    return attrs.get("cs") or attrs.get("ascii") or ""


def convert_docx(src: str, dst: str, encoding: Optional[str] = None,
                 new_font: str = "", convert_all: bool = False) -> Dict[str, int]:
    """Convert text set in legacy fonts; other text (real Arabic, Latin) is kept.
    *encoding* None = detect from each run's font name."""
    stats = {"runs": 0, "converted": 0}
    with zipfile.ZipFile(src) as zin:
        default = _default_font(zin)
        default_enc = detect_encoding(default)
        parts = [n for n in zin.namelist()
                 if re.match(r"word/(document|header\d*|footer\d*|footnotes|endnotes|styles)\.xml$", n)]
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename in parts:
                    xml = data.decode("utf-8")

                    def fix_run(m):
                        run = m.group(0)
                        stats["runs"] += 1
                        fm = _RFONTS.search(run)
                        fonts = dict(_ATTR.findall(fm.group(0))) if fm else {}
                        enc = None
                        for f in fonts.values():
                            enc = enc or detect_encoding(f)
                        if not fonts:
                            enc = default_enc
                        if encoding and (enc or convert_all):
                            enc = encoding
                        if not enc:
                            return run
                        stats["converted"] += 1
                        run = _T.sub(lambda t: t.group(1) + _xml_escape(
                            convert_text(_xml_unescape(t.group(2)), enc)) + t.group(3), run)
                        if new_font and fm:
                            run = run.replace(fm.group(0), _ATTR.sub(
                                lambda a: f'w:{a.group(1)}="{new_font}"', fm.group(0)))
                        return run

                    if item.filename != "word/styles.xml":
                        xml = _RUN.sub(fix_run, xml)
                    if new_font:
                        # legacy font names in styles / run properties
                        xml = _ATTR.sub(lambda a: f'w:{a.group(1)}="{new_font}"'
                                        if detect_encoding(a.group(2)) else a.group(0), xml)
                    data = xml.encode("utf-8")
                zout.writestr(item, data)
    return stats


def convert_file(src: str, dst: str, encoding: Optional[str] = None, new_font: str = "",
                 convert_all: bool = False) -> str:
    if src.lower().endswith(".docx"):
        s = convert_docx(src, dst, encoding, new_font, convert_all)
        return f"{s['converted']} of {s['runs']} text runs converted"
    text = open(src, encoding="utf-8-sig", errors="replace").read()
    open(dst, "w", encoding="utf-8").write(convert_text(text, encoding or "alik"))
    return "text converted"


# ---------------------------------------------------------------------------
# fonts: Ali-K style font -> Unicode Kurdish font
# ---------------------------------------------------------------------------
# single-character re-encodings: legacy codepoint -> Kurdish codepoint
FONT_REMAP = {
    "alik": {"ة": "ە", "ض": "چ", "ث": "پ", "ظ": "ڤ", "ط": "گ", "ك": "ک", "ؤ": "ۆ",
             "ي": "ی", "ى": "ی", "ذ": "ژ"},
    "aliweb": {"ة": "ە", "ض": "چ", "ث": "پ", "ظ": "ڤ", "گ": "ط", "ط": "گ", "ك": "ک",
               "ؤ": "ۆ", "ي": "ی", "ذ": "ژ", "ص": "ێ"},
    "dylan": {"ة": "ە", "ض": "ڤ", "ص": "ڵ", "ث": "ێ", "ؤ": "ۆ", "ك": "ک", "ي": "ی", "ى": "ی",
              "ذ": "ڕ"},
}


def remap_legacy_font(font, encoding: str = "alik") -> Tuple[List[str], List[str]]:
    """Give the Kurdish codepoints the glyphs the legacy font drew for them and
    drop the Arabic codepoints whose glyphs carry Kurdish shapes.
    Returns (mapped, removed) character lists."""
    table = FONT_REMAP[encoding]
    cmap = font.getBestCmap()
    mapped, removed = [], []
    new_entries = {}
    for old, new in table.items():
        g = cmap.get(ord(old))
        if g and ord(new) not in new_entries:
            new_entries[ord(new)] = g
            mapped.append(f"{old}→{new}")
    keep_arabic = {"ي", "ى", "ك"}          # same letter, only the Kurdish code differs
    for t in font["cmap"].tables:
        if not t.isUnicode():
            continue
        for old in table:
            if old not in keep_arabic and ord(old) in t.cmap and ord(old) not in new_entries:
                del t.cmap[ord(old)]
                if old not in removed:
                    removed.append(old)
        for cp, g in new_entries.items():
            t.cmap[cp] = g
    return mapped, removed
