"""GeoPackage project store. QGIS-free: uses only ``osgeo.ogr`` / ``osgeo.osr``.

One GeoPackage holds a whole workbench project: spatial layers ``profiles`` and ``stations``
(which QGIS can display via :meth:`ProjectStore.layer_uri`) and attribute tables
``station_sets``, ``datasets`` and ``wb_meta``.  Every operation opens the file, does its work
and closes it again, so no file lock outlives a call.  GDAL exceptions are enabled only inside
``gdal.ExceptionMgr`` blocks, never process-wide.
"""
from __future__ import annotations

import json
import math
import os
import threading
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr

from ..core.chainage import remap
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
                            ds.ExecuteSQL(f'UPDATE "{table}" SET "name" = "letter" '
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


def line_cut(old_ch, new_ch) -> tuple[float, float]:
    """The stretch of the old line's chainage the new line still covers: where its ends lie
    on the old line, sorted; an end that does not cut into the old line (the same end, or an
    extension) is unbounded, so what was drawn past it goes along as before."""
    ends = np.sort(remap(new_ch, old_ch, np.array([0.0, float(new_ch.length)])))
    lo, hi = float(ends[0]), float(ends[1])
    tol = 0.005                                 # below the centimetre the plugin keeps
    return (lo if lo > tol else -math.inf,
            hi if hi < float(old_ch.length) - tol else math.inf)


def _remapped_ground(record: dict, old_ch, new_ch) -> dict:
    """A remembered ground line (``{"s", "z"}``) on the new line: its points remapped as
    the pieces' are, those that land strictly inside the new line kept; each new end takes
    the old line's value where that end lies on the old line (so a shorter line is cut, not
    squeezed); in order, to the centimetre, one point per distance."""
    old_s = np.asarray(record["s"], dtype=float)
    old_z = np.asarray(record["z"], dtype=float)
    length = float(new_ch.length)
    s = np.round(remap(old_ch, new_ch, old_s), 2)
    inside = (s > 0.0) & (s < length)
    ends = np.interp(remap(new_ch, old_ch, np.array([0.0, length])), old_s, old_z)
    s = np.r_[0.0, s[inside], round(length, 2)]
    z = np.r_[ends[0], old_z[inside], ends[1]]
    order = np.argsort(s, kind="stable")
    s, z = s[order], np.round(z[order], 2)
    keep = np.r_[True, np.diff(s) > 0]
    return {"s": [float(v) for v in s[keep]], "z": [float(v) for v in z[keep]]}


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
        small questions (the 3D layers, a section's assembly) opens it once instead of each
        time, which is slow on a USB stick. A write in between closes it, so the next read
        sees what was written. Nested passes are one pass."""
        local = self._pass()
        local.depth = getattr(local, "depth", 0) + 1
        try:
            yield self
        finally:
            local.depth -= 1
            if not local.depth:
                local.ds = None

    @contextmanager
    def _ds(self, write: bool = False):
        local = self._pass()
        if getattr(local, "depth", 0):
            if write:
                local.ds = None                 # what is written must be read afresh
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
        with self._ds() as ds:
            out = [self._profile_from(f) for f in ds.GetLayerByName("profiles")]
        return sorted(out, key=lambda p: (p.name, p.id))

    def profile(self, profile_id: str) -> Profile:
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

    def _write_dataset(self, ds, d: Dataset) -> None:
        """``d``'s row, inside the caller's transaction."""
        lyr = ds.GetLayerByName("datasets")
        old = self._select(lyr, f"id = {_q(d.id)}")
        if old:
            seq = old[0].GetFieldAsInteger64("seq")
        else:
            seq = 1 + max((f.GetFieldAsInteger64("seq") for f in self._select(lyr)),
                          default=0)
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

    def datasets(self, profile_id: str) -> list[Dataset]:
        with self._ds() as ds:
            rows = self._select(ds.GetLayerByName("datasets"), f"profile_id = {_q(profile_id)}")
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
                          name: str | None = None) -> dict[str, int]:
        """Replace the profile's line by ``xy`` and carry everything that sits on it along,
        in one transaction (a failure changes nothing): field notes, the current
        interpretation version's piece vertices, the ground line they hang on
        (``interp_ground``) and the reference height are remapped with ``chainage.remap``
        (what lies past the old ends goes along 1:1); every station set is projected onto
        the new line again.
        ``station_set`` (made on the new line) is saved with them, ``metadata`` replaces
        the profile's and ``name`` renames it (checked before anything is written). A
        dataset's ``placement.zero`` (a chainage) is remapped too. Frozen versions are not touched.
        Where the new line is shorter, the current version's pieces are cut at its new ends
        (``line_cut``): a piece wholly beyond is deleted (its feature with its last piece),
        one reaching over is cut there; the list of pieces drawn without heights follows.
        Returns the counts ``stations`` (re-projected), ``pieces``, ``notes`` and, when a
        piece was deleted or cut, ``removed`` and ``cut``."""
        old = self.profile(profile_id)
        name = old.name if name is None else self.checked_name(profile_id, name)
        new = Profile(old.id, name, np.asarray(xy, dtype=float), old.crs_authid,
                      dict(old.metadata if metadata is None else metadata))
        old_ch, new_ch = old.chainage, new.chainage
        ref = new.metadata.get("reference_height")
        if ref:
            new.metadata["reference_height"] = {
                "s": float(remap(old_ch, new_ch, ref["s"])), "z": ref["z"]}
        ground = new.metadata.get("interp_ground")
        if isinstance(ground, dict) and ground.get("s"):
            # the ground the current interpretation hangs on goes with its pieces
            new.metadata["interp_ground"] = _remapped_ground(ground, old_ch, new_ch)
        counts = {"stations": 0, "pieces": 0, "notes": 0}
        plan = self._line_cut_plan(old, new)
        if plan:
            listed = list(new.metadata.get("local_piece_ids") or [])
            for piece_id, (status, parts) in plan.items():
                if status == "gone" and piece_id in listed:
                    listed.remove(piece_id)
                elif status == "cut" and piece_id in listed:
                    listed += [new_id for new_id, _v in parts[1:]]
            if listed:
                new.metadata["local_piece_ids"] = listed
            else:
                new.metadata.pop("local_piece_ids", None)
        sets = [s for s in self.station_sets(profile_id)
                if station_set is None or s.id != station_set.id]
        notes = self.field_notes(profile_id)
        datasets = self.datasets(profile_id)    # read before the write transaction opens
        version = self.current_version().id if self.has_interpretation() else None
        with self._tx() as ds:
            self._write_profile(ds, new)
            for s in sets:
                s.chainage, s.offset = new_ch.project(np.asarray(s.xyz, float)[:, :2])
                if len(s.numbers):
                    s.metre0 = float(s.chainage[np.argmin(s.numbers)])
                s.warnings = [f"station {n}: {o:.1f} m off line"
                              for n, o in zip(s.numbers, s.offset) if abs(o) > 5.0]
                self._write_station_set(ds, s)
                counts["stations"] += len(s.numbers)
            for note in notes:
                note.s_from = float(remap(old_ch, new_ch, note.s_from))
                if note.s_to is not None:
                    note.s_to = float(remap(old_ch, new_ch, note.s_to))
                self._write_note(ds.GetLayerByName("field_notes"), note)
                counts["notes"] += 1
            if version is not None:
                lyr = ds.GetLayerByName("interp_pieces")
                pieces = [self._piece_from(f) for f in self._select(
                    lyr, f"version_id = {_q(version)} AND profile_id = {_q(profile_id)}")]
                for piece in pieces:
                    status, parts = plan.get(piece.id, ("kept", [(piece.id, piece.vertices)]))
                    if status == "gone":
                        self._delete_where(lyr, f"id = {_q(piece.id)}")
                        counts["removed"] = counts.get("removed", 0) + 1
                        continue
                    if status == "cut":
                        counts["cut"] = counts.get("cut", 0) + 1
                    for part_id, vertices in parts:
                        part = replace(piece, id=part_id, vertices=[
                            (float(remap(old_ch, new_ch, s)), float(z)) for s, z in vertices])
                        self._write_piece(lyr, part)
                    counts["pieces"] += 1
                fl = ds.GetLayerByName("interp_features")
                for fid in {p.feature_id for p in pieces
                            if plan.get(p.id, ("kept",))[0] == "gone"}:
                    if not self._select(lyr, f"feature_id = {_q(fid)}"):
                        self._delete_where(fl, f"id = {_q(fid)}")
            for d in datasets:
                zero = (d.reader_options.get("placement") or {}).get("zero")
                if zero is not None:
                    placement = d.reader_options["placement"]
                    placement["zero"] = float(remap(old_ch, new_ch, zero))
                    if isinstance(placement.get("pins"), list):    # a file fitted to the line
                        placement["pins"] = [[p[0], float(remap(old_ch, new_ch, p[1]))]
                                             for p in placement["pins"]]
                    self._write_dataset(ds, d)
            if station_set is not None:
                self._write_station_set(ds, station_set)
        return counts

    def _line_cut_plan(self, old: Profile, new: Profile) -> dict:
        """Piece id -> ("cut", [(id, vertices), ...]) or ("gone", []) for the current
        version's pieces on ``old`` that a line ``new`` shorter at an end does not reach
        (the first part keeps the piece's id); pieces it leaves whole are not listed."""
        from ..core.interp_cut import cut_piece
        from ..core.interpretation import new_id
        if not self.has_interpretation():
            return {}
        lo, hi = line_cut(old.chainage, new.chainage)
        if lo == -math.inf and hi == math.inf:
            return {}
        plan = {}
        for piece in self.pieces(self.current_version().id, old.id):
            status, parts = cut_piece(piece.kind, piece.vertices, lo, hi)
            if status != "kept":
                plan[piece.id] = (status, [(piece.id if i == 0 else new_id(), v)
                                           for i, v in enumerate(parts)])
        return plan

    def line_cut_counts(self, profile_id: str, xy: np.ndarray) -> dict[str, int]:
        """How many of the current version's pieces on the profile a line ``xy`` would
        delete (wholly beyond a new end: ``removed``) and cut (reaching over one: ``cut``),
        for the confirmation before the move."""
        old = self.profile(profile_id)
        new = Profile(old.id, old.name, np.asarray(xy, dtype=float), old.crs_authid, {})
        plan = self._line_cut_plan(old, new)
        statuses = [status for status, _parts in plan.values()]
        return {"removed": statuses.count("gone"), "cut": statuses.count("cut")}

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
