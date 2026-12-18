"""Add Data with radargrams delivered as SEG-Y: the channel files of swaths (MultichannelGPR's
export) and the passes of an array with every channel in one file (Kontur Examiner's export),
placed by the positions in their trace headers with nothing to set up but the velocity; the
method chosen decides between radargram and seismic section. Driven through the dialog's
widgets (offscreen); small files written with segyio in the layouts of the real ones."""
import numpy as np
import pytest

from segy_files import require_segyio

require_segyio()

from segy_files import (radar_traces, write_channel_file, write_pass_file,  # noqa: E402
                        write_segy)

E0, N0 = 500000.0, 5800000.0                    # in EPSG:25832, the store's CRS
N = 40
STEP = 0.07
SIDES = {1: 0.5, 2: 0.0, 3: -0.5}               # channel -> m left of the direction of travel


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

    def make(store, project, provider=None):
        dlg = AddDataDialog(fake_iface, store, None, provider=provider, project=project)
        dlg.show()
        qgis_app.processEvents()
        made.append(dlg)
        return dlg

    yield make
    for dlg in made:
        dlg.close()
        dlg.deleteLater()
    qgis_app.processEvents()


def _track(side: float, north: float = 0.0, n: int = N):
    """Walked east (left is north), ``side`` m to the left of the swath's middle."""
    return np.c_[E0 + np.arange(n) * STEP, np.full(n, N0 + north + side)]


def _channel_files(folder, swath: str, north: float = 0.0, n: int = N):
    return [write_channel_file(folder / f"{swath}_C{c}.sgy", _track(side, north, n),
                               side_dt_ns=0.0967) for c, side in SIDES.items()]


def _type(edit, text):
    edit.setText(text)
    edit.editingFinished.emit()


def _rows(dlg):
    box = dlg.files_box
    return [box.table.item(r, 0).text() for r in range(box.table.rowCount())]


def test_the_channel_files_of_two_swaths_come_in_by_their_own_positions(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    files = _channel_files(tmp_path, "Site_009") + _channel_files(tmp_path, "Site_010", 3.0, 41)
    dlg = make_dialog(st, prj)
    dlg.set_files([str(p) for p in reversed(files)])
    box = dlg.radar_box
    assert (dlg._reader(), dlg.method_combo.currentData()) == ("segy_radar", "gpr")
    assert _rows(dlg) == [p.name for p in files]                   # swath by swath, by channel
    assert box.position() == "gps" and box.by_gps.text() == "Positions in the file"
    assert box.interval_combo.isVisible() and box.interval_combo.currentData() == "0.1ps"
    assert "Site_009_C1.txt beside it gives a sample interval of 0.0967 ns" in \
        box.interval_note.text()
    assert box.crs_widget.isVisible() and box.crs_widget.crs().authid() == "EPSG:25832"
    assert "names no CRS" in box.crs_note.text()                   # the project's proposed
    _type(box.velocity_edit, "0,1")
    dlg._refresh()
    fb = dlg.files_box
    assert fb.summary_label.text() == ("2 swaths, 6 radargrams: 2 new profiles from the "
                                       "positions in the files")
    assert [fb.offset(r) for r in range(6)] == [0.5, 0.0, -0.5] * 2   # measured, + left
    assert {fb.status(r) for r in range(6)} == {"Ready"}
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert sorted(p.name for p in st.profiles()) == ["Site_009", "Site_010"]
    for profile in st.profiles():
        datasets = sorted(st.datasets(profile.id), key=lambda d: d.name)
        assert [d.reader for d in datasets] == ["segy_radar"] * 3
        o = datasets[0].reader_options
        assert (o["position"], o["crs"], o["interval_unit"]) == ("gps", "EPSG:25832", "0.1ps")
        assert [d.reader_options.get("lateral_offset") for d in datasets] == [0.5, None, -0.5]
        assert all(d.reader_options["time_zero_from"] == "first_arrival" for d in datasets)


def test_a_pass_file_is_one_row_per_channel_and_one_file_on_disk(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    from groundwork_geophysics.section.data import SectionDataProvider
    st, prj = project_store
    tracks = [_track(side) for side in SIDES.values()]
    path = write_pass_file(tmp_path / "2025-01-17-004.sgy", tracks)
    provider = SectionDataProvider(st)
    dlg = make_dialog(st, prj, provider)
    dlg.set_files([str(path)])
    box = dlg.radar_box
    assert _rows(dlg) == [f"{path.name}, channel {c}" for c in SIDES]
    assert box.crs_widget.crs().authid() == "EPSG:25832"
    assert box.crs_note.text() == "Named in the file's text header."
    assert "its text header says the unit is picoseconds" in box.interval_note.text()
    assert "All channels of a pass are in one SEG-Y file" in dlg.files_box.note_label.text()
    _type(box.velocity_edit, "0,1")
    dlg._refresh()
    assert [dlg.files_box.offset(r) for r in range(3)] == [0.5, 0.0, -0.5]
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    (profile,) = st.profiles()
    datasets = sorted(st.datasets(profile.id), key=lambda d: d.reader_options["channel"])
    assert [d.reader_options["channel"] for d in datasets] == [1, 2, 3]
    assert len({d.source_path for d in datasets}) == 1             # one file, linked thrice
    assert datasets[1].name == "2025-01-17-004 channel 2"
    assert "Channel 2 of 3 in the file (in-line 2)" in datasets[1].provenance["note"]
    group = provider.channels(profile.id)
    assert [c.number for c in group.channels] == [1, 2, 3]
    _profile, reads = provider.radar_reads(profile.id)
    assert all(not r.error for r in reads)
    # what a channel shows is that channel's traces
    held = {r.dataset.reader_options["channel"]: r for r in reads}
    assert set(held) == {1, 2, 3}

    # Dataset info names the file and the channel, and measures that channel's first arrival
    from groundwork_geophysics.ui.dataset_info_dialog import DatasetInfoDialog
    info = DatasetInfoDialog(st, datasets[1].id, None, provider, prj)
    assert path.name in info.detected.text() and "(in-line 2)" in info.detected.text()
    assert info.radar_box.first_arrival() is not None
    info.close()

    # Package Project takes the one file once
    from groundwork_geophysics.ui.package_project import make_plan
    prj.setFileName(str(tmp_path / "survey.qgz"))
    assert prj.write()
    plan = make_plan(prj, st, provider)
    assert [item.source.name for item in plan.items if item.kind == "data"] == [path.name]


def test_the_method_chosen_decides_between_radargram_and_seismic_section(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    path = write_pass_file(tmp_path / "pass.sgy", [_track(side) for side in SIDES.values()])
    dlg = make_dialog(st, prj)
    dlg.set_files([str(path)])
    assert dlg.files_box.isVisible() and len(_rows(dlg)) == 3
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("refl"))
    assert dlg._reader() == "segy" and not dlg.files_box.isVisible()
    assert dlg._path() == str(path)                                # the file, not a channel
    assert "3D volume" in dlg.summary_label.text()                 # as a section it is one
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("gpr"))
    assert dlg._reader() == "segy_radar" and len(_rows(dlg)) == 3

    seismic = write_segy(tmp_path / "line.sgy", radar_traces(20, 32), dt_us=100, fmt=5,
                         text="STACK OF LINE 4")
    dlg.set_files([str(seismic)])
    assert (dlg._reader(), dlg.method_combo.currentData()) == ("segy", "refl")
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("gpr"))
    box = dlg.radar_box
    assert dlg._reader() == "segy_radar" and box.isVisible()
    assert box.interval_combo.currentData() == "ps"               # 3.2 ns: the only radar one
    assert "names no unit" in box.interval_note.text()


def test_another_reading_of_the_interval_is_kept_and_read_with(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    (path, *_rest) = _channel_files(tmp_path, "Site_009")
    dlg = make_dialog(st, prj)
    dlg.set_files([str(path)])
    box = dlg.radar_box
    assert "6.2 ns" in box.facts_label.text()                      # 64 × 0.0967 ns
    box.interval_combo.setCurrentIndex(box.interval_combo.findData("ps"))
    box.interval_combo.activated.emit(box.interval_combo.currentIndex())
    assert "61.9 ns" in box.facts_label.text()
    assert box.interval_combo.currentData() == "ps"
    assert "as you chose" in box.interval_note.text()
    _type(box.velocity_edit, "0,1")
    dlg._refresh()
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    (dataset,) = st.datasets(st.profiles()[0].id)
    assert dataset.reader_options["interval_unit"] == "ps"
    assert dataset.provenance["step"] == pytest.approx(0.967e-9)


def test_a_radar_segy_without_positions_is_placed_on_a_line(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    path = write_segy(tmp_path / "plain.sgy", radar_traces(20, 32), dt_us=100, fmt=5,
                      text="GPR line 3")
    dlg = make_dialog(st, prj)
    dlg.set_files([str(path)])
    box = dlg.radar_box
    assert not box.by_gps.isVisible() and box.position() == "spacing"
    assert box.position_note.text() == "The file holds no distances along the line."
    _type(box.velocity_edit, "0,1")
    _type(box.spacing_edit, "0,05")
    dlg.placement.select_source("points")
    dlg.placement.set_points(E0, N0, E0 + 2.0, N0)
    dlg._refresh()
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    (dataset,) = st.datasets(st.profiles()[0].id)
    assert dataset.reader_options["position"] == "spacing"


def test_what_is_missing_is_named_above_the_files_and_under_its_field(
        qgis_app, make_dialog, project_store, tmp_path):
    """The summary and the field say what to enter, not only "the settings above"."""
    from groundwork_geophysics.ui.notes import WARNING
    from groundwork_geophysics.ui.trace_fields import NO_SPACING
    st, prj = project_store
    dlg = make_dialog(st, prj)
    dlg.set_files([str(p) for p in _channel_files(tmp_path, "Site_009")])
    box, fb = dlg.radar_box, dlg.files_box
    assert fb.summary_label.text() == (
        "1 swath, 3 radargrams: 1 new profile from the positions in the files. 3 cannot be "
        "added yet. Type a velocity or a dielectric constant.")
    assert box.velocity_note.isVisible() and box.velocity_note.kind() == WARNING
    assert box.velocity_note.text() == "Type a velocity or a dielectric constant."
    _type(box.velocity_edit, "0,1")
    dlg._refresh()
    assert box.velocity_note.text() == "" and box.velocity_note.kind() is None
    assert "cannot be added" not in fb.summary_label.text()
    box.by_spacing.click()                                  # the spacing is now needed
    assert box.spacing_note.isVisible() and box.spacing_note.kind() == WARNING
    assert box.spacing_note.text() == NO_SPACING
    assert fb.summary_label.text().endswith(NO_SPACING)
    _type(box.spacing_edit, "0,05")
    assert not box.spacing_note.isVisible()


def test_a_coordinate_file_still_to_choose_is_said_under_it(qgis_app, tmp_path):
    from groundwork_geophysics.readers import segy_radar
    from groundwork_geophysics.ui.notes import WARNING
    from groundwork_geophysics.ui.radar_box import RadarBox
    from groundwork_geophysics.ui.trace_fields import NO_TABLE
    path = _channel_files(tmp_path, "Site_009")[0]
    box = RadarBox()
    box.set_info(segy_radar.inspect(str(path)), str(path))
    box.by_table.click()
    assert box.coords.note.text() == NO_TABLE and box.coords.note.kind() == WARNING


def test_time_zero_shows_two_decimals_and_the_interval_one_format(
        qgis_app, make_dialog, project_store, tmp_path):
    import re
    st, prj = project_store
    dlg = make_dialog(st, prj)
    dlg.set_files([str(p) for p in _channel_files(tmp_path, "Site_009")])
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg._refresh()
    texts = [dlg.files_box.time_zero_text(r) for r in range(3)]
    assert all(re.fullmatch(r"\d+\.\d\d ns \((first arrival|from the file)\)", t)
               for t in texts), texts
    # the sample interval as the note beside its reading says it, also in the facts line
    assert "a sample interval of 0.0967 ns" in dlg.radar_box.interval_note.text()
    assert " · 0.0967 ns · " in dlg.summary_label.text()


def test_the_file_field_and_everything_kept_name_the_file_not_the_channel(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    import json

    from groundwork_geophysics.readers.errors import plain_error
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.dataset_info_dialog import DatasetInfoDialog
    from groundwork_geophysics.ui.package_project import make_plan
    st, prj = project_store
    path = write_pass_file(tmp_path / "2025-01-17-004.sgy",
                           [_track(side) for side in SIDES.values()])
    provider = SectionDataProvider(st)
    dlg = make_dialog(st, prj, provider)
    dlg.set_files([str(path)])
    assert dlg.file_edit.text() == str(path)                       # the file's path only
    assert dlg._path() == f"{path}|channel=1"                      # read as its channel
    assert _rows(dlg)[0] == f"{path.name}, channel 1"              # the channel: in the table
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg._refresh()
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    (profile,) = st.profiles()
    kept = [json.dumps([d.name, d.source_path, d.provenance], default=str)
            for d in st.datasets(profile.id)]
    assert len(kept) == 3 and not any("|channel" in k for k in kept)
    info = DatasetInfoDialog(st, st.datasets(profile.id)[0].id, None, provider, prj)
    assert "|channel" not in info.detected.text()
    info.close()
    prj.setFileName(str(tmp_path / "survey.qgz"))
    assert prj.write()
    plan = make_plan(prj, st, provider)
    assert not any("|channel" in str(item.source) for item in plan.items)
    line = plain_error(ValueError("the file cannot be read"), f"{path}|channel=2")
    assert line.startswith(f"{path.name}: ") and "|channel" not in line


def test_many_radar_files_look_at_each_file_once_and_show_that_they_work(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown, monkeypatch):
    """Each file's headers are scanned once and each channel's place beside the line is
    measured once, however often the rows are checked; choosing and adding show the wait
    cursor and Add a progress with Cancel."""
    from groundwork_geophysics.core import array_swaths
    from groundwork_geophysics.readers import segy_radar
    from groundwork_geophysics.ui import add_data_dialog
    from qgis.PyQt.QtWidgets import QApplication
    files = [p for k in range(4) for p in _channel_files(tmp_path, f"Site_{k:03d}", 3.0 * k)]
    segy_radar._CACHE.clear()
    scans, offsets, cursors, progress = [], [], [], []
    real_scan, real_offset = segy_radar._scan, array_swaths.measured_offset
    monkeypatch.setattr(segy_radar, "_scan", lambda *a: scans.append(a[2]) or real_scan(*a))
    monkeypatch.setattr(array_swaths, "measured_offset",
                        lambda *a: offsets.append(1) or real_offset(*a))
    real_cursor = QApplication.setOverrideCursor
    monkeypatch.setattr(QApplication, "setOverrideCursor",
                        staticmethod(lambda c: cursors.append(1) or real_cursor(c)))
    real_progress = add_data_dialog.AddDataDialog._progress
    monkeypatch.setattr(add_data_dialog.AddDataDialog, "_progress",
                        lambda self, n, *a: progress.append(n) or real_progress(self, n, *a))
    st, prj = project_store
    dlg = make_dialog(st, prj)
    dlg.set_files([str(p) for p in files])
    assert cursors and progress == [12]                         # choosing: cursor and progress
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg._refresh()
    dlg._refresh()
    cursors.clear()
    progress.clear()
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert cursors and progress == [12]                         # adding: cursor and progress
    assert sorted(map(str, scans)) == sorted(map(str, files))   # each file's headers once
    assert len(offsets) == 12                                   # each channel's place once


def test_cancel_while_many_radar_files_are_looked_at_keeps_the_files_chosen_before(
        qgis_app, make_dialog, project_store, tmp_path, monkeypatch):
    from qgis.PyQt.QtWidgets import QProgressDialog
    first = _channel_files(tmp_path, "Site_000", 0.0)
    more = [p for k in range(1, 4) for p in _channel_files(tmp_path, f"Site_{k:03d}", 3.0 * k)]
    st, prj = project_store
    dlg = make_dialog(st, prj)
    dlg.set_files([str(p) for p in first])
    rows = dlg.files_box.targets()
    asked = []

    def cancelled(self):
        asked.append(self.labelText())
        return len(asked) > 2
    monkeypatch.setattr(QProgressDialog, "wasCanceled", cancelled)
    dlg.set_files([str(p) for p in first + more])
    assert asked[:2] == ["Looking at file 1 of 12…", "Looking at file 2 of 12…"]
    assert dlg.files_box.targets() == rows                     # as before the Cancel
    monkeypatch.setattr(QProgressDialog, "wasCanceled", lambda self: False)
    dlg.set_files([str(p) for p in first + more])
    assert len(dlg.files_box.targets()) == 12


def test_the_files_table_takes_the_height_the_dialog_has_left(
        qgis_app, make_dialog, project_store, tmp_path):
    from groundwork_geophysics.ui.add_data_files import MAX_TABLE_HEIGHT
    st, prj = project_store
    files = [p for k in range(4) for p in _channel_files(tmp_path, f"Site_{k:03d}", 3.0 * k)]
    dlg = make_dialog(st, prj)
    dlg.set_files([str(p) for p in files])
    table = dlg.files_box.table
    assert dlg.minimumSizeHint().height() <= 580
    dlg.resize(760, 580)
    qgis_app.processEvents()
    small = table.height()
    assert small >= min(MAX_TABLE_HEIGHT, table.maximumHeight())
    dlg.resize(1200, 1400)
    qgis_app.processEvents()
    assert table.height() == table.maximumHeight() > small     # every row, no scrolling