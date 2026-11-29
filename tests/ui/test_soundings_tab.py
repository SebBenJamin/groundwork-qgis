"""The Soundings tab of Context Layers…: entries of a soundings layer and its layer table, how
the section draws them, and Import Soundings… under the list."""
import pytest

from tests.sounding_files import workbench_xyz


@pytest.fixture
def project(qgis_app):
    from qgis.core import QgsProject
    proj = QgsProject.instance()
    proj.clear()
    yield proj
    proj.removeAllMapLayers()
    proj.clear()


def _layers(project):
    from qgis.core import QgsVectorLayer
    points = QgsVectorLayer("Point?crs=EPSG:25832&field=id:string&field=name:string"
                            "&field=elevation:double&field=doi:double&field=residual:double",
                            "My soundings", "memory")
    table = QgsVectorLayer("None?field=id:string&field=top:double&field=bottom:double"
                           "&field=resistivity:double", "My sounding layers", "memory")
    for layer in (points, table):
        project.addMapLayer(layer)
    return points, table


def _entry(points, table, **kw):
    from groundwork_geophysics.core.context_settings import SoundingSetting
    base = dict(id_field="id", name_field="name", elevation_field="elevation",
                doi_field="doi", residual_field="residual", log_layer_id=table.id(),
                log_id_field="id", top_field="top", bottom_field="bottom",
                value_field="resistivity", method="ves", distance=60.0, column_px=24,
                opacity=0.6, layer_text=True, colour="style", draw_to="depth",
                draw_depth=120.0, curve=True)
    base.update(kw)
    return SoundingSetting(points.id(), **base)


def _tab(project, store=lambda: None):
    from groundwork_geophysics.ui.soundings_tab import SoundingsTab
    return SoundingsTab(project, store=store)


def test_entries_come_back_unchanged(project):
    from groundwork_geophysics.core.context_settings import SoundingSetting
    points, table = _layers(project)
    gone = SoundingSetting("gone", "id", log_layer_id="gone too", method="TEM", distance=5.0)
    entries = [_entry(points, table), _entry(points, table, method="Typed", colour="section",
                                             draw_to="auto", residual_field=""), gone]
    tab = _tab(project)
    tab.load(entries)
    assert tab.list.count() == 3 and tab.missing_count() == 2
    assert tab.entries() == entries


def test_the_empty_state_says_what_to_do(project):
    from groundwork_geophysics.ui.soundings_tab import EMPTY_TEXT
    tab = _tab(project)
    tab.load([])
    assert EMPTY_TEXT == ("No soundings yet. Import result files, or add an entry for layers "
                          "you already have.")
    assert tab.empty_label.text() == EMPTY_TEXT and not tab.empty_label.isHidden()
    assert tab.list.count() == 0 and tab.entries() == []
    tab.add_entry()
    assert tab.empty_label.isHidden() and tab.list.count() == 1
    tab.remove_current()
    assert not tab.empty_label.isHidden()


def test_a_new_entry_from_the_users_layers(project):
    points, table = _layers(project)
    tab = _tab(project)
    group = tab.add_entry()
    group.layer_combo.setCurrentIndex(group.layer_combo.findData(points.id()))
    group.log_combo.setCurrentIndex(group.log_combo.findData(table.id()))
    group.method_combo.setCurrentText("TEM")
    (got,) = tab.entries()
    assert got.layer_id == points.id() and got.log_layer_id == table.id()
    assert (got.id_field, got.top_field, got.value_field) == ("id", "top", "resistivity")
    assert got.method == "tem" and tab.list.item(0).text() == "My soundings"
    assert group.elevation_combo.itemText(0) == "None (from the elevation model)"


def test_disabled_controls_say_why(project):
    points, table = _layers(project)
    tab = _tab(project)
    group = tab.add_entry()
    assert not group.style_button.isEnabled() and group.style_button.toolTip()
    assert not group.depth_spin.isEnabled() and group.depth_spin.toolTip()
    group.draw_combo.setCurrentIndex(group.draw_combo.findData("depth"))
    assert group.depth_spin.isEnabled()
    assert not tab.import_button.isEnabled()
    assert tab.import_button.toolTip() == "Open or create a Groundwork project first: the " \
                                          "soundings are kept in it"


def test_import_soundings_adds_an_entry(project, tmp_path, monkeypatch, fake_iface):
    from qgis.PyQt.QtWidgets import QDialog, QFileDialog

    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings
    from groundwork_geophysics.ui.project_actions import new_store
    from groundwork_geophysics.ui.soundings_import_dialog import SoundingsImportDialog
    st = new_store(tmp_path / "w.gpkg", "EPSG:25832", project)
    path = workbench_xyz(tmp_path / "s.xyz", n_soundings=3)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda *a, **k: ([str(path)], "")))
    monkeypatch.setattr(SoundingsImportDialog, "exec",
                        lambda self: QDialog.DialogCode.Accepted)
    dlg = ContextDialog(fake_iface, project, store=lambda: st)
    applied = []
    dlg.applied.connect(lambda: applied.append(True))
    try:
        dlg.buffer_spin.setValue(33.0)
        tab = dlg.soundings
        assert tab.import_button.isEnabled()
        result = tab.import_soundings()
        assert result is not None and result.imported == 3
        assert tab.list.count() == 1 and tab.list.item(0).text() == "TEM soundings"
        saved = read_settings(project).soundings       # kept at once, as the import is
        assert saved == tab.entries() and saved[0].distance == 33.0
        assert applied
        texts = [w.text() for w in fake_iface.messageBar().items()]
        assert any("3 soundings on 1 line imported." in t for t in texts)
    finally:
        dlg.reject()


def test_the_context_dialog_keeps_its_soundings(project, fake_iface):
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings, \
        write_settings
    points, table = _layers(project)
    settings = read_settings(project)
    settings.soundings = [_entry(points, table)]
    write_settings(project, settings)
    dlg = ContextDialog(fake_iface, project)
    try:
        assert dlg.settings().soundings == settings.soundings
        dlg.apply()
        assert read_settings(project).soundings == settings.soundings
    finally:
        dlg.reject()


def test_the_tab_fits_the_dialog(project, fake_iface):
    from qgis.PyQt.QtCore import QRect

    from groundwork_geophysics.ui.context_dialog import ContextDialog, initial_size
    points, table = _layers(project)
    dlg = ContextDialog(fake_iface, project)
    try:
        dlg.soundings.load([_entry(points, table)])
        index = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())].index("Soundings")
        page = dlg.tabs.widget(index).widget()
        for screen in (QRect(0, 0, 1366, 728), QRect(0, 0, 1280, 650)):
            size = initial_size(screen)
            assert size.height() <= 580
            assert page.minimumSizeHint().width() <= size.width() - 40   # no sideways scroll
    finally:
        dlg.reject()


def test_hig_rules_in_the_tab(project):
    from tests.ui.test_hig_strings import collect, problems
    points, table = _layers(project)
    tab = _tab(project)
    tab.load([_entry(points, table)])
    assert not problems(collect(tab), "Soundings tab")
    tab.load([])
    assert not problems(collect(tab), "Soundings tab, empty")
