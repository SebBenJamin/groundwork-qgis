"""Soundings (``core.soundings``) written into a GeoPackage as two tables, as Context Layers'
sounding entries read them: points (one row per sounding, with its id, name, the name in the
file, method, height and DOI) and layers (one row per layer: id, top and bottom in metres
below the sounding's top, resistivity in ohm.m; the open last layer has no bottom). Each
import makes new tables (``soundings`` + ``soundings_layers``, ``soundings_2`` +
``soundings_2_layers``, …) or adds to two such tables; nothing else is changed."""
from __future__ import annotations

import math
from pathlib import Path

from osgeo import gdal, ogr, osr

from ..core.soundings import unique_ids

TABLE = "soundings"
_POINT_FIELDS = (("id", ogr.OFTString), ("name", ogr.OFTString), ("method", ogr.OFTString),
                 ("line", ogr.OFTString), ("elevation", ogr.OFTReal), ("doi", ogr.OFTReal),
                 ("doi_conservative", ogr.OFTReal), ("residual", ogr.OFTReal),
                 ("source", ogr.OFTString))
#: the name exactly as the file gave it, for the user (a label in QGIS); read by nothing.
#: A table written before it existed gets it when soundings are added to it.
_NAME_IN_FILE = ("name_in_file", ogr.OFTString)
_LAYER_FIELDS = (("id", ogr.OFTString), ("top", ogr.OFTReal), ("bottom", ogr.OFTReal),
                 ("resistivity", ogr.OFTReal))

#: the tables' field names, by the ``SoundingSetting`` attribute that names them
FIELDS = {"id_field": "id", "name_field": "name", "elevation_field": "elevation",
          "doi_field": "doi", "residual_field": "residual", "log_id_field": "id",
          "top_field": "top", "bottom_field": "bottom", "value_field": "resistivity"}


def _number(value) -> float | None:
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _free_names(ds) -> tuple[str, str]:
    names = {ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount())}
    name, n = TABLE, 2
    while name in names or f"{name}_layers" in names:
        name, n = f"{TABLE}_{n}", n + 1
    return name, f"{name}_layers"


def _fits(lyr, wanted, geometry: bool) -> bool:
    """``lyr`` exists, has ``wanted`` fields of those types, and a point geometry or none
    (other fields, such as ``name_in_file`` or one the user added, do not matter)."""
    if lyr is None:
        return False
    defn = lyr.GetLayerDefn()
    have = {defn.GetFieldDefn(i).GetName(): defn.GetFieldDefn(i).GetType()
            for i in range(defn.GetFieldCount())}
    if any(have.get(name) != kind for name, kind in wanted):
        return False
    gtype = ogr.GT_Flatten(lyr.GetGeomType())
    return gtype == ogr.wkbPoint if geometry else gtype == ogr.wkbNone


def _ids_in(lyr) -> list[str]:
    lyr.ResetReading()
    ids = [f.GetField("id") or "" for f in lyr]
    lyr.ResetReading()
    return ids


def _existing_ids(p_lyr, l_lyr) -> list[str]:
    """The point table's ids, then the layer table's ids without a point (a point deleted in
    QGIS leaves its layers behind): a new sounding must not take over such layers."""
    ids = _ids_in(p_lyr)
    seen = set(ids)
    for uid in _ids_in(l_lyr):
        if uid not in seen:
            seen.add(uid)
            ids.append(uid)
    return ids


def _srs(crs_authid: str):
    if not crs_authid:
        return None
    srs = osr.SpatialReference()
    try:
        known = srs.SetFromUserInput(crs_authid) == 0
    except RuntimeError:        # GDAL raises instead when something switched its exceptions on
        known = False
    if not known:
        raise ValueError(f"unknown coordinate reference system {crs_authid}")
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def _index(defn, name: str) -> int:
    i = defn.GetFieldIndex(name)
    if i < 0:
        raise OSError(f"the table has no field {name}")
    return i


def _write_points(lyr, soundings, ids, xy, elevations, method, progress=None):
    """The point rows. Fields are set by their index, looked up once (by name it was a walk
    over the fields for every value)."""
    defn = lyr.GetLayerDefn()
    texts = [_index(defn, n) for n in ("id", "name", "method", "line", "source",
                                       "name_in_file")]
    reals = [_index(defn, n) for n in ("elevation", "doi", "doi_conservative", "residual")]
    for k, (s, uid, (x, y), elevation) in enumerate(zip(soundings, ids, xy, elevations)):
        f = ogr.Feature(defn)
        for i, value in zip(texts, (uid, s.name, method, s.line, s.source,
                                    getattr(s, "name_in_file", ""))):
            value = value or ""
            if type(value) is str:
                f.SetFieldString(i, value)
            else:                               # as OGR converts it by name
                f[i] = value
        for i, value in zip(reals, (elevation, s.doi, s.doi_conservative, s.residual)):
            value = _number(value)
            if value is not None:
                f.SetField(i, value)
        point = ogr.Geometry(ogr.wkbPoint)
        point.AddPoint_2D(float(x), float(y))
        f.SetGeometry(point)
        if lyr.CreateFeature(f) != 0:
            raise OSError(f"cannot write the sounding {uid}")
        if progress is not None and k % 200 == 0:
            progress(k)


def _write_layers(lyr, soundings, ids, progress=None):
    defn = lyr.GetLayerDefn()
    i_id, i_top, i_bottom, i_value = (_index(defn, n)
                                      for n in ("id", "top", "bottom", "resistivity"))
    for k, (s, uid) in enumerate(zip(soundings, ids)):
        for top, bottom, value in zip(s.tops, s.bottoms, s.values):
            f = ogr.Feature(defn)
            if type(uid) is str:
                f.SetFieldString(i_id, uid)
            else:
                f[i_id] = uid
            f.SetField(i_top, float(top))
            if _number(bottom) is not None:
                f.SetField(i_bottom, float(bottom))
            f.SetField(i_value, float(value))
            if lyr.CreateFeature(f) != 0:
                raise OSError(f"cannot write the layers of the sounding {uid}")
        if progress is not None and k % 200 == 0:
            progress(k)


def write_soundings(gpkg: Path, soundings: list, xy: list[tuple[float, float]],
                    elevations: list[float | None], method: str, crs_authid: str,
                    append_to: tuple[str, str] | None = None, progress=None
                    ) -> tuple[str, str, list[str]]:
    """Write ``soundings`` at ``xy`` (in ``crs_authid``) with their ``elevations`` into
    ``gpkg`` (created when missing): as new tables, or added to the point and layer tables
    ``append_to``. Ids are the names made unique across the table's rows and the new ones.
    One transaction: when anything fails, nothing is written. ``progress(fraction)`` is told
    how far the writing is; when it raises (the user stops), nothing is written either. The
    point table, the layer table and the ids written."""
    if not len(soundings) == len(xy) == len(elevations):
        raise ValueError("one position and one height are needed per sounding")
    gpkg = Path(gpkg)
    srs = _srs(crs_authid)
    created = not gpkg.exists()
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(str(gpkg)) if created else \
        ogr.Open(str(gpkg), 1)
    if ds is None:
        raise OSError(f"cannot write {gpkg}")
    try:
        return _write(ds, gpkg, soundings, xy, elevations, method, crs_authid, srs, append_to,
                      progress)
    except BaseException:
        # closing after a rolled-back CreateLayer makes GDAL try to add triggers to a table
        # that is no longer there: harmless, but it must not reach the log as an error
        gdal.PushErrorHandler("CPLQuietErrorHandler")
        try:
            # nor as an exception from closing (the import's own error is the one raised)
            with gdal.ExceptionMgr(useExceptions=False), ogr.ExceptionMgr(useExceptions=False):
                ds = None
        finally:
            gdal.PopErrorHandler()
        if created:                                     # leave no empty file behind
            gpkg.unlink(missing_ok=True)
        raise
    finally:
        ds = None
        from .gpkg_store import note_written            # what the store kept is read afresh
        note_written(gpkg)


def _write(ds, gpkg, soundings, xy, elevations, method, crs_authid, srs, append_to,
           progress=None):
    p_lyr = l_lyr = None
    try:
        if append_to is not None:
            points, layers = append_to
            p_lyr, l_lyr = ds.GetLayerByName(points), ds.GetLayerByName(layers)
            if not (_fits(p_lyr, _POINT_FIELDS, True) and _fits(l_lyr, _LAYER_FIELDS, False)):
                raise ValueError(f"{points} / {layers} is not a soundings table of this project")
            have = p_lyr.GetSpatialRef()
            if srs is not None and have is not None and not have.IsSame(srs):
                raise ValueError(f"{points} is in another coordinate reference system "
                                 f"than {crs_authid}")
            existing = _existing_ids(p_lyr, l_lyr)
        else:
            points, layers = _free_names(ds)
            existing = []
        ids = unique_ids(existing + [s.name for s in soundings])[len(existing):]
        if ds.StartTransaction() != 0:
            raise OSError(f"cannot write {gpkg}")
        try:
            if append_to is None:
                p_lyr = ds.CreateLayer(points, srs, ogr.wkbPoint)
                l_lyr = ds.CreateLayer(layers, None, ogr.wkbNone)
                if p_lyr is None or l_lyr is None:
                    raise OSError(f"cannot write {gpkg}")
                for lyr, wanted in ((p_lyr, _POINT_FIELDS + (_NAME_IN_FILE,)),
                                    (l_lyr, _LAYER_FIELDS)):
                    for name, kind in wanted:
                        if lyr.CreateField(ogr.FieldDefn(name, kind)) != 0:
                            raise OSError(f"cannot write {gpkg}")
            elif p_lyr.GetLayerDefn().GetFieldIndex(_NAME_IN_FILE[0]) < 0:
                if p_lyr.CreateField(ogr.FieldDefn(*_NAME_IN_FILE)) != 0:   # an older table
                    raise OSError(f"cannot write {gpkg}")
            n = max(1, len(soundings))
            told = None if progress is None else (
                lambda k, share, start: progress(start + share * k / n))
            _write_points(p_lyr, soundings, ids, xy, elevations, method,
                          None if told is None else lambda k: told(k, 0.2, 0.0))
            _write_layers(l_lyr, soundings, ids,
                          None if told is None else lambda k: told(k, 0.8, 0.2))
        except BaseException:
            ds.RollbackTransaction()
            raise
        if ds.CommitTransaction() != 0:
            raise OSError(f"cannot write {gpkg}")
        return points, layers, ids
    finally:
        # a raised exception keeps this frame alive: let go of the file so it can be removed
        p_lyr = l_lyr = ds = None
