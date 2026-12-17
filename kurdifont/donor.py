"""Borrow letters (e.g. Persian-style ک گ) from another font.

The donor letter is scaled to the target's alef height and its stroke weight
is matched to the target's alef stem (thickened or thinned with skia-pathops).
The new letter still takes all of its OpenType behaviour (joining forms,
kerning, mark anchors) from the target font.
"""
from __future__ import annotations

from fontTools.misc.transform import Transform

from . import outlines as ol


def _to_path(contours):
    import pathops
    p = pathops.Path()
    pen = p.getPen()
    for c in contours:
        c.replay(pen)
    return p


def _from_path(p):
    from fontTools.pens.recordingPen import RecordingPen
    rp = RecordingPen()
    p.draw(rp)
    return ol.split_contours(rp.value)


def offset_outline(contours, delta: float):
    """Grow (delta > 0) or shrink (delta < 0) every stroke by *delta* per side."""
    if abs(delta) < 1:
        return contours
    try:
        import pathops
    except ImportError:
        return contours
    fill = _to_path(contours)
    ring = _to_path(contours)
    ring.stroke(2 * abs(delta), pathops.LineCap.ROUND_CAP, pathops.LineJoin.ROUND_JOIN, 4)
    ring.convertConicsToQuads()
    op = pathops.PathOp.UNION if delta > 0 else pathops.PathOp.DIFFERENCE
    res = pathops.op(fill, ring, op, fix_winding=True)
    out = _from_path(res)
    return out or contours


class Donor:
    def __init__(self, path: str, target, letters: str):
        from .builder import Converter, Options
        self.target = target
        self.letters = {ord(c) for c in letters}
        self.conv = Converter(path, Options(rename=False, allow_restricted=True, latin=False,
                                            kurdish_heh="off"), log=lambda *a: None)
        d, t = self.conv, target
        self.name = d.font["name"].getBestFamilyName()
        ta, da = t.letter_contours(0x0627), d.letter_contours(0x0627)
        if not ta or not da:
            raise ValueError("alef (ا) missing in target or donor font")
        tb, db = ol.union_bounds(ta), ol.union_bounds(da)
        self.scale = (tb[3] - tb[1]) / max(db[3] - db[1], 1)
        t_stem = tb[2] - tb[0]
        d_stem = (db[2] - db[0]) * self.scale
        ratio = t_stem / max(d_stem, 1)
        self.delta = (t_stem - d_stem) / 2 if abs(ratio - 1) > 0.06 else 0.0
        self.license = d.report.license

    def wants(self, cp: int) -> bool:
        return cp in self.letters and cp in self.conv.cmap

    def get(self, cp: int, form: str):
        d = self.conv
        cs = d.letter_contours(cp, form)
        if not cs:
            return None
        g = d.glyph_for(cp, form)
        s = self.scale
        cs = [c.transformed(Transform(s, 0, 0, s, 0, 0)) for c in cs]
        cs = offset_outline(cs, self.delta)
        if (max(cs, key=lambda c: abs(c.area)).area > 0) != (self.target.sign > 0):
            cs = [c.reversed() for c in cs]
        adv = int(round(d.font["hmtx"][g][0] * s + 2 * self.delta))
        return cs, adv
