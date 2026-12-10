"""The channels of an array radar on one profile: when the radargrams form a group, the order
of its channels, the one shown first, and stepping that stops at the ends of the pass."""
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


def test_channels_run_from_the_left_of_the_line_to_the_right():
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
