"""Time slices: one number per trace, levelled between lines and put on a grid."""
import numpy as np
import pytest

from groundwork_geophysics.core import time_slice as ts
from groundwork_geophysics.core.chainage import Chainage


def test_window_values_take_the_mean_absolute_amplitude_after_time_zero():
    a = np.array([[0, 1, -2, 3, -4, 5], [9, 9, 2, 2, 2, 2]], dtype=np.int16)
    # samples 1 ns apart, time zero at sample 1: the window 1-3 ns is samples 2 and 3
    got = ts.window_values(a, 0.0, 1e-9, 1e-9, 1e-9, 3e-9)
    assert got.tolist() == [2.5, 2.0]


def test_window_values_leave_nan_out_and_give_nan_outside_the_trace():
    a = np.array([[1.0, np.nan, 3.0, 5.0]], dtype=np.float32)
    assert ts.window_values(a, 0.0, 1.0, 0.0, 1.0, 4.0).tolist() == [4.0]
    assert np.isnan(ts.window_values(a, 0.0, 1.0, 0.0, 10.0, 12.0)[0])
    assert np.isnan(ts.window_values(a, 0.0, 1.0, 0.0, 1.0, 2.0)[0])


def test_levelled_brings_each_line_to_the_common_median_and_keeps_its_pattern():
    rng = np.random.default_rng(1)
    base = rng.uniform(1.0, 2.0, 200)
    keys = np.repeat([0, 1], 100)
    values = base * np.where(keys == 0, 1.0, 3.0)        # the second line three times as strong
    out = ts.levelled(values, keys)
    assert np.median(out[keys == 0]) == pytest.approx(np.median(out[keys == 1]))
    assert np.corrcoef(out[keys == 1], base[keys == 1])[0, 1] == pytest.approx(1.0)


def test_levelled_leaves_a_line_with_too_few_values_and_nan_as_they_are():
    values = np.array([1.0] * 20 + [50.0, np.nan])
    keys = np.array([0] * 20 + [1, 1])
    out = ts.levelled(values, keys)
    assert out[20] == 50.0 and np.isnan(out[21])


def _levelled_one_by_one(values, keys):
    """The levelling as it was written first: group after group (the reference)."""
    values = np.asarray(values, dtype=np.float64)
    out = values.copy()
    ok = np.isfinite(values)
    if not ok.any():
        return out
    target = float(np.median(values[ok]))
    _, inverse = np.unique(np.asarray(keys), return_inverse=True)
    for k in range(int(inverse.max()) + 1):
        own = (inverse == k) & ok
        if own.sum() < 8:
            continue
        median = float(np.median(values[own]))
        if median > 0:
            out[inverse == k] = values[inverse == k] * (target / median)
    return out


def test_levelled_gives_bit_for_bit_what_the_group_by_group_levelling_gave():
    rng = np.random.default_rng(11)
    for _ in range(60):
        n = int(rng.integers(1, 3000))
        keys = rng.integers(0, int(rng.integers(1, 40)), n) * 7 - 3
        values = rng.lognormal(0.0, 1.0, n) * rng.choice([1.0, 1e-6, 1e6])
        values[rng.random(n) < rng.choice([0.0, 0.1, 0.9])] = np.nan
        values[rng.random(n) < 0.05] = rng.choice([0.0, -1.0])
        got, want = ts.levelled(values, keys), _levelled_one_by_one(values, keys)
        assert np.array_equal(got, want, equal_nan=True)


def test_window_values_of_a_part_of_the_record_are_those_of_the_whole():
    rng = np.random.default_rng(4)
    a = rng.normal(size=(5, 300)).astype(np.float32)
    for _ in range(200):
        t0, t_from = rng.uniform(-5, 40), rng.uniform(-20, 300)
        t_to = t_from + rng.uniform(0.1, 60)
        lo, hi = ts.window_samples(300, 2.0, 1.0, t0, t_from, t_to)
        want = ts.window_values(a, 2.0, 1.0, t0, t_from, t_to)
        if hi <= lo:
            assert np.isnan(want).all()
            continue
        start = int(rng.integers(0, lo + 1))
        stop = int(rng.integers(hi, 301))
        got = ts.window_values(a[:, start:stop], 2.0, 1.0, t0, t_from, t_to, start=start, n=300)
        assert np.array_equal(got, want, equal_nan=True)


def test_bin_grid_is_north_up_and_averages_the_traces_of_a_cell():
    xy = np.array([[10.2, 20.2], [10.3, 20.4], [11.7, 20.1], [10.1, 21.6]])
    grid = ts.bin_grid(xy, np.array([1.0, 3.0, 5.0, 7.0]), 1.0)
    assert (grid.x0, grid.y_top, grid.cell) == (10.0, 22.0, 1.0)
    assert grid.extent == (10.0, 20.0, 12.0, 22.0)
    assert grid.values.dtype == np.float32
    assert grid.values[1].tolist() == [2.0, 5.0]         # the southern row
    assert grid.values[0, 0] == 7.0 and np.isnan(grid.values[0, 1])


def test_bin_grid_fills_only_as_far_as_asked():
    xy = np.array([[0.5, 0.5], [4.5, 0.5]])
    values = np.array([2.0, 4.0])
    assert np.isnan(ts.bin_grid(xy, values, 1.0).values[0, 1:4]).all()
    one = ts.bin_grid(xy, values, 1.0, fill=1).values[0]
    assert one[1] == 2.0 and one[3] == 4.0 and np.isnan(one[2])
    assert ts.bin_grid(xy, values, 1.0, fill=2).values[0, 2] == 3.0


def test_bin_grid_without_any_position_says_so():
    with pytest.raises(ValueError, match="map position"):
        ts.bin_grid(np.full((3, 2), np.nan), np.ones(3), 1.0)


def test_offset_xy_moves_to_the_left_of_the_lines_direction():
    line = Chainage(np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0]]))
    assert ts.offset_xy(line, [2.0, 15.0]).tolist() == [[2.0, 0.0], [10.0, 5.0]]
    left = ts.offset_xy(line, np.array([2.0, 15.0]), 0.5)
    assert left == pytest.approx(np.array([[2.0, 0.5], [9.5, 5.0]]))
    right = ts.offset_xy(line, np.array([2.0]), -0.25)
    assert right == pytest.approx(np.array([[2.0, -0.25]]))


def test_dominant_frequency_finds_the_band_under_drift_and_an_interference_line():
    rng = np.random.default_rng(3)
    step, n = 0.2e-9, 512
    t = np.arange(n) * step
    traces = []
    for _ in range(60):
        wavelets = np.zeros(n)
        for at in rng.uniform(15e-9, 95e-9, 12):              # echoes of a 200 MHz antenna
            arg = (np.pi * 200e6 * (t - at)) ** 2
            wavelets += rng.normal() * (1 - 2 * arg) * np.exp(-arg)
        drift = 40.0 * np.exp(-t / 40e-9)                     # the slow "wow"
        line = 0.5 * np.sin(2 * np.pi * 900e6 * t)            # a transmitter nearby
        traces.append(wavelets + drift + line + 100.0)
    f = ts.dominant_frequency(np.array(traces), step)
    assert f is not None and 150e6 < f < 280e6


def test_dominant_frequency_of_traces_without_a_band_is_none():
    assert ts.dominant_frequency(np.ones((20, 256)), 1e-9) is None
    assert ts.dominant_frequency(np.ones((20, 16)), 1e-9) is None
