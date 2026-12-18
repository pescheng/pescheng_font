"""Main conversion engine: Arabic font -> Arabic + Kurdish font."""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from fontTools.ttLib import TTFont

from . import outlines as ol
from .layout import (FormIndex, LayoutCloner, add_language_substitution,
                     ligatures_starting_with, set_one_to_one, single_alternates)
from .recipes import (ALL_FORMS, ARABIC_DIGITS, DIGITS_SAME_SHAPE, PERSIAN_DIGITS,
                      PRESENTATION_FORMS, RECIPES)

FORM_SUFFIX = ("isol", "init", "medi", "fina")
ALEFS = (0x0627, 0x0623, 0x0625, 0x0622, 0x0671)


class ConversionError(Exception):
    pass


@dataclass
class Options:
    suffix: str = "Kurdish"
    family_name: Optional[str] = None      # overrides "<family> <suffix>"
    keheh: str = "auto"                     # auto | arabic | persian
    instance: Dict[str, float] = field(default_factory=dict)
    only: Optional[Set[int]] = None         # restrict to these codepoints
    legacy_forms: bool = True               # map Arabic Presentation Forms-B
    fix_vmetrics: bool = True               # raise usWinAscent/Descent if needed
    v_scale: float = 1.0                    # size of the synthetic "v" mark
    v_gap: float = 1.0                      # distance of the v from the letter (×)
    rename: bool = True
    kurdish_heh: str = "locl"               # locl | always | off
    fix_collisions: bool = True             # space letters whose strokes reach into the one before
    arabic_yeh: str = "locl"                # Arabic ي shown as Kurdish ی: locl | always | off
    replace_family: Optional[str] = None    # with family_name: only this part of the old name is replaced
    latin: bool = True                      # Kurmanji Latin ç ê î ş û
    allow_restricted: bool = False          # user confirms they have permission
    donor: Optional[str] = None             # font to borrow letters from
    donor_letters: str = "کگ"
    keep_variable: bool = True              # keep variable fonts variable (glyf only)
    legacy: Optional[str] = None            # alik | aliweb | dylan : old Kurdish font


@dataclass
class LetterReport:
    char: str
    cp: int
    status: str                 # added | exists | failed | skipped
    glyphs: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


@dataclass
class Report:
    family: str = ""
    profile: str = ""
    license: object = None
    letters: List[LetterReport] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    new_glyph_count: int = 0

    def summary(self) -> str:
        lines = [f"Font: {self.family}" + (f"   [{self.profile} font]" if self.profile else "")]
        if self.license is not None:
            lines.append(f"  Licence: {self.license.kind or 'unknown'} ({self.license.level})")
            lines += [f"    · {m}" for m in self.license.messages]
        for r in self.letters:
            mark = {"added": "✔", "exists": "•", "failed": "✘", "skipped": "–"}[r.status]
            lines.append(f"  {mark} {r.char}  U+{r.cp:04X}  {r.status}"
                         + (f"  ({len(r.glyphs)} glyphs)" if r.glyphs else "")
                         + ("".join(f"\n        - {n}" for n in r.notes)))
        for w in self.warnings:
            lines.append(f"  ! {w}")
        lines.append(f"New glyphs: {self.new_glyph_count}")
        return "\n".join(lines)


class Converter:
    def __init__(self, src_path: str, options: Optional[Options] = None, log=print):
        self.opt = options or Options()
        self.log = log
        self.report = Report()
        self.src_path = src_path
        self.variable = False
        self.font = src_path if isinstance(src_path, TTFont) else TTFont(src_path)
        self._instance_if_variable()
        if self.opt.legacy:
            from .legacy import ENCODINGS, remap_legacy_font
            mapped, removed = remap_legacy_font(self.font, self.opt.legacy)
            self.report.warnings.append(
                f"Legacy {ENCODINGS[self.opt.legacy]} font re-encoded to Unicode: " + " ".join(mapped))
            if removed:
                self.report.warnings.append(
                    "Arabic letters " + " ".join(removed) + " removed: in this legacy font their "
                    "glyphs carry Kurdish shapes (Kurdish text does not need them)")
        if "glyf" not in self.font and "CFF " not in self.font:
            raise ConversionError("Only TrueType (glyf) and CFF fonts are supported "
                                  "(CFF2 variable fonts: instance them first).")
        self.gs = self.font.getGlyphSet()
        self.cmap = dict(self.font.getBestCmap() or {})
        self.upm = self.font["head"].unitsPerEm
        self.forms = FormIndex(self.font)
        self._build_decomp()
        if not self.forms.has_shaping:
            raise ConversionError(
                "This font has no OpenType Arabic shaping (no init/medi/fina in GSUB). "
                "It is probably a legacy font; it must be made OpenType first.")
        self.existing: Set[str] = set(self.font.getGlyphOrder())
        self.new: List[Tuple[str, List[ol.Contour], int, str]] = []   # name, contours, width, src
        self.memo: Dict[Tuple[int, str], Optional[str]] = {}
        self.M: Dict[str, Dict[str, str]] = {}
        self.lig_map: Dict[str, Dict[str, str]] = {}
        self.bounds_change: Dict[str, Tuple[tuple, tuple]] = {}
        self.explicit_forms: List[Tuple[object, str, str]] = []
        self.xshift: Dict[str, float] = {}
        self.extra_cmap: Dict[int, str] = {}
        self._check_license()
        self._measure()
        self.donor = None
        if self.opt.donor:
            from .donor import Donor
            self.donor = Donor(self.opt.donor, self, self.opt.donor_letters)
            lic = self.donor.license
            self.report.warnings.append(
                f"Letters {self.opt.donor_letters} borrowed from '{self.donor.name}' "
                f"(scale {self.donor.scale:.2f}, weight {self.donor.delta:+.0f}); donor licence: "
                f"{(lic.kind or 'unknown') if lic else 'unknown'} – the donor's licence applies to them")

    # ------------------------------------------------------------------ setup
    def _check_license(self):
        from .license import check_license
        name = self.font["name"]
        fam = self.opt.family_name or f"{name.getBestFamilyName()} {self.opt.suffix}"
        info = check_license(self.font, fam if self.opt.rename else "")
        self.report.license = info
        if info.level == "caution" and self.opt.rename and not self.opt.family_name and any(
                r.lower() in fam.lower() for r in info.reserved_names):
            raise ConversionError(
                "This font's OFL licence reserves the name(s) " + ", ".join(info.reserved_names) +
                ". A modified version must use a different name: please give a new family "
                "name (--family-name \"...\" / the 'Family name' box).")
        if info.level == "restricted" and not self.opt.allow_restricted:
            raise ConversionError(
                "The font's licence flags forbid modification (OS/2 fsType = restricted). "
                "Only continue if you own the font or have written permission "
                "(--allow-restricted).")

    def _instance_if_variable(self):
        if "fvar" not in self.font:
            return
        from fontTools.varLib import instancer
        axes = self.font["fvar"].axes
        if (self.opt.keep_variable and not self.opt.instance and "glyf" in self.font
                and "gvar" in self.font and isinstance(self.src_path, str)):
            self.variable = True
            self.log("Variable font: keeping it variable (axes: "
                     + ", ".join(f"{a.axisTag} {a.minValue:g}–{a.maxValue:g}" for a in axes) + ")")
            return
        loc = {a.axisTag: float(self.opt.instance.get(a.axisTag, a.defaultValue)) for a in axes}
        self.log("Variable font: making a static instance at "
                 + ", ".join(f"{k}={v:g}" for k, v in loc.items()))
        try:
            self.font = instancer.instantiateVariableFont(self.font, loc, updateFontNames=True)
        except Exception:
            self.font = instancer.instantiateVariableFont(self.font, loc)
        self.report.warnings.append(
            "Variable font converted to a static instance (" +
            ", ".join(f"{k}={v:g}" for k, v in loc.items()) + ")")

    def contours(self, g: str) -> List[ol.Contour]:
        cache = self.__dict__.setdefault("_contour_cache", {})
        if g not in cache:
            cache[g] = ol.normalize_winding(ol.glyph_contours(self.gs, g))
        return list(cache[g])

    # -- letters: layout glyph + visible outline --------------------------
    def _build_decomp(self):
        """Letters that the font decomposes into body + dot marks (ccmp)."""
        self.decomp: Dict[str, List[str]] = {}
        gsub = self.font.get("GSUB")
        gdef = self.font.get("GDEF")
        if gsub is None or gdef is None or gdef.table.GlyphClassDef is None:
            return
        classes = gdef.table.GlyphClassDef.classDefs
        from fontTools.ttLib.tables import otTables as ot
        from .layout import real_subtables
        t = gsub.table
        lis = set()
        for fr in t.FeatureList.FeatureRecord:
            if fr.FeatureTag == "ccmp":
                lis.update(fr.Feature.LookupListIndex)
        for li in sorted(lis):
            for st in real_subtables(t.LookupList.Lookup[li]):
                if isinstance(st, ot.MultipleSubst):
                    for k, seq in st.mapping.items():
                        if (len(seq) > 1 and classes.get(seq[0]) != 3
                                and all(classes.get(x) == 3 for x in seq[1:])):
                            self.decomp.setdefault(k, list(seq))
        self._anchor_cache: Dict[Tuple[str, str], Optional[Tuple[float, float]]] = {}

    def attach_offset(self, base: str, mark: str):
        key = (base, mark)
        if key in self._anchor_cache:
            return self._anchor_cache[key]
        res = None
        gpos = self.font.get("GPOS")
        if gpos is not None and gpos.table.LookupList:
            from fontTools.ttLib.tables import otTables as ot
            from .layout import real_subtables
            for lk in gpos.table.LookupList.Lookup:
                for st in real_subtables(lk):
                    if not isinstance(st, ot.MarkBasePos):
                        continue
                    bg, mg = st.BaseCoverage.glyphs, st.MarkCoverage.glyphs
                    if base in bg and mark in mg:
                        mr = st.MarkArray.MarkRecord[mg.index(mark)]
                        ba = st.BaseArray.BaseRecord[bg.index(base)].BaseAnchor[mr.Class]
                        if ba is not None:
                            res = (ba.XCoordinate - mr.MarkAnchor.XCoordinate,
                                   ba.YCoordinate - mr.MarkAnchor.YCoordinate)
                            break
                if res:
                    break
        self._anchor_cache[key] = res
        return res

    def glyph_for(self, cp: int, form: str = "base") -> Optional[str]:
        """Glyph that carries the letter's layout behaviour in this form."""
        base = self.cmap.get(cp)
        if base is None:
            return None
        seq = self.decomp.get(base)
        root = seq[0] if seq else base
        if form == "base":
            return root
        return self.forms.form(root, form)

    def is_decomposed(self, cp: int) -> bool:
        return self.cmap.get(cp) in self.decomp

    def form_marks(self, cp: int, form: str) -> List[str]:
        """Dot marks that the font adds separately to this letter form."""
        base = self.cmap.get(cp)
        if base is None:
            return []
        seq = self.decomp.get(base)
        if seq:
            return [] if form == "base" else list(seq[1:])
        return list(self.forms.split.get((form, base), []))

    def compose(self, g: str, marks: List[str]):
        """Outline of glyph *g* with *marks* attached through GPOS anchors."""
        cs = list(self.contours(g))
        for m in marks:
            off = self.attach_offset(g, m)
            if off is None:
                return None
            cs += [c.translated(*off) for c in self.contours(m)]
        return cs

    def letter_contours(self, cp: int, form: str = "base"):
        """The outline a reader sees for this letter in this form."""
        base = self.cmap.get(cp)
        if base is None:
            return None
        if base in self.decomp and form == "base":
            return self.contours(base)
        g = self.glyph_for(cp, form)
        if g is None:
            return None
        return self.compose(g, self.form_marks(cp, form))

    def split_marks(self, contours, factor=3.6, maxdim=0.32, inside_main=False):
        """Split outline into (body, marks); marks = small separate contours."""
        if not contours:
            return [], []
        main = max(contours, key=lambda c: abs(c.area))
        positive = main.area > 0
        mb = main.bounds
        # heavy fonts with a small em (e.g. 700 units) have big dots: a merged
        # pair of dots can be wider than a fixed share of the em
        lim = max(maxdim * self.upm, 2.6 * getattr(self, "dot_size", 0))
        body, marks = [], []
        for c in contours:
            filled = (c.area > 0) == positive
            small = (abs(c.area) <= factor * self.dot_area and
                     max(c.width, c.height) <= lim)
            if c is not main and filled and small:
                if inside_main:
                    cx, cy = c.center
                    if not (mb[0] < cx < mb[2] and mb[1] < cy < mb[3]):
                        body.append(c)
                        continue
                marks.append(c)
            else:
                body.append(c)
        # counters (holes) of removed marks go with them
        keep = []
        for c in body:
            if c is not main and (c.area > 0) != positive and any(
                    m.bounds[0] <= c.bounds[0] and c.bounds[2] <= m.bounds[2] and
                    m.bounds[1] <= c.bounds[1] and c.bounds[3] <= m.bounds[3] for m in marks):
                marks.append(c)
            else:
                keep.append(c)
        return keep, marks

    def _measure(self):
        """Learn dot size, dot clusters, gaps and stroke weight from the font."""
        cs = None
        for cp in (0x0628, 0x0646, 0x062A):
            cs = self.letter_contours(cp)
            if cs:
                break
        if not cs:
            raise ConversionError("The font has no Arabic letters (ب).")
        self.sign = ol.main_sign(cs)
        main = max(cs, key=lambda c: abs(c.area))
        cands = [c for c in cs if c is not main and (c.area > 0) == (main.area > 0)]
        if not cands:
            raise ConversionError("Cannot find the dots of ب (dots must be separate contours).")
        dot = min(cands, key=lambda c: abs(c.area))
        self.dot = dot
        self.dot_area = abs(dot.area)
        self.dot_size = (dot.width + dot.height) / 2
        d = self.dot_size

        # gap below the body (ب) and above (ت)
        body, marks = self.split_marks(cs)
        self.gap_below = 0.6 * d
        if marks:
            mb = ol.union_bounds(marks)
            sky = ol.skyline(body, mb[0], mb[2], "below")
            if sky is not None:
                self.gap_below = min(max(sky - mb[3], 0.25 * d), 2.0 * d)
        # gap above: measured where a dot sits right above a stroke (ف ز ت)
        self.gap_above = 0.6 * d
        for ref in (0x0641, 0x0632, 0x062E, 0x062A):
            g = self.letter_contours(ref)
            if not g:
                continue
            body, marks = self.split_marks(g)
            if len(marks) != 1:
                continue
            mb = marks[0].bounds
            sky = ol.skyline(body, mb[0], mb[2], "above")
            if sky is not None and mb[1] > sky:
                self.gap_above = min(max(mb[1] - sky, 0.25 * d), 1.2 * d)
                break
        self.gap_below = min(self.gap_below, 1.2 * d)

        # three-dot cluster (ث)
        self.three_dots = None
        theh = None
        for cp3 in (0x062B, 0x0698, 0x06A4, 0x0634):    # ث ژ ڤ ش: three dots above
            theh = self.letter_contours(cp3)
            if theh:
                break
        if theh:
            _, marks = self.split_marks(theh, factor=4.0)
            area = sum(abs(m.area) for m in marks if (m.area > 0) == (self.sign > 0))
            if marks and 1.5 * self.dot_area <= area <= 4.5 * self.dot_area:
                self.three_dots = marks
        if self.three_dots is None:
            s = dot.width * 1.15
            cx, cy = dot.center
            self.three_dots = [dot.translated(-cx - s / 2, -cy), dot.translated(-cx + s / 2, -cy),
                               dot.translated(-cx, -cy + dot.height * 1.1)]
            self.report.warnings.append("ث not found: 3-dot cluster built from a single dot")

        # horizontal stroke thickness (kashida)
        self.stroke = None
        tatweel = self.letter_contours(0x0640)
        if tatweel:
            tb = ol.union_bounds(tatweel)
            if tb and 0 < tb[3] - tb[1] < 0.25 * self.upm:
                self.stroke = tb[3] - tb[1]
        if not self.stroke:
            self.stroke = 0.55 * d

        # the Kurdish "v" mark
        self.v = None
        vc = self.letter_contours(0x065A)
        if not vc and self.opt.legacy in ("alik", "aliweb"):
            fc = self.letter_contours(0x064E)      # Ali-K draws fatha as the Kurdish v
            if fc and self._symmetric(fc):
                vc = fc
                self.report.warnings.append("Kurdish v mark taken from the legacy font's fatha")
        if vc:
            vb = ol.union_bounds(vc)
            if vc and vb:
                cx = (vb[0] + vb[2]) / 2
                self.v = [c.translated(-cx, -vb[1]) for c in vc]
        if self.v is None:
            k = self.opt.v_scale
            vw, vh = 1.6 * d * k, 1.4 * d * k
            t = max(0.42 * d, 0.5 * self.stroke) * k
            self.v = ol.orient_like(ol.v_mark(vw, vh, t), self.sign)
        vb = ol.union_bounds(self.v)
        self.v_w, self.v_h = vb[2] - vb[0], vb[3] - vb[1]

    @staticmethod
    def _symmetric(contours) -> bool:
        """Is the outline (roughly) mirror-symmetric left/right, like a 'v'?"""
        pts = ol.sample_points(contours, 6)
        if len(pts) < 8:
            return False
        b = ol.union_bounds(contours)
        cx, size = (b[0] + b[2]) / 2, max(b[2] - b[0], b[3] - b[1])
        tot = 0.0
        for x, y in pts:
            mx = 2 * cx - x
            tot += min(((mx - px) ** 2 + (y - py) ** 2) ** 0.5 for px, py in pts)
        return tot / len(pts) < 0.06 * size

    # --------------------------------------------------------------- helpers
    def _new_name(self, base: str) -> str:
        name, n = base, 1
        while name in self.existing:
            n += 1
            name = f"{base}.{n}"
        self.existing.add(name)
        return name

    def _cluster(self, kind: str) -> List[ol.Contour]:
        dots = self.three_dots
        if kind == "up":
            return list(dots)
        # mirror the arrangement vertically but keep each dot's own shape
        b = ol.union_bounds(dots)
        if len(dots) >= 3:
            mid2 = b[1] + b[3]
            out = []
            for c in dots:
                cy = c.center[1]
                out.append(c.translated(0, (mid2 - cy) - cy))
            return out
        from fontTools.misc.transform import Transform
        return [c.transformed(Transform(1, 0, 0, -1, 0, b[1] + b[3])) for c in dots]

    @staticmethod
    def _place(marks, box_target, align: str):
        """Move *marks* so that their bbox aligns with *box_target*."""
        b = ol.union_bounds(marks)
        tx = (box_target[0] + box_target[2]) / 2 - (b[0] + b[2]) / 2
        if align == "top":
            ty = box_target[3] - b[3]
        elif align == "bottom":
            ty = box_target[1] - b[1]
        else:
            ty = (box_target[1] + box_target[3]) / 2 - (b[1] + b[3]) / 2
        return [m.translated(tx, ty) for m in marks]

    def _v_at(self, x_center: float, y_bottom: float):
        return [c.translated(x_center, y_bottom) for c in self.v]

    def _ref_mark_box(self, cp: int, form: str):
        cs = self.letter_contours(cp, form) or (
            self.letter_contours(cp) if form in ("base", "isol") else None)
        if not cs:
            return None
        _, marks = self.split_marks(cs, factor=6.0)
        return ol.union_bounds(marks) if marks else None

    # ----------------------------------------------------------- derivation
    def derive(self, r: dict, src: str, form: str, cs=None) -> Optional[str]:
        trim = form in r.get("trim", ())
        key = (r["cp"], src, trim)
        if key in self.memo:
            return self.memo[key]
        if cs is None:
            cs = self.contours(src)
        width_override = None
        contours = None
        if self.donor is not None and self.donor.wants(r["cp"]):
            res = self.donor.get(r["cp"], form)
            if res:
                contours, width_override = res
                self._note(r, f"{form}: borrowed from donor font")
        if contours is None:
            try:
                contours = self._build(r, src, form, cs)
            except Exception as e:  # pragma: no cover - defensive
                self._note(r, f"{src}: {e}")
                contours = None
        if not contours:
            self.memo[key] = None
            return None
        dx = 0
        if trim:
            contours, dx = self._trim_left(contours)
        suffix = "" if form == "base" else "." + form
        if src not in self._seeds:
            suffix += ".alt"
        name = self._new_name(f"uni{r['cp']:04X}{suffix}")
        width = (width_override if width_override is not None
                 else self.font["hmtx"][src][0]) + int(round(dx))
        self.new.append((name, contours, width, src))
        ob = ol.union_bounds(self.contours(src)) or ol.union_bounds(cs) or (0, 0, 0, 0)
        nb = ol.union_bounds(contours)
        if dx:
            ob = (ob[0] + dx, ob[1], ob[2] + dx, ob[3])
            self.xshift[name] = dx
        self.bounds_change[name] = (ob, nb)
        self.memo[key] = name
        self.M.setdefault(src, {})[r["name"] + ("#trim" if trim else "")] = name
        return name

    def _trim_left(self, cs):
        """Cut the left connecting stroke off an initial/medial glyph."""
        try:
            import pathops
        except ImportError:
            pathops = None
        b = ol.union_bounds(cs)
        t = self.stroke
        pts = ol.sample_points(cs, 3)
        step = max(2.0, t / 6)
        x, cut = b[0], None
        while x < b[2]:
            ys = [py for px, py in pts if abs(px - x) <= step]
            if ys and max(ys) - min(ys) > 1.8 * t:
                cut = x - 0.2 * t
                break
            x += step
        if cut is None or cut - b[0] < 0.6 * t:
            return cs, 0
        if pathops is None:                      # e.g. in the browser version
            out = ol.clip_left(cs, cut)
            if not out:
                return cs, 0
            dx = -(cut - b[0])
            return [c.translated(dx, 0) for c in out], dx
        path = pathops.Path()
        pen = path.getPen()
        for c in cs:
            c.replay(pen)
        rect = pathops.Path()
        rp = rect.getPen()
        rp.moveTo((cut, b[1] - 10)); rp.lineTo((cut, b[3] + 10))
        rp.lineTo((b[2] + 10, b[3] + 10)); rp.lineTo((b[2] + 10, b[1] - 10)); rp.closePath()
        res = pathops.op(path, rect, pathops.PathOp.INTERSECTION, fix_winding=True)
        from fontTools.pens.recordingPen import RecordingPen
        rec = RecordingPen()
        res.draw(rec)
        out = ol.split_contours(rec.value)
        if not out:
            return cs, 0
        if (max(out, key=lambda c: abs(c.area)).area > 0) != (self.sign > 0):
            out = [c.reversed() for c in out]
        dx = -(cut - b[0])
        return [c.translated(dx, 0) for c in out], dx

    def _marks_below(self, cs):
        """(body + marks kept, marks under the letter) – e.g. the two dots of ي."""
        body, marks = self.split_marks(cs)
        if not marks or not body:
            return cs, []
        bb = ol.union_bounds(body)
        mid = (bb[1] + bb[3]) / 2
        below = [m for m in marks if m.center[1] < mid]
        if not below:
            return cs, []
        keep = [c for c in cs if all(c is not m for m in below)]
        return keep, below

    def _strip_marks_below(self, cs):
        return self._marks_below(cs)[0]

    def _misplaced_v(self, r: dict, orig_cmap) -> str:
        """The font has this Kurdish letter, but is its v where a reader looks
        for it? (Some display fonts – e.g. very long 'taweel' tails – anchor it
        at the far end of the letter.) Returns the bad forms, or ''."""
        tpl = r["template"]
        if isinstance(tpl, tuple):
            tpl = next((t for t in tpl if t in orig_cmap), None)
        if tpl is None or tpl not in orig_cmap:
            return ""
        nv = len(self.v)
        bad = []
        # the forms readers see alone / at a word end ("base" only when the
        # font has no separate isolated form)
        forms = ["isol", "fina"] if self.glyph_for(r["cp"], "isol") else ["base", "fina"]
        for form in forms:
            if form not in r.get("forms", ALL_FORMS):
                continue
            have = self.letter_contours(r["cp"], form)
            src = self.glyph_for(tpl, form)
            tcs = self.letter_contours(tpl, form)
            if not have or not src or not tcs:
                continue
            if self.split_marks(tcs)[1] and form != "base":
                rd = r.get("remove_dots", False)
                rd = rd.get(form, True) if isinstance(rd, dict) else rd
                if not rd:
                    continue
            saved = {k: list(v) for k, v in self._notes.items()}
            try:
                cand = self._build(dict(r, template=tpl), src, form, tcs)
            except Exception:
                cand = None
            self._notes = saved
            if not cand or len(cand) <= nv:
                continue
            want = ol.union_bounds(cand[-nv:])
            body, marks = self.split_marks(have, factor=6.0)
            tmarks = self.split_marks(tcs, factor=6.0)[1]
            marks = [m for m in marks if not any(m.same_shape(t) and abs(m.center[0] - t.center[0]) < 2
                                                 and abs(m.center[1] - t.center[1]) < 2 for t in tmarks)]
            if not marks:
                continue
            got = ol.union_bounds(marks)
            bb = ol.union_bounds(body) or got
            dx = abs((got[0] + got[2]) / 2 - (want[0] + want[2]) / 2)
            # designs differ (v over the head or over the bowl); only a v far
            # away from where it belongs – more than half the em and most of
            # the letter's width – is treated as an error
            if os.environ.get("KURDIFONT_DEBUG"):
                self.log(f"audit {chr(r['cp'])} {form}: dx={dx:.0f} width={bb[2] - bb[0]:.0f}")
            if dx > max(0.5 * self.upm, 0.6 * (bb[2] - bb[0]), 3 * self.dot_size):
                bad.append(form)
        return ", ".join(bad)

    def _dotted_kurdish_yeh(self) -> bool:
        """True when the font's own ی (U+06CC) shows the dots of ي in its
        isolated/final form – wrong for Kurdish and Persian."""
        if 0x06CC not in self.cmap:
            return False
        for form in ("isol", "fina", "base"):
            cs = self.letter_contours(0x06CC, form)
            if not cs:
                continue
            _, below = self._marks_below(cs)
            if below:
                n = sum(abs(m.area) for m in below) / self.dot_area
                if 1.2 <= n <= 3.5:
                    return True
        return False

    def _note(self, r, msg):
        notes = self._notes.setdefault(r["cp"], [])
        if msg not in notes:
            notes.append(msg)

    def _build(self, r: dict, src: str, form: str, cs):
        if not cs:
            return None
        kind = r["kind"]
        if kind == "copy":
            if form in r.get("strip_below", ()):
                return self._strip_marks_below(cs)
            return cs

        if kind == "redot":
            body, marks = self.split_marks(cs)
            if not marks:
                self._note(r, f"{src}: no dots found, glyph skipped")
                return None
            n = sum(abs(m.area) for m in marks) / self.dot_area
            if n > 1.8:
                self._note(r, f"{src}: unexpected dot area ({n:.1f} dots)")
            target = ol.union_bounds(marks)
            cluster = self._place(self._cluster(r["cluster"]), target, r["align"])
            # keep a clear gap from the body for clusters that grow outwards
            if r["align"] == "top":
                cb = ol.union_bounds(cluster)
                sky = ol.skyline(body, cb[0], cb[2], "below")
                if sky is not None and cb[3] > sky - 0.5 * self.gap_below:
                    cluster = [c.translated(0, (sky - 0.5 * self.gap_below) - cb[3]) for c in cluster]
            return body + cluster

        if kind == "v":
            rd = r.get("remove_dots", False)
            if isinstance(rd, dict):
                rd = rd.get(form, True)
            if rd:
                body, marks = self.split_marks(cs)
            elif r.get("remove_dots"):
                body, (_, marks) = cs, self.split_marks(cs)   # keep dots, use them as reference
            else:
                body, marks = cs, []
            where = r["where"]
            if isinstance(where, dict):
                where = where.get(form, "above_top")
            if where == "above_dots" and not marks:
                where = "above_top"
            half = self.v_w / 2 + 0.15 * self.dot_size
            if where == "above_top":
                ref = self._ref_mark_box(r["x_ref"], form) if r.get("x_ref") else None
                if ref:
                    x = (ref[0] + ref[2]) / 2
                    sky = ol.skyline(body, x - half, x + half, "above")
                    y = max(ref[1], (sky or ref[1]) + self.gap_above * self.opt.v_gap)
                else:
                    tr = ol.top_region(body, 0.04 * self.upm)
                    x = tr[0]
                    if form == "fina":
                        # keep clear of the join: the letter before may carry
                        # dots of its own right there (تێ, نێ)
                        bb = ol.union_bounds(body)
                        x = min(x, bb[2] - half - 1.0 * self.v_w)
                    sky = ol.skyline(body, x - half, x + half, "above")
                    y = (sky if sky is not None else tr[1]) + self.gap_above * self.opt.v_gap
                return body + self._v_at(x, y)
            if where == "above_dots":
                mb = ol.union_bounds(marks)
                x = (mb[0] + mb[2]) / 2
                sky = ol.skyline(body, x - half, x + half, "above")
                y = (sky if sky is not None else mb[3]) + self.gap_above * self.opt.v_gap
                return body + self._v_at(x, y)
            if where == "below_head":
                ref = self._ref_mark_box(r["x_ref"], form) if r.get("x_ref") else None
                if ref:
                    x = (ref[0] + ref[2]) / 2
                else:
                    x = ol.top_region(body, 0.04 * self.upm)[0]
                sky = ol.skyline(body, x - half, x + half, "below")
                if sky is None:
                    sky = ol.union_bounds(body)[1]
                y = sky - min(self.gap_below, 0.7 * self.dot_size) * self.opt.v_gap - self.v_h
                return body + self._v_at(x, y)
            raise ValueError(where)

        if kind in ("keheh", "gaf"):
            body, marks = self.split_marks(cs, factor=5.5, maxdim=0.42, inside_main=True)
            mode = self.opt.keheh
            remove = False
            if marks:
                if mode == "persian":
                    remove = True
                elif mode == "auto":
                    remove = self._has_top_arm(body)
            shape = body if remove else cs
            if marks and not remove and form in ("base", "isol", "fina"):
                self._note(r, f"{form}: Arabic-style kaf shape kept (font has no Persian-style "
                              f"top stroke) – review, or use keheh='persian'")
            if kind == "keheh":
                if remove:
                    self._note(r, f"{form}: inner hamza-mark removed (Persian/Kurdish style)")
                return shape
            return shape + [self._gaf_bar(body)]
        raise ValueError(kind)

    def _has_top_arm(self, body) -> bool:
        b = ol.union_bounds(body)
        h, w = b[3] - b[1], b[2] - b[0]
        pts = [(x, y) for x, y in ol.sample_points(body) if y >= b[3] - 0.15 * h]
        if not pts:
            return False
        span = max(x for x, _ in pts) - min(x for x, _ in pts)
        return span >= 0.4 * w

    def _envelope_line(self, body):
        """Fit the top stroke of a kaf: returns (x0, x1, slope, sel) or None."""
        b = ol.union_bounds(body)
        h = b[3] - b[1]
        t = self.stroke
        pts = [(x, y) for x, y in ol.sample_points(body) if y >= b[3] - 0.3 * h]
        binw = max(min(t, self.dot_size) / 3, 4)
        env: Dict[int, float] = {}
        for x, y in pts:
            k = int(x // binw)
            env[k] = max(env.get(k, -1e9), y)
        sel = [((k + 0.5) * binw, env[k]) for k in sorted(env)
               if env[k] >= b[3] - 1.6 * t - 0.25 * h]
        if not sel:
            return None
        span = max(x for x, _ in sel) - min(x for x, _ in sel)
        if span < min(2.5 * t, 0.3 * h):
            return None
        n = len(sel)
        mx = sum(x for x, _ in sel) / n
        my = sum(y for _, y in sel) / n
        sxx = sum((x - mx) ** 2 for x, _ in sel) or 1
        a = sum((x - mx) * (y - my) for x, y in sel) / sxx
        a = max(min(a, 1.2), -1.2)
        return min(x for x, _ in sel), max(x for x, _ in sel), a, sel, binw

    def _arm_thickness(self, body, fit) -> float:
        """Thickness of the kaf's top stroke (heavy fonts: thinner than tatweel)."""
        xa, xb, a, sel, binw = fit
        pts = ol.sample_points(body, max(binw / 3, 2))
        vals = []
        for x, top in sel[len(sel) // 5: len(sel) - len(sel) // 5 or None]:
            ys = [py for px, py in pts if abs(px - x) <= binw / 2 and py < top - 0.08 * self.dot_size]
            if ys:
                vals.append(top - max(ys))
        if not vals:
            return self.stroke
        vals.sort()
        v = vals[len(vals) // 2] * math.cos(math.atan(a))
        return max(0.35 * self.stroke, min(self.stroke, v))

    def _kaf_init_slope(self):
        if not hasattr(self, "_kaf_slope"):
            self._kaf_slope = None
            cs = self.letter_contours(0x0643, "init")
            if cs:
                body, _ = self.split_marks(cs, factor=5.5, maxdim=0.42, inside_main=True)
                fit = self._envelope_line(body)
                if fit:
                    self._kaf_slope = (fit[2], fit[1] - fit[0])
                    self._kaf_arm = self._arm_thickness(body, fit)
        return self._kaf_slope

    def _gaf_bar(self, body) -> ol.Contour:
        b = ol.union_bounds(body)
        t = self.stroke
        gap = 0.85 * t
        fit = self._envelope_line(body)
        if fit:
            xa, xb, a, sel, binw = fit
            span = xb - xa
            ang = math.degrees(math.atan(a))
            x0 = xa + 0.12 * span
            length = 0.85 * span / math.cos(math.radians(ang))
            near = [y for x, y in sel if abs(x - x0) <= binw * 2]
            ytop_at_x0 = max(near) if near else sel[0][1]
            clearance = max(y - a * (x - x0) for x, y in sel if x >= x0 - binw)
            th = self._arm_thickness(body, fit)
            gap = min(gap, max(self.gap_above, 0.3 * self.dot_size) + 0.35 * th)
            y0 = max(ytop_at_x0, clearance) + gap
            return ol.orient_like([ol.bar(x0, y0, length, th, ang)], self.sign)[0]
        # only a stem at the top: a stroke above it, slanted like the font's
        # own initial kaf (so it reads as gaf, not as a fatha)
        top = ol.top_region(body, 0.04 * self.upm)
        slope = self._kaf_init_slope()
        if slope and abs(slope[0]) > 0.15:
            a, span = slope
            ang = math.degrees(math.atan(a))
            th = getattr(self, "_kaf_arm", t)
            gap = min(gap, max(self.gap_above, 0.3 * self.dot_size) + 0.35 * th)
            length = max(2.4 * th, 0.6 * span / math.cos(math.radians(ang)))
            dx = length * math.cos(math.radians(ang))
            x0 = top[0] - dx / 2
            bar = ol.bar(x0, top[1] + gap, length, th, ang)
            # clearance measured along the slanted stroke, not over its box
            pts = ol.sample_points(body, 6)
            bb = bar.bounds
            def ylow(x):
                return (top[1] + gap) + a * (x - x0)
            need = max([0.0] + [y + gap - ylow(x) for x, y in pts if bb[0] <= x <= bb[2]])
            if need > 0:
                bar = bar.translated(0, need)
            return ol.orient_like([bar], self.sign)[0]
        # straight stem (geometric / Kufi kafs): a flat stroke over the letter,
        # drawn like a dot-weight stroke at dot distance – never a full-weight
        # slab floating far above (heavy fonts have a very thick tatweel)
        th = max(0.45 * t, min(t, 0.8 * self.dot_size))
        gap = max(self.gap_above, 0.3 * self.dot_size)
        w = b[2] - b[0]
        length = min(max(2.4 * th, 0.6 * w), 0.95 * w)
        x0 = top[3] - length if top[0] > (b[0] + b[2]) / 2 else top[2]
        x0 = min(max(x0, b[0]), b[2] - length)
        bar = ol.bar(x0, top[1] + gap, length, th, 0)
        sky = ol.skyline(body, bar.bounds[0], bar.bounds[2], "above")
        if sky is not None and bar.bounds[1] < sky + gap:
            bar = bar.translated(0, sky + gap - bar.bounds[1])
        return ol.orient_like([bar], self.sign)[0]

    def _derive_lam_ligatures(self, r: dict, alef_family: Set[str]):
        for lam_src in [s for s, m in list(self.M.items()) if r["name"] in m]:
            for st, lig in list(ligatures_starting_with(self.font, lam_src)):
                if len(lig.Component) != 1 or lig.Component[0] not in alef_family:
                    continue
                L = lig.LigGlyph
                key = (r["cp"], L)
                if key in self.memo:
                    continue
                cs = self.contours(L)
                lbody, _ = self.split_marks(cs, factor=6.0)
                tr = ol.top_region(lbody, 0.12 * self.upm, prefer="right")
                if not tr:
                    continue
                half = self.v_w / 2 + 0.15 * self.dot_size
                sky = ol.skyline(cs, tr[0] - half, tr[0] + half, "above")
                y = (sky if sky is not None else tr[1]) + self.gap_above * self.opt.v_gap
                contours = cs + self._v_at(tr[0], y)
                name = self._new_name(f"uni06B5_uni0627.lig{len(self.lig_map) + 1}")
                self.new.append((name, contours, self.font["hmtx"][L][0], L))
                self.bounds_change[name] = (ol.union_bounds(cs), ol.union_bounds(contours))
                self.memo[key] = name
                self.M.setdefault(L, {})[r["name"]] = name
                self.lig_map.setdefault(L, {})[r["name"]] = name

    # ------------------------------------------------------------------ run
    def build(self):
        self._notes: Dict[int, List[str]] = {}
        self.letter_forms: Dict[int, Dict[str, str]] = {}
        self._seeds: Set[str] = set()
        alef_family = set()
        for cp in ALEFS:
            for f in ALL_FORMS:
                g = self.glyph_for(cp, f)
                if g:
                    alef_family.add(g)

        orig_cmap = dict(self.cmap)
        persian = 0x06CC in orig_cmap and 0x06A9 in orig_cmap
        self.report.profile = ("Legacy " + self.opt.legacy.upper() if self.opt.legacy
                               else "Persian (Farsi)" if persian else "Arabic")
        repaired = set()
        repair_body: Dict[int, int] = {}

        def drop(cp):
            """Forget the font's own version of a letter so that it is rebuilt."""
            repaired.add(cp)
            for c in (cp, *PRESENTATION_FORMS.get(cp, {}).values()):
                self.cmap.pop(c, None)
                orig_cmap.pop(c, None)
                if c != cp:
                    for t in self.font["cmap"].tables:
                        if t.isUnicode():
                            t.cmap.pop(c, None)

        if (not self.opt.only or 0x06CC in self.opt.only) and self._dotted_kurdish_yeh():
            drop(0x06CC)
            self.report.warnings.append(
                "ی: the font's own ی had the two dots of ي at the end of words – rebuilt dotless")
        for r in RECIPES:
            if r["kind"] == "v" and r["cp"] in self.cmap and (
                    not self.opt.only or r["cp"] in self.opt.only):
                bad = self._misplaced_v(r, orig_cmap)
                if bad:
                    # keep the letter body the font itself chose (e.g. its long
                    # ى for ێ), only the v is placed anew
                    seq = self.decomp.get(self.cmap[r["cp"]])
                    if seq:
                        body_cp = next((c for c, g in sorted(orig_cmap.items())
                                        if g == seq[0] and 0x0620 <= c <= 0x06FF), None)
                        if body_cp:
                            repair_body[r["cp"]] = body_cp
                    drop(r["cp"])
                    self.report.warnings.append(
                        f"{chr(r['cp'])}: the font's own v sat far from the letter ({bad}) – rebuilt")
        self._repaired = repaired
        for r in RECIPES:
            cp, ch = r["cp"], chr(r["cp"])
            if self.opt.only and cp not in self.opt.only:
                continue
            if isinstance(r["template"], tuple):
                tpl = next((t for t in r["template"] if t in orig_cmap), r["template"][-1])
                r = dict(r, template=tpl)
            if cp in self.cmap:
                self.report.letters.append(LetterReport(ch, cp, "exists"))
                continue
            if cp in repair_body and repair_body[cp] != r["template"]:
                r = dict(r, template=repair_body[cp])
                if repair_body[cp] == 0x0649 and 0x064A in orig_cmap:
                    # ى joins like ي but has no dots: the joined forms of ێ
                    # (which keep two dots) come from ي
                    r["sources"] = {"init": (0x064A, "init"), "medi": (0x064A, "medi")}
            if cp == 0x06CC and cp in repaired and 0x064A in orig_cmap:
                # the font's ی behaves like its ي: rebuild every form from ي
                # (its own joining behaviour), only the dots below are removed
                r = dict(r, template=0x064A, sources={})
            start = len(self.new)
            forms = r.get("forms", ALL_FORMS)
            sources = r.get("sources", {})
            got: Dict[str, str] = {}
            seeds: Dict[str, Tuple[str, int]] = {}
            for form in forms:
                scp, sform = sources.get(form, (r["template"], form))
                g = self.glyph_for(scp, sform)
                if g is None:
                    continue
                cs = self.letter_contours(scp, sform)
                if not cs:
                    continue
                self._seeds.add(g)
                seeds[form] = (g, scp)
            for form in forms:
                if form in seeds:
                    scp, sform = sources.get(form, (r["template"], form))
                    dst = self.derive(r, seeds[form][0], form, self.letter_contours(scp, sform))
                    if dst:
                        got[form] = dst
            # contextual / stylistic alternates (joining forms first, so that an
            # alternate shared by several forms is built like a connected form)
            for form in ("medi", "init", "fina", "isol", "base"):
                if form not in seeds or form not in got:
                    continue
                if self.donor is not None and self.donor.wants(cp):
                    continue
                g, scp = seeds[form]
                sform = sources.get(form, (r["template"], form))[1]
                marks = self.form_marks(scp, sform)
                queue, seen = [g], {g}
                while queue and len(seen) < 80:
                    cur = queue.pop()
                    for alt in single_alternates(self.font, cur, self.forms.form_lookups | self.forms.index_lookups):
                        if alt not in seen:
                            seen.add(alt)
                            acs = self.compose(alt, marks) if marks else None
                            if marks and acs is None:
                                continue
                            if self.derive(r, alt, form, acs):
                                queue.append(alt)
            if "base" not in got:
                self.report.letters.append(LetterReport(
                    ch, cp, "failed", notes=self._notes.get(cp, []) +
                    [f"template {chr(r['template'])} missing or unusable"]))
                continue
            if r.get("ligatures"):
                self._derive_lam_ligatures(r, alef_family)
            # remember explicit joining-form mappings (for mixed-source letters)
            for form in FORM_SUFFIX:
                if form in got and got[form] != got["base"]:
                    scp, sform = sources.get(form, (r["template"], form))
                    tbase = self.glyph_for(scp)
                    st = self.forms.subtable_for(form, tbase)
                    if st is not None:
                        self.explicit_forms.append((st, got["base"], got[form]))
                    else:
                        self._note(r, f"font has no '{form}' feature; form unused")
            self.letter_forms[cp] = got
            self.report.letters.append(LetterReport(
                ch, cp, "added", glyphs=[n for n, *_ in self.new[start:]],
                notes=([("repaired: dots below removed" if cp == 0x06CC else "repaired: v mark re-placed")]
                       if cp in repaired else [])
                + self._notes.get(cp, [])))

        self._digits()
        if self.opt.latin:
            from .latin import LatinBuilder
            LatinBuilder(self).build()
        if not self.new:
            return self.report
        self._commit_glyphs()
        self._add_cmap()
        self._ensure_joiners()

        def shift(dst, y):
            ob, nb = self.bounds_change.get(dst, (None, None))
            if not ob or not nb:
                return 0
            mid = (ob[1] + ob[3]) / 2
            if y >= mid:
                return max(0.0, nb[3] - ob[3])
            return min(0.0, nb[1] - ob[1])

        LayoutCloner(self.font, self.M, shift, self.xshift).run(self.lig_map)
        for st, base, form in self.explicit_forms:
            set_one_to_one(st, base, form)
        self._legacy_presentation_forms()
        self._no_joining_forms_for_right_joiners()
        self._kurdish_heh()
        self._kurdish_yeh()
        self._fix_vmetrics()
        if self.opt.fix_collisions:
            from .collisions import add_collision_kerning
            n = add_collision_kerning(self)
            if n:
                self.report.warnings.append(
                    f"{n} letters given room on their right: their strokes reached into the letter or word before")
        if self.variable:
            self._add_variations()
        self.report.new_glyph_count = len(self.new)
        return self.report

    # ------------------------------------------------------------- writing
    def _commit_glyphs(self):
        font = self.font
        order = list(font.getGlyphOrder())
        names = [n for n, *_ in self.new]
        hmtx = font["hmtx"]
        if "glyf" in font:
            from fontTools.pens.ttGlyphPen import TTGlyphPen
            glyf = font["glyf"]
            for name, contours, width, src in self.new:
                glyf.glyphs[name] = self._tt_glyph(contours)
            font.setGlyphOrder(order + names)
            glyf.glyphOrder = order + names
            for name, contours, width, src in self.new:
                g = glyf[name]
                g.recalcBounds(glyf)
                hmtx[name] = (width, getattr(g, "xMin", 0) if g.numberOfContours else 0)
        else:
            from fontTools.pens.t2CharStringPen import T2CharStringPen
            cff = font["CFF "].cff
            top = cff.topDictIndex[0]
            cs = top.CharStrings
            for name, contours, width, src in self.new:
                if hasattr(top, "FDArray") and getattr(top, "FDSelect", None) is not None:
                    fd_index = top.FDSelect[order.index(src)] if src in order else 0
                    private = top.FDArray[fd_index].Private
                    top.FDSelect.append(fd_index)
                else:
                    private = top.Private
                nominal = getattr(private, "nominalWidthX", 0)
                pen = T2CharStringPen(width - nominal, None)
                for c in contours:
                    c.replay(pen)
                charstring = pen.getCharString(private=private, globalSubrs=cff.GlobalSubrs)
                if cs.charStringsAreIndexed:
                    cs.charStringsIndex.append(charstring)
                    cs.charStrings[name] = len(cs.charStringsIndex) - 1
                else:
                    cs.charStrings[name] = charstring
                top.charset.append(name)
                b = ol.union_bounds(contours)
                hmtx[name] = (width, int(round(b[0])) if b else 0)
            font.setGlyphOrder(order + names)
        if "vmtx" in font:
            for name, _, _, src in self.new:
                font["vmtx"][name] = font["vmtx"][src]
        if "GDEF" in font and font["GDEF"].table.GlyphClassDef is None:
            pass
        self.gs = font.getGlyphSet()

    @staticmethod
    def _tt_glyph(contours):
        from fontTools.pens.cu2quPen import Cu2QuPen
        from fontTools.pens.ttGlyphPen import TTGlyphPen
        pen = TTGlyphPen(None)
        qpen = Cu2QuPen(pen, max_err=1.0, reverse_direction=False)
        for c in contours:
            c.replay(qpen)
        return pen.glyph()

    def _add_variations(self):
        """Give the new glyphs gvar deltas by converting the font again at every
        axis extreme and comparing outlines point by point."""
        import dataclasses
        from fontTools.ttLib.tables.TupleVariation import TupleVariation
        from fontTools.varLib import instancer
        font = self.font
        axes = font["fvar"].axes
        gvar, glyf = font["gvar"], font["glyf"]
        for n in font.getGlyphOrder():
            gvar.variations.setdefault(n, [])
        names = [n for n, *_ in self.new]
        ok = {n: 0 for n in names}
        masters = 0
        for a in axes:
            for end, peak in ((a.minValue, -1.0), (a.maxValue, 1.0)):
                if end == a.defaultValue:
                    continue
                loc = {x.axisTag: x.defaultValue for x in axes}
                loc[a.axisTag] = end
                self.log(f"  master {a.axisTag}={end:g} …")
                inst = instancer.instantiateVariableFont(TTFont(self.src_path), loc)
                opt2 = dataclasses.replace(self.opt, keep_variable=False, instance={}, rename=False)
                try:
                    m = Converter(inst, opt2, log=lambda *x: None)
                    m.build()
                except Exception as e:
                    self.report.warnings.append(f"master {a.axisTag}={end:g} failed: {e}")
                    continue
                masters += 1
                mnew = {n: (cs, w) for n, cs, w, _ in m.new}
                for n, cs, w, _ in self.new:
                    if n not in mnew:
                        continue
                    g0 = glyf[n]
                    g1 = self._tt_glyph(mnew[n][0])
                    if g0.numberOfContours <= 0:
                        ok[n] += 1
                        continue
                    if (g0.numberOfContours != g1.numberOfContours
                            or list(g0.endPtsOfContours) != list(g1.endPtsOfContours)
                            or list(g0.flags) != list(g1.flags)):
                        continue
                    deltas = [(x1 - x0, y1 - y0) for (x0, y0), (x1, y1)
                              in zip(g0.coordinates, g1.coordinates)]
                    deltas += [(0, 0), (mnew[n][1] - w, 0), (0, 0), (0, 0)]
                    if any(dx or dy for dx, dy in deltas):
                        gvar.variations[n].append(TupleVariation(
                            {a.axisTag: (min(peak, 0.0), peak, max(peak, 0.0))}, deltas))
                    ok[n] += 1
        static = [n for n in names if ok[n] < masters]
        if "HVAR" in font:
            del font["HVAR"]
            try:
                from fontTools.varLib.hvar import add_HVAR   # fontTools >= 4.53
                add_HVAR(font)
            except ImportError:
                pass            # advances then vary through gvar phantom points
        if "VVAR" in font:
            del font["VVAR"]
        self.report.warnings.append(
            f"Variable font kept variable: {len(names) - len(static)}/{len(names)} new glyphs "
            f"follow all axes" + (f"; static (default design only): {', '.join(static[:8])}"
                                  + ("…" if len(static) > 8 else "") if static else ""))

    def _add_cmap(self):
        for cp, name in self.extra_cmap.items():
            for t in self.font["cmap"].tables:
                if t.isUnicode():
                    t.cmap[cp] = name
            self.cmap[cp] = name
        for cp, got in self.letter_forms.items():
            for t in self.font["cmap"].tables:
                if t.isUnicode():
                    t.cmap[cp] = got["base"]
            self.cmap[cp] = got["base"]

    def _digits(self):
        """Persian-only fonts: give Kurdish ٠١٢٣٤٥٦٧٨٩ (U+0660..) a glyph."""
        if self.opt.only:
            return
        missing = [i for i, cp in enumerate(ARABIC_DIGITS) if cp not in self.cmap]
        if not missing:
            return
        done, persian_shape = [], []
        for i in missing:
            g = self.cmap.get(PERSIAN_DIGITS[i])
            if not g:
                continue
            for t in self.font["cmap"].tables:
                if t.isUnicode():
                    t.cmap[ARABIC_DIGITS[i]] = g
            self.cmap[ARABIC_DIGITS[i]] = g
            done.append(chr(ARABIC_DIGITS[i]))
            if i not in DIGITS_SAME_SHAPE:
                persian_shape.append(chr(ARABIC_DIGITS[i]))
        if done:
            self.report.warnings.append(
                "Arabic-Indic digits " + "".join(done) + " mapped to the font's Persian digits"
                + (f" ({''.join(persian_shape)} keep the Persian shape ۴۵۶)" if persian_shape else ""))

    def _ensure_joiners(self):
        empty = []
        for cp in (0x200C, 0x200D):
            if cp not in self.cmap:
                empty.append(cp)
        if not empty:
            return
        order = list(self.font.getGlyphOrder())
        added = []
        for cp in empty:
            name = self._new_name(f"uni{cp:04X}")
            if "glyf" in self.font:
                from fontTools.pens.ttGlyphPen import TTGlyphPen
                self.font["glyf"].glyphs[name] = TTGlyphPen(None).glyph()
            else:
                from fontTools.pens.t2CharStringPen import T2CharStringPen
                cff = self.font["CFF "].cff
                top = cff.topDictIndex[0]
                private = top.Private if hasattr(top, "Private") else top.FDArray[0].Private
                if getattr(top, "FDSelect", None) is not None:
                    top.FDSelect.append(0)
                pen = T2CharStringPen(0 - getattr(private, "nominalWidthX", 0), None)
                csx = pen.getCharString(private=private, globalSubrs=cff.GlobalSubrs)
                chs = top.CharStrings
                if chs.charStringsAreIndexed:
                    chs.charStringsIndex.append(csx)
                    chs.charStrings[name] = len(chs.charStringsIndex) - 1
                else:
                    chs.charStrings[name] = csx
                top.charset.append(name)
            self.font["hmtx"][name] = (0, 0)
            added.append(name)
            for t in self.font["cmap"].tables:
                if t.isUnicode():
                    t.cmap[cp] = name
        self.font.setGlyphOrder(order + added)
        if "glyf" in self.font:
            self.font["glyf"].glyphOrder = order + added
        if "GDEF" in self.font and self.font["GDEF"].table.GlyphClassDef:
            pass

    def _no_joining_forms_for_right_joiners(self):
        """ە ڕ ژ ۆ never connect to the next letter. HarfBuzz/DirectWrite know
        that from Unicode, but some layout engines (Adobe's composer in
        Photoshop/Illustrator) apply any 'init'/'medi' substitution the font
        offers – a copied ه then joins the next letter (دەکا → دهکا)."""
        gsub = self.font.get("GSUB")
        if gsub is None:
            return
        from .layout import real_subtables
        t = gsub.table
        jl = {i for fr in t.FeatureList.FeatureRecord if fr.FeatureTag in ("init", "medi")
              for i in fr.Feature.LookupListIndex}
        glyphs = set()
        for r in RECIPES:
            if tuple(r.get("forms", ALL_FORMS)) != ("base", "isol", "fina"):
                continue
            got = self.letter_forms.get(r["cp"])
            if got:
                glyphs |= set(got.values())
        if not glyphs:
            return
        removed = 0
        for i in jl:
            for st in real_subtables(t.LookupList.Lookup[i]):
                m = getattr(st, "mapping", None)
                if isinstance(m, dict):
                    for g in glyphs & set(m):
                        del m[g]
                        removed += 1
        if removed:
            self.log(f"removed {removed} initial/medial substitutions of right-joining letters")

    def _legacy_presentation_forms(self):
        if not self.opt.legacy_forms:
            return
        # only if the font already maps Arabic Presentation Forms-B
        if not any(0xFE70 <= cp <= 0xFEFF for cp in self.cmap):
            return
        for cp, got in self.letter_forms.items():
            pf = PRESENTATION_FORMS.get(cp)
            if not pf:
                continue
            for form, pcp in pf.items():
                if pcp in self.cmap:
                    continue
                g = got.get(form) or got["base"]
                for t in self.font["cmap"].tables:
                    if t.isUnicode():
                        t.cmap[pcp] = g

    def _kurdish_heh(self):
        """Kurdish text: show ه (h) with the two-eyed ھ shapes so that it can
        never be confused with ە (e). Arabic/Persian text is not affected."""
        mode = self.opt.kurdish_heh
        if mode == "off" or 0x0647 not in self.cmap or 0x06BE not in self.cmap:
            return
        if 0x06BE not in self.letter_forms:          # font had its own ھ already
            pass
        heh, doach = self.cmap[0x0647], self.cmap[0x06BE]
        if add_language_substitution(self.font, {heh: doach}, everywhere=(mode == "always")):
            self.report.warnings.append(
                "ه is drawn as ھ for " + ("ALL text (Arabic too!)" if mode == "always"
                                           else "Kurdish-tagged text (lang=ckb); Arabic unchanged"))

    def _kurdish_yeh(self):
        """Text typed with the Arabic ي (U+064A) – common on Arabic keyboards –
        shows the Kurdish ی shapes (no dots at the end of a word)."""
        mode = self.opt.arabic_yeh
        if mode == "off" or 0x064A not in self.cmap or 0x06CC not in self.cmap:
            return
        if self.is_decomposed(0x064A):
            return
        ya, kya = self.cmap[0x064A], self.cmap[0x06CC]
        if ya == kya:
            return
        if add_language_substitution(self.font, {ya: kya}, everywhere=(mode == "always")):
            self.report.warnings.append(
                "ي is drawn as ی for " + ("ALL text (Arabic too!)" if mode == "always"
                                           else "Kurdish-tagged text (lang=ckb); Arabic unchanged"))

    def _fix_vmetrics(self):
        if not self.opt.fix_vmetrics or "OS/2" not in self.font:
            return
        os2 = self.font["OS/2"]
        # main letter forms only: a rare stylistic/contextual alternate (e.g. the
        # lam of a special Allah ligature) must not change every line's spacing
        main = [b for n, b in self.bounds_change.items() if b[1] and ".alt" not in n] or \
            [b for b in self.bounds_change.values() if b[1]]
        ymax = max(b[1][3] for b in main)
        ymin = min(b[1][1] for b in main)
        if ymax > os2.usWinAscent:
            self.report.warnings.append(
                f"usWinAscent raised {os2.usWinAscent} → {int(math.ceil(ymax))} to avoid clipping on Windows")
            os2.usWinAscent = int(math.ceil(ymax))
        if -ymin > os2.usWinDescent:
            self.report.warnings.append(
                f"usWinDescent raised {os2.usWinDescent} → {int(math.ceil(-ymin))} to avoid clipping on Windows")
            os2.usWinDescent = int(math.ceil(-ymin))

    # ---------------------------------------------------------------- names
    def _rename(self):
        name = self.font["name"]
        old_fam = name.getBestFamilyName() or "Font"
        new_fam = self.opt.family_name or f"{old_fam} {self.opt.suffix}".strip()
        rf = self.opt.replace_family
        full_fam = new_fam
        if self.opt.family_name and rf and old_fam.startswith(rf) and old_fam != rf:
            # "Tajawal Medium" -> "Pescheng 01 Medium" (keep the style part)
            full_fam = self.opt.family_name + old_fam[len(rf):]
            old_fam = rf
        old_ps = name.getDebugName(6) or old_fam.replace(" ", "")
        old_ps_fam = old_ps.split("-")[0]
        new_ps_fam = re.sub(r"[^A-Za-z0-9]", "", new_fam) or "KurdishFont"
        if not re.sub(r"[^A-Za-z0-9]", "", new_fam):
            new_ps_fam = old_ps_fam + "Kurdish"
        for rec in list(name.names):
            if rec.nameID not in (1, 3, 4, 6, 16, 18, 20, 21):
                continue
            try:
                s = rec.toUnicode()
            except Exception:
                continue
            if rec.nameID in (6, 20):
                s2 = s.replace(old_ps_fam, new_ps_fam, 1)
                if s2 != s:      # "Pescheng02--Style" (odd source names) -> "Pescheng02-Style"
                    s2 = re.sub(r"-{2,}", "-", re.sub(r"[^A-Za-z0-9-]", "", s2)).strip("-")[:63]
            else:
                s2 = s.replace(old_fam, new_fam).replace(old_ps_fam, new_ps_fam) \
                    if rec.nameID == 3 else s.replace(old_fam, new_fam)
            if s2 != s:
                try:
                    rec.string = s2
                    rec.toBytes()
                except Exception:
                    name.names.remove(rec)
        if "CFF " in self.font:
            cff = self.font["CFF "].cff
            top = cff.topDictIndex[0]
            psn = name.getDebugName(6)
            if psn:
                cff.fontNames[0] = psn
            for attr in ("FamilyName", "FullName"):
                v = getattr(top, attr, None)
                if v:
                    setattr(top, attr, v.replace(old_fam, new_fam))
        self.report.family = full_fam

    def save(self, out_path: str):
        if self.opt.rename:
            self._rename()
        else:
            self.report.family = self.font["name"].getBestFamilyName()
        if "CFF " in self.font and "post" in self.font and self.font["post"].formatType == 2:
            # glyph names live in CFF; post v2 in OTF is invalid for OTS/browsers
            self.font["post"].formatType = 3.0
        for tag in ("DSIG", "hdmx", "LTSH", "VDMX"):
            if tag in self.font:
                del self.font[tag]
        ext = out_path.lower().rsplit(".", 1)[-1]
        self.font.flavor = ext if ext in ("woff", "woff2") else None
        self.font.save(out_path)


def convert(src: str, dst: str, options: Optional[Options] = None, log=print) -> Report:
    c = Converter(src, options, log)
    c.build()
    c.save(dst)
    return c.report
