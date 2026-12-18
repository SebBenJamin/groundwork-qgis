"""Cache…: the menu entry, the window counting the files by kind, deleting left-overs at once
and files in use only after Delete in the question (Keep is the default and Esc), and no
deleting while the 3D view is being prepared."""
import os

import pytest

from tests.section.test_cache_files import _write


@pytest.fixture
def limit_in_memory(monkeypatch):
    from groundwork_geophysics.core import cache_use
    from groundwork_geophysics.section import cache_files as cf
    kept = {}
    monkeypatch.setattr(cf, "_read_limit", lambda: kept.get("v", 0))
    monkeypatch.setattr(cf, "_write_limit", lambda v: kept.__setitem__("v", v))
    yield kept
    cache_use.set_limited(False)


@pytest.fixture
def cached(qgis_app, store_with_model, limit_in_memory):
    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.section.data import SectionDataProvider

    st, p, _src = store_with_model
    SectionDataProvider(st).layers(p.id)
    folders = cf.folders_of(st)
    left = _write(folders.cache / "gone-0123456789ab.npz", 3000)
    levels = _write(folders.cache / "d1.0123456789abcdef.levels.npz", 2000)
    return st, p, folders, left, levels


def _dialog(st, busy=None):
    from groundwork_geophysics.ui.cache_dialog import CacheDialog
    dialog = CacheDialog(st, busy=busy)
    dialog.wait()
    return dialog


def _row(dialog, key):
    from groundwork_geophysics.section import cache_files as cf
    row = [k.key for k in cf.KINDS].index(key)
    return [dialog.table.item(row, c).text() for c in range(4)]


def test_the_window_counts_the_files_by_kind(cached):
    from groundwork_geophysics.section import cache_files as cf

    st, _p, folders, _left, _levels = cached
    dialog = _dialog(st)
    try:
        assert dialog.windowTitle() == "Cache"
        assert _row(dialog, cf.LEFTOVERS)[1:3] == ["1", "3 kB"]
        assert _row(dialog, cf.PICTURES)[1:3] == ["1", "2 kB"]
        assert _row(dialog, cf.READS)[1] == "1"
        assert _row(dialog, cf.SLICES)[1:3] == ["–", "–"]
        assert "3 files" in dialog.total.text() and not dialog.busy_bar.isVisible()
        assert dialog.folder_label.toolTip() == str(folders.cache)
        assert dialog.delete_leftovers.isEnabled() and dialog.delete_all.isEnabled()
        assert not dialog.delete_selected.isEnabled()          # nothing ticked
        assert dialog.limit.text() == "Off"                    # no limit by default
        assert dialog.height() <= 580
    finally:
        dialog.reject()


def test_an_empty_project_says_so(qgis_app, store_with_model, limit_in_memory):
    st, _p, _src = store_with_model
    dialog = _dialog(st)
    try:
        assert dialog.total.text() == "The cache is empty."
        assert not dialog.delete_all.isEnabled()
        assert dialog.delete_all.toolTip() == "There is nothing to delete."
    finally:
        dialog.reject()


def test_leftovers_are_deleted_without_a_question(cached):
    st, _p, _folders, left, levels = cached
    dialog = _dialog(st)
    try:
        dialog.delete_leftovers.click()                 # a question would fail the test
        dialog.wait()
        assert not left.exists() and levels.exists()
        assert dialog.message.text().startswith("Deleted 1 file, 3 kB")
        assert not dialog.delete_leftovers.isEnabled()  # counted again: none left
    finally:
        dialog.reject()


def test_files_in_use_are_deleted_only_after_delete_in_the_question(cached, monkeypatch):
    from qgis.PyQt.QtWidgets import QMessageBox

    st, _p, folders, left, levels = cached
    asked = []

    def keep(box):
        asked.append(box)
        return 0
    monkeypatch.setattr(QMessageBox, "exec", keep)
    dialog = _dialog(st)
    try:
        assert not dialog.delete_kinds(("reads", "pictures", "leftovers", "strips", "helpers",
                                        "contours", "looks"))
        box = asked[0]
        assert box.defaultButton().text() == "Keep" and box.escapeButton().text() == "Keep"
        assert "Delete" in [b.text() for b in box.buttons()]
        assert box.text().startswith("Delete ") and "of the cache?" in box.text()
        assert "Read again from the data files" in box.informativeText()
        assert levels.exists() and left.exists()        # Keep: nothing deleted
        monkeypatch.setattr(QMessageBox, "clickedButton",
                            lambda b: b.property("delete_button"))
        dialog.set_ticked(("pictures",))
        assert dialog.delete_selected.isEnabled()
        assert dialog.delete_kinds(dialog.ticked())
        dialog.wait()
        assert "radargram pictures" in asked[-1].text()
        assert not levels.exists() and left.exists()   # only what was ticked
        assert dialog.delete_kinds(("reads", "pictures", "leftovers", "strips", "helpers",
                                    "contours"))
        dialog.wait()
        assert not any(f for f in os.listdir(folders.cache))
        assert dialog.total.text() == "The cache is empty."
    finally:
        dialog.reject()


def test_nothing_is_deleted_while_the_3d_view_is_prepared(cached):
    st, _p, _folders, left, _levels = cached
    dialog = _dialog(st, busy=lambda: "The 3D view is being prepared. Delete again when it "
                                      "is done.")
    try:
        assert not dialog.delete_kinds(("leftovers",))
        assert left.exists()
        assert "being prepared" in dialog.message.text()
    finally:
        dialog.reject()


def test_the_limit_is_kept_for_this_computer(cached):
    from groundwork_geophysics.section import cache_files as cf

    st, _p, _folders, _left, _levels = cached
    dialog = _dialog(st)
    try:
        dialog.limit.setValue(2.5)
        assert cf.limit_gb() == 2.5
        dialog.limit.clear()                            # the clear button: Off
        assert cf.limit_gb() is None and dialog.limit.value() == 0.0
    finally:
        dialog.reject()


def test_the_menu_entry_opens_the_window(qgis_app, fake_iface, cached):
    from qgis.core import QgsProject
    from qgis.PyQt.QtCore import QCoreApplication, QEvent

    from groundwork_geophysics import classFactory
    st, _p, _folders, _left, _levels = cached
    QgsProject.instance().clear()
    plugin = classFactory(fake_iface)
    plugin.initGui()
    try:
        action = next(a for a in plugin.actions if a.text() == "Cache…")
        assert not action.isEnabled()
        assert action.toolTip() == "Open or create a Groundwork project first"
        plugin.set_store(st)
        assert action.isEnabled()
        action.trigger()
        assert plugin._cache_dialog is not None and plugin._cache_dialog.isVisible()
        plugin._cache_dialog.wait()
        plugin._prepare_tasks.append(object())          # as while "Preparing 3D" runs
        assert "being prepared" in plugin._cache_busy()
        plugin._prepare_tasks.clear()
    finally:
        plugin.unload()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        qgis_app.processEvents()
    assert plugin._cache_dialog is None
    QgsProject.instance().removeAllMapLayers()
