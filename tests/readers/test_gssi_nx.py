"""GSSI Flex NX radar files (.nx): a zip of JSON parts, the scans as stored (float32)."""
import zipfile

import numpy as np
import pytest

from groundwork_geophysics import readers
from groundwork_geophysics.readers import gssi_nx
from gpr_files import write_nx

NS = 1e-9


def _scans(n=6, ns=16):
    return (np.arange(n * ns, dtype=np.float32).reshape(n, ns) % 7 - 3) / 100


def test_nx_round_trip(tmp_path):
    a = _scans()
    path = write_nx(tmp_path / "Scan 003.nx", a, range_ns=64.0)
    assert readers.detect(path) == ["gssi_nx"]
    r = readers.read(path)
    t = r.traces
    assert r.mesh is None and r.z_kind == "depth"
    assert t.amplitudes.dtype == np.float32 and (t.amplitudes == a).all()
    assert t.domain == "time" and t.first == 0.0 and t.step == pytest.approx(4 * NS)
    assert np.allclose(t.x, np.arange(6) * 0.0025)           # 400 scans per metre
    assert list(t.numbers) == [1, 2, 3, 4, 5, 6]
    p = r.provenance
    assert p["reader"] == "gssi_nx" and p["kind"] == "gpr_section" and p["method"] == "gpr"
    assert p["bits"] == 32 and p["reserved_samples"] == 0
    assert p["time_zero_file"] == pytest.approx(2 * NS)       # the file's zero position
    assert p["dielectric"] == pytest.approx(10.0) and p["antenna"] == "NX15"
    assert readers.default_name(path) == "Scan 003 (NX15)"


def test_nx_inspect_reads_no_scans(tmp_path):
    path = write_nx(tmp_path / "a.nx", _scans(11, 8), range_ns=40.0, scans_per_unit=20.0)
    with zipfile.ZipFile(path) as z:                          # the scans taken out of the file
        parts = {n: z.read(n) for n in z.namelist() if "RADARDATA" not in n}
    with zipfile.ZipFile(path, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    info = gssi_nx.inspect(path)
    assert (info.n_traces, info.n_samples) == (11, 8)
    assert info.step == pytest.approx(5 * NS) and info.window == pytest.approx(40 * NS)
    assert info.trace_step == pytest.approx(0.05) and info.length == pytest.approx(0.5)
    assert info.velocity == pytest.approx(299792458.0 / 10 ** 0.5)
    with pytest.raises(ValueError, match="RADARDATA"):
        readers.read(path)


def test_nx_marks_are_told_and_not_drawn(tmp_path):
    path = write_nx(tmp_path / "a.nx", _scans(), 64.0, marks=[("Arch 1", 2757.8, 2.5e-9)])
    [note] = gssi_nx.inspect(path).notes
    assert note == 'Mark "Arch 1" at scan 2758, 2.50 ns (as the file gives it; marks are not drawn).'
    assert readers.read(path).provenance["notes"] == [note]


def test_nx_other_units_and_no_wheel_ask_for_the_spacing(tmp_path):
    feet = write_nx(tmp_path / "ft.nx", _scans(), 64.0, scans_per_unit=24.0, units="ft")
    info = gssi_nx.inspect(feet)
    assert info.trace_step is None and info.length is None
    assert 'scans per "ft"' in info.notes[0]
    with pytest.raises(ValueError, match="enter the trace spacing"):
        readers.read(feet)
    assert np.allclose(readers.read(feet, position="spacing", spacing=0.5).traces.x[:3],
                       [0.0, 0.5, 1.0])
    time = write_nx(tmp_path / "t.nx", _scans(), 64.0, scans_per_unit=0)
    assert gssi_nx.inspect(time).trace_step is None


def test_nx_time_zero_and_dielectric_only_when_the_file_states_them(tmp_path):
    info = gssi_nx.inspect(write_nx(tmp_path / "a.nx", _scans(), 64.0, position_s=0,
                                    dielectric=0))
    assert info.time_zero == 0.0 and info.velocity is None and info.dielectric is None
    late = gssi_nx.inspect(write_nx(tmp_path / "b.nx", _scans(), 64.0, position_s=3e-9))
    assert late.time_zero is None and "not taken as time zero" in late.notes[0]
    section = gssi_nx.sample_traces(tmp_path / "a.nx", limit=3)
    assert section.amplitudes.shape == (3, 16) and list(section.x) == [0, 2, 4]


def test_nx_scans_are_put_in_the_order_of_their_numbers(tmp_path):
    a = _scans(4)
    path = write_nx(tmp_path / "a.nx", a[[2, 0, 3, 1]], 64.0, numbers=[2, 0, 3, 1])
    assert (readers.read(path).traces.amplitudes == a).all()
    twice = write_nx(tmp_path / "b.nx", a, 64.0, numbers=[1, 0, 1, 2])
    with pytest.raises(ValueError, match="come twice"):
        readers.read(twice)


def test_nx_files_that_are_refused(tmp_path):
    a = _scans()
    with pytest.raises(ValueError, match="holds 2 channels"):
        readers.read(write_nx(tmp_path / "c.nx", a, 64.0, channels=2))
    with pytest.raises(ValueError, match="16-bit"):
        readers.read(write_nx(tmp_path / "b.nx", a, 64.0, bits=16))
    with pytest.raises(ValueError, match="no time range"):
        readers.read(write_nx(tmp_path / "r.nx", a, 0.0))
    with pytest.raises(ValueError, match="give 9 scans, the file holds 6"):
        readers.read(write_nx(tmp_path / "n.nx", a, 64.0, count=9))
    with pytest.raises(ValueError, match="fewer than 2 scans"):
        readers.read(write_nx(tmp_path / "one.nx", a[:1], 64.0))
    plain = tmp_path / "plain.nx"
    plain.write_text("not a zip", encoding="ascii")
    with pytest.raises(ValueError, match="not a GSSI Flex NX file"):
        readers.read(plain)
    with zipfile.ZipFile(tmp_path / "empty.nx", "w") as z:
        z.writestr("readme.txt", "nothing")
    with pytest.raises(ValueError, match="no -PROPERTIES.JSON part"):
        readers.read(tmp_path / "empty.nx")
