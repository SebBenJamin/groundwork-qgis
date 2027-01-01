import pytest

from groundwork_geophysics.core.context_settings import ContextSettings


def _tif(path):
    from osgeo import gdal
    with gdal.ExceptionMgr(useExceptions=True):         # scoped: no global GDAL state
        ds = gdal.GetDriverByName("GTiff").Create(str(path), 2, 2, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((0, 1, 0, 2, 0, -1))
        ds.GetRasterBand(1).Fill(1.0)
        ds = None


def test_dialog_lists_layers_by_type_and_writes_entry(qgis_app, fake_iface, tmp_path):
    from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer

    from groundwork_geophysics.core.context_settings import LineLayerSetting
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings

    prj = QgsProject()
    line = QgsVectorLayer("LineString?crs=EPSG:25832&field=name:string", "Lines (OSM)", "memory")
    other = QgsVectorLayer("LineString?crs=EPSG:25832&field=name:string", "Roads", "memory")
    pts = QgsVectorLayer("Point?crs=EPSG:25832&field=name:string", "Pipes", "memory")
    poly = QgsVectorLayer("Polygon?crs=EPSG:25832&field=unit:string", "Geology", "memory")
    table = QgsVectorLayer("None?field=hole:string&field=top:double", "Logs", "memory")
    tif = tmp_path / "dem.tif"
    _tif(tif)
    dem = QgsRasterLayer(str(tif), "DEM")
    assert dem.isValid() and table.isValid()
    for lyr in (line, other, pts, poly, table, dem):
        prj.addMapLayer(lyr)

    dlg = ContextDialog(fake_iface, prj)
    assert set(dlg.lines.rows) == {line.id(), other.id()}
    assert set(dlg.point_rows) == {pts.id()}
    dlg.lines.rows[line.id()].label.setCurrentIndex(
        dlg.lines.rows[line.id()].label.findData("name"))
    dlg.point_rows[pts.id()].check.setChecked(True)
    from groundwork_geophysics.core.context_settings import BandSetting
    dlg.strips.load([BandSetting(poly.id(), "unit")])
    dlg.select_dem(dem.id())
    dlg.borehole.set_layer(pts.id())
    dlg.borehole.set_log_layer(table.id())
    dlg.buffer_spin.setValue(30)
    dlg.accept()

    got = read_settings(prj)
    assert got.line_layers == [LineLayerSetting(line.id(), "name"), LineLayerSetting(other.id())]
    assert [s.layer_id for s in got.point_layers] == [pts.id()]
    assert got.bands[0].layer_id == poly.id() and got.bands[0].label_field == "unit"
    assert got.dem_layer_id == dem.id()
    assert got.boreholes[0].layer_id == pts.id() and got.boreholes[0].log_layer_id == table.id()
    assert got.buffer == 30.0 and got.near_miss == 10.0 and got.dem_tolerance == 1.0
    assert dlg.settings() == got


@pytest.fixture
def project(qgis_app):
    from qgis.core import QgsProject
    # QgsProject() kept alive in a fixture cache crashes QgsApplication.exitQgis
    proj = QgsProject.instance()
    proj.clear()
    yield proj
    proj.removeAllMapLayers()
    proj.clear()


def _line(project, name):
    from qgis.core import QgsVectorLayer
    layer = QgsVectorLayer("LineString?crs=EPSG:25832&field=name:string", name, "memory")
    project.addMapLayer(layer)
    return layer


def _red(layer):
    from qgis.core import QgsLineSymbol, QgsSingleSymbolRenderer
    from qgis.PyQt.QtGui import QColor
    symbol = QgsLineSymbol.createSimple({})
    symbol.setColor(QColor(220, 0, 0))
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))


def test_visible_rows_start_ticked_and_follow_the_map(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog

    a, b = _line(project, "A"), _line(project, "B")
    node_b = project.layerTreeRoot().findLayer(b.id())
    node_b.setItemVisibilityChecked(False)
    dlg = ContextDialog(fake_iface, project)
    try:
        rows = dlg.lines.rows
        assert rows[a.id()].check.isChecked() and not rows[b.id()].check.isChecked()
        node_b.setItemVisibilityChecked(True)
        assert rows[b.id()].check.isChecked()
        rows[b.id()].check.click()                      # the user's tick: B is now explicit
        assert rows[b.id()].explicit and not rows[b.id()].check.isChecked()
        node_b.setItemVisibilityChecked(False)
        node_b.setItemVisibilityChecked(True)
        assert not rows[b.id()].check.isChecked()
        assert {s.layer_id: s.checked for s in dlg.lines.settings()} == {a.id(): None,
                                                                         b.id(): False}
    finally:
        dlg.reject()


def test_excluded_layers_not_listed(project, fake_iface):
    from qgis.core import QgsVectorLayer

    from groundwork_geophysics.ui.context_dialog import ContextDialog

    line = _line(project, "Own profiles")
    pts = QgsVectorLayer("Point?crs=EPSG:25832&field=name:string", "Own stations", "memory")
    project.addMapLayer(pts)
    dlg = ContextDialog(fake_iface, project, exclude={line.id(), pts.id()})
    try:
        assert line.id() not in dlg.lines.rows
        assert pts.id() not in dlg.point_rows
    finally:
        dlg.reject()


def test_row_colour_and_selection_saved(project, fake_iface):
    from qgis.PyQt.QtGui import QColor

    from groundwork_geophysics.core.context_settings import LineLayerSetting
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings

    lines = _line(project, "Red")
    _red(lines)
    dlg = ContextDialog(fake_iface, project)
    row = dlg.lines.rows[lines.id()]
    assert row.colour.color().name() == "#dc0000"
    assert row.setting().colour == ""
    row.colour.setColor(QColor("#0000ff"))
    row.selected_only.click()
    dlg.accept()
    assert read_settings(project).line_layers == [
        LineLayerSetting(lines.id(), colour="#0000ff", selected_only=True)]

    dlg = ContextDialog(fake_iface, project)
    try:
        row = dlg.lines.rows[lines.id()]
        assert row.colour.color().name() == "#0000ff"
        assert row.selected_only.isChecked()
    finally:
        dlg.reject()


def test_layer_added_and_removed_while_open(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings

    a, b = _line(project, "A").id(), _line(project, "B").id()
    dlg = ContextDialog(fake_iface, project)
    try:
        c = _line(project, "C").id()
        assert dlg.lines.rows[c].check.isChecked()
        dlg.lines.rows[a].check.click()                 # explicit: unticked
        project.removeMapLayer(a)
        assert a not in dlg.lines.rows and dlg.lines.stale_count() == 1
        project.removeMapLayer(b)                       # automatic: dropped entirely
        assert b not in dlg.lines.rows and dlg.lines.stale_count() == 1
        dlg.apply()
        assert [(s.layer_id, s.checked) for s in read_settings(project).line_layers] == [
            (c, None), (a, False)]
    finally:
        dlg.reject()


def test_apply_writes_and_stays_open(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings

    dlg = ContextDialog(fake_iface, project)
    fired = []
    dlg.applied.connect(lambda: fired.append(True))
    dlg.show()
    try:
        dlg.buffer_spin.setValue(40)
        dlg.apply_button.click()
        assert read_settings(project).buffer == 40.0
        assert fired == [True]
        assert dlg.isVisible()
        dlg.buffer_spin.setValue(50)
    finally:
        dlg.reject()
    assert read_settings(project).buffer == 40.0
    assert fired == [True]


def test_read_settings_empty_project(qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.ui.context_dialog import read_settings
    assert read_settings(QgsProject()) == ContextSettings()


def test_menu_action_enabled_only_with_store(qgis_app, fake_iface, store_with_model):
    from qgis.core import QgsProject
    from qgis.PyQt.QtCore import QCoreApplication, QEvent

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui.context_dialog import ContextDialog

    store = store_with_model[0]
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    try:
        assert plugin.context_action.text() == "Context Layers…"
        assert ContextDialog(fake_iface, QgsProject.instance()).windowTitle() == "Context Layers"
        plugin.set_store(None)
        assert not plugin.context_action.isEnabled()
        plugin.set_store(store)
        assert plugin.context_action.isEnabled()
    finally:
        plugin.unload()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        qgis_app.processEvents()


def test_missing_layers_keep_their_settings(qgis_app, fake_iface):
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context_settings import (BandSetting, BoreholeSetting,
                                                            LineLayerSetting)
    from groundwork_geophysics.ui.context_dialog import (ContextDialog, read_settings,
                                                        write_settings)

    prj = QgsProject()
    saved = ContextSettings(line_layers=[LineLayerSetting("gone_line", "name", checked=True)],
                            boreholes=[BoreholeSetting("gone_bh", "id", "z", "gone_log", "hid",
                                                      "t", "b", "lith")],
                            bands=[BandSetting("gone_band", "unit")], dem_layer_id="gone_dem")
    write_settings(prj, saved)
    dlg = ContextDialog(fake_iface, prj)
    assert "4" in dlg.note.text() or "5" in dlg.note.text()
    dlg.accept()
    assert read_settings(prj) == saved

    dlg = ContextDialog(fake_iface, prj)
    dlg.select_dem("")                                   # the user picks "None"
    dlg.accept()
    got = read_settings(prj)
    assert got.dem_layer_id == ""
    assert got.line_layers == saved.line_layers and got.boreholes == saved.boreholes
    assert got.bands == saved.bands


def test_context_dialog_is_non_modal_and_apply_redraws(qgis_app, fake_iface, store_with_model):
    from qgis.core import QgsProject
    from qgis.PyQt.QtCore import QCoreApplication, QEvent

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.section.crossing_lines import own_layer_ids
    from groundwork_geophysics.ui.project_actions import add_store_layers

    store = store_with_model[0]
    project = QgsProject.instance()
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    try:
        add_store_layers(store, project)
        plugin.set_store(store)
        plugin.edit_context()
        dlg = plugin._context_dialog
        assert dlg.isVisible() and not dlg.isModal()
        plugin.edit_context()
        assert plugin._context_dialog is dlg
        own = own_layer_ids(store, project)
        assert own and not own & set(dlg.lines.rows) and not own & set(dlg.point_rows)
        calls = []
        plugin.provider.on_change.append(lambda: calls.append(1))
        dlg.near_miss_spin.setValue(20)
        dlg.apply_button.click()
        assert plugin.provider.near_miss == 20
        assert calls == [1]
        assert dlg.isVisible()
        plugin.set_store(None)
        assert plugin._context_dialog is None
    finally:
        plugin.unload()
        project.removeAllMapLayers()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        qgis_app.processEvents()


def test_saved_entry_for_excluded_layer_is_not_stale(project, fake_iface):
    from groundwork_geophysics.core.context_settings import ContextSettings, LineLayerSetting
    from groundwork_geophysics.ui.context_dialog import (ContextDialog, read_settings,
                                                        write_settings)

    own = _line(project, "profiles")
    real = _line(project, "Roads")
    write_settings(project, ContextSettings(line_layers=[LineLayerSetting(own.id()),
                                                         LineLayerSetting(real.id())]))
    dlg = ContextDialog(fake_iface, project, exclude={own.id()})
    try:
        assert dlg.lines.stale_count() == 0
        dlg.apply()
        assert [s.layer_id for s in read_settings(project).line_layers] == [real.id()]
    finally:
        dlg.reject()


def test_group_slots_survive_a_failing_project(project, fake_iface, monkeypatch):
    from groundwork_geophysics.ui import crossing_rows
    from groundwork_geophysics.ui.context_dialog import ContextDialog

    dlg = ContextDialog(fake_iface, project)
    try:
        def boom(*_a, **_k):
            raise RuntimeError("boom")
        monkeypatch.setattr(crossing_rows, "candidate_line_layers", boom)
        monkeypatch.setattr(crossing_rows, "map_visible", boom)
        dlg.lines._layers_added([])                      # must not raise
        dlg.lines._layers_removed([])
        dlg.lines._follow_map()
    finally:
        monkeypatch.undo()
        dlg.reject()


def test_saved_entry_for_unavailable_layer_survives_apply(project, fake_iface):
    from qgis.core import QgsVectorLayer

    from groundwork_geophysics.core.context_settings import ContextSettings, LineLayerSetting
    from groundwork_geophysics.ui.context_dialog import (ContextDialog, read_settings,
                                                        write_settings)

    gone = QgsVectorLayer("does_not_exist_anywhere.shp", "Pipeline (drive offline)", "ogr")
    assert not gone.isValid()
    project.addMapLayer(gone)
    real = _line(project, "Roads")
    kept = LineLayerSetting(gone.id(), "voltage", "#123456", True, True)
    write_settings(project, ContextSettings(line_layers=[kept, LineLayerSetting(real.id())]))
    dlg = ContextDialog(fake_iface, project)
    try:
        assert gone.id() not in dlg.lines.rows and dlg.lines.stale_count() == 1
        dlg.apply()
        assert kept in read_settings(project).line_layers
    finally:
        dlg.reject()


def test_point_row_depth_combo_saves(project, fake_iface):
    from qgis.core import QgsVectorLayer

    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings

    pts = QgsVectorLayer("Point?crs=EPSG:25832&field=name:string&field=Teufe:double",
                         "Holes", "memory")
    project.addMapLayer(pts)
    dlg = ContextDialog(fake_iface, project)
    try:
        row = dlg.point_rows[pts.id()]
        assert [row.depth.itemData(i) for i in range(row.depth.count())] == ["", "Teufe"]
        row.check.setChecked(True)
        row.depth.setCurrentIndex(row.depth.findData("Teufe"))
        dlg.apply()
        assert read_settings(project).point_layers[0].depth_field == "Teufe"
        dlg2 = ContextDialog(fake_iface, project)
        assert dlg2.point_rows[pts.id()].depth.currentData() == "Teufe"
        dlg2.reject()
    finally:
        dlg.reject()


def _bh_layers(project):
    from qgis.core import QgsVectorLayer
    a = QgsVectorLayer("Point?crs=EPSG:25832&field=id:string&field=z:double&field=td:double",
                       "Cores", "memory")
    b = QgsVectorLayer("Point?crs=EPSG:25832&field=name:string", "State boreholes", "memory")
    logs = QgsVectorLayer("None?field=hole:string&field=top:double&field=bot:double"
                          "&field=lith:string", "Logs", "memory")
    curves = QgsVectorLayer("None?field=hole:string&field=d:double&field=gr:double"
                            "&field=cond:double", "Curves", "memory")
    for lyr in (a, b, logs, curves):
        project.addMapLayer(lyr)
    return a, b, logs, curves


def test_dialog_round_trips_two_entries(project, fake_iface):
    from groundwork_geophysics.core.context_settings import (BoreholeSetting, CurveField,
                                                            CurveTableSetting)
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings, write_settings
    a, b, logs, curves = _bh_layers(project)
    saved = ContextSettings(boreholes=[
        BoreholeSetting(a.id(), "id", "z", logs.id(), "hole", "top", "bot", "lith",
                        total_depth_field="td", column_px=20, opacity=0.5, layer_text=True,
                        section_curves=[f"{curves.id()}:gr"],
                        curve_tables=[CurveTableSetting(curves.id(), "hole", "d",
                                                        [CurveField("gr", "API")])]),
        BoreholeSetting(b.id(), "name")])
    write_settings(project, saved)
    dlg = ContextDialog(fake_iface, project)
    assert dlg.boreholes.count() == 2
    assert dlg.settings().boreholes == saved.boreholes
    dlg.accept()
    assert read_settings(project).boreholes == saved.boreholes


def test_existing_single_borehole_project_opens_as_one_entry(project, fake_iface):
    from groundwork_geophysics.core.context_settings import BoreholeSetting
    from groundwork_geophysics.ui.context_dialog import ContextDialog, write_settings
    a, _b, logs, _c = _bh_layers(project)
    write_settings(project, ContextSettings(boreholes=[BoreholeSetting(
        a.id(), "id", "z", logs.id(), "hole", "top", "bot", "lith")]))
    dlg = ContextDialog(fake_iface, project)
    assert dlg.boreholes.count() == 1
    assert dlg.borehole.setting().log_layer_id == logs.id()


def test_add_and_remove_entries(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    a, b, _logs, _c = _bh_layers(project)
    dlg = ContextDialog(fake_iface, project)
    assert dlg.boreholes.count() == 1                    # one empty entry to fill in
    dlg.borehole.set_layer(a.id())
    dlg.boreholes.add_entry()
    dlg.borehole.set_layer(b.id())
    assert [e.layer_id for e in dlg.settings().boreholes] == [a.id(), b.id()]
    dlg.boreholes.remove_current()
    assert [e.layer_id for e in dlg.settings().boreholes] == [a.id()]


def test_curve_table_editor_returns_checked_fields_with_units(project, qgis_app):
    from groundwork_geophysics.core.context_settings import CurveField, CurveTableSetting
    from groundwork_geophysics.ui.borehole_mapping import CurveTableEditor
    _a, _b, _logs, curves = _bh_layers(project)
    ed = CurveTableEditor(project, [curves])
    ed.set_layer(curves.id())
    ed.set_fields("hole", "d")
    ed.check_curve("cond", unit="mS/m")
    assert ed.setting() == CurveTableSetting(curves.id(), "hole", "d",
                                             [CurveField("cond", "mS/m")])
    assert ed.table.columnCount() == 2                   # curve, unit (look: in the viewer)


def test_section_look_is_kept_but_not_edited_here(project, fake_iface):
    """How the section draws boreholes is set in the borehole viewer; Context Layers… keeps
    those settings unchanged on OK and has no switches for them."""
    from groundwork_geophysics.core.context_settings import (BoreholeSetting, CurveField,
                                                            CurveTableSetting)
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings, write_settings
    a, _b, logs, c = _bh_layers(project)
    write_settings(project, ContextSettings(boreholes=[BoreholeSetting(
        a.id(), "id", "z", logs.id(), "hole", "top", "bot", "lith", column_px=24,
        opacity=0.6, layer_text=True, section_curves=[f"{c.id()}:gr"],
        curve_tables=[CurveTableSetting(c.id(), "hole", "d", [CurveField("gr", "API")])])]))
    dlg = ContextDialog(fake_iface, project)
    assert not hasattr(dlg.borehole, "column_spin") and not hasattr(dlg.borehole, "text_check")
    dlg.borehole.set_total_depth("td")
    dlg.accept()
    e = read_settings(project).boreholes[0]
    assert (e.column_px, e.opacity, e.layer_text, e.section_curves) == (
        24, 0.6, True, [f"{c.id()}:gr"])
    assert e.total_depth_field == "td"


def test_style_button_disabled_without_interval_table(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    a, _b, logs, _c = _bh_layers(project)
    dlg = ContextDialog(fake_iface, project)
    dlg.borehole.set_layer(a.id())
    assert not dlg.borehole.style_button.isEnabled()
    dlg.borehole.set_log_layer(logs.id())
    assert dlg.borehole.style_button.isEnabled()



def test_open_dialog_does_not_undo_the_viewers_look(project, fake_iface):
    """I2: the viewer writes the look while Context Layers… is open; Apply/OK keeps it."""
    from groundwork_geophysics.core.context_settings import BoreholeSetting
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings, write_settings
    a, _b, logs, _c = _bh_layers(project)
    write_settings(project, ContextSettings(boreholes=[BoreholeSetting(
        a.id(), "id", "z", logs.id(), "hole", "top", "bot", "lith")]))
    dlg = ContextDialog(fake_iface, project)
    s = read_settings(project)                       # the viewer changes the look meanwhile
    s.boreholes[0].column_px, s.boreholes[0].layer_text = 30, True
    write_settings(project, s)
    dlg.accept()
    e = read_settings(project).boreholes[0]
    assert (e.column_px, e.layer_text) == (30, True)


def _strip_world(project):
    from qgis.core import QgsVectorLayer
    geo = QgsVectorLayer("Polygon?crs=EPSG:25832&field=unit:string&field=age:string",
                         "Geology", "memory")
    soil = QgsVectorLayer("Polygon?crs=EPSG:25832&field=type:string", "Soil", "memory")
    project.addMapLayer(geo)
    project.addMapLayer(soil)
    return geo, soil


def test_strip_rows_round_trip(project, fake_iface):
    from groundwork_geophysics.core.context_settings import BandSetting
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings
    geo, soil = _strip_world(project)
    saved = [BandSetting(geo.id(), "age", "Geology", True), BandSetting(soil.id(), "type", "", False)]
    first = ContextSettings(bands=list(saved))
    from groundwork_geophysics.ui.context_dialog import write_settings
    write_settings(project, first)
    dlg = ContextDialog(fake_iface, project)
    assert dlg.strips.settings() == saved
    dlg.apply()
    assert read_settings(project).bands == saved          # Apply drops nothing
    dlg.strips.move_row(0, 1)
    assert [b.layer_id for b in dlg.strips.settings()] == [soil.id(), geo.id()]
    assert dlg.strips.settings()[1].title == "Geology"
    assert [r.field.currentData() for r in dlg.strips.rows] == ["type", "age"]
    assert [r.title.placeholderText() for r in dlg.strips.rows] == ["Soil", "Geology"]
    dlg.strips.move_row(0, -1)                            # the first row cannot go up
    assert [b.layer_id for b in dlg.strips.settings()] == [soil.id(), geo.id()]
    assert [r.field.currentData() for r in dlg.strips.rows] == ["type", "age"]
    assert [r.title.placeholderText() for r in dlg.strips.rows] == ["Soil", "Geology"]
    dlg.close()


def test_added_row_starts_on_the_first_field(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    _strip_world(project)
    dlg = ContextDialog(fake_iface, project)
    dlg.strips.add_row()
    assert dlg.strips.settings()[0].label_field != ""
    dlg.close()


def test_add_after_a_polygon_layer_is_removed(project, fake_iface):
    """The dialog is non-modal: a layer removed from the project is no longer offered, and
    Add raises nothing."""
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    geo, soil = _strip_world(project)
    dlg = ContextDialog(fake_iface, project)
    project.removeMapLayer(geo.id())
    project.removeMapLayer(soil.id())
    dlg.strips.add_row()                                   # nothing left to add: no error
    assert dlg.strips.rows == [] and not dlg.strips.add_button.isEnabled()
    dlg.close()


def test_add_offers_only_the_layers_still_in_the_project(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    geo, soil = _strip_world(project)
    dlg = ContextDialog(fake_iface, project)
    project.removeMapLayer(geo.id())
    dlg.strips.add_row()
    row = dlg.strips.rows[0]
    assert [row.layer.itemData(i) for i in range(row.layer.count())] == [soil.id()]
    dlg.close()


def test_missing_layer_row_is_kept(project, fake_iface):
    from groundwork_geophysics.core.context_settings import BandSetting
    from groundwork_geophysics.ui.context_dialog import (ContextDialog, read_settings,
                                                        write_settings)
    geo, _soil = _strip_world(project)
    gone = BandSetting("gone-id", "kind", "Old", False)
    saved = [gone, BandSetting(geo.id(), "unit", "", True)]
    write_settings(project, ContextSettings(bands=list(saved)))
    dlg = ContextDialog(fake_iface, project)
    assert dlg.strips.rows[0].is_missing() and not dlg.strips.rows[1].is_missing()
    assert "1 saved layer(s)" in dlg.note.text()
    dlg.apply()
    assert read_settings(project).bands == saved
    dlg.close()


def test_add_and_remove(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    geo, _soil = _strip_world(project)
    dlg = ContextDialog(fake_iface, project)
    strips = dlg.strips
    assert strips.settings() == [] and not strips.remove_button.isEnabled()
    strips.add_row()
    strips.add_row()
    row = strips.rows[0]
    assert row.layer_id() == geo.id() and row.title.text() == "" and row.show.isChecked()
    assert row.title.placeholderText() == "Geology"
    assert len(strips.settings()) == 2
    assert strips.current == 1 and not strips.down_button.isEnabled()
    assert strips.up_button.isEnabled()
    strips.rows[0].title.setText("first")
    strips.current = 1
    strips.remove_row(1)
    assert [b.title for b in strips.settings()] == ["first"]
    assert not strips.up_button.isEnabled() and not strips.down_button.isEnabled()
    dlg.close()


def test_clicking_a_row_selects_it(project, fake_iface):
    from qgis.PyQt.QtCore import QEvent
    from qgis.PyQt.QtGui import QFocusEvent
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QApplication
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    _strip_world(project)
    dlg = ContextDialog(fake_iface, project)
    dlg.strips.add_row()
    dlg.strips.add_row()
    assert dlg.strips.current == 1
    QApplication.sendEvent(dlg.strips.rows[0].title,
                           QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason))
    assert dlg.strips.current == 0
    dlg.close()


def test_soundings_tab_after_boreholes(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    dlg = ContextDialog(fake_iface, project)
    try:
        texts = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
        assert texts.index("Soundings") == texts.index("Boreholes") + 1
        assert dlg.settings().soundings == []
    finally:
        dlg.reject()
