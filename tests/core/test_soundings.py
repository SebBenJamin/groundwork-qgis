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


# -- the soundings themselves as the points of an interpolated fill --------------------------
def _dipping(n=9, spacing=20.0, slope=0.5):
    """``n`` soundings every ``spacing`` m on ground rising by ``slope``: 10 ohm.m over
    1000 ohm.m, the boundary 4 m deep at the first and 1 m deeper at each next one."""
    return [FillColumn(i * spacing, 0.0, 100.0 + slope * i * spacing,
                       np.array([0.0, 4.0 + i]), np.array([10.0, 1000.0]), 30.0, None)
            for i in range(n)]


def test_fill_carries_its_soundings_as_samples_down_each_column():
    m = fill_mesh(_dipping(), None)
    sm = m.samples
    assert sorted(set(sm.s)) == [i * 20.0 for i in range(9)]          # at the soundings only
    first = sm.s == 0.0
    assert (sm.depth[first] > 0).all() and sm.depth[first].max() < 30.0
    assert set(sm.values[first & (sm.depth < 4.0)]) == {10.0}         # each layer's own value
    assert set(sm.values[first & (sm.depth > 4.0)]) == {1000.0}
    assert first.sum() <= 48                                          # a thick layer is capped
    # the usual spacing over the usual step down a column: z is stretched by about this
    steps = np.diff(sm.depth[first])
    assert sm.aspect == pytest.approx(20.0 / np.median(steps), rel=0.5)


def test_samples_drop_doubles_as_the_fill_does_and_follow_a_mirrored_line():
    a = FillColumn(0.0, 0.0, 0.0, np.array([0.0, 2]), np.array([10.0, 50]), 6.0, None)
    b = FillColumn(10.0, 0.0, 0.0, np.array([0.0, 2]), np.array([10.0, 50]), 6.0, None)
    far = FillColumn(10.004, 5.0, 0.0, np.array([0.0]), np.array([999.0]), 6.0, None)
    m = fill_mesh([a, far, b], None)
    assert 999.0 not in m.samples.values
    mirrored = m.with_x(lambda x: 10.0 - x)
    assert sorted(set(mirrored.samples.s)) == [0.0, 10.0]
    assert mirrored.samples.depth is m.samples.depth or \
        np.array_equal(mirrored.samples.depth, m.samples.depth)


@pytest.mark.parametrize("method", ["nearest", "idw", "spline", "kriging"])
def test_an_interpolated_fill_is_fed_from_the_soundings_along_depth(method):
    """Half-way between two soundings the boundary lies half-way between their two depths
    below the (sloping) ground: the methods work on the soundings, in depth below ground,
    and not on the centres of the fill's blocks at their elevations."""
    from groundwork_geophysics.core.gridding import grid_model
    from groundwork_geophysics.core.interpolators import Interpolation
    cols = _dipping()
    m = fill_mesh(cols, None)
    g = grid_model(m, None, (321, 401), log=True, interp=Interpolation(method))
    assert g.note == ""

    def at(s, depth):
        ground = 100.0 + 0.5 * s
        i, j = int(np.argmin(np.abs(g.s - s))), int(np.argmin(np.abs(g.z - (ground - depth))))
        return g.values[j, i]

    # at a sounding the field shows the sounding (boundary 8 m deep at s = 80)
    assert at(80.0, 5.0) < 30.0 and at(80.0, 11.0) > 300.0
    if method != "nearest":
        # between s = 80 and 100 the boundary is about 8.5 m deep: clearly conductive 2 m
        # above it and resistive 2 m below, although the ground rose by 5 m meanwhile
        assert at(90.0, 6.5) < 60.0 and at(90.0, 10.5) > 150.0
    # nothing is drawn outside the fill
    assert np.isnan(g.values[0, 0]) or g.z[0] >= m.bounds()[2] - 1e-9
    assert np.isfinite(g.values).sum() > 1000


def test_an_interpolated_fill_never_bridges_a_gap():
    from groundwork_geophysics.core.gridding import grid_model
    from groundwork_geophysics.core.interpolators import Interpolation
    cols = _dipping(4) + [FillColumn(400.0, 0.0, 100.0, np.array([0.0, 4.0]),
                                     np.array([10.0, 1000.0]), 30.0, None)]
    m = fill_mesh(cols, None)
    g = grid_model(m, None, (401, 201), log=True, interp=Interpolation("idw"))
    gap = (g.s > 80.0) & (g.s < 380.0)
    assert not np.isfinite(g.values[:, gap]).any()


def test_an_interpolated_fills_fade_runs_from_sounding_to_sounding():
    """Two soundings with their DOI at 10 m and 20 m: under a method other than linear the
    coverage half-way between them changes near 15 m, between the two depths."""
    from groundwork_geophysics.core.gridding import grid_coverage
    from groundwork_geophysics.core.interpolators import Interpolation
    tops, values = np.arange(0.0, 30.0, 2.0), np.full(15, 50.0)
    cols = [FillColumn(s, 0.0, 100.0, tops, values, 32.0, doi)
            for s, doi in ((0.0, 10.0), (40.0, 20.0), (80.0, 20.0))]
    m = fill_mesh(cols, None)
    assert set(m.samples.cover) == {0.0, 1.0}
    blocks = grid_coverage(m, None, (161, 129))
    soft = grid_coverage(m, None, (161, 129), Interpolation("kriging"))

    def at(g, s, depth):
        return g.values[int(np.argmin(np.abs(g.z - (100.0 - depth)))),
                        int(np.argmin(np.abs(g.s - s)))]

    assert at(blocks, 6.0, 14.0) < 0.2 and at(blocks, 34.0, 14.0) > 0.8     # each its own
    assert at(soft, 20.0, 11.0) > 0.5 > at(soft, 20.0, 19.0)                 # between the two
    assert 0.0 <= np.nanmin(soft.values) and np.nanmax(soft.values) <= 1.0
    assert np.array_equal(np.isfinite(soft.values), np.isfinite(blocks.values))
    # soundings without any DOI: nothing to interpolate, the blocks' (absent) coverage stands
    assert fill_mesh([FillColumn(s, 0.0, 100.0, tops, values, 32.0, None)
                      for s in (0.0, 40.0)], None).samples.cover is None
