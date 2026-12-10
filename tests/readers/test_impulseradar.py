"""ImpulseRadar channel files (.iprh + .iprb): a text header and 16-bit samples as stored."""
import numpy as np
import pytest

from groundwork_geophysics import readers
from groundwork_geophysics.readers import impulseradar
from gpr_files import write_impulseradar

NS = 1e-9


def _traces(n=12, ns=40):
    return (np.arange(n * ns, dtype=np.int32).reshape(n, ns) * 37 % 2001 - 1000).astype(np.int16)


def test_impulseradar_round_trip(tmp_path):
    a = _traces()
    path = write_impulseradar(tmp_path / "Line_001_A03.iprb", a, window_ns=8.0, zero_level=5,
                              interval=0.0392)
    assert readers.detect(path) == ["impulseradar"]
    r = readers.read(path)
    t = r.traces
    assert r.mesh is None and r.z_kind == "depth"
    assert t.amplitudes.dtype == np.int16 and (t.amplitudes == a).all()
    assert t.domain == "time" and t.first == 0.0 and t.step == pytest.approx(0.2 * NS)
    assert np.allclose(t.x, np.arange(12) * 0.0392)
    assert list(t.numbers) == list(range(1, 13))
    p = r.provenance
    assert p["reader"] == "impulseradar" and p["kind"] == "gpr_section" and p["method"] == "gpr"
    assert p["source_name"] == "Line_001_A03.iprb" and p["bits"] == 16
    assert p["time_zero_file"] == pytest.approx(5 * 0.2 * NS) and p["antenna"] == "450MHz"
    assert p["frequency_mhz"] == 450.0 and p["reserved_samples"] == 0
    assert readers.default_name(path) == "Line_001_A03 (450MHz)"


def test_impulseradar_inspect_reads_no_samples(tmp_path):
    path = write_impulseradar(tmp_path / "a.iprb", _traces(), window_ns=8.0, zero_level=0)
    info = impulseradar.inspect(path)
    assert (info.n_traces, info.n_samples) == (12, 40)
    assert info.window == pytest.approx(8 * NS) and info.step == pytest.approx(0.2 * NS)
    assert info.time_zero == 0.0 and info.velocity is None and info.dielectric is None
    assert info.trace_step == pytest.approx(0.04) and info.length == pytest.approx(0.44)
    assert info.notes == ["The file is one channel of an array of 8; it is read as a radargram "
                          "of its own."]


def test_impulseradar_either_file_reads_the_same(tmp_path):
    a = _traces()
    path = write_impulseradar(tmp_path / "L.iprb", a, window_ns=8.0)
    for chosen in (path, tmp_path / "L.iprh"):
        assert readers.detect(chosen) == ["impulseradar"]
        assert (readers.read(chosen).traces.amplitudes == a).all()
        assert impulseradar.inspect(chosen).n_traces == 12


def test_impulseradar_upper_case_names(tmp_path):
    a = _traces()
    write_impulseradar(tmp_path / "LINE.IPRB", a, window_ns=8.0)
    assert (tmp_path / "LINE.IPRH").is_file()
    for name in ("LINE.IPRB", "LINE.IPRH"):
        assert (readers.read(tmp_path / name).traces.amplitudes == a).all()
    # a header whose case differs from the data file's
    (tmp_path / "LINE.IPRH").rename(tmp_path / "LINE.iprh")
    assert (readers.read(tmp_path / "LINE.IPRB").traces.amplitudes == a).all()


def test_impulseradar_time_zero_and_distance_only_when_the_file_states_them(tmp_path):
    info = impulseradar.inspect(write_impulseradar(tmp_path / "a.iprb", _traces(), 8.0,
                                                   interval=None, antenna="", channels=1))
    assert info.time_zero is None and info.antenna == "" and info.frequency_mhz is None
    assert info.trace_step is None and info.length is None
    assert info.notes == ["The file gives no distance between traces; enter the trace spacing."]
    with pytest.raises(ValueError, match="enter the trace spacing"):
        readers.read(tmp_path / "a.iprb")
    r = readers.read(tmp_path / "a.iprb", position="spacing", spacing=0.5)
    assert np.allclose(r.traces.x[:3], [0.0, 0.5, 1.0])
    other = write_impulseradar(tmp_path / "b.iprb", _traces(), 8.0, zero_level=400)
    assert impulseradar.inspect(other).time_zero is None
    assert "outside the 40 samples" in impulseradar.inspect(other).notes[0]
    timed = write_impulseradar(tmp_path / "c.iprb", _traces(), 8.0, trig="time")
    assert impulseradar.inspect(timed).trace_step is None
    assert "not by the wheel" in impulseradar.inspect(timed).notes[0]


def test_impulseradar_unknown_keys_and_missing_optional_keys_are_fine(tmp_path):
    a = _traces()
    plain = write_impulseradar(tmp_path / "p.iprb", a, 8.0, extra_keys=False, channels=None)
    assert impulseradar.inspect(plain).notes == []
    path = write_impulseradar(tmp_path / "q.iprb", a, 8.0)
    head = tmp_path / "q.iprh"
    head.write_bytes(head.read_bytes().replace(b"\r\n", b"\n") + "Kommentar:  ä\n".encode("latin-1"))
    assert (readers.read(path).traces.amplitudes == a).all()


def test_impulseradar_sample_traces_take_every_kth_trace(tmp_path):
    a = _traces(25)
    path = write_impulseradar(tmp_path / "a.iprb", a, 8.0)
    section = impulseradar.sample_traces(path, limit=10)
    assert section.amplitudes.shape == (9, 40) and list(section.x) == list(range(0, 25, 3))
    assert (section.amplitudes == a[::3]).all()
    assert section.step == pytest.approx(0.2 * NS) and section.domain == "time"


def test_impulseradar_a_trace_count_that_differs_is_told(tmp_path):
    path = write_impulseradar(tmp_path / "a.iprb", _traces(), 8.0, last_trace=14)
    [note] = [n for n in impulseradar.inspect(path).notes if "lists" in n]
    assert note == "The header file lists 14 traces, the data file holds 12; 12 are read."
    assert readers.read(path).traces.n_traces == 12


def test_impulseradar_files_that_are_refused(tmp_path):
    a = _traces()
    lone = write_impulseradar(tmp_path / "lone.iprb", a, 8.0)
    (tmp_path / "lone.iprh").unlink()
    with pytest.raises(ValueError, match="header file lone.IPRH is missing"):
        readers.read(lone)
    only = write_impulseradar(tmp_path / "only.iprb", a, 8.0)
    only.unlink()
    with pytest.raises(ValueError, match="data file only.IPRB is missing"):
        readers.read(tmp_path / "only.iprh")
    cut = write_impulseradar(tmp_path / "cut.iprb", a, 8.0)
    cut.write_bytes(cut.read_bytes()[:-6])
    with pytest.raises(ValueError, match="does not fit whole traces of 40 samples"):
        readers.read(cut)
    wide = write_impulseradar(tmp_path / "wide.iprb", a, 8.0)
    wide.write_bytes(a.astype("<i4").tobytes())
    with pytest.raises(ValueError, match="4 bytes per sample"):
        readers.read(wide)
    with pytest.raises(ValueError, match="fewer than 2 traces"):
        readers.read(write_impulseradar(tmp_path / "one.iprb", a[:1], 8.0))
    with pytest.raises(ValueError, match="no time window"):
        readers.read(write_impulseradar(tmp_path / "w.iprb", a, 0.0))
    text = tmp_path / "t.iprb"
    text.write_bytes(b"\0" * 80)
    (tmp_path / "t.iprh").write_text("just some words\n", encoding="ascii")
    with pytest.raises(ValueError, match="not an ImpulseRadar header"):
        readers.read(text)
    with pytest.raises(ValueError, match="unknown trace position"):
        readers.read(path_of(tmp_path, a), position="elsewhere")


def path_of(tmp_path, a):
    return write_impulseradar(tmp_path / "z.iprb", a, 8.0)
