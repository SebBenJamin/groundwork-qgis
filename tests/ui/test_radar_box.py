"""The Radargram group of Add Data (and, with its vertical rows only, of Dataset Info): the
radar velocity as velocity or dielectric constant, time zero, where time zero lies and how the
traces are placed. Driven programmatically (offscreen)."""
import pytest

from groundwork_geophysics.readers.radar_info import RadarInfo

NS = 1e-9


def info(**kw) -> RadarInfo:
    values = dict(n_traces=19310, n_samples=1024, step=565 * NS / 1024, window=565 * NS,
                  first=0.0, time_zero=None, velocity=None, dielectric=None, antenna="270MHz",
                  frequency_mhz=270.0, trace_step=0.02, start=0.0, length=386.18)
    values.update(kw)
    return RadarInfo(**values)


@pytest.fixture
def box(qgis_app):
    from groundwork_geophysics.ui.radar_box import RadarBox
    made = RadarBox()
    yield made
    made.deleteLater()


def _type(edit, text):
    edit.setText(text)
    edit.editingFinished.emit()


def test_the_facts_line_says_what_the_file_holds(box):
    from groundwork_geophysics.core.numbers import fmt_count, fmt_trim
    box.set_info(info())
    assert box.title() == "Radargram"
    assert box.facts_label.text() == (
        f"{fmt_count(19310)} traces × {fmt_count(1024)} samples · 565 ns · 270MHz · "
        f"{fmt_trim(386.18, 2)} m from the file's trace positions")


def test_the_velocity_fields_fill_each_other_with_a_decimal_comma(box):
    from groundwork_geophysics.core.numbers import fmt_trim
    box.set_info(info())
    _type(box.velocity_edit, "0,1")
    assert box.dielectric_edit.text() == fmt_trim(8.98755, 2)
    assert box.options()["velocity"] == pytest.approx(1.0e8)
    _type(box.dielectric_edit, "4")
    assert box.velocity_edit.text() == fmt_trim(0.299792458 / 2, 4)
    assert box.options()["velocity"] == pytest.approx(0.299792458e9 / 2)
    _type(box.dielectric_edit, "6,25")
    assert box.options()["velocity"] == pytest.approx(0.299792458e9 / 2.5)


def test_a_dielectric_from_the_header_is_shown_with_its_note(box):
    box.set_info(info(dielectric=18.0, velocity=0.299792458e9 / 18 ** 0.5))
    assert box.dielectric_edit.text() == "18"
    assert box.velocity_note.text() == ("from the file's header (an instrument setting; "
                                        "check it)")
    assert box.velocity_note.isVisibleTo(box)
    assert box.options()["velocity"] == pytest.approx(0.299792458e9 / 18 ** 0.5)
    _type(box.velocity_edit, "0,1")
    assert box.velocity_note.text() == "" and not box.velocity_note.isVisibleTo(box)


def test_without_a_stated_dielectric_the_velocity_is_empty_and_needed(box):
    box.set_info(info())
    assert box.velocity_edit.text() == "" and box.dielectric_edit.text() == ""
    assert "Enter the velocity or the dielectric constant." in box.problems()
    assert "velocity" not in box.options()


@pytest.mark.parametrize("field, text, problem", [
    ("dielectric_edit", "0,5", "The dielectric constant must be 1 or greater."),
    ("velocity_edit", "0,4", "The velocity must be greater than 0 and not above the speed of "
                             "light (0.29979 m/ns)."),
    ("velocity_edit", "0", "The velocity must be greater than 0 and not above the speed of "
                           "light (0.29979 m/ns).")])
def test_an_impossible_velocity_is_a_problem(box, field, text, problem):
    box.set_info(info())
    _type(getattr(box, field), text)
    assert problem in box.problems() and "velocity" not in box.options()


def test_the_speed_of_light_the_message_names_is_accepted(box):
    box.set_info(info())
    _type(box.velocity_edit, "0,29979")
    assert box.options()["velocity"] == pytest.approx(0.29979e9)
    _type(box.velocity_edit, "0,2998")                   # just above it
    assert "velocity" not in box.options()


def test_time_zero_comes_from_the_file_or_the_first_arrival(box):
    box.set_info(info(time_zero=9.77 * NS))
    assert box.time_zero_edit.text() == "9.77"
    assert box.time_zero_note.text() == "from the file"
    box.set_estimate(30 * NS)                           # the file's own wins
    assert box.options()["time_zero"] == pytest.approx(9.77 * NS)
    box.set_info(info(), "other.dzt")
    assert box.time_zero_edit.text() == ""
    box.set_estimate(55.18 * NS)
    assert box.time_zero_edit.text() == "55.18"
    assert box.time_zero_note.text() == ("estimated from the first arrival (first break "
                                         "of the direct wave)")
    assert box.options()["time_zero"] == pytest.approx(55.18 * NS)
    _type(box.time_zero_edit, "50")
    assert box.time_zero_note.text() == "" and box.options()["time_zero"] == pytest.approx(50 * NS)
    box.set_estimate(40 * NS)                           # never over the user's number
    assert box.options()["time_zero"] == pytest.approx(50 * NS)


def test_time_zero_beyond_the_record_is_a_problem(box):
    box.set_info(info())
    _type(box.velocity_edit, "0,1")
    _type(box.time_zero_edit, "600")
    assert "Time zero lies beyond the end of the record." in box.problems()
    _type(box.time_zero_edit, "")
    assert "Enter time zero in ns." in box.problems()


def test_a_fixed_height_needs_a_height(box):
    box.set_info(info())
    assert [box.zero_combo.itemText(i) for i in range(box.zero_combo.count())] == [
        "On the ground line", "At a fixed height"]
    box.set_zero("datum")
    assert "Enter the height of time zero." in box.problems()
    _type(box.datum_edit, "372,5")
    o = box.options()
    assert (o["zero"], o["datum"]) == ("datum", 372.5)


def test_a_file_without_a_distance_wheel_starts_with_a_trace_spacing(box):
    box.set_info(info(trace_step=None, length=None))
    assert box.by_spacing.isChecked() and not box.by_file.isEnabled()
    assert box.position_note.text() == "This file was recorded without a distance wheel."
    assert box.position_note.isVisibleTo(box)
    assert "Enter the trace spacing in metres." in box.problems()
    _type(box.spacing_edit, "0,05")
    assert box.options()["position"] == "spacing" and box.options()["spacing"] == 0.05
    box.set_info(info(), "wheel.dzt")
    assert box.by_file.isEnabled() and box.position_note.text() == ""


def test_the_options_round_trip(box, qgis_app):
    from groundwork_geophysics.ui.radar_box import RadarBox
    box.set_info(info())
    stored = {"position": "spacing", "spacing": 0.05, "velocity": 1.0e8,
              "time_zero": 55.18 * NS, "zero": "datum", "datum": 372.5}
    box.set_options(stored)
    o = box.options()
    assert set(o) == set(stored)
    for key, value in stored.items():
        assert o[key] == (pytest.approx(value) if isinstance(value, float) else value), key
    again = RadarBox()
    again.set_info(info())
    again.set_options(box.options())
    assert again.options() == box.options()
    again.deleteLater()


def test_the_line_length_offers_to_fit_the_file(box):
    box.set_info(info(length=386.2))
    assert not box.fit_check.isVisibleTo(box)
    box.set_line_length(386.2, 381.0)               # a new line: from 0 to its end
    assert (box.from_edit.text(), box.to_edit.text()) == ("0", "381")
    # the difference as a share of the file's length: the stretch the tick gives it
    assert box.length_label.text() == ("The file is 386.2 m long, the stretch from From to To "
                                       "381 m (1.3 % shorter).")
    assert box.fit_check.isVisibleTo(box) and not box.fit_check.isChecked()
    assert box.fit_check.text() == "Fit the file between these two points"
    assert "fit_length" not in box.options()
    box.fit_check.setChecked(True)
    assert box.options()["fit_length"] is True
    box.set_line_length(100.0, 104.567)
    assert box.length_label.text() == ("The file is 100 m long, the stretch from From to To "
                                       "104.57 m (4.6 % longer).")
    box.set_line_length(None, None)
    assert not box.fit_check.isVisibleTo(box) and "fit_length" not in box.options()
    assert not box.from_edit.isVisibleTo(box)


def test_from_and_to_start_where_the_placement_puts_the_file(box):
    box.set_info(info(length=124.0))
    box.set_span(124.0, 25.5, 149.5)
    assert box.from_edit.isVisibleTo(box) and box.to_edit.isVisibleTo(box)
    assert (box.from_edit.text(), box.to_edit.text()) == ("25.5", "149.5")
    assert box.length_label.text() == ("The file and the stretch from From to To are both "
                                       "124 m long.")
    assert box.fit_check.isVisibleTo(box)
    assert "span" not in box.options()              # untouched: the placement decides
    _type(box.to_edit, "136,8")
    assert box.options()["span"] == pytest.approx((25.5, 136.8))
    assert box.length_label.text() == ("The file is 124 m long, the stretch from From to To "
                                       "111.3 m (10.2 % shorter).")
    box.set_span(124.0, 30.0, 154.0)                # the placement moved: typed numbers stay
    assert box.options()["span"] == pytest.approx((25.5, 136.8))
    _type(box.from_edit, "abc")
    assert "Enter From and To in metres along the profile." in box.problems()


def test_from_and_to_are_forgotten_for_another_file(box):
    box.set_info(info(length=124.0), "a.dzt")
    box.set_span(124.0, 0.0, 124.0)
    _type(box.to_edit, "130")
    box.set_info(info(length=124.0), "b.dzt")
    box.set_span(124.0, 0.0, 124.0)
    assert box.to_edit.text() == "124" and "span" not in box.options()


def test_vertical_only_hides_the_placement(qgis_app):
    from groundwork_geophysics.ui.radar_box import RadarBox
    box = RadarBox(vertical_only=True)
    box.set_info(info())
    box.set_options({"velocity": 1.0e8, "time_zero": 50 * NS})
    o = box.options()
    assert "position" not in o and o["zero"] == "ground"
    for w in (box.by_file, box.by_spacing, box.by_table, box.spacing_edit, box.fit_check):
        assert not w.isVisibleTo(box)
    assert box.problems() == []
    box.deleteLater()


def test_the_box_tells_its_edits(box):
    box.set_info(info())
    seen = []
    box.changed.connect(lambda: seen.append(1))
    box.set_options({"velocity": 1.0e8})
    assert seen == []                                   # silent
    _type(box.velocity_edit, "0,12")
    assert seen


def test_the_ground_under_a_new_radargram_is_smoothed_over_2_m(box):
    box.set_info(info())
    assert box.smoothing_edit.isVisibleTo(box) and box.smoothing_edit.text() == "2"
    assert box.options()["ground_smoothing"] == 2.0
    label = box._rows["smoothing"][0]
    assert label.text() == "Smooth the ground over (m)"
    _type(box.smoothing_edit, "0")
    assert box.options()["ground_smoothing"] == 0.0
    box.set_options({"ground_smoothing": 3.5})
    assert box.smoothing_edit.text() == "3.5"
    _type(box.smoothing_edit, "-1")
    assert "The smoothing length must be 0 m or more." in box.problems()
    box.set_zero("datum")
    assert not box.smoothing_edit.isVisibleTo(box) and "ground_smoothing" not in box.options()


def test_the_time_zero_tooltip_says_what_is_not_drawn(box):
    assert box.time_zero_edit.toolTip() == ("Samples before time zero are above the ground and "
                                            "are not drawn.")


# -- how far the antenna ran beside the line (the channels of an array) ----------------------------
def test_the_offset_beside_the_line_is_zero_and_not_stored_until_set(box):
    box.set_info(info())
    spin = box.offset_spin
    assert spin.value() == 0.0 and spin.decimals() == 2
    assert box._rows["offset"][0].text() == "Beside the line (m)"        # the unit on the label
    assert "array" in spin.toolTip() and "left" in spin.toolTip()
    assert spin.isVisibleTo(box)
    assert "lateral_offset" not in box.options()


def test_a_typed_offset_is_an_option_and_tells_the_dialog(box):
    box.set_info(info())
    told = []
    box.changed.connect(lambda: told.append(1))
    box.offset_spin.setValue(-0.36)
    assert told and box.options()["lateral_offset"] == pytest.approx(-0.36)
    box.offset_spin.clear()                             # the clear button: back to the line
    assert "lateral_offset" not in box.options()


def test_a_stored_offset_is_shown_silently_and_another_file_starts_on_the_line(box):
    box.set_info(info(), "a.dzt")
    told = []
    box.changed.connect(lambda: told.append(1))
    box.set_options({"lateral_offset": 0.24, "velocity": 1.0e8})
    assert box.offset_spin.value() == pytest.approx(0.24) and not told
    assert box.options()["lateral_offset"] == pytest.approx(0.24)
    box.set_info(info(), "b.dzt")                       # each channel has its own
    assert box.offset_spin.value() == 0.0


def test_dataset_info_shows_the_offset_too(qgis_app):
    from groundwork_geophysics.ui.radar_box import RadarBox
    made = RadarBox(vertical_only=True)
    made.set_info(info())
    made.set_options({"lateral_offset": 0.12})
    assert made.offset_spin.isVisibleTo(made)
    assert made.options()["lateral_offset"] == pytest.approx(0.12)
    assert "position" not in made.options()
    made.deleteLater()


# -- where time zero comes from ----------------------------------------------------------------
def _pick(box, source):
    i = box.time_zero_combo.findData(source)
    box.time_zero_combo.setCurrentIndex(i)
    box.time_zero_combo.activated.emit(i)


def _enabled(box, source) -> bool:
    combo = box.time_zero_combo
    return combo.model().item(combo.findData(source)).isEnabled()


def test_the_difference_is_said_in_ns_and_as_depth(qgis_app):
    from groundwork_geophysics.ui.radar_box import difference_text
    assert difference_text(6.5 * NS, 3.69 * NS, 1.0e8) == (
        "The file states 6.50 ns; the first arrival is at 3.69 ns. The difference is 14 cm "
        "at 0.1 m/ns.")
    assert difference_text(6.5 * NS, 3.87 * NS, 1.0e8).endswith("is 13 cm at 0.1 m/ns.")
    # the velocity as the Velocity field shows it, not rounded to two decimals
    assert difference_text(6.5 * NS, 3.87 * NS, 1.12e8).endswith("is 15 cm at 0.112 m/ns.")
    assert difference_text(6.5 * NS, 3.69 * NS) == (
        "The file states 6.50 ns; the first arrival is at 3.69 ns.")     # no velocity yet
    assert difference_text(60 * NS, 20 * NS, 1.2e8).endswith("is 2.40 m at 0.12 m/ns.")
    assert difference_text(3.0 * NS, 1.9 * NS, 8.0e6).endswith("less than 1 cm at 0.008 m/ns.")
    for same in ((6.5 * NS, 5.6 * NS), (6.5 * NS, 7.4 * NS), (None, 3 * NS), (6.5 * NS, None)):
        assert difference_text(*same, 1.0e8) == ""


def test_the_difference_follows_the_qgis_locale(qgis_app):
    from qgis.PyQt.QtCore import QLocale

    from groundwork_geophysics.ui.radar_box import difference_text
    before = QLocale()
    QLocale.setDefault(QLocale(QLocale.Language.German))
    try:
        assert difference_text(6.5 * NS, 3.69 * NS, 1.0e8) == (
            "The file states 6,50 ns; the first arrival is at 3,69 ns. The difference is "
            "14 cm at 0,1 m/ns.")
        assert difference_text(6.5 * NS, 3.87 * NS, 1.12e8).endswith("15 cm at 0,112 m/ns.")
    finally:
        QLocale.setDefault(before)


def test_the_line_appears_when_the_file_and_the_first_arrival_differ(box):
    from groundwork_geophysics.ui.radar_box import difference_text
    box.set_info(info(time_zero=6.5 * NS))
    assert box.time_zero_note.text() == "from the file"
    assert box.time_zero_combo.currentData() == "file"
    assert not _enabled(box, "first_arrival")           # not measured yet
    box.set_estimate(3.69 * NS)
    assert box.time_zero_note.text() == difference_text(6.5 * NS, 3.69 * NS)
    assert box.time_zero_edit.text() == "6.5" and box.options()["time_zero_from"] == "file"
    _type(box.velocity_edit, "0,1")                     # the depth with the velocity typed
    assert box.time_zero_note.text() == difference_text(6.5 * NS, 3.69 * NS, 1.0e8)
    box.set_info(info(time_zero=6.5 * NS), "agreeing.dzt")
    box.set_estimate(6.0 * NS)
    assert box.time_zero_note.text() == "from the file"


def test_the_source_is_chosen_beside_the_field(box):
    box.set_info(info(time_zero=6.5 * NS))
    box.set_estimate(3.69 * NS)
    changed = []
    box.changed.connect(lambda: changed.append(1))
    _pick(box, "first_arrival")
    assert box.time_zero_edit.text() == "3.69" and len(changed) == 1
    assert box.options()["time_zero"] == pytest.approx(3.69 * NS)
    assert box.options()["time_zero_from"] == "first_arrival"
    assert box.source_chosen() == "first_arrival"
    _pick(box, "file")
    assert box.options()["time_zero"] == pytest.approx(6.5 * NS)
    assert box.options()["time_zero_from"] == "file"
    _type(box.time_zero_edit, "5")                      # typing makes it the user's own
    assert box.time_zero_combo.currentData() == "user"
    assert box.options()["time_zero_from"] == "user"
    assert box.time_zero_note.text().startswith("The file states 6.50 ns")


def test_a_source_that_is_not_there_says_why(box):
    from qgis.PyQt.QtCore import Qt

    from groundwork_geophysics.ui import radar_box
    box.set_info(info())
    combo = box.time_zero_combo
    assert not _enabled(box, "file") and not _enabled(box, "first_arrival")
    assert combo.itemData(0, Qt.ItemDataRole.ToolTipRole) == radar_box.NO_FILE_VALUE
    assert combo.itemData(1, Qt.ItemDataRole.ToolTipRole) == radar_box.NOT_MEASURED
    assert radar_box.NO_FILE_VALUE in combo.toolTip()
    assert combo.currentIndex() == -1 and "time_zero_from" not in box.options()
    box.set_estimate(55.18 * NS)
    assert combo.currentData() == "first_arrival" and _enabled(box, "first_arrival")
    assert box.options()["time_zero_from"] == "first_arrival"
    # beside a time zero the file states, an arrival that is not a clear one is not offered
    box.set_info(info(time_zero=6.5 * NS), "ringing.dzt")
    box.set_estimate(0.1 * NS, False)
    assert not _enabled(box, "first_arrival")
    assert combo.itemData(1, Qt.ItemDataRole.ToolTipRole) == radar_box.NOT_CLEAR == (
        "The first arrival cannot be made out clearly in the traces")    # plain, no rule
    assert box.time_zero_note.text() == "from the file"


def test_a_stored_time_zero_without_a_source_is_not_given_one(box):
    """A dataset added before the source was kept: the list shows what the value amounts
    to, and nothing is added to its options."""
    box.set_info(info(time_zero=6.5 * NS))
    box.set_options({"time_zero": 6.5 * NS, "velocity": 1.0e8})
    assert box.time_zero_combo.currentData() == "file" and box.time_zero_from() == "file"
    assert "time_zero_from" not in box.options()
    box.set_options({"time_zero": 4.2 * NS})
    box.set_estimate(3.69 * NS)
    assert box.time_zero_combo.currentIndex() == -1 and box.time_zero_from() is None
    assert box.options()["time_zero"] == pytest.approx(4.2 * NS)      # never moved
    box.set_options({"time_zero": 3.69 * NS, "time_zero_from": "first_arrival"})
    assert box.options()["time_zero_from"] == "first_arrival"
