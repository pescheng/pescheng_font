"""OpenType layout cloning.

Given a *clone map* ``M[src][target] = dst`` this module makes every new glyph
``dst`` behave like its template glyph ``src`` in GSUB, GPOS, GDEF and the
legacy ``kern`` table: same joining forms, contextual alternates, kerning
classes, mark anchors (adjusted for the new marks), cursive anchors, ...

New glyphs are always appended at the end of the glyph order, so appending
them to Coverage tables keeps those tables sorted, which keeps every parallel
array (PairSet, BaseRecord, EntryExitRecord, ...) valid.
"""
from __future__ import annotations

import copy
from typing import Callable, Dict, List, Optional, Tuple

from fontTools.ttLib.tables import otTables as ot

FORM_FEATURES = ("isol", "init", "medi", "fina")
CloneMap = Dict[str, Dict[str, str]]          # src -> {target: dst}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def real_subtables(lookup):
    for st in lookup.SubTable:
        if isinstance(st, (ot.ExtensionSubst, ot.ExtensionPos)):
            yield st.ExtSubTable
        else:
            yield st


def _features_for_script(table, scripts=("arab",)):
    """Indices of features reachable from the given scripts (all if none)."""
    idx = set()
    if table.ScriptList:
        for sr in table.ScriptList.ScriptRecord:
            if sr.ScriptTag not in scripts:
                continue
            langs = [sr.Script.DefaultLangSys] + [r.LangSys for r in sr.Script.LangSysRecord]
            for ls in langs:
                if ls is not None:
                    idx.update(ls.FeatureIndex)
                    if ls.ReqFeatureIndex != 0xFFFF:
                        idx.add(ls.ReqFeatureIndex)
    if not idx and table.FeatureList:
        idx = set(range(table.FeatureList.FeatureCount))
    return idx


def one_to_one(st):
    """Mapping of a SingleSubst, or of a MultipleSubst whose sequences all have
    length 1 (a common way to encode joining forms), else None."""
    if isinstance(st, ot.SingleSubst):
        return st.mapping
    if isinstance(st, ot.MultipleSubst):
        return {k: v[0] for k, v in st.mapping.items() if len(v) == 1}
    return None


def set_one_to_one(st, inp, out):
    if isinstance(st, ot.MultipleSubst):
        st.mapping[inp] = [out]
    else:
        st.mapping[inp] = out


class FormIndex:
    """Find the init/medi/fina/isol glyphs of each letter from GSUB."""

    def __init__(self, font):
        self.map: Dict[Tuple[str, str], Tuple[object, str]] = {}
        # (form, base) -> marks, for forms that split into body + dot marks
        self.split: Dict[Tuple[str, str], List[str]] = {}
        self.first_subtable: Dict[str, object] = {}
        self.form_lookups = set()
        self.index_lookups = set()     # lookups used only by 'aalt'
        gsub = font.get("GSUB")
        if gsub is None or gsub.table.FeatureList is None or gsub.table.LookupList is None:
            return
        t = gsub.table
        gdef = font.get("GDEF")
        classes = (gdef.table.GlyphClassDef.classDefs
                   if gdef is not None and gdef.table.GlyphClassDef else {})
        used, aalt = set(), set()
        for fr in t.FeatureList.FeatureRecord:
            (aalt if fr.FeatureTag == "aalt" else used).update(fr.Feature.LookupListIndex)
        self.index_lookups = aalt - used
        for fi in sorted(_features_for_script(t)):
            fr = t.FeatureList.FeatureRecord[fi]
            if fr.FeatureTag not in FORM_FEATURES:
                continue
            for li in fr.Feature.LookupListIndex:
                self.form_lookups.add(li)
                for st in real_subtables(t.LookupList.Lookup[li]):
                    if isinstance(st, ot.MultipleSubst) and classes:
                        for b, seq in st.mapping.items():
                            if (len(seq) > 1 and classes.get(seq[0]) != 3
                                    and all(classes.get(x) == 3 for x in seq[1:])
                                    and (fr.FeatureTag, b) not in self.map):
                                self.map[(fr.FeatureTag, b)] = (st, seq[0])
                                self.split[(fr.FeatureTag, b)] = list(seq[1:])
                                self.first_subtable.setdefault(fr.FeatureTag, st)
                    pairs = one_to_one(st)
                    if pairs is None:
                        continue
                    self.first_subtable.setdefault(fr.FeatureTag, st)
                    for b, f in pairs.items():
                        self.map.setdefault((fr.FeatureTag, b), (st, f))

    @property
    def has_shaping(self) -> bool:
        return bool(self.map)

    def form(self, base: str, tag: str) -> Optional[str]:
        hit = self.map.get((tag, base))
        return hit[1] if hit else None

    def subtable_for(self, tag: str, base: str):
        hit = self.map.get((tag, base))
        return hit[0] if hit else self.first_subtable.get(tag)


def single_alternates(font, glyph: str, skip_lookups=()) -> List[str]:
    """Outputs of single/alternate substitutions applied to *glyph*."""
    gsub = font.get("GSUB")
    out = []
    if gsub is None or gsub.table.LookupList is None:
        return out
    for li, lk in enumerate(gsub.table.LookupList.Lookup):
        if li in skip_lookups:
            continue
        for st in real_subtables(lk):
            m = one_to_one(st)
            if m is not None and glyph in m:
                out.append(m[glyph])
            elif isinstance(st, ot.AlternateSubst) and glyph in st.alternates:
                out.extend(st.alternates[glyph])
    return out


def ligatures_starting_with(font, glyph: str):
    """Yield (subtable, Ligature) for ligatures whose first component is *glyph*."""
    gsub = font.get("GSUB")
    if gsub is None or gsub.table.LookupList is None:
        return
    for lk in gsub.table.LookupList.Lookup:
        for st in real_subtables(lk):
            if isinstance(st, ot.LigatureSubst) and glyph in st.ligatures:
                for lig in st.ligatures[glyph]:
                    yield st, lig


# ---------------------------------------------------------------------------
# the cloner
# ---------------------------------------------------------------------------
class LayoutCloner:
    def __init__(self, font, clones: CloneMap,
                 anchor_shift: Callable[[str, float], float], xshift=None):
        """*anchor_shift(dst, y)* returns the vertical shift for an anchor at y;
        *xshift[dst]* is a horizontal shift (glyphs whose outline was moved)."""
        self.font = font
        self.M = clones
        self.shift = anchor_shift
        self.xshift = xshift or {}
        order = font.getGlyphOrder()
        self.gid = {g: i for i, g in enumerate(order)}
        # (src, dst) pairs sorted by dst gid -> keeps coverage appends sorted
        self.pairs = sorted(((s, d) for s, m in clones.items() for d in m.values()),
                            key=lambda p: self.gid[p[1]])
        self.log: List[str] = []

    # -- generic table pieces -----------------------------------------------
    def _cov(self, cov):
        if cov is None:
            return
        have = set(cov.glyphs)
        for s, d in self.pairs:
            if s in have and d not in have:
                cov.glyphs.append(d)
                have.add(d)

    def _classdef(self, cd):
        if cd is None:
            return
        for s, d in self.pairs:
            if s in cd.classDefs and d not in cd.classDefs:
                cd.classDefs[d] = cd.classDefs[s]

    def _parallel(self, cov, arr, fix=None) -> int:
        """Append dst to *cov* and a copy of src's record to list *arr*."""
        added = 0
        index = {g: i for i, g in enumerate(cov.glyphs)}
        for s, d in self.pairs:
            if s in index and d not in index:
                rec = copy.deepcopy(arr[index[s]])
                if fix:
                    fix(rec, d)
                cov.glyphs.append(d)
                arr.append(rec)
                index[d] = len(cov.glyphs) - 1
                added += 1
        return added

    def _shift_anchor(self, anchor, dst):
        if anchor is None:
            return
        dy = self.shift(dst, anchor.YCoordinate)
        dx = self.xshift.get(dst, 0)
        if dx:
            anchor.XCoordinate = int(round(anchor.XCoordinate + dx))
        if dy:
            anchor.YCoordinate = int(round(anchor.YCoordinate + dy))
        if dx or dy:
            # device/variation deltas and contour points no longer apply
            if anchor.Format == 2:
                anchor.Format = 1
                del anchor.AnchorPoint

    def _context(self, st):
        """Context / chaining context subtables (GSUB 5/6, GPOS 7/8)."""
        fmt = st.Format
        if fmt == 1:
            cov = st.Coverage
            for attr in ("SubRuleSet", "ChainSubRuleSet", "PosRuleSet", "ChainPosRuleSet"):
                arr = getattr(st, attr, None)
                if arr is not None:
                    n = self._parallel(cov, arr)
                    cnt = attr + "Count"
                    if hasattr(st, cnt):
                        setattr(st, cnt, len(arr))
                    break
        elif fmt == 2:
            self._cov(st.Coverage)
            for attr in ("ClassDef", "BacktrackClassDef", "InputClassDef", "LookAheadClassDef"):
                self._classdef(getattr(st, attr, None))
        elif fmt == 3:
            for attr in ("Coverage", "InputCoverage", "BacktrackCoverage", "LookAheadCoverage"):
                for c in getattr(st, attr, None) or []:
                    self._cov(c)

    # -- GSUB -----------------------------------------------------------------
    def gsub(self, ligature_map: Dict[str, Dict[str, str]]):
        tbl = self.font.get("GSUB")
        if tbl is None or tbl.table.LookupList is None:
            return
        for lk in tbl.table.LookupList.Lookup:
            for st in real_subtables(lk):
                if isinstance(st, (ot.SingleSubst, ot.MultipleSubst)):
                    # MultipleSubst: only 1->1 sequences are cloned; real
                    # decompositions (skeleton + Arabic dots) are skipped.
                    for inp, out in list(one_to_one(st).items()):
                        for tgt, dst in self.M.get(inp, {}).items():
                            out2 = self.M.get(out, {}).get(tgt)
                            if out2 and dst not in st.mapping:
                                set_one_to_one(st, dst, out2)
                elif isinstance(st, ot.AlternateSubst):
                    for inp, alts in list(st.alternates.items()):
                        for tgt, dst in self.M.get(inp, {}).items():
                            alts2 = [self.M[a][tgt] for a in alts if tgt in self.M.get(a, {})]
                            if alts2 and dst not in st.alternates:
                                st.alternates[dst] = alts2
                elif isinstance(st, ot.LigatureSubst):
                    for first, ligs in list(st.ligatures.items()):
                        for tgt, dst in self.M.get(first, {}).items():
                            new = []
                            for lig in ligs:
                                lg = ligature_map.get(lig.LigGlyph, {}).get(tgt)
                                if lg:
                                    nl = ot.Ligature()
                                    nl.Component = list(lig.Component)
                                    nl.CompCount = lig.CompCount
                                    nl.LigGlyph = lg
                                    new.append(nl)
                            if new:
                                st.ligatures.setdefault(dst, []).extend(new)
                elif isinstance(st, (ot.ContextSubst, ot.ChainContextSubst)):
                    self._context(st)
                elif isinstance(st, ot.ReverseChainSingleSubst):
                    idx = {g: i for i, g in enumerate(st.Coverage.glyphs)}
                    for s, d in self.pairs:
                        if s in idx and d not in idx:
                            out = st.Substitute[idx[s]]
                            tgt = next((t for t, x in self.M[s].items() if x == d), None)
                            out2 = self.M.get(out, {}).get(tgt)
                            if out2:
                                st.Coverage.glyphs.append(d)
                                st.Substitute.append(out2)
                                idx[d] = len(st.Coverage.glyphs) - 1
                    st.GlyphCount = len(st.Substitute)
                    for c in (st.BacktrackCoverage or []) + (st.LookAheadCoverage or []):
                        self._cov(c)

    # -- GPOS -----------------------------------------------------------------
    def gpos(self):
        tbl = self.font.get("GPOS")
        if tbl is None or tbl.table.LookupList is None:
            return
        for lk in tbl.table.LookupList.Lookup:
            for st in real_subtables(lk):
                if isinstance(st, ot.SinglePos):
                    if st.Format == 1:
                        self._cov(st.Coverage)
                    else:
                        self._parallel(st.Coverage, st.Value)
                        st.ValueCount = len(st.Value)
                elif isinstance(st, ot.PairPos):
                    if st.Format == 1:
                        # as second glyph
                        for ps in st.PairSet:
                            have = {r.SecondGlyph for r in ps.PairValueRecord}
                            recs = {r.SecondGlyph: r for r in ps.PairValueRecord}
                            for s, d in self.pairs:
                                if s in recs and d not in have:
                                    r = copy.deepcopy(recs[s])
                                    r.SecondGlyph = d
                                    ps.PairValueRecord.append(r)
                                    have.add(d)
                            ps.PairValueCount = len(ps.PairValueRecord)
                        # as first glyph
                        self._parallel(st.Coverage, st.PairSet)
                        st.PairSetCount = len(st.PairSet)
                    else:
                        self._cov(st.Coverage)
                        self._classdef(st.ClassDef1)
                        self._classdef(st.ClassDef2)
                elif isinstance(st, ot.CursivePos):
                    def fixc(rec, d):
                        if d in self.xshift:          # trimmed: no exit stroke
                            rec.ExitAnchor = None
                            if rec.EntryAnchor is not None:
                                rec.EntryAnchor.XCoordinate = int(round(
                                    rec.EntryAnchor.XCoordinate + self.xshift[d]))
                    self._parallel(st.Coverage, st.EntryExitRecord, fixc)
                    st.EntryExitCount = len(st.EntryExitRecord)
                elif isinstance(st, ot.MarkBasePos):
                    def fix(rec, d):
                        for a in rec.BaseAnchor or []:
                            self._shift_anchor(a, d)
                    self._parallel(st.BaseCoverage, st.BaseArray.BaseRecord, fix)
                    st.BaseArray.BaseCount = len(st.BaseArray.BaseRecord)
                elif isinstance(st, ot.MarkLigPos):
                    def fixl(rec, d):
                        for comp in rec.ComponentRecord:
                            for a in comp.LigatureAnchor or []:
                                self._shift_anchor(a, d)
                    self._parallel(st.LigatureCoverage, st.LigatureArray.LigatureAttach, fixl)
                    st.LigatureArray.LigatureCount = len(st.LigatureArray.LigatureAttach)
                elif isinstance(st, ot.MarkMarkPos):
                    pass
                elif isinstance(st, (ot.ContextPos, ot.ChainContextPos)):
                    self._context(st)

    # -- GDEF / kern ---------------------------------------------------------
    def gdef(self):
        tbl = self.font.get("GDEF")
        if tbl is None:
            return
        t = tbl.table
        self._classdef(t.GlyphClassDef)
        if getattr(t, "MarkGlyphSetsDef", None):
            for c in t.MarkGlyphSetsDef.Coverage:
                self._cov(c)
        if getattr(t, "LigCaretList", None):
            self._parallel(t.LigCaretList.Coverage, t.LigCaretList.LigGlyph)
            t.LigCaretList.LigGlyphCount = len(t.LigCaretList.LigGlyph)

    def kern(self):
        tbl = self.font.get("kern")
        if tbl is None:
            return
        for sub in tbl.kernTables:
            if getattr(sub, "format", None) != 0:
                continue
            pairs = dict(sub.kernTable)
            for (a, b), v in pairs.items():
                for da in [a] + list(self.M.get(a, {}).values()):
                    for db in [b] + list(self.M.get(b, {}).values()):
                        if (da, db) != (a, b):
                            sub.kernTable.setdefault((da, db), v)

    def run(self, ligature_map):
        self.gdef()
        self.gsub(ligature_map)
        self.gpos()
        self.kern()


# ---------------------------------------------------------------------------
# Kurdish language system
# ---------------------------------------------------------------------------
def _sort_features(table):
    """Keep FeatureList sorted by tag (OpenType requirement) and remap indices."""
    recs = table.FeatureList.FeatureRecord
    order = sorted(range(len(recs)), key=lambda i: recs[i].FeatureTag)
    new_index = {old: new for new, old in enumerate(order)}
    table.FeatureList.FeatureRecord = [recs[i] for i in order]
    table.FeatureList.FeatureCount = len(recs)
    for sr in table.ScriptList.ScriptRecord:
        langs = [sr.Script.DefaultLangSys] + [r.LangSys for r in sr.Script.LangSysRecord]
        for ls in langs:
            if ls is None:
                continue
            ls.FeatureIndex = sorted(new_index[i] for i in ls.FeatureIndex)
            if ls.ReqFeatureIndex != 0xFFFF:
                ls.ReqFeatureIndex = new_index[ls.ReqFeatureIndex]
    fv = getattr(table, "FeatureVariations", None)
    if fv:
        for rec in fv.FeatureVariationRecord:
            for sub in rec.FeatureTableSubstitution.SubstitutionRecord:
                sub.FeatureIndex = new_index[sub.FeatureIndex]


def add_language_substitution(font, mapping: Dict[str, str], lang="KUR ",
                              script="arab", everywhere=False) -> bool:
    """Add a 'locl' single substitution for one language (or all, if
    *everywhere*).  Creates the language system from the default if needed."""
    gsub = font.get("GSUB")
    if gsub is None or not mapping:
        return False
    t = gsub.table
    lk = ot.Lookup()
    lk.LookupType, lk.LookupFlag = 1, 0
    st = ot.SingleSubst()
    st.Format = 2
    st.mapping = dict(mapping)
    lk.SubTable, lk.SubTableCount = [st], 1
    t.LookupList.Lookup.append(lk)
    t.LookupList.LookupCount = len(t.LookupList.Lookup)
    new_lookup = len(t.LookupList.Lookup) - 1
    made = {}            # old locl feature index (or None) -> new feature index

    def locl_for(old):
        """A locl feature = the langsys' own locl lookups + ours. HarfBuzz and
        other engines use only ONE feature per tag in a language system, so ours
        must be merged into it rather than added beside it."""
        if old in made:
            return made[old]
        feat = ot.Feature()
        feat.FeatureParams = None
        lookups = list(t.FeatureList.FeatureRecord[old].Feature.LookupListIndex) if old is not None else []
        feat.LookupListIndex = sorted(set(lookups + [new_lookup]))
        feat.LookupCount = len(feat.LookupListIndex)
        fr = ot.FeatureRecord()
        fr.FeatureTag, fr.Feature = "locl", feat
        t.FeatureList.FeatureRecord.append(fr)
        t.FeatureList.FeatureCount = len(t.FeatureList.FeatureRecord)
        made[old] = len(t.FeatureList.FeatureRecord) - 1
        return made[old]

    done = False
    for sr in t.ScriptList.ScriptRecord:
        if sr.ScriptTag != script:
            continue
        s = sr.Script
        if everywhere:
            targets = [s.DefaultLangSys] + [r.LangSys for r in s.LangSysRecord]
        else:
            rec = next((r for r in s.LangSysRecord if r.LangSysTag == lang), None)
            if rec is None:
                base = s.DefaultLangSys
                ls = copy.deepcopy(base) if base is not None else ot.LangSys()
                if base is None:
                    ls.LookupOrder, ls.ReqFeatureIndex, ls.FeatureIndex = None, 0xFFFF, []
                rec = ot.LangSysRecord()
                rec.LangSysTag, rec.LangSys = lang, ls
                s.LangSysRecord.append(rec)
                s.LangSysRecord.sort(key=lambda r: r.LangSysTag)
                s.LangSysCount = len(s.LangSysRecord)
            targets = [rec.LangSys]
        for ls in targets:
            if ls is None:
                continue
            old = next((i for i in ls.FeatureIndex
                        if t.FeatureList.FeatureRecord[i].FeatureTag == "locl"), None)
            fi = locl_for(old)
            ls.FeatureIndex = [i for i in ls.FeatureIndex
                               if t.FeatureList.FeatureRecord[i].FeatureTag != "locl"] + [fi]
            ls.FeatureCount = len(ls.FeatureIndex)
            done = True
    _sort_features(t)
    return done
