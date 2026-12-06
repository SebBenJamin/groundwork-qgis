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
