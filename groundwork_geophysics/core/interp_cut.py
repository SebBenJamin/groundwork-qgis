"""Cutting an interpretation piece to a stretch of chainage (a profile line made shorter).

Pure geometry on section vertices ``(s, z)``: a line is cut where it leaves the stretch (z
straight between its vertices), a polygon is clipped to it (by the caller's clipper, which
may give several parts), a point is kept or not. What is left of zero length (or area) is
not a piece."""
from __future__ import annotations

#: metres: a vertex within this of the stretch's end counts as on it. Far below the
#: centimetre the plugin keeps, only so that a vertex the move itself put on the end (a
#: float a hair past it) is not cut again
TOL = 1e-6


def _inside(s: float, lo: float, hi: float) -> bool:
    return lo - TOL <= s <= hi + TOL


def _crossing(a, b, at: float) -> tuple[float, float]:
    (s0, z0), (s1, z1) = a, b
    t = (at - s0) / (s1 - s0)
    return float(at), float(z0 + t * (z1 - z0))


def _clip_segment(a, b, lo: float, hi: float):
    """The part of segment a-b within lo..hi, or None."""
    (s0, _z0), (s1, _z1) = a, b
    if max(s0, s1) < lo - TOL or min(s0, s1) > hi + TOL:
        return None
    p, q = a, b
    for edge, keep_above in ((lo, True), (hi, False)):
        sp, sq = p[0], q[0]
        p_in = sp >= edge - TOL if keep_above else sp <= edge + TOL
        q_in = sq >= edge - TOL if keep_above else sq <= edge + TOL
        if not p_in and not q_in:
            return None
        if not p_in:
            p = _crossing(p, q, edge)
        elif not q_in:
            q = _crossing(p, q, edge)
    return p, q


def _distinct(vertices) -> list:
    out = []
    for v in vertices:
        if not out or abs(v[0] - out[-1][0]) > TOL or abs(v[1] - out[-1][1]) > TOL:
            out.append((float(v[0]), float(v[1])))
    return out


def cut_line(vertices, lo: float, hi: float) -> list[list]:
    """The parts of the polyline within lo..hi (more than one when it leaves and comes
    back), each with at least two distinct vertices."""
    parts, current = [], []
    for a, b in zip(vertices[:-1], vertices[1:]):
        seg = _clip_segment(a, b, lo, hi)
        if seg is None:
            if current:
                parts.append(current)
                current = []
            continue
        p, q = seg
        if current and (abs(current[-1][0] - p[0]) > TOL or abs(current[-1][1] - p[1]) > TOL):
            parts.append(current)
            current = []
        if not current:
            current = [p]
        current.append(q)
        if abs(q[0] - b[0]) > TOL or abs(q[1] - b[1]) > TOL:   # left the stretch here
            parts.append(current)
            current = []
    if current:
        parts.append(current)
    return [d for d in (_distinct(p) for p in parts) if len(d) >= 2]


def cut_piece(kind: str, vertices, kept, clip_polygon=None) -> tuple[str, list[list]]:
    """How ``vertices`` of a piece of ``kind`` fare when only the chainage stretches
    ``kept`` [(lo, hi), ...] are kept: ("kept", [vertices]) untouched, ("cut", [part, ...])
    cut where it leaves them (a line or a polygon may give more than one part), or ("gone",
    []) when nothing of it is left. A polygon is clipped by ``clip_polygon(ring, lo, hi)``
    -> closed rings (the store's, with OGR)."""
    vertices = [(float(s), float(z)) for s, z in vertices]
    for lo, hi in kept:                         # wholly in one stretch: untouched
        if all(_inside(s, lo, hi) for s, _z in vertices):
            return "kept", [vertices]
    if kind == "point":
        return "gone", []
    parts = []
    for lo, hi in kept:
        parts += (cut_line(vertices, lo, hi) if kind == "line"
                  else clip_polygon(vertices, lo, hi))
    return ("cut", parts) if parts else ("gone", [])
