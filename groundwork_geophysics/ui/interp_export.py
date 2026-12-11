"""Export interpretation features' 3D pieces to a GeoPackage or a DXF file (OGR).

The geometry comes from the section-space truth (``to_3d`` over the profile's chainage, or
for a piece drawn on a channel of an array radar over where that channel ran), so any version
can be exported, frozen ones included.
"""
from __future__ import annotations

import os

from osgeo import ogr, osr

from ..core.interpretation import channel_of, place_of
from ..store.interp_store import _geom3d

GPKG_LAYERS = {"line": ("lines_3d", ogr.wkbLineString25D),
               "polygon": ("polygons_3d", ogr.wkbPolygon25D),
               "point": ("points_3d", ogr.wkbPoint25D)}
#: ``channel``: the channel of an array radar the piece was drawn on ("Channel 4,
#: LA040034"), empty for a piece without one
FIELDS = ("feature_id", "name", "type", "confidence", "note", "profile_id", "version",
          "channel")


def _rows(store, version_id: str, feature_ids, held_back=frozenset(), places=None):
    feats = {f.id: f for f in store.features(version_id)}
    chainages = {p.id: p.chainage for p in store.profiles()}
    for p in store.pieces(version_id):
        if feature_ids is not None and p.feature_id not in feature_ids:
            continue
        if p.profile_id in held_back:
            continue
        if p.profile_id not in chainages:
            continue
        yield p, feats.get(p.feature_id), _geom3d(p, place_of(p, chainages, places))


def _values(p, feat, version_name: str, places=None) -> dict:
    return {"feature_id": p.feature_id,
            "name": feat.name if feat else "", "type": feat.type if feat else "",
            "confidence": feat.confidence if feat else "", "note": feat.note if feat else "",
            "profile_id": p.profile_id, "version": version_name,
            "channel": channel_of(p, places)}


_TRANSLIT = {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss",
             "·": "-"}


def dxf_layer_name(feat) -> str:
    """``entity_label`` in DXF-safe text: DXF files are ANSI (no "·") and layer names may
    not contain <>/\\":;?*|=`."""
    if feat is None:
        return "unnamed"
    text = " - ".join(x for x in (feat.name, feat.type) if x) or "unnamed"
    text = "".join("_" if c in '<>/\\":;?*|=`' else c for c in text)
    for a, b in _TRANSLIT.items():
        text = text.replace(a, b)
    return text.encode("ascii", "replace").decode("ascii").replace("?", "_")


def _ring_as_line(geom):
    """A polygon's outer ring as a closed 3D polyline: the DXF writer keeps its z."""
    ring = geom.GetGeometryRef(0)
    line = ogr.Geometry(ogr.wkbLineString25D)
    for x, y, z in ring.GetPoints():
        line.AddPoint(x, y, z)
    return line


def held_back_lines(store, version_id: str, feature_ids: set[str] | None,
                    held_back) -> list[str]:
    """``NO_HEIGHTS`` for each profile in ``held_back`` (profiles without heights) that has
    pieces among those asked for, in profile order, each with how many of its pieces are
    left out with it."""
    from ..section.data import NO_HEIGHTS
    with_pieces: dict[str, int] = {}
    for p in store.pieces(version_id):
        if p.profile_id in held_back and (feature_ids is None or p.feature_id in feature_ids):
            with_pieces[p.profile_id] = with_pieces.get(p.profile_id, 0) + 1
    return [NO_HEIGHTS.format(name=p.name or p.id) + " " + left_out_pieces(with_pieces[p.id])
            for p in store.profiles() if p.id in with_pieces]


def left_out_pieces(n: int) -> str:
    """How many pieces a profile without heights holds back, as a sentence."""
    return (f"{n} interpretation piece{'' if n == 1 else 's'} on it "
            f"{'is' if n == 1 else 'are'} left out.")


def export_pieces(store, version_id: str, feature_ids: set[str] | None, path: str,
                  held_back=frozenset(), places=None) -> int:
    """Write the pieces of ``feature_ids`` (all when None) of ``version_id`` to ``path``
    (.gpkg or .dxf, overwritten), leaving out those on the profiles in ``held_back`` (no
    heights yet); returns the number of pieces written. ``places`` (channel dataset id ->
    where it ran, ``SectionDataProvider.channel_places``) puts the pieces drawn on a channel
    of an array radar beside the line, where that channel ran."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".gpkg", ".dxf"):
        raise ValueError(f"export to .gpkg or .dxf, not {ext or 'no extension'}")
    if os.path.exists(path) and os.path.samefile(path, store.path):
        raise ValueError("that is the project's Groundwork GeoPackage; choose another file")
    version = next((v for v in store.versions() if v.id == version_id), None)
    version_name = version.name if version is not None else ""
    rows = list(_rows(store, version_id, feature_ids, held_back, places))
    driver = ogr.GetDriverByName("GPKG" if ext == ".gpkg" else "DXF")
    if os.path.exists(path):
        driver.DeleteDataSource(path)
    ds = driver.CreateDataSource(path)
    if ds is None:
        raise OSError(f"cannot create {path}")
    srs = osr.SpatialReference()
    srs.SetFromUserInput(store.crs_authid)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    try:
        if ext == ".dxf":
            lyr = ds.CreateLayer("entities", srs, ogr.wkbUnknown)
            for p, feat, geom in rows:
                f = ogr.Feature(lyr.GetLayerDefn())
                f.SetField("Layer", dxf_layer_name(feat))
                f.SetGeometry(_ring_as_line(geom) if p.kind == "polygon" else geom)
                lyr.CreateFeature(f)
        else:
            layers = {}
            for p, feat, geom in rows:
                name, gtype = GPKG_LAYERS[p.kind]
                if name not in layers:
                    lyr = ds.CreateLayer(name, srs, gtype)
                    for n in FIELDS:
                        lyr.CreateField(ogr.FieldDefn(n, ogr.OFTString))
                    layers[name] = lyr
                lyr = layers[name]
                f = ogr.Feature(lyr.GetLayerDefn())
                for n, value in _values(p, feat, version_name, places).items():
                    f[n] = value
                if p.kind == "polygon" and geom.GetGeometryType() != ogr.wkbPolygon25D:
                    geom = ogr.ForceTo(geom, ogr.wkbPolygon25D)
                f.SetGeometry(geom)
                lyr.CreateFeature(f)
    finally:
        ds = None
    return len(rows)
