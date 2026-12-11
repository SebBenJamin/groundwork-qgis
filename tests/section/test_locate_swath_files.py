"""Locate File… with many moved files: after one file is located, the other missing files of
the project are looked for in the same folder by name and linked again when they are the same
files; the row of an array radar says how many of its channels' files are not found."""
import shutil
from pathlib import Path

from swath_store import OFFSETS, make_swath

OTHER = {f"e{k}": offset for k, offset in enumerate(OFFSETS.values(), start=1)}


def _texts(menu):
    return [a.text() for a in menu.actions() if a.text()]


def _move(store, profile, folder, but=()):
    for d in store.datasets(profile.id):
        if d.id not in but:
            shutil.move(d.source_path, str(folder / Path(d.source_path).name))


def _row(dock):
    from groundwork_geophysics.section.layer_list import CHANNELS_ROW
    return dock.layer_list._rows[CHANNELS_ROW]


def test_the_row_of_a_swath_says_how_many_channel_files_are_not_found(qgis_app, make_dock,
                                                                    tmp_path):
    from groundwork_geophysics.section.layer_list import LOCATE_TEXT
    st, p = make_swath(tmp_path)
    dock = make_dock(st)
    dock.open_profile(p.id)
    qgis_app.processEvents()
    row = _row(dock)
    assert row.missing.isHidden() and row.missing_text() == ""
    shown = row.dataset_id
    assert LOCATE_TEXT not in _texts(dock.layer_list.row_menu(shown))
    moved = tmp_path / "moved"
    moved.mkdir()
    _move(st, p, moved, but=(shown,))               # the channel shown is still found
    width = dock.layer_list.width()
    dock.provider.notify_changed()
    dock._refresh_now()
    qgis_app.processEvents()
    row = _row(dock)
    assert not row.missing.isHidden()
    # a sign whose tooltip says it all: no text that the narrow row would cut
    assert row.missing.text() == "" and not row.missing.pixmap().isNull()
    assert row.missing_text() == "4 of 5 files not found"
    assert "4 of 5 files not found" in row.missing.toolTip()
    assert "Locate File…" in row.missing.toolTip()
    assert dock.layer_list.width() == width         # the note does not widen the list
    assert LOCATE_TEXT in _texts(dock.layer_list.row_menu(shown))
    # one line under the section for the swath, not a paragraph per channel; the full
    # paths in its tooltip
    lines = dock.errors.text().splitlines()
    assert len(lines) == 1, lines
    assert lines[0].startswith(f"4 of 5 channel files of {p.name} are not found (")
    assert lines[0].endswith("Right-click the row and choose Locate File….")
    assert str(Path(st.datasets(p.id)[0].source_path).name) in dock.errors.toolTip() or \
        "Not found:" in dock.errors.toolTip()
    assert dock.missing_hint.isHidden()             # the channel on screen is found


def test_the_section_says_so_when_the_channel_shown_is_not_found(qgis_app, make_dock,
                                                                 tmp_path):
    st, p = make_swath(tmp_path)
    dock = make_dock(st)
    dock.open_profile(p.id)
    qgis_app.processEvents()
    shown = _row(dock).dataset_id
    moved = tmp_path / "moved"
    moved.mkdir()
    _move(st, p, moved)
    dock.provider.notify_changed()
    dock._refresh_now()
    qgis_app.processEvents()
    hint = dock.missing_hint
    assert not hint.isHidden()
    name = next(d.name for d in st.datasets(p.id) if d.id == shown)
    assert f"({name}) is not found" in hint.text() and "Locate File…" in hint.text()


def test_locating_one_file_links_the_others_found_in_its_folder(qgis_app, make_dock, tmp_path,
                                                                monkeypatch):
    from qgis.PyQt.QtWidgets import QFileDialog
    st, p = make_swath(tmp_path)
    _st, p2 = make_swath(tmp_path, offsets=OTHER, name="P2", store=st)
    dock = make_dock(st)
    dock.open_profile(p.id)
    moved = tmp_path / "moved"
    moved.mkdir()
    _move(st, p, moved)
    _move(st, p2, moved)
    theirs = {d.id: d for d in st.datasets(p2.id)}
    changed = moved / Path(theirs["e2"].source_path).name
    changed.write_bytes(changed.read_bytes() + b"\0\0")           # another file of that name
    (moved / Path(theirs["e5"].source_path).name).unlink()        # and one that is gone
    dock.provider.notify_changed()
    dock._refresh_now()
    said = []
    monkeypatch.setattr(dock.layer_list, "say", said.append)
    first = st.datasets(p.id)[0]
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(
        lambda *a, **k: (str(moved / Path(first.source_path).name), "")))
    assert dock.layer_list.locate_file(first.id)
    for d in st.datasets(p.id):
        assert d.source_path.startswith("moved/"), d.source_path
    after = {d.id: d for d in st.datasets(p2.id)}
    assert [after[i].source_path.startswith("moved/") for i in ("e1", "e3", "e4")] == [True] * 3
    assert after["e2"] == theirs["e2"] and after["e5"] == theirs["e5"]   # untouched
    assert said == ["7 more missing files found in the same folder and linked again. "
                    "1 file of the same name there has other content than the project's and "
                    "was left as it is: use Locate File… on it to take it. "
                    "1 file of the project is still not found."]
    dock._refresh_now()
    qgis_app.processEvents()
    assert _row(dock).missing.isHidden()


def test_locating_a_single_file_says_nothing_more(qgis_app, make_dock, tmp_path, monkeypatch):
    from qgis.PyQt.QtWidgets import QFileDialog
    st, p = make_swath(tmp_path)
    dock = make_dock(st)
    dock.open_profile(p.id)
    first = st.datasets(p.id)[0]
    moved = tmp_path / "moved"
    moved.mkdir()
    shutil.move(first.source_path, str(moved / Path(first.source_path).name))
    dock.provider.notify_changed()
    said = []
    monkeypatch.setattr(dock.layer_list, "say", said.append)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(
        lambda *a, **k: (str(moved / Path(first.source_path).name), "")))
    assert dock.layer_list.locate_file(first.id)
    assert said == []
