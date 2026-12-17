"""Kurmanji (Hawar) Latin letters: Ç ç Ê ê Î î Ş ş Û û.

The accent is taken from a letter the font already has (â, ô, Â, ç, Ç…) so
its shape and position follow the designer; combining marks are a fallback.
"""
from __future__ import annotations

from . import outlines as ol

TARGETS = [
    # cp, glyph name, base cp, accent, case
    (0x00C7, "Ccedilla", 0x0043, "cedilla", "upper"),
    (0x00E7, "ccedilla", 0x0063, "cedilla", "lower"),
    (0x00CA, "Ecircumflex", 0x0045, "circumflex", "upper"),
    (0x00EA, "ecircumflex", 0x0065, "circumflex", "lower"),
    (0x00CE, "Icircumflex", 0x0049, "circumflex", "upper"),
    (0x00EE, "icircumflex", 0x0131, "circumflex", "lower"),
    (0x015E, "Scedilla", 0x0053, "cedilla", "upper"),
    (0x015F, "scedilla", 0x0073, "cedilla", "lower"),
    (0x00DB, "Ucircumflex", 0x0055, "circumflex", "upper"),
    (0x00FB, "ucircumflex", 0x0075, "circumflex", "lower"),
]
# precomposed letters an accent can be borrowed from: (letter, its base)
DONORS = {
    ("circumflex", "lower"): [(0x00E2, 0x61), (0x00F4, 0x6F), (0x00EA, 0x65), (0x00FB, 0x75), (0x00EE, 0x131)],
    ("circumflex", "upper"): [(0x00C2, 0x41), (0x00D4, 0x4F), (0x00CA, 0x45), (0x00DB, 0x55), (0x00CE, 0x49)],
    ("cedilla", "lower"): [(0x00E7, 0x63), (0x015F, 0x73), (0x0163, 0x74)],
    ("cedilla", "upper"): [(0x00C7, 0x43), (0x015E, 0x53), (0x0162, 0x54)],
}
FALLBACK_MARKS = {"circumflex": (0x0302, 0x02C6), "cedilla": (0x0327, 0x00B8)}


def _difference(full, base):
    """Contours of *full* that are not part of *base*."""
    left = list(base)
    out = []
    for c in full:
        hit = next((b for b in left if b.same_shape(c, tol=3)), None)
        if hit is not None:
            left.remove(hit)
        else:
            out.append(c)
    return out


class LatinBuilder:
    def __init__(self, conv):
        self.c = conv

    def _glyph_cs(self, cp):
        g = self.c.cmap.get(cp)
        return (g, self.c.contours(g)) if g else (None, None)

    def _base(self, cp):
        g, cs = self._glyph_cs(cp)
        if cs or cp != 0x0131:
            return g, cs
        # dotless i from i: drop the dot (small contour above the stem)
        g, cs = self._glyph_cs(0x0069)
        if not cs:
            return None, None
        top = max(cs, key=lambda c: c.bounds[3])
        rest = [c for c in cs if c is not top]
        return (g, rest) if rest else (None, None)

    def _accent(self, accent, case, target_box):
        for full_cp, base_cp in DONORS[(accent, case)]:
            _, full = self._glyph_cs(full_cp)
            _, base = self._base(base_cp)
            if not full or not base:
                continue
            mark = _difference(full, base)
            base_area = sum(abs(b.area) for b in base) or 1
            # the accent must be small: otherwise the base letter was drawn
            # differently inside the accented letter and could not be removed
            if not mark or sum(abs(m.area) for m in mark) > 0.35 * base_area \
                    or len(mark) > 3:
                continue
            bb = ol.union_bounds(base)
            dx = (target_box[0] + target_box[2]) / 2 - (bb[0] + bb[2]) / 2
            dy = (target_box[3] - bb[3]) if accent == "circumflex" else 0
            return [m.translated(dx, dy) for m in mark]
        for cp in FALLBACK_MARKS[accent]:
            _, cs = self._glyph_cs(cp)
            if not cs:
                continue
            mb = ol.union_bounds(cs)
            dx = (target_box[0] + target_box[2]) / 2 - (mb[0] + mb[2]) / 2
            upm = self.c.upm
            if accent == "circumflex":
                dy = (target_box[3] + 0.06 * upm) - mb[1]
            else:
                dy = (target_box[1] + 0.02 * upm) - mb[3]
            return [m.translated(dx, dy) for m in cs]
        return None

    def build(self):
        from .builder import LetterReport
        c = self.c
        if 0x0041 not in c.cmap or 0x0061 not in c.cmap:
            return
        for cp, gname, base_cp, accent, case in TARGETS:
            ch = chr(cp)
            if c.opt.only and cp not in c.opt.only:
                continue
            if cp in c.cmap:
                c.report.letters.append(LetterReport(ch, cp, "exists"))
                continue
            bg, base = self._base(base_cp)
            if not base:
                c.report.letters.append(LetterReport(ch, cp, "skipped", notes=["base letter not in font"]))
                continue
            box = ol.union_bounds(base)
            mark = self._accent(accent, case, box)
            if not mark:
                c.report.letters.append(LetterReport(ch, cp, "skipped", notes=[f"no {accent} in font"]))
                continue
            name = c._new_name(gname)
            contours = base + mark
            c.new.append((name, contours, c.font["hmtx"][bg][0], bg))
            c.bounds_change[name] = (box, ol.union_bounds(contours))
            c.M.setdefault(bg, {})["latin"] = name
            c.extra_cmap[cp] = name
            c.report.letters.append(LetterReport(ch, cp, "added", glyphs=[name]))
