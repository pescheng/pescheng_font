"""Contour-level outline utilities.

Everything here works on decomposed outlines represented as lists of
:class:`Contour` objects (a thin wrapper around RecordingPen operations), so
the same code serves TrueType (quadratic) and CFF (cubic) fonts.
"""
from __future__ import annotations

import math
from typing import Iterable, List, Optional, Sequence, Tuple

from fontTools.misc.transform import Transform
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.basePen import BasePen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.reverseContourPen import ReverseContourPen
from fontTools.pens.transformPen import TransformPen

Box = Tuple[float, float, float, float]


class Contour:
    """One closed contour of a glyph."""

    __slots__ = ("ops", "area", "bounds")

    def __init__(self, ops: list):
        self.ops = ops
        ap = AreaPen(None)
        bp = BoundsPen(None)
        self.replay(ap)
        self.replay(bp)
        self.area = ap.value
        self.bounds: Box = bp.bounds or (0, 0, 0, 0)

    # -- drawing ---------------------------------------------------------
    def replay(self, pen) -> None:
        for op, args in self.ops:
            getattr(pen, op)(*args)

    def transformed(self, t: Transform) -> "Contour":
        rp = RecordingPen()
        self.replay(TransformPen(rp, t))
        c = Contour(rp.value)
        # A mirroring transform flips the winding direction: restore it.
        if (t[0] * t[3] - t[1] * t[2]) < 0:
            c = c.reversed()
        return c

    def translated(self, dx: float, dy: float) -> "Contour":
        return self.transformed(Transform(1, 0, 0, 1, round(dx), round(dy)))

    def reversed(self) -> "Contour":
        rp = RecordingPen()
        self.replay(ReverseContourPen(rp))
        return Contour(rp.value)

    # -- geometry --------------------------------------------------------
    @property
    def width(self) -> float:
        return self.bounds[2] - self.bounds[0]

    @property
    def height(self) -> float:
        return self.bounds[3] - self.bounds[1]

    @property
    def center(self) -> Tuple[float, float]:
        x0, y0, x1, y1 = self.bounds
        return (x0 + x1) / 2, (y0 + y1) / 2

    def same_shape(self, other: "Contour", tol: float = 2) -> bool:
        """True if *other* is this contour translated (used for dot matching)."""
        if len(self.ops) != len(other.ops):
            return False
        dx = other.bounds[0] - self.bounds[0]
        dy = other.bounds[1] - self.bounds[1]
        for (op1, a1), (op2, a2) in zip(self.ops, other.ops):
            if op1 != op2 or len(a1) != len(a2):
                return False
            for p, q in zip(a1, a2):
                if p is None or q is None:
                    if p is not q:
                        return False
                    continue
                if abs(p[0] + dx - q[0]) > tol or abs(p[1] + dy - q[1]) > tol:
                    return False
        return True


def split_contours(ops: list) -> List[Contour]:
    out, cur = [], []
    for op, args in ops:
        if op == "addComponent":  # should not happen after decomposition
            continue
        cur.append((op, args))
        if op in ("closePath", "endPath"):
            out.append(Contour(cur))
            cur = []
    if cur:
        cur.append(("closePath", ()))
        out.append(Contour(cur))
    # drop degenerate contours
    return [c for c in out if c.width > 0 or c.height > 0]


def glyph_contours(glyphset, name: str) -> List[Contour]:
    pen = DecomposingRecordingPen(glyphset)
    glyphset[name].draw(pen)
    return split_contours(pen.value)


def _inside(pt, poly) -> bool:
    x, y = pt
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi:
            inside = not inside
        j = i
    return inside


def normalize_winding(contours: Sequence[Contour]) -> List[Contour]:
    """Give every contour the direction its role needs: outlines one way, holes
    the other. Some fonts draw dots (or other separate parts) with the winding
    of a hole; they still render filled, but would be mistaken for counters.
    A contour counts as a hole only when it lies completely inside another."""
    cs = list(contours)
    if len(cs) < 2:
        return cs
    sign = main_sign(cs)
    polys = [sample_points([c], 20.0) for c in cs]
    out = []
    for i, c in enumerate(cs):
        b = c.bounds
        depth = 0
        for j, d in enumerate(cs):
            if i == j or abs(d.area) <= abs(c.area):
                continue
            db = d.bounds
            if not (db[0] <= b[0] and db[1] <= b[1] and b[2] <= db[2] and b[3] <= db[3]):
                continue
            if polys[i] and all(_inside(p, polys[j]) for p in polys[i][::3]):
                depth += 1
        want = sign if depth % 2 == 0 else -sign
        out.append(c if (c.area > 0) == (want > 0) or c.area == 0 else c.reversed())
    return out


def union_bounds(contours: Iterable[Contour]) -> Optional[Box]:
    bs = [c.bounds for c in contours]
    if not bs:
        return None
    return (min(b[0] for b in bs), min(b[1] for b in bs),
            max(b[2] for b in bs), max(b[3] for b in bs))


def main_sign(contours: Sequence[Contour]) -> int:
    if not contours:
        return -1
    big = max(contours, key=lambda c: abs(c.area))
    return 1 if big.area > 0 else -1


def orient_like(contours: Sequence[Contour], sign: int) -> List[Contour]:
    """Make every contour have the winding *sign* (used for synthetic marks)."""
    return [c if (c.area > 0) == (sign > 0) else c.reversed() for c in contours]


# ---------------------------------------------------------------------------
# Sampling (for "skyline" collision checks)
# ---------------------------------------------------------------------------
class _SamplePen(BasePen):
    def __init__(self, step: float = 12.0):
        super().__init__(None)
        self.pts: List[Tuple[float, float]] = []
        self.step = step
        self._last = (0.0, 0.0)

    def _moveTo(self, pt):
        self.pts.append(pt)
        self._last = pt

    def _lineTo(self, pt):
        x0, y0 = self._last
        n = max(1, int(math.hypot(pt[0] - x0, pt[1] - y0) / self.step))
        for i in range(1, n + 1):
            t = i / n
            self.pts.append((x0 + (pt[0] - x0) * t, y0 + (pt[1] - y0) * t))
        self._last = pt

    def _curveToOne(self, p1, p2, p3):
        x0, y0 = self._last
        n = 16
        for i in range(1, n + 1):
            t = i / n
            mt = 1 - t
            x = mt**3 * x0 + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t**3 * p3[0]
            y = mt**3 * y0 + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t**3 * p3[1]
            self.pts.append((x, y))
        self._last = p3

    def _qCurveToOne(self, p1, p2):
        x0, y0 = self._last
        n = 12
        for i in range(1, n + 1):
            t = i / n
            mt = 1 - t
            self.pts.append((mt * mt * x0 + 2 * mt * t * p1[0] + t * t * p2[0],
                             mt * mt * y0 + 2 * mt * t * p1[1] + t * t * p2[1]))
        self._last = p2

    def _closePath(self):
        pass


def sample_points(contours: Iterable[Contour], step: float = 12.0):
    pts = []
    for c in contours:
        pen = _SamplePen(step)
        c.replay(pen)
        pts.extend(pen.pts)
    return pts


def skyline(contours: Sequence[Contour], x0: float, x1: float, side: str) -> Optional[float]:
    """Highest ('above') or lowest ('below') outline y within [x0, x1]."""
    ys = [y for x, y in sample_points(contours) if x0 <= x <= x1]
    if not ys:
        return None
    return max(ys) if side == "above" else min(ys)


def top_region(contours: Sequence[Contour], band: float, prefer: str = "any"):
    """Return (x_center, y_top, x_min, x_max) of the topmost part of an outline.

    *prefer* = 'right' picks the right-most cluster of points inside the top band
    (useful to find the lam stroke inside a lam-alef ligature)."""
    pts = sample_points(contours)
    if not pts:
        return None
    ytop = max(y for _, y in pts)
    band_pts = [(x, y) for x, y in pts if y >= ytop - band]
    if prefer == "right":
        xs = sorted(x for x, _ in band_pts)
        # split into clusters separated by gaps
        clusters, cur = [], [xs[0]]
        for x in xs[1:]:
            if x - cur[-1] > band * 0.8:
                clusters.append(cur)
                cur = [x]
            else:
                cur.append(x)
        clusters.append(cur)
        cl = clusters[-1]
        sel = [(x, y) for x, y in band_pts if cl[0] <= x <= cl[-1]]
    else:
        sel = band_pts
    xmin = min(x for x, _ in sel)
    xmax = max(x for x, _ in sel)
    return ((xmin + xmax) / 2, max(y for _, y in sel), xmin, xmax)


# ---------------------------------------------------------------------------
# Synthetic shapes
# ---------------------------------------------------------------------------
def polygon(points: Sequence[Tuple[float, float]]) -> Contour:
    ops = [("moveTo", ((round(points[0][0]), round(points[0][1])),))]
    for p in points[1:]:
        ops.append(("lineTo", ((round(p[0]), round(p[1])),)))
    ops.append(("closePath", ()))
    return Contour(ops)


def v_mark(width: float, height: float, thickness: float) -> List[Contour]:
    """A 'v' (pointing down) with its bottom tip at (0, 0)."""
    w2 = width / 2
    theta = math.atan2(w2, height)            # arm angle from vertical
    tx = thickness / max(math.cos(theta), 0.2)  # horizontal arm thickness
    tx = min(tx, w2 * 0.9)
    inner_y = 2 * tx * height / width
    tip = thickness * 0.18                     # tiny flat at the tip
    pts = [(-w2, height), (-w2 + tx, height), (0, inner_y),
           (w2 - tx, height), (w2, height), (tip, 0), (-tip, 0)]
    return [polygon(pts)]


def bar(x0: float, y0: float, length: float, thickness: float, angle_deg: float) -> Contour:
    """Parallelogram stroke starting at (x0, y0) (bottom-left), going right."""
    a = math.radians(angle_deg)
    dx, dy = math.cos(a) * length, math.sin(a) * length
    # thickness measured perpendicular to the stroke, applied vertically
    t = thickness / max(math.cos(a), 0.3)
    return polygon([(x0, y0), (x0, y0 + t), (x0 + dx, y0 + dy + t), (x0 + dx, y0 + dy)])


def clip_left(contours: Sequence[Contour], xcut: float, step: float = 6.0) -> List[Contour]:
    """Pure-Python fallback: keep the part of an outline with x >= xcut
    (curves are flattened; Sutherland–Hodgman against a half-plane)."""
    out = []
    for c in contours:
        pen = _SamplePen(step)
        c.replay(pen)
        poly = pen.pts
        if len(poly) > 1 and poly[0] == poly[-1]:
            poly = poly[:-1]
        res = []
        for i in range(len(poly)):
            cur, prev = poly[i], poly[i - 1]
            cin, pin = cur[0] >= xcut, prev[0] >= xcut
            if cin != pin:
                t = (xcut - prev[0]) / (cur[0] - prev[0])
                res.append((xcut, prev[1] + t * (cur[1] - prev[1])))
            if cin:
                res.append(cur)
        # drop consecutive duplicates
        clean = [p for i, p in enumerate(res) if i == 0 or
                 abs(p[0] - res[i - 1][0]) > 0.5 or abs(p[1] - res[i - 1][1]) > 0.5]
        if len(clean) >= 3:
            out.append(polygon(clean))
    return [c for c in out if abs(c.area) > 1]
