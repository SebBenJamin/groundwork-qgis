"""Add Data with the files of a pulseEKKO array: the transmitter/receiver combinations of one
pass listed together (two of them at the same sideways position, each its own record), the
traces placed by the GPS positions in the trace headers, a new profile along the middle
combination's track (which comes back beside itself), and slices that put every trace where it was
recorded. Driven through the dialog's widgets (offscreen); made-up files in the layout of real
ones."""
import numpy as np
import pytest

from gpr_files import write_pulseekko

NS = 1e-9
PTS = 40
STEP = 0.5                                      # m between traces
OUT = 20                                        # traces on the way out, as many back
#: file -> (receiver x, transmitter x, amplitude of its record)
COMBOS = {"Site-ch1-sq1": (-0.6, -1.2, 100), "Site-ch3-sq1": (-0.6, 0.0, 200),
          "Site-ch3-sq2": (-1.2, 0.6, 300), "Site-ch5-sq1": (0.6, 0.0, 400)}
LON0, LAT0 = 9.0, 50.0                          # the central meridian of EPSG:25832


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


def _track():
    """Metres east and north of the start: out along y=0, round a turn, back along y=3."""
    out = np.c_[np.arange(OUT) * STEP, np.zeros(OUT)]
    back = np.c_[(OUT - 1 - np.arange(OUT)) * STEP, np.full(OUT, 3.0)]
    return np.vstack([out, back])


def _heading_left(track):
    head = np.gradient(track, axis=0)
    head /= np.hypot(*head.T)[:, None]
    return np.c_[-head[:, 1], head[:, 0]]


def _lonlat(metres):
    """Longitude and latitude of positions given in metres east and north of the start."""
    m = np.asarray(metres, float)
    return np.c_[LON0 + m[:, 0] / (111320.0 * np.cos(np.radians(LAT0))),
                 LAT0 + m[:, 1] / 110574.0]


def _files(folder, missing=()):
    """The combination files of one swath: the GPS of each is the track of its antennas' middle
    (to the left of the direction of travel by minus the middle of receiver and transmitter),
    ``missing``: traces of the first file without a fix."""
    track = _track()
    left = _heading_left(track)
    paths = []
    for name, (rx, tx, strength) in COMBOS.items():
        a = np.zeros((len(track), PTS), np.float32)
        a[:, 24:] = strength                                       # from 12 ns after time zero
        gps = _lonlat(track + (-(rx + tx) / 2) * left)
        if name == "Site-ch1-sq1":
            gps[list(missing)] = np.nan
        paths.append(write_pulseekko(
            folder / f"{name}.dt1", a, 20.0, bytes_per_point=4, hd_data_type="I*2",
            gps=np.c_[gps, np.full(len(gps), 100.0)], rx_x=rx, tx_x=tx, time_of_day=74355.19,
            time_zero_word=12.0, timezero_point=5, trace_window_ns=20.0 / PTS * 1000))
    return paths


def _type(edit, text):
    edit.setText(text)
    edit.editingFinished.emit()


def _ready(dlg, files):
    dlg.set_files([str(p) for p in files])
    box = dlg.radar_box
    _type(box.velocity_edit, "0,1")
    box.set_zero("ground")
    box.by_gps.setChecked(True)
    dlg._refresh()


def test_the_combinations_of_a_pass_are_listed_together_each_its_own_record(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    files = _files(tmp_path)
    dlg = make_dialog(st, prj)
    dlg.set_files([str(p) for p in reversed(files)])               # chosen in no order
    box = dlg.files_box
    names = [box.table.item(r, 0).text() for r in range(box.table.rowCount())]
    assert [n.split(".dt1")[0] for n in names] == sorted(COMBOS)   # by name; none dropped
    assert "(antennas 0.6 m apart)" in names[0] and "(antennas 1.8 m apart)" in names[2]
    assert [box.offset(r) for r in range(4)] == [0.9, 0.3, 0.3, -0.3]     # stated, as the table opens
    assert len({box.place(r).group for r in range(4)}) == 1
    assert "number of traces and the time of day" in box.note_label.text()
    assert dlg.radar_box.by_gps.isVisible() and not dlg.radar_box.by_gps.isChecked()
    assert "GPS positions" in dlg.radar_box.position_note.text()


def test_the_traces_are_placed_by_the_gps_of_the_files_on_a_profile_along_the_middle_one(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    dlg = make_dialog(st, prj)
    _ready(dlg, _files(tmp_path))
    box = dlg.files_box
    assert box.summary_label.text() == ("1 swath, 4 radargrams: 1 new profile from the files' "
                                        "GPS positions")
    assert {box.status(r) for r in range(4)} == {"Ready"}
    # measured from the coordinates, to the middle combination's track (ch3-sq1, +0.3)
    assert [box.offset(r) for r in range(4)] == [0.6, 0.0, 0.0, -0.6]
    assert box.table.cellWidget(0, box.BESIDE).isReadOnly()
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    (profile,) = st.profiles()
    assert profile.name == "Site 20:39:15"
    datasets = {d.name.split(" ")[0]: d for d in st.datasets(profile.id)}
    assert sorted(datasets) == sorted(COMBOS)                      # one dataset per file
    for d in datasets.values():
        assert d.reader_options["position"] == "gps" and "positions_file" not in d.reader_options
    assert [datasets[n].reader_options.get("lateral_offset") for n in sorted(COMBOS)] == [
        0.6, None, None, -0.6]
    # the line starts where the first fix is: the central meridian, east 500000 m
    assert profile.xy[0][0] == pytest.approx(500000.0 + 0.0, abs=0.01 + 0.31)
    assert profile.chainage.length == pytest.approx(2 * (OUT - 1) * STEP + 3.0, abs=0.5)


def test_the_slices_put_every_trace_where_it_was_recorded(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY,
                           QgsProject)

    from groundwork_geophysics.section import time_slices as sl
    from groundwork_geophysics.section.data import SectionDataProvider
    st, prj = project_store
    dlg = make_dialog(st, prj)
    _ready(dlg, _files(tmp_path))
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    (profile,) = st.profiles()
    plain = sl.SliceOptions(cell=0.2, fill=0, dewow=False, background=False, level=False)
    result = sl.time_slices(st, SectionDataProvider(st), [profile.id],
                            [(10 * NS, 18 * NS)], plain)
    assert result.used == 4 and result.left_out == []
    grid = result.grids[0]
    to_store = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"),
                                      QgsCoordinateReferenceSystem(st.crs_authid),
                                      QgsProject.instance())
    track, left = _track(), _heading_left(_track())
    for name, (rx, tx, strength) in COMBOS.items():
        if name == "Site-ch3-sq2":
            continue
        if name.startswith("Site-ch3"):    # two records at one place: the cell holds both
            strength = (200 + 300) / 2
        own = track + (-(rx + tx) / 2) * left
        for i in (3, 12, OUT + 5, 2 * OUT - 4):                    # on the way out and back
            p = to_store.transform(QgsPointXY(*_lonlat(own[i:i + 1])[0]))
            col = int((p.x() - grid.x0) / grid.cell)
            row = int((grid.y_top - p.y()) / grid.cell)
            assert grid.values[row, col] == pytest.approx(strength, abs=0.5), (name, i)


def test_traces_without_a_fix_are_placed_between_the_fixes_and_the_file_says_so(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    dlg = make_dialog(st, prj)
    _ready(dlg, _files(tmp_path, missing=(5, 6, 7)))
    assert {dlg.files_box.status(r) for r in range(4)} == {"Ready"}
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    (profile,) = st.profiles()
    first = next(d for d in st.datasets(profile.id) if d.name.startswith("Site-ch1-sq1"))
    assert any("3 of 40 traces have no GPS fix" in n for n in first.provenance["notes"])


def test_a_file_without_gps_cannot_be_placed_by_it(
        qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    files = _files(tmp_path)
    plain = write_pulseekko(tmp_path / "Site-ch7-sq1.dt1", np.zeros((2 * OUT, PTS), np.float32),
                            20.0, bytes_per_point=4, rx_x=1.8, tx_x=1.2, time_of_day=74355.19)
    dlg = make_dialog(st, prj)
    _ready(dlg, files + [plain])
    box = dlg.files_box
    row = [box.table.item(r, 0).text().startswith("Site-ch7-sq1") for r in range(5)].index(True)
    assert "no GPS positions" in box.status(row)


def test_one_file_is_placed_by_its_gps_on_a_new_profile_along_its_track(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    (path,) = [p for p in _files(tmp_path) if p.name.startswith("Site-ch3-sq1")]
    dlg = make_dialog(st, prj)
    dlg.set_files([str(path)])
    box = dlg.radar_box
    _type(box.velocity_edit, "0,1")
    box.set_zero("ground")
    box.by_gps.setChecked(True)
    dlg._refresh()
    assert dlg._line is not None and dlg._line_error == ""
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    (profile,) = st.profiles()
    (dataset,) = st.datasets(profile.id)
    assert dataset.reader_options["position"] == "gps"
    # the track went out and came back 3 m beside itself
    # (the antenna lies 0.3 m left of the track, so it cuts the corner a little short)
    assert profile.chainage.length == pytest.approx(2 * (OUT - 1) * STEP + 3.0, abs=1.0)
