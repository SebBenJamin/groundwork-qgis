"""Which channel of which swath an array radar's file is: the readers' ``array_place`` (the
swath from what the files of one swath have in common, the channel and the offset beside the
line from the header where it states them), and the order of the files in a table."""
import numpy as np
import pytest

from gpr_files import write_ids_dt, write_impulseradar
from groundwork_geophysics.core import array_swaths
from groundwork_geophysics.readers.radar_info import ArrayPlace, array_place


def _traces(n=4, ns=512):
    return (np.arange(n * ns, dtype=np.int32).reshape(n, ns) * 53 % 4001 - 2000).astype(np.int16)


def test_an_ids_channel_names_its_swath_channel_and_offset(tmp_path):
    path = write_ids_dt(tmp_path / "LA040034.dt", _traces(), channel=4, offset=0.12)
    assert array_place("ids_dt", path) == ArrayPlace("LA0034", 4, 0.12)
    left = write_ids_dt(tmp_path / "LA010034.DT", _traces(), channel=1, offset=-0.36)
    assert array_place("ids_dt", left) == ArrayPlace("LA0034", 1, -0.36)


def test_an_ids_processed_copy_is_the_same_channel(tmp_path):
    path = write_ids_dt(tmp_path / "LA030012.d00", _traces(), processed=True, channel=3,
                        offset=-0.12, filters=("Move start time",))
    assert array_place("ids_dt", path) == ArrayPlace("LA0012", 3, -0.12)


def test_an_ids_file_without_an_offset_block_has_no_offset(tmp_path):
    path = write_ids_dt(tmp_path / "LA020034.dt", _traces(), channel=2)
    assert array_place("ids_dt", path) == ArrayPlace("LA0034", 2, None)


def test_an_ids_file_whose_name_does_not_hold_its_channel_is_no_array_file(tmp_path):
    # the block says channel 1; the name has no channel digits to take away, or other ones
    assert array_place("ids_dt", write_ids_dt(tmp_path / "line.dt", _traces())) is None
    other = write_ids_dt(tmp_path / "LA050034.dt", _traces(), channel=1)
    assert array_place("ids_dt", other) is None


def test_a_file_that_cannot_be_read_has_no_place(tmp_path):
    bad = tmp_path / "LA010001.dt"
    bad.write_bytes(b"not an array file")
    assert array_place("ids_dt", bad) is None
    assert array_place("ids_dt", tmp_path / "missing.dt") is None


def test_an_impulseradar_channel_takes_channel_from_the_name_and_offset_from_the_header(
        tmp_path):
    a = _traces(ns=64)
    path = write_impulseradar(tmp_path / "Site_007_A03.iprb", a, 12.8, ch_x_offset=-0.126)
    place = array_place("impulseradar", path)
    assert (place.swath, place.channel, place.offset) == ("Site_007", 3, -0.126)
    assert "positive" in place.note                     # the header does not say which side
    # either file of the pair, and a name with another channel token
    assert array_place("impulseradar", path.with_suffix(".iprh")).channel == 3
    other = write_impulseradar(tmp_path / "pass-12.B08.iprb", a, 12.8, ch_x_offset=0.295)
    place = array_place("impulseradar", other)
    assert (place.swath, place.channel, place.offset) == ("pass-12", 8, 0.295)


def test_an_impulseradar_file_that_is_no_array_channel_has_no_place(tmp_path):
    a = _traces(ns=64)
    single = write_impulseradar(tmp_path / "Line_001_A01.iprb", a, 12.8, channels=1)
    assert array_place("impulseradar", single) is None
    no_channels = write_impulseradar(tmp_path / "Line_002_A01.iprb", a, 12.8, channels=None)
    assert array_place("impulseradar", no_channels) is None
    no_token = write_impulseradar(tmp_path / "Line1.iprb", a, 12.8, ch_x_offset=0.1)
    assert array_place("impulseradar", no_token) is None


def test_an_impulseradar_channel_without_an_offset_has_no_offset_and_no_note(tmp_path):
    path = write_impulseradar(tmp_path / "Line_001_A02.iprb", _traces(ns=64), 12.8)
    place = array_place("impulseradar", path)
    assert place.offset is None and place.note == "" and place.channel == 2


def test_readers_without_arrays_have_no_place(tmp_path):
    assert array_place("gssi_dzt", tmp_path / "a.dzt") is None
    assert array_place("pulseekko", tmp_path / "a.dt1") is None


# -- the order of the files ---------------------------------------------------------------
def _place(swath, channel, offset=None):
    return ArrayPlace(swath, channel, offset)


def test_swaths_come_first_by_swath_then_channel_and_other_files_follow_as_chosen():
    places = {"x.dt": None, "b2": _place("B", 2), "a3": _place("A", 3), "b1": _place("B", 1),
              "a1": _place("A", 1), "y.dt": None, "lone": _place("C", 1)}
    order, grouped = array_swaths.arrange(places)
    assert order == ["a1", "a3", "b1", "b2", "x.dt", "y.dt", "lone"]
    assert set(grouped) == {"a1", "a3", "b1", "b2"}      # a swath of one file is a plain file


def test_swaths_are_ordered_by_their_numbers():
    places = {f"s{n}c{c}": _place(f"Line {n}", c) for n in (10, 2) for c in (1, 2)}
    order, _ = array_swaths.arrange(places)
    assert order[0].startswith("s2") and order[-1].startswith("s10")


def test_two_files_of_one_channel_do_not_make_a_swath():
    places = {"a": _place("A", 1), "b": _place("A", 1)}
    order, grouped = array_swaths.arrange(places)
    assert order == ["a", "b"] and grouped == {}


def test_the_middle_channel_is_the_one_in_the_middle_of_the_offsets():
    offsets = (-0.36, -0.24, -0.12, 0.0, 0.12, 0.24, 0.36)
    grouped = {f"c{k + 1}": _place("S", k + 1, o) for k, o in enumerate(offsets)}
    members = array_swaths.swath_members(grouped, "S")
    assert array_swaths.middle_channel(members, grouped) == "c4"
    # eight channels: two are as near; the lower channel
    eight = {f"c{k + 1}": _place("S", k + 1, o) for k, o in enumerate(
        (-0.295, -0.211, -0.126, -0.042, 0.042, 0.126, 0.211, 0.295))}
    assert array_swaths.middle_channel(sorted(eight), eight) == "c4"
    # one channel has no usable file: the next nearest
    assert array_swaths.middle_channel(members, grouped, lambda p: p != "c4") == "c3"
    assert array_swaths.middle_channel(members, grouped, lambda p: False) is None


def test_without_offsets_the_middle_channel_is_the_middle_number():
    grouped = {f"c{k}": _place("S", k) for k in (1, 2, 3, 4, 5)}
    assert array_swaths.middle_channel(sorted(grouped), grouped) == "c3"
    grouped = {f"c{k}": _place("S", k) for k in (1, 2, 3, 4)}
    assert array_swaths.middle_channel(sorted(grouped), grouped) == "c2"


def test_the_measured_offset_is_the_median_signed_distance_left_positive():
    line = np.array([[0.0, 0.0], [100.0, 0.0]])             # runs east: left is north
    x = np.linspace(5, 95, 40)
    left = np.column_stack([x, np.full_like(x, 0.2399)])
    assert array_swaths.measured_offset(line, left) == 0.24
    right = np.column_stack([x, np.full_like(x, -0.126)])
    assert array_swaths.measured_offset(line, right) == -0.13
    assert array_swaths.measured_offset(line, np.column_stack([x, 0 * x])) == 0.0
    # stated and measured: a side the other way round is a disagreement too
    assert array_swaths.disagrees(0.24, -0.24) and not array_swaths.disagrees(0.24, 0.27)
    assert not array_swaths.disagrees(None, 0.3)


def test_files_of_one_pass_at_one_offset_are_each_a_record_of_their_own():
    # two combinations share a sideways position: both stay, told apart by their names
    def place(name, offset, label):
        return ArrayPlace("Pass", 0, offset, variant=name, label=label, key="30 traces at 5 s")
    places = {"p-ch3-sq2": place("p-ch3-sq2", 0.3, "antennas 1.8 m apart"),
              "p-ch1-sq1": place("p-ch1-sq1", 0.9, "antennas 0.6 m apart"),
              "p-ch3-sq1": place("p-ch3-sq1", 0.3, "antennas 0.6 m apart"),
              "other.dt1": None,
              "q-ch1-sq1": ArrayPlace("Pass", 0, 0.9, variant="q", key="31 traces at 5 s")}
    order, grouped = array_swaths.arrange(places)
    assert order == ["p-ch1-sq1", "p-ch3-sq1", "p-ch3-sq2", "other.dt1", "q-ch1-sq1"]
    assert set(grouped) == {"p-ch1-sq1", "p-ch3-sq1", "p-ch3-sq2"}     # another count: another pass
    group = places["p-ch1-sq1"].group
    assert array_swaths.swath_members(grouped, group) == ["p-ch1-sq1", "p-ch3-sq1", "p-ch3-sq2"]
    # the middle: the offset nearest the middle of 0.9 and 0.3, then the first by name
    assert array_swaths.middle_channel(order[:3], grouped) == "p-ch3-sq1"


def test_files_that_cannot_be_told_apart_do_not_make_a_pass():
    a, b = ArrayPlace("S", 2, 0.0), ArrayPlace("S", 2, 0.0)
    assert array_swaths.arrange({"a": a, "b": b}) == (["a", "b"], {})


def _out_and_back(left):
    out = np.c_[np.arange(0, 40, 0.1), np.zeros(400)]
    back = np.c_[np.arange(40, 0, -0.1), np.full(400, 3.0)]
    turn = np.c_[np.full(29, 40.0), np.linspace(0.1, 2.9, 29)]
    track = np.vstack([out, turn, back])
    head = np.gradient(track, axis=0)
    head /= np.hypot(*head.T)[:, None]
    return track, track + left * np.c_[-head[:, 1], head[:, 0]]


def test_a_channels_offset_is_measured_in_recording_order_on_a_track_that_comes_back():
    from groundwork_geophysics.core.chainage import Chainage
    track, beside = _out_and_back(1.8)
    line = track[::10]
    assert array_swaths.measured_offset(line, beside) == pytest.approx(1.8, abs=0.02)
    # the nearest point of the line would have said otherwise for most of the traces
    assert abs(float(np.median(Chainage(line).project(beside)[1])) - 1.8) > 0.3
    track, beside = _out_and_back(-0.9)
    assert array_swaths.measured_offset(track[::10], beside) == pytest.approx(-0.9, abs=0.02)


def test_the_offset_of_a_channel_is_where_most_of_its_traces_lie():
    straight = np.r_[np.full(80, 1.2), np.linspace(-0.5, 2.0, 20)]       # 20 % elsewhere
    assert array_swaths.central_offset(straight) == 1.2
    # more than 20 % elsewhere (a turn on the spot): the most crowded place, not the median
    wandering = np.r_[np.full(50, -1.2), np.linspace(-1.0, 3.0, 50)]
    assert array_swaths.central_offset(wandering) == -1.2
    assert array_swaths.central_offset([0.5, 0.5, 0.5]) == 0.5
    with pytest.raises(ValueError):
        array_swaths.central_offset([np.nan])
