"""Dataset info… of a radargram says where its time zero comes from (the file, the measured
first arrival, or the user), says in one line where the file's value and the first arrival
differ, and switches between the two: for one radargram, or for every channel of an array
swath at once, each channel with its own value. A dataset added before the choice was kept
is not changed by opening and closing the dialog."""
import numpy as np
import pytest

from groundwork_geophysics.core.model import Dataset, file_fingerprint
from groundwork_geophysics.section.data import SectionDataProvider
from groundwork_geophysics.store.gpkg_store import ProjectStore
from groundwork_geophysics.ui import radar_box
from gpr_files import write_ids_dt
from swath_store import CRS, add_profile

NS = 1e-9
STEP = 90e-9 / 512
#: channel -> (the sample the direct wave arrives at, the sample the file states as time zero)
CHANNELS = {1: (21, 37), 2: (21, 37), 3: (72, 88), 4: (22, 37)}


def _traces(arrival: int) -> np.ndarray:
    a = np.zeros((40, 512), np.int16)
    a[:, arrival:arrival + 3] = (8000, -12000, 6000)
    a[:, 200:202] = (900, -900)
    return a


def _swath(folder, channels=CHANNELS, processed=True, options=None):
    """(store, provider, profile): one channel file per entry of ``channels``, as the survey
    software's processed copies that state a start time (``processed``; else raw files that
    state none), added without a stored time zero."""
    from groundwork_geophysics import readers
    store = ProjectStore.create(folder / "p.gpkg", CRS)
    p, s = add_profile(store, "P1", xy=((0.0, 0.0), (2.0, 0.0)))
    for k, (arrival, stated) in channels.items():
        path = write_ids_dt(folder / f"LA{k:02d}0030.{'D00' if processed else 'DT'}",
                            _traces(arrival), channel=k, offset=round(0.12 * (k - 2), 2),
                            processed=processed, start_time_s=stated * STEP if processed else 0.0)
        mt, sha = file_fingerprint(path)
        o = {"velocity": 1.0e8, **(options or {})}
        if k != 2:
            o["lateral_offset"] = round(0.12 * (k - 2), 2)
        store.save_dataset(Dataset(f"c{k}", p.id, s.id, "gpr_section", str(path), mt, sha,
                                   "ids_dt", o, readers.read(path, reader="ids_dt").provenance,
                                   name=path.stem))
    prov = SectionDataProvider(store)
    prov.layers(p.id)
    return store, prov, p


def _dialog(store, prov, dataset_id):
    from groundwork_geophysics.ui.dataset_info_dialog import DatasetInfoDialog
    return DatasetInfoDialog(store, dataset_id, provider=prov)


def _pick(box, source):
    i = box.time_zero_combo.findData(source)
    box.time_zero_combo.setCurrentIndex(i)
    box.time_zero_combo.activated.emit(i)


def _options(store, p) -> dict:
    return {d.id: d.reader_options for d in store.datasets(p.id)}


def _enabled(box, source) -> bool:
    combo = box.time_zero_combo
    return combo.model().item(combo.findData(source)).isEnabled()


def _tip(box, source) -> str:
    from qgis.PyQt.QtCore import Qt
    combo = box.time_zero_combo
    return combo.itemData(combo.findData(source), Qt.ItemDataRole.ToolTipRole)


def test_the_dialog_names_the_channel_and_a_measured_offset_is_not_typed(qgis_app, tmp_path):
    store, prov, _p = _swath(tmp_path)
    dlg = _dialog(store, prov, "c4")
    box = dlg.radar_box
    # the channel first, with where it ran, in the words of its row
    assert dlg.channel_label.text().replace(",", ".") == "Channel 4 of 4 · 0.24 m left of the line"
    assert dlg.windowTitle() == "Dataset info – Channel 4 (LA040030)"
    assert box._rows["offset"][0].text() == "Beside the line (m)"
    # placed by line and offset: the distance can be typed
    assert not box.offset_spin.isReadOnly() and box.offset_note.isHidden()
    dlg.deleteLater()
    # placed by its own coordinates: measured from them, shown, not typed
    other = tmp_path / "xy"
    other.mkdir()
    store2, prov2, _p2 = _swath(other, options={"position": "table", "positions_file": "x.csv"})
    dlg = _dialog(store2, prov2, "c4")
    box = dlg.radar_box
    assert box.offset_spin.isReadOnly() and not box.offset_note.isHidden()
    assert box.offset_note.text() == "Measured from the file's coordinates"
    assert dlg.radar_box.options()["lateral_offset"] == pytest.approx(0.24)   # kept as it was
    dlg.deleteLater()


def test_the_line_says_where_the_file_and_the_first_arrival_differ(qgis_app, tmp_path):
    store, prov, _p = _swath(tmp_path)
    dlg = _dialog(store, prov, "c1")
    box = dlg.radar_box
    assert box.time_zero_combo.currentData() == "file"
    assert box.time_zero_note.text() == radar_box.difference_text(37 * STEP, 21 * STEP, 1.0e8)
    assert box.time_zero_note.text().startswith("The file states 6.50 ns; the first arrival "
                                                "is at 3.69 ns. The difference is 14 cm at ")
    assert box.time_zero_note.wordWrap() and not box.time_zero_note.isHidden()
    assert "time zero 6.5 ns (from the file)," in dlg.display_label.text()
    assert dlg.height() <= 580


def test_no_line_where_they_agree_or_the_file_states_none(qgis_app, tmp_path):
    store, prov, _p = _swath(tmp_path, {1: (21, 24), 2: (21, 21)})      # within 1 ns
    dlg = _dialog(store, prov, "c1")
    box = dlg.radar_box
    assert box.time_zero_note.text() == "" and box.time_zero_note.isHidden()
    assert _enabled(box, "file") and _enabled(box, "first_arrival")


def test_a_file_without_a_time_zero_cannot_be_chosen_and_says_why(qgis_app, tmp_path):
    store, prov, _p = _swath(tmp_path, processed=False,
                             options={"time_zero": 21 * STEP})
    dlg = _dialog(store, prov, "c1")
    box = dlg.radar_box
    assert not _enabled(box, "file") and _tip(box, "file") == radar_box.NO_FILE_VALUE
    assert radar_box.NO_FILE_VALUE in box.time_zero_combo.toolTip()
    assert box.time_zero_note.text() == ""
    # added before the choice was kept: the stored value is the first arrival, said so
    assert box.time_zero_combo.currentData() == "first_arrival"
    assert "(first arrival)" in dlg.display_label.text()


def test_a_file_that_is_not_found_gives_no_first_arrival(qgis_app, tmp_path):
    store, prov, p = _swath(tmp_path)
    (tmp_path / "LA010030.D00").unlink()
    dlg = _dialog(store, prov, "c1")
    box = dlg.radar_box
    assert not _enabled(box, "first_arrival")
    assert _tip(box, "first_arrival") == radar_box.NOT_MEASURABLE
    assert _enabled(box, "file") and box.time_zero_note.text() == ""


def test_opening_and_closing_changes_nothing_in_an_older_dataset(qgis_app, tmp_path):
    store, prov, p = _swath(tmp_path)
    before = _options(store, p)
    dlg = _dialog(store, prov, "c1")
    dlg.accept()
    assert _options(store, p) == before and not dlg.moved and not dlg.time_zero_changed
    assert dlg.swath_report == ""


def test_the_first_arrival_is_chosen_kept_and_taken_back(qgis_app, tmp_path):
    store, prov, p = _swath(tmp_path)
    before = _options(store, p)
    dlg = _dialog(store, prov, "c1")
    _pick(dlg.radar_box, "first_arrival")
    assert dlg.radar_box.time_zero_edit.text() == "3.69"
    assert "time zero 3.69 ns (first arrival)," in dlg.display_label.text()
    dlg.accept()
    after = _options(store, p)
    assert after["c1"]["time_zero"] == pytest.approx(21 * STEP)
    assert after["c1"]["time_zero_from"] == "first_arrival"
    assert dlg.moved and dlg.time_zero_changed and dlg.swath_report == ""
    assert {k: after[k] for k in ("c2", "c3", "c4")} == \
        {k: before[k] for k in ("c2", "c3", "c4")}          # this channel alone
    again = _dialog(store, SectionDataProvider(store), "c1")
    assert again.radar_box.time_zero_combo.currentData() == "first_arrival"
    assert again.radar_box.time_zero_note.text().startswith("The file states 6.50 ns")
    _pick(again.radar_box, "file")                          # and back: the file's value
    again.accept()
    back = _options(store, p)["c1"]
    assert back["time_zero"] == pytest.approx(37 * STEP) and back["time_zero_from"] == "file"


def test_choosing_the_file_for_an_older_dataset_is_kept_without_moving_it(qgis_app, tmp_path):
    store, prov, p = _swath(tmp_path)
    dlg = _dialog(store, prov, "c2")
    _pick(dlg.radar_box, "file")
    dlg.accept()
    got = _options(store, p)["c2"]
    assert got["time_zero"] == pytest.approx(37 * STEP) and got["time_zero_from"] == "file"
    assert not dlg.moved and not dlg.time_zero_changed


def test_a_typed_time_zero_is_the_users_own(qgis_app, tmp_path):
    store, prov, p = _swath(tmp_path)
    dlg = _dialog(store, prov, "c1")
    box = dlg.radar_box
    box.time_zero_edit.setText("5")
    box.time_zero_edit.editingFinished.emit()
    assert box.time_zero_combo.currentData() == "user"
    assert "time zero 5 ns (set by you)," in dlg.display_label.text()
    assert not box.all_channels_check.isEnabled()
    assert box.all_channels_check.toolTip() == radar_box.ALL_CHANNELS_OWN
    box.all_channels_check.setChecked(True)                 # nothing for the other channels
    dlg.accept()
    got = _options(store, p)
    assert got["c1"]["time_zero"] == pytest.approx(5 * NS)
    assert got["c1"]["time_zero_from"] == "user"
    assert "time_zero" not in got["c3"] and dlg.swath_report == ""


def test_a_whole_swath_takes_the_first_arrival_each_channel_its_own(qgis_app, tmp_path):
    store, prov, p = _swath(tmp_path)
    dlg = _dialog(store, prov, "c2")
    box = dlg.radar_box
    assert not box.all_channels_check.isHidden()
    assert box.all_channels_check.text() == "For all 4 channels of this swath"
    _pick(box, "first_arrival")
    box.all_channels_check.setChecked(True)
    dlg.accept()
    got = _options(store, p)
    zeros = {k: round(o["time_zero"] / STEP) for k, o in got.items()}
    assert zeros == {"c1": 21, "c2": 21, "c3": 72, "c4": 22}     # never one number for all
    assert {o["time_zero_from"] for o in got.values()} == {"first_arrival"}
    assert dlg.moved and dlg.swath_report == radar_box_report("first_arrival", 4)
    # and back to what each file states
    back = _dialog(store, SectionDataProvider(store), "c3")
    _pick(back.radar_box, "file")
    back.radar_box.all_channels_check.setChecked(True)
    back.accept()
    zeros = {k: round(o["time_zero"] / STEP) for k, o in _options(store, p).items()}
    assert zeros == {"c1": 37, "c2": 37, "c3": 88, "c4": 37}
    assert back.swath_report == radar_box_report("file", 4)


def radar_box_report(source: str, n: int) -> str:
    from groundwork_geophysics.ui.dataset_info_dialog import SWATH_ZERO
    return SWATH_ZERO[source].format(done=n)


def test_a_channel_without_a_clear_first_arrival_is_left_and_counted(qgis_app, tmp_path):
    from groundwork_geophysics.ui.dataset_info_dialog import SWATH_LEFT
    store, prov, p = _swath(tmp_path)
    (tmp_path / "LA040030.D00").unlink()                    # its file is gone
    before = _options(store, p)["c4"]
    dlg = _dialog(store, prov, "c1")
    _pick(dlg.radar_box, "first_arrival")
    dlg.radar_box.all_channels_check.setChecked(True)
    dlg.accept()
    assert _options(store, p)["c4"] == before
    assert dlg.swath_report == radar_box_report("first_arrival", 3) + \
        SWATH_LEFT["first_arrival"].format(n=1)


def test_a_single_radargram_has_no_swath_choice(qgis_app, tmp_path):
    store, prov, _p = _swath(tmp_path, {1: (21, 37)})
    dlg = _dialog(store, prov, "c1")
    box = dlg.radar_box
    assert box.all_channels_check.isHidden() and box.all_channels() is None


def test_the_time_slices_follow_the_chosen_time_zero(qgis_app, tmp_path):
    """A slice's window is counted from each radargram's time zero: the stored value."""
    from groundwork_geophysics.section.time_slices import _time_zero
    store, prov, p = _swath(tmp_path)
    c3 = next(d for d in store.datasets(p.id) if d.id == "c3")
    assert _time_zero(c3, c3.provenance) == pytest.approx(88 * STEP)
    dlg = _dialog(store, prov, "c3")
    _pick(dlg.radar_box, "first_arrival")
    dlg.accept()
    c3 = next(d for d in store.datasets(p.id) if d.id == "c3")
    assert _time_zero(c3, c3.provenance) == pytest.approx(72 * STEP)
