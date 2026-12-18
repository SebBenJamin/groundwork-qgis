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


def test_window_values_take_the_rms_or_the_largest_amplitude_when_asked():
    a = np.array([[0, 1, -2, 3, -4, 5], [9, 9, 2, np.nan, 2, 2]], dtype=np.float32)
    rms = ts.window_values(a, 0.0, 1e-9, 1e-9, 1e-9, 4e-9, measure="rms")
    assert rms == pytest.approx([np.sqrt((4 + 9 + 16) / 3), 2.0])
    top = ts.window_values(a, 0.0, 1e-9, 1e-9, 1e-9, 4e-9, measure="max")
    assert top.tolist() == [4.0, 2.0]
    assert np.isnan(ts.window_values(a, 0.0, 1e-9, 0.0, 9e-9, 12e-9, measure="max")).all()


def test_the_envelope_is_the_outline_of_the_wave():
    t = np.arange(400) * 1e-10
    a = np.array([3.0 * np.sin(2 * np.pi * 2e8 * t), 1.5 * np.cos(2 * np.pi * 3e8 * t)])
    a[1, 7] = np.nan
    env = ts.envelope(a)
    assert env.dtype == np.float32 and np.isnan(env[1, 7])
    np.testing.assert_allclose(env[0, 50:350], 3.0, rtol=0.02)
    np.testing.assert_allclose(env[1, 50:350], 1.5, rtol=0.02)


def _running_one_by_one(values, line, group, along, length):
    """The running levelling written plainly, step by step and line by line (reference)."""
    width = length / 20
    out = values.copy()
    ok = np.isfinite(values) & np.isfinite(along)
    step = np.floor(np.where(ok, along, 0) / width).astype(int)
    for g in np.unique(group):
        mine = ok & (group == g)
        s0 = step[mine].min()
        n = step[mine].max() - s0 + 1

        def run(sel):
            med = np.full(n, np.nan)
            for k in range(n):
                v = values[sel & (step - s0 == k)]
                if len(v):
                    med[k] = np.median(v)
            res = np.full(n, np.nan)
            for k in range(n):
                seg = med[max(0, k - 10):k + 11]
                seg = seg[np.isfinite(seg)]
                if len(seg):
                    res[k] = np.median(seg)
            return res
        ref = run(mine)
        for ln in np.unique(line[mine]):
            sel = mine & (line == ln)
            own = run(sel)
            f = ref[step[sel] - s0] / own[step[sel] - s0]
            out[sel] = values[sel] * np.where(np.isfinite(f) & (f > 0), f, 1.0)
    return out


def test_running_levelled_is_the_plain_step_by_step_levelling():
    rng = np.random.default_rng(2)
    for _ in range(15):
        lines = int(rng.integers(1, 9))
        sizes = rng.integers(5, 300, lines)
        line = np.repeat(np.arange(lines), sizes)
        group = line // int(rng.integers(1, 4))
        along = np.concatenate([np.sort(rng.uniform(0, 60, n)) for n in sizes])
        values = rng.lognormal(0, 0.5, len(line))
        values[rng.random(len(line)) < 0.1] = np.nan
        length = float(rng.choice([2.0, 10.0, 25.0]))
        got = ts.running_levelled(values, line, group, along, length)
        np.testing.assert_allclose(got, _running_one_by_one(values, line, group, along, length),
                                   rtol=1e-12, equal_nan=True)


def test_running_levelled_takes_off_a_stripe_that_comes_and_goes_and_keeps_short_things():
    x = np.arange(0.0, 60.0, 0.05)
    line = np.repeat(np.arange(4), len(x))
    along = np.tile(x, 4)
    values = np.ones(len(line))
    values[(line == 2) & (along > 30)] = 3.0                # channel 3 stronger on the far half
    spot = (line == 1) & (np.abs(along - 15) < 0.5)         # a 1 m long feature
    values[spot] = 5.0
    out = ts.running_levelled(values, line, np.zeros(len(line)), along, 10.0)
    far = (line == 2) & (along > 36)
    assert out[far] == pytest.approx(1.0)                   # the stripe is gone
    assert out[spot] == pytest.approx(5.0)                  # the short feature stays
    assert out[(line == 0)] == pytest.approx(1.0)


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


def test_weighted_grid_takes_the_traces_within_the_radius_nearer_ones_more():
    xy = np.array([[0.025, 0.025], [0.525, 0.025], [3.0, 3.0]])
    grid = ts.weighted_grid(xy, np.array([1.0, 3.0, 9.0]), 0.05, 0.3)
    same = ts.bin_grid(xy, np.zeros(3), 0.05)
    assert (grid.x0, grid.y_top, grid.values.shape) == (same.x0, same.y_top, same.values.shape)
    rows = grid.values.shape[0]
    bottom = grid.values[rows - 1]                      # the row of the first two traces
    assert bottom[0] == pytest.approx(1.0) and bottom[10] == pytest.approx(3.0)
    assert bottom[5] == pytest.approx(2.0)              # half way: both alike
    assert 1.0 < bottom[4] < 2.0                        # nearer the first: more of it
    assert np.isnan(bottom[30])                         # no trace within 0.3 m: empty
    assert np.isnan(grid.values[0, 0])
    assert np.nanmax(grid.values[:5, 55:]) == pytest.approx(9.0)   # alone: its own value


def test_weighted_grid_with_a_radius_below_a_cell_is_the_cells_mean():
    xy = np.array([[0.01, 0.01], [0.02, 0.02], [0.3, 0.01]])
    got = ts.weighted_grid(xy, np.array([1.0, 3.0, 5.0]), 0.1, 0.05).values
    np.testing.assert_array_equal(got, ts.bin_grid(xy, np.array([1.0, 3.0, 5.0]), 0.1).values)


def test_trace_spacings_and_the_radius_offered_come_from_the_positions():
    lines = []
    for k in range(6):                                  # 6 channels 0.12 m apart
        x = np.arange(0.0, 20.0, 0.045)
        lines.append(np.column_stack([x, np.full(len(x), 0.12 * k)]))
    xy = np.concatenate(lines)
    keys = np.repeat(np.arange(6), [len(v) for v in lines])
    along, across = ts.trace_spacings(xy, keys)
    assert along == pytest.approx(0.045) and across == pytest.approx(0.12, abs=0.005)
    assert ts.offered_radius(xy, keys) == pytest.approx(ts.RADIUS_SPACINGS * 0.12, abs=0.02)
    one = ts.trace_spacings(lines[0], np.zeros(len(lines[0])))
    assert one[0] == pytest.approx(0.045) and one[1] is None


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


def _radargram(f0, step, traces=120, seed=3, noise=0.05, late_noise=0.0):
    """A made-up radargram of an antenna whose wavelet (Ricker) peaks at ``f0``: a direct
    wave and its ringing alike in every trace, dipping reflections and diffractions that run
    on from trace to trace and fade with time, the slow drift, noise of each trace (more of it
    in the late record with ``late_noise``) and an interference line."""
    rng = np.random.default_rng(seed)
    period = 1.0 / f0
    n = int(round(40 * period / step))                              # 40 periods recorded
    t = np.arange(n) * step
    x = np.arange(traces) * 0.05

    def ricker(at):
        arg = (np.pi * f0 * (t[None, :] - at[:, None])) ** 2
        return (1 - 2 * arg) * np.exp(-arg)
    out = np.zeros((traces, n))
    out += 5 * ricker(np.full(traces, 3 * period))                  # direct wave
    out += 0.8 * np.sin(2 * np.pi * 0.4 * f0 * t) * np.exp(-t / (12 * period))   # ringing
    for k in range(14):                                             # dipping reflections
        at0 = rng.uniform(6, 0.55 * n * step / period) * period
        dip = rng.uniform(-0.3, 0.3) * period
        out += np.exp(-at0 / (25 * period)) * rng.choice([-1, 1]) * ricker(at0 + dip * x)
    for k in range(5):                                              # diffractions
        x0, at0 = rng.uniform(0, x[-1]), rng.uniform(8, 40) * period
        out += 0.7 * ricker(np.hypot(at0, (x - x0) / 0.05 * 0.2 * period))
    out += rng.normal(0, noise, out.shape) * (1 + late_noise * t / t[-1])
    out += 30 * np.exp(-t / (60 * period)) + 100.0                 # the slow "wow"
    nyquist = 0.5 / step
    if 3.5 * f0 < nyquist:                                          # a transmitter nearby
        out += 0.3 * np.sin(2 * np.pi * 3.5 * f0 * t + rng.uniform(0, 6, (traces, 1)))
    return out


@pytest.mark.parametrize("f0, step", [(100e6, 0.8e-9), (200e6, 0.2e-9), (200e6, 0.1e-9),
                                      (400e6, 0.1e-9), (400e6, 0.05e-9), (900e6, 0.02e-9),
                                      (1.6e9, 0.0125e-9)])
def test_dominant_frequency_is_the_wavelets_at_several_frequencies_and_sample_intervals(
        f0, step):
    """Whatever the antenna and the sampling, the measure is the reflections' wavelet, not
    the drift, the ringing all traces share, the noise or an interference line."""
    for late in (0.0, 8.0):                     # also with a noisy late record
        f = ts.dominant_frequency(_radargram(f0, step, late_noise=late), step,
                                  start=int(round(2 / f0 / step)))
        assert f is not None and 0.8 * f0 < f < 1.25 * f0, (f0, step, late, f)


def test_dominant_frequency_finds_the_band_under_drift_and_an_interference_line():
    step = 0.2e-9
    a = _radargram(200e6, step, seed=8, noise=0.2)
    f = ts.dominant_frequency(a, step)
    assert f is not None and 160e6 < f < 250e6


def test_dominant_frequency_of_traces_without_a_band_is_none():
    assert ts.dominant_frequency(np.ones((20, 256)), 1e-9) is None
    assert ts.dominant_frequency(np.ones((20, 16)), 1e-9) is None
