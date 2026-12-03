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
    assert got.method == "tem" and tab.list.item(0).text() == "TEM · My soundings"
    assert group.elevation_combo.itemText(0) == ("None (elevation model, or the section's "
                                                 "ground line)")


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


def test_the_entrys_own_search_distance_is_told_apart(project, fake_iface):
    from qgis.PyQt.QtWidgets import QLabel

    from groundwork_geophysics.ui.context_dialog import ContextDialog
    from groundwork_geophysics.ui.soundings_tab import DISTANCE_TIP
    points, table = _layers(project)
    dlg = ContextDialog(fake_iface, project)
    try:
        dlg.soundings.load([_entry(points, table)])
        texts = [lab.text() for lab in dlg.findChildren(QLabel)]
        assert texts.count("Search distance for these soundings") == 1
        assert "Search distance from the line" not in texts
        assert texts.count("Search distance from the line (m)") == 1      # points, boreholes
        assert dlg.soundings.groups[0].distance_spin.toolTip() == DISTANCE_TIP == (
            "Used for these soundings instead of the search distance below, which applies to "
            "points and boreholes.")
    finally:
        dlg.reject()


def test_the_list_and_its_buttons_stay_in_view(project, fake_iface):
    """Only the entry scrolls: the tab never makes the whole page scroll."""
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    points, table = _layers(project)
    dlg = ContextDialog(fake_iface, project)
    try:
        dlg.soundings.load([_entry(points, table)])
        index = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())].index("Soundings")
        page = dlg.tabs.widget(index).widget()
        assert page.minimumSizeHint().height() < 360          # fits a 520 px tall dialog
        assert dlg.soundings.form_scroll.widget() is dlg.soundings.stack
    finally:
        dlg.reject()


def _import_into(dlg, tmp_path, monkeypatch, name="s.xyz", n_layers=4):
    from qgis.PyQt.QtWidgets import QDialog, QFileDialog

    from groundwork_geophysics.ui.soundings_import_dialog import SoundingsImportDialog
    path = workbench_xyz(tmp_path / name, n_soundings=2, n_layers=n_layers)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda *a, **k: ([str(path)], "")))
    monkeypatch.setattr(SoundingsImportDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    return dlg.soundings.import_soundings()


@pytest.fixture
def saved_entry(project, tmp_path):
    from groundwork_geophysics.ui.context_dialog import read_settings, write_settings
    from groundwork_geophysics.ui.project_actions import new_store
    st = new_store(tmp_path / "w.gpkg", "EPSG:25832", project)
    points, table = _layers(project)
    settings = read_settings(project)
    settings.soundings = [_entry(points, table, distance=60.0)]
    write_settings(project, settings)
    return st, settings.soundings[0]


def test_an_import_does_not_save_a_pending_removal(project, tmp_path, monkeypatch, fake_iface,
                                                   saved_entry):
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings
    st, entry = saved_entry
    dlg = ContextDialog(fake_iface, project, store=lambda: st)
    dlg.soundings.remove_current()                              # not applied
    result = _import_into(dlg, tmp_path, monkeypatch)
    assert [s.layer_id for s in dlg.soundings.entries()] == [result.setting.layer_id]
    dlg.reject()
    assert read_settings(project).soundings == [entry, result.setting]


def test_an_import_does_not_save_a_pending_edit(project, tmp_path, monkeypatch, fake_iface,
                                                saved_entry):
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings
    st, entry = saved_entry
    dlg = ContextDialog(fake_iface, project, store=lambda: st)
    dlg.soundings.groups[0].distance_spin.setValue(5.0)        # not applied
    _import_into(dlg, tmp_path, monkeypatch)
    assert dlg.soundings.entries()[0].distance == 5.0           # still shown, for OK
    dlg.reject()
    saved = read_settings(project).soundings
    assert saved[0] == entry and saved[0].distance == 60.0 and len(saved) == 2


def test_adding_to_an_entry_saves_nothing_new(project, tmp_path, monkeypatch, fake_iface,
                                              saved_entry):
    from groundwork_geophysics.ui.context_dialog import ContextDialog, read_settings
    from groundwork_geophysics.ui.soundings_import_dialog import SoundingsImportDialog
    st, _saved = saved_entry
    dlg = ContextDialog(fake_iface, project, store=lambda: st)
    first = _import_into(dlg, tmp_path, monkeypatch, "a.xyz")
    before = read_settings(project).soundings
    plan = SoundingsImportDialog.plan
    monkeypatch.setattr(SoundingsImportDialog, "plan",
                        lambda self: _with_append(plan(self), first.entry))
    second = _import_into(dlg, tmp_path, monkeypatch, "b.xyz", n_layers=5)  # not the same
    assert second.entry == first.entry and second.imported == 2
    assert read_settings(project).soundings == before
    dlg.reject()


def _with_append(plan, index):
    plan.append_to = index
    return plan


def test_a_hand_added_entry_starts_without_a_method_and_hides_the_bottom_field(project):
    tab = _tab(project)
    group = tab.add_entry()
    assert group.method_combo.currentText() == "" and tab.list.item(0).text() == "(new entry)"
    assert group.bottom_combo.isHidden() or not group.bottom_combo.isVisibleTo(group)
    group.method_combo.setEditText("VES")
    assert tab.list.item(0).text() == "VES · (new entry)"


@pytest.mark.parametrize("width", [640, 720])
def test_the_entry_never_scrolls_sideways(project, tmp_path, fake_iface, width):
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QApplication

    from groundwork_geophysics.ui.context_dialog import ContextDialog
    points, table = _layers(project)
    old = QApplication.font()
    QApplication.setFont(QFont("Segoe UI", 9))          # as on Windows
    try:
        dlg = ContextDialog(fake_iface, project)
        group = dlg.soundings.add_entry()
        group.layer_combo.setCurrentIndex(group.layer_combo.findData(points.id()))
        dlg.tabs.setCurrentIndex(3)
        dlg.resize(width, 580)
        dlg.show()
        QApplication.processEvents()
        assert dlg.soundings.form_scroll.horizontalScrollBar().maximum() == 0
        style = group.style_button
        assert style.width() >= style.sizeHint().width()  # its whole text
        draw = group.draw_combo                           # "Depth of investigation" whole
        assert draw.width() >= draw.sizeHint().width()
        assert draw.fontMetrics().horizontalAdvance("Depth of investigation") < draw.width()
        dlg.reject()
    finally:
        QApplication.setFont(old)


def test_a_failed_import_leaves_the_dialog_open_with_its_choices(project, tmp_path,
                                                                 monkeypatch, fake_iface):
    from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QMessageBox

    from groundwork_geophysics.ui.context_dialog import ContextDialog
    from groundwork_geophysics.ui.project_actions import new_store
    from groundwork_geophysics.ui.soundings_import_dialog import SoundingsImportDialog
    st = new_store(tmp_path / "w.gpkg", "EPSG:25832", project)
    path = workbench_xyz(tmp_path / "s.xyz", n_soundings=2)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda *a, **k: ([str(path)], "")))
    shown, warned = [], []
    answers = iter([QDialog.DialogCode.Accepted, QDialog.DialogCode.Rejected])

    def exec_(self):
        shown.append((self, self.method_combo.currentText()))
        if len(shown) == 1:
            self.method_combo.setEditText("NMR")              # a choice the user made
        return next(answers)
    monkeypatch.setattr(SoundingsImportDialog, "exec", exec_)
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warned.append(a[2])))

    def fail(*_a, **_k):
        raise ValueError("The disk is full.")
    monkeypatch.setattr("groundwork_geophysics.ui.soundings_import.run_import", fail)
    dlg = ContextDialog(fake_iface, project, store=lambda: st)
    try:
        assert dlg.soundings.import_soundings() is None
        assert warned == ["The disk is full."]
        assert len(shown) == 2 and shown[0][0] is shown[1][0]       # the same dialog again
        assert shown[1][1] == "NMR"                                  # with its choices
    finally:
        dlg.reject()


def test_a_failure_after_the_soundings_were_written_does_not_offer_a_retry(project, tmp_path,
                                                                            monkeypatch,
                                                                            fake_iface):
    # a retry would write a second pair of tables: the message, and the dialog closes
    from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QMessageBox

    from groundwork_geophysics.ui.context_dialog import ContextDialog
    from groundwork_geophysics.ui.project_actions import new_store
    from groundwork_geophysics.ui.soundings_import import WrittenError
    from groundwork_geophysics.ui.soundings_import_dialog import SoundingsImportDialog
    st = new_store(tmp_path / "w.gpkg", "EPSG:25832", project)
    path = workbench_xyz(tmp_path / "s.xyz", n_soundings=2)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda *a, **k: ([str(path)], "")))
    shown, warned = [], []
    monkeypatch.setattr(SoundingsImportDialog, "exec",
                        lambda self: shown.append(1) or QDialog.DialogCode.Accepted)
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warned.append(a[2])))

    def fail(*_a, **_k):
        raise WrittenError("The soundings were saved, but the layers could not be added.")
    monkeypatch.setattr("groundwork_geophysics.ui.soundings_import.run_import", fail)
    dlg = ContextDialog(fake_iface, project, store=lambda: st)
    try:
        assert dlg.soundings.import_soundings() is None
        assert shown == [1] and warned == [
            "The soundings were saved, but the layers could not be added."]
    finally:
        dlg.reject()


# -- own colour scale, curve track and style, the viewer's labels -----------------------------
def test_own_scale_track_and_labels_come_back_unchanged(project):
    points, table = _layers(project)
    scale = {"cmap": "viridis", "vmin": 5.0, "vmax": 500.0, "log": True, "ramp": "",
             "lut": None}
    entry = _entry(points, table, colour="own", scale=scale, track_px=80,
                   labels=["name", "distance"])            # the labels: set in the viewer
    tab = _tab(project)
    tab.load([entry])
    assert tab.entries() == [entry]
    assert tab.groups[0].track_spin.value() == 80


def test_the_button_beside_colours_opens_what_the_choice_needs(project, monkeypatch):
    from groundwork_geophysics.ui import soundings_scale, soundings_tab
    points, table = _layers(project)
    tab = _tab(project)
    tab.load([_entry(points, table)])
    group = tab.groups[0]
    assert group.style_button.text() == soundings_tab.STYLE_TEXT
    group.colour_combo.setCurrentIndex(group.colour_combo.findData("own"))
    assert group.style_button.text() == soundings_tab.SCALE_TEXT
    assert group.style_button.toolTip() == soundings_tab.SCALE_TIP
    took = {}

    def edit(setting, values, save, parent=None):
        took["colour"] = setting.colour
        save({"cmap": "turbo", "vmin": 2.0, "vmax": 200.0, "log": True, "ramp": "",
              "lut": None})

    monkeypatch.setattr(soundings_scale, "edit_own_scale", edit)
    group.style_button.click()
    assert took == {"colour": "own"}
    kept = tab.entries()[0]
    assert kept.colour == "own" and kept.scale["vmax"] == 200.0


def test_the_scale_window_starts_from_the_values_and_hands_back_a_dict(project, qgis_app):
    from groundwork_geophysics.core.context_settings import SoundingSetting, own_scale
    from groundwork_geophysics.ui.soundings_scale import start_scale
    first = start_scale(SoundingSetting("s", colour="own"), [4.0, 40.0, 400.0])
    assert (first.vmin, first.vmax, first.log) == (4.0, 400.0, True)
    kept = SoundingSetting("s", colour="own", scale={"cmap": "viridis", "vmin": 5.0,
                                                    "vmax": 50.0, "log": False, "ramp": "",
                                                    "lut": None})
    assert start_scale(kept, [4.0, 400.0]) == own_scale(kept)


def test_curve_style_is_reached_from_the_entry(project, monkeypatch):
    from groundwork_geophysics.core.context_settings import sounding_curve_key
    from groundwork_geophysics.ui import curve_style_dialog
    points, table = _layers(project)
    tab = _tab(project)
    entry = _entry(points, table)
    tab.load([entry])
    group = tab.groups[0]
    seen = {}

    class Fake:
        def __init__(self, project, names, on_saved, parent=None):
            seen["names"] = names

        def exec(self):
            seen["shown"] = True

        def deleteLater(self):
            pass

    monkeypatch.setattr(curve_style_dialog, "CurveStyleDialog", Fake)
    assert group.curve_style_button.isEnabled() and group.curve_style_button.toolTip()
    group.curve_style_button.click()
    assert seen == {"names": {sounding_curve_key(entry): "Resistivity Ω·m"}, "shown": True}
