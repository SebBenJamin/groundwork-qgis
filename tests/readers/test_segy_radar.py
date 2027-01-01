"""Radargrams delivered as SEG-Y (reader ``segy_radar``): told from seismic sections by what the
file says, the sample interval's unit read and shown, the trace positions from the headers,
and the channels of a pass read one by one from one file. Small files written with segyio in
the layouts of real MultichannelGPR and Kontur Examiner exports."""
from pathlib import Path

import numpy as np
import pytest

from segy_files import require_segyio

require_segyio()

from groundwork_geophysics import readers  # noqa: E402
from groundwork_geophysics.readers import segy_radar  # noqa: E402
from groundwork_geophysics.readers.radar_info import (array_place, file_of,  # noqa: E402
                                                      radar_source, shown_name, split_source)
from segy_files import (MCGPR_TEXT, radar_traces, write_channel_file,  # noqa: E402
                        write_pass_file, write_segy)

NS = 1e-9


def _track(n=30, x0=500000.0, y0=5900000.0, step=0.07, side=0.0):
    """A line walked east, ``side`` m north of y0."""
    return np.c_[x0 + np.arange(n) * step, np.full(n, y0 + side)]


def test_a_channel_file_is_radar_its_interval_read_as_the_text_file_beside_it_says(tmp_path):
    p = write_channel_file(tmp_path / "Line_009_C1.sgy", _track(), side_dt_ns=0.0967,
                           elevation_cm=np.linspace(137, -174, 30).astype(int))
    assert readers.detect(p)[:2] == ["segy_radar", "segy"]       # radar first, seismic offered
    info = segy_radar.inspect(p)
    assert info.interval.raw == 967 and info.interval.unit == "0.1ps"
    assert info.interval.why == "side" and info.interval.source == "Line_009_C1.txt"
    assert info.step == pytest.approx(0.0967 * NS) and info.window == pytest.approx(64 * 0.0967 * NS)
    assert info.positions_crs == "" and "source X/Y" in info.positions_from
    assert "-2, read as 1/100" in info.positions_from
    xy, missing = segy_radar.gps_positions(p)
    assert missing == 0 and np.allclose(xy, _track(), atol=0.006)        # centimetres, not /2
    assert info.length == pytest.approx(29 * 0.07, abs=0.01)             # CDP X: distances
    r = readers.read(p, "segy_radar", position="spacing", spacing=0.07)
    assert r.provenance["kind"] == "gpr_section" and r.traces.amplitudes.shape == (30, 64)
    assert np.allclose(r.traces.amplitudes, radar_traces(30, 64))         # kept as written
    assert "1.37 m" in r.provenance["note"] and "(not used)" in r.provenance["note"]
    assert r.provenance["interval_unit"] == "0.1ps"


def test_without_a_stated_unit_the_reading_that_gives_a_radar_window_is_proposed(tmp_path):
    p = write_channel_file(tmp_path / "a_C2.sgy", _track(), ns=1024, dt=967)
    info = segy_radar.inspect(p)                     # ps: 990 ns, unusual; 0.1 ps: 99 ns
    assert info.interval.unit == "0.1ps" and info.interval.why == "window"
    q = write_channel_file(tmp_path / "b_C2.sgy", _track(), ns=256, dt=100)
    assert segy_radar.inspect(q).interval.unit == "ps"                    # 25.6 ns
    chosen = segy_radar.inspect(q, "ns")                                  # the user's reading
    assert chosen.interval.why == "chosen" and chosen.step == pytest.approx(100 * NS)
    assert segy_radar.inspect(radar_source(q, {"interval_unit": "0.1ps"})).step == \
        pytest.approx(0.01 * NS)


def test_a_pass_file_holds_its_channels_each_read_on_its_own_in_recording_order(tmp_path):
    tracks = [_track(12, side=-0.08 * c) for c in range(3)]
    for scan_major in (False, True):
        p = write_pass_file(tmp_path / f"pass_{scan_major}.sgy", tracks, scan_major=scan_major)
        assert readers.detect(p)[0] == "segy_radar"
        sources = segy_radar.channel_sources(p)
        assert sources == [radar_source(p, {"channel": c}) for c in (1, 2, 3)]
        assert shown_name(sources[1]) == f"{p.name}, channel 2" and file_of(sources[1]) == p
        info = segy_radar.inspect(sources[1])
        assert info.n_traces == 12 and info.positions_crs == "EPSG:25832"
        assert info.interval.why == "text" and info.step == pytest.approx(0.097 * NS)
        assert "CDP X/Y" in info.positions_from and "scalar -100)" in info.positions_from
        r = readers.read(p, "segy_radar", channel=2, position="spacing", spacing=0.07)
        assert np.allclose(r.traces.amplitudes, radar_traces(12, 64, seed=1) * 2)
        assert r.provenance["channel"] == 2 and r.provenance["channel_field"] == "inline"
        assert np.allclose(segy_radar.gps_positions(sources[2])[0], tracks[2], atol=0.006)
        places = [array_place("segy_radar", s) for s in sources]
        assert [pl.channel for pl in places] == [1, 2, 3]
        assert len({pl.group for pl in places}) == 1 and places[0].swath == p.stem
        assert all(pl.offset is None for pl in places)                    # measured, not stated
        with pytest.raises(ValueError, match="holds 3 channels"):
            readers.read(p, "segy_radar", position="spacing", spacing=0.07)
        with pytest.raises(ValueError, match="channel 7 is not in the file"):
            segy_radar.inspect(radar_source(p, {"channel": 7}))


def test_channel_files_of_a_swath_are_grouped_by_content_and_their_names(tmp_path):
    a = write_channel_file(tmp_path / "Duve_009_C1.sgy", _track())
    b = write_channel_file(tmp_path / "Duve_009_C8.sgy", _track(side=0.6))
    c = write_channel_file(tmp_path / "Duve_010_C1.sgy", _track(31))     # another trace count
    lone = write_channel_file(tmp_path / "line.sgy", _track())            # no channel in name
    pa, pb, pc = (array_place("segy_radar", p) for p in (a, b, c))
    assert (pa.swath, pa.channel, pb.channel) == ("Duve_009", 1, 8) and pa.group == pb.group
    assert pc.group != pa.group and array_place("segy_radar", lone) is None


def test_a_file_without_positions_is_placed_by_spacing_or_its_distances(tmp_path):
    p = write_segy(tmp_path / "flat.sgy", radar_traces(10, 32), dt_us=100, fmt=5,
                   text="GPR line 3, 500 MHz")
    info = segy_radar.inspect(p)
    assert info.positions == {} and info.length is None and info.antenna == "500MHz"
    with pytest.raises(ValueError, match="no GPS positions"):
        readers.read(p, "segy_radar", position="gps")
    t = readers.read(p, "segy_radar", position="spacing", spacing=0.05).traces
    assert np.allclose(t.x, np.arange(10) * 0.05)
    q = write_channel_file(tmp_path / "d_C3.sgy", _track(), side_dt_ns=0.0967)
    t = readers.read(q, "segy_radar", position="file").traces            # CDP X, in metres
    assert t.x[0] == 0.0 and t.x[-1] == pytest.approx(29 * 0.07, abs=0.01)


def test_a_seismic_file_stays_seismic_and_reads_as_before(tmp_path):
    a = np.linspace(-1, 1, 12, dtype=np.float32).reshape(3, 4)
    p = write_segy(tmp_path / "shots.sgy", a, dt_us=1000, text="SEISMIC LINE 4 STACK")
    assert readers.detect(p) == ["segy"]
    t = readers.read(p, position="spacing", spacing=2.0).traces
    assert t.step == 0.001 and np.allclose(t.amplitudes, a, atol=1e-6)


def test_a_binned_volume_is_refused(tmp_path):
    il, xl = np.meshgrid(np.arange(1, 71), np.arange(1, 71), indexing="ij")
    p = write_segy(tmp_path / "bins.sgy", radar_traces(4900, 16), dt_us=967, fmt=5,
                   text=MCGPR_TEXT, inline=il.ravel(), crossline=xl.ravel())
    with pytest.raises(ValueError, match="3D volume"):
        segy_radar.inspect(p)


@pytest.mark.parametrize("text, crs", [("C 3 CRS: EPSG:32630", "EPSG:32630"),
                                       ("GPS: UTM Zone 32N", "EPSG:32632"),
                                       ("ETRS89 / UTM zone 33N", "EPSG:25833"),
                                       ("UTM 19S", "EPSG:32719"), ("no crs here", "")])
def test_the_crs_the_text_header_names(text, crs):
    assert segy_radar.stated_crs(text) == crs


def test_a_radar_source_names_the_channel_and_the_reading():
    s = radar_source("D:/x/pass.sgy", {"channel": 3, "interval_unit": "ps", "position": "gps"})
    assert s == str(Path("D:/x/pass.sgy")) + "|channel=3;interval_unit=ps"
    assert split_source(s) == (split_source("D:/x/pass.sgy")[0], {"channel": 3,
                                                                  "interval_unit": "ps"})
    assert split_source("D:/x/odd|name.sgy")[1] == {}                    # no source: a path
    assert radar_source(s, {"channel": 4}).endswith("channel=4;interval_unit=ps")


def test_positions_alone_read_fewer_header_columns_and_give_the_same(tmp_path, monkeypatch):
    """Without the file's headers at hand, the positions read only the columns they need;
    what comes out, and every refusal, is what the whole headers give."""
    tracks = [_track(12, side=-0.08 * c) for c in range(3)]
    files = [write_pass_file(tmp_path / "pass.sgy", tracks),
             write_channel_file(tmp_path / "Line_009_C1.sgy", _track(), side_dt_ns=0.0967)]
    sources = [radar_source(files[0], {"channel": c}) for c in (1, 3)] + [str(files[1])]
    columns = []
    real = segy_radar._scan

    def counted(segyio, f, path, endian, until=None):
        attributes = f.attributes
        f.attributes = lambda field: columns.append(field) or attributes(field)
        return real(segyio, f, path, endian, until)
    monkeypatch.setattr(segy_radar, "_scan", counted)
    for source in sources:
        segy_radar._CACHE.clear()
        columns.clear()
        lean = segy_radar.gps_positions(source)[0]
        few = len(columns)
        segy_radar.inspect(source)                  # the whole headers, kept
        assert len(columns) > few
        np.testing.assert_array_equal(lean, segy_radar.gps_positions(source)[0])
    segy_radar._CACHE.clear()
    with pytest.raises(ValueError, match="channel 7 is not in the file"):
        segy_radar.gps_positions(radar_source(files[0], {"channel": 7}))
    flat = write_segy(tmp_path / "flat.sgy", radar_traces(10, 32), dt_us=100, fmt=5,
                      text="GPR line 3, 500 MHz")
    with pytest.raises(ValueError, match="hold no positions"):
        segy_radar.gps_positions(flat)
