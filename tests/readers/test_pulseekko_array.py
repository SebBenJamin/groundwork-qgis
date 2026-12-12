"""pulseEKKO files of an array radar: 4-byte float samples under a header file that says
2-byte integers, the GPS positions in the trace headers, the antennas' places across the array,
and what the two header words that other instruments use differently mean. Made-up files in
the layout of real ones."""
import numpy as np
import pytest

from gpr_files import write_pulseekko
from groundwork_geophysics import readers
from groundwork_geophysics.readers import pulseekko
from groundwork_geophysics.readers.radar_info import ArrayPlace, array_place

NS = 1e-9
N, PTS = 30, 20
#: a track east and then north in WGS84 degrees, as the real files' headers hold it
LON = -97.3043 + 0.00001 * np.arange(N)
LAT = 49.8981 + 0.000002 * np.arange(N) ** 1.2


def _floats(n=N, pts=PTS):
    return (np.arange(n * pts, dtype=np.float32).reshape(n, pts) * 0.37 - 40).astype(np.float32)


def _array_file(folder, name="Site-ch1-sq1", **kw):
    options = dict(bytes_per_point=4, hd_data_type="I*2", time_zero_word=12.0, step_m=0.1,
                   timezero_point=12)
    options.update(kw)
    a = options.pop("a", _floats())
    window = options.pop("window_ns", 8.0)
    if "trace_window_ns" not in kw:
        options["trace_window_ns"] = window / PTS * 1000       # the sampling interval in ps
    return write_pulseekko(folder / f"{name}.dt1", a, window, **options)


# --- the samples ----------------------------------------------------------------------------

def test_four_byte_samples_are_read_as_floats_whatever_the_header_file_says(tmp_path):
    a = _floats()
    path = _array_file(tmp_path, a=a)
    info = pulseekko.inspect(path)
    assert info.bits == 32 and (info.n_traces, info.n_samples) == (N, PTS)
    assert any("DATA TYPE = I*2" in s and "4 bytes" in s for s in info.notes)
    t = readers.read(path).traces
    assert t.amplitudes.dtype == np.float32 and np.array_equal(t.amplitudes, a)
    sample = pulseekko.sample_traces(path, limit=10)
    assert sample.amplitudes.dtype == np.float32 and sample.amplitudes.shape == (10, PTS)
    assert np.array_equal(sample.amplitudes, a[::3])


def test_two_byte_samples_are_as_before_and_a_header_file_that_agrees_needs_no_note(tmp_path):
    a = np.arange(N * PTS, dtype=np.int16).reshape(N, PTS)
    path = write_pulseekko(tmp_path / "a.dt1", a, 8.0, hd_data_type="I*2")
    info = pulseekko.inspect(path)
    assert info.bits == 16 and info.notes == []
    assert readers.read(path).traces.amplitudes.dtype == np.int16


def test_a_sample_size_the_file_does_not_fit_is_refused_with_the_reason(tmp_path):
    a = _floats()
    # the trace headers say 2 bytes, the size of the file fits 4
    path = write_pulseekko(tmp_path / "x.dt1", a, 8.0, bytes_per_point=4, header_bytes=2)
    with pytest.raises(ValueError, match=r"say 2 bytes per point but the size of the file fits 4"):
        readers.read(path)
    # and the other way round
    ints = np.zeros((N, PTS), np.int16)
    path = write_pulseekko(tmp_path / "y.dt1", ints, 8.0, header_bytes=4)
    with pytest.raises(ValueError, match=r"say 4 bytes per point but the size of the file fits 2"):
        readers.read(path)
    # a size neither fits is only a file that ends inside a trace, as it always was
    path = write_pulseekko(tmp_path / "z.dt1", a, 8.0, bytes_per_point=4)
    path.write_bytes(path.read_bytes()[:-7])
    assert any("ends inside a trace" in s for s in pulseekko.inspect(path).notes)


def test_other_sample_sizes_and_four_bytes_that_are_no_floats_are_refused(tmp_path):
    path = write_pulseekko(tmp_path / "w.dt1", _floats(), 8.0, bytes_per_point=4, header_bytes=3)
    with pytest.raises(ValueError, match=r"3 bytes per point.*2 bytes.*4 bytes"):
        readers.read(path)
    ints = np.arange(N * PTS, dtype="<i4").reshape(N, PTS) % 1000 + 1      # integers as floats
    path = tmp_path / "i.dt1"
    write_pulseekko(path, np.zeros((N, PTS)), 8.0, bytes_per_point=4)
    raw = bytearray(path.read_bytes())
    size = 128 + PTS * 4
    for i in range(N):
        raw[i * size + 128:(i + 1) * size] = ints[i].tobytes()
    path.write_bytes(bytes(raw))
    with pytest.raises(ValueError, match="not floating-point numbers"):
        readers.read(path)


# --- the two header words -------------------------------------------------------------------

def test_the_time_window_word_is_the_sampling_interval_in_ps_in_both_kinds_of_file(tmp_path):
    # ordinary line: 150 ns / 750 points = 200 ps; the real ones carry 200 there
    ordinary = write_pulseekko(tmp_path / "o.dt1", np.zeros((4, 750), np.int16), 150.0,
                               trace_window_ns=200.0)
    assert pulseekko.inspect(ordinary).notes == []
    # array file: 8 ns / 20 points = 400 ps
    assert pulseekko.inspect(_array_file(tmp_path)).notes[0].startswith("The header file says")
    assert not any("time window" in s for s in pulseekko.inspect(_array_file(tmp_path)).notes)
    # the description's reading, the window in ns, is consistent too
    same = write_pulseekko(tmp_path / "s.dt1", np.zeros((4, 10), np.int16), 20.0,
                           trace_window_ns=20.0)
    assert pulseekko.inspect(same).notes == []
    # a number that is neither is still said
    odd = write_pulseekko(tmp_path / "d.dt1", np.zeros((4, 10), np.int16), 150.0,
                          trace_window_ns=77.0)
    assert any("77 ns" in s and "150 ns" in s for s in pulseekko.inspect(odd).notes)


def test_the_time_zero_word_is_no_adjustment_when_it_is_one_whole_sample_in_every_trace(tmp_path):
    constant = _array_file(tmp_path, time_zero_word=12.0)
    assert not any("adjustments" in s for s in pulseekko.inspect(constant).notes)
    nothing = write_pulseekko(tmp_path / "n.dt1", np.zeros((4, 10), np.int16), 20.0)
    assert pulseekko.inspect(nothing).notes == []
    # not a whole sample of the record: an adjustment the reader does not apply
    fractional = write_pulseekko(tmp_path / "f.dt1", np.zeros((4, 10), np.int16), 20.0,
                                 time_zero_word=2.5)
    assert any("time zero adjustments" in s for s in pulseekko.inspect(fractional).notes)
    beyond = write_pulseekko(tmp_path / "b.dt1", np.zeros((4, 10), np.int16), 20.0,
                             time_zero_word=400.0)
    assert any("time zero adjustments" in s for s in pulseekko.inspect(beyond).notes)
    # and one that changes from trace to trace
    path = write_pulseekko(tmp_path / "v.dt1", np.zeros((4, 10), np.int16), 20.0,
                           time_zero_word=3.0)
    raw = bytearray(path.read_bytes())
    raw[(128 + 20) * 2 + 80:(128 + 20) * 2 + 84] = np.float32(5.0).tobytes()
    path.write_bytes(bytes(raw))
    assert any("time zero adjustments" in s for s in pulseekko.inspect(path).notes)


# --- GPS positions --------------------------------------------------------------------------

def test_gps_positions_are_offered_and_read_in_order_with_the_gaps_filled(tmp_path):
    gps = np.c_[LON, LAT, np.full(N, 239.0)]
    gps[[5, 6, 7], :] = np.nan                  # three traces without a fix
    path = _array_file(tmp_path, gps=gps)
    info = pulseekko.inspect(path)
    assert set(info.positions) == {"gps"}
    first, last = info.positions["gps"]
    assert first == pytest.approx((LON[0], LAT[0])) and last == pytest.approx((LON[-1], LAT[-1]))
    assert any("3 of 30 traces have no GPS fix" in s for s in info.notes)
    lonlat, missing = pulseekko.gps_positions(path)
    assert missing == 3 and lonlat.shape == (N, 2)
    assert np.allclose(lonlat[:5], np.c_[LON, LAT][:5])
    assert np.allclose(lonlat[5:8, 0], np.linspace(LON[4], LON[8], 5)[1:4])    # by trace number
    assert np.allclose(lonlat[8:], np.c_[LON, LAT][8:])


def test_a_read_by_gps_hands_longitude_and_latitude_in_order_to_the_line(tmp_path):
    path = _array_file(tmp_path, gps=np.c_[LON, LAT, np.zeros(N)])
    seen = {}

    def on_line(e, n):
        seen["xy"] = (np.array(e), np.array(n))
        return np.arange(len(e)) * 0.5, np.zeros(len(e)), np.zeros(len(e), bool)
    on_line.in_order = on_line                    # the traces are placed in recording order
    result = readers.read(path, position="gps", xy_to_distance=on_line)
    assert np.allclose(seen["xy"][0], LON) and np.allclose(seen["xy"][1], LAT)
    assert np.allclose(result.traces.x, np.arange(N) * 0.5)
    assert result.provenance["position"] == "gps"
    assert result.traces.amplitudes.dtype == np.float32


def test_gps_that_is_not_there_or_not_plausible_is_not_offered(tmp_path):
    ordinary = write_pulseekko(tmp_path / "o.dt1", np.zeros((N, PTS), np.int16), 8.0)
    assert pulseekko.inspect(ordinary).positions == {}
    with pytest.raises(ValueError, match="hold no GPS positions"):
        readers.read(ordinary, position="gps", xy_to_distance=lambda e, n: None)
    # numbers in the GPS bytes that are no longitudes and latitudes (the older layout)
    older = write_pulseekko(tmp_path / "old.dt1", np.zeros((N, PTS), np.int16), 8.0,
                            gps=np.c_[np.full(N, 1e12), np.full(N, 7e9), np.zeros(N)])
    info = pulseekko.inspect(older)
    assert info.positions == {} and any("not positions" in s for s in info.notes)
    # too many traces without a fix
    few = np.c_[LON, LAT]
    few[:12] = np.nan
    assert pulseekko.inspect(_array_file(tmp_path, name="few", gps=few)).positions == {}
    # a reader without GPS positions says so
    from groundwork_geophysics.readers.radar_info import trace_x
    with pytest.raises(ValueError, match="holds no GPS positions"):
        trace_x(tmp_path / "a.dt", {"position": "gps"}, None, 5, {})


# --- which antennas, which pass --------------------------------------------------------------

def _combo(folder, name, rx, tx, **kw):
    return _array_file(folder, name=name, rx_x=rx, tx_x=tx, time_of_day=74355.19,
                       gps=np.c_[LON, LAT], **kw)


def test_an_array_file_names_its_offset_and_pass_from_the_trace_headers(tmp_path):
    path = _combo(tmp_path, "Site-ch1-sq1", -1.8, -1.2)
    place = array_place("pulseekko", path)
    assert place.offset == pytest.approx(1.5) and place.channel == 0
    assert place.swath == "Site 20:39:15" and place.variant == "Site-ch1-sq1"
    assert place.label == "antennas 0.6 m apart" and "30 traces" in place.key
    assert "number of traces and the time of day" in place.note
    far = array_place("pulseekko", _combo(tmp_path, "Site-ch1-sq2", -1.8, 0.0))
    assert far.offset == pytest.approx(0.9) and far.label == "antennas 1.8 m apart"
    assert far.group == place.group                  # one swath


def test_files_of_ordinary_lines_are_no_array_files(tmp_path):
    ordinary = write_pulseekko(tmp_path / "LINE00.DT1", np.zeros((N, PTS), np.int16), 8.0,
                               time_of_day=1000.0)
    assert array_place("pulseekko", ordinary) is None
    assert array_place("pulseekko", tmp_path / "missing.dt1") is None


def test_without_a_time_of_day_the_names_group_the_pass_and_the_note_says_so(tmp_path):
    path = _array_file(tmp_path, name="Site-ch3-sq2", rx_x=-0.6, tx_x=-1.2)
    place = array_place("pulseekko", path)
    assert (place.swath, place.key) == ("Site", "") and place.offset == pytest.approx(0.9)
    assert "by their names" in place.note
    # neither a time nor a name to take away: no pass
    bare = _array_file(tmp_path, name="Line7", rx_x=-0.6, tx_x=-1.2)
    assert array_place("pulseekko", bare) is None


def test_passes_differ_in_their_trace_count_or_time(tmp_path):
    one = array_place("pulseekko", _combo(tmp_path, "S-ch1-sq1", -1.8, -1.2))
    other_time = array_place("pulseekko", _array_file(
        tmp_path, name="S-ch3-sq1", rx_x=-0.6, tx_x=0.0, time_of_day=80000.0))
    shorter = array_place("pulseekko", _array_file(
        tmp_path, name="S-ch5-sq1", rx_x=0.6, tx_x=1.2, time_of_day=74355.19,
        a=_floats(n=N - 1)))
    assert len({one.group, other_time.group, shorter.group}) == 3
    assert isinstance(one, ArrayPlace)
