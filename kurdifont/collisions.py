"""Keep letters from running into the word or letter before them.

Some display fonts (very long 'taweel' styles in particular) draw the first
letter of a group – an initial ک/گ, an isolated ی – with strokes that reach far
to the right, past their own width. After a letter that does not join to the
left (ا د ر ز و ە …), a punctuation mark or a space, those strokes overlap the
letter before: «دەکا» reads like «دهکا», a comma disappears under a tail.

The room is added to the starter glyph itself (a wider advance on its free
right side), so it works in every program, whatever its kerning setting. Text
inside a joined group is untouched.
"""
from __future__ import annotations

from typing import Dict, List, Tuple


from . import outlines as ol
from .layout import FormIndex

# letters that never join the following letter (Unicode joining type R)
RIGHT_JOINERS = [0x0622, 0x0623, 0x0624, 0x0625, 0x0627, 0x0629, 0x062F, 0x0630, 0x0631,
                 0x0632, 0x0648, 0x0671, 0x0688, 0x0691, 0x0695, 0x0698, 0x06C6, 0x06C7,
                 0x06C8, 0x06CB, 0x06D5]
PUNCT = [0x060C, 0x061B, 0x061F, 0x002E, 0x002C, 0x003A, 0x0021, 0x00AB, 0x00BB,
         0x0028, 0x0029, 0x06D4]
# letters that start a joined group (initial or isolated forms)
STARTERS = list(range(0x0620, 0x064B)) + list(range(0x0671, 0x06D4)) + [0x06D5]


def _profile(contours, band: float, floor=None) -> Dict[int, Tuple[float, float]]:
    """Per horizontal band: (min x, max x) of the ink (above *floor*)."""
    prof: Dict[int, Tuple[float, float]] = {}
    for x, y in ol.sample_points(contours, max(band / 2, 3)):
        if floor is not None and y < floor:
            continue
        k = int(y // band)
        lo, hi = prof.get(k, (x, x))
        prof[k] = (min(lo, x), max(hi, x))
    return prof


def _cascading(font) -> bool:
    rises = []
    for lk in font["GPOS"].table.LookupList.Lookup:
        for st in lk.SubTable:
            st = getattr(st, "ExtSubTable", st)
            for rec in getattr(st, "EntryExitRecord", None) or []:
                if rec.EntryAnchor and rec.ExitAnchor:
                    rises.append(abs(rec.ExitAnchor.YCoordinate - rec.EntryAnchor.YCoordinate))
    if not rises:
        return False
    rises.sort()
    return rises[len(rises) // 2] > 0.05 * font["head"].unitsPerEm


def add_collision_kerning(conv) -> int:
    """*conv* is a Converter after build(). Returns the number of pairs added."""
    font = conv.font
    if "GPOS" not in font or "GSUB" not in font:
        return 0
    # Nastaliq-style fonts cascade: cursive attachment lifts the start of a
    # word far above the baseline, so their overlaps cannot be judged here
    if _cascading(font):
        return 0
    upm = conv.upm
    band = 0.04 * upm
    gap = 0.06 * upm
    cmap = font.getBestCmap() or {}
    hmtx = font["hmtx"]
    new_contours = {n: cs for n, cs, *_ in conv.new}
    gdef = font["GDEF"].table if "GDEF" in font else None
    classes = gdef.GlyphClassDef.classDefs if gdef is not None and gdef.GlyphClassDef else {}
    forms = FormIndex(font)

    def contours(g):
        if g in new_contours:
            return new_contours[g]
        try:
            return conv.contours(g)
        except Exception:
            return []

    def form_glyphs(cp, wanted):
        base = cmap.get(cp)
        if base is None:
            return []
        seq = conv.decomp.get(base)
        root = seq[0] if seq else base
        out = []
        for f in wanted:
            g = root if f == "base" else forms.form(root, f)
            if g and g not in out:
                out.append(g)
        return out

    # glyphs that may reach into the letter before them
    starters = {}
    for cp in STARTERS:
        for g in form_glyphs(cp, ("base", "isol", "init")):
            if classes.get(g) == 3 or hmtx[g][0] == 0:
                continue
            cs = contours(g)
            b = ol.union_bounds(cs)
            if b and b[2] - hmtx[g][0] > 0.12 * upm:     # a real reach, not a small overhang
                # tails that sweep under the letter before (ع ی in Naskh) are a
                # calligraphic convention: only strokes on the baseline and above count
                prof = _profile(cs, band, floor=-0.02 * upm)
                if prof and max(hi for _, hi in prof.values()) - hmtx[g][0] > 0.12 * upm:
                    starters[g] = prof
    if not starters:
        return 0

    # what can stand before them
    before = {}
    for cp in RIGHT_JOINERS:
        for g in form_glyphs(cp, ("base", "isol", "fina")):
            cs = contours(g)
            if cs:
                before[g] = _profile(cs, band)
    for cp in PUNCT:
        g = cmap.get(cp)
        if g and g not in before:
            cs = contours(g)
            if cs:
                before[g] = _profile(cs, band)

    # the left edge of any word end, band by band (worst case)
    worst: Dict[int, float] = {}
    for cp in STARTERS + RIGHT_JOINERS:
        for g in form_glyphs(cp, ("base", "isol", "fina")):
            if classes.get(g) == 3 or hmtx[g][0] == 0:
                continue
            for k, (lo, _) in _profile(contours(g), band).items():
                worst[k] = min(worst.get(k, lo), lo)

    pairs = {}
    for g, gp in starters.items():
        adv = hmtx[g][0]
        for p, pp in before.items():
            need = 0.0
            # same band and the neighbouring ones (thin strokes)
            for k in gp:
                for kk in (k,):
                    if kk in pp:
                        need = max(need, gp[k][1] - (adv + pp[kk][0]) + gap)
            if need > 0.02 * upm:
                pairs[(p, g)] = int(round(need))
        # a space before: the starter must not reach the word before it
        sp = cmap.get(0x20)
        if sp and worst:
            # keep the word space readable: at most a quarter of it covered,
            # and never touching the word before
            reach = max(hi for _, hi in gp.values()) - adv
            need = reach - 0.25 * hmtx[sp][0]
            for k in gp:
                if k in worst:
                    need = max(need, gp[k][1] - (adv + hmtx[sp][0] + worst[k]) + gap)
            if need > 0.02 * upm:
                pairs[(sp, g)] = int(round(need))
    if not pairs:
        return 0

    # A starter (initial or isolated form) never connects on its right side,
    # so the room can go into the glyph itself: a wider advance on the right.
    # Unlike kerning this works everywhere – also with Photoshop's "Optical"
    # kerning or kerning switched off, and in Word.
    joined = _right_connected(font)
    widen: Dict[str, int] = {}
    for (p, g), v in pairs.items():
        if g in joined:
            continue
        widen[g] = max(widen.get(g, 0), v)
    for g, v in widen.items():
        adv, lsb = hmtx[g]
        hmtx[g] = (adv + v, lsb)
    return len(widen)


def _right_connected(font) -> set:
    """Glyphs that may join a letter on their right (final/medial forms,
    cursive entry): their advance must not change."""
    out = set()
    t = font["GSUB"].table
    from .layout import real_subtables
    idx = {i for fr in t.FeatureList.FeatureRecord if fr.FeatureTag in ("medi", "fina", "med2", "fin2", "fin3")
           for i in fr.Feature.LookupListIndex}
    for i in idx:
        for st in real_subtables(t.LookupList.Lookup[i]):
            m = getattr(st, "mapping", None)
            if isinstance(m, dict):
                for v in m.values():
                    out |= set(v) if isinstance(v, (list, tuple)) else {v}
    for lk in font["GPOS"].table.LookupList.Lookup:
        for st in lk.SubTable:
            st = getattr(st, "ExtSubTable", st)
            cov = getattr(st, "Coverage", None)
            recs = getattr(st, "EntryExitRecord", None)
            if cov is not None and recs:
                for g, rec in zip(cov.glyphs, recs):
                    if rec.EntryAnchor is not None:
                        out.add(g)
    return out
