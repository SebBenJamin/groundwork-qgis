"""IP values (chargeability, phase, polarizability) read in place of the resistivity with the
reader option value="ip". The files are made up here in the programs' real layouts."""
import numpy as np
import pytest

from groundwork_geophysics import readers
from groundwork_geophysics.core.readings import Readings, readings_mesh

BERT = """6
# x z
0 10.0
1 10.1
2 10.2
3 10.3
4 10.4
5 10.5
5
# a b m n rhoa {ip} err
1 4 2 3 100.0 5.0 0.03
2 5 3 4 110.0 0.0 0.03
3 6 4 5 120.0 -2.0 0.03
1 6 2 5 130.0 8.0 0.03
1 2 3 4 140.0 12.0 0.03
0
"""


def _bert(tmp_path, token="ip"):
    p = tmp_path / "line.data"
    p.write_text(BERT.replace("{ip}", token))
    return p


def test_bert_ip_column_is_read_as_ip_without_a_unit(tmp_path):
    p = _bert(tmp_path)
    plain = readers.read(p)
    assert plain.provenance["kind"] == "ert_measured" and plain.provenance["has_ip"]
    r = readers.read(p, value="ip")
    rd = r.mesh.readings
    assert r.provenance["kind"] == "ip_measured"
    assert (rd.quantity, rd.unit) == ("ip", "") and not rd.relative
    assert np.allclose(rd.measured, [5, 0, -2, 8, 12])
    assert rd.error is None                       # err is the resistivity's error


@pytest.mark.parametrize("token, quantity, unit", [
    ("ip/mrad", "phase", "mrad"), ("ip/mV/V", "chargeability", "mV/V"),
    ("ma", "chargeability", ""), ("phi", "phase", "")])
def test_bert_ip_unit_names_the_quantity(tmp_path, token, quantity, unit):
    r = readers.read(_bert(tmp_path, token), value="ip")
    assert (r.mesh.quantity, r.mesh.unit) == (quantity, unit)


def test_bert_ip_response_gives_a_misfit_in_the_unit(tmp_path):
    p = _bert(tmp_path, "ip/mrad")
    (tmp_path / "ip.vector").write_text("6\n1\n-2\n6\n12\n")
    r = readers.read(p, value="ip", response="ip.vector")
    rd = r.mesh.readings
    assert r.provenance["kind"] == "ip_misfit"
    assert np.allclose(rd.misfit(), [1, 1, 0, -2, 0])           # a zero reading has a misfit
    assert rd.misfit_unit == "mrad" and r.mesh.unit == "mrad"
    assert r.provenance["rms"] == pytest.approx(np.sqrt(6 / 5))
    assert r.provenance["rms_unit"] == "mrad" and r.provenance["rms_percent"] is None


def test_bert_without_ip_is_refused_under_ip(tmp_path):
    p = tmp_path / "line.data"
    p.write_text(BERT.replace(" {ip}", "").replace(" 5.0 0.03", " 0.03").replace(
        " 0.0 0.03", " 0.03").replace(" -2.0 0.03", " 0.03").replace(
        " 8.0 0.03", " 0.03").replace(" 12.0 0.03", " 0.03"))
    assert not readers.read(p).provenance["has_ip"]
    with pytest.raises(ValueError, match="no IP values"):
        readers.read(p, value="ip")


def test_ip_readings_are_linear_and_resistivities_are_not():
    a, m = np.array([0.0, 1, 2, 0, 0]), np.array([1.0, 2, 3, 2, 1])
    n, b = np.array([2.0, 3, 4, 4, 2]), np.array([3.0, 4, 5, 6, 5])
    ip = Readings(a, b, m, n, np.array([1.0, -1.0, 0.0, 3.0, 5.0]), np.full(5, np.nan),
                  has_calculated=False, quantity="phase", unit="mrad")
    mesh = readings_mesh(ip, "measured")
    assert np.isfinite(mesh.values).all() and mesh.point_values.min() < 0   # no logarithm
    assert mesh.values.min() == pytest.approx(2 / 3)       # plain mean of -1, 0 and 3
    assert (mesh.quantity, mesh.unit) == ("phase", "mrad")
    rho = Readings(a, b, m, n, np.array([10.0, 20, 30, 40, 50]), np.array([11.0, 20, 30, 40, 50]))
    assert rho.relative and rho.misfit_unit == "%" and rho.misfit()[0] == pytest.approx(10)


# -- model VTK ----------------------------------------------------------------------------
def _vtk(tmp_path, arrays, repeat_counts=False):
    text = ["# vtk DataFile Version 3.0", "made up", "ASCII", "DATASET UNSTRUCTURED_GRID",
            "POINTS 6 double", "0 0 0", "1 0 0", "2 0 0", "0 -1 0", "1 -1 0", "2 -1 0",
            "CELLS 2 10", "4 0 1 4 3", "4 1 2 5 4", "CELL_TYPES 2", "9", "9"]
    for k, (name, values) in enumerate(arrays):
        if k == 0 or repeat_counts:
            text += (["POINT_DATA 6"] if repeat_counts else []) + ["CELL_DATA 2"]
        text += [f"SCALARS {name} double 1", "LOOKUP_TABLE default"] + [str(v) for v in values]
    p = tmp_path / "model.vtk"
    p.write_text("\n".join(text) + "\n")
    return p


def test_pygimli_vtk_ip_array(tmp_path):
    p = _vtk(tmp_path, [("Resistivity", (100, 200)), ("ip", (4, 9)), ("S_Coverage", (1, 1))])
    assert readers.read(p).mesh.quantity == "resistivity"
    r = readers.read(p, value="ip")
    assert (r.mesh.quantity, r.mesh.unit) == ("ip", "") and np.allclose(r.mesh.values, [4, 9])
    assert r.provenance["array"] == "ip"


def test_cr2_vtk_names_the_counts_before_every_array(tmp_path):
    p = _vtk(tmp_path, [("Magnitude(ohm.m)", (100, 200)), ("Phase(mrad)", (-3, -8)),
                        ("Sensitivity(log10)", (-1, -2))], repeat_counts=True)
    plain = readers.read(p)
    assert plain.mesh.quantity == "resistivity" and np.allclose(plain.mesh.values, [100, 200])
    assert plain.mesh.coverage is not None              # found behind the repeated counts
    r = readers.read(p, value="ip")
    assert (r.mesh.quantity, r.mesh.unit) == ("phase", "mrad")
    assert np.allclose(r.mesh.values, [-3, -8])


def test_vtk_without_ip_is_refused_under_ip(tmp_path):
    with pytest.raises(ValueError, match="no IP values"):
        readers.read(_vtk(tmp_path, [("Resistivity", (100, 200))]), value="ip")


# -- cR2 (ResIPy) -------------------------------------------------------------------------
def _cr2_res(tmp_path, phases=(-5.0, -10.0, 2.0, -20.0)):
    rows = []
    for (x, z), mag, ph in zip(((0.5, -0.5), (1.5, -0.5), (0.5, -1.5), (1.5, -1.5)),
                               (100.0, 200.0, 50.0, 400.0), phases):
        row = [x, z, mag, ph, np.log10(mag), np.log10(1 / mag)]
        if ph < 0:                                  # cR2 leaves the last column out otherwise
            row.append(np.log10(np.sin(-ph / 1000) / mag))
        rows.append(" ".join(f"{v:.6e}" for v in row))
    p = tmp_path / "f001_res.dat"
    p.write_text("\n".join(rows) + "\n")
    return p


def test_cr2_result_magnitude_and_phase(tmp_path):
    p = _cr2_res(tmp_path)
    assert readers.detect(p)[0] == "r2_res_dat"
    plain = readers.read(p)
    assert plain.mesh.quantity == "resistivity" and plain.provenance["has_ip"]
    assert sorted(plain.mesh.values[np.isfinite(plain.mesh.values)]) == pytest.approx(
        [50, 100, 200, 400])
    r = readers.read(p, value="ip")
    assert (r.mesh.quantity, r.mesh.unit) == ("phase", "mrad")
    assert sorted(r.mesh.values[np.isfinite(r.mesh.values)]) == pytest.approx(
        [-20, -10, -5, 2])


def test_r2_result_is_refused_under_ip(tmp_path):
    p = tmp_path / "f001_res.dat"
    p.write_text("".join(f"{x} {z} {v} {np.log10(v)}\n" for x, z, v in
                         ((0.5, -0.5, 100.0), (1.5, -0.5, 200.0), (0.5, -1.5, 50.0),
                          (1.5, -1.5, 400.0))))
    assert readers.read(p).mesh.quantity == "resistivity"
    with pytest.raises(ValueError, match="no IP values"):
        readers.read(p, value="ip")


CR2_ERR = ("  P+  P-  C+  C-  Normalised_Error  Observed_Rho  Calculated_Rho  Observed_Phase  "
           "Calculated_Phase  Original_Weight  Final_Weight  C\n")


def test_cr2_misfit_file_gives_the_phase_misfit(tmp_path):
    rows = [(2, 3, 1, 4, 100.0, 110.0, -5.0, -6.0), (3, 4, 2, 5, 100.0, 95.0, -8.0, -8.0),
            (4, 6, 1, 3, 120.0, 123.0, -2.0, 1.0), (3, 5, 2, 6, 130.0, 136.5, -1.0, -3.0),
            (2, 5, 1, 6, 140.0, 126.0, 0.0, -1.0)]
    p = tmp_path / "f001_err.dat"
    p.write_text(CR2_ERR + "".join(
        f"{pp} {pm} {cp} {cm} 1.0 {o} {c} {op} {cph} 0.01 0.01 0\n"
        for pp, pm, cp, cm, o, c, op, cph in rows))
    (tmp_path / "electrodes.dat").write_text("".join(f"{x:.3f} 25.0 0.0\n"
                                                     for x in (0, 2, 4, 6, 8, 10)))
    plain = readers.read(p)
    assert plain.provenance["kind"] == "ert_misfit" and plain.provenance["has_ip"]
    assert np.allclose(plain.mesh.readings.misfit(), [10.0, -5.0, 2.5, 5.0, -10.0])
    r = readers.read(p, value="ip")
    rd = r.mesh.readings
    assert r.provenance["kind"] == "ip_misfit" and (rd.quantity, rd.unit) == ("phase", "mrad")
    assert np.allclose(rd.misfit(), [-1, 0, 3, -2, -1])
    assert np.allclose(rd.a, [0, 2, 0, 2, 0])               # C+ is the current electrode


def test_r2_misfit_file_is_refused_under_ip(tmp_path):
    from test_r2_err import _write
    assert not readers.read(_write(tmp_path)).provenance["has_ip"]
    with pytest.raises(ValueError, match="no IP values"):
        readers.read(_write(tmp_path), value="ip")


def test_vtk_point_values_before_the_cell_values_are_passed_over(tmp_path):
    p = _vtk(tmp_path, [("Resistivity", (100, 200)), ("ip", (4, 9))])
    p.write_text(p.read_text().replace(
        "CELL_DATA 2", "POINT_DATA 6\nSCALARS height double 1\nLOOKUP_TABLE default\n"
        "1 2 3 4 5 6\nCELL_DATA 2"))
    assert np.allclose(readers.read(p).mesh.values, [100, 200])
    assert np.allclose(readers.read(p, value="ip").mesh.values, [4, 9])


def test_a_logarithm_or_a_one_letter_array_is_no_ip_value(tmp_path):
    p = _vtk(tmp_path, [("Resistivity", (100, 200)), ("m", (4, 9)), ("Phase(log10)", (1, 2))])
    with pytest.raises(ValueError, match="no IP values"):
        readers.read(p, value="ip")


def test_ip_rms_is_worded_in_its_unit():
    from groundwork_geophysics.core.dataset_info import rms_text
    assert rms_text({"rms_percent": 3.21}) == "RMS 3.2 %"
    assert rms_text({"rms_percent": None, "rms": 14.88, "rms_unit": "mrad"}) == "RMS 14.9 mrad"
    assert rms_text({"rms_percent": None, "rms": 2.0, "rms_unit": ""}) == "RMS 2.0"
    assert rms_text({}) == ""


def test_cr2_result_rows_may_leave_both_conductivities_out(tmp_path):
    p = tmp_path / "f001_res.dat"
    rows = []
    for k, (x, z) in enumerate([(0, 0), (1, 0), (2, 0), (0, -1), (1, -1), (2, -1)]):
        mag = 100.0 + 10 * k
        row = f"{x:.3f} {z:.3f} {mag:.5e} {-5.0 - k:.5f} {np.log10(mag):.5e}"
        rows.append(row + ("" if k % 2 else " -2.0 -4.0"))          # five or seven numbers
    p.write_text("\n".join(rows) + "\n")
    r = readers.read(p)
    assert r.provenance["software"] == "cR2" and len(r.mesh.cells) > 0
    assert readers.read(p, value="ip").mesh.unit == "mrad"
    three_d = tmp_path / "f002_res.dat"                              # every row five: 3D R2
    three_d.write_text("".join(f"{x} 0.0 -1.0 100.0 2.0\n" for x in range(6)))
    with pytest.raises(ValueError, match="3D R2 result"):
        readers.read(three_d)
