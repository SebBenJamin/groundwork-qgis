"""TEM/VES sounding records and the geometry of their columns and fill (no QGIS/Qt)."""
import numpy as np
import pytest

from groundwork_geophysics.core.soundings import (
    FillColumn, METHODS, Sounding, auto_gap, draw_bottom, fill_mesh, from_thicknesses, layer_at,
    match_names, method_label, plain_name, problem, step_curve, unique_ids)


def S(name="A", tops=(0, 2, 5), values=(100, 20, 300), **kw):
    return Sounding(name, np.array(tops, float), np.array(values, float), **kw)


def test_bottoms_and_from_thicknesses():
    s = from_thicknesses("A", [100, 20, 300], [2, 3])
    assert list(s.tops) == [0, 2, 5] and np.isnan(s.bottoms[-1]) and list(s.bottoms[:2]) == [2, 5]


@pytest.mark.parametrize("kw, reason", [
    (dict(tops=(), values=()), "no layers"),
    (dict(values=(100, np.nan, 300)), "a resistivity is missing"),
    (dict(values=(100, 0, 300)), "a resistivity is zero or negative"),
    (dict(tops=(0, 5, 2)), "the layer depths do not increase")])
def test_problem_names_what_is_wrong(kw, reason):
    assert problem(S(**kw)) == reason and problem(S()) is None


def test_draw_bottom():
    t = np.array([0.0, 2, 5])
    assert draw_bottom(t, 40.0) == 40.0 and draw_bottom(t, 3.0) == 6.25      # DOI inside: Auto
    assert draw_bottom(t, None) == 6.25 and draw_bottom(np.array([0.0]), None) == 10.0
    assert draw_bottom(t, 40.0, "depth", 12.0) == 12.0 and draw_bottom(t, 40.0, "depth", 4.0) == 40.0
    assert draw_bottom(t, 40.0, "auto") == 6.25


def test_step_curve_and_layer_at():
    d, v = step_curve(np.array([0.0, 2, 5]), np.array([100.0, 20, 300]), 8.0)
    assert list(d) == [0, 2, 2, 5, 5, 8] and list(v) == [100, 100, 20, 20, 300, 300]
    assert layer_at(np.array([0.0, 2, 5]), 8.0, 2.0) == 1 and layer_at(np.array([0.0, 2, 5]), 8.0, 9) is None


def test_names_match_loosely_but_never_ambiguously():
    assert match_names(["L2-40-3", "ves 7", "X"], ["l2 40 3", "VES-7", "VES_7"]) == [0, None, None]
    assert unique_ids(["A", "A", "", "A"]) == ["A", "A (2)", "Sounding 1", "A (3)"]


def test_a_sounding_named_after_its_file_fits_the_point_it_starts_with():
    from groundwork_geophysics.core.soundings import fitting_names
    points = ["L2-40-1", "L2-40-2b", "L4-40-1", "L4-40-1-x1850", "SEV1", "L5 100 1", "L5-100-1"]
    names = ["L2-40-1_Project56", "L2-40-2b_Project58", "L4-40-1-x1850_Project30",
             "L4-40-1_Project55", "SEV10", "L5-100-1_Project50", "L2-40-3_Project59"]
    assert match_names(names, points) == [0, 1, 3, 2, None, None, None]
    # the longest start wins; "SEV1" is not the start of "SEV10"; two points fit: unmatched
    assert fitting_names(names, points)[5] == [5, 6]
    assert match_names(["sev1"], ["SEV1", "SEV1-old"]) == [0]    # the same name before a start


def test_names_from_stems_drop_the_ending_all_files_share():
    from groundwork_geophysics.core.soundings import names_from_stems
    stems = ["L2-40-1_Project56_SMOOTH_inv", "L2-40-2b_Project58_SMOOTH_inv",
             "L5-100-1_Project50_SMOOTH_inv"]
    assert names_from_stems(stems) == ["L2-40-1_Project56", "L2-40-2b_Project58",
                                       "L5-100-1_Project50"]
    assert names_from_stems(["SEV1_x", "SEV11_x"]) == ["SEV1", "SEV11"]   # cut at a separator
    assert names_from_stems(["a1", "b1"]) == ["a1", "b1"]                 # no separator: kept
    assert names_from_stems(["_inv", "x_inv"]) == ["_inv", "x_inv"]       # never an empty name
    assert names_from_stems(["L2-40-1_inv"]) == ["L2-40-1_inv"]          # a single file
    assert names_from_stems(["A_inv", "A_inv"]) == ["A_inv", "A_inv"]    # one stem twice


def test_fill_joins_neighbours_and_respects_the_gap():
    c = [FillColumn(s, 0.0, 100.0 + s / 10, np.array([0.0, 2]), np.array([10.0, 50]), 6.0, None)
         for s in (0.0, 10.0, 20.0, 100.0)]
    m = fill_mesh(c, None)                       # auto gap = 30: the last column stands alone
    assert m.coverage is None and len(m.values) == 4 * 2 * 2 * 3      # bands, core, band
    xs = m.vertices[:, 0]
    assert xs.min() == pytest.approx(-5.0) and xs.max() == pytest.approx(105.0)
    assert not ((xs > 25.0 + 1e-9) & (xs < 95.0 - 1e-9)).any()          # nothing drawn in the gap
    assert m.value_at(4.9, 100.0 - 1.0) == 10.0 and m.value_at(5.1, 100.5 + 0.5 - 3.0) == 50.0
    assert fill_mesh(c, 200.0).value_at(60.0, 105.0) == 10.0            # a typed limit joins them
    assert fill_mesh(c[:1], None) is None


def test_fill_carries_the_doi_as_coverage_and_drops_doubles():
    a = FillColumn(0.0, 0.0, 0.0, np.array([0.0, 2]), np.array([10.0, 50]), 6.0, 3.0)
    b = FillColumn(10.0, 0.0, 0.0, np.array([0.0, 2]), np.array([10.0, 50]), 6.0, None)
    far = FillColumn(10.004, 5.0, 0.0, np.array([0.0]), np.array([999.0]), 6.0, None)
    m = fill_mesh([a, far, b], None)
    assert 999.0 not in m.values and m.coverage_cut == 0.5
    assert sorted(set(m.coverage)) == [0.0, 1.0]


def test_a_smooth_field_of_the_fill_keeps_each_layers_own_value():
    """Linear gridding averages cell values onto the corners: the band rows keep the blend
    at the layer boundaries, so a layer's core shows its own value (300 between 30 and 50)."""
    from groundwork_geophysics.core.gridding import grid_model
    tops, values = np.array([0.0, 2.0, 6.0]), np.array([30.0, 300.0, 50.0])
    c = [FillColumn(s, 0.0, 100.0, tops, values, 12.0, None) for s in (0.0, 10.0, 20.0)]
    m = fill_mesh(c, None)
    g = grid_model(m, None, (201, 241), log=True)
    for s in (10.0, 15.0):                       # at a sounding, half-way to its neighbour
        i = int(np.argmin(np.abs(g.s - s)))
        for depth, value in ((1.0, 30.0), (4.0, 300.0), (9.0, 50.0)):
            j = int(np.argmin(np.abs(g.z - (100.0 - depth))))
            assert g.values[j, i] == pytest.approx(value, rel=1e-6)
    assert m.value_at(15.0, 100.0 - 1.95) == 30.0 and m.value_at(15.0, 100.0 - 2.05) == 300.0
