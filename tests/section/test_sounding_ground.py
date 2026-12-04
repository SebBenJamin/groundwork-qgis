"""A profile without station heights, an elevation model or a model with elevations takes
its ground line from the elevations of its soundings: straight between them, level beyond the
outermost; said in the Topography box and the line under the section."""
from dataclasses import replace

import numpy as np
import pytest

from groundwork_geophysics.core.context import ContextItems, LogInterval, ProjectedPoint

CRS = "EPSG:25832"
NOTE = ("Ground line from the elevations of 6 soundings (no elevation model or station "
        "heights).")
TIP = ("The ground is the line through the elevations of this profile's soundings, straight "
       "between them and level beyond the outermost. Add stations with heights or an "
       "elevation model for a surveyed ground.")
#: El Carrizal style: six soundings along a 100 m line, elevations 212 .. 215 m
PLACES = [(10.0, 212.0), (25.0, 213.0), (40.0, 215.0), (55.0, 214.0), (70.0, 213.5),
          (85.0, 212.5)]


def _sounding(s, z_top=212.0, label=None, source="field", layer_id="pts"):
    label = label or f"V{s:g}"
    return ProjectedPoint(s, 1.0, label, "sounding", z_top, entry=0, bid=label,
                          layer_id=layer_id, z_source=source if z_top is not None else "",
                          tops=np.array([0.0, 3.0]), values=np.array([40.0, 400.0]),
                          bottom=12.0, total_depth=12.0, method="ves")


def _borehole(s=30.0):
    return ProjectedPoint(s, 0.0, "BH1", "borehole", None,
                          [LogInterval(0.0, 3.0, "sand"), LogInterval(3.0, 6.0, "clay")])


class _Source:
    """A context source with one VES entry ("pts") and ``points``; ``dem`` optional."""

    def __init__(self, points, dem=None):
        self.points, self.dem, self.calls = list(points), dem, 0

    def __call__(self, profile):
        from groundwork_geophysics.core.context_settings import SoundingSetting
        self.calls += 1
        return ContextItems(points=sorted(self.points, key=lambda p: p.s), dem=self.dem,
                            sounding_views={0: SoundingSetting("pts", method="ves",
                                                               distance=25.0,
                                                               log_layer_id="tbl")})


def _six():
    return [_sounding(s, z) for s, z in PLACES]


@pytest.fixture
def drawn(tmp_path):
    """A hand-drawn 100 m profile (no stations, no DEM, no model) and its provider."""
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "drawn.gpkg", CRS)
    p = profile_from_polyline("Carrizal", CRS, np.array([[0.0, 0.0], [100.0, 0.0]]))
    st.save_profile(p)
    provider = SectionDataProvider(st)
    provider.context_source = _Source(_six())
    return st, p, provider


def _ground(provider, pid, s):
    return float(np.interp(s, *provider.surface(pid).line))


def test_six_soundings_with_elevations_make_the_ground_line(drawn):
    _st, p, provider = drawn
    surface = provider.surface(p.id)
    assert surface.kind == "soundings" and not surface.local
    assert not provider.is_local(p.id)
    for s, z in PLACES:
        assert _ground(provider, p.id, s) == pytest.approx(z)
    assert _ground(provider, p.id, 32.5) == pytest.approx((213.0 + 215.0) / 2)   # half-way
    assert _ground(provider, p.id, 95.0) == pytest.approx(212.5)                 # level
    assert _ground(provider, p.id, 0.0) == pytest.approx(212.0)
    assert surface.line[0][0] == 0.0 and surface.line[0][-1] == pytest.approx(100.0)
    snap = provider.snapshot(p.id)
    assert snap.surface_kind == "soundings" and not snap.local
    assert snap.ground_note == NOTE and provider.ground_note(p.id) == NOTE
    for q in snap.context.points:                    # each column's top on the line
        assert q.z_top == pytest.approx(float(np.interp(q.s, *snap.topo)))


def test_one_sounding_gives_a_level_line(drawn):
    _st, p, provider = drawn
    provider.context_source = _Source([_sounding(40.0, 214.0)])
    surface = provider.surface(p.id)
    assert surface.kind == "soundings" and set(surface.line[1].tolist()) == {214.0}
    assert surface.line[0].tolist() == [0.0, 40.0, 100.0]
    assert provider.ground_note(p.id) == ("Ground line from the elevation of 1 sounding (no "
                                          "elevation model or station heights).")


def test_the_line_goes_through_soundings_half_a_metre_apart(drawn):
    # no sounding is merged: each keeps its own elevation at its own distance
    _st, p, provider = drawn
    provider.context_source = _Source([_sounding(40.0, 214.0), _sounding(40.5, 212.0,
                                                                          label="twin")])
    assert _ground(provider, p.id, 40.0) == pytest.approx(214.0)
    assert _ground(provider, p.id, 40.5) == pytest.approx(212.0)
    assert provider.ground_note(p.id).startswith("Ground line from the elevations of 2 ")


def test_soundings_at_the_same_distance_give_the_line_their_mean_and_keep_their_tops(drawn):
    _st, p, provider = drawn
    provider.context_source = _Source([_sounding(40.0, 214.0), _sounding(40.0, 212.0,
                                                                          label="twin")])
    assert set(provider.surface(p.id).line[1].tolist()) == {213.0}
    snap = provider.snapshot(p.id)
    assert sorted(q.z_top for q in snap.context.points) == [212.0, 214.0]
    assert snap.ground_note.startswith("Ground line from the elevations of 2 ")


def test_soundings_without_their_own_elevation_leave_the_profile_local(drawn):
    _st, p, provider = drawn
    provider.context_source = _Source([_sounding(s, None) for s, _z in PLACES])
    assert provider.surface(p.id).kind == "flat" and provider.is_local(p.id)
    assert provider.ground_note(p.id) == "" and provider.snapshot(p.id).ground_note == ""


def test_a_sounding_without_an_elevation_hangs_from_the_line(drawn):
    from groundwork_geophysics.section.context_readout import _collar
    _st, p, provider = drawn
    provider.context_source = _Source(_six() + [_sounding(32.5, None, label="bare")])
    snap = provider.snapshot(p.id)
    assert snap.ground_note == NOTE                  # counts the soundings with elevations
    bare = next(q for q in snap.context.points if q.label == "bare")
    assert bare.z_top is None
    assert _collar(bare, snap.topo)[0] == pytest.approx(214.0)


def test_stations_dem_and_an_elevation_model_win_over_soundings(drawn, store_with_model):
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, provider = drawn
    provider.context_source = _Source(_six(), dem=(np.linspace(0, 100, 11), np.full(11, 300.0)))
    assert provider.surface(p.id).kind == "dem" and provider.ground_note(p.id) == ""
    st2, p2, _ = store_with_model                    # stations with heights, model on them
    prov2 = SectionDataProvider(st2)
    prov2.context_source = _Source(_six())
    assert prov2.surface(p2.id).kind == "stations" and prov2.ground_note(p2.id) == ""
    [s] = st2.station_sets(p2.id)                    # no station heights: the model's top
    st2.save_station_set(replace(s, xyz=np.column_stack([s.xyz[:, :2],
                                                        np.full(len(s.xyz), np.nan)])))
    prov2.notify_changed()
    assert prov2.surface(p2.id).kind == "model"


def test_hiding_a_sounding_keeps_the_ground_editing_it_moves_it(drawn):
    _st, p, provider = drawn
    before = provider.surface(p.id).line[1].copy()
    provider.set_boreholes_hidden(p.id, [("pts", "V40")], True)
    np.testing.assert_array_equal(provider.surface(p.id).line[1], before)
    assert provider.snapshot(p.id).ground_note == NOTE             # still six
    source = provider.context_source
    source.points[2] = replace(source.points[2], z_top=220.0)      # its elevation edited
    provider._gathered.clear()               # gathered again; the build follows by its key
    assert _ground(provider, p.id, 40.0) == pytest.approx(220.0)


def test_removing_the_soundings_makes_the_profile_local_again(drawn):
    st, p, provider = drawn
    assert not provider.is_local(p.id)
    provider.context_source = lambda profile: ContextItems()       # the entry removed
    provider.notify_changed()
    assert provider.is_local(p.id) and provider.surface(p.id).kind == "flat"
    assert "topography" not in st.profile(p.id).metadata           # nothing was stored


def test_the_fill_stands_at_the_soundings_elevations_and_a_borehole_is_drawn(drawn):
    from groundwork_geophysics.core.dataset_types import FILL_KIND
    _st, p, provider = drawn
    provider.context_source = _Source(_six() + [_borehole()])
    provider.add_fill(p.id, "pts")
    fill = next(la for la in provider.layers(p.id) if la.dataset.kind == FILL_KIND)
    assert fill.mesh.bounds()[3] == pytest.approx(215.0)
    assert fill.mesh.value_at(40.0, 214.0) == 40.0
    assert fill.mesh.value_at(10.0, 211.0) == 40.0
    drawn_items = provider.drawn_context(p.id)
    assert "BH1" in [q.label for q in drawn_items.points]
    assert provider.profiles_showing_boreholes([p.id]) == {p.id}


def test_the_light_path_says_a_profile_has_soundings_with_heights(drawn):
    # Show in 3D asks every profile whether it is local: not one whole context is gathered
    _st, p, provider = drawn

    def whole(_profile):
        raise AssertionError("whole context gathered")
    provider.context_source = whole
    asked = []
    provider.sounding_source = lambda profiles, elevated=False: (
        asked.append(elevated) or {q.id: [("pts", "V10")] for q in profiles})
    assert not provider.is_local(p.id)
    assert provider.profiles_showing_soundings([p.id]) == {p.id}
    assert True in asked
    provider.sounding_source = lambda profiles, elevated=False: {
        q.id: [] if elevated else [("pts", "V10")] for q in profiles}
    provider.notify_changed()
    provider.context_source = lambda profile: ContextItems()
    assert provider.is_local(p.id)


def test_the_topography_box_shows_soundings(drawn, make_dock):
    from groundwork_geophysics.section.topo_switch import REFERENCE_OFF_TIP, SOUNDINGS_TIP
    st, p, _provider = drawn
    dock = make_dock(st)
    dock.provider.context_source = _Source(_six())
    dock.open_profile(p.id)
    assert SOUNDINGS_TIP == TIP
    combo = dock.topo_combo
    assert combo.currentData() == "soundings" and combo.currentText() == "Soundings"
    enabled = [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())
               if combo.model().item(i).isEnabled()]
    assert enabled == [("Soundings", "soundings")]
    index = combo.findData("soundings")
    assert not combo.view().isRowHidden(index) and combo.view().isRowHidden(combo.findData("model"))
    assert combo.toolTip() == TIP and combo.model().item(index).toolTip() == TIP
    assert not dock.topo.reference_button.isEnabled()
    assert dock.topo.reference_button.toolTip() == REFERENCE_OFF_TIP
    assert "soundings" in REFERENCE_OFF_TIP
    assert NOTE in dock.info_text()
    assert "topography" not in st.profile(p.id).metadata           # shown, never saved
    combo.setCurrentIndex(index)                                   # an indicator: no choice
    assert "topography" not in st.profile(p.id).metadata


def test_the_borehole_viewer_uses_elevations_and_the_soundings_line(qgis_app, drawn, make_dock):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_viewer import BoreholeViewer
    st, p, _provider = drawn
    dock = make_dock(st)
    dock.provider.context_source = _Source(_six() + [_sounding(32.5, None, label="bare")])
    dock.open_profile(p.id)
    viewer = BoreholeViewer(dock, QgsProject.instance())
    try:
        viewer.show_profile(p.id, kind="sounding")
        assert not viewer.local and viewer.axis == "elevation"
        assert viewer.surface_at(32.5) == pytest.approx(214.0)
        assert viewer.surface_at(95.0) == pytest.approx(212.5)
    finally:
        viewer.close()
        viewer.deleteLater()


def test_show_in_3d_lists_the_profile_without_gathering_its_context(qgis_app, drawn):
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.ui.context_dialog import write_settings
    from groundwork_geophysics.ui.view3d_layers import profiles_with_soundings_of
    _st, p, provider = drawn
    prj = QgsProject()
    write_settings(prj, ContextSettings(soundings=[SoundingSetting("pts")]))

    def whole(_profile):
        raise AssertionError("whole context gathered")
    provider.context_source = whole
    provider.sounding_source = lambda profiles, elevated=False: {
        q.id: [("pts", "V10")] for q in profiles}
    assert profiles_with_soundings_of(provider, [p.id], prj) == {p.id}


def test_show_in_3d_takes_no_depth_model_at_0_m_when_the_soundings_give_no_ground(qgis_app,
                                                                                 tmp_path):
    # the light answer said "heights" (a point with an elevation), the gathered context has
    # no ground soundings (their layer table was removed): the model stays out of 3D
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.view3d_layers import Choice, _gather
    from test_surface import _depth_model, _drawn
    st, p = _drawn(tmp_path)
    _depth_model(st, p, tmp_path)
    provider = SectionDataProvider(st)
    provider.context_source = lambda profile: ContextItems()
    provider.sounding_source = lambda profiles, elevated=False: {
        q.id: [("pts", "V10")] for q in profiles}
    assert not provider.is_local(p.id)                    # the light answer
    [(profile, d, layer)] = _gather(st, provider, Choice(frozenset({"z"})))
    assert layer is None and provider.is_local(p.id)      # exact once gathered


def test_the_light_path_skips_soundings_whose_layer_table_is_gone(qgis_app):
    import numpy as np
    from qgis.core import QgsProject, QgsVectorLayer

    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.core.model import Profile
    from groundwork_geophysics.section.context_layers import ContextGatherer
    from groundwork_geophysics.ui.context_dialog import write_settings
    prj = QgsProject()
    pts = QgsVectorLayer("Point?crs=EPSG:25832&field=id:string&field=elevation:double", "P",
                         "memory")
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY
    f = QgsFeature(pts.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(10.0, 1.0)))
    f.setAttributes(["a", 213.0])
    pts.dataProvider().addFeatures([f])
    table = QgsVectorLayer("None?field=id:string&field=top:double&field=resistivity:double",
                           "T", "memory")
    prj.addMapLayers([pts, table])
    write_settings(prj, ContextSettings(soundings=[SoundingSetting(
        pts.id(), id_field="id", elevation_field="elevation", log_layer_id=table.id(),
        log_id_field="id", top_field="top", value_field="resistivity", distance=5.0)]))
    g = ContextGatherer(prj, CRS, on_change=lambda: None)
    try:
        line = Profile("p1", "P1", np.array([[0.0, 0.0], [100.0, 0.0]]), CRS)
        assert g.sounding_keys([line], elevated=True) == {"p1": [(pts.id(), "a")]}
        prj.removeMapLayer(table.id())
        assert g.sounding_keys([line], elevated=True) == {"p1": []}
    finally:
        g.close()


def test_the_ground_follows_through_notify_changed(drawn):
    # an edited elevation, a smaller search distance (fewer soundings), a removed layer
    _st, p, provider = drawn
    source = provider.context_source
    source.points[2] = replace(source.points[2], z_top=220.0)
    provider.notify_changed()
    assert _ground(provider, p.id, 40.0) == pytest.approx(220.0)
    source.points = source.points[:2]                     # the others beyond the distance
    provider.notify_changed()
    assert _ground(provider, p.id, 40.0) == pytest.approx(213.0)      # level beyond 25 m
    assert provider.ground_note(p.id).startswith("Ground line from the elevations of 2 ")
    source.points = []
    provider.notify_changed()
    assert provider.is_local(p.id)


def test_the_topography_box_shows_what_wins_over_soundings(drawn, make_dock, store_with_model):
    st, p, _provider = drawn
    dock = make_dock(st)
    dock.provider.context_source = _Source(_six(), dem=(np.linspace(0, 100, 11),
                                                        np.full(11, 300.0)))
    dock.open_profile(p.id)
    combo = dock.topo_combo
    assert combo.currentData() == "dem"
    assert combo.view().isRowHidden(combo.findData("soundings"))
    st2, p2, _ = store_with_model
    dock2 = make_dock(st2)
    dock2.provider.context_source = _Source(_six())
    dock2.open_profile(p2.id)
    assert dock2.topo_combo.currentData() == "stations"
    assert dock2.topo_combo.view().isRowHidden(dock2.topo_combo.findData("soundings"))


def test_a_profile_on_its_soundings_takes_part_in_ties(tmp_path):
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "t.gpkg", CRS)
    a = profile_from_polyline("A", CRS, np.array([[0.0, 0.0], [100.0, 0.0]]))
    b = profile_from_polyline("B", CRS, np.array([[50.0, -50.0], [50.0, 50.0]]))
    st.save_profile(a)
    st.save_profile(b)
    provider = SectionDataProvider(st)
    provider.context_source = _Source(_six())
    assert not provider.is_local(a.id) and not provider.is_local(b.id)
    assert [t.other_id for t in provider.ties(a.id)] == [b.id]
    provider.context_source = lambda profile: ContextItems()      # local again: no ties
    assert provider.ties(a.id) == []


def test_a_really_removed_soundings_layer_makes_the_profile_local_again(qgis_app, tmp_path):
    import numpy as np
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer

    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.section.context_layers import ContextGatherer
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    from groundwork_geophysics.ui.context_dialog import write_settings
    prj = QgsProject()
    pts = QgsVectorLayer("Point?crs=EPSG:25832&field=id:string&field=elevation:double", "P",
                         "memory")
    table = QgsVectorLayer("None?field=id:string&field=top:double&field=resistivity:double",
                           "T", "memory")
    for x, z in ((10.0, 213.0), (60.0, 215.0)):
        f = QgsFeature(pts.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, 1.0)))
        f.setAttributes([f"S{x:g}", z])
        pts.dataProvider().addFeatures([f])
        for top, value in ((0.0, 30.0), (4.0, 300.0)):
            row = QgsFeature(table.fields())
            row.setAttributes([f"S{x:g}", top, value])
            table.dataProvider().addFeatures([row])
    prj.addMapLayers([pts, table])
    write_settings(prj, ContextSettings(soundings=[SoundingSetting(
        pts.id(), id_field="id", elevation_field="elevation", log_layer_id=table.id(),
        log_id_field="id", top_field="top", value_field="resistivity", distance=5.0)]))
    st = ProjectStore.create(tmp_path / "r.gpkg", CRS)
    p = profile_from_polyline("R", CRS, np.array([[0.0, 0.0], [100.0, 0.0]]))
    st.save_profile(p)
    provider = SectionDataProvider(st)
    g = ContextGatherer(prj, CRS, on_change=provider.notify_changed)
    try:
        provider.context_source = g.items_for
        assert provider.surface(p.id).kind == "soundings"
        prj.removeMapLayer(pts.id())
        provider.notify_changed()
        assert provider.is_local(p.id)
    finally:
        g.close()
