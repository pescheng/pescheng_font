"""Automatic checks with HarfBuzz (optional dependency: uharfbuzz)."""
from __future__ import annotations

from typing import List

from .recipes import RECIPES

ARABIC_SAMPLES = [
    "بسم الله الرحمن الرحيم",
    "اللغة العربية لغة جميلة، وكتابها كثيرون.",
    "لا إله إلا الله ـ كتب قلم سيف ثلج غزال ظل",
    "مستشفى، فيه، يكتبون، تقويم، هيئة، مؤسسة، لأن، لإن، لآ",
    "بِسْمِ ٱللَّهِ ٱلرَّحْمَٰنِ ٱلرَّحِيمِ ١٢٣٤٥٦٧٨٩٠",
]

DUAL = {0x067E, 0x0686, 0x06A4, 0x06B5, 0x06CE, 0x06CC, 0x06A9, 0x06AF, 0x06BE}


def _shaper(path, variations=None):
    import uharfbuzz as hb
    blob = hb.Blob.from_file_path(path)
    face = hb.Face(blob)
    font = hb.Font(face)
    if variations:
        font.set_variations(variations)

    def shape(text, lang="ckb"):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        buf.language = lang
        hb.shape(font, buf, {})
        return [(i.codepoint, p.x_advance, p.x_offset, p.y_offset, i.cluster)
                for i, p in zip(buf.glyph_infos, buf.glyph_positions)]
    return shape


def _glyph_at(shaped, cluster):
    """Glyph id of the character at index *cluster*."""
    cl = [g for g in shaped if g[4] == cluster]
    if not cl:
        return None
    # decomposed fonts: the cluster holds the letter body plus dot marks
    # (zero advance); the body is the glyph that carries the joining form
    body = [g for g in cl if g[1] != 0]
    return (body or cl)[0][0]


def verify(original: str, converted: str, instance=None, legacy=False,
           arabic_check=True) -> List[str]:
    """Return a list of problems (empty list = all good)."""
    try:
        import uharfbuzz  # noqa: F401
    except ImportError:
        return ["(uharfbuzz not installed – automatic shaping test skipped)"]
    problems = []
    from fontTools.ttLib import TTFont
    src = TTFont(original, lazy=True)
    loc = None
    if "fvar" in src:
        loc = {a.axisTag: float((instance or {}).get(a.axisTag, a.defaultValue))
               for a in src["fvar"].axes}
    new = _shaper(converted)
    old = _shaper(original, loc)
    j = "\u0628"                       # ب joins on both sides
    nb = len(j)                       # clusters count characters
    for r in RECIPES:
        ch = chr(r["cp"])
        isolated = new(ch)
        if any(g[0] == 0 for g in isolated):
            problems.append(f"{ch}: missing glyph (.notdef)")
            continue
        iso = _glyph_at(isolated, 0)
        fin = _glyph_at(new(j + ch), nb)
        if r["cp"] in DUAL:
            ini = _glyph_at(new(ch + j), 0)
            med = _glyph_at(new(j + ch + j), nb)
            if len({iso, ini, med, fin}) < 2:
                problems.append(f"{ch}: joining forms are not applied")
        if fin == 0:                    # None = merged into a ligature (fine)
            problems.append(f"{ch}: final form missing")
    # Arabic text must be exactly as before
    for s in ([] if legacy or not arabic_check else ARABIC_SAMPLES):
        before = old(s, "ar")
        if any(g[0] == 0 for g in before):
            continue        # text the original font could not show anyway
        # glyphs and mark positions must match; advances may differ where the
        # converter spaced colliding letters apart
        if [(g[0], g[2], g[3], g[4]) for g in before] != \
                [(g[0], g[2], g[3], g[4]) for g in new(s, "ar")]:
            problems.append(f"Arabic rendering changed for: {s}")
    return problems
