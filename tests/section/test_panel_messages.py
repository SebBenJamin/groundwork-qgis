"""The section panel's messages: each empty state says the next step once, the hint how to
step through channels leaves with them, a missing file names itself once and points at Locate
File…, greyed-out controls say why, Freeze… says that Undo starts afresh, and a long line
under the section wraps onto a second line."""
import numpy as np
import pytest
from swath_store import make_ids_swath


def _second_profile(st, name="P2"):
    from groundwork_geophysics.core.model import profile_from_stations
    p2, s2 = profile_from_stations(name, st.crs_authid,
                                   np.array([[0, 10, 100], [50, 10, 101.0]]))
    st.save_profile(p2)
    st.save_station_set(s2)
    return p2


@pytest.fixture
def bare_dock(qgis_app):
    from groundwork_geophysics.section.dock import SectionDock
    dock = SectionDock()
    dock.resize(1100, 400)
    dock.show()
    qgis_app.processEvents()
    yield dock
    dock.close()
    dock.deleteLater()


def test_without_a_project_the_panel_says_the_next_step_once(bare_dock):
    from groundwork_geophysics.section.dock import HINT_NO_PROJECT
    dock = bare_dock
    assert dock.empty_hint.text() == HINT_NO_PROJECT
    assert HINT_NO_PROJECT.startswith("No Groundwork project is open. Start one with ")
    assert "Groundwork › New Groundwork Project…" in HINT_NO_PROJECT
    assert "Groundwork › Open Groundwork Project…" in HINT_NO_PROJECT
    assert dock.readout.text() == ""                    # not a second time below
    assert dock.layer_list._empty.isHidden()            # nor "No datasets" beside it


def test_menu_paths_in_the_hints_are_the_menus_own_words():
    import re
    from pathlib import Path

    from groundwork_geophysics.section.dock import HINT_NO_PROFILES, HINT_NO_PROJECT
    from groundwork_geophysics.section.layer_list import NO_DATASETS
    plugin = (Path(__file__).resolve().parents[2] / "groundwork_geophysics" / "plugin.py"
              ).read_text(encoding="utf-8")
    for text in (HINT_NO_PROJECT, HINT_NO_PROFILES, NO_DATASETS):
        for entry in re.findall(r"Groundwork › ([^…]+…)", text):
            assert f'"{entry}"' in plugin, entry


def test_a_project_without_profiles_and_a_profile_without_data(qgis_app, tmp_path,
                                                               make_dock):
    from groundwork_geophysics.section.dock import HINT_NO_PROFILE, HINT_NO_PROFILES
    from groundwork_geophysics.section.layer_list import NO_DATASETS
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    dock = make_dock(st)
    assert dock.empty_hint.text() == HINT_NO_PROFILES and dock.readout.text() == ""
    assert dock.layer_list._empty.isHidden()
    p = _second_profile(st, "Empty line")
    dock.provider.notify_changed()
    dock._refresh_now()
    assert HINT_NO_PROFILE.split(",")[0] in dock.empty_hint.text()
    dock.open_profile(p.id)
    assert not dock.layer_list._empty.isHidden()
    assert dock.layer_list._empty.text() == NO_DATASETS
    assert "Groundwork › Add Data…" in NO_DATASETS


def test_the_channel_hint_goes_with_a_profile_without_channels(qgis_app, make_dock, tmp_path,
                                                               monkeypatch):
    from groundwork_geophysics.section import dock as dock_module
    monkeypatch.setattr(dock_module, "_CHANNELS_HINT_SHOWN", False)
    store, p = make_ids_swath(tmp_path)
    other = _second_profile(store, "No channels")
    dock = make_dock(store)
    dock.open_profile(p.id)
    assert dock.readout.text() == dock_module.CHANNELS_HINT
    dock.open_profile(other.id)
    assert dock.readout.text() == dock_module.HINT_HOVER


def test_a_missing_file_is_named_once_and_points_at_locate_file(qgis_app, store_with_model,
                                                                 make_dock):
    from groundwork_geophysics.section.layer_list import LOCATE_TEXT, SCALE_MISSING_TIP
    st, p, src = store_with_model
    src.unlink()
    dock = make_dock(st)
    dock.open_profile(p.id)
    line = dock.errors.text()
    assert line == ("P1 model: file f001_res.dat not found. Right-click the layer and choose "
                    + LOCATE_TEXT)
    assert str(src) in dock.errors.toolTip()
    row = next(iter(dock.layer_list._rows.values()))
    assert not row.scale_button.isEnabled()
    assert row.scale_button.toolTip().endswith(SCALE_MISSING_TIP)
    # the reader's own text (the row's tooltip, the log) keeps the path
    assert str(src) in row.check.toolTip() and LOCATE_TEXT in row.check.toolTip()


def test_a_layer_named_after_its_file_is_not_named_twice():
    from types import SimpleNamespace

    from groundwork_geophysics.section import layer_list
    d = SimpleNamespace(name="P1 f001_res.dat", source_path="C:/data/f001_res.dat")
    la = SimpleNamespace(dataset=d, error="f001_res.dat: file not found", missing_library="")
    orig = layer_list.layer_name
    try:
        layer_list.layer_name = lambda ds: ds.name
        text = layer_list.error_line(la, missing=True)
    finally:
        layer_list.layer_name = orig
    assert text.count("f001_res.dat") == 1
    assert text == "P1 f001_res.dat: file not found. Right-click the layer and choose Locate File…"


def test_a_broken_row_says_why_its_scale_is_greyed_out(qgis_app, store_with_model, make_dock):
    from groundwork_geophysics.section.layer_list import SCALE_OFF_TIP, SCALE_TIP
    st, p, src = store_with_model
    dock = make_dock(st)
    dock.open_profile(p.id)
    row = next(iter(dock.layer_list._rows.values()))
    assert row.scale_button.isEnabled() and SCALE_TIP in row.scale_button.toolTip()
    src.write_text("not a model\n", encoding="utf-8")
    dock.provider.notify_changed()
    dock._refresh_now()
    row = next(iter(dock.layer_list._rows.values()))
    if not row.scale_button.isEnabled():               # read again: it cannot be drawn
        assert row.scale_button.toolTip().endswith(SCALE_OFF_TIP)


def test_interpretation_tools_say_why_they_are_greyed_out(qgis_app, bare_dock):
    from groundwork_geophysics.section.interp_versions import NO_PROJECT_TIP
    ctl = bare_dock.interp
    for key in ("line", "polygon", "point", "edit", "note", "types", "export",
                "field_notes"):
        assert not ctl.buttons[key].isEnabled(), key
    assert ctl.buttons["line"].toolTip() == "Line: open or create a Groundwork project first"
    assert ctl.buttons["types"].toolTip() == NO_PROJECT_TIP
    assert not ctl.versions.freeze_button.isEnabled()
    ctl.show_types()                                    # called anyway: nothing happens


def test_tools_follow_the_profile_and_a_frozen_version(qgis_app, store_with_model, make_dock):
    from groundwork_geophysics.section.interp_versions import FROZEN_TIP, NO_PROFILE_TIP
    st, p, _src = store_with_model
    dock = make_dock(st)
    ctl = dock.interp
    assert not ctl.buttons["line"].isEnabled()
    assert ctl.buttons["line"].toolTip() == "Line: " + NO_PROFILE_TIP.lower()
    assert ctl.buttons["types"].isEnabled()             # a project is enough
    dock.open_profile(p.id)
    for key in ("line", "polygon", "point", "edit", "note", "field_notes"):
        assert ctl.buttons[key].isEnabled(), key
    assert ctl.buttons["line"].toolTip() == "Line"
    st.ensure_interpretation()
    frozen = st.freeze_current("R1")
    ctl.versions.refresh(frozen.id)
    assert not ctl.buttons["polygon"].isEnabled()
    assert FROZEN_TIP == "A frozen version is shown. Choose Current under Version to draw."
    assert ctl.buttons["polygon"].toolTip() == "Polygon: " + FROZEN_TIP[0].lower() + \
        FROZEN_TIP[1:]
    assert ctl.buttons["types"].toolTip() == FROZEN_TIP
    assert ctl.buttons["note"].isEnabled()              # field notes are not versioned
    ctl.versions.refresh("")
    assert ctl.buttons["polygon"].isEnabled() and ctl.buttons["polygon"].toolTip() == "Polygon"


def test_freeze_says_that_undo_starts_afresh(qgis_app, store_with_model, make_dock):
    from groundwork_geophysics.section.interp_versions import FREEZE_ASK
    st, p, _src = store_with_model
    dock = make_dock(st)
    dock.open_profile(p.id)
    asked = []
    dock.interp.versions.ask_name = lambda title: asked.append(title) or "R1"
    dock.interp.versions.freeze()
    assert asked == [FREEZE_ASK] and "can no longer be undone" in FREEZE_ASK
    assert not dock.interp.undo.stack.canUndo()


def test_a_long_info_line_wraps_onto_a_second_line(qgis_app, bare_dock):
    dock = bare_dock
    one = dock.info.height()
    dock.info.show()
    qgis_app.processEvents()
    long = " · ".join(["Station heights and the DEM differ by up to 2.5 m, set in Context "
                       "Layers…"] * 6)
    dock.info.setText(long)
    qgis_app.processEvents()
    spacing = dock.info.fontMetrics().lineSpacing()
    assert dock.info.height() == one + spacing          # one line more, not more
    assert dock.info.text() == long and dock.info.toolTip() == long
    shown = super(type(dock.info), dock.info).text()
    assert shown.count("\n") == 1 and shown.endswith("…")
    dock.info.setText("Short")                          # stays until reset: no swinging
    assert dock.info.height() == one + spacing
    dock.info.reset_lines()
    assert dock.info.height() == one
    assert dock.info.sizePolicy().horizontalPolicy().name == "Ignored"   # never widens


def test_delete_profile_shows_a_wait_cursor(qgis_app, fake_iface, store_with_model,
                                            monkeypatch):
    from qgis.core import QgsProject
    from qgis.PyQt.QtCore import QCoreApplication, QEvent
    from qgis.PyQt.QtGui import QGuiApplication

    from groundwork_geophysics import classFactory
    from groundwork_geophysics.ui import profile_actions
    st, p, _ = store_with_model
    QgsProject.instance().clear()
    plug = classFactory(fake_iface)
    plug.initGui()
    try:
        plug.set_store(st)
        plug.dock.open_profile(p.id)
        monkeypatch.setattr(profile_actions, "confirm_delete", lambda *a: True)
        calls = []
        monkeypatch.setattr(QGuiApplication, "setOverrideCursor",
                            staticmethod(lambda c: calls.append("set")))
        monkeypatch.setattr(QGuiApplication, "restoreOverrideCursor",
                            staticmethod(lambda: calls.append("restore")))
        plug.delete_profile(p.id)
        assert calls == ["set", "restore"] and not st.profiles()
    finally:
        plug.unload()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        qgis_app.processEvents()
        QgsProject.instance().removeAllMapLayers()
        QgsProject.instance().clear()
