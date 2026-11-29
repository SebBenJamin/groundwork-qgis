"""Sounding tables with columns the user assigns: one row per layer or one row per sounding."""
import numpy as np
import pytest

from groundwork_geophysics.readers.sounding_base import read_soundings
from groundwork_geophysics.readers.sounding_table import guess_table, table_columns
from sounding_files import layer_table, wide_table

A = ([54.9, 62.7, 55.2, 6.4], [1.0, 1.05, 1.1])
B = ([120.0, 30.0, 300.0], [2.5, 4.0])
TOPS_A = [0.0, 1.0, 2.05, 3.15]
TOPS_B = [0.0, 2.5, 6.5]


def _read(path, **options):
    return read_soundings(path, "sounding_table", **options)


def test_a_layer_table_without_an_id_is_one_sounding_named_after_the_file(tmp_path):
    f = _read(layer_table(tmp_path / "smooth510.csv", [A]), layout="per_layer", id=None,
              value="Res", thickness="Thk")
    assert len(f.soundings) == 1 and not f.skipped and f.method == "" and f.crs == ""
    s = f.soundings[0]
    assert s.name == "smooth510" and s.source == "smooth510.csv"
    assert np.allclose(s.values, A[0]) and np.allclose(s.tops, TOPS_A)
    assert np.isnan(s.bottoms[-1]) and (s.x, s.y, s.elevation) == (None, None, None)


def test_a_layer_table_with_an_id_column_gives_one_sounding_per_id(tmp_path):
    p = layer_table(tmp_path / "t.csv", [A, B], names=["S1", "S2"])
    f = _read(p, layout="per_layer", id="Station", value="Res", thickness="Thk", x="X", y="Y")
    assert [s.name for s in f.soundings] == ["S1", "S2"] and not f.skipped
    s1, s2 = f.soundings
    assert np.allclose(s1.values, A[0]) and np.allclose(s1.tops, TOPS_A)
    assert np.allclose(s2.values, B[0]) and np.allclose(s2.tops, TOPS_B)
    assert (s1.x, s1.y, s2.x, s2.y) == (1000.0, 2000.0, 1010.0, 2000.0)


def test_dep_is_the_bottom_depth_when_there_is_no_thickness(tmp_path):
    p = layer_table(tmp_path / "t.csv", [A], thickness=False)
    f = _read(p, layout="per_layer", value="Res", bottom="Dep")
    assert np.allclose(f.soundings[0].tops, TOPS_A) and np.allclose(f.soundings[0].values, A[0])


def test_layer_tops_can_be_given(tmp_path):
    p = tmp_path / "tops.txt"
    p.write_text("Top Rho\n0 10\n2 20\n5 40\n")
    f = _read(p, layout="per_layer", value="Rho", top="Top")
    assert np.allclose(f.soundings[0].tops, [0, 2, 5]) and np.allclose(f.soundings[0].values,
                                                                        [10, 20, 40])


def test_a_decimal_comma_table(tmp_path):
    p = layer_table(tmp_path / "t.csv", [A, B], names=["S1", "S2"], delimiter=";",
                    decimal_comma=True)
    assert "54,9" in p.read_text()
    f = _read(p, layout="per_layer", id="Station", value="Res", thickness="Thk")
    assert np.allclose(f.soundings[0].values, A[0]) and np.allclose(f.soundings[0].tops, TOPS_A)
    assert np.allclose(f.soundings[1].tops, TOPS_B)


def test_a_chosen_delimiter(tmp_path):
    p = layer_table(tmp_path / "t.txt", [A], delimiter="\t")
    f = _read(p, layout="per_layer", value="Res", thickness="Thk", delimiter="tab")
    assert np.allclose(f.soundings[0].values, A[0])


def test_text_in_a_resistivity_cell_skips_that_sounding(tmp_path):
    p = layer_table(tmp_path / "t.csv", [A, B], names=["S1", "S2"])
    p.write_text(p.read_text().replace(",62.7,", ",n/a,"))
    f = _read(p, layout="per_layer", id="Station", value="Res", thickness="Thk")
    assert [s.name for s in f.soundings] == ["S2"]
    assert f.skipped == [("S1", "a resistivity is missing")]


def test_a_position_that_changes_within_a_sounding_skips_it(tmp_path):
    p = layer_table(tmp_path / "t.csv", [A, B], names=["S1", "S2"])
    lines = p.read_text().splitlines()
    lines[2] = lines[2].replace(",1000,", ",1001,")
    p.write_text("\n".join(lines))
    f = _read(p, layout="per_layer", id="Station", value="Res", thickness="Thk", x="X", y="Y")
    assert [s.name for s in f.soundings] == ["S2"]
    assert f.skipped == [("S1", "the position or elevation differs between its rows")]


def test_a_sounding_table_with_numbered_columns(tmp_path):
    p = wide_table(tmp_path / "w.csv", [A, B], names=["S1", "S2"])
    f = _read(p, layout="per_sounding", name="Name", x="X", y="Y", elevation="Elevation",
              doi="DOI", first_value="Rho_1", first_thickness="Thk_1")
    assert [s.name for s in f.soundings] == ["S1", "S2"] and not f.skipped
    s1, s2 = f.soundings
    assert np.allclose(s1.values, A[0]) and np.allclose(s1.tops, TOPS_A)
    assert np.allclose(s2.values, B[0]) and np.allclose(s2.tops, TOPS_B)   # fewer layers
    assert (s2.x, s2.y, s2.elevation, s2.doi) == (1010.0, 2000.0, 51.0, pytest.approx(11.5))


def test_a_sounding_table_where_most_rows_end_early(tmp_path):
    p = wide_table(tmp_path / "w.csv", [B, B, A], names=["S1", "S2", "S3"])
    p.write_text("Survey 2024\n" + p.read_text())
    f = _read(p, layout="per_sounding", name="Name", first_value="Rho_1",
              first_thickness="Thk_1")
    assert [len(s.values) for s in f.soundings] == [3, 3, 4] and not f.skipped


def test_a_sounding_table_with_numbered_tops(tmp_path):
    p = wide_table(tmp_path / "w.csv", [A, B], names=["S1", "S2"], depths="top")
    f = _read(p, layout="per_sounding", name="Name", first_value="Rho_1", first_top="Top_1")
    assert np.allclose(f.soundings[0].tops, TOPS_A) and np.allclose(f.soundings[1].tops, TOPS_B)


def test_text_in_a_wide_resistivity_cell_skips_that_sounding(tmp_path):
    p = wide_table(tmp_path / "w.csv", [A, B], names=["S1", "S2"])
    p.write_text(p.read_text().replace(",62.7,", ",x,"))
    f = _read(p, layout="per_sounding", name="Name", first_value="Rho_1",
              first_thickness="Thk_1")
    assert [s.name for s in f.soundings] == ["S2"]
    assert f.skipped == [("S1", "a resistivity is missing")]


def test_a_missing_numbered_column_is_refused(tmp_path):
    p = wide_table(tmp_path / "w.csv", [A], names=["S1"])
    p.write_text(p.read_text().replace("Rho_3", "Rho_x"))
    with pytest.raises(ValueError, match=r"^w\.csv: has no resistivity column for layer 3$"):
        _read(p, layout="per_sounding", name="Name", first_value="Rho_1",
              first_thickness="Thk_1")


def test_a_column_that_is_not_there_is_refused(tmp_path):
    p = layer_table(tmp_path / "t.csv", [A])
    with pytest.raises(ValueError, match=r'^t\.csv: has no column "Rho"$'):
        _read(p, layout="per_layer", value="Rho", thickness="Thk")


def test_columns_and_a_proposal_for_a_layer_table(tmp_path):
    p = layer_table(tmp_path / "t.csv", [A, B], names=["S1", "S2"])
    assert table_columns(p) == ["Station", "X", "Y", "#", "Res", "ResSTD", "Thk", "ThkSTD",
                                "Dep", "DepSTD"]
    guess = guess_table(p)
    assert guess == {"layout": "per_layer", "delimiter": None, "id": "Station", "value": "Res",
                     "thickness": "Thk", "top": None, "bottom": None, "x": "X", "y": "Y",
                     "elevation": None}
    f = _read(p, **guess)
    assert [s.name for s in f.soundings] == ["S1", "S2"]


def test_a_proposal_takes_dep_as_bottom_without_thk(tmp_path):
    guess = guess_table(layer_table(tmp_path / "t.csv", [A], thickness=False))
    assert guess["thickness"] is None and guess["bottom"] == "Dep" and guess["id"] is None


def test_a_proposal_for_a_sounding_table(tmp_path):
    p = wide_table(tmp_path / "w.csv", [A, B], names=["S1", "S2"])
    assert guess_table(p) == {"layout": "per_sounding", "delimiter": None, "name": "Name",
                              "x": "X", "y": "Y", "elevation": "Elevation", "doi": "DOI",
                              "first_value": "Rho_1", "first_thickness": "Thk_1",
                              "first_top": None}


def test_an_id_that_comes_back_later_starts_a_new_sounding(tmp_path):
    p = tmp_path / "t.csv"
    rows = [("A", 10, 1), ("A", 20, 2), ("A", 30, 5), ("B", 40, 1), ("B", 50, 2),
            ("A", 60, 1), ("A", 70, 2), ("A", 80, 3)]
    p.write_text("ID,Res,Thk\n" + "".join(f"{i},{r},{t}\n" for i, r, t in rows))
    f = _read(p, layout="per_layer", id="ID", value="Res", thickness="Thk")
    assert [(s.name, len(s.values)) for s in f.soundings] == [("A", 3), ("B", 2), ("A", 3)]
    assert np.allclose(f.soundings[2].values, [60, 70, 80])
    assert np.allclose(f.soundings[2].tops, [0, 1, 3]) and not f.skipped


def test_empty_rows_are_left_out(tmp_path):
    p = layer_table(tmp_path / "t.csv", [A, B], names=["S1", "S2"])
    lines = p.read_text().splitlines()
    lines.insert(3, ",,,,,,,,,")
    p.write_text("\n".join(lines + [",,,,,,,,,", ",,,,,,,,,"]))
    f = _read(p, layout="per_layer", id="Station", value="Res", thickness="Thk")
    assert [s.name for s in f.soundings] == ["S1", "S2"] and not f.skipped
    assert np.allclose(f.soundings[0].tops, TOPS_A) and np.allclose(f.soundings[1].values, B[0])


def test_german_column_names_are_proposed(tmp_path):
    p = tmp_path / "de.csv"
    p.write_bytes("Sondierung;Rechtswert;Hochwert;Höhe [m];Oben [m];Unten [m];Widerstand [Ohmm]\r\n"
                  "S1;3500000,5;5600000,2;210,3;0;2,5;100\r\n"
                  "S1;3500000,5;5600000,2;210,3;2,5;;30\r\n".encode("cp1252"))
    guess = guess_table(p)
    assert guess == {"layout": "per_layer", "delimiter": None, "id": "Sondierung",
                     "value": "Widerstand [Ohmm]", "thickness": None, "top": None,
                     "bottom": "Unten [m]", "x": "Rechtswert", "y": "Hochwert",
                     "elevation": "Höhe [m]"}
    (s,) = _read(p, **guess).soundings
    assert list(s.tops) == [0.0, 2.5] and list(s.values) == [100.0, 30.0] and s.x == 3500000.5
    p2 = tmp_path / "de2.csv"
    p2.write_text("Punkt;Ostwert;Nordwert;Tiefe von;Tiefe bis;Mächtigkeit;spez. Widerstand\n"
                  "1;1;2;0;1;1;10\n1;1;2;1;;;20\n", encoding="utf-8")
    guess = guess_table(p2)
    assert (guess["id"], guess["x"], guess["y"], guess["thickness"], guess["value"]) == (
        "Punkt", "Ostwert", "Nordwert", "Mächtigkeit", "spez. Widerstand")


def test_only_a_text_table_with_rows_of_numbers_is_offered(tmp_path):
    from groundwork_geophysics.readers.sounding_table import NOT_TABLE, NOT_TEXT, table_problem
    zipped = tmp_path / "p.qgz"
    zipped.write_bytes(b"PK\x03\x04\x14\x00\x00\x00\x08\x00" + bytes(range(256)))
    readme = tmp_path / "Readme.txt"
    readme.write_text("The files hold the smooth models of each sounding.\n"
                      "Columns are explained in the dictionary.\n", encoding="utf-8")
    ert = tmp_path / "line.dat"
    ert.write_text("Line 1\n1.0\n1\n3\n0\n0\n1.5 1.0 1 100.2\n2.5 1.0 1 98.1\n3.5 1.0 1 97\n",
                   encoding="utf-8")
    assert table_problem(zipped) == NOT_TEXT
    assert table_problem(readme) == NOT_TABLE and table_problem(ert) == NOT_TABLE
    assert table_problem(layer_table(tmp_path / "t.csv", [A, B], names=["S1", "S2"])) is None


def test_a_table_of_one_sounding_with_one_row_is_a_table(tmp_path):
    # a header line and one row of numbers: one sounding; decoded and its header found as
    # the reader does (a Latin-1 header after a title line)
    from groundwork_geophysics.readers.sounding_table import NOT_TABLE, table_problem
    one = tmp_path / "one.csv"
    one.write_bytes("Survey Süd\nPunkt;Mächtigkeit;Widerstand\nV1;2,5;40\n".encode("latin-1"))
    assert table_problem(one) is None
    names = tmp_path / "names.csv"
    names.write_text("Punkt;Mächtigkeit;Widerstand\n", encoding="utf-8")
    assert table_problem(names) == NOT_TABLE                 # no row of numbers
