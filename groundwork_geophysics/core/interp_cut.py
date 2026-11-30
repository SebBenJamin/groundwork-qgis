"""Cutting an interpretation piece to a stretch of chainage (a profile line made shorter).

Pure geometry on section vertices ``(s, z)``: a line is cut where it leaves the stretch (z
straight between its vertices), a polygon is clipped to it, a point is kept or not. What is
left of zero length (or area) is not a piece."""
from __future__ import annotations

#: metres: the plugin keeps distances to the centimetre; a piece within this of an end is on it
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


def cut_polygon(vertices, lo: float, hi: float) -> list:
    """The polygon (a closed ring) clipped to lo..hi, closed; [] when no area is left."""
    ring = list(vertices[:-1]) if len(vertices) > 1 and vertices[0] == vertices[-1] \
        else list(vertices)
    for edge, keep_above in ((lo, True), (hi, False)):
        if not ring:
            break
        out = []
        for i, cur in enumerate(ring):
            prev = ring[i - 1]
            c_in = cur[0] >= edge - TOL if keep_above else cur[0] <= edge + TOL
            p_in = prev[0] >= edge - TOL if keep_above else prev[0] <= edge + TOL
            if c_in:
                if not p_in:
                    out.append(_crossing(prev, cur, edge))
                out.append(cur)
            elif p_in:
                out.append(_crossing(prev, cur, edge))
        ring = out
    ring = _distinct(ring)
    if len(ring) > 1 and abs(ring[0][0] - ring[-1][0]) <= TOL \
            and abs(ring[0][1] - ring[-1][1]) <= TOL:
        ring = ring[:-1]
    if len(ring) < 3:
        return []
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1])) / 2.0
    if abs(area) < 1e-6:
        return []
    return ring + [ring[0]]


def cut_piece(kind: str, vertices, lo: float, hi: float) -> tuple[str, list[list]]:
    """How ``vertices`` of a piece of ``kind`` fare when only chainage lo..hi is kept:
    ("kept", [vertices]) untouched, ("cut", [part, ...]) cut at an end (a line may give
    more than one part), or ("gone", []) when nothing of it is left."""
    if all(_inside(s, lo, hi) for s, _z in vertices):
        return "kept", [list(vertices)]
    if kind == "point":
        return "gone", []
    parts = cut_line(vertices, lo, hi) if kind == "line" else (
        [r] if (r := cut_polygon(vertices, lo, hi)) else [])
    return ("cut", parts) if parts else ("gone", [])
