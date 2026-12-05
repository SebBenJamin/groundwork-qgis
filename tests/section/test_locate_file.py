"""Locate File…: a model whose file is not found is pointed at the file where it lies now;
its display stays."""
import shutil
from dataclasses import replace


def _texts(menu):
    return [a.text() for a in menu.actions() if a.text()]


def test_locate_file_is_offered_only_when_the_file_is_not_found(qgis_app, store_with_model,
                                                                make_dock):
    from groundwork_geophysics.section.layer_list import LOCATE_TEXT
    st, p, src = store_with_model
    dock = make_dock(st)
    dock.open_profile(p.id)
    assert LOCATE_TEXT not in _texts(dock.layer_list.row_menu("d1"))
    assert not dock.layer_list.file_missing("d1")
    src.rename(src.with_name("moved.dat"))
    dock.provider.notify_changed()
    qgis_app.processEvents()
    assert dock.layer_list.file_missing("d1")
    assert _texts(dock.layer_list.row_menu("d1"))[0] == LOCATE_TEXT


def test_locating_the_moved_file_keeps_the_display(qgis_app, store_with_model, make_dock,
                                                   monkeypatch, tmp_path):
    from qgis.PyQt.QtWidgets import QFileDialog
    st, p, src = store_with_model
    dock = make_dock(st)
    dock.open_profile(p.id)
    style = replace(dock.provider.style("d1"), opacity=0.4, mode="smooth")
    dock.provider.set_style("d1", style)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    moved = elsewhere / "renamed.dat"
    shutil.move(str(src), str(moved))
    dock.provider.notify_changed()
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(moved), "")))
    assert dock.layer_list.locate_file("d1")                # the same file: no question
    [d] = st.datasets(p.id)
    assert d.source_path == "elsewhere/renamed.dat"         # below the project: relative
    dock._refresh_now()                                     # the list follows the store
    assert not dock.layer_list.file_missing("d1")
    kept = dock.provider.style("d1")
    assert kept.opacity == 0.4 and kept.mode == "smooth"
    assert d.reader_options == {"z_kind": "elevation"} and d.name == "P1 model"


def test_another_file_is_asked_first_and_cancel_changes_nothing(qgis_app, store_with_model,
                                                                make_dock, monkeypatch,
                                                                tmp_path):
    from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
    st, p, src = store_with_model
    dock = make_dock(st)
    dock.open_profile(p.id)
    other = tmp_path / "other.dat"
    other.write_bytes(src.read_bytes() + b"\n")
    src.unlink()
    asked, answer = [], [QMessageBox.StandardButton.No]
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(other), "")))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda parent, title, text, *a: asked.append(text) or answer[0]))
    assert not dock.layer_list.locate_file("d1")
    assert "other.dat" in asked[0] and "f001_res.dat" in asked[0]
    assert st.datasets(p.id)[0].source_path == str(src)
    answer[0] = QMessageBox.StandardButton.Yes
    assert dock.layer_list.locate_file("d1")
    assert st.datasets(p.id)[0].source_path == "other.dat"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", "")))
    assert not dock.layer_list.locate_file("d1")            # the picker was cancelled
