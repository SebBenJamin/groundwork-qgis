"""The channels of an array radar on one profile: when the radargrams form a group, the order
of its channels (the files' channel numbers, else from left to right), the one shown first,
and stepping that stops at the ends of the swath."""
from dataclasses import dataclass, field

from groundwork_geophysics.core.channel_group import (channels_of, default_index, group_of,
                                                      lateral_offset)


@dataclass
class D:
    id: str
    name: str
    offset: object = None
    kind: str = "gpr_section"
    reader_options: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.offset is not None:
            self.reader_options = {"lateral_offset": self.offset}


def _array():
    return [D("c1", "LA01", -0.24), D("c2", "LA02", -0.12), D("c3", "LA03"),
            D("c4", "LA04", 0.12), D("c5", "LA05", 0.24)]


def test_channels_without_numbers_run_from_the_left_of_the_line_to_the_right():
    channels = channels_of(_array())
    assert [c.dataset_id for c in channels] == ["c5", "c4", "c3", "c2", "c1"]
    assert [c.offset for c in channels] == [0.24, 0.12, 0.0, -0.12, -0.24]
    assert channels[2].name == "LA03"


def test_channels_at_the_same_offset_are_ordered_by_name_as_numbers():
    datasets = [D("a", "Ch 10", 0.5), D("b", "Ch 2", 0.5), D("c", "Ch 1", 0.5), D("d", "On", 0.0)]
    assert [c.name for c in channels_of(datasets)] == ["Ch 1", "Ch 2", "Ch 10", "On"]


def test_a_group_needs_two_radargrams_and_one_beside_the_line():
    assert channels_of([D("a", "A", 0.3)]) == ()                        # one radargram
    assert channels_of([D("a", "A"), D("b", "B")]) == ()                # two antennas on the line
    assert channels_of([D("a", "A", 0.0), D("b", "B", 0.0)]) == ()
    assert len(channels_of([D("a", "A"), D("b", "B", -0.1)])) == 2      # one beside it is enough
    assert group_of([D("a", "A"), D("b", "B")]) is None


def test_datasets_of_other_kinds_are_no_channels():
    datasets = _array() + [D("m", "Model", kind="ert_model"),
                           D("s", "Seismic", 0.5, kind="refl_section")]
    assert {c.dataset_id for c in channels_of(datasets)} == {"c1", "c2", "c3", "c4", "c5"}
    # an offset on another kind makes no group of one radargram
    assert channels_of([D("a", "A"), D("s", "Seismic", 0.5, kind="refl_section")]) == ()


def test_an_offset_that_is_no_number_counts_as_on_the_line():
    assert lateral_offset({"lateral_offset": "x"}) == 0.0
    assert lateral_offset({"lateral_offset": float("nan")}) == 0.0
    assert lateral_offset(None) == 0.0
    assert lateral_offset({"lateral_offset": "-0.25"}) == -0.25


def test_the_group_shows_the_channel_closest_to_the_line_first():
    group = group_of(_array())
    assert group.current.dataset_id == "c3" and group.shown == 2
    # two as close: the left one
    even = channels_of([D("a", "A", 0.06), D("b", "B", -0.06), D("c", "C", 0.18)])
    assert even[default_index(even)].dataset_id == "a"


def test_the_remembered_channel_is_shown_while_it_is_one_of_the_group():
    assert group_of(_array(), "c1").current.dataset_id == "c1"
    assert group_of(_array(), "gone").current.dataset_id == "c3"


def test_stepping_stops_at_the_first_and_the_last_channel():
    group = group_of(_array(), "c5")                    # the leftmost
    assert group.stepped(-1) is None
    assert group.stepped(1).dataset_id == "c4"
    assert [c.dataset_id for c in group.neighbours()] == ["c4"]
    last = group.showing("c1")
    assert last.stepped(1) is None and last.stepped(-1).dataset_id == "c2"
    middle = group.showing("c3")
    assert [c.dataset_id for c in middle.neighbours()] == ["c4", "c2"]
    assert middle.showing("nothing") is middle
    assert middle.index_of("c2") == 3 and middle.index_of("m") is None
    assert middle.ids == ["c5", "c4", "c3", "c2", "c1"]


# -- the channel numbers the files state ------------------------------------------------------
NUMBERS = {"c1": 1, "c2": 2, "c3": 3, "c4": 4, "c5": 5}


def test_channels_stand_in_the_order_of_their_files_numbers():
    channels = channels_of(_array(), NUMBERS)           # channel 1 ran on the right here
    assert [c.dataset_id for c in channels] == ["c1", "c2", "c3", "c4", "c5"]
    assert [c.number for c in channels] == [1, 2, 3, 4, 5]
    group = group_of(_array(), None, NUMBERS)
    assert group.numbered and group.complete
    assert group.current.dataset_id == "c3"             # still the one closest to the line
    assert group.stepped(1).dataset_id == "c4" and group.stepped(-1).dataset_id == "c2"
    # the numbers decide, not the names and not the side
    turned = {"c1": 5, "c2": 4, "c3": 3, "c4": 2, "c5": 1}
    assert group_of(_array(), None, turned).ids == ["c5", "c4", "c3", "c2", "c1"]


def test_numbers_with_a_gap_still_give_the_order_but_no_count():
    datasets = [d for d in _array() if d.id != "c2"]
    group = group_of(datasets, None, NUMBERS)
    assert group.ids == ["c1", "c3", "c4", "c5"]
    assert group.numbered and not group.complete


def test_files_without_numbers_leave_the_order_from_left_to_right():
    for numbers in (None, {}, {"c1": 1}, {k: 0 for k in NUMBERS}):
        group = group_of(_array(), None, numbers)
        assert group.ids == ["c5", "c4", "c3", "c2", "c1"]
        assert not group.numbered and not group.complete and not group.by_number


def test_a_channel_without_a_known_number_is_slotted_in_by_its_distance():
    """The order must not depend on whether one file can be read just now."""
    for numbers in ({**NUMBERS, "c4": 0}, {k: v for k, v in NUMBERS.items() if k != "c1"},
                    {**NUMBERS, "c2": None}, {"c1": 1, "c5": 5}, {"c2": 2, "c3": 3}):
        group = group_of(_array(), None, numbers)
        assert group.ids == ["c1", "c2", "c3", "c4", "c5"], numbers
        assert group.by_number and not group.numbered
        assert group.complete               # the known numbers are their places
    # channel 1 on the left instead
    turned = {"c1": 5, "c2": 4, "c4": 2, "c5": 1}
    assert group_of(_array(), None, turned).ids == ["c5", "c4", "c3", "c2", "c1"]
    # a gap besides: the order still holds, the count does not
    datasets = [d for d in _array() if d.id != "c2"]
    group = group_of(datasets, None, {"c1": 1, "c4": 4, "c5": 5})
    assert group.ids == ["c1", "c3", "c4", "c5"] and group.by_number and not group.complete


def test_numbers_that_do_not_run_across_the_swath_slot_nothing_in():
    numbers = {"c1": 1, "c2": 3, "c4": 2, "c5": 4}      # not in one direction
    group = group_of(_array(), None, numbers)
    assert group.ids == ["c5", "c4", "c3", "c2", "c1"] and not group.by_number


# -- which radargrams on the line belong to the array ------------------------------------------
@dataclass
class R(D):
    reader: str = "gssi_dzt"
    provenance: dict = field(default_factory=dict)


def _swath(reader="ids_dt"):
    return [R("a", "LA01", -0.12, reader=reader), R("m", "LA02", reader=reader),
            R("b", "LA03", 0.12, reader=reader)]


def test_the_middle_channel_on_the_line_belongs_to_its_array():
    same = {"a": "LA0030", "m": "LA0030", "b": "LA0030"}
    assert [c.dataset_id for c in channels_of(_swath(), None, same)] == ["b", "m", "a"]


def test_another_radargram_on_the_line_is_no_channel():
    swaths = {"a": "LA0030", "m": "LA0030", "b": "LA0030"}
    # a file that says it is no array channel, one of another swath, and one of another
    # format whose files never say
    for other, said in ((R("x", "Single", reader="ids_dt"), ""),
                        (R("x", "LA02 other", reader="ids_dt"), "LA0031"),
                        (R("x", "GSSI", reader="gssi_dzt"), "")):
        ids = [c.dataset_id for c in channels_of(_swath() + [other], None,
                                                 {**swaths, "x": said})]
        assert ids == ["b", "m", "a"], other.name
    # nothing known about it (its file is not found): told by how it was recorded
    like = R("x", "?", reader="ids_dt", provenance={"n_samples": 512, "window": 9e-8})
    unlike = R("x", "?", reader="ids_dt", provenance={"n_samples": 256, "window": 9e-8})
    datasets = _swath()
    for d in datasets:
        d.provenance = {"n_samples": 512, "window": 9e-8}
    assert len(channels_of(datasets + [like], None, swaths)) == 4
    assert len(channels_of(datasets + [unlike], None, swaths)) == 3


def test_distances_typed_in_make_an_array_of_radargrams_recorded_alike():
    """A format that never states an array place: the radargram on the line is the middle
    channel when it was recorded like the ones beside it."""
    said = {"a": "", "m": "", "b": "", "x": ""}
    datasets = _swath("gssi_dzt")
    for d in datasets:
        d.provenance = {"n_samples": 64, "window": 6.4e-8}
    other = R("x", "400 MHz", provenance={"n_samples": 1024, "window": 2e-7})
    assert [c.dataset_id for c in channels_of(datasets + [other], None, said)] == ["b", "m", "a"]
    pulse = R("x", "pulseEKKO", reader="pulseekko")
    assert len(channels_of(datasets + [pulse], None, said)) == 3
    # a radargram beside the line is a channel whatever it is
    assert len(channels_of(datasets + [R("x", "400 MHz", 0.5, reader="pulseekko")])) == 4
    # and one stranger beside a single radargram on the line makes no group of two
    assert channels_of([R("a", "A", 0.3), R("x", "B", reader="pulseekko")]) == ()


def test_two_files_with_the_same_number_leave_the_order_from_left_to_right():
    group = group_of(_array(), None, {**NUMBERS, "c5": 1})
    assert group.ids == ["c5", "c4", "c3", "c2", "c1"] and not group.numbered


def test_combinations_at_the_same_place_stay_separate_in_a_stable_order():
    # an array whose files state no channel number, two combinations at each place
    datasets = [D("a", "line ch1 sq2", 0.3), D("b", "line ch2 sq1", 0.3),
                D("c", "line ch3 sq4", -0.3), D("d", "line ch4 sq3", -0.3)]
    for order in (datasets, datasets[::-1]):
        group = group_of(order, None, {d.id: 0 for d in datasets})
        assert group.ids == ["a", "b", "c", "d"] and not group.numbered
