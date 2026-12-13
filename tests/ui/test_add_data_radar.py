"""Add Data with a radar file (GSSI .dzt, pulseEKKO .dt1 + .hd): the Radargram group instead of
the table and Z rows, a radargram hung with the velocity and time zero typed, fitted to the
line's length on request. Driven programmatically (offscreen)."""
import numpy as np
import pytest

from gpr_files import write_dzt, write_pulseekko

NS = 1e-9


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

    def make(store, profile_id=None, project=None, provider=None):
        dlg = AddDataDialog(fake_iface, store, profile_id, provider=provider, project=project)
        dlg.show()
        qgis_app.processEvents()
        made.append(dlg)
        return dlg

    yield make
    for dlg in made:
        dlg.close()
        dlg.deleteLater()
    qgis_app.processEvents()


def _radargram(n=196, ns=64, arrival=10):
    """Quiet traces with a strong direct wave at sample ``arrival`` (the first two samples are
    the GSSI counter and marks, as in real files)."""
    a = np.zeros((n, ns), np.int32)
    a[:, arrival:arrival + 3] = (8000, -12000, 6000)
    a[:, 0] = np.arange(n) - 32768
    a[:, 1] = -7168
    return a


def _profile(store, length=20.0, name="P1"):
    from groundwork_geophysics.core.model import profile_from_polyline
    p = profile_from_polyline(name, store.crs_authid,
                              np.array([[1000.0, 2000.0], [1000.0 + length, 2000.0]]))
    store.save_profile(p)
    return p


def _type(edit, text):
    edit.setText(text)
    edit.editingFinished.emit()


def test_a_dzt_on_an_existing_profile_is_a_radargram(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    path = write_dzt(tmp_path / "AAA_____023.DZT", _radargram(), 64.0, scans_per_metre=10.0)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    box = dlg.radar_box
    assert dlg.format_combo.currentData() == "gssi_dzt"
    assert box.isVisible() and not dlg.segy_box.isVisible() and not dlg.z_combo.isVisible()
    assert not dlg.columns_group.isVisible() and not dlg.table_options.isVisible()
    assert dlg.method_combo.currentData() == "gpr"
    assert box.by_file.isChecked()
    # time zero estimated from the first arrival on the preview read (counter samples skipped)
    assert box.options()["time_zero"] == pytest.approx(10 * NS)
    assert box.time_zero_note.text() == ("estimated from the first arrival (first break "
                                         "of the direct wave)")
    assert "Type a velocity or a dielectric constant." in dlg.missing_label.text()
    _type(box.velocity_edit, "0,1")
    box.set_zero("ground")
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("refl"))   # never a model
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert d.kind == "gpr_section" and d.reader == "gssi_dzt" and d.quantity == "amplitude"
    o = d.reader_options
    assert (o["position"], o["zero"]) == ("file", "ground")
    assert o["velocity"] == pytest.approx(1.0e8) and o["time_zero"] == pytest.approx(10 * NS)
    assert "fit_length" not in o and "datum" not in o
    assert d.name == "AAA_____023 (270MHz)"


def test_the_summary_speaks_of_ns_and_depth(qgis_app, make_dialog, project_store, tmp_path):
    from groundwork_geophysics.core.numbers import fmt_count
    path = write_dzt(tmp_path / "a.dzt", _radargram(), 64.0, scans_per_metre=10.0)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    _type(dlg.radar_box.velocity_edit, "0,1")
    # the last sample (63 ns) lies 53 ns below time zero: 2.65 m at 0.1 m/ns
    assert dlg.summary_label.text() == (f"{fmt_count(196)} traces × {fmt_count(64)} samples · "
                                        "1 ns · 0 – 64 ns · to 2.7 m depth")


def test_the_file_is_read_once_for_the_preview_and_the_add(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown, monkeypatch):
    from groundwork_geophysics import readers
    path = write_dzt(tmp_path / "a.dzt", _radargram(), 64.0, scans_per_metre=10.0)
    st, prj = project_store
    p = _profile(st)
    reads = []
    real = readers.read
    monkeypatch.setattr(readers, "read", lambda *a, **k: reads.append(a) or real(*a, **k))
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    _type(dlg.radar_box.velocity_edit, "0,1")
    _type(dlg.radar_box.time_zero_edit, "12")
    dlg.radar_box.set_zero("datum")
    _type(dlg.radar_box.datum_edit, "100")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert len(reads) == 1


def test_the_line_length_is_compared_and_the_file_fitted(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    from groundwork_geophysics.section.placement_resolve import ProfileLayout, resolve
    path = write_dzt(tmp_path / "a.dzt", _radargram(), 64.0, scans_per_metre=10.0)  # 19.5 m
    st, prj = project_store
    p = _profile(st, 20.0)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    box = dlg.radar_box
    assert (box.from_edit.text(), box.to_edit.text()) == ("0", "19.5")
    assert box.fit_check.isVisibleTo(dlg) and not box.fit_check.isChecked()
    _type(box.to_edit, "20")
    assert box.length_label.text() == ("The file is 19.5 m long, the stretch from From to To "
                                       "20 m (2.6 % longer).")
    box.fit_check.setChecked(True)
    _type(box.velocity_edit, "0,1")
    box.set_zero("ground")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert "fit_length" not in d.reader_options and "span" not in d.reader_options
    dmap = resolve(st.profile(p.id), st.station_sets(p.id), d, ProfileLayout()).map
    assert dmap([0.0, 19.5]) == pytest.approx([0.0, 20.0])


def test_fitting_against_the_profile_direction(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    from groundwork_geophysics.section.placement_resolve import ProfileLayout, resolve
    path = write_dzt(tmp_path / "a.dzt", _radargram(), 64.0, scans_per_metre=10.0)
    st, prj = project_store
    p = _profile(st, 20.0)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    dlg.placement._expand()
    combo = dlg.placement.zero_combo
    combo.setCurrentIndex(combo.findData("end"))
    combo.activated.emit(combo.currentIndex())
    box = dlg.radar_box
    assert (box.from_edit.text(), box.to_edit.text()) == ("20", "0.5")
    _type(box.to_edit, "0")
    box.fit_check.setChecked(True)
    _type(box.velocity_edit, "0,1")
    box.set_zero("ground")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    dmap = resolve(st.profile(p.id), st.station_sets(p.id), d, ProfileLayout()).map
    assert dmap([0.0, 19.5]) == pytest.approx([20.0, 0.0])


def test_typing_to_before_from_says_the_file_runs_against_the_profile(
        qgis_app, make_dialog, project_store, tmp_path):
    """The placement row's "Distance 0 is at" keeps what was chosen; From and To decide,
    and a note under them says which way the file runs."""
    from groundwork_geophysics.ui.radar_box import AGAINST_NOTE
    st, prj = project_store
    p = _profile(st, 140.0)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(_long_file(tmp_path))
    box = dlg.radar_box
    assert dlg.placement.zero_combo.currentData() == "start"
    assert box.direction_note.text() == "" and not box.direction_note.isVisibleTo(dlg)
    _type(box.from_edit, "136,8")
    _type(box.to_edit, "25,5")
    assert box.direction_note.text() == AGAINST_NOTE
    assert box.direction_note.isVisibleTo(dlg)
    assert (box.from_edit.text(), box.to_edit.text()) == ("136,8", "25,5")   # as typed
    _type(box.to_edit, "200")
    assert not box.direction_note.isVisibleTo(dlg)


def _long_file(tmp_path):
    """A 124 m file (1241 traces, 10 a metre)."""
    return write_dzt(tmp_path / "long.dzt", _radargram(n=1241), 64.0, scans_per_metre=10.0)


def _add_between(make_dialog, st, prj, p, path, start, end, fit):
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    box = dlg.radar_box
    _type(box.from_edit, start)
    _type(box.to_edit, end)
    box.fit_check.setChecked(fit)
    _type(box.velocity_edit, "0,1")
    box.set_zero("ground")
    dlg.accept()
    assert dlg.result() == 1
    return dlg


@pytest.mark.parametrize("start, end, fit, expected", [
    ("25,5", "136,8", True, [25.5, 136.8]),
    ("136,8", "25,5", True, [136.8, 25.5]),
    ("25,5", "136,8", False, [25.5, 149.5]),
    ("136,8", "25,5", False, [136.8, 12.8])])
def test_a_file_fitted_between_two_points_of_the_profile(
        qgis_app, make_dialog, project_store, tmp_path, start, end, fit, expected):
    from groundwork_geophysics.section.placement_resolve import ProfileLayout, resolve
    st, prj = project_store
    p = _profile(st, 140.0)
    dlg = _add_between(make_dialog, st, prj, p, _long_file(tmp_path), start, end, fit)
    [d] = st.datasets(p.id)
    dmap = resolve(st.profile(p.id), st.station_sets(p.id), d, ProfileLayout()).map
    assert dmap([0.0, 124.0]) == pytest.approx(expected)
    assert "span" not in d.reader_options


def test_untouched_from_and_to_place_the_file_as_before(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    p = _profile(st, 140.0)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(_long_file(tmp_path))
    dlg.placement._expand()
    combo = dlg.placement.zero_combo
    combo.setCurrentIndex(combo.findData("end"))
    combo.activated.emit(combo.currentIndex())
    dlg.placement.offset_spin.setValue(16.9)
    box = dlg.radar_box
    assert (box.from_edit.text(), box.to_edit.text()) == ("123.1", "-0.9")
    _type(box.velocity_edit, "0,1")
    box.set_zero("ground")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert d.reader_options["placement"] == {"zero": pytest.approx(140.0), "direction": -1,
                                             "own": True}
    assert d.reader_options["chainage_offset"] == pytest.approx(16.9)


def test_a_new_line_offers_its_start_and_end(qgis_app, make_dialog, project_store, tmp_path):
    st, prj = project_store
    dlg = make_dialog(st, project=prj)
    dlg.set_file(write_dzt(tmp_path / "a.dzt", _radargram(), 64.0, scans_per_metre=10.0))
    dlg.placement.select_source("points")
    dlg.placement.set_points(1000.0, 2000.0, 1030.0, 2000.0)
    box = dlg.radar_box
    assert (box.from_edit.text(), box.to_edit.text()) == ("0", "30")


def test_a_file_without_a_distance_wheel_asks_for_the_spacing(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    path = write_dzt(tmp_path / "a.dzt", _radargram(), 64.0, scans_per_metre=0.0)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    box = dlg.radar_box
    assert box.by_spacing.isChecked()
    assert box.position_note.text() == "This file was recorded without a distance wheel."
    assert "Enter the trace spacing in metres." in dlg.missing_label.text()
    _type(box.spacing_edit, "0,1")
    _type(box.velocity_edit, "0,1")
    box.set_zero("ground")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert (d.reader_options["position"], d.reader_options["spacing"]) == ("spacing", 0.1)


@pytest.mark.parametrize("chosen", [".DT1", ".HD"])
def test_the_pulseekko_pair_is_added_by_either_file(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown, chosen):
    a = np.zeros((101, 50), np.int16)
    a[:, 12:15] = (3000, -5000, 2000)
    dt1 = write_pulseekko(tmp_path / "LINE00.DT1", a, 50.0, step_m=0.2, timezero_point=13)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_files([dt1.with_suffix(chosen)])
    assert dlg.format_combo.currentData() == "pulseekko"
    assert dlg.radar_box.time_zero_note.text() == "from the file"
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg.radar_box.set_zero("ground")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert d.source_path.endswith("LINE00.DT1") and d.reader == "pulseekko"
    assert d.reader_options["header_file"] == "LINE00.HD"
    assert d.reader_options["time_zero"] == pytest.approx(12 * 50.0 / 50 * NS)


def test_choosing_both_files_of_a_pair_adds_one(qgis_app, make_dialog, project_store, tmp_path):
    a = np.zeros((101, 50), np.int16)
    dt1 = write_pulseekko(tmp_path / "LINE00.DT1", a, 50.0, step_m=0.2, timezero_point=13)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_files([dt1, dt1.with_suffix(".HD")])
    assert dlg._files == [] and dlg._path() == str(dt1)


def test_a_new_header_reads_the_line_again(tmp_path):
    import os
    from groundwork_geophysics.section.data import _companion_mtime
    a = np.zeros((11, 50), np.int16)
    dt1 = write_pulseekko(tmp_path / "LINE00.DT1", a, 50.0)
    before = _companion_mtime(str(dt1), {"header_file": "LINE00.HD"})
    hd = dt1.with_suffix(".HD")
    os.utime(hd, (before + 10, before + 10))
    assert _companion_mtime(str(dt1), {"header_file": "LINE00.HD"}) == before + 10


def test_the_time_zero_choice_and_the_placement_are_remembered(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    first = write_dzt(tmp_path / "a.dzt", _radargram(), 64.0, scans_per_metre=0.0)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(first)
    _type(dlg.radar_box.spacing_edit, "0,1")
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg.radar_box.set_zero("datum")
    _type(dlg.radar_box.datum_edit, "250")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    second = write_dzt(tmp_path / "b.dzt", _radargram(), 64.0, scans_per_metre=0.0)
    again = make_dialog(st, p.id, project=prj)
    again.set_file(second)
    box = again.radar_box
    assert box.zero() == "datum" and box.position() == "spacing"
    assert box.datum_edit.text() == ""
    assert box.spacing_edit.text() == ""
    # the velocity the user gave last is offered, marked so, for a file that states none
    from groundwork_geophysics.ui.radar_box import REMEMBERED_VELOCITY
    assert box.velocity() == pytest.approx(1e8)
    assert box.velocity_note.text() == REMEMBERED_VELOCITY


def test_hanging_on_a_profile_without_heights_is_warned_about(
        qgis_app, make_dialog, project_store, tmp_path):
    from groundwork_geophysics.ui.add_data_dialog import NO_HEIGHTS
    path = write_dzt(tmp_path / "a.dzt", _radargram(), 64.0, scans_per_metre=10.0)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg.radar_box.set_zero("ground")
    assert NO_HEIGHTS["ground"] in dlg.warning_label.text()
    assert dlg.add_button.isEnabled()


def test_several_radar_files_each_take_their_own_time_zero(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    from groundwork_geophysics.ui.add_data_files import READY
    st, prj = project_store
    p1, p2 = _profile(st, name="L1"), _profile(st, name="L2")
    a = write_dzt(tmp_path / "L1.dzt", _radargram(arrival=10), 64.0, scans_per_metre=10.0)
    b = write_dzt(tmp_path / "L2.dzt", _radargram(arrival=20), 64.0, scans_per_metre=10.0)
    dlg = make_dialog(st, project=prj)
    dlg.set_files([a, b])
    box = dlg.files_box
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg.radar_box.set_zero("ground")
    assert [box.status(i) for i in range(2)] == [READY, READY]
    assert [box.time_zero_text(i) for i in range(2)] == ["10.00 ns (first arrival)",
                                                          "20.00 ns (first arrival)"]
    assert not box.table.isColumnHidden(box.TIME_ZERO)
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    zeros = {d.profile_id: d.reader_options for d in st.datasets(p1.id) + st.datasets(p2.id)}
    assert zeros[p1.id]["time_zero"] == pytest.approx(10 * NS)
    assert zeros[p2.id]["time_zero"] == pytest.approx(20 * NS)
    assert zeros[p1.id]["velocity"] == zeros[p2.id]["velocity"] == pytest.approx(1.0e8)


def test_adding_several_radar_files_reads_each_file_once(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown, monkeypatch):
    from pathlib import Path

    from groundwork_geophysics.readers import gssi_dzt
    st, prj = project_store
    _profile(st, name="L1")
    _profile(st, name="L2")
    a = write_dzt(tmp_path / "L1.dzt", _radargram(arrival=10), 64.0, scans_per_metre=10.0)
    b = write_dzt(tmp_path / "L2.dzt", _radargram(arrival=20), 64.0, scans_per_metre=10.0)
    whole = []
    real_samples = gssi_dzt._samples

    def counted(path, *args, **kwargs):              # every whole-file read of the samples
        whole.append(Path(path).name)
        return real_samples(path, *args, **kwargs)
    monkeypatch.setattr(gssi_dzt, "_samples", counted)
    dlg = make_dialog(st, project=prj)
    dlg.set_files([a, b])
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg.radar_box.set_zero("ground")
    assert dlg.files_box.time_zero_text(1) == "20.00 ns (first arrival)"
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert sorted(whole) == ["L1.dzt", "L2.dzt"]


def test_the_estimate_from_a_stride_of_traces_is_the_whole_files(tmp_path):
    from groundwork_geophysics import readers
    from groundwork_geophysics.core.trace_section import first_arrival
    from groundwork_geophysics.readers import gssi_dzt
    a = np.repeat(_radargram(n=11, arrival=13), 500, axis=0)      # 5,500 scans
    path = write_dzt(tmp_path / "long.dzt", a, 64.0, scans_per_metre=10.0)
    part = gssi_dzt.sample_traces(path)
    whole = readers.read(path, reader="gssi_dzt").traces
    assert part.n_traces <= 2000 and part.n_samples == whole.n_samples
    assert np.array_equal(part.amplitudes, whole.amplitudes[::3])
    skip = gssi_dzt.inspect(path).reserved
    assert first_arrival(part, skip=skip) == first_arrival(whole, skip=skip)


def test_the_time_zero_column_is_only_for_radar(qgis_app):
    from groundwork_geophysics.ui.add_data_files import FilesBox
    box = FilesBox()
    box.set_files(["a.csv", "b.csv"], [], False)
    assert box.table.isColumnHidden(box.TIME_ZERO)
    box.deleteLater()


def test_a_flex_nx_file_takes_velocity_and_time_zero_from_the_file(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    from gpr_files import write_nx
    path = write_nx(tmp_path / "Scan 003.nx", _radargram().astype(np.float32) / 1000, 64.0,
                    scans_per_unit=10.0)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    box = dlg.radar_box
    assert dlg.format_combo.currentData() == "gssi_nx" and box.isVisible()
    assert dlg.method_combo.currentData() == "gpr" and box.by_file.isChecked()
    assert box.options()["time_zero"] == pytest.approx(2 * NS)          # stated by the file
    assert box.options()["velocity"] == pytest.approx(299792458.0 / 10 ** 0.5)
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert d.kind == "gpr_section" and d.reader == "gssi_nx" and d.name == "Scan 003 (NX15)"


def test_an_impulseradar_channel_takes_time_zero_from_the_header_and_either_file(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    from gpr_files import write_impulseradar
    write_impulseradar(tmp_path / "Line_001_A03.iprb", _radargram(), 12.8, zero_level=10,
                       interval=0.1)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_files([tmp_path / "Line_001_A03.iprh"])        # the header stands for the pair
    box = dlg.radar_box
    assert dlg.format_combo.currentData() == "impulseradar" and box.isVisible()
    assert dlg._file.lower().endswith("line_001_a03.iprb")
    assert dlg.method_combo.currentData() == "gpr" and box.by_file.isChecked()
    assert box.options()["time_zero"] == pytest.approx(10 * 0.2 * NS)    # stated by the file
    _type(box.velocity_edit, "0,1")                        # the file states none
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert d.kind == "gpr_section" and d.reader == "impulseradar"
    assert d.name == "Line_001_A03 (450MHz)"


def test_an_ids_array_file_is_read_as_a_radargram_of_its_own(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    from gpr_files import write_ids_dt
    write_ids_dt(tmp_path / "LA030012.D00", _radargram(ns=512), processed=True,
                 start_time_s=6.5e-9, filters=("Move start time",), spacing=0.1)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(tmp_path / "LA030012.D00")
    box = dlg.radar_box
    assert dlg.format_combo.currentData() == "ids_dt" and box.isVisible()
    assert dlg.method_combo.currentData() == "gpr" and box.by_file.isChecked()
    assert box.options()["time_zero"] == pytest.approx(6.5 * NS)
    _type(box.velocity_edit, "0,1")                        # the file states none
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert d.kind == "gpr_section" and d.reader == "ids_dt" and d.name == "LA030012"


# -- time zero: from the file, or the first arrival ----------------------------------------------
def _ekko(folder, name, arrival, stated):
    """A pulseEKKO line whose direct wave arrives at sample ``arrival`` (1 ns a sample) and
    whose header states time zero at ``stated`` ns."""
    a = np.zeros((101, 50), np.int16)
    a[:, arrival:arrival + 3] = (3000, -5000, 2000)
    return write_pulseekko(folder / name, a, 50.0, step_m=0.2, timezero_point=stated + 1)


def _pick(box, source):
    i = box.time_zero_combo.findData(source)
    box.time_zero_combo.setCurrentIndex(i)
    box.time_zero_combo.activated.emit(i)


def test_the_file_and_the_first_arrival_are_said_where_they_differ(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    from groundwork_geophysics.ui.radar_box import difference_text
    path = _ekko(tmp_path, "LINE00.DT1", 12, 19)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_files([path])
    box = dlg.radar_box
    _type(box.velocity_edit, "0,1")
    box.set_zero("ground")
    assert box.time_zero_note.text() == difference_text(19 * NS, 12 * NS, 1.0e8)
    assert box.time_zero_note.text().endswith("The difference is 35 cm at 0.1 m/ns.")
    assert box.time_zero_combo.currentData() == "file"      # the file's stays the default
    assert dlg.height() <= 580
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert d.reader_options["time_zero"] == pytest.approx(19 * NS)
    assert d.reader_options["time_zero_from"] == "file"


def test_the_first_arrival_is_taken_on_request_and_kept_with_the_dataset(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    path = _ekko(tmp_path, "LINE00.DT1", 12, 19)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_files([path])
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg.radar_box.set_zero("ground")
    _pick(dlg.radar_box, "first_arrival")
    assert dlg.radar_box.time_zero_edit.text() == "12"
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert d.reader_options["time_zero"] == pytest.approx(12 * NS)
    assert d.reader_options["time_zero_from"] == "first_arrival"


def test_an_estimated_time_zero_is_kept_as_the_first_arrival(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    path = write_dzt(tmp_path / "a.dzt", _radargram(arrival=10), 64.0, scans_per_metre=10.0)
    st, prj = project_store
    p = _profile(st)
    dlg = make_dialog(st, p.id, project=prj)
    dlg.set_file(path)
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg.radar_box.set_zero("ground")
    assert dlg.radar_box.time_zero_combo.currentData() == "first_arrival"
    assert dlg.radar_box.options()["time_zero_from"] == "first_arrival"
    _type(dlg.radar_box.time_zero_edit, "11")           # typed over: the user's own
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    [d] = st.datasets(p.id)
    assert d.reader_options["time_zero"] == pytest.approx(11 * NS)
    assert d.reader_options["time_zero_from"] == "user"


def test_the_choice_applies_to_all_files_each_with_its_own_value(
        qgis_app, make_dialog, project_store, tmp_path, warnings_shown):
    st, prj = project_store
    p1, p2 = _profile(st, name="L1"), _profile(st, name="L2")
    a = _ekko(tmp_path, "L1.DT1", 12, 19)
    b = _ekko(tmp_path, "L2.DT1", 24, 30)
    dlg = make_dialog(st, project=prj)
    dlg.set_files([a, b])
    box = dlg.files_box
    _type(dlg.radar_box.velocity_edit, "0,1")
    dlg.radar_box.set_zero("ground")
    assert [box.time_zero_text(i) for i in range(2)] == ["19.00 ns (from the file)",
                                                          "30.00 ns (from the file)"]
    assert "each file gets its own value" in dlg.radar_box.time_zero_combo.toolTip()
    _pick(dlg.radar_box, "first_arrival")
    assert [box.time_zero_text(i) for i in range(2)] == ["12.00 ns (first arrival)",
                                                          "24.00 ns (first arrival)"]
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    got = {d.profile_id: d.reader_options for d in st.datasets(p1.id) + st.datasets(p2.id)}
    assert got[p1.id]["time_zero"] == pytest.approx(12 * NS)
    assert got[p2.id]["time_zero"] == pytest.approx(24 * NS)
    assert {o["time_zero_from"] for o in got.values()} == {"first_arrival"}
