"""Fill Between Soundings: a model layer of a profile, added from a sounding column's menu,
whose mesh is built live from the soundings the profile pulls in (no file)."""
import numpy as np
import pytest

from conftest import sounding_layers
from test_context_layers import AUTH, _gatherer, project  # noqa: F401
from test_interp_tools import dock  # noqa: F401

FILL_EXISTS = "This profile already has the fill of these soundings."


def _sounding(s, values=(10.0, 100.0), tops=(0.0, 5.0), z_top=None, bottom=12.0, doi=None,
              offset=1.0, layer_id="pts"):
    from groundwork_geophysics.core.context import ProjectedPoint
    return ProjectedPoint(s, offset, f"S{s:g}", "sounding", z_top, entry=0, bid=f"S{s:g}",
                          layer_id=layer_id, tops=np.array(tops, float),
                          values=np.array(values, float), bottom=bottom, total_depth=bottom,
                          doi=doi, method="tem")


class _Source:
    """A context source handing out ``points`` with one sounding entry ("pts", TEM)."""

    def __init__(self, points, distance=25.0, table="tbl"):
        self.points, self.distance, self.table = list(points), distance, table

    def __call__(self, profile):
        from groundwork_geophysics.core.context import ContextItems
        from groundwork_geophysics.core.context_settings import SoundingSetting
        return ContextItems(points=list(self.points), sounding_views={
            0: SoundingSetting("pts", method="tem", distance=self.distance,
                               log_layer_id=self.table)})


def _two():
    return [_sounding(10.0), _sounding(30.0, values=(20.0, 200.0))]


@pytest.fixture
def prov(store_with_model):
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    prov.context_source = _Source(_two())
    return prov, p


def _fill_layer(prov, pid):
    from groundwork_geophysics.core.dataset_types import FILL_KIND
    return next(la for la in prov.layers(pid) if la.dataset.kind == FILL_KIND)


def _ground(prov, pid, s):
    return float(np.interp(s, *prov.surface(pid).line))


def test_add_fill_adds_a_named_layer_with_the_nearer_soundings_values(prov):
    prov, p = prov
    before = len(prov.layers(p.id))
    calls = []
    prov.on_change.append(lambda: calls.append(1))
    d = prov.add_fill(p.id, "pts")
    assert calls
    assert (d.name, d.source_path, d.reader, d.reader_options, d.station_set_id) == (
        "TEM soundings, filled", "", "soundings_fill", {"layer_id": "pts"}, "")
    assert len(prov.layers(p.id)) == before + 1
    layer = _fill_layer(prov, p.id)
    assert layer.error is None and layer.dataset.name == "TEM soundings, filled"
    for s, value in ((15.0, 10.0), (25.0, 20.0)):
        assert layer.mesh.value_at(s, _ground(prov, p.id, s) - 2.0) == value
        assert layer.mesh.value_at(s, _ground(prov, p.id, s) - 7.0) == value * 10
    assert prov.fill_of(p.id, "pts").id == d.id and prov.fill_of(p.id, "other") is None
    style = prov.style(d.id)
    assert style.mode == "cells" and not style.fade_coverage and style.fill_gap is None
    assert not prov.is_local(p.id)


def test_a_fill_starts_faded_below_the_doi_when_a_sounding_has_one(prov):
    prov, p = prov
    prov.context_source = _Source([_sounding(10.0, doi=6.0), _sounding(30.0)])
    d = prov.add_fill(p.id, "pts")
    assert prov.style(d.id).fade_coverage


def test_a_second_fill_of_the_same_set_is_refused(prov):
    prov, p = prov
    prov.add_fill(p.id, "pts")
    with pytest.raises(ValueError, match=FILL_EXISTS):
        prov.add_fill(p.id, "pts")
    assert len([la for la in prov.layers(p.id) if la.dataset.reader == "soundings_fill"]) == 1


def test_a_typed_gap_changes_the_mesh_and_auto_restores_it(prov):
    from dataclasses import replace
    prov, p = prov
    d = prov.add_fill(p.id, "pts")
    auto = _fill_layer(prov, p.id).mesh
    assert np.isfinite(auto.value_at(20.0, _ground(prov, p.id, 20.0) - 2.0))
    prov.set_style(d.id, replace(prov.style(d.id), fill_gap=5.0))     # 20 m apart: not joined
    gapped = _fill_layer(prov, p.id).mesh
    assert np.isnan(gapped.value_at(20.0, _ground(prov, p.id, 20.0) - 2.0))
    assert gapped.bounds()[:2] == pytest.approx((7.5, 32.5))
    prov.set_style(d.id, replace(prov.style(d.id), fill_gap=None))
    again = _fill_layer(prov, p.id).mesh
    assert np.array_equal(again.vertices, auto.vertices)


def test_hiding_a_sounding_changes_the_fill_at_the_next_call(prov):
    prov, p = prov
    prov.context_source = _Source(_two() + [_sounding(45.0, values=(30.0, 300.0))])
    prov.add_fill(p.id, "pts")
    assert _fill_layer(prov, p.id).mesh.bounds()[1] == pytest.approx(45.0 + 17.5 / 2)
    prov.set_boreholes_hidden(p.id, [("pts", "S45")], True)          # a redraw, not a change
    assert _fill_layer(prov, p.id).mesh.bounds()[1] == pytest.approx(40.0)


def test_with_one_sounding_left_the_layer_says_why_and_the_section_still_snapshots(prov):
    prov, p = prov
    prov.add_fill(p.id, "pts")
    prov.set_boreholes_hidden(p.id, [("pts", "S30")], True)
    layer = _fill_layer(prov, p.id)
    assert layer.mesh is None and layer.error == (
        "Fewer than two soundings of this set are on this profile (within 25 m of the line, "
        "not hidden).")
    snap = prov.snapshot(p.id)
    assert len(snap.layers) == 2 and snap.layers[0].error is None


def test_a_removed_soundings_layer_is_said(prov):
    prov, p = prov
    prov.add_fill(p.id, "pts")
    prov.layer_exists = lambda layer_id: layer_id != "pts"
    prov.notify_changed()
    gone = "The soundings this fill was made from are no longer in the project."
    assert _fill_layer(prov, p.id).error == gone
    from groundwork_geophysics.core.context import ContextItems
    prov.layer_exists = None
    prov.context_source = lambda profile: ContextItems()      # the entry is gone too
    assert _fill_layer(prov, p.id).error == gone
    assert prov.snapshot(p.id).layers


def test_a_local_profile_hangs_the_fill_from_the_flat_line(tmp_path):
    from groundwork_geophysics.core.model import Profile
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "l.gpkg", "EPSG:25832")
    st.save_profile(Profile("p1", "L1", np.array([[0.0, 0.0], [50.0, 0.0]]), "EPSG:25832"))
    prov = SectionDataProvider(st)
    prov.context_source = _Source([_sounding(10.0, z_top=250.0), _sounding(30.0, z_top=240.0)])
    prov.add_fill("p1", "pts")
    layer = _fill_layer(prov, "p1")
    surface = prov.surface("p1")
    assert surface.local and prov.is_local("p1")
    assert layer.mesh.bounds()[3] == pytest.approx(0.0)              # from the flat line
    assert layer.mesh.value_at(15.0, -2.0) == 10.0
    assert layer.mesh.bounds()[2] == pytest.approx(-12.0)


def test_unread_and_reads_never_touch_a_fill(prov, monkeypatch):
    from groundwork_geophysics.section import data
    prov, p = prov
    d = prov.add_fill(p.id, "pts")
    assert [j.dataset_id for j in prov.unread([p.id])] == ["d1"]
    prov.layers(p.id)                                   # the model is read now
    assert prov.unread([p.id]) == []
    real_path = data.SectionDataProvider.source_path

    def source_path(self, dataset):
        assert dataset.id != d.id, "a fill has no file"
        return real_path(self, dataset)
    monkeypatch.setattr(data.SectionDataProvider, "source_path", source_path)
    prov.notify_changed()
    assert _fill_layer(prov, p.id).error is None
    assert prov.unread([p.id]) == []
    prov.snapshot(p.id)


def test_remove_deletes_the_fill_only(qgis_app, project, store_with_model, tmp_path):
    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.store.soundings_table import FIELDS
    st, p, _ = store_with_model
    points, table = sounding_layers(project, 4, 3, spacing=10.0, offset=2.0,
                                    gpkg=str(tmp_path / "s.gpkg"))
    counts = (points.featureCount(), table.featureCount())
    g = _gatherer(project, ContextSettings(soundings=[SoundingSetting(
        points.id(), method="tem", log_layer_id=table.id(), distance=10.0, **FIELDS)]))
    try:
        prov = SectionDataProvider(st)
        prov.context_source = g.items_for
        d = prov.add_fill(p.id, points.id())
        assert _fill_layer(prov, p.id).error is None
        prov.remove_dataset(d.id)
        assert prov.fill_of(p.id, points.id()) is None
        assert [la.dataset.id for la in prov.layers(p.id)] == ["d1"]
        assert (points.featureCount(), table.featureCount()) == counts
        assert [q.label for q in prov.context(p.id).points] == ["S1", "S2", "S3", "S4"]
    finally:
        g.close()


def test_the_fill_follows_the_search_distance_and_edited_values(qgis_app, project,
                                                                store_with_model):
    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.store.soundings_table import FIELDS
    from groundwork_geophysics.ui.context_dialog import write_settings
    st, p, _ = store_with_model
    points, table = sounding_layers(project, 3, 2, spacing=10.0, offset=2.0)

    def settings(distance):
        return ContextSettings(soundings=[SoundingSetting(
            points.id(), method="ves", log_layer_id=table.id(), distance=distance, **FIELDS)])
    g = _gatherer(project, settings(10.0))
    try:
        prov = SectionDataProvider(st)
        prov.context_source = g.items_for
        d = prov.add_fill(p.id, points.id())
        assert d.name == "VES soundings, filled"
        mesh = _fill_layer(prov, p.id).mesh
        assert mesh.value_at(12.0, 100.0 + 12.0 / 100 - 0.5) == 10.0
        write_settings(project, settings(1.0))          # 2 m off the line: none found
        prov.notify_changed()
        assert _fill_layer(prov, p.id).error.startswith(
            "Fewer than two soundings of this set are on this profile (within 1 m")
        write_settings(project, settings(10.0))
        prov.notify_changed()
        feature = next(f for f in table.getFeatures() if f["id"] == "S2" and f["top"] == 0.0)
        table.startEditing()
        try:
            assert table.changeAttributeValue(feature.id(),
                                              table.fields().indexOf("resistivity"), 77.0)
            prov.notify_changed()                       # as the gatherer's change notice
            value = _fill_layer(prov, p.id).mesh.value_at(12.0, 100.0 + 12.0 / 100 - 0.5)
            assert value == 77.0
        finally:
            table.rollBack()
    finally:
        g.close()


def test_a_plate_with_a_fill_draws_it_without_touching_a_file(qgis_app, store_with_model,
                                                               monkeypatch):
    from qgis.core import QgsLayoutExporter, QgsProject

    from groundwork_geophysics.core.plates import FrameLook, FrameSpec, ModelLook, PlateSpec
    from groundwork_geophysics.plates.build import create_or_update_plate
    from groundwork_geophysics.plates.items import (ColourBarItem, register_items,
                                                    set_context_provider)
    from groundwork_geophysics.plates.sources import detach_frame_items, unregister_frame_sources
    from groundwork_geophysics.section import data
    from groundwork_geophysics.ui.project_actions import use_store
    st, p, _ = store_with_model
    prj = QgsProject.instance()
    prj.clear()
    use_store(st, prj)
    prov = data.SectionDataProvider(st)
    prov.context_source = _Source(_two())
    d = prov.add_fill(p.id, "pts")
    real_path = data.SectionDataProvider.source_path

    def source_path(self, dataset):
        assert dataset.id != d.id, "a fill has no file"
        return real_path(self, dataset)
    monkeypatch.setattr(data.SectionDataProvider, "source_path", source_path)
    register_items()
    set_context_provider(prov)
    try:
        snap = prov.snapshot(p.id, look=FrameLook([ModelLook(d.id)]))
        assert [la.dataset.id for la in snap.layers] == [d.id] and snap.layers[0].mesh
        plate = PlateSpec("pl1", "1", "Line", "A3_landscape",
                          [FrameSpec("f0", p.id, FrameLook([ModelLook(d.id)]))])
        layout = create_or_update_plate(prj, st, prov, plate)
        bars = [i for i in layout.items() if isinstance(i, ColourBarItem)]
        assert [b.dataset_id for b in bars] == [d.id]
        assert not QgsLayoutExporter(layout).renderPageToImage(0).isNull()
    finally:
        detach_frame_items(prj)
        unregister_frame_sources()
        set_context_provider(None)
        prj.removeAllMapLayers()
        prj.clear()


def test_apply_style_to_all_sections_reaches_other_fills_only(qgis_app, dock):
    from dataclasses import replace

    from groundwork_geophysics.core.model import Profile
    prov = dock.provider
    prov.context_source = _Source(_two())
    pid = dock.current_profile_id()
    prov.store.save_profile(Profile("p2", "P2", np.array([[0.0, 5.0], [50.0, 5.0]]),
                                    "EPSG:25832"))
    a, b = prov.add_fill(pid, "pts"), prov.add_fill("p2", "pts")
    model_before = replace(prov.style("d1"))
    prov.set_style(a.id, replace(prov.style(a.id), fill_gap=7.0, mode="smooth"))
    dock.apply_style_to_all(a.id)
    # the look goes over, the gap stays the target's (it suits one set of soundings only)
    assert (prov.style(b.id).fill_gap, prov.style(b.id).mode) == (None, "smooth")
    assert prov.style("d1") == model_before and prov.style("d1").mode == "cells"


def test_the_fill_gap_is_kept_in_the_project():
    from groundwork_geophysics.section.data import LayerStyle
    from groundwork_geophysics.section.style_store import styles_from_json, styles_to_json
    back = styles_from_json(styles_to_json({"f": LayerStyle(fill_gap=12.5), "g": LayerStyle()}))
    assert back["f"].fill_gap == 12.5 and back["g"].fill_gap is None


def test_the_fill_stands_in_3d_as_a_model():
    from groundwork_geophysics.core.dataset_types import FILL_KIND
    from groundwork_geophysics.ui.view3d_layers import in_3d
    assert in_3d(FILL_KIND) and in_3d("ert_model") and not in_3d("ert_measured")


def test_info_names_the_set_the_count_and_the_gap(prov):
    from dataclasses import replace

    from groundwork_geophysics.core.dataset_info import fill_lines
    prov, p = prov
    d = prov.add_fill(p.id, "pts")
    facts = prov.fill_facts(d)
    assert (facts.method, facts.count, facts.gap, facts.typed) == ("TEM", 2, 60.0, False)
    assert fill_lines("Soundings", facts) == ["Soundings · TEM", "2 soundings on this profile",
                                              "Gaps filled up to 60 m (Auto)"]
    prov.set_style(d.id, replace(prov.style(d.id), fill_gap=12.5))
    assert fill_lines("Soundings", prov.fill_facts(d))[2] == "Gaps filled up to 12.5 m (typed)"
    prov.layer_exists = lambda _i: False
    prov.notify_changed()
    assert prov.fill_facts(d) is None


def test_the_info_dialog_shows_the_fill_without_file_rows(qgis_app, prov):
    from groundwork_geophysics.ui.dataset_info_dialog import DatasetInfoDialog
    prov, p = prov
    d = prov.add_fill(p.id, "pts")
    dlg = DatasetInfoDialog(prov.store, d.id, provider=prov)
    try:
        text = dlg.detected.text()
        assert "2 soundings on this profile" in text and "Gaps filled up to 60 m (Auto)" in text
        assert "File" not in text
        form = dlg.layout()
        assert form.labelForField(dlg.detected).text() == "Soundings"
        assert dlg.fields["array"].isHidden() and dlg.fields["spacing"].isHidden()
    finally:
        dlg.deleteLater()


# -- the section's column menu ------------------------------------------------------------------
def _menu(qgis_app, dock, monkeypatch):
    from qgis.PyQt.QtWidgets import QMenu
    shown = []

    def run(menu, *_args):
        shown.append([(a.text(), a.isEnabled(), a.toolTip()) for a in menu.actions()])
    monkeypatch.setattr(QMenu, "exec", run)
    dock.fit.user_navigated()
    dock.canvas.setVisiblePlotRange(0.0, 50.0, 80.0, 105.0)
    qgis_app.processEvents()
    return shown


def test_the_column_menu_adds_the_fill_once(qgis_app, dock, monkeypatch):
    from groundwork_geophysics.section.dock import FILL_TEXT, HIDE_IN_SECTION
    pts = [_sounding(10.0, z_top=101.0), _sounding(30.0, z_top=101.0)]
    dock.provider.context_source = _Source(pts)
    dock.provider.notify_changed()
    shown = _menu(qgis_app, dock, monkeypatch)
    pid = dock.current_profile_id()
    dock._ctx = (_Source(pts)(None), None)
    assert dock.handle_right_click(10.0, 99.0, None)
    texts = [t for t, _on, _tip in shown[-1]]
    assert texts == [HIDE_IN_SECTION, FILL_TEXT] and FILL_TEXT == "Fill Between Soundings"
    assert shown[-1][1][1] is True
    dock.add_fill("pts")
    assert dock.provider.fill_of(pid, "pts") is not None
    assert "TEM soundings, filled" in dock.readout.text()
    dock._ctx = (_Source(pts)(None), None)
    assert dock.handle_right_click(10.0, 99.0, None)
    # polish item 9: with the fill the entry is no dead end; it hides or shows the fill
    from groundwork_geophysics.section.dock import FILL_HIDE_TIP
    assert shown[-1][1] == (FILL_TEXT, True, FILL_HIDE_TIP)


def test_a_removed_layer_table_says_the_soundings_have_no_usable_layers(prov):
    prov, p = prov
    prov.add_fill(p.id, "pts")
    prov.layer_exists = lambda layer_id: layer_id != "tbl"
    prov.context_source = _Source([])           # the gatherer drops them, logging why
    assert _fill_layer(prov, p.id).error == ("The soundings of this set on this profile have "
                                             "no usable layers.")


def test_info_says_no_auto_gap_with_fewer_than_two_soundings(prov):
    from groundwork_geophysics.core.dataset_info import fill_lines
    prov, p = prov
    d = prov.add_fill(p.id, "pts")
    prov.set_boreholes_hidden(p.id, [("pts", "S30")], True)
    facts = prov.fill_facts(d)
    assert facts.gap is None
    assert fill_lines("Soundings", facts) == ["Soundings · TEM", "1 sounding on this profile"]


def test_the_3d_view_follows_a_gap_edit_and_a_hidden_sounding(prov):
    """The 3D layers are refilled on ``on_change`` (a redraw fires it too) and rebuild a
    model whose signature changed: the fill's changes reach it."""
    from dataclasses import replace

    from groundwork_geophysics.ui.view3d_layers import _signature
    prov, p = prov
    prov.context_source = _Source(_two() + [_sounding(45.0, values=(30.0, 300.0))])
    d = prov.add_fill(p.id, "pts")
    calls = []
    prov.on_change.append(lambda: calls.append(1))
    seen = {_signature(_fill_layer(prov, p.id), p)}
    prov.set_style(d.id, replace(prov.style(d.id), fill_gap=5.0))
    seen.add(_signature(_fill_layer(prov, p.id), p))
    prov.set_boreholes_hidden(p.id, [("pts", "S45")], True)
    seen.add(_signature(_fill_layer(prov, p.id), p))
    assert len(calls) == 2 and len(seen) == 3


# -- final fix wave B ---------------------------------------------------------------------------
def test_the_info_dialog_of_a_fill_asks_for_no_inversion(qgis_app, prov):
    from groundwork_geophysics.ui.dataset_info_dialog import DatasetInfoDialog
    prov, p = prov
    d = prov.add_fill(p.id, "pts")
    dlg = DatasetInfoDialog(prov.store, d.id, provider=prov)
    try:
        assert dlg.fields["software"].isHidden()
        assert not dlg.fields["method"].isHidden()
    finally:
        dlg.deleteLater()


def test_a_skipped_soundings_entry_says_it_could_not_be_read(prov):
    prov, p = prov
    prov.add_fill(p.id, "pts")
    prov.context_source = _Source([])           # a renamed field: the gatherer skipped it
    prov.skipped_layers = lambda: {"pts"}
    prov.notify_changed()
    assert _fill_layer(prov, p.id).error == ("The soundings of this set could not be read "
                                             "(see the message log).")
    prov.skipped_layers = lambda: set()
    prov.notify_changed()
    assert _fill_layer(prov, p.id).error.startswith("Fewer than two soundings")


def test_the_gatherer_names_the_layers_it_skipped(project):
    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.core.model import Profile
    from test_context_layers import _layer
    points = _layer(project, "Point", "Soundings", "id:string")
    g = _gatherer(project, ContextSettings(soundings=[
        SoundingSetting(points.id(), id_field="renamed", log_layer_id="x")]))
    try:
        g.items_for(Profile("p1", "P1", np.array([[0.0, 0.0], [100.0, 0.0]]), AUTH))
        assert points.id() in g.skipped
    finally:
        g.close()


def test_the_added_line_goes_when_the_fill_is_restyled(qgis_app, dock, monkeypatch):
    pts = [_sounding(10.0, z_top=101.0), _sounding(30.0, z_top=101.0)]
    dock.provider.context_source = _Source(pts)
    dock.provider.notify_changed()
    qgis_app.processEvents()
    dock.add_fill("pts")
    assert "added" in dock.readout.text()
    d = dock.provider.fill_of(dock.current_profile_id(), "pts")
    dock._sync_layers()
    dock.layer_list.set_display(d.id, mode="smooth")
    assert "added" not in dock.readout.text()


def test_soundings_without_datasets_say_where_they_come_from(qgis_app, dock, monkeypatch):
    from groundwork_geophysics.section.layer_list import NO_DATASETS, NO_DATASETS_COLUMNS
    assert NO_DATASETS_COLUMNS == ("No datasets on this profile yet: add one with Groundwork › "
                                   "Add Data… The soundings and boreholes shown here come "
                                   "from Context Layers.")
    dock.provider.context_source = _Source(_two())
    monkeypatch.setattr(dock, "_current_layers", lambda: [])
    dock._sync_layers()
    assert dock.layer_list._empty.text() == NO_DATASETS_COLUMNS
    dock.provider.context_source = _Source([])
    dock.provider.notify_changed()
    dock._sync_layers()
    assert dock.layer_list._empty.text() == NO_DATASETS


def test_the_line_under_the_section_counts_soundings_without_a_pixel(qgis_app, dock):
    pts = [_sounding(10.0 + 0.01 * i, z_top=101.0) for i in range(300)]   # 3 m, many per px
    dock.provider.context_source = _Source(pts)
    dock.provider.notify_changed()
    dock.fit.user_navigated()
    dock.canvas.setVisiblePlotRange(0.0, 50.0, 80.0, 105.0)
    qgis_app.processEvents()
    dock._ctx = None
    dock._show_info()
    assert "Zoomed out: " in dock.info.text() and "of 300 soundings share a pixel" in \
        dock.info.text()
    dock.provider.context_source = _Source(_two())
    dock.provider.notify_changed()
    dock._ctx = None
    dock._show_info()
    assert "Zoomed out" not in dock.info.text()


def _deep_soundings_profile(store):
    """A 100 m profile without datasets and six soundings 60 m deep on it."""
    from groundwork_geophysics.core.model import Profile
    p = Profile("short", "Short", np.array([[0.0, 500.0], [100.0, 500.0]]), "EPSG:25832")
    store.save_profile(p)
    pts = [_sounding(10.0 + 16.0 * i, tops=(0.0, 20.0), values=(10.0, 100.0),
                     z_top=200.0 + i * 0.5, bottom=60.0, offset=0.5) for i in range(6)]
    return p, pts


@pytest.mark.parametrize("heights", [False, True])
@pytest.mark.parametrize("shown_first", [True, False])
def test_zoom_full_shows_a_short_deep_soundings_section_whole(qgis_app, store_with_model,
                                                              make_dock, shown_first, heights):
    from groundwork_geophysics.section.dock import SectionDock  # noqa: F401
    st = store_with_model[0]
    p, pts = _deep_soundings_profile(st)
    for q in pts:                                        # with heights: their own elevations
        q.z_source = "field" if heights else q.z_source
    dock = make_dock(st)
    if not shown_first:
        dock.hide()
    dock.provider.context_source = _Source(pts, distance=5.0)
    dock.provider.notify_changed()
    dock.open_profile(p.id)
    for _ in range(50):
        qgis_app.processEvents()
        if not dock.is_busy():
            break
    if not shown_first:
        dock.show()
    for _ in range(20):
        qgis_app.processEvents()
    _assert_whole_in_view(dock, pts)                     # the automatic view after opening
    dock.zoom_full()
    for _ in range(20):
        qgis_app.processEvents()
    _assert_whole_in_view(dock, pts)                     # and Zoom Full
    assert dock.provider.is_local(p.id) is not heights


def _assert_whole_in_view(dock, pts):
    """The highest column top, the ground line (the soundings' tops: no other heights) and
    the deepest column bottom lie inside the visible plot area, in pixels."""
    from qgis.core import QgsProfilePoint
    area = dock.canvas.plotArea()
    local = dock.provider.is_local(dock.current_profile_id())

    def z_top(q):                                        # a local section hangs them from 0
        return 0.0 if local else q.z_top
    top = max(pts, key=z_top)
    deep = min(pts, key=lambda q: z_top(q) - q.bottom)
    wanted = [("highest top", top.s, z_top(top)), ("deepest bottom", deep.s,
                                                   z_top(deep) - deep.bottom)]
    wanted += [("ground", q.s, z_top(q)) for q in pts]
    for what, s, z in wanted:
        at = dock.canvas.plotPointToCanvasPoint(QgsProfilePoint(s, z))
        x, y = at.x(), at.y()
        d, e = dock.canvas.visibleDistanceRange(), dock.canvas.visibleElevationRange()
        view = (what, s, z, d.lower(), d.upper(), e.lower(), e.upper())
        assert (x, y) != (0.0, 0.0), view                   # (0, 0): outside the plot
        assert area.left() < x < area.right() and area.top() < y < area.bottom(), \
            (view, x, y, area)
    # room above the highest top for the names (a few pixels at least)
    at = dock.canvas.plotPointToCanvasPoint(QgsProfilePoint(top.s, z_top(top)))
    assert at.y() - area.top() >= 4.0


def test_the_light_paths_do_not_mark_layers_skipped(project):
    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.core.model import Profile
    from test_context_layers import _layer
    points = _layer(project, "Point", "Soundings", "id:string")
    g = _gatherer(project, ContextSettings(soundings=[
        SoundingSetting(points.id(), id_field="renamed", log_layer_id="x")]))
    try:
        profile = Profile("p1", "P1", np.array([[0.0, 0.0], [100.0, 0.0]]), AUTH)
        g.sounding_keys([profile])
        assert g.skipped == set()
    finally:
        g.close()


# -- polish: Fill Between Soundings under the Layers list, the entry as a tick ------------------
def _settle(qgis_app, dock):
    for _ in range(5):
        qgis_app.processEvents()


class _TwoSets:
    """A context source with a TEM set ("pts", entry 0) and a VES set ("ves", entry 1)."""

    def __init__(self, tem, ves):
        self.tem, self.ves = list(tem), list(ves)

    def __call__(self, profile):
        from dataclasses import replace

        from groundwork_geophysics.core.context import ContextItems
        from groundwork_geophysics.core.context_settings import SoundingSetting
        ves = [replace(p, entry=1, layer_id="ves", method="ves", bid=f"V{p.s:g}",
                       label=f"V{p.s:g}") for p in self.ves]
        return ContextItems(points=self.tem + ves, sounding_views={
            0: SoundingSetting("pts", method="tem", log_layer_id="tbl"),
            1: SoundingSetting("ves", method="ves", log_layer_id="tbl2")})


def _use(qgis_app, dock, source):
    dock.provider.context_source = source
    dock.provider.notify_changed()
    _settle(qgis_app, dock)


def test_the_fill_button_shows_for_two_soundings_of_a_set_without_a_fill(qgis_app, dock):
    from groundwork_geophysics.section.layer_list import FILL_BUTTON_TIP, FILL_TEXT
    _use(qgis_app, dock, _Source(_two()))
    assert dock.layer_list.fill_offers() == [("pts", "TEM soundings")]
    button = dock.layer_list.fill_button
    assert button.text() == FILL_TEXT and button.toolTip() == FILL_BUTTON_TIP
    assert button.menu() is None
    # one sounding of the set, or one of two hidden: no button
    _use(qgis_app, dock, _Source([_sounding(10.0)]))
    assert dock.layer_list.fill_offers() == []
    _use(qgis_app, dock, _Source(_two()))
    dock.provider.set_boreholes_hidden(dock.current_profile_id(), [("pts", "S30")], True)
    _settle(qgis_app, dock)
    assert dock.layer_list.fill_offers() == []
    # no soundings at all: no button
    dock.provider.set_boreholes_hidden(dock.current_profile_id(), [("pts", "S30")], False)
    _use(qgis_app, dock, _Source([]))
    assert dock.layer_list.fill_offers() == []


def test_pressing_the_button_adds_the_fill_and_the_button_goes(qgis_app, dock):
    _use(qgis_app, dock, _Source(_two()))
    pid = dock.current_profile_id()
    assert dock.provider.fill_of(pid, "pts") is None     # nothing before the press
    dock.layer_list.fill_button.click()
    _settle(qgis_app, dock)
    d = dock.provider.fill_of(pid, "pts")
    assert d is not None and d.id in dock.layer_list.dataset_ids()
    assert dock.layer_list.fill_offers() == []
    assert dock._reveal is None                          # its row was scrolled into view


def test_two_sets_without_a_fill_open_a_menu_naming_each(qgis_app, dock):
    _use(qgis_app, dock, _TwoSets(_two(), [_sounding(5.0), _sounding(40.0)]))
    button = dock.layer_list.fill_button
    assert dock.layer_list.fill_offers() == [("pts", "TEM soundings"), ("ves", "VES soundings")]
    menu = button.menu()
    assert menu is not None and [a.text() for a in menu.actions()] == ["TEM soundings",
                                                                       "VES soundings"]
    menu.actions()[1].trigger()
    _settle(qgis_app, dock)
    pid = dock.current_profile_id()
    assert dock.provider.fill_of(pid, "ves") is not None
    assert dock.provider.fill_of(pid, "pts") is None
    assert dock.layer_list.fill_offers() == [("pts", "TEM soundings")]
    assert button.menu() is None                         # one set left: a plain button


def _entry(qgis_app, dock, monkeypatch):
    """A right-click on the sounding at 10 m; returns the menu's fill entry."""
    from qgis.PyQt.QtWidgets import QMenu

    from groundwork_geophysics.section.dock import FILL_TEXT
    seen, choose = [], []

    def run(menu, *_args):
        a = next(a for a in menu.actions() if a.text() == FILL_TEXT)
        seen.append((a.isEnabled(), a.isCheckable(), a.isChecked(), a.toolTip()))
        if choose.pop():
            a.trigger()
    monkeypatch.setattr(QMenu, "exec", run)
    dock.fit.user_navigated()
    dock.canvas.setVisiblePlotRange(0.0, 50.0, 80.0, 105.0)
    qgis_app.processEvents()

    def click(pick: bool = False):
        """(enabled, checkable, checked, tooltip) of the entry; ``pick`` clicks it."""
        dock._ctx = None
        choose.append(pick)
        assert dock.handle_right_click(10.0, 99.0, None)
        _settle(qgis_app, dock)
        return seen[-1]
    return click


def test_the_column_entry_adds_hides_and_shows_the_fill_with_the_rows_tick(qgis_app, dock,
                                                                         monkeypatch):
    from groundwork_geophysics.section.dock import FILL_HIDE_TIP, FILL_SHOW_TIP, FILL_TIP
    from groundwork_geophysics.section.sounding_draw import section_scale
    pts = [_sounding(10.0, z_top=101.0), _sounding(30.0, z_top=101.0)]
    _use(qgis_app, dock, _Source(pts))
    click = _entry(qgis_app, dock, monkeypatch)
    pid = dock.current_profile_id()
    assert click(True) == (True, True, False, FILL_TIP)  # no fill: unchecked, adds it
    d = dock.provider.fill_of(pid, "pts")
    assert dock.layer_list._rows[d.id].check.isChecked()
    setting = _Source(pts)(None).sounding_views[0]
    fill_layers = [la for la in dock.provider.layers(pid) if la.dataset.id == d.id]
    assert section_scale(setting, fill_layers) is not None      # the columns follow it
    assert click(True) == (True, True, True, FILL_HIDE_TIP)     # shown: checked, hides it
    assert d.id in dock.layer_list.dataset_ids()         # nothing removed
    assert not dock.provider.style(d.id).visible
    assert not dock.layer_list._rows[d.id].check.isChecked()
    assert dock.readout.text() == ("The fill is hidden. Its layer “TEM soundings, filled” "
                                   "stays in the Layers list: tick it to show the fill again, "
                                   "or remove it there.")
    fill_layers = [la for la in dock.provider.layers(pid) if la.dataset.id == d.id]
    assert section_scale(setting, fill_layers) is None   # the columns no longer follow it
    assert dock.layer_list.fill_offers() == []           # the row is the control now
    assert click(True) == (True, True, False, FILL_SHOW_TIP)    # hidden: unchecked, shows it
    assert dock.provider.style(d.id).visible and dock.layer_list._rows[d.id].check.isChecked()
    dock.layer_list._rows[d.id].check.setChecked(False)  # the row's box: the entry follows
    _settle(qgis_app, dock)
    assert click() == (True, True, False, FILL_SHOW_TIP)


def test_the_column_entry_says_why_one_sounding_cannot_be_filled(qgis_app, dock, monkeypatch):
    _use(qgis_app, dock, _Source([_sounding(10.0, z_top=101.0)]))
    enabled, _checkable, _checked, tip = _entry(qgis_app, dock, monkeypatch)()
    assert not enabled
    assert tip == ("Fewer than two soundings of this set are on this profile (within "
                   "25 m of the line, not hidden).")


def test_the_column_menu_comes_with_tools_that_leave_the_right_button_free(qgis_app, dock):
    from groundwork_geophysics.section.interp_tools import DrawTool
    assert dock._right_button_free()                     # Pan
    for kind, free in (("point", True), ("line", False), ("polygon", False)):
        dock.canvas.setTool(DrawTool(dock.canvas, kind, lambda *_a: None))
        assert dock._right_button_free() is free
    dock.canvas.setTool(dock._pan_tool)


# -- polish item 4: the line under the section ---------------------------------------------------
def _view(qgis_app, dock, s0=0.0, s1=50.0):
    dock.fit.user_navigated()
    dock.canvas.setVisiblePlotRange(s0, s1, 80.0, 105.0)
    qgis_app.processEvents()


def test_three_soundings_at_one_place_are_said_to_stand_there_at_any_zoom(qgis_app, dock):
    pts = [_sounding(20.0, z_top=101.0) for _ in range(3)] + [_sounding(30.0)]
    for i, p in enumerate(pts[:3]):
        p.label = p.bid = f"S{i}"                        # each its own sounding
    _use(qgis_app, dock, _Source(pts))
    for s0, s1 in ((0.0, 50.0), (19.9, 20.1)):
        _view(qgis_app, dock, s0, s1)
        dock._ctx = None
        dock._show_info()
        text = dock.info.text()
        assert ("1 of 4 soundings stand at the same place as soundings on both sides and are "
                "not drawn at any zoom.") in text, (s0, text)
        assert "zoom in to see each" not in text, (s0, text)


def test_the_note_counts_again_after_hide_in_section(qgis_app, dock):
    pts = [_sounding(10.0 + 0.01 * i, z_top=101.0) for i in range(300)]
    _use(qgis_app, dock, _Source(pts))
    _view(qgis_app, dock)
    dock._ctx = None
    dock._show_info()
    before = dock.info.text()
    assert "of 300 soundings share a pixel" in before
    keys = [("pts", p.bid) for p in pts[1:]]
    dock._set_hidden(keys, True, "hidden", "soundings")  # as Hide in Section does
    _settle(qgis_app, dock)
    assert "Zoomed out" not in dock.info.text()          # one left: nothing shares a pixel


def test_the_note_measures_widths_as_painted_and_once_per_view(qgis_app, dock, monkeypatch):
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.section import sounding_draw
    from groundwork_geophysics.section.context_render import mm
    from groundwork_geophysics.section.context_render_points import COLUMN_WIDTH
    from groundwork_geophysics.section.dock_context import undrawn_note
    p = _sounding(20.0, z_top=101.0)
    p.entry = 5                                          # no entry setting: the default width
    _view(qgis_app, dock)
    dock._ctx = (ContextItems(points=[p, _sounding(30.0)], sounding_views=_Source([])(None)
                              .sounding_views), None)
    seen = []
    real = sounding_draw.undrawn

    def spy(points, to_px, width_px, within=None):
        seen.append([width_px(q) for q in points])
        return real(points, to_px, width_px, within)
    monkeypatch.setattr(sounding_draw, "undrawn", spy)
    undrawn_note(dock)
    undrawn_note(dock)                                   # same context, same view: kept
    from qgis.core import QgsRenderContext
    rc = QgsRenderContext()
    rc.setScaleFactor(dock.logicalDpiX() / 25.4)
    assert len(seen) == 1
    assert seen[0][0] == pytest.approx(mm(rc, COLUMN_WIDTH)) and seen[0][0] > 1.0


# -- the fill alone: its soundings not drawn as columns -------------------------------------
def _soundings(items):
    return [p.label for p in items.points if p.kind == "sounding"]


def test_a_fill_can_be_drawn_without_its_soundings_columns(prov):
    """Display… › Soundings: Draw as columns over the fill, unticked: the section, its
    readout and a plate leave the soundings out while the fill is shown; the fill is still
    made from them, the viewer still lists them, and they come back with the fill unticked."""
    from dataclasses import replace
    prov, p = prov
    other = _sounding(40.0, layer_id="other")           # another set: never touched
    prov.context_source = _Source(_two() + [other])
    d = prov.add_fill(p.id, "pts")
    assert prov.style(d.id).fill_columns
    assert _soundings(prov.snapshot(p.id).context) == ["S10", "S30", "S40"]

    prov.set_style(d.id, replace(prov.style(d.id), fill_columns=False))
    assert _soundings(prov.snapshot(p.id).context) == ["S40"]
    assert _soundings(prov.drawn_context(p.id)) == ["S40"]
    assert _soundings(prov.context(p.id)) == ["S10", "S30", "S40"]       # the viewer's list
    layer = _fill_layer(prov, p.id)
    assert layer.error is None and layer.mesh is not None                # still made
    assert sorted(set(layer.mesh.samples.s)) == [10.0, 30.0]

    prov.set_style(d.id, replace(prov.style(d.id), visible=False))       # fill unticked
    assert _soundings(prov.snapshot(p.id).context) == ["S10", "S30", "S40"]
    assert _soundings(prov.drawn_context(p.id)) == ["S10", "S30", "S40"]


def test_a_fill_that_cannot_be_made_keeps_its_soundings_columns(prov):
    from dataclasses import replace
    prov, p = prov
    d = prov.add_fill(p.id, "pts")
    prov.set_style(d.id, replace(prov.style(d.id), fill_columns=False))
    prov.context_source = _Source(_two()[:1])           # one sounding left: no fill
    prov.notify_changed()
    assert _fill_layer(prov, p.id).mesh is None
    assert _soundings(prov.snapshot(p.id).context) == ["S10"]


def test_the_columns_switch_is_kept_in_the_project_and_on_plates():
    from groundwork_geophysics.core.plates import ModelLook
    from groundwork_geophysics.section.data import LayerStyle
    from groundwork_geophysics.section.style_store import (look_of, styled, styles_from_json,
                                                           styles_to_json)
    back = styles_from_json(styles_to_json({"f": LayerStyle(fill_columns=False),
                                            "g": LayerStyle()}))
    assert not back["f"].fill_columns and back["g"].fill_columns
    look = look_of("f", LayerStyle(fill_columns=False))
    assert isinstance(look, ModelLook) and not styled(LayerStyle(), look).fill_columns
    # a project saved before the switch existed: columns drawn
    assert styles_from_json('[{"dataset_id": "x"}]')["x"].fill_columns


# -- Apply Style to All Sections on a fill: the fill on the other profiles too ---------------
def _three_profiles(dock):
    """The dock's profile with a fill, "p2" beside it showing the same two soundings without
    one, and "p3" 500 m away showing none."""
    from groundwork_geophysics.core.model import Profile
    prov = dock.provider
    prov.context_source = lambda profile: _Source(
        _two() if float(profile.chainage.xy[0][1]) < 100.0 else [])(profile)
    for pid, y in (("p2", 5.0), ("p3", 500.0)):
        prov.store.save_profile(Profile(pid, pid.upper(), np.array([[0.0, y], [50.0, y]]),
                                        "EPSG:25832"))
    return prov, prov.add_fill(dock.current_profile_id(), "pts")


def test_apply_to_all_offers_the_fill_where_the_soundings_show_without_one(qgis_app, dock):
    from dataclasses import replace

    from groundwork_geophysics.section.dock import APPLIED_ALL, FILLS_ADDED
    prov, a = _three_profiles(dock)
    assert prov.profiles_without_fill("pts") == ["p2"]
    prov.set_style(a.id, replace(prov.style(a.id), mode="smooth", fill_columns=False))
    asked = []
    dock.ask_fill_all = lambda n: asked.append(n) or True
    dock.apply_style_to_all(a.id)
    assert asked == [1]
    b = prov.fill_of("p2", "pts")
    assert b is not None and prov.fill_of("p3", "pts") is None
    assert (prov.style(b.id).mode, prov.style(b.id).fill_columns) == ("smooth", False)
    assert dock.readout.text() == FILLS_ADDED.format(n=1) + " " + \
        APPLIED_ALL.format(n=1, what="Soundings fill")
    assert prov.profiles_without_fill("pts") == []
    dock.apply_style_to_all(a.id)                       # nothing left to add: not asked
    assert asked == [1]


def test_apply_to_all_can_leave_the_other_profiles_without_a_fill(qgis_app, dock):
    from groundwork_geophysics.section.dock import FILL_NO_OTHER
    prov, a = _three_profiles(dock)
    dock.ask_fill_all = lambda n: None                  # Cancel
    dock.apply_style_to_all(a.id)
    assert prov.fill_of("p2", "pts") is None and dock.readout.text() != FILL_NO_OTHER
    dock.ask_fill_all = lambda n: False                 # Existing Fills Only: there is none
    dock.apply_style_to_all(a.id)
    assert prov.fill_of("p2", "pts") is None
    assert dock.readout.text() == FILL_NO_OTHER


def test_the_question_names_how_many_profiles_and_its_three_answers(qgis_app, dock,
                                                                   monkeypatch):
    from qgis.PyQt.QtWidgets import QMessageBox

    from groundwork_geophysics.section.dock import FILL_ALL_ADD, FILL_ALL_ONLY
    seen = {}

    def exec_(box):
        seen["text"] = box.text()
        seen["buttons"] = [b.text() for b in box.buttons()]
        box.buttons()[seen.get("click", 0)].click()

    monkeypatch.setattr(QMessageBox, "exec", exec_)
    assert dock.ask_fill_all(12) is True
    assert seen["text"].startswith("12 other profile(s) show these soundings")
    assert seen["buttons"][:2] == [FILL_ALL_ADD, FILL_ALL_ONLY] and len(seen["buttons"]) == 3
    seen["click"] = 1
    assert dock.ask_fill_all(12) is False
    seen["click"] = 2
    assert dock.ask_fill_all(12) is None


def test_a_burst_of_view_changes_works_the_line_out_once_and_as_before(qgis_app, dock,
                                                                         monkeypatch):
    pts = [_sounding(10.0 + 0.01 * i, z_top=101.0) for i in range(300)]
    _use(qgis_app, dock, _Source(pts))
    _view(qgis_app, dock)
    calls = []
    real = type(dock)._show_info
    monkeypatch.setattr(type(dock), "_show_info",
                        lambda self, *a: (calls.append(1), real(self, *a))[1])
    dock._info_timer.timeout.disconnect()
    dock._info_timer.timeout.connect(dock._show_info)
    for s1 in (40.0, 45.0, 50.0):                        # three view changes, one turn
        dock.canvas.setVisiblePlotRange(0.0, s1, 80.0, 105.0)
    assert calls == []                                   # nothing worked out yet
    _settle(qgis_app, dock)
    assert len(calls) == 1
    queued = dock.info.text()
    dock._ctx = None
    real(dock)                                           # worked out directly: the same line
    assert dock.info.text() == queued and "of 300 soundings share a pixel" in queued


def test_the_note_asks_the_canvas_nothing_without_soundings(qgis_app, dock, monkeypatch):
    from groundwork_geophysics.section.dock_context import undrawn_note
    _use(qgis_app, dock, _Source([]))
    _view(qgis_app, dock)
    assert undrawn_note(dock) == ""                      # fills the cached context
    asked = []
    monkeypatch.setattr(dock.canvas, "plotArea", lambda: asked.append(1))
    assert undrawn_note(dock) == ""
    assert asked == []


def test_the_fill_offer_is_answered_from_the_soundings_alone_where_not_gathered(qgis_app, dock):
    # profiles whose context is not gathered are asked of the soundings in one go; one
    # hidden in a profile is not counted there, as on the drawn section
    prov, _a = _three_profiles(dock)
    want = prov.profiles_without_fill("pts")
    prov.notify_changed()                       # nothing gathered any more
    asked = []

    def shown(profiles, layer_id):
        asked.append(sorted(p.id for p in profiles))
        return {p.id: (["S10", "S30"] if p.id == "p2" else []) for p in profiles}
    prov.shown_soundings_source = shown
    gathered = []
    real = prov.context_source
    prov.context_source = lambda profile: gathered.append(profile.id) or real(profile)
    assert prov.profiles_without_fill("pts") == want == ["p2"]
    assert asked == [["p2", "p3"]] and gathered == []
    prov.store.set_boreholes_hidden("p2", [("pts", "S30")], True)
    assert prov.profiles_without_fill("pts") == []
