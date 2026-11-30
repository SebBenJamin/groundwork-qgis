"""The surface a section's depth models hang from. QGIS-free.

Every profile has exactly one (``Surface``), the first of: the station elevations or the DEM
(``Profile.metadata["topography"]`` holds the choice, "stations", the default, or "dem"); the
top edge of an elevation model; the line through the elevations of the profile's soundings
(``sounding_line``); the top edge of a local-height model, its highest point at 0; a flat line
at 0. The last two are "local" (no real heights) until the profile has a
reference height, ``metadata["reference_height"] = {"s": chainage, "z": height}``, which
shifts them so the surface passes through it."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..core.model import StationSet

TOPOGRAPHY_SOURCES = ("stations", "dem")
SURFACE_KINDS = ("stations", "dem", "model", "soundings", "local_model", "flat")
#: surface kinds with real heights
REAL_KINDS = ("stations", "dem", "model", "soundings")
#: surface kinds without real heights: shifted by the reference height, local without one
LOCAL_KINDS = ("local_model", "flat")
#: station sets an import made from soundings: heights for the ground line, never marks
SOUNDING_SET_METHODS = ("tem", "ves")
#: metres along the line: soundings closer than this (the plugin's precision) are at one
#: distance, where one line cannot pass through both
SOUNDING_PLACE_M = 0.01


@dataclass
class Surface:
    """A profile's surface: ``line`` (s ascending, z), what it comes from (``kind``, one of
    ``SURFACE_KINDS``) and, for a local kind, the ``shift`` already added to the line to
    meet the reference height (``referenced``)."""
    line: tuple[np.ndarray, np.ndarray]
    kind: str
    shift: float = 0.0
    referenced: bool = False

    def __post_init__(self):
        if self.kind not in SURFACE_KINDS:
            raise ValueError(f"surface kind must be one of {SURFACE_KINDS}, got {self.kind!r}")

    @property
    def has_reference(self) -> bool:
        return self.referenced

    @property
    def local(self) -> bool:
        """No real heights: a local model's top or the flat line, without a reference."""
        return self.kind in LOCAL_KINDS and not self.referenced


def reference_height(metadata: dict) -> tuple[float, float] | None:
    """(chainage, height) of the profile's reference height; None when unset or unusable."""
    ref = metadata.get("reference_height")
    try:
        s, z = float(ref["s"]), float(ref["z"])
    except (KeyError, TypeError, ValueError):
        return None
    return (s, z) if np.isfinite(s) and np.isfinite(z) else None


def local_surface(line: tuple[np.ndarray, np.ndarray], kind: str,
                  metadata: dict) -> Surface:
    """A ``LOCAL_KINDS`` surface, shifted to the profile's reference height when it has
    one (shift = reference z - line at reference s)."""
    ref = reference_height(metadata)
    if ref is None:
        return Surface(line, kind)
    shift = float(ref[1] - np.interp(ref[0], *line))
    return Surface((line[0], line[1] + shift), kind, shift, True)


def flat_line(length: float) -> tuple[np.ndarray, np.ndarray]:
    """0 from chainage 0 to ``length``."""
    return np.array([0.0, max(float(length), 0.0)]), np.zeros(2)


def sounding_line(points: list[tuple[float, float]], length: float
                  ) -> tuple[np.ndarray, np.ndarray] | None:
    """The ground line through every sounding's own elevation, ``points`` (chainage,
    elevation): straight between them in order of chainage, level from 0 to the first and
    from the last to ``length``. Only soundings at the same distance (within
    ``SOUNDING_PLACE_M``) cannot all be on one line: there it takes their mean elevation.
    The line only; each sounding keeps its own elevation (its column starts there) and none
    is merged, moved or dropped. None without a finite point."""
    pts = np.array([(s, z) for s, z in points if np.isfinite(s) and np.isfinite(z)],
                   dtype=float).reshape(-1, 2)
    if not len(pts):
        return None
    pts = pts[np.argsort(pts[:, 0], kind="stable")]
    starts, first = [0], pts[0, 0]              # one distance: within 1 cm of its first
    for i, si in enumerate(pts[1:, 0], 1):
        if si - first >= SOUNDING_PLACE_M:
            starts.append(i)
            first = si
    groups = np.split(pts, starts[1:])
    s = np.array([g[0, 0] for g in groups])
    z = np.array([g[:, 1].mean() for g in groups])
    length = max(float(length), 0.0)
    if s[0] > 0.0:
        s, z = np.r_[0.0, s], np.r_[z[0], z]
    if s[-1] < length:
        s, z = np.r_[s, length], np.r_[z, z[-1]]
    return s, z


def topo_set(sets: list[StationSet]) -> StationSet | None:
    """The first station set with at least one elevation."""
    for s in sets:
        if len(s.xyz) and np.isfinite(s.xyz[:, 2]).any():
            return s
    return None


def station_line(sets: list[StationSet]) -> tuple[np.ndarray, np.ndarray] | None:
    """(chainage, elevation) of ``topo_set(sets)``, ascending, without missing values."""
    s = topo_set(sets)
    if s is None:
        return None
    ok = np.isfinite(s.xyz[:, 2]) & np.isfinite(s.chainage)
    order = np.argsort(s.chainage[ok], kind="stable")
    return s.chainage[ok][order].astype(float), s.xyz[ok, 2][order].astype(float)


def station_labels(numbers: np.ndarray) -> list[str]:
    """Label the first station and every station whose number is a multiple of 10."""
    numbers = np.asarray(numbers, dtype=int)
    first = int(numbers.min()) if len(numbers) else None
    return [str(n) if (n % 10 == 0 or n == first) else "" for n in numbers.tolist()]


def station_marks(sets: list[StationSet], electrodes=None
                  ) -> tuple[list[tuple[float, str]], np.ndarray]:
    """The station ticks of a section, from ``topo_set(sets)`` (else the first set):
    ``[(chainage, label), ...]`` and the measured elevations aligned with them (nan where
    a station has none). The ticks are drawn at the measured heights whatever surface the
    models hang from, so a DEM that disagrees with them shows (spec 4.2). Without a
    station set, the derived ``electrodes`` (``core.layout.Electrodes``), with no heights.
    A station set made from soundings (method "tem" or "ves") gives no marks or labels: its
    heights make the ground line only (``station_line``)."""
    marked = [s for s in sets if s.method not in SOUNDING_SET_METHODS]
    if sets and not marked:
        return [], np.empty(0)
    st = topo_set(marked) or (marked[0] if marked else None)
    if st is None:
        if electrodes is None:
            return [], np.empty(0)
        s = np.asarray(electrodes.chainage, dtype=float)
        return (list(zip(s.tolist(), station_labels(electrodes.numbers))),
                np.full(len(s), np.nan))
    z = (st.xyz[:, 2].astype(float) if len(st.xyz) == len(st.chainage)
         else np.full(len(st.chainage), np.nan))
    return list(zip(st.chainage.astype(float).tolist(), station_labels(st.numbers))), z.copy()


def measured_line(stations: list[tuple[float, str]], heights: np.ndarray | None
                  ) -> tuple[np.ndarray, np.ndarray] | None:
    """(s, z) of the ``stations`` (as in the snapshot) that have a measured height,
    ascending; None with fewer than two."""
    if heights is None or len(heights) != len(stations):
        return None
    s = np.array([st[0] for st in stations], dtype=float)
    z = np.asarray(heights, dtype=float)
    ok = np.isfinite(s) & np.isfinite(z)
    if ok.sum() < 2:
        return None
    order = np.argsort(s[ok], kind="stable")
    return s[ok][order], z[ok][order]


def dem_line(dem: tuple[np.ndarray, np.ndarray] | None,
             stations: tuple[np.ndarray, np.ndarray] | None = None
             ) -> tuple[np.ndarray, np.ndarray] | None:
    """DEM samples ``(s, z)`` as a topography line. A NaN sample (nodata, or off the raster)
    takes the ``stations`` line's elevation at the same s: the DEM is used where it has data
    and the stations elsewhere, so no flat surface is invented past the raster's edge.
    Without a station line NaN samples are dropped. ``None`` when the DEM has no valid
    sample or fewer than two samples remain."""
    if dem is None:
        return None
    s, z = (np.asarray(a, dtype=float) for a in dem)
    keep = np.isfinite(s)
    s, z = s[keep], z[keep].copy()
    missing = ~np.isfinite(z)
    if missing.all():
        return None
    if stations is not None:
        z[missing] = np.interp(s[missing], *stations)
    else:
        s, z = s[~missing], z[~missing]
    if len(s) < 2:
        return None
    order = np.argsort(s, kind="stable")
    return s[order], z[order]


# -- the ground line a profile's interpretation hangs on -------------------------------------
#: metadata key of the remembered real ground line ({"s": [...], "z": [...]})
INTERP_GROUND = "interp_ground"
#: metadata key: ids of the pieces drawn while the profile had no heights (stored in depth
#: below its local surface; they settle once real heights arrive)
LOCAL_PIECE_IDS = "local_piece_ids"
#: metadata key: the user kept the elevations while the profile has no heights
KEPT_LOCAL = "kept_local"
#: metadata key of stores written before this build: every piece of the profile was drawn
#: without heights. Only read (as every piece of the editable version listed in
#: ``LOCAL_PIECE_IDS``); never written again
LEGACY_LOCAL = "local_pieces"
#: metadata key of a development build: frozen version id -> {"ground", "local"}; only read
#: when a version frozen then is restored (frozen grounds live in the interpretation store)
FROZEN_GROUNDS = "interp_ground_versions"


#: the profile metadata that says how its interpretation hangs on the ground
GROUND_KEYS = (INTERP_GROUND, LEGACY_LOCAL, LOCAL_PIECE_IDS, KEPT_LOCAL)


def ground_state(metadata: dict, piece_ids=()) -> dict:
    """What is remembered about how a profile's interpretation hangs on the ground, as this
    build writes it: ``GROUND_KEYS`` with None for "not there": the remembered real ground,
    the sorted ids of the pieces drawn without heights, ``KEPT_LOCAL`` True. The flag of an
    older store (``LEGACY_LOCAL``) is read as every id in ``piece_ids`` (the pieces of the
    editable version on the profile) drawn without heights, and is None in the result."""
    import copy
    meta = metadata or {}
    marked = set(meta.get(LOCAL_PIECE_IDS) or ())
    if meta.get(LEGACY_LOCAL):
        marked |= set(piece_ids)
    return {INTERP_GROUND: copy.deepcopy(meta.get(INTERP_GROUND)), LEGACY_LOCAL: None,
            LOCAL_PIECE_IDS: sorted(marked) or None, KEPT_LOCAL: True if meta.get(KEPT_LOCAL)
            else None}


def put_ground_state(metadata: dict, state: dict) -> None:
    """Write ``state`` (``ground_state``'s form) into ``metadata``: a None key is removed."""
    import copy
    for key in GROUND_KEYS:
        value = state.get(key)
        if value is None:
            metadata.pop(key, None)
        else:
            metadata[key] = copy.deepcopy(value)


def marked_ids(state: dict) -> set:
    """The ids of the pieces drawn without heights in ``state``."""
    return set(state.get(LOCAL_PIECE_IDS) or ())


def waits_to_settle(metadata: dict) -> bool:
    """Whether pieces of the profile drawn without heights wait for real heights (or the
    elevations were kept while it had none)."""
    meta = metadata or {}
    return bool(meta.get(LEGACY_LOCAL) or meta.get(LOCAL_PIECE_IDS) or meta.get(KEPT_LOCAL))


def hung_stretch(pieces, state: dict) -> tuple[float, float] | None:
    """(min, max) chainage of the vertices of the pieces hung on the remembered ground (not
    those drawn without heights); None when there are none."""
    marked = marked_ids(state)
    s = [v[0] for p in pieces if p.id not in marked for v in p.vertices]
    return (float(min(s)), float(max(s))) if s else None


def agreed_ground(record, line, stretch) -> dict:
    """The remembered ground once a piece is saved with nothing to decide: ``line`` (the
    current ground) outside ``stretch``, the remembered ``record`` kept inside it unchanged
    (so small changes there add up until they are said), its value at the ends of the
    stretch included; the two meet within a centimetre beyond each end. Without a usable
    record or stretch: ``line`` itself."""
    old = remembered_ground({INTERP_GROUND: record})
    new = ground_record(line)
    if old is None or stretch is None:
        return new
    a, b = stretch
    os_, oz = old
    ns, nz = np.asarray(new["s"]), np.asarray(new["z"])
    lo, hi = round(a - 0.01, 2), round(b + 0.01, 2)
    inner = [a] + [v for v in os_ if a < v < b] + ([b] if b > a else [])
    s = [*ns[ns < lo], lo, *inner, hi, *ns[ns > hi]]
    z = [*nz[ns < lo], *np.round(np.interp([lo], ns, nz), 2),
         *np.round(np.interp(inner, os_, oz), 2), *np.round(np.interp([hi], ns, nz), 2),
         *nz[ns > hi]]
    return {"s": [float(v) for v in s], "z": [float(v) for v in z]}


#: metres: a ground that differs from the remembered one by more than this has changed (the
#: plugin keeps positions to the centimetre; 5 cm stays clear of rounding on steep ground)
GROUND_CHANGE_M = 0.05
#: metres: the remembered line keeps every point that matters to this, measured vertically
GROUND_THIN_M = 0.01


def ground_record(line) -> dict:
    """``line`` (s, z) as stored with the profile: to the centimetre, thinned to the points
    that matter (``thinned_vertically`` within ``GROUND_THIN_M``, the ends kept)."""
    s, z = (np.round(np.asarray(a, dtype=float), 2) for a in line)
    keep = thinned_vertically(s, z, GROUND_THIN_M)
    return {"s": [float(v) for v in s[keep]], "z": [float(v) for v in z[keep]]}


def thinned_vertically(s: np.ndarray, z: np.ndarray, tolerance: float) -> np.ndarray:
    """Indices of the points of the line (s ascending) to keep so that the line straight
    between them stays within ``tolerance`` VERTICALLY of every point (Douglas-Peucker on
    the vertical distance; on steep ground a perpendicular tolerance lets the height drift).
    The ends are kept."""
    n = len(s)
    if n <= 2:
        return np.arange(n)
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        inner = np.arange(a + 1, b)
        ds = s[b] - s[a]
        chord = z[a] + (z[b] - z[a]) * ((s[inner] - s[a]) / ds if ds > 0 else 0.0)
        dev = np.abs(z[inner] - chord)
        i = int(np.argmax(dev))
        if dev[i] > tolerance:
            k = int(inner[i])
            keep[k] = True
            stack += [(a, k), (k, b)]
    return np.nonzero(keep)[0]


def remembered_ground(metadata: dict) -> tuple[np.ndarray, np.ndarray] | None:
    """The stored ground line of a profile's interpretation; None without a usable one."""
    rec = (metadata or {}).get(INTERP_GROUND)
    try:
        s, z = np.asarray(rec["s"], dtype=float), np.asarray(rec["z"], dtype=float)
    except (KeyError, TypeError, ValueError):
        return None
    if s.ndim != 1 or len(s) == 0 or s.shape != z.shape or not np.isfinite(s).all() \
            or not np.isfinite(z).all():
        return None
    return s, z


def largest_change(old, new, s0: float, s1: float) -> float:
    """The largest difference |new - old| between two ground lines over chainage s0..s1
    (both straight between their points, level beyond their ends)."""
    (os_, oz), (ns, nz) = ((np.asarray(a, dtype=float) for a in line) for line in (old, new))
    s = np.concatenate([[s0, s1], os_, ns])
    s = s[(s >= s0) & (s <= s1)]
    return float(np.max(np.abs(np.interp(s, ns, nz) - np.interp(s, os_, oz))))
