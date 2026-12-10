"""IDS GeoRadar array files (.dt and the survey software's processed copies): blocks of 1,028
bytes, one trace of 512 samples each, one channel per file."""
import numpy as np
import pytest

from groundwork_geophysics import readers
from groundwork_geophysics.readers import ids_dt
from gpr_files import write_ids_dt, write_impulseradar

NS = 1e-9


def _traces(n=9):
    return (np.arange(n * 512, dtype=np.int32).reshape(n, 512) * 53 % 4001 - 2000).astype(np.int16)


def test_ids_dt_round_trip(tmp_path):
    a = _traces()
    path = write_ids_dt(tmp_path / "LA030012.dt", a, spacing=0.045)
    assert readers.detect(path) == ["ids_dt"]
    r = readers.read(path)
    t = r.traces
    assert r.mesh is None and r.z_kind == "depth"
    assert t.amplitudes.dtype == np.int16 and (t.amplitudes == a).all()
    assert t.domain == "time" and t.first == 0.0 and t.step == pytest.approx(90 * NS / 512)
    assert np.allclose(t.x, np.arange(9) * 0.045)
    assert list(t.numbers) == list(range(1, 10))
    p = r.provenance
    assert p["reader"] == "ids_dt" and p["kind"] == "gpr_section" and p["method"] == "gpr"
    assert p["source_name"] == "LA030012.dt" and p["bits"] == 16 and p["n_samples"] == 512
    assert p["time_zero_file"] is None and p["antenna"] == "" and p["notes"] == []
    assert readers.default_name(path) == "LA030012"


def test_ids_dt_inspect(tmp_path):
    path = write_ids_dt(tmp_path / "a.dt", _traces(), window_s=60e-9, spacing=0.05)
    info = ids_dt.inspect(path)
    assert (info.n_traces, info.n_samples) == (9, 512)
    assert info.window == pytest.approx(60 * NS) and info.step == pytest.approx(60 * NS / 512)
    assert info.trace_step == pytest.approx(0.05) and info.length == pytest.approx(0.4)
    assert info.time_zero is None and info.velocity is None and info.frequency_mhz is None


def test_ids_dt_processed_copy_gives_its_start_time_and_filters(tmp_path):
    a = _traces()
    path = write_ids_dt(tmp_path / "LA010001.D00", a, processed=True, start_time_s=6.5e-9,
                        filters=("Vertical bandpass filter (TD)", "Move start time"))
    assert readers.detect(path) == ["ids_dt"]
    info = ids_dt.inspect(path)
    assert info.time_zero == pytest.approx(6.5 * NS)
    assert info.notes == ["The survey software has processed this file (Vertical bandpass "
                          "filter (TD), Move start time); the samples are read as stored."]
    assert (readers.read(path).traces.amplitudes == a).all()
    raw = write_ids_dt(tmp_path / "LA010002.dt", a, start_time_s=0.0)
    assert ids_dt.inspect(raw).time_zero is None
    late = write_ids_dt(tmp_path / "LA010003.d01", a, processed=True, start_time_s=200e-9)
    info = ids_dt.inspect(late)
    assert info.time_zero is None and "outside its time window" in info.notes[0]


def test_ids_dt_upper_case_extension_and_other_copies(tmp_path):
    a = _traces(4)
    for name in ("LA010001.DT", "LA010001.D00", "LA010001.d07"):
        path = write_ids_dt(tmp_path / name, a, processed=not name.lower().endswith(".dt"))
        assert readers.detect(path) == ["ids_dt"]
        assert (readers.read(path).traces.amplitudes == a).all()


def test_ids_dt_blank_first_header_block_is_read_from_the_counts_block(tmp_path):
    a = _traces(4)
    path = write_ids_dt(tmp_path / "a.dt", a, window_s=90e-9, blank_v0=True)
    info = ids_dt.inspect(path)
    assert info.window == pytest.approx(90 * NS) and info.trace_step == pytest.approx(0.05)


def test_ids_dt_sample_traces_take_every_kth_trace(tmp_path):
    a = _traces(25)
    path = write_ids_dt(tmp_path / "a.dt", a)
    section = ids_dt.sample_traces(path, limit=10)
    assert section.amplitudes.shape == (9, 512) and list(section.x) == list(range(0, 25, 3))
    assert (section.amplitudes == a[::3]).all()


def test_ids_dt_without_a_distance_asks_for_the_spacing(tmp_path):
    path = write_ids_dt(tmp_path / "a.dt", _traces(), spacing=0.0)
    info = ids_dt.inspect(path)
    assert info.trace_step is None and "no single distance" in info.notes[0]
    with pytest.raises(ValueError, match="enter the trace spacing"):
        readers.read(path)
    assert np.allclose(readers.read(path, position="spacing", spacing=0.1).traces.x[:3],
                       [0.0, 0.1, 0.2])


def test_ids_dt_a_count_that_differs_and_a_file_that_ends_in_a_block_are_told(tmp_path):
    a = _traces()
    path = write_ids_dt(tmp_path / "a.dt", a, count=12, tail=b"\0" * 100)
    notes = ids_dt.inspect(path).notes
    assert "The file ends inside a block: the last 100 bytes are left out." in notes
    assert "The header lists 12 traces, the file holds 9; 9 are read." in notes
    assert (readers.read(path).traces.amplitudes == a).all()


def test_ids_dt_files_that_are_refused(tmp_path):
    a = _traces()
    with pytest.raises(ValueError, match="fewer than 2 traces"):
        readers.read(write_ids_dt(tmp_path / "one.dt", a[:1]))
    with pytest.raises(ValueError, match="no time window"):
        readers.read(write_ids_dt(tmp_path / "w.dt", a, window_s=0.0))
    with pytest.raises(ValueError, match="tagged b'X'"):
        readers.read(write_ids_dt(tmp_path / "x.dt", a, odd_tag_at=4))
    short = tmp_path / "short.dt"
    short.write_bytes(write_ids_dt(tmp_path / "f.dt", a).read_bytes()[:3 * 1028])
    with pytest.raises(ValueError, match="no traces after its header blocks"):
        readers.read(short)
    other = tmp_path / "other.dt"
    other.write_bytes(b"1,2,3\n" * 400)
    assert readers.detect(other) == []
    with pytest.raises(ValueError, match="not an IDS GeoRadar file"):
        ids_dt.IdsDtReader().read(other)
    with pytest.raises(ValueError, match="unknown trace position"):
        readers.read(write_ids_dt(tmp_path / "p.dt", a), position="elsewhere")


def test_other_formats_with_a_dt_name_or_ipr_files_are_not_taken(tmp_path):
    other = tmp_path / "table.dt"
    other.write_text("x,y\n1,2\n", encoding="ascii")
    assert "ids_dt" not in readers.detect(other)
    ipr = write_impulseradar(tmp_path / "L.iprb", _traces(), 8.0)
    assert readers.detect(ipr) == ["impulseradar"]


def test_ids_dt_another_block_size_is_refused_with_the_size(tmp_path):
    """A file of this kind written in other blocks is recognised and refused by name, not
    passed over as an unknown file."""
    import struct
    path = write_ids_dt(tmp_path / "line.dt", _traces())
    raw = bytearray(path.read_bytes())
    raw[4:8] = struct.pack("<i", 2052)
    path.write_bytes(bytes(raw))
    assert "ids_dt" in readers.detect(path)
    with pytest.raises(ValueError, match="blocks of 2052 bytes"):
        ids_dt.inspect(path)
