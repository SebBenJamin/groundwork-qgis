"""Aarhus Workbench / SPIA sounding models (XYZ with a header block, and the CSV twin)."""
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from groundwork_geophysics.readers.sounding_base import (
    SoundingFile, checked, detect_soundings, read_soundings, sounding_reader)
from groundwork_geophysics.core.soundings import Sounding
from sounding_files import model, workbench_csv, workbench_xyz


def test_workbench_file_gives_every_sounding_with_its_layers(tmp_path):
    f = read_soundings(workbench_xyz(tmp_path / "a.xyz", n_soundings=3, n_layers=4))
    assert f.method == "tem" and f.crs == "EPSG:32632" and len(f.soundings) == 3 and not f.skipped
    s = f.soundings[0]
    assert len(s.values) == 4 and s.tops[0] == 0 and np.all(np.diff(s.tops) > 0)
    assert s.doi is not None and s.doi_conservative is not None and s.doi != s.doi_conservative
    assert s.x is not None and s.elevation is not None and s.line == "100" and s.residual is not None


def test_values_depths_and_names_are_those_of_the_file(tmp_path):
    f = read_soundings(workbench_xyz(tmp_path / "a.xyz", n_soundings=3, n_layers=4))
    tops, rho = model(2, 4)
    s = f.soundings[2]
    assert np.allclose(s.tops, tops) and np.allclose(s.values, rho)
    assert (s.x, s.y, s.elevation) == (500020.0, 6200010.0, pytest.approx(70.2))
    assert s.doi == pytest.approx(tops[-1] + 5) and s.doi_conservative == pytest.approx(
        0.8 * (tops[-1] + 5))
    assert s.name == "100/3" and s.crs == "EPSG:32632" and f.notes == []


def test_spia_dialect_and_model_names(tmp_path):
    f = read_soundings(workbench_xyz(tmp_path / "s.xyz", n_soundings=1, header="spia",
                                     names=["L2-40-3"], epsg=32611))
    assert f.crs == "EPSG:32611" and f.method == "tem" and f.soundings[0].name == "L2-40-3"


def test_a_spia_name_with_blanks_is_read_whole(tmp_path):
    f = read_soundings(workbench_xyz(tmp_path / "s.xyz", n_soundings=2, header="spia",
                                     names=["Station1_Smooth inv.  #5 *", "Station2"]))
    assert [s.name for s in f.soundings] == ["Station1_Smooth inv.  #5 *", "Station2"]
    assert np.allclose(f.soundings[0].values, model(0, 4)[1]) and f.soundings[0].line == "2"


def test_a_spia_row_missing_a_value_is_skipped_not_shifted(tmp_path):
    p = workbench_xyz(tmp_path / "s.xyz", n_soundings=2, header="spia",
                      names=["Station1_Smooth inv.  #5 *", "Station2"])
    lines = p.read_text().splitlines()
    lines[-2] = lines[-2].replace("  9999  ", "  ", 1)          # the ALT value left out
    p.write_text("\n".join(lines))
    f = read_soundings(p)
    assert [s.name for s in f.soundings] == ["Station2"]
    assert f.skipped == [("Station1_Smooth", "the row's values do not fit its columns")]


def test_a_csv_column_line_marked_with_a_slash(tmp_path):
    p = workbench_csv(tmp_path / "c.csv")
    p.write_text("/" + p.read_text())
    assert detect_soundings(p) == ["workbench_xyz"]
    f = read_soundings(p)
    assert len(f.soundings) == 3 and f.crs == "" and f.method == ""


def test_csv_twin_and_zero_based_columns(tmp_path):
    f = read_soundings(workbench_csv(tmp_path / "c.csv", n_layers=5, numbering=0))
    assert f.crs == "" and f.method == "" and len(f.soundings[0].values) == 5
    assert np.allclose(f.soundings[1].values, model(1, 5)[1])
    assert np.allclose(f.soundings[1].tops, model(1, 5)[0])


def test_bracket_columns_and_tops_from_thicknesses_or_bottoms(tmp_path):
    for depths in (("thk",), ("bot",)):
        p = workbench_csv(tmp_path / f"{depths[0]}.csv", rho_name="RHO[{}]", depths=depths)
        s = read_soundings(p).soundings[0]
        assert np.allclose(s.tops, model(0, 4)[0]) and np.allclose(s.values, model(0, 4)[1])


def test_a_one_layer_model_needs_no_depths(tmp_path):
    f = read_soundings(workbench_xyz(tmp_path / "one.xyz", n_layers=1, depths=()))
    assert [len(s.values) for s in f.soundings] == [1, 1, 1] and f.soundings[0].tops[0] == 0


def test_a_dummy_in_a_row_skips_that_sounding_only(tmp_path):
    f = read_soundings(workbench_xyz(tmp_path / "d.xyz", n_soundings=3, dummy_rows=(1,)))
    assert len(f.soundings) == 2 and f.skipped[0][1] == "a resistivity is missing"
    assert f.skipped == [("100/2", "a resistivity is missing")]


def test_a_cut_short_last_row_is_skipped(tmp_path):
    p = workbench_xyz(tmp_path / "t.xyz", n_soundings=3)
    lines = p.read_text().splitlines()
    p.write_text("\n".join(lines[:-1] + [lines[-1][: len(lines[-1]) // 2]]))
    f = read_soundings(p)
    assert len(f.soundings) == 2 and f.skipped == [("100/3", "the row is cut short")]


def test_refusals_name_the_file(tmp_path):
    no_rho = workbench_xyz(tmp_path / "bad.xyz", quantity="none")
    with pytest.raises(ValueError, match=r"^bad\.xyz: has no layer resistivities$"):
        read_soundings(no_rho)
    count = workbench_xyz(tmp_path / "bad.xyz", n_layers=4, header_layers=5)
    with pytest.raises(ValueError, match=r"^bad\.xyz: says 5 layers but has 4 resistivity columns$"):
        read_soundings(count)
    no_depths = workbench_xyz(tmp_path / "bad.xyz", depths=())
    with pytest.raises(ValueError, match=r"^bad\.xyz: has no layer depths or thicknesses$"):
        read_soundings(no_depths)
    all_dummy = workbench_xyz(tmp_path / "bad.xyz", n_soundings=2, dummy_rows=(0, 1))
    with pytest.raises(ValueError,
                       match=r"^bad\.xyz: no usable sounding \(a resistivity is missing\)$"):
        read_soundings(all_dummy)
    empty = tmp_path / "bad.xyz"
    empty.write_text("")
    with pytest.raises(ValueError, match=r"^bad\.xyz: "):
        read_soundings(empty, reader="workbench_xyz")
    with pytest.raises(ValueError, match=r"^bad\.xyz: "):
        read_soundings(empty)


def test_decimal_commas_are_refused_not_misread(tmp_path):
    p = workbench_csv(tmp_path / "bad.csv", n_soundings=2)
    lines = p.read_text().splitlines()
    p.write_text("\n".join([lines[0]] + [ln.replace(".", ",")
                                         for ln in lines[1:]]))
    with pytest.raises(ValueError, match=r"^bad\.csv: no usable sounding \("):
        read_soundings(p, reader="workbench_xyz")


def test_only_conductivity_is_converted_and_said(tmp_path):
    f = read_soundings(workbench_xyz(tmp_path / "sig.xyz", quantity="sigma"))
    assert np.allclose(f.soundings[0].values, model(0, 4)[1], rtol=1e-4)
    assert f.notes == ["Conductivity (mS/m) was converted to resistivity."]
    both = read_soundings(workbench_xyz(tmp_path / "both.xyz"))
    assert both.notes == [] and np.allclose(both.soundings[0].values, model(0, 4)[1])


def test_sniff_takes_both_dialects_and_leaves_other_text_alone(tmp_path):
    for p in (workbench_xyz(tmp_path / "w.xyz"), workbench_xyz(tmp_path / "s.xyz", header="spia"),
              workbench_csv(tmp_path / "c.csv")):
        assert detect_soundings(p) == ["workbench_xyz"]
    other = tmp_path / "o.txt"
    other.write_text("/ a comment\nx z rho\n1 2 3\n")
    plain = tmp_path / "p.csv"
    plain.write_text("NAME,RHO_1,X\nA,10,1\n")          # one resistivity, no depths
    binary = tmp_path / "b.xyz"
    binary.write_bytes(bytes(range(256)) * 20)
    for p in (other, plain, binary, tmp_path / "missing.xyz"):
        assert detect_soundings(p) == []
    with pytest.raises(ValueError, match=r"^o\.txt: "):
        read_soundings(other)


def test_registry_and_checked(tmp_path):
    r = sounding_reader("workbench_xyz")
    assert r.label == "Aarhus Workbench / SPIA model"
    with pytest.raises(ValueError):
        sounding_reader("nope")
    good = Sounding("a", [0, 1], [10, 20])
    bad = Sounding("b", [0, 1], [10, -1])
    f = checked(SoundingFile([good, bad], method="tem"), tmp_path / "x.xyz")
    assert f.soundings == [good] and f.skipped == [("b", "a resistivity is zero or negative")]
    with pytest.raises(ValueError, match=r"^x\.xyz: no usable sounding \(a resistivity is "
                                         r"zero or negative\)$"):
        checked(SoundingFile([bad]), tmp_path / "x.xyz")


def test_the_reader_module_can_be_imported_first():
    code = ("import groundwork_geophysics.readers.sounding_xyz as x; "
            "from groundwork_geophysics.readers.sounding_base import detect_soundings, "
            "sounding_reader; assert sounding_reader('workbench_xyz').name == x."
            "WorkbenchXyzReader.name")
    root = Path(__file__).resolve().parents[2]
    run = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_a_two_word_name_with_a_value_left_out_is_skipped_not_shifted(tmp_path):
    p = workbench_xyz(tmp_path / "s.xyz", n_soundings=2, header="spia",
                      names=["Station1 inv.", "Station2"])
    lines = p.read_text().splitlines()
    lines[-2] = lines[-2].replace("  9999  ", "  ", 1)          # the ALT value left out
    p.write_text("\n".join(lines))
    f = read_soundings(p)
    assert [s.name for s in f.soundings] == ["Station2"]
    assert f.skipped == [("Station1", "the row's values do not fit its columns")]


def test_decimal_commas_in_a_blank_separated_file_do_not_fit(tmp_path):
    p = workbench_xyz(tmp_path / "bad.xyz", n_soundings=2)
    lines = p.read_text().splitlines()
    p.write_text("\n".join(ln if ln.startswith("/") else ln.replace(".", ",") for ln in lines))
    with pytest.raises(ValueError, match=r"^bad\.xyz: no usable sounding \(the row's values do "
                                         r"not fit its columns\)$"):
        read_soundings(p)


def test_a_gap_in_the_resistivity_columns_is_refused(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("NAME,RHO_1,RHO_2,RHO_4,THK_1,THK_2\nA,10,20,30,1,2\n")
    with pytest.raises(ValueError, match=r"^bad\.csv: has no resistivity column for layer 3$"):
        read_soundings(p)


def test_a_name_with_blanks_before_a_text_line_column(tmp_path):
    p = tmp_path / "n.xyz"
    p.write_text("/NUMLAYER\n/2\n/ MODEL_NAME LINE_NO UTMX UTMY RHO_1 RHO_2 THK_1\n"
                 "Station 1 L2 10 20 5 6 1.5\n")
    s = read_soundings(p).soundings[0]
    assert (s.name, s.line, s.x, s.y) == ("Station 1", "L2", 10.0, 20.0)
    assert list(s.values) == [5.0, 6.0] and list(s.tops) == [0.0, 1.5]


def test_a_conductivity_only_csv_twin_is_recognised(tmp_path):
    path = workbench_csv(tmp_path / "s.csv", quantity="sigma")
    assert detect_soundings(path) == ["workbench_xyz"]
    f = read_soundings(path)
    assert f.notes == ["Conductivity (mS/m) was converted to resistivity."]
    assert np.allclose(f.soundings[0].values, model(0, 4)[1], rtol=1e-4)


@pytest.mark.parametrize("dummy", ["", "/DUMMY\n/9999\n"])
def test_a_record_or_line_number_of_9999_is_kept(tmp_path, dummy):
    # 9999 is the reader's dummy value for measured values, never for an identifier: a
    # record or line numbered 9999 keeps its number (the name is not the row number)
    p = tmp_path / "model.inv"
    p.write_text(f"/NUMBER OF LAYERS\n/2\n{dummy}"
                 "/RECORD  LINE_NO  UTMX  UTMY  RHO_I_1  RHO_I_2  DEP_TOP_1  DEP_TOP_2\n"
                 "  5  9999  100.0  200.0  10.0  20.0  0.0  5.0\n"
                 "  9999  7  110.0  200.0  10.0  30.0  0.0  5.0\n", encoding="utf-8")
    f = read_soundings(p)
    assert [s.name for s in f.soundings] == ["9999/5", "7/9999"]
    assert [s.line for s in f.soundings] == ["9999", "7"]


def test_the_file_dialog_offers_inv_files():
    from groundwork_geophysics.ui.soundings_tab import FILE_FILTER
    assert "*.inv" in FILE_FILTER.split(";;")[0]
