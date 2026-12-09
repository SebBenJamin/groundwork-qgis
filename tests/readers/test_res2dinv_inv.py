"""RES2DINV result files (.INV): the blocks as the file gives them, hung by depth."""
import numpy as np
import pytest

from groundwork_geophysics import readers
from tests.conftest import FIXTURES

FILE = FIXTURES / "ert" / "res2dinv_made_up.INV"


def test_the_result_file_is_recognised_by_its_ending_and_header(tmp_path):
    assert readers.detect(FILE) == ["res2dinv_inv"]
    other = tmp_path / "notes.inv"
    other.write_text("some text\nmore text\n")
    assert readers.detect(other) == []
    renamed = tmp_path / "result.dat"
    renamed.write_bytes(FILE.read_bytes())
    assert "res2dinv_inv" not in readers.detect(renamed)        # .dat is the data file's
    assert readers.read(renamed, reader="res2dinv_inv").mesh is not None


def test_the_last_iteration_is_read_block_by_block():
    r = readers.read(FILE)
    mesh = r.mesh
    assert r.z_kind == "depth"
    assert len(mesh.cells) == 13 and mesh.quantity == "resistivity" and mesh.unit == "ohm.m"
    assert mesh.values.tolist() == [20, 40, 60, 80, 100, 120, 140, 160, 180, 200,
                                    400, 600, 800]
    boxes = mesh.vertices.reshape(13, 4, 2)
    x0, x1 = boxes[:, :, 0].min(axis=1), boxes[:, :, 0].max(axis=1)
    z0, z1 = boxes[:, :, 1].min(axis=1), boxes[:, :, 1].max(axis=1)
    assert x0[:5].tolist() == [2, 4, 6, 8, 10] and x1[:5].tolist() == [4, 6, 8, 10, 12]
    assert x0[10:].tolist() == [4, 6, 8] and x1[10:].tolist() == [6, 8, 10]
    assert z0[:5].tolist() == [0] * 5 and z1[:5].tolist() == [1] * 5
    assert z0[5:10].tolist() == [1] * 5 and z1[5:10].tolist() == [2] * 5
    assert z0[10:].tolist() == [2] * 3 and z1[10:].tolist() == [3] * 3    # as thick as before
    assert np.allclose(mesh.coverage, 0.5 * np.arange(1, 14))
    p = r.provenance
    assert p["iteration"] == 2 and p["iterations"] == [1, 2] and p["rms_percent"] == 4.1
    assert p["n_layers"] == 3 and p["n_blocks"] == 13 and p["title"] == "Made-up line"
    assert p["software"].startswith("RES2DINV ver. 3.54")


def test_the_last_layer_grows_as_the_layers_above_it(tmp_path):
    text = FILE.read_bytes().decode().replace("5,     2.0000", "5,     2.2000")
    p = tmp_path / "grow.INV"
    p.write_bytes(text.encode())
    r = readers.read(p)                      # thicknesses 1.0, 1.2: the last one 1.44
    assert r.provenance["last_layer_bottom"] == pytest.approx(3.64)
    assert r.mesh.vertices[:, 1].max() == pytest.approx(3.64)


def test_another_iteration_can_be_asked_for():
    r = readers.read(FILE, iteration=1)
    assert r.mesh.values[:3].tolist() == [10, 20, 30] and r.provenance["rms_percent"] == 12.3
    with pytest.raises(ValueError, match="no iteration 7 .*1 to 2"):
        readers.read(FILE, iteration=7)


def test_what_cannot_be_read_is_said(tmp_path):
    text = FILE.read_bytes().decode()
    data_only = tmp_path / "line.INV"
    data_only.write_bytes(text.split("INVERSION RESULTS")[0].encode())
    with pytest.raises(ValueError, match="looks like a RES2DINV data file"):
        readers.read(data_only)
    ip = tmp_path / "ip.INV"
    ip.write_bytes(text.replace("8\r\n1\r\n0\r\n", "8\r\n1\r\n1\r\n", 1).encode())
    with pytest.raises(ValueError, match="IP values"):
        readers.read(ip)
    short = tmp_path / "short.INV"
    short.write_bytes(text.replace("     10.0000,     180.00\r\n", "").encode())
    with pytest.raises(ValueError, match="layer 2"):
        readers.read(short)
    no_table = tmp_path / "no_table.INV"
    no_table.write_bytes(text.replace("Block No.", "Blocks").encode())
    assert readers.read(no_table).mesh.coverage is None


def _general(tmp_path, name="general.INV", edges="counted"):
    """The made-up result in the general array format (array type 11) with topography:
    seven electrodes 2 m apart, the block edges counted in electrode spacings from 1."""
    lines = FILE.read_bytes().decode().split("\r\n")
    at = lines.index("INVERSION RESULTS")
    readings = [f"4  {x:.4f}  0.5  {x + 6:.4f}  0.6  {x + 2:.4f}  0.5  {x + 4:.4f}  0.4  30.0"
                for x in (0.0, 2.0, 4.0, 6.0)]
    head = ["Made-up line", "      2.0000", "11", "7",
            "Type of measurement (0=resistivity,1=resistance)", "0", "4", "2", "0"]
    body = lines[at:]
    if edges == "counted":                       # 4 m is edge 3, 10 m edge 6
        body = [f"      {float(ln.split(',')[0]) / 2 + 1:.4f},{ln.split(',')[1]}"
                if ln.count(",") == 1 and ln.split(",")[1].strip()
                and "." in ln.split(",")[0] else ln for ln in body]
    elif edges == "off":                         # neither metres nor counted
        body = [ln.replace("      4.0000,", "     40.0000,").replace("      6.0000,", "     42.0000,")
                .replace("      8.0000,", "     44.0000,").replace("     10.0000,", "     46.0000,")
                for ln in body]
    text = "\r\n".join(head + readings + body)
    text = text.replace("Block No.", "TOPOGRAPHICAL DATA\r\n2\r\n7\r\n 0.0 0.5\r\nBlock No.", 1)
    text = text.replace("Total Time   RMS Error", "Total Time   % Abs. Error")
    path = tmp_path / name
    path.write_bytes(text.encode())
    return path


def test_a_general_array_result_with_topography_is_read(tmp_path):
    path = _general(tmp_path)
    assert readers.detect(path) == ["res2dinv_inv"]
    r = readers.read(path)
    boxes = r.mesh.vertices.reshape(13, 4, 2)
    x0, x1 = boxes[:, :, 0].min(axis=1), boxes[:, :, 0].max(axis=1)
    assert x0[:5].tolist() == [2, 4, 6, 8, 10] and x1[:5].tolist() == [4, 6, 8, 10, 12]
    assert x0[10:].tolist() == [4, 6, 8]                    # as the same result in metres
    assert r.mesh.values.tolist() == readers.read(FILE).mesh.values.tolist()
    p = r.provenance
    assert p["array_type"] == 11 and p["sub_array_type"] == 7 and p["n_readings"] == 4
    assert p["block_edges"] == "electrode spacings"
    assert "rms_percent" not in p and p["abs_error_percent"] == 4.1     # called what it is
    assert "its own topography (7 points)" in p["note"]
    from groundwork_geophysics.core.dataset_info import rms_text
    assert rms_text(p) == "Abs. error 4.1 %"


def test_a_general_array_result_in_metres_stays_in_metres(tmp_path):
    r = readers.read(_general(tmp_path, edges="metres"))
    assert "block_edges" not in r.provenance
    assert r.mesh.vertices[:, 0].min() == 2 and r.mesh.vertices[:, 0].max() == 12


def test_blocks_that_do_not_lie_on_the_electrodes_are_refused(tmp_path):
    with pytest.raises(ValueError, match="do not lie on its electrodes"):
        readers.read(_general(tmp_path, edges="off"))
