"""TEM/VES soundings: layered 1D resistivity models as records, and the geometry of their
columns and of the fill between them (no QGIS/Qt).

Depths are metres below the sounding's top; resistivity is in ohm.m. The last layer is
open: it has no bottom (``nan``) until a drawing decides where it ends (``draw_bottom``).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np

from .names import longest_prefix, name_index, plain_name
from .section_mesh import SectionMesh

METHODS = (("TEM", "tem"), ("VES", "ves"))
#: the upper bound of the open last class of the default style: above any resistivity
OPEN_TOP = 1e9
DOUBLE_TOL = 0.01       # metres: columns closer than this along the line stand at one place
#: a fill layer's top and bottom bands: this share of its thickness, at most this many metres
BAND_SHARE = 0.1
BAND_MAX = 0.5


@dataclass(frozen=True, eq=False)
class Sounding:
    """One sounding's layered model: ``tops`` (ascending, ``tops[0] == 0``) and one
    resistivity per layer in ``values``. Position, height and DOI are optional."""
    name: str
    tops: np.ndarray
    values: np.ndarray
    line: str = ""
    x: float | None = None
    y: float | None = None
    crs: str = ""                           # authid, "" when unknown
    elevation: float | None = None
    doi: float | None = None                # the depth of investigation (DOI_STANDARD)
    doi_conservative: float | None = None   # stored only
    residual: float | None = None
    source: str = ""
    #: the name exactly as the file gave it ("" when it gave none); ``name`` is the shown
    #: one, which the import may build from the file name
    name_in_file: str = ""

    def __post_init__(self):
        object.__setattr__(self, "tops", np.asarray(self.tops, dtype=float).ravel())
        object.__setattr__(self, "values", np.asarray(self.values, dtype=float).ravel())

    @property
    def bottoms(self) -> np.ndarray:
        """Each layer's bottom depth: the next layer's top, ``nan`` for the open last layer."""
        return np.r_[self.tops[1:], np.nan] if len(self.tops) else np.empty(0)


def from_thicknesses(name: str, values, thicknesses, **kw) -> Sounding:
    """A sounding from n resistivities and the n - 1 thicknesses of the closed layers."""
    tops = np.r_[0.0, np.cumsum(np.asarray(thicknesses, dtype=float).ravel())]
    return Sounding(name, tops, np.asarray(values, dtype=float), **kw)


def _problem(tops: np.ndarray, values: np.ndarray) -> str | None:
    if not len(tops) or not len(values):
        return "no layers"
    if len(values) < len(tops) or not np.isfinite(values).all():
        return "a resistivity is missing"
    if (values <= 0).any():
        return "a resistivity is zero or negative"
    if len(values) > len(tops) or not np.isfinite(tops).all() or (np.diff(tops) <= 0).any():
        return "the layer depths do not increase"
    return None


def problem(s: Sounding) -> str | None:
    """The plain reason ``s`` cannot be used, else None."""
    return _problem(s.tops, s.values)


def method_label(code: str) -> str:
    """The method's name for a stored code: "tem" -> "TEM", "" -> "Sounding", other text
    as typed."""
    text = (code or "").strip()
    if not text:
        return "Sounding"
    return {c: label for label, c in METHODS}.get(text.casefold(), text)


def _auto_bottom(tops: np.ndarray) -> float:
    last = float(tops[-1]) if len(tops) else 0.0
    return last * 1.25 if last > 0 else 10.0


def draw_bottom(tops, doi: float | None, mode: str = "doi", depth: float | None = None) -> float:
    """Where the open last layer ends when drawn: a typed ``depth`` ("depth" mode), else the
    DOI ("doi" mode, or a typed depth that does not reach below the last top), each only
    when below the last top; otherwise Auto: the last top x 1.25 (10 m when it is 0)."""
    tops = np.asarray(tops, dtype=float)
    last = float(tops[-1]) if len(tops) else 0.0
    if mode == "depth" and depth is not None and np.isfinite(depth) and depth > last:
        return float(depth)
    if mode in ("doi", "depth") and doi is not None and np.isfinite(doi) and doi > last:
        return float(doi)
    return _auto_bottom(tops)


def _layer_bottoms(tops: np.ndarray, bottom: float) -> np.ndarray:
    return np.r_[tops[1:], bottom]


def step_curve(tops, values, bottom: float) -> tuple[np.ndarray, np.ndarray]:
    """``(depths, values)`` of length 2n, each layer's top then bottom, for a curve track."""
    tops, values = np.asarray(tops, dtype=float), np.asarray(values, dtype=float)
    depth = np.column_stack([tops, _layer_bottoms(tops, bottom)]).ravel()
    return depth, np.repeat(values, 2)


def layer_at(tops, bottom: float, depth: float) -> int | None:
    """Index of the layer at ``depth`` (a boundary belongs to the layer below it; the
    bottom to the last layer), None above the top or below ``bottom``."""
    tops = np.asarray(tops, dtype=float)
    if not len(tops) or not (tops[0] <= depth <= bottom):
        return None
    return int(np.searchsorted(tops, depth, "right")) - 1


def fitting_names(names: list[str], candidates: list[str]) -> list[list[int]]:
    """Per name, the indices of the candidates that fit it: those with the same
    ``plain_name``, else those whose plain name is the longest the name starts with (a
    sounding named after its file, "L2-40-1_Project56", fits the point "L2-40-1"; "SEV10"
    does not fit "SEV1")."""
    index = name_index(candidates)
    out = []
    for n in names:
        key = plain_name(n)
        if not key:
            out.append([])
            continue
        out.append(list(index.get(key) or longest_prefix(key, index, whole_number=True)))
    return out


def match_names(names: list[str], candidates: list[str]) -> list[int | None]:
    """Per name, the index of the one candidate that fits it (``fitting_names``); None when
    no candidate or more than one fits."""
    return [hits[0] if len(hits) == 1 else None for hits in fitting_names(names, candidates)]


SEPARATORS = "_- ."


def names_from_stems(stems: list[str]) -> list[str]:
    """Sounding names from the file names of one-sounding files imported together: the
    ending they all share is dropped from its first separator ("_SMOOTH_inv"), unless a name
    would be left empty; a single file (or one name repeated) keeps its stem."""
    stems = list(stems)
    if len(set(stems)) < 2:
        return stems
    shared = os.path.commonprefix([s[::-1] for s in stems])[::-1]
    cut = next((i for i, ch in enumerate(shared) if ch in SEPARATORS), None)
    if cut is None:
        return stems
    drop = len(shared) - cut
    out = [s[:len(s) - drop] for s in stems]
    return stems if any(not o.strip(SEPARATORS) for o in out) else out


def unique_ids(names: list[str]) -> list[str]:
    """The names as ids: a repeat gets " (2)", " (3)", ...; an empty name becomes
    "Sounding 1", "Sounding 2", ... ."""
    used: set[str] = set()
    seen: dict[str, int] = {}
    unnamed = 0
    out = []
    for raw in names:
        name = (raw or "").strip()
        if name:
            k = seen.get(name, 0) + 1
            uid = name if k == 1 else f"{name} ({k})"
            while uid in used:
                k += 1
                uid = f"{name} ({k})"
            seen[name] = k
        else:
            unnamed += 1
            uid = f"Sounding {unnamed}"
            while uid in used:
                unnamed += 1
                uid = f"Sounding {unnamed}"
        used.add(uid)
        out.append(uid)
    return out


@dataclass(frozen=True, eq=False)
class FillColumn:
    """One sounding as placed on a section: at distance ``s`` along the line, ``offset``
    away from it, its top at height ``z_top``; ``bottom`` is where its open layer ends."""
    s: float
    offset: float
    z_top: float
    tops: np.ndarray
    values: np.ndarray
    bottom: float
    doi: float | None


#: a column's samples for an interpolated fill: about this many down a usual column, and
#: never more than ``SAMPLES_PER_COLUMN`` in one
SAMPLES_USUAL = 16
SAMPLES_PER_COLUMN = 48


@dataclass(frozen=True, eq=False)
class ColumnSamples:
    """The soundings of a fill as scattered points, for the interpolation methods: each
    column sampled down its layers at its own place ``s`` along the line, ``depth`` below
    its top, with the layer's ``values`` (as in the file, never averaged). ``aspect``: the
    usual distance between columns over the usual step down a column, the automatic
    stretch of z for the methods. ``cover``: 1 above the column's DOI (or everywhere when it
    has none) and 0 below, as the fill's coverage; None when no column has a DOI."""
    s: np.ndarray
    depth: np.ndarray
    values: np.ndarray
    aspect: float
    cover: np.ndarray | None = None

    def with_x(self, fn) -> "ColumnSamples":
        return ColumnSamples(np.asarray(fn(self.s), dtype=float), self.depth, self.values,
                             self.aspect, self.cover)


def column_samples(cols: list[FillColumn]) -> ColumnSamples | None:
    """``ColumnSamples`` of usable, single columns (as ``fill_mesh`` takes them); None
    without any. Every layer has at least one sample; a thicker one is sampled at even
    steps of the usual layer thickness, or of a ``SAMPLES_USUAL``-th of the usual column
    when that is finer; a column that would get more than ``SAMPLES_PER_COLUMN`` has its
    thick layers thinned first."""
    layers = [(np.asarray(c.tops, dtype=float),
               _layer_bottoms(np.asarray(c.tops, dtype=float), c.bottom)) for c in cols]
    thick = np.concatenate([b - t for t, b in layers]) if layers else np.empty(0)
    thick = thick[np.isfinite(thick) & (thick > 0)]
    if not len(thick):
        return None
    deep = float(np.median([b[-1] - t[0] for t, b in layers]))
    step = min(float(np.median(thick)), deep / SAMPLES_USUAL) if deep > 0         else float(np.median(thick))
    s_out, d_out, v_out, c_out, gaps = [], [], [], [], []
    has_doi = [c.doi is not None and np.isfinite(c.doi) for c in cols]
    for c, known, (tops, bottoms) in zip(cols, has_doi, layers):
        n = np.maximum(np.ceil((bottoms - tops) / step - 1e-9), 1).astype(int)
        if n.sum() > SAMPLES_PER_COLUMN:                # thinned, each layer keeps one
            n = np.maximum(n * SAMPLES_PER_COLUMN // n.sum(), 1)
        k = np.concatenate([np.arange(m) + 0.5 for m in n])
        each = np.repeat((bottoms - tops) / n, n)
        depth = np.repeat(tops, n) + k * each
        s_out.append(np.full(len(depth), c.s))
        d_out.append(depth)
        v_out.append(np.repeat(np.asarray(c.values, dtype=float), n))
        c_out.append(np.where(depth < c.doi, 1.0, 0.0) if known else np.ones(len(depth)))
        gaps.append(np.diff(depth))
    s = np.concatenate(s_out)
    gaps = np.concatenate(gaps) if gaps else np.empty(0)
    down = float(np.median(gaps)) if len(gaps) else step
    along = _median_spacing(s)
    aspect = along / down if along > 0 and down > 0 else 1.0
    return ColumnSamples(s, np.concatenate(d_out), np.concatenate(v_out), max(aspect, 1e-3),
                         np.concatenate(c_out) if any(has_doi) else None)


def _median_spacing(s: np.ndarray) -> float:
    d = np.diff(np.unique(np.asarray(s, dtype=float)))
    return float(np.median(d)) if len(d) else 0.0


def auto_gap(s: np.ndarray) -> float:
    """The automatic join limit: 3 x the median spacing of the distinct ``s`` (0.0 for
    fewer than two)."""
    return 3.0 * _median_spacing(s)


def _usable(c: FillColumn) -> bool:
    tops, values = np.asarray(c.tops, dtype=float), np.asarray(c.values, dtype=float)
    return (_problem(tops, values) is None and np.isfinite([c.s, c.z_top, c.bottom]).all()
            and c.bottom > tops[-1])


def _singles(columns: list[FillColumn]) -> list[FillColumn]:
    """Columns sorted by s; of those within DOUBLE_TOL of each other only the one nearest
    the line."""
    ordered = sorted(columns, key=lambda c: c.s)
    out: list[FillColumn] = []
    group: list[FillColumn] = []
    for c in ordered:
        if group and c.s - group[-1].s > DOUBLE_TOL + 1e-9:
            out.append(min(group, key=lambda g: abs(g.offset)))
            group = []
        group.append(c)
    if group:
        out.append(min(group, key=lambda g: abs(g.offset)))
    return out


def fill_mesh(columns: list[FillColumn], gap: float | None, quantity="resistivity",
              unit="ohm.m") -> SectionMesh | None:
    """The fill between sounding columns as a section mesh (z = elevation), None for fewer
    than two usable columns.

    Neighbours no farther apart than ``gap`` (None: ``auto_gap``) meet at their midpoint,
    whose top is the mean of their two tops; a side without a joined neighbour reaches
    min(gap, median spacing) / 2 out, with a flat top. Each layer is three quads per side,
    their edges at constant depth below the top line: a thin band at its top and at its bottom
    (``BAND_SHARE`` of its thickness, at most ``BAND_MAX`` m) around a core, so that a smooth
    field (cell values averaged onto the corners) blends layers only inside the bands and
    the core keeps the layer's own value. ``coverage`` is 1 above a column's DOI (or
    everywhere when it has none) and 0 below; None when no column has a DOI."""
    cols = _singles([c for c in columns if _usable(c)])
    if len(cols) < 2:
        return None
    s = np.array([c.s for c in cols], dtype=float)
    z = np.array([c.z_top for c in cols], dtype=float)
    spacing = _median_spacing(s)
    if gap is None:
        gap = auto_gap(s)
    reach = max(min(gap, spacing), 0.0) / 2.0
    joined = np.diff(s) <= gap
    mid_s, mid_z = 0.5 * (s[1:] + s[:-1]), 0.5 * (z[1:] + z[:-1])
    left_s, left_z = s - reach, z.copy()
    right_s, right_z = s + reach, z.copy()
    left_s[1:][joined], left_z[1:][joined] = mid_s[joined], mid_z[joined]
    right_s[:-1][joined], right_z[:-1][joined] = mid_s[joined], mid_z[joined]

    n_layers = np.array([len(c.tops) for c in cols])
    col = np.repeat(np.arange(len(cols)), n_layers)
    d_top = np.concatenate([np.asarray(c.tops, dtype=float) for c in cols])
    d_bot = np.concatenate([_layer_bottoms(np.asarray(c.tops, dtype=float), c.bottom)
                            for c in cols])
    vals = np.concatenate([np.asarray(c.values, dtype=float) for c in cols])
    has_doi = [c.doi is not None and np.isfinite(c.doi) for c in cols]
    doi = np.array([c.doi if ok else np.inf for c, ok in zip(cols, has_doi)], dtype=float)
    cover = np.where(0.5 * (d_top + d_bot) < doi[col], 1.0, 0.0)
    # every layer as top band, core, bottom band (same value and coverage)
    band = np.minimum(BAND_SHARE * (d_bot - d_top), BAND_MAX)
    d_top, d_bot = (np.column_stack([d_top, d_top + band, d_bot - band]).ravel(),
                    np.column_stack([d_top + band, d_bot - band, d_bot]).ravel())
    col, vals, cover = (np.repeat(a, 3) for a in (col, vals, cover))

    # left half (left edge -> column) and right half (column -> right edge) of every layer,
    # cells ordered by column, then side, then layer
    a_s = np.concatenate([left_s[col], s[col]])
    a_z = np.concatenate([left_z[col], z[col]])
    b_s = np.concatenate([s[col], right_s[col]])
    b_z = np.concatenate([z[col], right_z[col]])
    top, bot = np.tile(d_top, 2), np.tile(d_bot, 2)
    order = np.argsort(np.r_[2 * col, 2 * col + 1], kind="stable")
    keep = order[b_s[order] > a_s[order]]                  # no cells of zero width
    if not len(keep):
        return None
    a_s, a_z, b_s, b_z, top, bot = (v[keep] for v in (a_s, a_z, b_s, b_z, top, bot))
    verts = np.stack([np.column_stack([a_s, a_z - bot]), np.column_stack([b_s, b_z - bot]),
                      np.column_stack([b_s, b_z - top]), np.column_stack([a_s, a_z - top])],
                     axis=1).reshape(-1, 2)                # counter-clockwise, as core.cell_centres
    cells = np.arange(len(verts)).reshape(-1, 4)
    return SectionMesh(verts, cells, np.tile(vals, 2)[keep], quantity=quantity, unit=unit,
                       coverage=np.tile(cover, 2)[keep] if any(has_doi) else None,
                       coverage_cut=0.5, samples=column_samples(cols))
