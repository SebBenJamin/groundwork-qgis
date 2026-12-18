"""Add Data with the channel files of array radars: the channels of a swath listed together with
the offset beside the line, one coordinate file beside each file, and a new profile per swath
along its middle channel, each channel placed by its own coordinates and hung with the offset
measured from them. Driven through the dialog's widgets (offscreen)."""
import numpy as np
import pytest

from gpr_files import write_ids_dt, write_impulseradar

NS = 1e-9
N = 12                                          # traces of every made-up file
#: channel -> its antenna beside the line (m, positive left); the middle channel is channel 2
OFFSETS = {1: -0.12, 2: 0.0, 3: 0.12}


@pytest.fixture(autouse=True)
def no_remembered_settings(qgis_app):
    from qgis.core import QgsSettings

    from groundwork_geophysics.ui.add_data_dialog import RADAR_SETTINGS_KEY
    QgsSettings().remove(RADAR_SETTINGS_KEY)
    yield
    QgsSettings().remove(RADAR_SETTINGS_KEY)


@pytest.fixture
def make_dialog(qgis_app, fake_iface):
    from groundwork_geophysics.ui.add_data_dialog import AddDataDialog
    made = []

    def make(store, project):
        dlg = AddDataDialog(fake_iface, store, None, project=project)
        dlg.show()
        qgis_app.processEvents()
        made.append(dlg)
        return dlg

    yield make
    for dlg in made:
        dlg.close()
        dlg.deleteLater()
    qgis_app.processEvents()


@pytest.fixture
def answers(monkeypatch):
    """QMessageBox.question answered Yes; the questions are recorded."""
    from qgis.PyQt.QtWidgets import QMessageBox
    state = {"asked": []}

    def question(parent, title, text, *args, **kwargs):
        state["asked"].append(text)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    return state


def _traces():
    a = np.zeros((N, 512), np.int16)
    a[:, 20:23] = (8000, -12000, 6000)             # a direct wave: time zero is estimated
    return a


def _swath_files(folder, swath=34, channels=(1, 2, 3), x0=1000.0, y0=2000.0, stated=None,
                 coordinates=True):
    """Channel files ``LA<cc><ssss>.dt`` of one swath, running east from (x0, y0), each with
    its ``.dt.gps.sav`` (a comma list without a header, as the real ones: easting, northing,
    height, 0, trace number, zeros) at its antenna's offset to the left (north) of the track.
    ``stated``: the offsets the files' blocks give (default the true ones)."""
    paths = []
    for ch in channels:
        name = f"LA{ch:02d}{swath:04d}.dt"
        offset = (stated or OFFSETS)[ch]
        path = write_ids_dt(folder / name, _traces(), channel=ch, offset=offset)
        if coordinates:
            rows = [f"{x0 + 0.1 * i:.3f}, {y0 + OFFSETS[ch]:.3f}, 20.0,0, {i + 1}, 0,0,0,0,0"
                    for i in range(N)]
            (folder / f"{name}.gps.sav").write_text("\n".join(rows) + "\n")
        paths.append(path)
    return paths


def _profile(store, name, x0=1000.0, y0=2000.0, length=1.1):
    from groundwork_geophysics.core.model import profile_from_polyline
    p = profile_from_polyline(name, store.crs_authid,
                              np.array([[x0, y0], [x0 + length, y0]]))
    store.save_profile(p)
    return p


def _type(edit, text):
    edit.setText(text)
    edit.editingFinished.emit()


def _hang(dlg):
    """The radar velocity, as a user types it."""
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg.radar_box.set_zero("ground")


def _by_coordinates(dlg):
    """"A coordinate file" chosen, its columns picked on the first file as a user does:
    the trace number in column 5, easting and northing in columns 1 and 2."""
    box = dlg.radar_box
    box.by_table.setChecked(True)
    for role, column in (("number", 4), ("easting", 0), ("northing", 1)):
        combo = box.coords.combos()[role]
        combo.setCurrentIndex(combo.findData(column))
    dlg._refresh()


def _rows(dlg):
    box = dlg.files_box
    return [(box.table.item(r, 0).text(), box.status(r)) for r in range(box.table.rowCount())]


def test_the_channels_of_swaths_are_listed_by_swath_then_channel_with_their_offsets(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    files = _swath_files(tmp_path, 35, (3, 1, 2)) + _swath_files(tmp_path, 34, (2, 3, 1))
    other = write_ids_dt(tmp_path / "line.dt", _traces())
    dlg = make_dialog(st, prj)
    dlg.set_files(files + [other])
    box = dlg.files_box
    assert [r[0] for r in _rows(dlg)] == [
        "LA010034.dt", "LA020034.dt", "LA030034.dt", "LA010035.dt", "LA020035.dt",
        "LA030035.dt", "line.dt"]                                  # swaths first, as chosen after
    assert dlg._path().endswith("LA010034.dt")
    assert not box.table.isColumnHidden(box.BESIDE)
    header = box.table.horizontalHeaderItem(box.BESIDE)
    assert header.text() == "Beside the line (m, + left)"     # the sign of a typed number
    assert "positive to the left of the direction of travel" in header.toolTip()
    assert [box.offset(r) for r in range(7)] == [-0.12, 0.0, 0.12, -0.12, 0.0, 0.12, None]
    assert box.place(0).swath == "LA0034" and box.place(6) is None
    assert not dlg.radar_box._rows["offset"][1].isVisible()         # the files' own, not the box's
    # nothing is merged or renamed: one row per file
    assert len(box.paths()) == 7


def test_without_coordinates_the_swaths_go_on_the_profiles_made_first(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    p34, p35 = _profile(st, "LA 34"), _profile(st, "LA 35", y0=2100.0)
    files = (_swath_files(tmp_path, 34, coordinates=False)
             + _swath_files(tmp_path, 35, coordinates=False))
    dlg = make_dialog(st, prj)
    dlg.set_files(files)
    box = dlg.files_box
    _hang(dlg)
    dlg.radar_box.by_spacing.setChecked(True)
    _type(dlg.radar_box.spacing_edit, "0,1")
    # every channel of a swath proposes the profile that its name matches; no new profile
    assert [t for _p, t in box.targets()] == [p34.id] * 3 + [p35.id] * 3
    combo = box.table.cellWidget(0, 1)
    assert [combo.itemText(i) for i in range(combo.count())] == ["Choose a profile…", "LA 34",
                                                                 "LA 35"]
    assert box.summary_label.text() == "2 swaths, 6 radargrams: all on existing profiles"
    assert not box.note_label.isVisible()                           # IDS blocks give the side
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    got = {d.name: (d.profile_id, d.reader_options.get("lateral_offset"))
           for p in (p34, p35) for d in st.datasets(p.id)}
    assert got["LA010034"] == (p34.id, -0.12) and got["LA030035"] == (p35.id, 0.12)
    assert got["LA020034"] == (p34.id, None)                        # on the line: none stored
    assert len(got) == 6


def test_without_coordinates_and_without_a_profile_a_line_is_needed(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    files = _swath_files(tmp_path, 34, coordinates=False)
    dlg = make_dialog(st, prj)
    dlg.set_files(files)
    _hang(dlg)
    dlg.radar_box.by_spacing.setChecked(True)
    _type(dlg.radar_box.spacing_edit, "0,1")
    box = dlg.files_box
    combo = box.table.cellWidget(0, 1)
    assert all("New profile" not in combo.itemText(i) for i in range(combo.count()))
    assert {box.status(r) for r in range(3)} == {
        "No profile yet"}
    # a long status is said in a few words in the cell, in full in its tooltip
    from groundwork_geophysics.ui.add_data_files import short_status
    assert short_status("Complete the radargram settings first (above)") == \
        "Settings above first"
    assert short_status("No coordinate file named LA010001.DT.gps beside it") == \
        "No coordinate file"
    assert "New Profile" in box.table.item(0, box.STATUS).toolTip()
    # the project has no profile at all: the real blocker is said at once
    assert box.summary_label.text().startswith("These files bring no coordinates, so each swath")
    assert "Groundwork › New Profile…" in box.summary_label.text()


def test_the_offset_can_be_typed_over_and_is_stored_in_cm(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    p = _profile(st, "LA 34")
    dlg = make_dialog(st, prj)
    dlg.set_files(_swath_files(tmp_path, 34, coordinates=False))
    _hang(dlg)
    dlg.radar_box.by_spacing.setChecked(True)
    _type(dlg.radar_box.spacing_edit, "0,1")
    box = dlg.files_box
    edit = box.table.cellWidget(0, box.BESIDE)
    edit.setText("-0,2449")
    edit.editingFinished.emit()
    assert box.offset(0) == -0.24
    edit.setText("left")
    edit.editingFinished.emit()
    assert box.status(0) == "Beside the line is not a number"
    edit.setText("0.24")
    edit.editingFinished.emit()
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    first = next(d for d in st.datasets(p.id) if d.name == "LA010034")
    assert first.reader_options["lateral_offset"] == 0.24


def test_a_coordinate_file_beside_each_file_is_found_and_its_layout_applies_to_all(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    dlg = make_dialog(st, prj)
    dlg.set_files(_swath_files(tmp_path, 34) + _swath_files(tmp_path, 35, y0=2100.0))
    _hang(dlg)
    box, rbox = dlg.files_box, dlg.radar_box
    rbox.by_table.setChecked(True)
    assert rbox.rule() == ".gps.sav"                     # found from the first file's folder
    assert rbox.rule_edit.isVisible() and not rbox.coords.file.isVisible()
    assert "LA010034.dt.gps.sav" in rbox.rule_note.text()
    opts = rbox.coords.options_box.options()             # layout guessed on the first file
    assert (opts.delimiter, opts.header) == ("comma", False)
    # the columns are proposed from the content (trace number counting 1, 2, 3 …)
    assert {s for _n, s in _rows(dlg)} == {"Ready"}
    _by_coordinates(dlg)
    # one choice, six files ready, each with its own table
    assert [s for _n, s in _rows(dlg)] == ["Ready"] * 6, _rows(dlg)
    names = {Path(dlg._radar_options(p)["positions_file"]).name for p in box.paths()}
    assert names == {f"{Path(p).name}.gps.sav" for p in box.paths()}
    assert [o for o in map(box.offset, range(6))] == [-0.12, 0.0, 0.12] * 2


def test_a_file_without_its_coordinate_file_is_left_out_and_the_rest_added(
        qgis_app, make_dialog, project_store, tmp_path, answers, warnings_shown):
    st, prj = project_store
    files = _swath_files(tmp_path, 34)
    (tmp_path / "LA030034.dt.gps.sav").unlink()
    dlg = make_dialog(st, prj)
    dlg.set_files(files)
    _hang(dlg)
    _by_coordinates(dlg)
    status = dict(_rows(dlg))
    assert status["LA030034.dt"] == "No coordinate file named LA030034.dt.gps.sav beside it"
    assert status["LA010034.dt"] == status["LA020034.dt"] == "Ready"
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert "1 of 3 files cannot be added yet" in answers["asked"][0]
    [profile] = st.profiles()
    assert sorted(d.name for d in st.datasets(profile.id)) == ["LA010034", "LA020034"]


def _add_to(dlg, profile, n):
    for row in range(n):
        dlg.files_box.set_target(row, profile.id)
    _hang(dlg)
    dlg._refresh()


def test_files_already_on_the_profile_are_left_out_with_the_reason(
        qgis_app, make_dialog, project_store, tmp_path, answers, warnings_shown):
    import shutil
    st, prj = project_store
    p = _profile(st, "S34")
    files = _swath_files(tmp_path, 34, coordinates=False)
    dlg = make_dialog(st, prj)
    dlg.set_files(files[:2])
    _add_to(dlg, p, 2)
    assert [s for _n, s in _rows(dlg)] == ["Ready"] * 2, _rows(dlg)
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert len(st.datasets(p.id)) == 2
    # the same two again with the third: only the third is new
    again = make_dialog(st, prj)
    again.set_files(files)
    _add_to(again, p, 3)
    status = dict(_rows(again))
    assert status["LA010034.dt"] == status["LA020034.dt"] == "Already on this profile"
    assert status["LA030034.dt"] == "Ready"
    assert "add it on its own" in again.files_box.table.item(0, again.files_box.STATUS).toolTip()
    again.accept()
    assert "2 of 3 files are already on their profile" in answers["asked"][-1]
    assert sorted(d.name for d in st.datasets(p.id)) == ["LA010034", "LA020034", "LA030034"]
    # a copy of a file in another folder is the same file; all there: nothing is added
    other = tmp_path / "copy"
    other.mkdir()
    copies = [shutil.copy(f, other / Path(f).name) for f in files]
    third = make_dialog(st, prj)
    third.set_files([str(c) for c in copies])
    _add_to(third, p, 3)
    assert [s for _n, s in _rows(third)] == ["Already on this profile"] * 3
    third.accept()
    assert third.result() == 0 and "every file is already on its profile" in warnings_shown[-1]
    assert len(st.datasets(p.id)) == 3


def test_a_remembered_coordinate_file_choice_is_not_taken_where_no_file_has_one(
        qgis_app, make_dialog, project_store, tmp_path):
    import json

    from qgis.core import QgsSettings

    from groundwork_geophysics.ui.add_data_dialog import RADAR_SETTINGS_KEY
    st, prj = project_store
    QgsSettings().setValue(RADAR_SETTINGS_KEY, json.dumps({"position": "table"}))
    bare = tmp_path / "bare"
    bare.mkdir()
    dlg = make_dialog(st, prj)
    dlg.set_files(_swath_files(bare, 34, coordinates=False))
    assert dlg.radar_box.position() != "table"
    assert not any("coordinate file" in s for _n, s in _rows(dlg)), _rows(dlg)
    with_tables = make_dialog(st, prj)
    with_tables.set_files(_swath_files(tmp_path, 35))
    assert with_tables.radar_box.position() == "table"


def test_with_the_last_settings_the_rows_are_ready_without_another_edit(
        qgis_app, make_dialog, project_store, tmp_path):
    import json

    from qgis.core import QgsSettings

    from groundwork_geophysics.ui.add_data_dialog import RADAR_SETTINGS_KEY
    st, prj = project_store
    QgsSettings().setValue(RADAR_SETTINGS_KEY, json.dumps(
        {"position": "table", "zero": "ground", "velocity": 1.0e8}))
    dlg = make_dialog(st, prj)
    dlg.set_files(_swath_files(tmp_path, 34))
    # the first file's time zero is measured while the dialog reads it: its row (and the
    # others) are checked again then, not only after the next edit
    assert [s for _n, s in _rows(dlg)] == ["Ready"] * 3, _rows(dlg)


def test_many_files_left_out_are_counted_by_reason():
    from groundwork_geophysics.ui.add_data_dialog import left_out_lines
    left = [f"f{i}.dt (already on this profile)" for i in range(9)] + ["g.dt (file not found)"]
    statuses = ["Already on this profile"] * 9 + ["File not found"]
    assert left_out_lines(left[:3], statuses[:3]) == left[:3]
    assert left_out_lines(left, statuses) == ["9 files: already on this profile",
                                              "1 file: file not found"]


def test_a_new_profile_per_swath_along_its_middle_channel_with_measured_offsets(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    # the second swath's first file states 0.30 m though its coordinates lie 0.12 m off
    files = (_swath_files(tmp_path, 34)
             + _swath_files(tmp_path, 35, y0=2100.0, stated={1: -0.30, 2: 0.0, 3: 0.12}))
    dlg = make_dialog(st, prj)
    dlg.set_files(files)
    _hang(dlg)
    _by_coordinates(dlg)
    box = dlg.files_box
    assert [t for _p, t in box.targets()] == [box.NEW] * 6
    combo = box.table.cellWidget(0, 1)
    assert combo.itemText(1) == "New profile: LA0034"
    assert box.summary_label.text() == (
        "2 swaths, 6 radargrams: 2 new profiles from the coordinate files")
    # the measured offsets are shown, and cannot be typed over; the disagreement is said
    assert [box.offset(r) for r in range(6)] == [-0.12, 0.0, 0.12] * 2
    assert box.table.cellWidget(0, box.BESIDE).isReadOnly()
    # in words, as everywhere else: positive is left of the direction of travel
    assert [box.table.cellWidget(r, box.BESIDE).text().replace(",", ".") for r in range(3)] == [
        "0.12 m right", "on the line", "0.12 m left"]
    tip = box.table.item(3, box.STATUS).toolTip()
    assert "states -0.30 m" in tip and "measured value is used" in tip
    assert box.status(3) == "Ready"
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert dlg.created and len(dlg.added) == 6
    profiles = {p.name: p for p in st.profiles()}
    assert set(profiles) == {"LA0034", "LA0035"}
    for swath, p in profiles.items():
        sets = {d.name: d for d in st.datasets(p.id)}
        assert len(sets) == 3
        line = p.chainage.xy
        assert np.allclose(line[:, 1], 2000.0 if swath == "LA0034" else 2100.0)  # middle channel
        offsets = {name[2:4]: d.reader_options.get("lateral_offset") for name, d in sets.items()}
        assert offsets == {"01": -0.12, "02": None, "03": 0.12}
        for d in sets.values():
            assert d.reader_options["position"] == "table"
            assert d.reader_options["positions_file"] == f"{d.name}.dt.gps.sav"
            assert "time_zero" in d.reader_options


def test_the_middle_channel_gives_the_line_whatever_file_comes_first(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    # the channels are 0.12, 0.0 and -0.12 m left of the track the line is made from: when
    # the header offsets are missing the middle channel number is used
    files = _swath_files(tmp_path, 34)
    dlg = make_dialog(st, prj)
    dlg.set_files(files)
    _hang(dlg)
    _by_coordinates(dlg)
    line, middle = dlg._swath_line("LA0034")
    assert middle.endswith("LA020034.dt") and np.allclose(line[:, 1], 2000.0)


def test_a_typed_rule_names_the_coordinate_files(
        qgis_app, make_dialog, project_store, tmp_path, answers, warnings_shown):
    st, prj = project_store
    files = _swath_files(tmp_path, 34)
    for f in files:                                       # the tables are called <stem>.csv now
        (tmp_path / f"{f.name}.gps.sav").rename(tmp_path / f"{f.stem}.csv")
    dlg = make_dialog(st, prj)
    dlg.set_files(files)
    _hang(dlg)
    dlg.radar_box.by_table.setChecked(True)
    assert dlg.radar_box.rule() == "{stem}.csv"           # found: replaces the suffix
    _by_coordinates(dlg)
    assert {s for _n, s in _rows(dlg)} == {"Ready"}
    _type(dlg.radar_box.rule_edit, ".nothing")
    assert {s for _n, s in _rows(dlg)} == {"No coordinate file named LA010034.dt.nothing beside it",
                                           "No coordinate file named LA020034.dt.nothing beside it",
                                           "No coordinate file named LA030034.dt.nothing beside it"}
    _type(dlg.radar_box.rule_edit, "")
    assert {s for _n, s in _rows(dlg)} == {
        "Enter how the name of each file's coordinate file is made from the file's name."}


def test_impulseradar_channels_group_with_their_offset_and_a_note_about_the_side(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    p1, p2 = _profile(st, "Site 1"), _profile(st, "Site 2", y0=2100.0)
    a = np.zeros((N, 64), np.int16)
    a[:, 10:13] = (8000, -12000, 6000)
    paths = []
    for swath in (2, 1):
        for ch, off in ((2, 0.042), (1, -0.042)):
            paths.append(write_impulseradar(tmp_path / f"Site_00{swath}_A0{ch}.iprb", a, 12.8,
                                            zero_level=10, ch_x_offset=off))
    dlg = make_dialog(st, prj)
    dlg.set_files([p.with_suffix(".iprh") for p in paths])       # the header stands for the pair
    box = dlg.files_box
    assert [n for n, _s in _rows(dlg)] == [                       # the names as on disk
        "Site_001_A01.iprb", "Site_001_A02.iprb", "Site_002_A01.iprb", "Site_002_A02.iprb"]
    assert [box.offset(r) for r in range(4)] == [-0.04, 0.04, -0.04, 0.04]
    assert [t for _p, t in box.targets()] == [p1.id, p1.id, p2.id, p2.id]
    assert "but not which side is positive" in box.note_label.text()
    _hang(dlg)
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    on_first = {d.name: d.reader_options.get("lateral_offset") for d in st.datasets(p1.id)}
    assert on_first == {"Site_001_A01 (450MHz)": -0.04, "Site_001_A02 (450MHz)": 0.04}


def test_single_files_and_ordinary_radar_lines_are_not_swaths(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    a = write_ids_dt(tmp_path / "line_a.dt", _traces())
    b = write_ids_dt(tmp_path / "line_b.dt", _traces())
    dlg = make_dialog(st, prj)
    dlg.set_files([a, b])
    box = dlg.files_box
    assert box.table.isColumnHidden(box.BESIDE) and not box.summary_label.isVisible()
    assert [n for n, _s in _rows(dlg)] == ["line_a.dt", "line_b.dt"]
    assert box.table.isColumnHidden(box.CELLS)                  # cells are for text tables


def test_the_rule_that_finds_tables_beside_most_files_wins_over_a_stray_file(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    files = _swath_files(tmp_path, 34) + _swath_files(tmp_path, 35, y0=2100.0)
    # beside the first file only: a copy of its table as .gps, and an NMEA log as <stem>.gps
    first = Path(files[0])
    (tmp_path / f"{first.name.lower()}.gps").write_text(
        (tmp_path / f"{first.name}.gps.sav").read_text())
    (tmp_path / f"{first.stem}.gps").write_text(
        "$GPGGA,134410.40,4045.0191185,N,01429.6402890,E,4,17,1.9,19.957,M,47.345,M,0.4,0009*7E\n"
        * 20)
    dlg = make_dialog(st, prj)
    dlg.set_files(files)
    _hang(dlg)
    dlg.radar_box.by_table.setChecked(True)
    assert dlg.radar_box.rule() == ".gps.sav"


def test_an_nmea_log_is_not_a_table_of_coordinates(tmp_path):
    from groundwork_geophysics.readers import coordinate_files
    log = tmp_path / "LA010001.gps"
    log.write_text("$GPGGA,134410.40,4045.0191185,N,01429.6402890,E,4,17,1.9,19.957,M\n" * 5)
    table = tmp_path / "LA010001.dt.gps.sav"
    table.write_text(" 457284.68, 4511163.88, 19.95,0, 1, 0\n 457284.71, 4511163.90, 19.96,0, 2, 0\n")
    named = tmp_path / "named.csv"
    named.write_text("x;y;nr\n1,5;2,5;1\n")
    assert not coordinate_files.holds_numbers(log)
    assert coordinate_files.holds_numbers(table) and coordinate_files.holds_numbers(named)


def test_the_summary_counts_the_files_with_and_without_a_coordinate_file(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    files = _swath_files(tmp_path, 34)
    (tmp_path / "LA030034.dt.gps.sav").unlink()
    dlg = make_dialog(st, prj)
    dlg.set_files(files)
    _hang(dlg)
    _by_coordinates(dlg)
    assert dlg.files_box.summary_label.text() == (
        "1 swath, 3 radargrams: 2 with a coordinate file, 1 without; 1 new profile from the "
        "coordinate files. 1 cannot be added yet.")


def test_files_left_out_are_grouped_by_a_reason_without_their_names():
    from groundwork_geophysics.ui.add_data_dialog import (left_out_lines, left_out_reason,
                                                          left_out_sentence)
    paths = [f"LA{c:02d}{s:04d}.DT" for s in range(1, 41) for c in range(1, 8)]
    statuses = [f"No coordinate file named {p}.gps beside it" for p in paths]
    reasons = [left_out_reason(s, p) for s, p in zip(statuses, paths)]
    assert set(reasons) == {"No coordinate file named <file>.gps beside it"}
    left = [f"{p} ({s})" for p, s in zip(paths, statuses)]
    assert left_out_lines(left, reasons) == [
        "280 files: no coordinate file named <file>.gps beside them"]
    many = [f"Reason {i}" for i in range(9)] * 2
    lines = left_out_lines(many, many)
    assert len(lines) == 6 and lines[-1] == "and 4 more reasons"
    assert lines[0] == "2 files: reason 0"
    # one line for the message bar; the names keep their case
    assert left_out_sentence(left, reasons) == (
        "280 files: no coordinate file named <file>.gps beside them")
    assert left_out_sentence(left[:2], reasons[:2]) == ", ".join(left[:2])


def test_the_columns_of_a_coordinate_file_are_proposed_from_its_content_and_previewed(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    dlg = make_dialog(st, prj)
    dlg.set_files(_swath_files(tmp_path, 34))
    _hang(dlg)
    rbox = dlg.radar_box
    rbox.by_table.setChecked(True)
    dlg._refresh()
    picked = {role: c.currentData() for role, c in rbox.coords.combos().items()}
    assert picked == {"number": 4, "easting": 0, "northing": 1}
    assert "proposed from the file's content" in rbox.coords.note.text()
    preview = dlg.preview_table
    assert dlg._preview_group.isVisible()
    assert preview.horizontalHeaderItem(4).text() == "Column 5\nTrace number"
    assert preview.horizontalHeaderItem(2).text() == "Column 3"
    # the user's choice is theirs: the note goes
    rbox.coords.northing_combo.setCurrentIndex(rbox.coords.northing_combo.findData(2))
    assert "proposed" not in rbox.coords.note.text()


def test_columns_are_not_proposed_when_the_content_is_not_clear(tmp_path):
    from groundwork_geophysics.readers.texttable import TableOptions, read_table
    from groundwork_geophysics.ui.trace_fields import content_columns
    path = tmp_path / "t.csv"
    path.write_text("".join(f"{1000 + i}, {2000 + i}, {3000 + i}, {i + 1}\n" for i in range(5)))
    table = read_table(path, TableOptions(delimiter="comma", header=False))
    assert content_columns(table, 5) is None        # two pairs of coordinates: no guess
    path.write_text("".join(f"{1000 + i}, {2000 + i}, 5, {i + 1}\n" for i in range(5)))
    table = read_table(path, TableOptions(delimiter="comma", header=False))
    assert content_columns(table, 5) == {"number": 3, "easting": 0, "northing": 1}
    assert content_columns(table, 6) is None        # does not count to the file's traces


def test_a_profile_made_while_the_dialog_is_open_is_offered_at_once(
        qgis_app, fake_iface, project_store, tmp_path):
    from groundwork_geophysics.ui.add_data_dialog import AddDataDialog

    class Provider:
        on_change: list = []

        def notify_changed(self):
            for callback in list(self.on_change):
                callback()
    st, prj = project_store
    provider = Provider()
    provider.on_change = []
    dlg = AddDataDialog(fake_iface, st, None, provider=provider, project=prj)
    try:
        dlg.set_files(_swath_files(tmp_path, 34, coordinates=False))
        _hang(dlg)
        dlg.radar_box.by_spacing.setChecked(True)
        _type(dlg.radar_box.spacing_edit, "0,1")
        assert [t for _p, t in dlg.files_box.targets()] == [None] * 3
        p = _profile(st, "LA0034")                   # New Profile… beside the dialog
        provider.notify_changed()
        assert [t for _p, t in dlg.files_box.targets()] == [p.id] * 3
        assert {dlg.files_box.status(r) for r in range(3)} == {"Ready"}
    finally:
        dlg.reject()
    assert dlg._profiles_changed not in provider.on_change


def test_cancel_while_adding_many_files_adds_none_of_them(
        qgis_app, make_dialog, project_store, tmp_path, monkeypatch, warnings_shown):
    from qgis.PyQt.QtWidgets import QProgressDialog
    st, prj = project_store
    p = _profile(st, "LA0034")
    files = _swath_files(tmp_path, 34, channels=(1, 2, 3, 4, 5, 6), coordinates=False,
                         stated={c: 0.0 for c in range(1, 7)})
    dlg = make_dialog(st, prj)
    dlg.set_files(files)
    _add_to(dlg, p, 6)
    dlg.radar_box.by_spacing.setChecked(True)
    _type(dlg.radar_box.spacing_edit, "0,1")
    profiles = [x.id for x in st.profiles()]
    asked = []

    def cancelled(self):
        asked.append(self.labelText())
        return len(asked) > 2                       # Cancel pressed while file 2 is read
    monkeypatch.setattr(QProgressDialog, "wasCanceled", cancelled)
    dlg.accept()
    assert asked[:2] == ["Adding file 1 of 6…", "Adding file 2 of 6…"]
    # nothing of the files read before the Cancel is in the project: all or nothing
    assert st.datasets(p.id) == [] and [x.id for x in st.profiles()] == profiles
    assert dlg.result() == 0 and not getattr(dlg, "added", [])
    assert [r for r in range(6) if dlg.files_box.status(r) == "Ready"] == list(range(6))


def test_many_files_are_saved_in_one_write_and_told_once(
        qgis_app, fake_iface, project_store, tmp_path, monkeypatch):
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.add_data_dialog import AddDataDialog
    st, prj = project_store
    p = _profile(st, "LA0034")
    files = _swath_files(tmp_path, 34, channels=(1, 2, 3, 4, 5, 6), coordinates=False,
                         stated={c: 0.0 for c in range(1, 7)})
    dlg = AddDataDialog(fake_iface, st, None, provider=SectionDataProvider(st), project=prj)
    dlg.show()
    dlg.set_files(files)
    _add_to(dlg, p, 6)
    dlg.radar_box.by_spacing.setChecked(True)
    _type(dlg.radar_box.spacing_edit, "0,1")
    writes, told = [], []
    real = type(st).save_imports
    monkeypatch.setattr(type(st), "save_imports",
                        lambda self, imports, progress=None: (writes.append(len(imports)),
                                                              real(self, imports, progress))[1])
    for name in ("save_dataset", "save_import"):
        monkeypatch.setattr(type(st), name, lambda self, *a, **k: pytest.fail("one by one"))
    dlg.provider.on_change.append(lambda: told.append(1))
    dlg.accept()
    assert writes == [6] and dlg.result() == 1
    assert sorted(d.name for d in st.datasets(p.id)) == [f"LA0{c}0034" for c in range(1, 7)]
    assert told == [1]
    dlg.close()
    dlg.deleteLater()


from pathlib import Path  # noqa: E402  (used by the tests above)


def test_tab_reaches_each_rows_profile_and_offset_where_they_stand(
        qgis_app, make_dialog, project_store, tmp_path, reading_order):
    """The rows' Profile combo and Beside the line field came after Add/Cancel/Help."""
    st, prj = project_store
    dlg = make_dialog(st, prj)
    dlg.set_files(_swath_files(tmp_path, 34, (1, 2, 3)))
    chain = reading_order(dlg)
    box = dlg.files_box
    combo, beside = box._combo(0), box._beside(0)
    add = chain.index(dlg.add_button)
    assert chain.index(combo) < chain.index(beside) < add
