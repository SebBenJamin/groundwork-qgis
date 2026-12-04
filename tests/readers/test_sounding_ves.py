"""IPI2Win ``.res`` results and IX1D ``.MDL`` model exports: one sounding per file."""
import numpy as np
import pytest

from groundwork_geophysics.readers.sounding_base import (
    detect_soundings, read_soundings, sounding_reader)
from sounding_files import ipi2win_res, ix1d_mdl, layer_table

VALUES = [654.0, 331.0, 48.9, 12.1]
THICKNESSES = [1.02, 1.72, 50.0]
TOPS = [0.0, 1.02, 2.74, 52.74]


def test_an_ipi2win_result_gives_its_one_sounding(tmp_path):
    f = read_soundings(ipi2win_res(tmp_path / "SEV1.res", "POZO1", VALUES, THICKNESSES))
    assert f.method == "ves" and f.crs == "" and not f.skipped and len(f.soundings) == 1
    s = f.soundings[0]
    assert s.name == "POZO1" and s.source == "SEV1.res"
    assert np.allclose(s.values, VALUES) and np.allclose(s.tops, TOPS)
    assert np.isnan(s.bottoms[-1]) and np.allclose(s.bottoms[:-1], TOPS[1:])
    assert s.residual == pytest.approx(7.09)
    assert (s.x, s.y, s.elevation, s.doi) == (None, None, None, None)


def test_an_ipi2win_result_with_too_few_thicknesses_is_refused(tmp_path):
    p = ipi2win_res(tmp_path / "bad.res", "P", [100.0, 50.0, 20.0, 10.0, 5.0], [1.0, 2.0])
    with pytest.raises(ValueError, match=r"^bad\.res: not an IPI2Win result this reader knows$"):
        read_soundings(p, "ipi2win_res")


def test_an_ix1d_model_gives_its_sounding_and_position(tmp_path):
    p = ix1d_mdl(tmp_path / "VES3.MDL", "VES 3 north", VALUES, THICKNESSES,
                 northing=5650100.0, easting=640200.0, elevation=251.5)
    f = read_soundings(p)
    assert f.method == "" and f.crs == "" and not f.skipped and f.notes == []
    s = f.soundings[0]
    assert s.name == "VES 3 north" and s.source == "VES3.MDL"
    assert (s.x, s.y, s.elevation) == (640200.0, 5650100.0, 251.5)
    assert np.allclose(s.values, VALUES) and np.allclose(s.tops, TOPS)
    assert np.isnan(s.bottoms[-1])


def test_an_ix1d_conductivity_model_is_turned_into_resistivity(tmp_path):
    p = ix1d_mdl(tmp_path / "em.mdl", "EM1", [10.0, 50.0], [4.0], column="Conductivity")
    f = read_soundings(p)
    assert np.allclose(f.soundings[0].values, [100.0, 20.0])
    assert f.notes == ["Conductivity (mS/m) was converted to resistivity."]


def test_an_ix1d_model_whose_depths_do_not_add_up_is_refused(tmp_path):
    p = ix1d_mdl(tmp_path / "m.mdl", "M", VALUES, THICKNESSES)
    lines = p.read_text().splitlines()
    lines[3] = lines[3].replace("  2.74  ", "  9.5  ")
    p.write_text("\n".join(lines))
    with pytest.raises(ValueError, match=r"^m\.mdl: not an IX1D model this reader knows$"):
        read_soundings(p, "ix1d_mdl")


def test_each_file_is_detected_by_its_own_reader_only(tmp_path):
    assert detect_soundings(ipi2win_res(tmp_path / "a.res", "P", VALUES, THICKNESSES)) == [
        "ipi2win_res"]
    assert detect_soundings(ix1d_mdl(tmp_path / "a.mdl", "M", VALUES, THICKNESSES)) == [
        "ix1d_mdl"]
    table = layer_table(tmp_path / "t.csv", [(VALUES, THICKNESSES)])
    assert detect_soundings(table) == []
    r2 = tmp_path / "f001_res.dat"
    r2.write_text("".join(f"{x}\t{-z}\t{rho}\t{np.log10(rho):.5f}\n"
                          for x, z, rho in [(0.5, 0.25, 100.0), (1.5, 0.25, 120.0),
                                            (0.5, 0.75, 80.0), (1.5, 0.75, 60.0)]))
    assert detect_soundings(r2) == []


def test_the_table_reader_is_never_detected(tmp_path):
    table = layer_table(tmp_path / "t.csv", [(VALUES, THICKNESSES)])
    assert sounding_reader("sounding_table").sniff(table) is False


def test_an_ipi2win_result_without_a_point_name_is_named_after_the_file(tmp_path):
    f = read_soundings(ipi2win_res(tmp_path / "SEV7.res", "", VALUES, THICKNESSES))
    assert f.soundings[0].name == "SEV7" and np.allclose(f.soundings[0].values, VALUES)


def test_an_ix1d_model_at_0_0_keeps_its_elevation(tmp_path):
    p = ix1d_mdl(tmp_path / "m.mdl", "M", VALUES, THICKNESSES, northing=0.0, easting=0.0,
                 elevation=251.5)
    s = read_soundings(p).soundings[0]
    assert (s.x, s.y, s.elevation) == (None, None, 251.5)
