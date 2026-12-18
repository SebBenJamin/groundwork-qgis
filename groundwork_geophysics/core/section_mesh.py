"""2D section meshes (triangles/quads in x, z) with vectorised internals (no QGIS/Qt)."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable

import numpy as np

from .cell_centres import cell_boxes, quads


def _vertex_edge_scale(pts: np.ndarray, simplices: np.ndarray) -> np.ndarray:
    """Median length of the unique Delaunay edges incident to each vertex (vectorised)."""
    n = len(pts)
    e = np.sort(np.concatenate([simplices[:, [0, 1]], simplices[:, [1, 2]],
                                simplices[:, [2, 0]]]).astype(np.int64), axis=1)
    e = np.unique(e[:, 0] * n + e[:, 1])
    a, b = e // n, e % n
    length = np.linalg.norm(pts[a] - pts[b], axis=1)
    vert = np.concatenate([a, b])
    ln = np.concatenate([length, length])
    order = np.lexsort((ln, vert))
    vert, ln = vert[order], ln[order]
    count = np.bincount(vert, minlength=n)
    start = np.cumsum(count) - count
    scale = np.full(n, np.inf)                       # vertices without edges are unused
    has = count > 0
    lo = start[has] + (count[has] - 1) // 2
    hi = start[has] + count[has] // 2
    scale[has] = 0.5 * (ln[lo] + ln[hi])
    return scale


def _same_rows(rows: np.ndarray) -> tuple[int, np.ndarray]:
    """``(number of distinct rows, label of each row)``: equal rows (by value, -0.0 = 0.0)
    share a label, as ``np.unique(rows, axis=0)`` groups them. One 64-bit fingerprint per
    row is grouped instead of the rows (np.unique with axis=0 sorts raw rows: seconds on
    millions of cell edges); every row is checked against its group, and should two
    different rows ever share a fingerprint, the rows themselves are grouped."""
    rows = np.ascontiguousarray(rows, dtype=float) + 0.0
    bits = rows.view(np.uint64)
    h = np.zeros(len(rows), dtype=np.uint64)
    for k in range(bits.shape[1]):
        h = (h ^ bits[:, k]) * np.uint64(0x100000001B3)
        h ^= h >> np.uint64(29)
    keys, first, labels = np.unique(h, return_index=True, return_inverse=True)
    labels = labels.ravel()
    if (rows == rows[first[labels]]).all():
        return len(keys), labels
    keys, labels = np.unique(rows, axis=0, return_inverse=True)
    return len(keys), labels.ravel()


def _steps(s: np.ndarray) -> bool:
    """True when the line ``s`` (ascending) has a vertical step: two points at one s."""
    return len(s) > 1 and bool((np.diff(s) == 0).any())


def _surface_at(x: np.ndarray, s: np.ndarray, z: np.ndarray,
                sides: np.ndarray | None) -> np.ndarray:
    """The line (s, z) at ``x``; at a step's s the left value where ``sides`` is -1 and the
    right value where it is 1 (np.interp alone would pick either)."""
    out = np.interp(x, s, z)
    if sides is None:
        return out
    lo = np.searchsorted(s, x, "left")
    hi = np.searchsorted(s, x, "right") - 1
    at = lo <= hi                                       # x is one of the line's s
    take_lo, take_hi = at & (sides < 0), at & (sides > 0)
    out[take_lo] = z[lo[take_lo]]
    out[take_hi] = z[hi[take_hi]]
    return out


SLIVER_ANGLE = 170.0    # degrees: a boundary triangle this obtuse is convex-hull filling


def _peel_hull_slivers(pts: np.ndarray, simplices: np.ndarray,
                       max_angle: float = SLIVER_ANGLE) -> np.ndarray:
    """Drop near-collinear triangles from the mesh boundary, repeatedly.

    Delaunay fills the convex hull: where the outer row of points is not convex (the deepest
    row under a hill, the top row in a hollow) it bridges the row with slivers whose three
    corners are almost in line. They are thin but lie outside the data, and the edge-length
    rule keeps them where the rows are coarse. Peeling only boundary triangles never opens
    holes inside the model; peeling repeats because removing one layer exposes the next."""
    p = pts[simplices]
    a, b = np.roll(p, -1, axis=1) - p, np.roll(p, 1, axis=1) - p
    norm = np.linalg.norm(a, axis=2) * np.linalg.norm(b, axis=2)
    with np.errstate(invalid="ignore", divide="ignore"):
        cos = (a * b).sum(axis=2) / norm
    # zero-length edges (duplicate points) count as slivers
    sliver = (np.nan_to_num(cos, nan=-1.0) <= np.cos(np.radians(max_angle))).any(axis=1)
    if not sliver.any():
        return simplices
    # neighbour across each edge (-1 on the boundary); an edge is shared by at most two
    n, t = len(pts), len(simplices)
    e = np.sort(np.stack([simplices[:, [0, 1]], simplices[:, [1, 2]], simplices[:, [2, 0]]],
                         axis=1).astype(np.int64), axis=2)
    key = (e[..., 0] * n + e[..., 1]).ravel()
    order = np.argsort(key, kind="stable")
    pair = np.nonzero(key[order][1:] == key[order][:-1])[0]
    first, second = order[pair], order[pair + 1]
    nb = np.full(3 * t, -1, dtype=np.int64)
    nb[first], nb[second] = second // 3, first // 3
    nb = nb.reshape(t, 3)
    keep = np.ones(t, dtype=bool)
    stack = list(np.nonzero(sliver & (nb < 0).any(axis=1))[0])
    while stack:                                   # visits slivers only
        i = stack.pop()
        if not keep[i]:
            continue
        keep[i] = False
        stack.extend(j for j in nb[i] if j >= 0 and keep[j] and sliver[j])
    return simplices[keep]


@dataclass
class SectionMesh:
    vertices: np.ndarray            # (n, 2) [x, z]
    cells: np.ndarray               # (m, 4) int, -1 padding in column 3 for triangles
    values: np.ndarray              # (m,)
    quantity: str = "resistivity"
    unit: str = "ohm.m"
    #: per-cell coverage or sensitivity from the inversion (as in the file, often log10);
    #: None when the file has none. Display only (coverage fade), never a model value.
    coverage: np.ndarray | None = field(default=None, repr=False, compare=False)
    #: readings of a pseudosection (core.readings.Readings), one per vertex, and the value
    #: shown for each; None for model meshes
    readings: object | None = field(default=None, repr=False, compare=False)
    point_values: np.ndarray | None = field(default=None, repr=False, compare=False)
    #: the coverage the source program itself takes as resolved (default fade threshold);
    #: None when the file does not say
    coverage_cut: float | None = field(default=None, repr=False, compare=False)
    #: a soundings fill: its soundings as scattered points (``core.soundings.ColumnSamples``,
    #: s and depth below the mesh's top), what the interpolation methods work on instead of
    #: the cell centres; None for every other mesh
    samples: object | None = field(default=None, repr=False, compare=False)
    _bbox: np.ndarray | None = field(default=None, init=False, repr=False, compare=False)
    #: what is worked out once per mesh (bounds, the automatic grid cell): a mesh is never
    #: changed in place, and a copy (dataclasses.replace) starts with an empty memo
    _memo: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    def __post_init__(self):
        self.vertices = np.asarray(self.vertices, dtype=float)
        self.cells = np.asarray(self.cells, dtype=int)
        self.values = np.asarray(self.values, dtype=float)
        if self.vertices.ndim != 2 or self.vertices.shape[1] != 2:
            raise ValueError(f"vertices must have shape (n, 2), got {self.vertices.shape}")
        if self.cells.ndim != 2 or self.cells.shape[1] != 4:
            raise ValueError(f"cells must have shape (m, 4), got {self.cells.shape}")
        if self.values.shape != (self.cells.shape[0],):
            raise ValueError(f"values must have shape ({self.cells.shape[0]},), got {self.values.shape}")
        if self.coverage is not None:
            self.coverage = np.asarray(self.coverage, dtype=float)
            if self.coverage.shape != self.values.shape:
                raise ValueError(f"coverage must have shape {self.values.shape}, "
                                 f"got {self.coverage.shape}")

    # -- construction ---------------------------------------------------
    @classmethod
    def from_points(cls, x, z, v, max_edge: float | None = None, coverage=None,
                    **kw) -> "SectionMesh":
        """Delaunay mesh of scattered points. With an explicit max_edge, triangles with
        a longer edge are dropped. By default a local rule is used: a triangle is
        dropped when its longest edge exceeds 3 x the largest per-vertex scale of its
        corners (median length of the Delaunay edges at that vertex). Either way,
        near-collinear slivers on the boundary (convex-hull filling) are then peeled off.
        ``coverage`` (one value per point): a triangle gets the middle of its corners (nan
        counted lowest), so a lone unresolved point leaves no hole while two unresolved
        corners make the edge of the resolved area."""
        x, z, v = (np.asarray(a, dtype=float).ravel() for a in (x, z, v))
        if not (x.size == z.size == v.size):
            raise ValueError("x, z and v must have the same length")
        if coverage is not None:
            coverage = np.asarray(coverage, dtype=float).ravel()
            if coverage.size != x.size:
                raise ValueError("coverage must have one value per point")
        if x.size < 3:
            raise ValueError("Need at least 3 points to build a mesh")
        pts = np.column_stack([x, z])
        quantity = kw.get("quantity", "resistivity")
        if quantity == "resistivity" and not np.all(v > 0):
            raise ValueError("Resistivity values must be positive (the log-mean needs v > 0)")
        from scipy.spatial import Delaunay   # here, not at plugin start (slow import)
        try:
            simplices = Delaunay(pts).simplices
        except Exception as exc:  # scipy QhullError for collinear/degenerate input
            raise ValueError("Points are collinear or degenerate; cannot triangulate") from exc
        p = pts[simplices]                                           # (t, 3, 2)
        edges = np.linalg.norm(p - np.roll(p, 1, axis=1), axis=2)    # (t, 3)
        longest = edges.max(axis=1)
        if max_edge is None:
            # local criterion: meshes that coarsen with depth keep their deep cells
            scale = _vertex_edge_scale(pts, simplices)
            keep = longest <= 3.0 * scale[simplices].max(axis=1)
        else:
            keep = longest <= max_edge
        simplices = _peel_hull_slivers(pts, simplices[keep])
        if len(simplices) == 0:
            raise ValueError("All triangles were filtered out; increase max_edge or check the points")
        vv = v[simplices]
        vals = np.exp(np.log(vv).mean(axis=1)) if quantity == "resistivity" else vv.mean(axis=1)
        cells = np.column_stack([simplices, np.full(len(simplices), -1)])
        if coverage is not None:              # the middle corner, nan counted lowest
            mid = np.sort(np.nan_to_num(coverage[simplices], nan=-np.inf), axis=1)[:, 1]
            kw["coverage"] = np.where(np.isneginf(mid), np.nan, mid)
        return cls(pts, cells, vals, **kw)

    @classmethod
    def from_cell_centres(cls, x, z, v, z_kind: str = "unknown", coverage=None,
                          **kw) -> tuple["SectionMesh", str]:
        """Mesh of a model given as one value per cell centre: ``(mesh, reconstruction)``.

        Centres in rows of constant z (else columns of constant x) become their real
        rectangular cells (``core.cell_centres``); a nan value keeps its quad, without
        colour. For a depth model the top row's upper edge is the surface (depth 0).
        Otherwise the finite points are triangulated by ``from_points``. ``coverage``: one
        value per centre, kept per cell."""
        x, z, v = (np.asarray(a, dtype=float).ravel() for a in (x, z, v))
        if not (x.size == z.size == v.size):
            raise ValueError("x, z and v must have the same length")
        if coverage is not None:
            coverage = np.asarray(coverage, dtype=float).ravel()
            if coverage.size != x.size:
                raise ValueError("coverage must have one value per cell centre")
        found = cell_boxes(x, z, depth=(z_kind == "depth")) if x.size >= 4 else None
        if found is None:
            ok = np.isfinite(v)
            return cls.from_points(x[ok], z[ok], v[ok],
                                   coverage=None if coverage is None else coverage[ok],
                                   **kw), "delaunay"
        if coverage is not None:
            kw["coverage"] = coverage
        kind, boxes = found
        good = v[np.isfinite(v)]
        if kw.get("quantity", "resistivity") == "resistivity" and not np.all(good > 0):
            raise ValueError("Resistivity values must be positive (the log-mean needs v > 0)")
        verts, cells = quads(boxes)
        return cls(verts, cells, v, **kw), kind

    # -- transforms -----------------------------------------------------
    def with_x(self, fn: Callable[[np.ndarray], np.ndarray]) -> "SectionMesh":
        verts = self.vertices.copy()
        verts[:, 0] = fn(verts[:, 0])
        readings = None if self.readings is None else self.readings.with_x(fn)
        samples = None if self.samples is None else self.samples.with_x(fn)
        return replace(self, vertices=verts, readings=readings, samples=samples)

    def depth_to_elevation(self, surface_s, surface_z) -> "SectionMesh":
        """z_elev = interp(x, surface_s, surface_z) - |z|. Beyond the ends of the
        surface profile np.interp clamps to the end elevations. Where the surface steps
        (two points at one s, as ``top_edge`` gives), a vertex takes the side its cell is on."""
        s, z = np.asarray(surface_s, dtype=float), np.asarray(surface_z, dtype=float)
        verts = self.vertices.copy()
        sides = self._vertex_sides() if _steps(s) else None
        verts[:, 1] = _surface_at(verts[:, 0], s, z, sides) - np.abs(verts[:, 1])
        return replace(self, vertices=verts)

    def top_edge(self) -> tuple[np.ndarray, np.ndarray]:
        """The upper envelope of the mesh, ``(x ascending, z)``: for every x the highest
        point of any cell. A vertical step (a column higher than its neighbour) gives two
        points at the same x, the left side's first. Built from the upper edges of the cells
        that no other cell covers, sampled at their ends (the envelope is straight between)."""
        lo, hi = self._upper_edges()
        if not len(lo):
            return np.empty(0), np.empty(0)
        xs = np.unique(np.r_[lo[:, 0], hi[:, 0]])
        left, right = np.full(xs.size, -np.inf), np.full(xs.size, -np.inf)
        slope = (hi[:, 1] - lo[:, 1]) / (hi[:, 0] - lo[:, 0])
        for start in range(0, xs.size, 256):        # bounded memory: edges x 256 samples
            x = xs[start:start + 256, None]
            z = lo[:, 1] + (x - lo[:, 0]) * slope
            left[start:start + 256] = np.where((lo[:, 0] < x) & (x <= hi[:, 0]), z,
                                               -np.inf).max(1)
            right[start:start + 256] = np.where((lo[:, 0] <= x) & (x < hi[:, 0]), z,
                                                -np.inf).max(1)
        tol = 1e-9 * max(1.0, float(np.abs(self.vertices[:, 1]).max()))
        s_out, z_out = [], []
        for x, a, b in zip(xs.tolist(), left.tolist(), right.tolist()):
            for value in ([a] if np.isfinite(a) else []) + \
                    ([b] if np.isfinite(b) and not (np.isfinite(a) and abs(a - b) <= tol)
                     else []):
                s_out.append(x)
                z_out.append(value)
        return np.array(s_out, dtype=float), np.array(z_out, dtype=float)

    def below_top(self) -> "SectionMesh":
        """The mesh with z replaced by the depth below its own top (``top_edge``) at the
        same x, >= 0: a local-height model ready to hang from a surface like a depth model."""
        s, z = self.top_edge()
        verts = self.vertices.copy()
        if len(s):
            top = _surface_at(verts[:, 0], s, z, self._vertex_sides() if _steps(s) else None)
            verts[:, 1] = np.maximum(top - verts[:, 1], 0.0)
        return replace(self, vertices=verts)

    def _rings(self) -> tuple[np.ndarray, np.ndarray]:
        """Each cell's closed ring of vertex indices (a triangle repeats vertex 0) and its
        orientation: 1 counter-clockwise, -1 clockwise, 0 without area."""
        c = self.cells
        ring = np.where(c >= 0, c, c[:, :1])
        p, q = self.vertices[ring], self.vertices[np.roll(ring, -1, axis=1)]
        area = (p[..., 0] * q[..., 1] - q[..., 0] * p[..., 1]).sum(1)
        return ring, np.sign(area).astype(int)

    def _upper_edges(self) -> tuple[np.ndarray, np.ndarray]:
        """(left ends, right ends) of the cell edges that face up and are not some other
        cell's downward edge: the candidates for the top edge."""
        lo, hi, _cells = self._uncovered_up()
        return lo, hi

    def top_cells(self) -> np.ndarray:
        """Indices of the cells with an edge on the mesh's top: an edge that faces up and
        is not some other cell's downward edge (``_upper_edges``), ascending. Once per mesh."""
        if "top_cells" not in self._memo:
            self._memo["top_cells"] = np.unique(self._uncovered_up()[2])
        return self._memo["top_cells"]

    def _uncovered_up(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """``_upper_edges`` and the cell of each of those edges."""
        ring, orient = self._rings()
        p = self.vertices[ring].reshape(-1, 2)
        q = self.vertices[np.roll(ring, -1, axis=1)].reshape(-1, 2)
        o = np.repeat(orient, ring.shape[1])
        dx = q[:, 0] - p[:, 0]
        # counter-clockwise, the upper side of a cell runs right to left (clockwise: reversed)
        up, down = dx * o < 0, dx * o > 0
        left, right = np.where((dx < 0)[:, None], q, p), np.where((dx < 0)[:, None], p, q)
        edges = np.column_stack([left, right])
        n_up = int(up.sum())
        if not n_up:
            return np.empty((0, 2)), np.empty((0, 2)), np.empty(0, dtype=int)
        both = np.vstack([edges[up], edges[down]])
        n_keys, inverse = _same_rows(both)
        covered = np.zeros(n_keys, dtype=bool)
        covered[inverse[n_up:]] = True
        keep = ~covered[inverse[:n_up]]
        cell = np.repeat(np.arange(len(ring)), ring.shape[1])[up][keep]
        return edges[up][keep, :2], edges[up][keep, 2:], cell

    def _vertex_sides(self) -> np.ndarray:
        """Per vertex: -1 when its cells lie to its left (take a step's left value), 1 when
        to its right, 0 when unused or used by cells on both sides (then every vertex at
        that x takes the same value, so no shared edge can fold at a step)."""
        ring, _orient = self._rings()
        cx = self.vertices[ring, 0].mean(1)
        side = np.sign(cx[:, None] - self.vertices[ring, 0]).astype(int).ravel()
        lo = np.zeros(len(self.vertices), dtype=int)
        hi = np.zeros(len(self.vertices), dtype=int)
        np.minimum.at(lo, ring.ravel(), side)
        np.maximum.at(hi, ring.ravel(), side)
        return np.where(lo < 0, np.where(hi > 0, 0, -1), hi)

    # -- queries --------------------------------------------------------
    def bounds(self) -> tuple[float, float, float, float]:
        """(smin, smax, zmin, zmax) of the vertices the cells use."""
        if "bounds" not in self._memo:
            used = self.vertices[np.unique(self.cells[self.cells >= 0])]
            self._memo["bounds"] = (float(used[:, 0].min()), float(used[:, 0].max()),
                                    float(used[:, 1].min()), float(used[:, 1].max()))
        return self._memo["bounds"]

    def _cell_bboxes(self) -> np.ndarray:
        if self._bbox is None:
            c = self.cells
            xy = self.vertices[np.where(c >= 0, c, c[:, :1])]        # pad -1 with first vertex
            self._bbox = np.column_stack([xy[..., 0].min(1), xy[..., 0].max(1),
                                          xy[..., 1].min(1), xy[..., 1].max(1)])
        return self._bbox

    def value_at(self, x: float, z: float) -> float:
        """Value of the cell containing (x, z), nan outside. Points on a shared edge
        may return either neighbour."""
        b = self._cell_bboxes()
        cand = np.nonzero((b[:, 0] <= x) & (x <= b[:, 1]) & (b[:, 2] <= z) & (z <= b[:, 3]))[0]
        tol = 1e-9 * max(1.0, abs(x), abs(z))
        from matplotlib.path import Path   # here, not at plugin start (slow import)
        for i in cand:
            row = self.cells[i]
            path = Path(self.vertices[row[row >= 0]])
            # the sign of `radius` that grows the polygon depends on its winding
            if path.contains_point((x, z)) or path.contains_point((x, z), radius=tol) \
                    or path.contains_point((x, z), radius=-tol):
                return float(self.values[i])
        return float("nan")

    def polygons(self) -> list[np.ndarray]:
        """Per-cell vertex arrays (k, 2), k = 3 or 4, in cell order."""
        tri = self.cells[:, 3] < 0
        out: list = [None] * len(self.cells)
        for idx, polys in ((np.nonzero(~tri)[0], self.vertices[self.cells[~tri]]),
                           (np.nonzero(tri)[0], self.vertices[self.cells[tri][:, :3]])):
            for i, poly in zip(idx, polys):
                out[i] = poly
        return out

    def column_at(self, s: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """``(z_top, z_bottom, values)`` of every cell the vertical line x = s crosses,
        sorted top to bottom (empty arrays when there are none; nan cells are kept).
        Each cell's closed ring is cut with x = s; an edge lying on x = s hits at both ends."""
        c = self.cells
        ring = self.vertices[np.where(c >= 0, c, c[:, :1])]          # (m, 4, 2); triangle pad = vertex 0
        p0, p1 = ring, np.roll(ring, -1, axis=1)                     # edges i -> i+1, closing the ring
        dx = p1[..., 0] - p0[..., 0]
        d0, d1 = p0[..., 0] - s, p1[..., 0] - s
        tol = 1e-9 * max(1.0, abs(s))
        on = (np.abs(d0) <= tol) & (np.abs(d1) <= tol)               # edge lies on the line
        cross = (d0 * d1 <= 0) & ~on & (dx != 0)
        with np.errstate(invalid="ignore", divide="ignore"):
            zc = p0[..., 1] + (s - p0[..., 0]) / dx * (p1[..., 1] - p0[..., 1])
        z_lo = np.minimum(np.where(cross, zc, np.inf),
                              np.where(on, np.minimum(p0[..., 1], p1[..., 1]), np.inf)).min(1)
        z_hi = np.maximum(np.where(cross, zc, -np.inf),
                              np.where(on, np.maximum(p0[..., 1], p1[..., 1]), -np.inf)).max(1)
        hit = np.isfinite(z_lo) & np.isfinite(z_hi)
        order = np.argsort(-z_hi[hit], kind="stable")
        return z_hi[hit][order], z_lo[hit][order], self.values[hit][order]
