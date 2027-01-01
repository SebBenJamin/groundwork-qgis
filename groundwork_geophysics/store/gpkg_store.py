"""GeoPackage project store. QGIS-free: uses only ``osgeo.ogr`` / ``osgeo.osr``.

One GeoPackage holds a whole workbench project: spatial layers ``profiles`` and ``stations``
(which QGIS can display via :meth:`ProjectStore.layer_uri`) and attribute tables
``station_sets``, ``datasets`` and ``wb_meta``.  Every operation opens the file, does its work
and closes it again, so no file lock outlives a call; the reads of one pass
(``ProjectStore.reading``) share one open file, closed when the pass ends.  GDAL exceptions are
enabled only inside ``gdal.ExceptionMgr`` blocks, never process-wide.
"""
from __future__ import annotations

import copy
import json
import math
import os
import threading
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple

import numpy as np
from osgeo import gdal, ogr, osr

from ..core.chainage import remap
from ..core.interpretation import INTERP_GROUND, LOCAL_PIECE_IDS
from ..core.model import Dataset, Profile, StationSet
from .hidden_store import HiddenBoreholesMixin
from .interp_store import InterpStoreMixin
from .notes_store import FieldNotesMixin

SCHEMA_VERSION = 4
#: tables whose 0.7 ``letter`` column became ``name`` (schema 1 -> 2)
NAME_TABLES = ("interp_features", "interp_lines_3d", "interp_polygons_3d", "interp_points_3d",
               "interp_footprints")

_STR, _INT, _REAL = ogr.OFTString, ogr.OFTInteger, ogr.OFTReal
_INT64 = ogr.OFTInteger64

_STATION_SET_FIELDS = [("id", _STR), ("profile_id", _STR), ("name", _STR), ("method", _STR),
                       ("metre0", _REAL), ("warnings", _STR)]
_DATASET_FIELDS = [("id", _STR), ("profile_id", _STR), ("station_set_id", _STR), ("kind", _STR),
                   ("source_path", _STR), ("source_mtime", _REAL), ("source_sha1", _STR),
                   ("reader", _STR), ("reader_options", _STR), ("provenance", _STR),
                   ("version", _INT), ("parent_id", _STR), ("quantity", _STR), ("unit", _STR),
                   ("name", _STR), ("seq", _INT64)]
_STATION_FIELDS = [("set_id", _STR), ("profile_id", _STR), ("set_name", _STR), ("method", _STR),
                   ("number", _INT64), ("chainage", _REAL), ("offset", _REAL), ("seq", _INT64),
                   ("inline", _REAL), ("name", _STR)]


@contextmanager
def _exceptions():
    """Enable GDAL/OGR/OSR exceptions for the duration of the block only."""
    with ExitStack() as stack:
        for mod in (gdal, ogr, osr):
            stack.enter_context(mod.ExceptionMgr(useExceptions=True))
        yield


def _srs(authid: str) -> osr.SpatialReference:
    try:
        with _exceptions():
            srs = osr.SpatialReference()
            srs.SetFromUserInput(authid)
            srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            geographic = srs.IsGeographic()
    except RuntimeError as exc:
        raise ValueError(f"Unknown CRS {authid!r}: {exc}") from None
    if geographic:
        raise ValueError(f"Profiles need a projected CRS (metres); {authid} is geographic")
    return srs


def _q(value: str) -> str:
    """SQL string literal."""
    return "'" + str(value).replace("'", "''") + "'"


def _dumps(obj) -> str:
    return json.dumps(obj, sort_keys=True)


def _real(feat, name, default=float("nan")) -> float:
    if feat.IsFieldNull(name) or not feat.IsFieldSet(name):
        return default
    return feat.GetFieldAsDouble(name)


def _text(feat, name) -> str:
    return "" if feat.IsFieldNull(name) else feat.GetFieldAsString(name)


# -- answers kept across passes --------------------------------------------------------------
# What the store reads (a profile, its station sets, its datasets, ...) is kept per file and
# handed out again only while the file is provably the same: the key holds a write count that
# every writer in the plugin raises (``note_written``) and the file's own state - size, time,
# file id and the SQLite header of the file and of its -wal and -shm files, which SQLite
# changes with every committed write, also one made by QGIS editing a layer of the file or by
# another program. When the state cannot be read, nothing is kept.
_SHARED: dict[str, list] = {}               # file -> [signature, {key: answer}]
_WRITES: dict[str, int] = {}                # file -> writes noted in this session
_SHARED_LOCK = threading.Lock()
_SHARED_MAX = 512                           # answers per file; more: the file starts afresh
#: (suffix, bytes of its header): the database header with its change counter, the WAL
#: header with its salts, the WAL index header with its frame count and checksums
_SIGNED = (("", 100), ("-wal", 32), ("-shm", 48))


def _file_key(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def note_written(path) -> None:
    """Called by everything that writes the Groundwork file ``path``: answers kept from it are
    read afresh."""
    key = _file_key(path)
    with _SHARED_LOCK:
        _WRITES[key] = _WRITES.get(key, 0) + 1
        _SHARED.pop(key, None)


def _file_state(path) -> tuple | None:
    """The state of ``path`` and its SQLite side files (``_SIGNED``); None when it cannot be
    read."""
    out = []
    for suffix, size in _SIGNED:
        name = str(path) + suffix
        try:
            st = os.stat(name)
            with open(name, "rb") as fh:
                head = fh.read(size)
        except OSError:
            if not suffix:
                return None
            out.append(None)                # no side file (not in WAL mode, or all closed)
            continue
        out.append((st.st_mtime_ns, st.st_size, st.st_ino, head))
    return tuple(out)


def _make_layer(ds, name, fields, geom=ogr.wkbNone, srs=None):
    lyr = ds.CreateLayer(name, srs, geom)
    for fname, ftype in fields:
        lyr.CreateField(ogr.FieldDefn(fname, ftype))
    return lyr


def _migrate_1_to_2(path: Path) -> None:
    """0.7 -> 0.8: interpretation features got a name instead of a letter. ``letter`` is
    renamed to ``name``; where a table already has a ``name`` field (one the user added),
    the letter fills the empty names and ``letter`` stays as an ordinary user field.
    One transaction: a failure leaves the file as it was."""
    if not os.access(path, os.W_OK):
        raise ValueError(f"This Groundwork file needs a one-time update for 0.8 but cannot be "
                         f"written: {path}. Close other programs using it, or make it "
                         f"writable, and open it again.")
    try:
        with _exceptions():
            ds = ogr.Open(str(path), 1)
            try:
                ds.StartTransaction()
                try:
                    for table in NAME_TABLES:
                        lyr = ds.GetLayerByName(table)
                        if lyr is None:
                            continue
                        defn = lyr.GetLayerDefn()
                        old = defn.GetFieldIndex("letter")
                        if old < 0:
                            continue
                        if defn.GetFieldIndex("name") < 0:
                            lyr.AlterFieldDefn(old, ogr.FieldDefn("name", ogr.OFTString),
                                               ogr.ALTER_NAME_FLAG)
                        else:
                            ds.ExecuteSQL(f'UPDATE "{table}" SET "name" = "letter" '  # nosec B608
                                          f"WHERE \"name\" IS NULL OR \"name\" = ''")
                    ds.ExecuteSQL("UPDATE wb_meta SET value = '2' "
                                  "WHERE key = 'schema_version'")
                except BaseException:
                    ds.RollbackTransaction()
                    raise
                else:
                    ds.CommitTransaction()
            finally:
                ds = None
    except RuntimeError as exc:
        raise ValueError(f"This Groundwork file needs a one-time update for 0.8 but cannot be "
                         f"written: {path}. Close other programs using it, or make it "
                         f"writable, and open it again. ({exc})") from None


def _migrate_2_to_3(path: Path) -> None:
    """0.8 -> 0.9: stations get ``inline``, their distance in the model file's own in-line
    metres (NULL where unknown). One transaction: a failure leaves the file as it was."""
    if not os.access(path, os.W_OK):
        raise ValueError(f"This Groundwork file needs a one-time update for 0.9 but cannot be "
                         f"written: {path}. Close other programs using it, or make it "
                         f"writable, and open it again.")
    try:
        with _exceptions():
            ds = ogr.Open(str(path), 1)
            try:
                ds.StartTransaction()
                try:
                    lyr = ds.GetLayerByName("stations")
                    if lyr.GetLayerDefn().GetFieldIndex("inline") < 0:
                        lyr.CreateField(ogr.FieldDefn("inline", _REAL))
                    ds.ExecuteSQL("UPDATE wb_meta SET value = '3' "
                                  "WHERE key = 'schema_version'")
                except BaseException:
                    ds.RollbackTransaction()
                    raise
                else:
                    ds.CommitTransaction()
            finally:
                lyr = ds = None
    except RuntimeError as exc:
        raise ValueError(f"This Groundwork file needs a one-time update for 0.9 but cannot be "
                         f"written: {path}. Close other programs using it, or make it "
                         f"writable, and open it again. ({exc})") from None


def _migrate_3_to_4(path: Path) -> None:
    """0.11 -> 0.12: stations get ``name``, their point name from the positions they were
    read from (NULL where none). One transaction: a failure leaves the file as it was."""
    message = (f"This Groundwork file needs a one-time update for 0.12 but cannot be "
               f"written: {path}. Close other programs using it, or make it writable, and "
               f"open it again.")
    if not os.access(path, os.W_OK):
        raise ValueError(message)
    try:
        with _exceptions():
            ds = ogr.Open(str(path), 1)
            try:
                ds.StartTransaction()
                try:
                    lyr = ds.GetLayerByName("stations")
                    if lyr.GetLayerDefn().GetFieldIndex("name") < 0:
                        lyr.CreateField(ogr.FieldDefn("name", _STR))
                    ds.ExecuteSQL("UPDATE wb_meta SET value = '4' "
                                  "WHERE key = 'schema_version'")
                except BaseException:
                    ds.RollbackTransaction()
                    raise
                else:
                    ds.CommitTransaction()
            finally:
                lyr = ds = None
    except RuntimeError as exc:
        raise ValueError(f"{message} ({exc})") from None


#: (index, table, column) of the attribute indexes the store's lookups by id use: without
#: them each lookup (a profile's station sets, its stations, its datasets) read the whole
#: table, so a survey of thousands of profiles took minutes to open and import. An index
#: changes no table and no row: a file with them stays readable by every earlier version.
INDEXES = (("gw_stations_set_id", "stations", "set_id"),
           ("gw_station_sets_profile_id", "station_sets", "profile_id"),
           ("gw_station_sets_id", "station_sets", "id"),
           ("gw_datasets_profile_id", "datasets", "profile_id"),
           ("gw_datasets_id", "datasets", "id"),
           ("gw_profiles_id", "profiles", "id"))


class ProfileLine(NamedTuple):
    """A profile's id, name and line (``ProjectStore.profile_lines``)."""
    id: str
    name: str
    xy: np.ndarray


def _frozen(a) -> np.ndarray:
    a = np.array(a, dtype=float)
    a.setflags(write=False)
    return a


def _missing_indexes(ds) -> list[tuple[str, str, str]]:
    """The ``INDEXES`` the open file lacks (of tables it has)."""
    have = set()
    res = ds.ExecuteSQL("SELECT name FROM sqlite_master WHERE type = 'index'")
    if res is not None:
        try:
            have = {f.GetField(0) for f in res}
        finally:
            ds.ReleaseResultSet(res)
    return [i for i in INDEXES if i[0] not in have and ds.GetLayerByName(i[1]) is not None]


def _add_indexes(path: Path) -> bool:
    """Add the ``INDEXES`` a file lacks. Best effort: a file that cannot be written now (read
    only, locked) stays as it is and is only slower; True when anything was added."""
    try:
        with _exceptions():
            ds = ogr.Open(str(path), 0)
            try:
                missing = _missing_indexes(ds)
            finally:
                ds = None
            if not missing or not os.access(path, os.W_OK):
                return False
            ds = ogr.Open(str(path), 1)
            try:
                for name, table, column in _missing_indexes(ds):
                    ds.ExecuteSQL(f'CREATE INDEX IF NOT EXISTS "{name}" '  # nosec B608
                                  f'ON "{table}" ("{column}")')
            finally:
                ds = None
    except RuntimeError:
        return False
    return True


#: metres: where the old line is sampled to find what lands on an end of the new line (the
#: exact points where the old line passes an end are added, so on a straight new line no
#: excursion is missed; on a bent one an excursion shorter than this may be)
_STEP = 0.05
#: metres: a piece (or part) that the move would shrink to under this along the line (a
#: line) or to about no area (a polygon) cannot be placed on the new line; and an old run
#: shorter than this that lands on an end of the new line is that same end (the project
#: keeps nothing finer than a centimetre): what lies on it is placed at the end, silently
COLLAPSED = 0.01


@dataclass
class LineMap:
    """How a profile's old line maps onto a new one (``chainage.remap``, the mapping
    everything on the line is moved with). ``beyond``: the runs of old chainage (lo, hi,
    end) whose map points land on an end (0 or the new length) of the new line, i.e. lie
    past it or off it there; a run at an old end goes on past that end. ``ends`` maps a new
    end to the old chainage where the old line first reaches it from what is kept."""
    old_ch: object
    new_ch: object
    beyond: list
    ends: dict

    @property
    def cuts(self) -> bool:
        return bool(self.beyond)

    def run_of(self, s: float):
        """The run beyond the new line that old chainage ``s`` lies in, or None."""
        return next((r for r in self.beyond if r[0] <= s <= r[1]), None)

    def kept(self) -> list:
        """The old chainage stretches that are kept (between the runs beyond)."""
        out, lo = [], -math.inf
        for a, b, _end in sorted(self.beyond):
            if a > lo:
                out.append((lo, a))
            lo = max(lo, b)
        if lo < math.inf:
            out.append((lo, math.inf))
        return out

    def land(self, s: float) -> float:
        """Where old chainage ``s`` goes on the new line: the end it lands on when it lies
        beyond the new line, else ``remap``."""
        run = self.run_of(float(s))
        return float(run[2]) if run is not None else float(
            remap(self.old_ch, self.new_ch, np.array([float(s)]))[0])

    def carry(self, s: float) -> float:
        """Where old chainage ``s`` goes, keeping its real place: beyond the new line it
        lies as far past the end it lies beyond as its map point lies past that end along
        the end segment's outward direction, so before 0 or past the new length; else
        ``remap``. Always finite. A field note is moved with this: nothing of it is
        clamped, and on a line along the same direction a later move back finds it where
        it was (on a turned or bent line it is measured along the new end's direction: a
        stated limit)."""
        s = float(s)
        run = self.run_of(s)
        if run is None:
            return float(remap(self.old_ch, self.new_ch, np.array([s]))[0])
        nxy = np.asarray(self.new_ch.xy, float)
        length = float(self.new_ch.length)
        point = np.asarray(self.old_ch.to_xy(np.array([s])), float).reshape(-1)[:2]
        # the end it lands on first, then the other one: past either, it keeps that distance
        ends = [(0.0, nxy[0], nxy[1]), (length, nxy[-1], nxy[-2])]
        if float(run[2]) != 0.0:
            ends.reverse()
        for end, tip, back in ends:
            out = (tip - back) / float(np.hypot(*(tip - back)))
            past = float(np.dot(point - tip, out))
            if past > 0.0:
                return end - past if end == 0.0 else end + past
        # its map point lies along the new line
        return float(np.asarray(self.new_ch.project(point[None, :])[0]).reshape(-1)[0])


def line_map(old_ch, new_ch) -> LineMap:
    """Which runs of the old line lie beyond the new one (``LineMap``): the old line is
    sampled every 5 cm, with every old vertex and every point where an old segment passes
    the extension of a new end's segment added; between samples where the landing changes
    (inside / on the start / on the end) the change is found by bisection to below 0.1 mm.
    A run of under 1 cm is the same end. A stretch of the old line in the middle that the
    new line does not run along (a step across it) is not a run: it is mapped as always
    (squeezed), and only a piece the move would shrink below 1 cm is deleted
    (``line_cut_plan``)."""
    length_old, length_new = float(old_ch.length), float(new_ch.length)
    oxy, nxy = np.asarray(old_ch.xy, float), np.asarray(new_ch.xy, float)
    knots = np.r_[0.0, np.cumsum(np.hypot(*np.diff(oxy, axis=0).T))]
    samples = [np.arange(a, b, _STEP) for a, b in zip(knots[:-1], knots[1:])] + [knots]
    for e, d in ((nxy[0], nxy[0] - nxy[1]), (nxy[-1], nxy[-1] - nxy[-2])):
        for (a, b), k0, k1 in zip(zip(oxy[:-1], oxy[1:]), knots[:-1], knots[1:]):
            den = float(np.dot(b - a, d))
            if abs(den) > 1e-12:
                t = float(np.dot(e - a, d)) / den
                if 0.0 < t < 1.0:
                    samples.append(np.array([k0 + t * (k1 - k0)]))
    grid = np.unique(np.clip(np.concatenate(samples), 0.0, length_old))

    def state(s):
        f = remap(old_ch, new_ch, np.asarray(s, dtype=float))
        return np.where(f <= 1e-7, 0, np.where(f >= length_new - 1e-7, 2, 1))

    st = state(grid)

    def edge(a, b):
        """The change of landing between a (state sa) and b (state sb): the old point that
        lands exactly on a new end, where projecting that end back onto the old line finds
        one between a and b (a straight stretch); else by bisection to 0.1 mm."""
        sa = int(state([a])[0])
        for end in (0.0, length_new):
            back = float(remap(new_ch, old_ch, np.array([end]))[0])
            if a - 1e-9 <= back <= b + 1e-9 and abs(float(remap(
                    old_ch, new_ch, np.array([back]))[0]) - end) < 1e-6:
                return back
        for _ in range(50):
            if b - a < 1e-7:
                break
            m = 0.5 * (a + b)
            if int(state([m])[0]) == sa:
                a = m
            else:
                b = m
        return 0.5 * (a + b)

    runs = []
    bounds = [0.0]
    for i in range(1, len(grid)):
        if st[i] != st[i - 1]:
            bounds.append(edge(grid[i - 1], grid[i]))
    bounds.append(length_old)
    states = [int(st[0])]
    for i in range(1, len(grid)):
        if st[i] != st[i - 1]:
            states.append(int(st[i]))
    ends = {}
    for k, code in enumerate(states):
        a, b = bounds[k], bounds[k + 1]
        if code == 1 or b - a < COLLAPSED:      # within a centimetre: the same end
            continue
        end = 0.0 if code == 0 else length_new
        lo = -math.inf if a <= 0.0 else a
        hi = math.inf if b >= length_old else b
        runs.append((lo, hi, end))
        for edge_s, neighbour in ((a, k - 1), (b, k + 1)):
            if 0 <= neighbour < len(states) and states[neighbour] == 1:
                ends.setdefault(end, edge_s)
    return LineMap(old_ch, new_ch, runs, ends)


def _remapped_ground(record: dict, old_ch, new_ch, lmap: LineMap | None = None) -> dict:
    """A remembered ground line (``{"s", "z"}``) on the new line: its points that lie on
    what is kept remapped as the pieces' are (those landing strictly inside the new line);
    each new end takes the old line's value at the old distance where the old line reaches
    it (``line_map``; else where the end lies on the old line), so a shorter line is cut,
    not squeezed; in order, to the centimetre, one point per distance."""
    lmap = lmap or line_map(old_ch, new_ch)
    old_s = np.asarray(record["s"], dtype=float)
    old_z = np.asarray(record["z"], dtype=float)
    length = float(new_ch.length)
    s = np.round(remap(old_ch, new_ch, old_s), 2)
    inside = (s > 0.0) & (s < length) & np.array([lmap.run_of(v) is None for v in old_s])
    back = remap(new_ch, old_ch, np.array([0.0, length]))
    at = [lmap.ends.get(0.0, float(back[0])), lmap.ends.get(length, float(back[1]))]
    ends = np.interp(at, old_s, old_z)
    s = np.r_[0.0, s[inside], round(length, 2)]
    z = np.r_[ends[0], old_z[inside], ends[1]]
    order = np.argsort(s, kind="stable")
    s, z = s[order], np.round(z[order], 2)
    keep = np.r_[True, np.diff(s) > 0]
    return {"s": [float(v) for v in s[keep]], "z": [float(v) for v in z[keep]]}


def _collapsed(kind: str, before, after, cut: bool) -> bool:
    """Whether a piece (part) ``before`` on the old line comes out as ``after`` on the new
    one with nothing to show: a line shorter than ``COLLAPSED`` along the line that was not
    (or any cut part that short), a polygon of about no area."""
    if kind == "point":
        return False
    if kind == "polygon":
        return abs(_ring_area(after)) < 1e-4
    span_after = max(s for s, _z in after) - min(s for s, _z in after)
    span_before = max(s for s, _z in before) - min(s for s, _z in before)
    return span_after < COLLAPSED and (cut or span_before >= COLLAPSED)


def _ring_area(ring) -> float:
    return 0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:]))


def _lands_from_off(lmap: "LineMap", s_old: float, s_new: float) -> bool:
    """Whether old chainage ``s_old`` lands on an end of the new line (``s_new``) from a
    place off it there (more than 1 cm from that end): the move moves it."""
    length = float(lmap.new_ch.length)
    if min(abs(s_new), abs(s_new - length)) > 1e-6:
        return False
    old_xy = np.asarray(lmap.old_ch.to_xy(np.clip([s_old], 0.0, lmap.old_ch.length)))
    end_xy = np.asarray(lmap.new_ch.to_xy(np.array([s_new])))
    return float(np.hypot(*(old_xy - end_xy).ravel()[:2])) > 0.01


def clip_polygon(ring, lo: float, hi: float) -> list:
    """A section polygon (a closed ring of (s, z)) clipped to chainage lo..hi: its parts,
    each a closed counter-clockwise ring; none of zero area."""
    pts = [(float(a), float(b)) for a, b in ring]
    ss, zz = [p[0] for p in pts], [p[1] for p in pts]
    a = max(lo, min(ss) - 1.0)
    b = min(hi, max(ss) + 1.0)
    if b <= a:
        return []
    z0, z1 = min(zz) - 1.0, max(zz) + 1.0

    def poly(coords):
        r = ogr.Geometry(ogr.wkbLinearRing)
        for x, y in coords:
            r.AddPoint_2D(x, y)
        g = ogr.Geometry(ogr.wkbPolygon)
        g.AddGeometry(r)
        return g
    with _exceptions():
        shape = poly(pts + ([pts[0]] if pts[0] != pts[-1] else []))
        if not shape.IsValid():
            shape = shape.Buffer(0)
        cut = shape.Intersection(poly([(a, z0), (b, z0), (b, z1), (a, z1), (a, z0)]))
        if cut is None or cut.IsEmpty():
            return []
        single = ogr.GT_Flatten(cut.GetGeometryType()) == ogr.wkbPolygon
        geoms = [cut] if single else [cut.GetGeometryRef(k)
                                      for k in range(cut.GetGeometryCount())]
        out = []
        for g in geoms:
            if ogr.GT_Flatten(g.GetGeometryType()) != ogr.wkbPolygon or g.GetArea() < 1e-6:
                continue
            r = g.GetGeometryRef(0)
            coords = [(r.GetX(i), r.GetY(i)) for i in range(r.GetPointCount())]
            area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(coords, coords[1:]))
            out.append(coords if area > 0 else coords[::-1])
        return out


class ProjectStore(InterpStoreMixin, FieldNotesMixin, HiddenBoreholesMixin):
    def __init__(self, path: Path, crs_authid: str):
        self.path = Path(path)
        self.crs_authid = crs_authid

    # -- lifecycle ---------------------------------------------------------------------------
    @classmethod
    def create(cls, path: Path, crs_authid: str) -> "ProjectStore":
        path = Path(path)
        srs = _srs(crs_authid)  # validate before touching the disk
        if path.exists():
            raise FileExistsError(str(path))
        with _exceptions():
            ds = ogr.GetDriverByName("GPKG").CreateDataSource(str(path))
            try:
                _make_layer(ds, "profiles", [("id", _STR), ("name", _STR), ("metadata", _STR)],
                            ogr.wkbLineString, srs)
                _make_layer(ds, "stations", _STATION_FIELDS, ogr.wkbPoint25D, srs)
                _make_layer(ds, "station_sets", _STATION_SET_FIELDS)
                _make_layer(ds, "datasets", _DATASET_FIELDS)
                meta = _make_layer(ds, "wb_meta", [("key", _STR), ("value", _STR)])
                for k, v in (("schema_version", str(SCHEMA_VERSION)), ("crs_authid", crs_authid)):
                    f = ogr.Feature(meta.GetLayerDefn())
                    f["key"], f["value"] = k, v
                    meta.CreateFeature(f)
            finally:
                meta = ds = None
        _add_indexes(path)
        note_written(path)
        return cls(path, crs_authid)

    @classmethod
    def open(cls, path: Path) -> "ProjectStore":
        path = Path(path)
        bad = ValueError(f"not a Groundwork project: {path}")
        if not path.is_file():
            raise bad
        try:
            with _exceptions():
                ds = ogr.Open(str(path), 0)
                try:
                    lyr = ds.GetLayerByName("wb_meta") if ds is not None else None
                    if lyr is None:
                        raise bad
                    meta = {f["key"]: f["value"] for f in lyr}
                finally:
                    ds = lyr = None
        except RuntimeError:
            raise bad from None
        version = meta.get("schema_version")
        if version is None or "crs_authid" not in meta:
            raise bad
        if version == "1":
            _migrate_1_to_2(path)
            version = "2"
        if version == "2":
            _migrate_2_to_3(path)
            version = "3"
        if version == "3":
            _migrate_3_to_4(path)
            version = "4"
        if version == str(SCHEMA_VERSION):
            _add_indexes(path)                  # a file made before they were: added once
        note_written(path)                     # migrated, or another file at this path
        if version != str(SCHEMA_VERSION):
            raise ValueError(f"unsupported schema_version {version} in {path} "
                             f"(this plugin reads version {SCHEMA_VERSION})")
        return cls(path, meta["crs_authid"])

    def layer_uri(self, name: str) -> str:
        return f"{self.path}|layername={name}"

    # -- plumbing ----------------------------------------------------------------------------
    def _pass(self):
        """This thread's state of ``reading`` (made on first use)."""
        local = self.__dict__.get("_reads")
        if local is None:
            local = self.__dict__.setdefault("_reads", threading.local())
        return local

    @contextmanager
    def reading(self):
        """Reads inside share one open file (in this thread): a pass that asks the store many
        small questions (the 3D layers, a section's assembly, a redraw) opens it once instead
        of each time, and asks each of the questions drawing a section repeats (a profile,
        its station sets, its datasets, …) once (``_kept``). A write through the store in
        between closes the file and forgets the answers, so the next read sees what was
        written. Nested passes are one pass. When the outermost pass ends the file is closed
        and nothing is kept: a pass must be one uninterrupted piece of work (no dialog, no
        return to the event loop), so that nothing else can change the file meanwhile."""
        local = self._pass()
        local.depth = getattr(local, "depth", 0) + 1
        if local.depth == 1:
            local.memo = {}
            local.mark = None
            local.serial = getattr(local, "serial", 0) + 1
        try:
            yield self
        finally:
            local.depth -= 1
            if not local.depth:
                local.ds = None
                local.memo = {}
                local.mark = None

    def pass_mark(self):
        """Which ``reading`` pass of this thread goes on (None outside one): something
        worked out from the files on disk inside a pass holds until the pass ends."""
        local = self._pass()
        if not getattr(local, "depth", 0):
            return None
        return (threading.get_ident(), local.serial)

    def change_mark(self):
        """Something that differs whenever the file was written since (here, or by another
        program while no pass goes on); None when the file cannot be looked at. Inside a pass
        the file is looked at once."""
        fkey = _file_key(self.path)
        with _SHARED_LOCK:
            writes = _WRITES.get(fkey, 0)
        local = self._pass()
        inside = getattr(local, "depth", 0)
        if inside:
            kept = getattr(local, "mark", None)
            if kept is not None and kept[0] == writes:
                return kept
        state = _file_state(self.path)
        mark = None if state is None else (writes, state)
        if inside:
            local.mark = mark
        return mark

    def _kept(self, key: tuple, read, copied: bool = True):
        """``read()``'s answer. Inside a ``reading`` pass it is asked for once per ``key``
        and kept until the pass ends or something is written; across passes it is kept while
        the file is provably unchanged (``_shared``). Every caller gets a copy of its own (it
        may change it, as it may what the store reads afresh); not ``copied``: the answer
        itself, for answers nothing can change (tuples of text and read-only arrays)."""
        own = copy.deepcopy if copied else (lambda answer: answer)
        local = self._pass()
        if not getattr(local, "depth", 0):
            return own(self._shared(key, read))
        memo = local.memo
        if key not in memo:
            memo[key] = self._shared(key, read)
        return own(memo[key])

    def _shared(self, key: tuple, read):
        """``read()``'s answer kept across passes for this file (never changed: callers get
        copies). The file's state is taken before reading, so an answer is never filed under
        a state older than the data it was read from."""
        fkey = _file_key(self.path)
        with _SHARED_LOCK:
            writes = _WRITES.get(fkey, 0)
        state = _file_state(self.path)
        if state is None:
            return read()
        sig = (writes, state)
        with _SHARED_LOCK:
            kept = _SHARED.get(fkey)
            if kept is not None and kept[0] == sig and key in kept[1]:
                return kept[1][key]
        answer = read()
        with _SHARED_LOCK:
            if _WRITES.get(fkey, 0) == writes:  # nothing written here meanwhile
                kept = _SHARED.get(fkey)
                if kept is None or kept[0] != sig or len(kept[1]) >= _SHARED_MAX:
                    kept = _SHARED[fkey] = [sig, {}]
                kept[1][key] = answer
        return answer

    @contextmanager
    def _ds(self, write: bool = False):
        if not write:
            with self._open() as ds:
                yield ds
            return
        note_written(self.path)                 # before (a read meanwhile is not kept) ...
        try:
            with self._open(write=True) as ds:
                yield ds
        finally:
            note_written(self.path)             # ... and after the file is closed

    @contextmanager
    def _open(self, write: bool = False):
        local = self._pass()
        if getattr(local, "depth", 0):
            if write:
                local.ds = None                 # what is written must be read afresh
                local.memo = {}
            elif getattr(local, "ds", None) is not None:
                yield local.ds
                return
        with _exceptions():
            ds = ogr.Open(str(self.path), 1 if write else 0)
            if not write and getattr(local, "depth", 0):
                local.ds = ds                   # kept for the rest of the pass
                yield ds
                return
            try:
                yield ds
            finally:
                ds = None
                if write and getattr(local, "depth", 0):
                    local.memo = {}             # nor what was read while it was written

    @contextmanager
    def _tx(self):
        with self._ds(write=True) as ds:
            ds.StartTransaction()
            try:
                yield ds
            except BaseException:
                ds.RollbackTransaction()
                raise
            else:
                ds.CommitTransaction()

    @staticmethod
    def _delete_where(lyr, where: str) -> None:
        lyr.SetAttributeFilter(where)
        fids = [f.GetFID() for f in lyr]
        lyr.SetAttributeFilter(None)
        for fid in fids:
            lyr.DeleteFeature(fid)

    @staticmethod
    def _select(lyr, where: str | None = None) -> list:
        lyr.SetAttributeFilter(where)
        try:
            return [f for f in lyr]
        finally:
            lyr.SetAttributeFilter(None)

    # -- profiles ----------------------------------------------------------------------------
    def save_profile(self, p: Profile) -> None:
        with self._tx() as ds:
            self._write_profile(ds, p)

    def _write_profile(self, ds, p: Profile) -> None:
        """``p``'s row, inside the caller's transaction."""
        line = ogr.Geometry(ogr.wkbLineString)
        for x, y in np.asarray(p.xy, dtype=float):
            line.AddPoint_2D(float(x), float(y))
        lyr = ds.GetLayerByName("profiles")
        self._delete_where(lyr, f"id = {_q(p.id)}")
        f = ogr.Feature(lyr.GetLayerDefn())
        f["id"], f["name"], f["metadata"] = p.id, p.name, _dumps(p.metadata)
        f.SetGeometry(line)
        lyr.CreateFeature(f)

    def _profile_from(self, f) -> Profile:
        g = f.GetGeometryRef()
        xy = np.array([(g.GetX(i), g.GetY(i)) for i in range(g.GetPointCount())], dtype=float)
        return Profile(_text(f, "id"), _text(f, "name"), xy.reshape(-1, 2), self.crs_authid,
                       json.loads(_text(f, "metadata") or "{}"))

    def profiles(self) -> list[Profile]:
        return self._kept(("profiles",), self._read_profiles)

    def _read_profiles(self) -> list[Profile]:
        with self._ds() as ds:
            out = [self._profile_from(f) for f in ds.GetLayerByName("profiles")]
        return sorted(out, key=lambda p: (p.name, p.id))

    def profile_lines(self) -> list[ProfileLine]:
        """(id, name, xy) of every profile in ``profiles``' order, the line read-only: for
        who only looks at the lines (the ties of one profile with every other), without
        copying every profile on each question."""
        return list(self._kept(("profile_lines",), lambda: [
            ProfileLine(p.id, p.name, _frozen(p.xy)) for p in self._read_profiles()],
            copied=False))

    def profile(self, profile_id: str) -> Profile:
        return self._kept(("profile", profile_id), lambda: self._read_profile(profile_id))

    def _read_profile(self, profile_id: str) -> Profile:
        with self._ds() as ds:
            rows = self._select(ds.GetLayerByName("profiles"), f"id = {_q(profile_id)}")
            if not rows:
                raise KeyError(profile_id)
            return self._profile_from(rows[0])

    # -- station sets ------------------------------------------------------------------------
    def save_station_set(self, s: StationSet) -> None:
        with self._tx() as ds:
            self._write_station_set(ds, s)

    def _write_station_set(self, ds, s: StationSet) -> None:
        """``s`` and its stations, inside the caller's transaction."""
        xyz = np.asarray(s.xyz, dtype=float)
        sets, pts = ds.GetLayerByName("station_sets"), ds.GetLayerByName("stations")
        self._delete_where(sets, f"id = {_q(s.id)}")
        self._delete_where(pts, f"set_id = {_q(s.id)}")
        f = ogr.Feature(sets.GetLayerDefn())
        f["id"], f["profile_id"], f["name"], f["method"] = s.id, s.profile_id, s.name, s.method
        f["metre0"], f["warnings"] = float(s.metre0), _dumps(list(s.warnings))
        sets.CreateFeature(f)
        for i in range(len(xyz)):
            f = ogr.Feature(pts.GetLayerDefn())
            f["set_id"], f["profile_id"], f["set_name"], f["method"] = (
                s.id, s.profile_id, s.name, s.method)
            f["number"], f["seq"] = int(s.numbers[i]), i
            for key, arr in (("chainage", s.chainage), ("offset", s.offset),
                             ("inline", s.inline)):
                v = float(arr[i])
                if not math.isnan(v):  # SQLite stores NaN as NULL; read back as NaN
                    f[key] = v
            if s.names[i]:              # "" stays NULL
                f["name"] = s.names[i]
            g = ogr.Geometry(ogr.wkbPoint25D)
            g.AddPoint(float(xyz[i, 0]), float(xyz[i, 1]), float(xyz[i, 2]))
            f.SetGeometry(g)
            pts.CreateFeature(f)

    def station_sets(self, profile_id: str) -> list[StationSet]:
        return self._kept(("station_sets", profile_id),
                          lambda: self._read_station_sets(profile_id))

    def _read_station_sets(self, profile_id: str) -> list[StationSet]:
        out = []
        with self._ds() as ds:
            pts = ds.GetLayerByName("stations")
            rows = self._select(ds.GetLayerByName("station_sets"),
                                f"profile_id = {_q(profile_id)}")
            for r in sorted(rows, key=lambda r: (_text(r, "name"), _text(r, "id"))):
                sid = _text(r, "id")
                feats = sorted(self._select(pts, f"set_id = {_q(sid)}"),
                               key=lambda f: f.GetFieldAsInteger64("seq"))
                xyz = np.empty((len(feats), 3))
                for i, f in enumerate(feats):
                    g = f.GetGeometryRef()
                    xyz[i] = g.GetX(), g.GetY(), g.GetZ()
                out.append(StationSet(
                    sid, _text(r, "profile_id"), _text(r, "name"), _text(r, "method"),
                    np.array([f.GetFieldAsInteger64("number") for f in feats], dtype=int), xyz,
                    np.array([_real(f, "chainage") for f in feats], dtype=float),
                    np.array([_real(f, "offset") for f in feats], dtype=float),
                    _real(r, "metre0", 0.0), json.loads(_text(r, "warnings") or "[]"),
                    np.array([_real(f, "inline") for f in feats], dtype=float),
                    [_text(f, "name") for f in feats]))
        return out

    # -- datasets ----------------------------------------------------------------------------
    def save_dataset(self, d: Dataset) -> None:
        with self._tx() as ds:
            self._write_dataset(ds, d)

    def save_import(self, profile: Profile | None, station_set: StationSet | None,
                    dataset: Dataset | None) -> None:
        """Save what one import made in one transaction: the profile (new, or with new
        metadata), the station set and the dataset, each when given. On failure nothing is
        written."""
        with self._tx() as ds:
            if profile is not None:
                self._write_profile(ds, profile)
            if station_set is not None:
                self._write_station_set(ds, station_set)
            if dataset is not None:
                self._write_dataset(ds, dataset)

    def save_imports(self, imports, progress=None) -> None:
        """``save_import`` for several (profile, station set, dataset) at once, in one
        transaction: all are written or none. ``progress(k)`` is told after the k-th."""
        with self._tx() as ds:
            for k, (profile, station_set, dataset) in enumerate(imports, 1):
                if profile is not None:
                    self._write_profile(ds, profile)
                if station_set is not None:
                    self._write_station_set(ds, station_set)
                if dataset is not None:
                    self._write_dataset(ds, dataset)
                if progress is not None:
                    progress(k)

    def _write_dataset(self, ds, d: Dataset) -> None:
        """``d``'s row, inside the caller's transaction."""
        lyr = ds.GetLayerByName("datasets")
        old = self._select(lyr, f"id = {_q(d.id)}")
        if old:
            seq = old[0].GetFieldAsInteger64("seq")
        else:                                   # a NULL seq counts as 0, as it reads
            res = ds.ExecuteSQL('SELECT MAX(COALESCE("seq", 0)) FROM "datasets"')
            try:
                top = res.GetNextFeature() if res is not None else None
                seq = 1 + (top.GetFieldAsInteger64(0) if top is not None
                           and not top.IsFieldNull(0) else 0)
            finally:
                if res is not None:
                    ds.ReleaseResultSet(res)
        self._delete_where(lyr, f"id = {_q(d.id)}")
        f = ogr.Feature(lyr.GetLayerDefn())
        for key in ("id", "profile_id", "station_set_id", "kind", "source_path", "source_sha1",
                    "reader", "quantity", "unit", "name"):
            f[key] = getattr(d, key)
        f["source_mtime"] = float(d.source_mtime)
        f["version"] = int(d.version)
        f["reader_options"], f["provenance"] = _dumps(d.reader_options), _dumps(d.provenance)
        if d.parent_id is not None:
            f["parent_id"] = d.parent_id
        f["seq"] = seq
        lyr.CreateFeature(f)

    def remember_facts(self, facts: dict[str, dict]) -> int:
        """Keep facts learnt about datasets with them: ``facts`` is dataset id -> {key:
        value}, added to that dataset's provenance where the key is not there yet (what is
        there is never changed, nor anything else of the dataset). One transaction; returns
        how many datasets got something new."""
        if not facts:
            return 0
        done = 0
        with self._tx() as ds:
            lyr = ds.GetLayerByName("datasets")
            for dataset_id, new in facts.items():
                for f in self._select(lyr, f"id = {_q(dataset_id)}"):
                    try:
                        kept = json.loads(_text(f, "provenance") or "{}")
                    except ValueError:
                        continue
                    add = {k: v for k, v in new.items() if k not in kept}
                    if not isinstance(kept, dict) or not add:
                        continue
                    f["provenance"] = _dumps({**kept, **add})
                    lyr.SetFeature(f)
                    done += 1
        return done

    def set_options(self, changes: dict[str, dict]) -> int:
        """Set reader options of many datasets at once: ``changes`` is dataset id -> {key:
        value}, a value of None taking the key away. Only these keys change, nothing else of
        a dataset; a dataset that is not there is skipped. One transaction (all or nothing);
        returns how many datasets changed."""
        return self._set_keys("datasets", "reader_options", changes)

    def set_profile_metadata(self, changes: dict[str, dict]) -> int:
        """The same for the metadata of many profiles: profile id -> {key: value}, None
        taking the key away. Lines, names and every other key stay."""
        return self._set_keys("profiles", "metadata", changes)

    def _set_keys(self, table: str, column: str, changes: dict[str, dict]) -> int:
        if not changes:
            return 0
        done = 0
        with self._tx() as ds:
            lyr = ds.GetLayerByName(table)
            for f in self._select(lyr):         # one pass over the table, not one per row
                new = changes.get(_text(f, "id"))
                if new is None:
                    continue
                kept = json.loads(_text(f, column) or "{}")
                after = {k: v for k, v in kept.items() if k not in new}
                after.update({k: v for k, v in new.items() if v is not None})
                if after != kept:
                    f[column] = _dumps(after)
                    lyr.SetFeature(f)
                    done += 1
        return done

    def datasets(self, profile_id: str | None = None) -> list[Dataset]:
        """The datasets of ``profile_id`` in their order; without it those of every profile
        (read at once)."""
        if profile_id is None:                  # asked by who wants them all at once: not kept
            return self._read_datasets(None)
        return self._kept(("datasets", profile_id), lambda: self._read_datasets(profile_id))

    def _read_datasets(self, profile_id: str | None) -> list[Dataset]:
        with self._ds() as ds:
            rows = self._select(ds.GetLayerByName("datasets"),
                                None if profile_id is None else f"profile_id = {_q(profile_id)}")
            rows.sort(key=lambda f: f.GetFieldAsInteger64("seq"))
            return [Dataset(
                _text(f, "id"), _text(f, "profile_id"), _text(f, "station_set_id"),
                _text(f, "kind"), _text(f, "source_path"), _real(f, "source_mtime", 0.0),
                _text(f, "source_sha1"), _text(f, "reader"),
                json.loads(_text(f, "reader_options") or "{}"),
                json.loads(_text(f, "provenance") or "{}"),
                f.GetFieldAsInteger("version"),
                None if f.IsFieldNull("parent_id") else f.GetFieldAsString("parent_id"),
                _text(f, "quantity"), _text(f, "unit"), _text(f, "name")) for f in rows]

    def checked_name(self, profile_id: str, name: str) -> str:
        """``name`` trimmed; ValueError when empty or another profile has it."""
        name = (name or "").strip()
        if not name:
            raise ValueError("A profile name cannot be empty.")
        if any(p.id != profile_id and p.name.casefold() == name.casefold()
               for p in self.profiles()):
            raise ValueError(f"Another profile is already called “{name}”.")
        return name

    def rename_profile(self, profile_id: str, name: str) -> None:
        """Give a profile a new name (its id, and everything linked to it, stay)."""
        name = self.checked_name(profile_id, name)
        p = self.profile(profile_id)
        self.save_profile(Profile(p.id, name, p.xy, p.crs_authid, p.metadata))

    def move_profile_line(self, profile_id: str, xy: np.ndarray,
                          station_set: StationSet | None = None,
                          metadata: dict | None = None,
                          name: str | None = None, local_line=None) -> dict[str, int]:
        """Replace the profile's line by ``xy`` and carry everything that sits on it along,
        in one transaction (a failure changes nothing): field notes, the current
        interpretation version's piece vertices, the ground line they hang on
        (``interp_ground``) and the reference height are remapped with ``chainage.remap``
        (what lies past the old ends goes along 1:1); every station set is projected onto
        the new line again.
        ``station_set`` (made on the new line) is saved with them, ``metadata`` replaces
        the profile's and ``name`` renames it (checked before anything is written). A
        dataset's ``placement.zero`` (a chainage) is remapped too. Frozen versions are not
        touched.
        Whatever the move would put onto an end of the new line from beyond it
        (``line_map``: a shorter, turned or bent line) is not squeezed there: the current
        version's pieces are cut where they leave the new line, a piece of which nothing is
        left, or that the move would shrink to under 1 cm (a line) or no area (a polygon),
        is deleted (its feature with its last piece); the list of pieces drawn without
        heights follows (``line_cut_plan``). A reference height that lands on an end from
        off it goes to that end, its height set so that the local surface keeps its shift
        (``local_line(profile, sets, datasets)`` gives the surface without heights before
        its shift; it is required then). A field note keeps its real place
        (``LineMap.carry``): beyond the new line it keeps its distance past the end and is
        simply not shown.
        Returns the counts ``stations`` (re-projected), ``pieces``, ``notes`` and, when a
        piece was deleted or cut, ``removed`` and ``cut``."""
        from .interp_store import now
        old = self.profile(profile_id)
        name = old.name if name is None else self.checked_name(profile_id, name)
        new = Profile(old.id, name, np.asarray(xy, dtype=float), old.crs_authid,
                      dict(old.metadata if metadata is None else metadata))
        old_ch, new_ch = old.chainage, new.chainage
        lmap = line_map(old_ch, new_ch)
        ground = new.metadata.get(INTERP_GROUND)
        if isinstance(ground, dict) and ground.get("s"):
            # the ground the current interpretation hangs on goes with its pieces
            new.metadata[INTERP_GROUND] = _remapped_ground(ground, old_ch, new_ch, lmap)
        counts = {"stations": 0, "pieces": 0, "notes": 0}
        plan = self.line_cut_plan(old, lmap)
        if plan:
            listed = list(new.metadata.get(LOCAL_PIECE_IDS) or [])
            for piece_id, (status, parts) in plan.items():
                if status == "gone" and piece_id in listed:
                    listed.remove(piece_id)
                elif status == "cut" and piece_id in listed:
                    listed += [part_id for part_id, _v in parts[1:]]
            if listed:
                new.metadata[LOCAL_PIECE_IDS] = listed
            else:
                new.metadata.pop(LOCAL_PIECE_IDS, None)
        sets = [s for s in self.station_sets(profile_id)
                if station_set is None or s.id != station_set.id]
        notes = self.field_notes(profile_id)
        datasets = self.datasets(profile_id)    # read before the write transaction opens
        version = self.current_version().id if self.has_interpretation() else None
        old_sets, old_datasets = copy.deepcopy(sets), copy.deepcopy(datasets)
        for st in sets:
            st.chainage, st.offset = new_ch.project(np.asarray(st.xyz, float)[:, :2])
            if len(st.numbers):
                st.metre0 = float(st.chainage[np.argmin(st.numbers)])
            st.warnings = [f"station {n}: {o:.1f} m off line"
                           for n, o in zip(st.numbers, st.offset) if abs(o) > 5.0]
        moved_datasets = []
        for d in datasets:
            zero = (d.reader_options.get("placement") or {}).get("zero")
            if zero is not None:
                placement = d.reader_options["placement"]
                placement["zero"] = float(remap(old_ch, new_ch, zero))
                if isinstance(placement.get("pins"), list):    # a file fitted to the line
                    placement["pins"] = [[p[0], float(remap(old_ch, new_ch, p[1]))]
                                         for p in placement["pins"]]
                moved_datasets.append(d)
        ref = new.metadata.get("reference_height")
        if ref:
            s_ref = lmap.land(float(ref["s"]))
            z_ref = float(ref["z"])
            if _lands_from_off(lmap, float(ref["s"]), s_ref):
                # moved onto an end: at the height that keeps the shift
                if local_line is None:
                    raise ValueError("the reference height moves to the end of the new "
                                     "line: the surface without heights is needed to keep "
                                     "the interpretation where it is")
                before = local_line(old, old_sets + ([station_set] if station_set else []),
                                    old_datasets)
                shift = z_ref - float(np.interp(float(ref["s"]), *before))
                after = local_line(new, sets + ([station_set] if station_set else []),
                                   datasets)
                z_ref = shift + float(np.interp(s_ref, *after))
            new.metadata["reference_height"] = {"s": s_ref, "z": z_ref}
        for note in notes:                      # each keeps its real place
            note.s_from = lmap.carry(note.s_from)
            if note.s_to is not None:
                note.s_to = lmap.carry(note.s_to)
            if not all(np.isfinite(v) for v in (note.s_from, note.s_to) if v is not None):
                raise ValueError(f"field note {note.id} would get no place on the new line")
        with self._tx() as ds:
            self._write_profile(ds, new)
            for st in sets:
                self._write_station_set(ds, st)
                counts["stations"] += len(st.numbers)
            for note in notes:                  # each keeps its real place
                self._write_note(ds.GetLayerByName("field_notes"), note)
                counts["notes"] += 1
            if version is not None:
                lyr = ds.GetLayerByName("interp_pieces")
                pieces = [self._piece_from(f) for f in self._select(
                    lyr, f"version_id = {_q(version)} AND profile_id = {_q(profile_id)}")]
                for piece in pieces:
                    status, parts = plan.get(piece.id, ("kept", None))
                    if status == "gone":
                        self._delete_where(lyr, f"id = {_q(piece.id)}")
                        counts["removed"] = counts.get("removed", 0) + 1
                        continue
                    if status == "kept":
                        parts = [(piece.id, [(float(remap(old_ch, new_ch, s)), float(z))
                                             for s, z in piece.vertices])]
                    else:
                        counts["cut"] = counts.get("cut", 0) + 1
                    for part_id, vertices in parts:     # on the new line already
                        part = replace(piece, id=part_id, vertices=vertices)
                        if status == "cut":             # changed as an edit changes it
                            part.modified = now()
                        self._write_piece(lyr, part)
                    counts["pieces"] += 1
                fl = ds.GetLayerByName("interp_features")
                for fid in {p.feature_id for p in pieces
                            if plan.get(p.id, ("kept",))[0] == "gone"}:
                    if not self._select(lyr, f"feature_id = {_q(fid)}"):
                        self._delete_where(fl, f"id = {_q(fid)}")
            for d in moved_datasets:
                self._write_dataset(ds, d)
            if station_set is not None:
                self._write_station_set(ds, station_set)
        return counts

    def line_cut_plan(self, old: Profile, lmap: "LineMap") -> dict:
        """Piece id -> ("cut", [(id, vertices on the new line), ...]) or ("gone", []) for the
        current version's pieces on ``old`` that the move cannot carry whole
        (``line_map``): a piece is cut to the old line's runs that stay on the new line
        (``core.interp_cut``; a polygon by ``clip_polygon``) and its parts are mapped; a
        part the move would shrink to under 1 cm along the line (or no area) is dropped, so
        a bent or folded old line never leaves a collapsed piece either; nothing left:
        "gone". The first part keeps the piece's id. Pieces carried whole are not listed.
        The confirmation's counts and the move come from this one plan."""
        from ..core.interp_cut import cut_piece
        from ..core.interpretation import new_id
        if not self.has_interpretation():
            return {}
        length = float(lmap.new_ch.length)
        kept = lmap.kept()
        plan = {}
        for piece in self.pieces(self.current_version().id, old.id):
            status, parts = (cut_piece(piece.kind, piece.vertices, kept, clip_polygon)
                             if lmap.cuts else ("kept", [list(piece.vertices)]))
            placed = []
            for part in parts:
                moved = [(float(remap(lmap.old_ch, lmap.new_ch, s)), float(z))
                         for s, z in part]
                if status == "cut":             # its cut ends exactly on the new line
                    moved = [(min(max(s, 0.0), length), z) for s, z in moved]
                if _collapsed(piece.kind, part, moved, status == "cut"):
                    continue
                placed.append(moved)
            if status == "kept" and len(placed) == 1:
                continue                        # carried whole, as always
            if not placed:
                plan[piece.id] = ("gone", [])
            else:
                plan[piece.id] = ("cut", [(piece.id if i == 0 else new_id(), v)
                                          for i, v in enumerate(placed)])
        return plan

    def line_cut_counts(self, profile_id: str, xy: np.ndarray) -> dict[str, int]:
        """What a line ``xy`` would do to what does not lie along it, for the confirmation
        before the move (the same plan the move carries out): pieces of the current version
        deleted (``removed``) and cut (``cut``); field notes shown on the profile now that
        will lie wholly beyond the new line, kept there and not shown (``notes_beyond``)."""
        old = self.profile(profile_id)
        new = Profile(old.id, old.name, np.asarray(xy, dtype=float), old.crs_authid, {})
        lmap = line_map(old.chainage, new.chainage)
        statuses = [status for status, _parts in self.line_cut_plan(old, lmap).values()]
        beyond = 0
        if self.has_field_notes():
            from ..core.field_notes import on_profile
            length_old, length_new = float(old.chainage.length), float(new.chainage.length)
            for note in self.field_notes(profile_id):
                if not note.shown or not on_profile([note], length_old):
                    continue                    # not shown on the profile now either
                moved = replace(note, s_from=lmap.carry(note.s_from),
                                s_to=None if note.s_to is None else lmap.carry(note.s_to))
                if not on_profile([moved], length_new):
                    beyond += 1                 # kept, not shown after the move
        return {"removed": statuses.count("gone"), "cut": statuses.count("cut"),
                "notes_beyond": beyond}

    def profile_contents(self, profile_id: str) -> dict[str, int]:
        """What deleting the profile removes from the workbench: stations, dataset links,
        interpretation pieces (current version) and field notes."""
        pieces = (len(self.pieces(self.current_version().id, profile_id))
                  if self.has_interpretation() else 0)
        notes = len(self.field_notes(profile_id)) if self.has_field_notes() else 0
        stations = sum(len(s.numbers) for s in self.station_sets(profile_id))
        return {"stations": stations, "datasets": len(self.datasets(profile_id)),
                "pieces": pieces, "notes": notes}

    def delete_profile(self, profile_id: str) -> dict[str, int]:
        """Remove a profile and what belongs to it from the workbench; returns the counts
        (``profile_contents``). Data files are never touched, and frozen interpretation
        versions keep their pieces (the record of what was delivered)."""
        counts = self.profile_contents(profile_id)
        if counts["pieces"]:
            for piece in self.pieces(self.current_version().id, profile_id):
                self.delete_piece(piece.id)
        for note in self.field_notes(profile_id) if counts["notes"] else []:
            self.delete_field_note(note.id)
        with self._tx() as ds:
            where = f"profile_id = {_q(profile_id)}"
            for table in ("stations", "station_sets", "datasets"):
                self._delete_where(ds.GetLayerByName(table), where)
            self._delete_where(ds.GetLayerByName("profiles"), f"id = {_q(profile_id)}")
            grounds = ds.GetLayerByName("interp_grounds")
            if grounds is not None:             # what the frozen pieces hung on there
                self._delete_where(grounds, where)
            self._drop_hidden(ds, profile_id)
        return counts

    def delete_dataset(self, dataset_id: str) -> None:
        with self._tx() as ds:
            self._delete_where(ds.GetLayerByName("datasets"), f"id = {_q(dataset_id)}")
