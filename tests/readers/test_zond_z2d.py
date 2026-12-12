"""ZondRes2D data files (.z2d): measured readings, apparent polarizability, the saved model.
The files are made up here in the layout of the manual and the program's examples."""
import numpy as np
import pytest

from groundwork_geophysics import readers

HEAD = "C1  C2  P1  P2 ro_a res weight \n"
ROWS = [(0, 15, 5, 10, 100.0), (5, 20, 10, 15, 110.0), (10, 25, 15, 20, 120.0),
        (0, 30, 10, 20, 130.0), (0, 25, 5, 20, 140.0), (5, 30, 10, 25, 150.0)]


def _write(tmp_path, text=None, name="line.z2d"):
    if text is None:
        text = HEAD + "".join(f"{a:.2f} {b:.2f} {m:.2f} {n:.2f} {v} 1.0 1.0 \n"
                              for a, b, m, n, v in ROWS)
    p = tmp_path / name
    p.write_text(text)
    return p


def test_detect_and_read_measured(tmp_path):
    p = _write(tmp_path)
    assert readers.detect(p) == ["zond_z2d"]
    r = readers.read(p)
    rd = r.mesh.readings
    assert r.z_kind == "depth" and r.provenance["kind"] == "ert_measured"
    assert np.allclose(rd.measured, [v for *_e, v in ROWS]) and not rd.has_calculated
    assert np.allclose(rd.a, [0, 5, 10, 0, 0, 5]) and np.allclose(rd.n, [10, 15, 20, 20, 20, 25])
    assert "electrode_x" not in r.provenance      # the file numbers no electrodes
    assert r.provenance["n_electrodes"] == 7
    assert not r.provenance["has_ip"] and not r.provenance["has_model"]


def test_detected_by_content_under_another_name(tmp_path):
    assert readers.detect(_write(tmp_path, name="line.txt"))[0] == "zond_z2d"


def test_star_is_an_absent_electrode_and_decimal_commas_are_read(tmp_path):
    text = "C1  C2  P1  P2 ro_a res weight\n" + "".join(
        f"{a} * {m} {n} {v} 0,5 1\n" for a, m, n, v in
        ((0, 5, 10, "100,5"), (5, 10, 15, "110"), (10, 15, 20, "120"), (0, 10, 20, "130,25")))
    rd = readers.read(_write(tmp_path, text)).mesh.readings
    assert np.isnan(rd.b).all() and np.allclose(rd.measured, [100.5, 110, 120, 130.25])


def test_starred_header_is_a_remote_electrode(tmp_path):
    text = "C1  *C2  P1  P2 ro_a\n" + "".join(
        f"{a} -5000 {m} {n} {v}\n" for a, m, n, v in
        ((0, 5, 10, 100), (5, 10, 15, 110), (10, 15, 20, 120), (0, 10, 20, 130)))
    assert np.isnan(readers.read(_write(tmp_path, text)).mesh.readings.b).all()


def test_resistance_alone_gets_the_flat_ground_factor(tmp_path):
    # pole-dipole C1=0, P1=5, P2=10: k = 2 pi / (1/5 - 1/10) = 62.83; Wenner 0-5-10-15: 2 pi 5
    text = "C1 C2 P1 P2 res weight\n0 * 5 10 1.664 1\n0 15 5 10 2 1\n5 20 10 15 2 1\n" \
           "0 30 10 20 1 1\n"
    r = readers.read(_write(tmp_path, text))
    assert np.allclose(r.mesh.readings.measured, [104.55, 62.83, 62.83, 62.83], atol=0.01)
    assert "flat ground" in r.provenance["note"]


def test_resistance_alone_with_topography_is_refused(tmp_path):
    text = "C1 C2 P1 P2 res weight\n0 15 5 10 2 1\n5 20 10 15 2 1\n10 25 15 20 2 1\n" \
           "topo\n0 100\n25 104\n"
    with pytest.raises(ValueError, match="topography"):
        readers.read(_write(tmp_path, text))


def test_topography_and_extra_nodes_end_the_readings(tmp_path):
    p = _write(tmp_path)
    p.write_text(p.read_text() + "*** -5.0\n*** 35.0\ngeocoord 1 2 3 4\ntopo#\n0 0  !start\n"
                 "0.00 220.00\n30.00 225.00\n")
    r = readers.read(p)
    assert len(r.mesh.readings) == len(ROWS)
    assert r.provenance["topography"] == "topo#" and r.provenance["topography_points"] == 2


def test_apparent_polarizability_is_the_ip_value(tmp_path):
    text = "C1  C2  P1  P2 ro_a res eta_a weight\n" + "".join(
        f"{a} {b} {m} {n} {v} 1 {eta} 1\n" for (a, b, m, n, v), eta in
        zip(ROWS, (0.5, 0.0, -0.2, 2.5, 4.0, 1.0)))
    p = _write(tmp_path, text)
    assert readers.read(p).provenance["has_ip"]
    r = readers.read(p, value="ip")
    assert r.provenance["kind"] == "ip_measured"
    assert (r.mesh.quantity, r.mesh.unit) == ("polarizability", "%")
    assert np.allclose(r.mesh.readings.measured, [0.5, 0.0, -0.2, 2.5, 4.0, 1.0])


def test_no_eta_a_is_refused_under_ip(tmp_path):
    with pytest.raises(ValueError, match="no IP values"):
        readers.read(_write(tmp_path), value="ip")


def test_channel_and_time_lapse_files_are_refused_with_the_reason(tmp_path):
    chan = "\t\t\t\ttime_#chann\t0.05\t0.065\nC1\tC2\tP1\tP2\tres\tipi1\tipi2\n1\t2\t3\t4\t1\t0.2\t0.1\n"
    p = _write(tmp_path, chan)
    assert readers.detect(p)[0] == "zond_z2d"
    with pytest.raises(ValueError, match="channels"):
        readers.read(p)
    lapse = "C1\tC2\tP1\tP2\tres1\tres2\n0\t*\t2\t4\t5.5\t5.6\n"
    with pytest.raises(ValueError, match="time-lapse"):
        readers.read(_write(tmp_path, lapse))


def test_a_short_row_names_the_reading(tmp_path):
    p = _write(tmp_path)
    p.write_text(p.read_text() + "0.00 15.00 5.00\n")
    with pytest.raises(ValueError, match="reading 7"):
        readers.read(p)


MODEL = ("model\n100 10 1000 1\n0 5 10 20\n0 1 2,5\n1 0 1 0\n"
         "10 20\n30 40\n50 60,5\n"
         "0 0\n0 0\n0 0\n")


def test_the_saved_model_is_read_by_its_own_format(tmp_path):
    p = _write(tmp_path)
    p.write_text(p.read_text() + "topo\n0 100\n30 104\n" + MODEL)
    assert readers.detect(p) == ["zond_z2d", "zond_z2d_model"]
    assert readers.read(p).provenance["has_model"]              # the readings, as before
    r = readers.read(p, reader="zond_z2d_model")
    m = r.mesh
    assert r.z_kind == "depth" and m.quantity == "resistivity" and len(m.cells) == 6
    assert np.allclose(m.values, [10, 20, 30, 40, 50, 60.5])   # column by column, top first
    first, last = m.vertices[m.cells[0]], m.vertices[m.cells[5]]
    assert (first[:, 0].min(), first[:, 0].max(), first[:, 1].max()) == (0, 5, 1)
    assert (last[:, 0].min(), last[:, 0].max(), last[:, 1].min(), last[:, 1].max()) == \
        (10, 20, 1, 2.5)
    assert not r.provenance["uniform"]


def test_model_format_on_a_file_without_a_model_says_so(tmp_path):
    with pytest.raises(ValueError, match="no model"):
        readers.read(_write(tmp_path), reader="zond_z2d_model")


def test_a_model_with_too_few_rows_is_refused(tmp_path):
    p = _write(tmp_path)
    p.write_text(p.read_text() + MODEL.replace("50 60,5\n0 0\n0 0\n0 0\n", ""))
    with pytest.raises(ValueError, match="3 columns"):
        readers.read(p, reader="zond_z2d_model")


def test_negative_resistance_is_refused_not_turned_positive(tmp_path):
    text = "C1 C2 P1 P2 res weight\n0 15 5 10 -2 1\n5 20 10 15 2 1\n0 30 10 20 1 1\n"
    with pytest.raises(ValueError, match="negative"):
        readers.read(_write(tmp_path, text))


def test_a_remote_electrode_keeps_its_distance_in_the_flat_ground_factor(tmp_path):
    # C2 far off the line (remote in the picture) still counts in the geometric factor
    rows = [(0, 5, 10), (5, 10, 15), (10, 15, 20), (0, 10, 20), (15, 20, 25), (20, 25, 30)]
    text = "C1 C2 P1 P2 res\n" + "".join(f"{a} -2000 {m} {n} 1\n" for a, m, n in rows)
    rd = readers.read(_write(tmp_path, text)).mesh.readings
    assert np.isnan(rd.b).all()
    k = 2 * np.pi / (1 / 5 - 1 / 10 - 1 / 2005 + 1 / 2010)
    assert rd.measured[0] == pytest.approx(k) and k != pytest.approx(2 * np.pi * 10, rel=1e-6)
