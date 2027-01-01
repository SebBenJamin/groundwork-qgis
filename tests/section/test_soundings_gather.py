"""Soundings near a profile are gathered with their layer tables, each entry by its own search
distance: one request per layer, the DEM in one pass, the result kept until a layer or the
settings change."""
import time

import numpy as np
import pytest

from conftest import sounding_layers
from test_context_layers import (AUTH, _add, _capture_log, _gatherer, _layer, _write_dem,
                                 project)  # noqa: F401


@pytest.fixture
def line_profile():
    from groundwork_geophysics.core.model import Profile
    return Profile("p1", "P1", np.array([[0.0, 0.0], [100.0, 0.0]]), AUTH)


def _setting(points, table, **kw):
    from groundwork_geophysics.core.context_settings import SoundingSetting
    from groundwork_geophysics.store.soundings_table import FIELDS
    kw.setdefault("method", "tem")
    kw.setdefault("log_layer_id", table.id())
    return SoundingSetting(points.id(), **{**FIELDS, **kw})


def _small_layers(project):
    """S1 40 m off the line with an elevation field, S2 0.5 m off without one (on the DEM),
    S3 60 m off; S1 and S2 with three layers each (tops 0, 2, 5 m)."""
    points = _layer(project, "Point", "Soundings", "id:string&field=name:string"
                    "&field=elevation:double&field=doi:double&field=residual:double")
    _add(points, "POINT(30 40)", ["a", "S1", 250.0, None, 1.5])
    _add(points, "POINT(60 0.5)", ["b", "S2", None, 9.0, None])
    _add(points, "POINT(50 60)", ["c", "S3", 240.0, None, None])
    table = _layer(project, "None", "Sounding layers",
                   "id:string&field=top:double&field=bottom:double&field=resistivity:double")
    for sid in ("a", "b", "c"):
        for top, bottom, value in ((2.0, 5.0, 30.0), (0.0, 2.0, 20.0), (5.0, None, 40.0)):
            _add(table, "", [sid, top, bottom, value])
    return points, table


def _dem(project, tmp_path):
    from qgis.core import QgsRasterLayer
    _write_dem(tmp_path / "dem.tif")
    dem = QgsRasterLayer(str(tmp_path / "dem.tif"), "DEM")
    assert dem.isValid()
    project.addMapLayer(dem)
    return dem


@pytest.fixture
def gatherer_with(project, tmp_path):
    """Factory: ``gatherer_with(**setting) -> (gatherer, points, table)`` on the small
    layers, the DEM, the project buffer 5 m and the entry's distance 50 m."""
    from groundwork_geophysics.core.context_settings import ContextSettings
    made, layers = [], []

    def factory(**kw):
        if not layers:
            layers.extend([*_small_layers(project), _dem(project, tmp_path)])
        points, table, dem = layers
        kw.setdefault("distance", 50.0)
        g = _gatherer(project, ContextSettings(buffer=5.0, dem_layer_id=dem.id(),
                                               dem_tolerance=1.0,
                                               soundings=[_setting(points, table, **kw)]))
        made.append(g)
        return g, points, table
    yield factory
    for g in made:
        g.close()


@pytest.fixture
def gatherer(gatherer_with):
    return gatherer_with()[0]


def _soundings(items):
    return [p for p in items.points if p.kind == "sounding"]


def test_soundings_within_their_own_distance_are_projected(gatherer, line_profile):
    # entry distance 50 m, project buffer 5 m: a sounding 40 m off the line is found
    items = gatherer.items_for(line_profile)
    pts = _soundings(items)
    assert [p.label for p in pts] == ["S1", "S2"] and pts[0].offset == pytest.approx(40.0)
    assert list(pts[0].tops) == [0, 2, 5] and pts[0].bottom == pytest.approx(6.25)
    assert list(pts[0].values) == [20, 30, 40]
    assert pts[0].curves[0].unit == "Ω·m" and len(pts[0].curves[0].depth) == 6
    assert pts[0].curves[0].name == "Resistivity"
    assert list(pts[0].curves[0].depth) == [0, 2, 2, 5, 5, 6.25]
    assert list(pts[0].curves[0].values) == [20, 20, 30, 30, 40, 40]
    assert pts[0].z_source == "field" and pts[1].z_source == "dem"
    assert pts[0].z_top == 250.0 and pts[1].z_top == pytest.approx(106.0)
    assert pts[0].z_dem is None and not pts[0].flagged      # 40 m off: beyond the DEM
    s1, s2 = pts
    assert (s1.s, s1.bid, s1.method, s1.residual, s1.doi) == (pytest.approx(30.0), "a", "tem",
                                                               1.5, None)
    assert s2.doi == 9.0 and s2.bottom == pytest.approx(9.0) and s2.total_depth == s2.bottom
    assert (s1.x, s1.y, s1.entry, s1.log) == (30.0, 40.0, 0, [])
    assert s1.layer_id and s1.layer_id == s2.layer_id
    assert items.sounding_views[0].distance == 50.0


def test_the_project_buffer_does_not_limit_soundings(gatherer_with, line_profile):
    g, _p, _t = gatherer_with(distance=1.0)
    assert [p.label for p in _soundings(g.items_for(line_profile))] == ["S2"]


def test_the_label_is_the_id_without_a_name(gatherer_with, line_profile):
    g, _p, _t = gatherer_with(name_field="")
    assert [p.label for p in _soundings(g.items_for(line_profile))] == ["a", "b"]


def test_draw_to_depth_and_doi(gatherer_with, line_profile):
    g, _p, _t = gatherer_with(draw_to="doi")
    s1, s2 = _soundings(g.items_for(line_profile))
    assert s1.bottom == pytest.approx(6.25)          # no DOI: Auto
    assert s2.bottom == s2.doi == pytest.approx(9.0)
    assert s2.curves[0].depth[-1] == pytest.approx(9.0)
    g, _p, _t = gatherer_with(draw_to="depth", draw_depth=12.0)
    s1, s2 = _soundings(g.items_for(line_profile))
    assert s1.bottom == s2.bottom == pytest.approx(12.0) == s2.total_depth
    g, _p, _t = gatherer_with(draw_to="depth", draw_depth=4.0)   # above the last top
    s1, s2 = _soundings(g.items_for(line_profile))
    assert (s1.bottom, s2.bottom) == (pytest.approx(6.25), pytest.approx(9.0))
    g, _p, _t = gatherer_with(draw_to="auto")
    assert [p.bottom for p in _soundings(g.items_for(line_profile))] == [6.25, 6.25]


def test_a_field_height_far_from_the_dem_is_flagged(project, tmp_path, line_profile):
    from groundwork_geophysics.core.context_settings import ContextSettings
    points, table = _small_layers(project)
    points.dataProvider().changeAttributeValues({2: {2: 150.0}})     # S2: 150 m, DEM 106 m
    dem = _dem(project, tmp_path)
    g = _gatherer(project, ContextSettings(dem_layer_id=dem.id(), dem_tolerance=1.0,
                                           soundings=[_setting(points, table, distance=50.0)]))
    try:
        s1, s2 = _soundings(g.items_for(line_profile))
    finally:
        g.close()
    assert s2.z_source == "field" and s2.z_top == 150.0 and s2.flagged
    assert s2.z_dem == pytest.approx(106.0)


def test_without_dem_or_field_the_top_is_left_to_the_surface(project, line_profile):
    from groundwork_geophysics.core.context_settings import ContextSettings
    points, table = _small_layers(project)
    g = _gatherer(project, ContextSettings(soundings=[_setting(points, table, distance=50.0)]))
    try:
        s1, s2 = _soundings(g.items_for(line_profile))
    finally:
        g.close()
    assert (s1.z_top, s1.z_source) == (250.0, "field")
    assert (s2.z_top, s2.z_source, s2.z_dem) == (None, "", None)


def _warnings(got):
    from qgis.core import Qgis
    return [m for m, tag, level in got if tag == "Groundwork"
            and level == Qgis.MessageLevel.Warning]


def test_a_missing_layer_table_warns_once_and_draws_the_rest(project, line_profile, qgis_app):
    from groundwork_geophysics.core.context_settings import ContextSettings
    points, table = _small_layers(project)
    _add(points, "POINT(70 1)", ["d", "S4", 200.0, None, None])      # no rows in the table
    _add(points, "POINT(80 1)", ["e", "S5", 200.0, None, None])      # a negative resistivity
    _add(table, "", ["e", 0.0, 1.0, 5.0])
    _add(table, "", ["e", 1.0, None, -3.0])
    other = _layer(project, "Point", "Other soundings", "id:string")
    _add(other, "POINT(20 1)", ["x"])
    gone = _setting(other, table, distance=50.0, log_layer_id="gone-table", name_field="",
                    elevation_field="", doi_field="", residual_field="")
    got, stop = _capture_log(qgis_app)
    g = _gatherer(project, ContextSettings(
        soundings=[gone, _setting(points, table, distance=50.0)]))
    try:
        items = g.items_for(line_profile)
        n_first = len(got)
        g.items_for(line_profile)
        from groundwork_geophysics.core.model import Profile
        g.items_for(Profile("p2", "P2", line_profile.xy + [0.0, 1.0], AUTH))   # nor here
    finally:
        stop()
        g.close()
    pts = _soundings(items)
    assert [(p.label, p.entry) for p in pts] == [("S1", 1), ("S2", 1)]
    warnings = _warnings(got)
    assert len(warnings) == 2 and n_first == len(got)
    [missing] = [w for w in warnings if "Other soundings" in w]
    assert "gone-table" in missing
    [skipped] = [w for w in warnings if "'Soundings'" in w]
    assert "2 of 4 soundings left out" in skipped
    assert "no layers in 'Sounding layers'" in skipped and "zero or negative" in skipped


def test_a_missing_field_warns_and_the_entry_is_left_out(project, line_profile, qgis_app):
    from groundwork_geophysics.core.context_settings import ContextSettings
    points, table = _small_layers(project)
    got, stop = _capture_log(qgis_app)
    g = _gatherer(project, ContextSettings(soundings=[
        _setting(points, table, distance=50.0, value_field="rho")]))
    try:
        items = g.items_for(line_profile)
    finally:
        stop()
        g.close()
    assert _soundings(items) == []
    [warning] = _warnings(got)
    assert "'rho'" in warning and "Sounding layers" in warning


def test_editing_a_layer_row_shows_after_the_next_gather(gatherer_with, line_profile):
    g, points, table = gatherer_with()
    first = _soundings(g.items_for(line_profile))
    assert [p.values[0] for p in first] == [20, 20]
    again = _soundings(g.items_for(line_profile))
    assert all(a is b for a, b in zip(first, again))         # from the cache
    [row] = [f.id() for f in table.getFeatures() if f["id"] == "b" and f["top"] == 0.0]
    table.startEditing()
    try:
        assert table.changeAttributeValue(row, table.fields().indexOf("resistivity"), 99.0)
        edited = _soundings(g.items_for(line_profile))
        assert [p.values[0] for p in edited] == [20, 99]
    finally:
        table.rollBack()
    assert [p.values[0] for p in _soundings(g.items_for(line_profile))] == [20, 20]
    points.startEditing()
    try:
        [fid] = [f.id() for f in points.getFeatures() if f["id"] == "a"]
        assert points.deleteFeature(fid)
        assert [p.label for p in _soundings(g.items_for(line_profile))] == ["S2"]
    finally:
        points.rollBack()


def test_changed_settings_gather_again(project, line_profile):
    from groundwork_geophysics.core.context_settings import ContextSettings
    from groundwork_geophysics.ui.context_dialog import write_settings
    points, table = _small_layers(project)
    setting = _setting(points, table, distance=50.0)
    g = _gatherer(project, ContextSettings(soundings=[setting]))
    try:
        assert len(_soundings(g.items_for(line_profile))) == 2
        setting.distance = 1.0
        write_settings(project, ContextSettings(soundings=[setting]))
        assert [p.label for p in _soundings(g.items_for(line_profile))] == ["S2"]
        setting.opacity = 0.5                              # only the look: from the cache
        write_settings(project, ContextSettings(soundings=[setting]))
        items = g.items_for(line_profile)
        assert [p.label for p in _soundings(items)] == ["S2"]
        assert items.sounding_views[0].opacity == 0.5
    finally:
        g.close()


def test_soundings_in_another_crs_are_transformed(project, line_profile):
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY,
                           QgsProject)
    from groundwork_geophysics.core.context_settings import ContextSettings
    ct = QgsCoordinateTransform(QgsCoordinateReferenceSystem(AUTH),
                                QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
    base = QgsPointXY(500000.0, 5700000.0)
    geo = ct.transform(QgsPointXY(base.x() + 40.0, base.y() + 3.0))
    points = _layer(project, "Point", "Soundings", "id:string", crs="EPSG:4326")
    _add(points, f"POINT({geo.x():.10f} {geo.y():.10f})", ["a"])
    table = _layer(project, "None", "T",
                   "id:string&field=top:double&field=bottom:double&field=resistivity:double")
    _add(table, "", ["a", 0.0, None, 10.0])
    from groundwork_geophysics.core.model import Profile
    profile = Profile("p1", "P1", np.array([[base.x(), base.y()], [base.x() + 100, base.y()]]),
                      AUTH)
    g = _gatherer(project, ContextSettings(soundings=[
        _setting(points, table, name_field="", elevation_field="", doi_field="",
                 residual_field="", distance=10.0)]))
    try:
        [p] = _soundings(g.items_for(profile))
    finally:
        g.close()
    assert p.s == pytest.approx(40.0, abs=0.01) and p.offset == pytest.approx(3.0, abs=0.01)
    assert list(p.tops) == [0.0] and p.bottom == 10.0


def test_numeric_ids_and_a_few_of_many_ids(project, line_profile):
    from groundwork_geophysics.core.context_settings import ContextSettings
    points = _layer(project, "Point", "Soundings", "id:integer")
    table = _layer(project, "None", "T",
                   "id:double&field=top:double&field=bottom:double&field=resistivity:double")
    for i in range(20):                                    # only 7 near the line
        _add(points, f"POINT({i * 10} {1 if i < 7 else 500})", [i])
        _add(table, "", [float(i), 0.0, 1.0, 10.0 + i])
        _add(table, "", [float(i), 1.0, None, 50.0])
    requests = []
    real = table.getFeatures
    table.getFeatures = lambda *a: requests.append(a) or real(*a)
    g = _gatherer(project, ContextSettings(soundings=[
        _setting(points, table, name_field="", elevation_field="", doi_field="",
                 residual_field="", distance=5.0)]))
    try:
        pts = _soundings(g.items_for(line_profile))
    finally:
        g.close()
    assert [p.label for p in pts] == [str(i) for i in range(7)]
    assert [p.values[0] for p in pts] == [10.0 + i for i in range(7)]
    assert len(requests) == 1                     # one request: the table read once, whole


def test_look_and_hidden_columns(store_with_model):
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.plates import FrameLook
    from groundwork_geophysics.section.data import SectionDataProvider, _context_for_look
    st, p, _ = store_with_model
    items = ContextItems(points=[_sounding(5.0, "S1"), _sounding(9.0, "S2")])
    assert _context_for_look(items, FrameLook(boreholes=False)).points == []
    assert len(_context_for_look(items, FrameLook(context=False)).points) == 2
    provider = SectionDataProvider(st)
    provider.context_source = lambda profile: items
    assert provider.profiles_showing_soundings([p.id, "no such"]) == {p.id}
    assert provider.profiles_showing_boreholes([p.id]) == set()
    provider.set_boreholes_hidden(p.id, [("L1", "S1"), ("L1", "S2")], True)
    assert provider.profiles_showing_soundings([p.id]) == set()


def _sounding(s, sid, layer_id="L1"):
    from groundwork_geophysics.core.context import ProjectedPoint
    return ProjectedPoint(s, 1.0, sid, "sounding", 100.0, entry=0, bid=sid, layer_id=layer_id,
                          tops=np.array([0.0, 2.0]), values=np.array([10.0, 20.0]), bottom=2.5)


@pytest.fixture
def provider(store_with_model):
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    prov.context_source = lambda profile: ContextItems(
        points=[_sounding(5.0, "S1"), _sounding(9.0, "S2")])
    return prov, p


def test_hidden_soundings_leave_the_context_but_not_the_viewer_list(provider):
    prov, p = provider
    prov.set_boreholes_hidden(p.id, [("L1", "S2")], True)
    assert prov.hidden_keys(p.id) == {("L1", "S2")}
    assert [q.label for q in prov.context(p.id).points] == ["S1"]
    assert [q.label for q in prov.drawn_context(p.id).points] == ["S1"]
    assert [q.label for q in prov.context(p.id, include_hidden=True).points] == ["S1", "S2"]
    from groundwork_geophysics.core.plates import FrameLook
    assert [q.label for q in prov.snapshot(p.id, look=FrameLook()).context.points] == ["S1"]
    prov.set_boreholes_hidden(p.id, [("L1", "S2")], False)
    assert [q.label for q in prov.context(p.id).points] == ["S1", "S2"]


@pytest.fixture
def big_gatherer(project, tmp_path):
    from groundwork_geophysics.core.context_settings import ContextSettings
    points, table = sounding_layers(project, 5000, 30, offset=1.0,
                                    gpkg=tmp_path / "towed.gpkg")
    dem = _dem(project, tmp_path)
    g = _gatherer(project, ContextSettings(dem_layer_id=dem.id(), soundings=[
        _setting(points, table, distance=25.0)]))
    yield g
    g.close()


@pytest.fixture
def long_profile():
    from groundwork_geophysics.core.model import Profile
    return Profile("p1", "P1", np.array([[-1.0, 0.0], [5000.0, 0.0]]), AUTH)


def test_five_thousand_soundings_gather_quickly(big_gatherer, long_profile):
    t = time.perf_counter()
    items = big_gatherer.items_for(long_profile)
    dt = time.perf_counter() - t
    print(f"first gather of 5000 x 30 soundings: {dt:.2f} s")
    pts = _soundings(items)
    assert len(pts) == 5000 and dt < 5.0
    assert all(len(p.tops) == 30 for p in pts) and pts[-1].label == "S5000"
    assert sum(p.z_source == "dem" for p in pts) == 0 and pts[0].z_dem is not None
    t = time.perf_counter()
    big_gatherer.items_for(long_profile)
    again = time.perf_counter() - t
    print(f"second gather: {again:.3f} s")
    assert again < 0.5


def test_renaming_a_field_after_a_gather_warns(gatherer_with, line_profile, qgis_app):
    g, _points, table = gatherer_with()
    assert len(_soundings(g.items_for(line_profile))) == 2          # now kept
    got, stop = _capture_log(qgis_app)
    try:
        idx = table.fields().indexOf("resistivity")
        assert table.dataProvider().renameAttributes({idx: "rho"})
        table.updateFields()
        items = g.items_for(line_profile)
    finally:
        stop()
    assert _soundings(items) == []
    [warning] = _warnings(got)
    assert "'Sounding layers'" in warning and "'resistivity'" in warning


def test_a_filter_on_the_point_layer_gathers_again(gatherer_with, line_profile):
    g, points, _table = gatherer_with()
    assert len(_soundings(g.items_for(line_profile))) == 2
    assert points.setSubsetString("\"id\" = 'b'")
    assert [p.label for p in _soundings(g.items_for(line_profile))] == ["S2"]


def test_a_layer_without_a_top_leaves_its_sounding_out(project, line_profile, qgis_app):
    from groundwork_geophysics.core.context_settings import ContextSettings
    points, table = _small_layers(project)
    _add(table, "", ["b", None, None, 70.0])                 # S2: a fourth layer, no top
    got, stop = _capture_log(qgis_app)
    g = _gatherer(project, ContextSettings(soundings=[_setting(points, table, distance=50.0)]))
    try:
        pts = _soundings(g.items_for(line_profile))
    finally:
        stop()
        g.close()
    assert [p.label for p in pts] == ["S1"]
    [warning] = _warnings(got)
    assert "1 of 2 soundings left out (a layer without a top: 1)" in warning


def test_seven_digit_numeric_ids_are_found(project, line_profile, monkeypatch):
    from qgis.core import QgsVectorLayer

    from groundwork_geophysics.core.context_settings import ContextSettings
    from groundwork_geophysics.section.context_layers import _id_filter, _ids_filter
    assert _ids_filter("id", ["1234567"], remote=True, numeric=True) == '"id" = 1234567'
    assert _ids_filter("id", ["1234567", "2.5", "x7"], remote=True, numeric=True) == \
        "\"id\" IN (1234567, 2.5, 'x7')"
    assert _id_filter("id", "12345678901", remote=True, numeric=True) == '"id" = 12345678901'
    points = _layer(project, "Point", "Soundings", "id:integer")
    table = _layer(project, "None", "T",
                   "id:integer&field=top:double&field=bottom:double&field=resistivity:double")
    for i, sid in enumerate((1234567, 1234568, 7654321)):
        _add(points, f"POINT({10 + i * 10} {1 if i < 2 else 500})", [sid])
        _add(table, "", [sid, 0.0, None, 10.0 + i])
    _add(points, "POINT(90 500)", [1])                    # more than half is far: a filter
    monkeypatch.setattr(QgsVectorLayer, "providerType",
                        lambda self: "WFS" if self.id() == table.id() else "memory")
    g = _gatherer(project, ContextSettings(soundings=[
        _setting(points, table, name_field="", elevation_field="", doi_field="",
                 residual_field="", distance=5.0)]))
    try:
        pts = _soundings(g.items_for(line_profile))
    finally:
        g.close()
    assert [(p.label, p.values[0]) for p in pts] == [("1234567", 10.0), ("1234568", 11.0)]


def test_a_local_section_hangs_its_soundings_from_the_line(store_with_model):
    from dataclasses import replace

    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.section.data import SectionDataProvider
    from test_local_context import _local
    st, p, _ = store_with_model
    _local(st, p)
    # a top from the DEM at the sounding (a sounding's own elevation would give the profile
    # its ground line: Task 11)
    field = replace(_sounding(5.0, "S1"), z_source="dem", z_dem=80.0, flagged=True)
    provider = SectionDataProvider(st)
    provider.context_source = lambda profile: ContextItems(points=[field])
    [drawn] = provider.drawn_context(p.id).points
    assert (drawn.z_top, drawn.z_source, drawn.z_dem, drawn.flagged) == (None, "", None, False)
    assert list(drawn.tops) == [0.0, 2.0] and drawn.bottom == 2.5
    [snap] = provider.snapshot(p.id).context.points
    assert snap.z_top is None and snap.z_source == ""
    [full] = provider.context(p.id).points
    assert (full.z_top, full.z_source) == (100.0, "dem")             # the gathered data stay


@pytest.fixture
def two_thousand_of_ten(project, tmp_path):
    from groundwork_geophysics.core.context_settings import ContextSettings
    points, table = sounding_layers(project, 10000, 30, offset=1.0,
                                    gpkg=tmp_path / "three_lines.gpkg")
    g = _gatherer(project, ContextSettings(soundings=[_setting(points, table, distance=5.0)]))
    yield g
    g.close()


def test_two_thousand_of_ten_thousand_soundings_gather_quickly(two_thousand_of_ten):
    from groundwork_geophysics.core.model import Profile
    profile = Profile("p1", "P1", np.array([[-0.5, 0.0], [1999.5, 0.0]]), AUTH)
    t = time.perf_counter()
    items = two_thousand_of_ten.items_for(profile)
    dt = time.perf_counter() - t
    print(f"first gather of 2000 of 10000 x 30 soundings: {dt:.2f} s")
    pts = _soundings(items)
    assert len(pts) == 2000 and dt < 5.0
    assert pts[0].label == "S1" and pts[-1].label == "S2000"
    assert all(len(p.tops) == 30 for p in pts)


def test_the_soundings_near_lines_are_found_from_the_points_alone(gatherer_with, line_profile):
    # Show in 3D asks every profile whether its section shows soundings: only the point
    # layer is read, once for all profiles, each entry by its own search distance
    from groundwork_geophysics.core.model import Profile
    g, points, table = gatherer_with(distance=45.0)
    other = Profile("p2", "P2", np.array([[0.0, 70.0], [100.0, 70.0]]), AUTH)
    far = Profile("p3", "P3", np.array([[0.0, 900.0], [100.0, 900.0]]), AUTH)
    asked = []
    real = table.getFeatures
    table.getFeatures = lambda *a: asked.append(a) or real(*a)
    requests = []
    real_points = points.getFeatures
    points.getFeatures = lambda *a: requests.append(a) or real_points(*a)
    g._band = lambda *a, **k: asked.append("band") or []
    keys = g.sounding_keys([line_profile, other, far])
    assert {k: sorted(v) for k, v in keys.items()} == {
        "p1": [(points.id(), "a"), (points.id(), "b")],
        "p2": [(points.id(), "a"), (points.id(), "c")], "p3": []}
    assert asked == [] and len(requests) == 1


def test_profiles_showing_soundings_take_the_light_path_before_a_gather(store_with_model):
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, _ = store_with_model
    provider = SectionDataProvider(st)
    gathered = []
    provider.context_source = lambda profile: gathered.append(profile.id)
    provider.sounding_source = lambda profiles: {q.id: [("L1", "S1")] for q in profiles}
    assert provider.profiles_showing_soundings([p.id, "no such"]) == {p.id}
    assert gathered == []
    provider.set_boreholes_hidden(p.id, [("L1", "S1")], True)
    assert provider.profiles_showing_soundings([p.id]) == set()


def test_the_light_path_also_finds_the_soundings_with_an_elevation(gatherer_with, line_profile):
    # a profile without other heights takes its ground from these: Show in 3D asks it of
    # every profile, from the point layer alone
    from groundwork_geophysics.core.model import Profile
    g, points, table = gatherer_with(distance=45.0)
    other = Profile("p2", "P2", np.array([[0.0, 70.0], [100.0, 70.0]]), AUTH)
    asked = []
    real = table.getFeatures
    table.getFeatures = lambda *a: asked.append(a) or real(*a)
    keys = g.sounding_keys([line_profile, other], elevated=True)
    assert {k: sorted(v) for k, v in keys.items()} == {
        "p1": [(points.id(), "a")], "p2": [(points.id(), "a"), (points.id(), "c")]}
    assert asked == []
    g2, _p, _t = gatherer_with(distance=45.0, elevation_field="")
    assert g2.sounding_keys([line_profile], elevated=True) == {"p1": []}


def test_the_layer_table_is_read_once_for_many_profiles_and_follows_changes(gatherer_with):
    """A survey's layer table is read once and looked up per profile (it was scanned again
    for every profile); a change to it, in QGIS or written by the plugin, is read again."""
    from qgis.core import QgsFeature

    from groundwork_geophysics.core.model import Profile
    g, _points, table = gatherer_with()
    requests = []
    real = table.getFeatures
    table.getFeatures = lambda *a: requests.append(a) or real(*a)
    lines = [Profile(f"p{i}", f"P{i}", np.array([[0.0, 0.0], [100.0 + i, 0.0]]), AUTH)
             for i in range(4)]
    for line in lines:
        assert [p.label for p in _soundings(g.items_for(line))] == ["S1", "S2"]
    assert len(requests) == 1
    # a row written behind QGIS's back, then the layer reloaded (what an import does)
    row = QgsFeature(table.fields())
    row.setAttributes(["a", 8.0, None, 70.0])
    assert table.dataProvider().addFeatures([row])[0]
    table.dataProvider().reloadData()
    [s1, _s2] = _soundings(g.items_for(Profile("p9", "P9", np.array([[0.0, 0.0], [99.0, 0.0]]),
                                               AUTH)))
    assert list(s1.tops) == [0, 2, 5, 8] and list(s1.values) == [20, 30, 40, 70]
    assert len(requests) == 2
    # an edit in QGIS, then undone: the table's rows follow both
    table.startEditing()
    try:
        [fid] = [f.id() for f in real() if f["id"] == "a" and f["top"] == 8.0]
        assert table.deleteFeature(fid)
        [s1, _s2] = _soundings(g.items_for(lines[0]))
        assert list(s1.tops) == [0, 2, 5]
    finally:
        table.rollBack()
    [s1, _s2] = _soundings(g.items_for(lines[1]))
    assert list(s1.tops) == [0, 2, 5, 8]


@pytest.mark.parametrize("crs", [AUTH, "EPSG:4647"])
def test_the_soundings_shown_are_found_without_gathering_the_context(project, crs):
    # fill on all asks every profile which soundings it shows: from the point layer and the
    # layer table alone, the same as the gathered context (no id, no layers, a layer
    # without a top, a negative resistivity and beyond a line's end are not shown)
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY

    from groundwork_geophysics.core.context_settings import ContextSettings
    from groundwork_geophysics.core.model import Profile
    points = _layer(project, "Point", "Soundings", "id:string&field=name:string"
                    "&field=elevation:double&field=doi:double&field=residual:double", crs=crs)
    table = _layer(project, "None", "Sounding layers",
                   "id:string&field=top:double&field=bottom:double&field=resistivity:double")
    ct = QgsCoordinateTransform(QgsCoordinateReferenceSystem(AUTH),
                                QgsCoordinateReferenceSystem(crs), project)
    rng = np.random.default_rng(5)
    for k in range(120):
        x, y = rng.uniform(-50, 450), rng.uniform(-50, 250)
        p = ct.transform(QgsPointXY(500000.0 + x, 5600000.0 + y))
        sid = "" if k % 17 == 0 else f"s{k}"
        _add(points, f"POINT({p.x()} {p.y()})", [sid, sid, None, None, None])
        if k % 13 == 0:
            continue                                # no layers
        top = None if k % 11 == 0 else 0.0
        value = -5.0 if k % 7 == 0 else 30.0
        for t, b, v in ((top, 4.0, value), (4.0, None, 50.0)):
            _add(table, "", [sid, t, b, v])
    profiles = [Profile(f"p{j}", f"P{j}", np.array([[500000.0 + 40 * j, 5600000.0],
                                                    [500000.0 + 40 * j + 30, 5600200.0]]),
                        AUTH) for j in range(10)]
    g = _gatherer(project, ContextSettings(buffer=5.0, soundings=[
        _setting(points, table, distance=15.0), _setting(points, table, distance=4.0)]))
    try:
        light = g.shown_sounding_ids(profiles, points.id())
        assert sum(map(len, light.values())) > 10
        for p in profiles:
            gathered = [q.bid for q in g.items_for(p).points if q.kind == "sounding"]
            assert sorted(light[p.id]) == sorted(gathered)
        assert g.shown_sounding_ids(profiles, "another layer") == {p.id: [] for p in profiles}
    finally:
        g.close()
