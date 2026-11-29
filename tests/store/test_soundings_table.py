"""Soundings written into the Groundwork GeoPackage: a point table (one row per sounding) and
a layer table (one row per layer, the open last layer without a bottom)."""
import numpy as np
import pytest


def _sounding(name, tops, values, **kw):
    from groundwork_geophysics.core.soundings import Sounding
    return Sounding(name, np.array(tops, dtype=float), np.array(values, dtype=float), **kw)


def _three():
    return [_sounding("A", [0.0], [50.0], doi=30.0, doi_conservative=25.0, residual=1.2,
                      line="L1", source="a.xyz"),
            _sounding("A", [0.0, 2.0, 7.5], [100.0, 20.0, 300.0], source="a.xyz"),
            _sounding("B", [0.0, 4.0], [10.0, 80.0])]


def _rows(gpkg, table):
    from osgeo import ogr
    ds = ogr.Open(str(gpkg))
    lyr = ds.GetLayerByName(table)
    assert lyr is not None, table
    defn = lyr.GetLayerDefn()
    names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
    rows = []
    for f in lyr:
        row = {n: f.GetField(n) for n in names}
        g = f.GetGeometryRef()
        row["xy"] = (g.GetX(), g.GetY()) if g is not None else None
        rows.append(row)
    srs = lyr.GetSpatialRef()
    return names, rows, srs


def _tables(gpkg):
    from osgeo import ogr
    ds = ogr.Open(str(gpkg))
    return {ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount())}


def test_three_soundings_make_a_point_and_a_layer_table(qgis_app, tmp_path):
    from groundwork_geophysics.store.soundings_table import write_soundings
    gpkg = tmp_path / "p.gpkg"
    xy = [(500000.0, 5600000.0), (500010.0, 5600000.5), (500020.0, 5600001.0)]
    points, layers, ids = write_soundings(gpkg, _three(), xy, [101.5, None, 99.0], "tem",
                                          "EPSG:25832")
    assert (points, layers) == ("soundings", "soundings_layers")
    assert ids == ["A", "A (2)", "B"]
    names, rows, srs = _rows(gpkg, points)
    assert names == ["id", "name", "method", "line", "elevation", "doi", "doi_conservative",
                     "residual", "source", "name_in_file"]
    assert [r["id"] for r in rows] == ids and [r["name"] for r in rows] == ["A", "A", "B"]
    assert [r["xy"] for r in rows] == xy
    assert srs.GetAuthorityCode(None) == "25832"
    assert [r["elevation"] for r in rows] == [101.5, None, 99.0]
    assert rows[0]["doi"] == 30.0 and rows[0]["doi_conservative"] == 25.0
    assert rows[0]["residual"] == 1.2 and rows[1]["doi"] is None
    assert {r["method"] for r in rows} == {"tem"} and rows[0]["line"] == "L1"
    assert rows[0]["source"] == "a.xyz"
    lnames, lrows, _srs = _rows(gpkg, layers)
    assert lnames == ["id", "top", "bottom", "resistivity"]
    assert len(lrows) == 1 + 3 + 2
    first = [r for r in lrows if r["id"] == "A"]
    assert [(r["top"], r["bottom"], r["resistivity"]) for r in first] == [(0.0, None, 50.0)]
    second = [(r["top"], r["bottom"]) for r in lrows if r["id"] == "A (2)"]
    assert second == [(0.0, 2.0), (2.0, 7.5), (7.5, None)]


def test_a_second_import_makes_new_tables(qgis_app, tmp_path):
    from groundwork_geophysics.store.soundings_table import write_soundings
    gpkg = tmp_path / "p.gpkg"
    one = [_sounding("X", [0.0], [5.0])]
    write_soundings(gpkg, one, [(1.0, 2.0)], [None], "ves", "EPSG:25832")
    got = write_soundings(gpkg, one, [(1.0, 2.0)], [None], "ves", "EPSG:25832")
    assert got[:2] == ("soundings_2", "soundings_2_layers")


def test_append_adds_rows_and_keeps_ids_unique(qgis_app, tmp_path):
    from groundwork_geophysics.store.soundings_table import write_soundings
    gpkg = tmp_path / "p.gpkg"
    xy = [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)]
    points, layers, _ids = write_soundings(gpkg, _three(), xy, [None] * 3, "tem", "EPSG:25832")
    more = [_sounding("A", [0.0, 1.0], [1.0, 2.0]), _sounding("C", [0.0], [3.0]),
            _sounding("", [0.0], [4.0])]
    got = write_soundings(gpkg, more, [(3.0, 0.0), (4.0, 0.0), (5.0, 0.0)], [None] * 3,
                          "tem", "EPSG:25832", append_to=(points, layers))
    assert got == (points, layers, ["A (3)", "C", "Sounding 1"])
    _names, rows, _srs = _rows(gpkg, points)
    assert [r["id"] for r in rows] == ["A", "A (2)", "B", "A (3)", "C", "Sounding 1"]
    assert _rows(gpkg, layers)[1][-4:] == [
        {"id": "A (3)", "top": 0.0, "bottom": 1.0, "resistivity": 1.0, "xy": None},
        {"id": "A (3)", "top": 1.0, "bottom": None, "resistivity": 2.0, "xy": None},
        {"id": "C", "top": 0.0, "bottom": None, "resistivity": 3.0, "xy": None},
        {"id": "Sounding 1", "top": 0.0, "bottom": None, "resistivity": 4.0, "xy": None}]
    assert _tables(gpkg) == {points, layers}


def test_append_to_a_table_that_is_not_soundings_is_refused(qgis_app, tmp_path):
    from groundwork_geophysics.core.las_log import LasCurve, LasLog
    from groundwork_geophysics.store.las_table import write_las_table
    from groundwork_geophysics.store.soundings_table import write_soundings
    gpkg = tmp_path / "p.gpkg"
    log = LasLog(depth=np.array([1.0]), curves=[LasCurve("GR", "API", "", np.array([5.0]))])
    las, _curves = write_las_table(gpkg, [("W", log, 0.0)])
    points, layers, _ids = write_soundings(gpkg, [_sounding("A", [0.0], [1.0])], [(0.0, 0.0)],
                                           [None], "tem", "EPSG:25832")
    for target in ((las, layers), (points, las), (points, "missing")):
        with pytest.raises(ValueError, match="is not a soundings table of this project"):
            write_soundings(gpkg, [_sounding("B", [0.0], [1.0])], [(0.0, 0.0)], [None], "tem",
                            "EPSG:25832", append_to=target)
    assert [r["id"] for r in _rows(gpkg, points)[1]] == ["A"]


def test_a_failing_write_leaves_no_table(qgis_app, tmp_path, monkeypatch):
    from groundwork_geophysics.store import soundings_table
    gpkg = tmp_path / "p.gpkg"
    soundings_table.write_soundings(gpkg, [_sounding("A", [0.0], [1.0])], [(0.0, 0.0)], [None],
                                    "tem", "EPSG:25832")

    def broken(*_args):
        raise RuntimeError("disk full")
    monkeypatch.setattr(soundings_table, "_write_layers", broken)
    with pytest.raises(RuntimeError, match="disk full"):
        soundings_table.write_soundings(gpkg, _three(), [(0.0, 0.0)] * 3, [None] * 3, "tem",
                                        "EPSG:25832")
    assert _tables(gpkg) == {"soundings", "soundings_layers"}
    with pytest.raises(RuntimeError, match="disk full"):
        soundings_table.write_soundings(gpkg, _three(), [(0.0, 0.0)] * 3, [None] * 3, "tem",
                                        "EPSG:25832", append_to=("soundings", "soundings_layers"))
    assert [r["id"] for r in _rows(gpkg, "soundings")[1]] == ["A"]


def test_fields_name_the_columns_for_the_settings():
    from groundwork_geophysics.store.soundings_table import FIELDS
    assert FIELDS == {"id_field": "id", "name_field": "name", "elevation_field": "elevation",
                      "doi_field": "doi", "residual_field": "residual", "log_id_field": "id",
                      "top_field": "top", "bottom_field": "bottom",
                      "value_field": "resistivity"}


def test_an_append_never_takes_over_the_layers_of_a_deleted_point(qgis_app, tmp_path):
    from osgeo import ogr

    from groundwork_geophysics.store.soundings_table import write_soundings
    gpkg = tmp_path / "p.gpkg"
    points, layers, _ids = write_soundings(gpkg, [_sounding("A", [0.0, 3.0], [9.0, 8.0])],
                                           [(0.0, 0.0)], [None], "tem", "EPSG:25832")
    ds = ogr.Open(str(gpkg), 1)
    ds.ExecuteSQL(f"DELETE FROM {points} WHERE id = 'A'")       # the point deleted in QGIS
    ds = None
    got = write_soundings(gpkg, [_sounding("A", [0.0], [5.0])], [(1.0, 0.0)], [None], "tem",
                          "EPSG:25832", append_to=(points, layers))
    assert got[2] == ["A (2)"]
    mine = [(r["top"], r["resistivity"]) for r in _rows(gpkg, layers)[1] if r["id"] == "A (2)"]
    assert mine == [(0.0, 5.0)]


def test_a_failing_first_write_leaves_no_file(qgis_app, tmp_path, monkeypatch):
    from groundwork_geophysics.store import soundings_table
    gpkg = tmp_path / "new.gpkg"

    def broken(*_args):
        raise RuntimeError("disk full")
    monkeypatch.setattr(soundings_table, "_write_layers", broken)
    with pytest.raises(RuntimeError, match="disk full"):
        soundings_table.write_soundings(gpkg, _three(), [(0.0, 0.0)] * 3, [None] * 3, "tem",
                                        "EPSG:25832")
    with pytest.raises(ValueError, match="unknown coordinate reference system"):
        soundings_table.write_soundings(gpkg, _three(), [(0.0, 0.0)] * 3, [None] * 3, "tem",
                                        "NOT:A-CRS")
    assert not gpkg.exists()


def test_the_name_in_the_file_is_kept_beside_the_shown_name(qgis_app, tmp_path):
    from groundwork_geophysics.store.soundings_table import write_soundings
    gpkg = tmp_path / "p.gpkg"
    soundings = [_sounding("VES 3", [0.0], [5.0], name_in_file="1"),
                 _sounding("VES 4", [0.0], [6.0])]
    points, _layers, _ids = write_soundings(gpkg, soundings, [(0.0, 0.0), (1.0, 0.0)],
                                            [None, None], "ves", "EPSG:25832")
    _names, rows, _srs = _rows(gpkg, points)
    assert [(r["name"], r["name_in_file"]) for r in rows] == [("VES 3", "1"), ("VES 4", "")]


def test_adding_to_a_table_written_before_the_name_in_file_adds_the_column(qgis_app,
                                                                         tmp_path):
    from osgeo import ogr

    from groundwork_geophysics.store.soundings_table import write_soundings
    gpkg = tmp_path / "p.gpkg"
    points, layers, _ids = write_soundings(gpkg, _three(), [(0.0, 0.0), (1.0, 0.0),
                                                           (2.0, 0.0)], [None] * 3, "tem",
                                           "EPSG:25832")
    ds = ogr.Open(str(gpkg), 1)                        # as an older version wrote it
    ds.ExecuteSQL(f'ALTER TABLE "{points}" DROP COLUMN name_in_file')
    ds = None
    assert "name_in_file" not in _rows(gpkg, points)[0]
    write_soundings(gpkg, [_sounding("C", [0.0], [3.0], name_in_file="c-1")], [(3.0, 0.0)],
                    [None], "tem", "EPSG:25832", append_to=(points, layers))
    _names, rows, _srs = _rows(gpkg, points)
    assert [r["name_in_file"] for r in rows] == [None, None, None, "c-1"]
