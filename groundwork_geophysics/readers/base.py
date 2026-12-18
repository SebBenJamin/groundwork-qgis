"""Reader interface and result type (no QGIS/Qt)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..core.section_mesh import SectionMesh
from ..core.trace_section import TraceSection

Z_KINDS = ("elevation", "depth", "local", "unknown")
#: reader options that name a file read along with the data file (by its name when it lies
#: beside it, else by its path): a model response, a coordinate file, a header file, R2's
#: electrode positions. Package Project packs them and the remembered reads follow them.
FILE_OPTIONS = ("response", "positions_file", "header_file", "electrodes")


@dataclass
class ReaderResult:
    """What a reader gives: a cell model (``mesh``) or a trace section (``traces``), never
    both and never neither."""
    mesh: SectionMesh | None
    z_kind: str                      # "elevation" | "depth" | "local" | "unknown"
    provenance: dict = field(default_factory=dict)
    traces: TraceSection | None = None
    #: a radargram placed by positions of its own (its GPS, a coordinate file): those
    #: positions, (n, 2) in their own CRS, as they were read along with the traces and kept
    #: with the remembered read (``section.data.run_job``); empty when they could not be read,
    #: None when they were not asked for. Readers leave it None
    positions: np.ndarray | None = None

    def __post_init__(self):
        if (self.mesh is None) == (self.traces is None):
            raise ValueError("A read result holds either a cell model or a trace section.")
        if self.z_kind not in Z_KINDS:
            raise ValueError(f"z_kind must be one of {Z_KINDS}, got {self.z_kind!r}")


class Reader:
    """Turns an inversion-software output file into a SectionMesh in profile space."""

    name: str = ""
    label: str = ""

    def sniff(self, path: Path) -> bool:
        """Cheap check (reads at most a few KB) whether this reader likely handles the file.
        Must never raise."""
        raise NotImplementedError

    def read(self, path: Path, **options) -> ReaderResult:
        """Read the file. Raises ValueError with a readable message for unusable content."""
        raise NotImplementedError

    def companions(self, path: Path, options: dict) -> list[Path]:
        """The files beside ``path`` that reading it with ``options`` reads by a rule of
        its own (not named in an option, see ``FILE_OPTIONS``), those that are there.
        Package Project puts them beside the data file under the names the rule looks for:
        a reader that reads such a file must name it here."""
        return []

    def default_name(self, path: Path) -> str:
        """The name a dataset read from ``path`` gets unless the user types one: the file's
        stem (a reader may add what its header says, such as a radar antenna)."""
        return Path(path).stem


FILL_VALUE = -9999.0
#: z meanings a user can choose; the ``z_kind`` read option wins over the file's own hint
Z_CHOICES = ("elevation", "depth", "local")


def chosen_z_kind(options: dict, guess: str) -> str:
    """The ``z_kind`` read option when it is a user choice (elevation/depth/local), else
    ``guess`` (what the file itself suggests)."""
    z = options.get("z_kind")
    return z if z in Z_CHOICES else guess


def fill_mask(v) -> np.ndarray:
    """True where a value is a ResIPy-style fill (-9999) or not finite."""
    v = np.asarray(v, dtype=float)
    return ~np.isfinite(v) | (v <= FILL_VALUE + 1e-6)


def coverage_values(raw) -> np.ndarray:
    """A file's coverage as the fade reads it: ``-inf`` (no ray at all, pyGIMLi's log of 0)
    one unit below the lowest finite coverage, so it fades with the low values; fills
    (-9999), nan and +inf become nan (unknown, drawn in full)."""
    c = np.asarray(raw, dtype=float).copy()
    none = np.isneginf(c)
    c[fill_mask(c)] = np.nan
    finite = c[np.isfinite(c)]
    c[none] = (finite.min() - 1.0) if finite.size else np.nan
    return c


def is_log10_pair(arr: np.ndarray, value_col: int, log_col: int, tol: float = 0.02) -> bool:
    """True when column ``log_col`` is log10 of column ``value_col`` in every row with a
    usable (positive, non-fill) value, and there is at least one such row. Used to tell
    R2 (x z rho log10) from ZondRes2D (x z log10 rho) text by content."""
    a = np.asarray(arr, dtype=float)
    if a.ndim != 2 or a.shape[1] <= max(value_col, log_col):
        return False
    v, lg = a[:, value_col], a[:, log_col]
    ok = ~fill_mask(v) & (v > 0) & np.isfinite(lg)
    if not ok.any():
        return False
    return bool(np.all(np.abs(np.log10(v[ok]) - lg[ok]) <= tol))


def _no_position(a: np.ndarray) -> np.ndarray:
    """True where a coordinate is missing: not finite, or the -9999 fill itself."""
    return ~np.isfinite(a) | (np.abs(a - FILL_VALUE) < 1e-6)


def mesh_from_resistivity_points(x, z, v, name: str,
                                 z_kind: str = "unknown") -> tuple[SectionMesh, int, str]:
    """``mesh_from_points`` for a resistivity model in ohm.m."""
    return mesh_from_points(x, z, v, name, z_kind)


def mesh_from_points(x, z, v, name: str, z_kind: str = "unknown",
                     quantity: str = "resistivity",
                     unit: str = "ohm.m", coverage=None,
                     coverage_cut: float | None = None) -> tuple[SectionMesh, int, str]:
    """Mesh of a cell-centre model: ``(mesh, n_masked, reconstruction)``.

    ``coverage`` (one value per point, read by ``coverage_values``) and ``coverage_cut``
    (the file's own resolved/unresolved threshold) are carried by the mesh.

    For a resistivity model checks positivity first. Then rebuilds the real cells when the
    centres form rows or columns (``SectionMesh.from_cell_centres``; ``reconstruction`` is
    "rows" or "columns"): a fill/NaN value keeps its cell, without a value. Otherwise
    fill/NaN points are dropped and the rest triangulated ("delaunay"). Points without a
    position are always dropped. ``z_kind`` "depth" puts the top edge of a row model on the
    surface. The mesh carries ``quantity`` and ``unit``. ValueErrors name the file."""
    x, z, v = (np.asarray(a, dtype=float) for a in (x, z, v))
    masked = fill_mask(v)
    unplaced = _no_position(x) | _no_position(z)
    n_masked = int((masked | unplaced).sum())
    if (masked | unplaced).all():
        raise ValueError(f"{name}: all {n_masked} values are fill values (-9999) or NaN; nothing to read")
    if quantity == "resistivity":
        n_neg = int((v[~(masked | unplaced)] <= 0).sum())
        if n_neg:
            raise ValueError(f"{name}: {n_neg} resistivity value(s) are zero or negative (invalid data)")
    keep = ~unplaced
    v = np.where(masked, np.nan, v)[keep]
    if coverage is not None:
        coverage = coverage_values(coverage)[keep]
    try:
        mesh, kind = SectionMesh.from_cell_centres(x[keep], z[keep], v, z_kind=z_kind,
                                                   coverage=coverage,
                                                   quantity=quantity, unit=unit)
    except ValueError as exc:
        raise ValueError(f"{name}: {exc}") from None
    if coverage_cut is not None and np.isfinite(coverage_cut):
        mesh.coverage_cut = float(coverage_cut)
    return mesh, n_masked, kind
