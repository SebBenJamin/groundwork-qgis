"""Time slices of radar lines: a map of how strong the reflections are in one time window,
from many lines or the channels of an array (numpy, and scipy for the dominant frequency; no
QGIS/Qt).

A slice is a picture made from the traces, not data: each trace gives one number (the mean of
its absolute amplitudes in the window, counted from that line's time zero), the numbers are
levelled between lines (an array's antennas and passes differ in strength) and put on a
regular grid at the traces' map positions. The traces themselves are never changed.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np

#: cells with fewer levelled traces than this give no median for a line (it is left as it is)
_MIN_FOR_LEVEL = 8
#: half the length (m) over which the direction of a line is taken at a point
_STEP_FOR_DIRECTION = 0.05


@dataclass(frozen=True)
class SliceGrid:
    """A north-up grid: ``values[row, col]`` float32, NaN where no trace fell; the centre of
    cell (row, col) lies at ``x0 + (col + 0.5) * cell``, ``y_top - (row + 0.5) * cell``."""
    values: np.ndarray
    x0: float
    y_top: float
    cell: float

    @property
    def extent(self) -> tuple[float, float, float, float]:
        """``(x_min, y_min, x_max, y_max)`` of the grid's outer edges."""
        rows, cols = self.values.shape
        return (self.x0, self.y_top - rows * self.cell, self.x0 + cols * self.cell, self.y_top)


def offset_xy(chainage, s, offset: float = 0.0) -> np.ndarray:
    """The map position of each distance ``s`` along a profile's line (``Chainage``), moved
    ``offset`` metres sideways: positive to the left of the line's direction, as
    ``Chainage.project`` counts it. This is where the traces of an array's channel lie when
    the line is the path of the array's centre."""
    s = np.asarray(s, dtype=np.float64)
    xy = chainage.to_xy(s)
    if not offset:
        return xy
    along = chainage.to_xy(s + _STEP_FOR_DIRECTION) - chainage.to_xy(s - _STEP_FOR_DIRECTION)
    length = np.hypot(along[..., 0], along[..., 1])
    with np.errstate(invalid="ignore", divide="ignore"):
        left = np.stack([-along[..., 1], along[..., 0]], axis=-1) / length[..., None]
    return xy + float(offset) * np.where(np.isfinite(left), left, 0.0)


def window_samples(n: int, first: float, step: float, time_zero: float, t_from: float,
                   t_to: float) -> tuple[int, int]:
    """``(lo, hi)``: the samples of a record of ``n`` whose time after ``time_zero`` lies in
    ``[t_from, t_to)`` (``window_values``); ``hi <= lo`` when none does."""
    lo = int(np.ceil((time_zero + t_from - first) / step - 1e-9))
    hi = int(np.ceil((time_zero + t_to - first) / step - 1e-9))
    return max(0, lo), min(int(n), hi)


def window_values(values: np.ndarray, first: float, step: float, time_zero: float,
                  t_from: float, t_to: float, *, start: int = 0,
                  n: int | None = None, measure: str = "mean") -> np.ndarray:
    """One number per trace of ``values`` (traces x samples): the mean absolute amplitude of
    the samples whose time after ``time_zero`` lies in ``[t_from, t_to)`` (seconds; ``first``
    and ``step`` the time of the first sample and between samples). NaN samples are left out;
    a trace without a sample in the window gives NaN. ``measure`` (``MEASURES``): "rms" the
    root mean square, "max" the largest absolute amplitude instead; "envelope" is the mean
    as well, of the envelope (``envelope``) the caller passes as ``values``.

    ``values`` may hold a part of the record: its columns are the samples from ``start`` of
    a record of ``n`` samples (the times still count from ``first``); it must hold the
    window's samples."""
    n = start + values.shape[1] if n is None else int(n)
    lo, hi = window_samples(n, first, step, time_zero, t_from, t_to)
    out = np.full(values.shape[0], np.nan)
    if hi <= lo:
        return out
    a = np.abs(values[:, lo - start:hi - start].astype(np.float64))
    ok = np.isfinite(a)
    count = ok.sum(axis=1)
    if measure == "max":
        return np.where(count > 0, np.where(ok, a, -np.inf).max(axis=1), np.nan)
    if measure == "rms":
        np.divide(np.where(ok, a * a, 0.0).sum(axis=1), count, out=out, where=count > 0)
        return np.sqrt(out)
    np.divide(np.where(ok, a, 0.0).sum(axis=1), count, out=out, where=count > 0)
    return out


#: what a slice takes of each trace in its window: the mean absolute amplitude, the mean of
#: the envelope, the root mean square, the largest absolute amplitude
MEASURES = ("mean", "envelope", "rms", "max")


def envelope(values: np.ndarray) -> np.ndarray:
    """The envelope of each trace of ``values`` (traces x samples): the magnitude of its
    analytic signal (Hilbert transform along the trace), float32; NaN samples count as zero
    and stay NaN. Near the ends of ``values`` it is a little off where they cut through a
    wavelet: give it samples beyond those needed (``ENVELOPE_MARGIN``)."""
    from scipy.signal import hilbert
    a = np.asarray(values, dtype=np.float64)
    bad = ~np.isfinite(a)
    out = np.abs(hilbert(np.where(bad, 0.0, a), axis=1)).astype(np.float32)
    out[bad] = np.nan
    return out


#: samples taken beyond a slice's window on either side for its envelope: at least this
#: many, and at least as many as the windows span
ENVELOPE_MARGIN = 64


def levelled(values: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """``values`` with each group of ``keys`` (one key per value) scaled so that its median
    equals the median of all values: lines that are stronger or weaker as a whole come to one
    level. A group with too few values, or a median of 0, is left as it is."""
    values = np.asarray(values, dtype=np.float64)
    out = values.copy()
    ok = np.isfinite(values)
    if not ok.any():
        return out
    target = float(np.median(values[ok]))
    _, inverse = np.unique(np.asarray(keys), return_inverse=True)
    inverse = inverse.reshape(-1)
    count, median = _group_medians(inverse[ok], values[ok], int(inverse.max()) + 1)
    use = (count >= _MIN_FOR_LEVEL) & (median > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        factor = target / median
    scaled = use[inverse]
    out[scaled] = values[scaled] * factor[inverse[scaled]]
    return out


def _group_medians(group: np.ndarray, values: np.ndarray, groups: int):
    """(how many values, their median) of each group ``0 … groups - 1`` (``group`` one whole
    number per value, ``values`` finite), all at once: the group's values sorted, the middle
    one or the mean of the middle two, as ``np.median`` takes it. NaN for an empty group."""
    order = np.lexsort((values, group))
    ranked = values[order]
    count = np.bincount(group, minlength=groups)
    if not len(ranked):
        return count, np.full(groups, np.nan)
    begin = np.concatenate([[0], np.cumsum(count)[:-1]])
    upper = ranked[np.minimum(begin + count // 2, len(ranked) - 1)]
    lower = ranked[np.minimum(begin + (count - 1) // 2, len(ranked) - 1)]
    median = np.where(count % 2 == 1, upper, (lower + upper) / 2.0)
    return count, np.where(count > 0, median, np.nan)


#: the running levelling works on steps of this share of its length along the line
_RUNNING_STEPS = 20
#: values of the running median worked on at once (memory)
_RUNNING_BLOCK = 1 << 22


def running_levelled(values: np.ndarray, line_keys: np.ndarray, group_keys: np.ndarray,
                     along: np.ndarray, length: float) -> np.ndarray:
    """``values`` with each line (``line_keys``) scaled, place by place, so that its running
    median over ``length`` (along the line; ``along`` the distance of each value) equals the
    running median of all lines of its group (``group_keys``: an array's channels of one
    pass) at the same distance: a channel that is stronger or weaker in stretches comes to
    the level of its neighbours there. What runs along a line for longer than ``length`` is
    weakened with it. The medians are taken over steps of ``length / 20``; where a line has
    no value within the length it is left as it is. NaN stays NaN."""
    values = np.asarray(values, dtype=np.float64)
    along = np.asarray(along, dtype=np.float64)
    out = values.copy()
    ok = np.isfinite(values) & np.isfinite(along)
    if not ok.any() or not length > 0:
        return out
    width = float(length) / _RUNNING_STEPS
    _, line = np.unique(np.asarray(line_keys), return_inverse=True)
    _, group = np.unique(np.asarray(group_keys), return_inverse=True)
    line, group = line.reshape(-1), group.reshape(-1)
    step = np.zeros(len(values), np.int64)
    step[ok] = np.floor(along[ok] / width).astype(np.int64)
    groups, lines = int(group.max()) + 1, int(line.max()) + 1
    big = np.iinfo(np.int64).max
    first = np.full(groups, big)
    np.minimum.at(first, group[ok], step[ok])
    step = step - np.where(first == big, 0, first)[group]
    steps = int(step[ok].max()) + 1
    line_group = np.zeros(lines, np.int64)
    line_group[line] = group
    _, own = _group_medians(line[ok] * steps + step[ok], values[ok], lines * steps)
    _, ref = _group_medians(group[ok] * steps + step[ok], values[ok], groups * steps)
    own = _running_median(own.reshape(lines, steps), _RUNNING_STEPS // 2)
    ref = _running_median(ref.reshape(groups, steps), _RUNNING_STEPS // 2)
    with np.errstate(divide="ignore", invalid="ignore"):
        factor = ref[line_group[line[ok]], step[ok]] / own[line[ok], step[ok]]
    out[ok] = values[ok] * np.where(np.isfinite(factor) & (factor > 0), factor, 1.0)
    return out


def _running_median(rows: np.ndarray, half: int) -> np.ndarray:
    """The median of each value of ``rows`` (along each row) and ``half`` values on either
    side, NaN left out (fewer at the ends); NaN where all of them are NaN."""
    from numpy.lib.stride_tricks import sliding_window_view
    padded = np.pad(rows, ((0, 0), (half, half)), constant_values=np.nan)
    out = np.full(rows.shape, np.nan)
    block = max(1, _RUNNING_BLOCK // max(1, rows.shape[1] * (2 * half + 1)))
    for r0 in range(0, rows.shape[0], block):
        view = sliding_window_view(padded[r0:r0 + block], 2 * half + 1, axis=1)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)     # all-NaN stretches
            out[r0:r0 + block] = np.nanmedian(view, axis=2)
    return out


def grid_extent(xy: np.ndarray, cell: float) -> tuple[float, float, int, int]:
    """``(x0, y_top, rows, cols)`` of the grid of ``cell`` metres that holds every point of
    ``xy``; its edges lie on whole multiples of ``cell`` (two slices of one survey line up)."""
    ok = np.isfinite(xy).all(axis=1)
    if not ok.any():
        raise ValueError("None of the traces has a map position.")
    x, y = xy[ok, 0], xy[ok, 1]
    x0 = np.floor(x.min() / cell) * cell
    y_top = np.floor(y.max() / cell + 1) * cell
    cols = int(np.floor((x.max() - x0) / cell)) + 1
    rows = int(np.floor((y_top - y.min()) / cell)) + 1
    return float(x0), float(y_top), rows, cols


def bin_grid(xy: np.ndarray, values: np.ndarray, cell: float, fill: int = 0) -> SliceGrid:
    """The mean of the ``values`` whose position ``xy`` (n x 2, map units) falls in each cell
    of ``cell`` metres. ``fill``: empty cells with a filled one within this many cells (along
    a row or column) take the mean of their filled neighbours, pass by pass; 0 leaves every
    cell without a trace empty."""
    x0, y_top, total, count = _cell_sums(xy, values, cell)
    grid = np.full(total.shape, np.nan)
    np.divide(total, count, out=grid, where=count > 0)
    for _ in range(max(0, int(fill))):
        grid = _grown(grid)
    return SliceGrid(grid.astype(np.float32), x0, y_top, float(cell))


def _cell_sums(xy, values, cell: float):
    """``(x0, y_top, total, count)``: the sum and the number of the ``values`` (finite, with a
    finite position) in each cell of the grid ``grid_extent`` gives, rows x cols."""
    xy = np.asarray(xy, dtype=np.float64)
    values = np.asarray(values, dtype=np.float64)
    x0, y_top, rows, cols = grid_extent(xy, cell)
    ok = np.isfinite(xy).all(axis=1) & np.isfinite(values)
    col = np.clip(((xy[ok, 0] - x0) / cell).astype(np.int64), 0, cols - 1)
    row = np.clip(((y_top - xy[ok, 1]) / cell).astype(np.int64), 0, rows - 1)
    flat = row * cols + col
    total = np.bincount(flat, weights=values[ok], minlength=rows * cols)
    count = np.bincount(flat, minlength=rows * cols)
    return x0, y_top, total.reshape(rows, cols), count.reshape(rows, cols)


def weighted_grid(xy: np.ndarray, values: np.ndarray, cell: float,
                  radius: float) -> SliceGrid:
    """Each cell of ``cell`` metres the weighted mean of the ``values`` whose position ``xy``
    lies within ``radius`` metres of it: weights falling off as a bell (Gaussian, its width
    half the radius) with the distance, nothing beyond the radius. A cell with no trace
    within the radius stays empty (NaN). The grid is ``bin_grid``'s; the traces count at the
    centre of the cell they fall in (at most half a cell's diagonal off)."""
    from scipy.signal import oaconvolve
    x0, y_top, total, count = _cell_sums(xy, values, cell)
    reach = int(np.floor(float(radius) / float(cell) + 1e-9))
    if reach < 1:
        grid = np.full(total.shape, np.nan)
        np.divide(total, count, out=grid, where=count > 0)
        return SliceGrid(grid.astype(np.float32), x0, y_top, float(cell))
    k = np.arange(-reach, reach + 1) * float(cell)
    d = np.hypot(k[:, None], k[None, :])
    inside = d <= float(radius) + 1e-9 * float(cell)
    weight = np.where(inside, np.exp(-0.5 * (d / (0.5 * float(radius))) ** 2), 0.0)
    num = oaconvolve(total, weight, mode="same")
    den = oaconvolve(count.astype(np.float64), weight, mode="same")
    near = oaconvolve(count.astype(np.float64), inside.astype(np.float64), mode="same") > 0.5
    grid = np.full(total.shape, np.nan)
    np.divide(num, den, out=grid, where=near & (den > 1e-12))
    return SliceGrid(grid.astype(np.float32), x0, y_top, float(cell))


#: the radius of ``weighted_grid`` first offered: this many times the larger of the
#: distance between neighbouring traces along a line and between neighbouring lines
RADIUS_SPACINGS = 3.0
#: traces looked at to measure the distance between neighbouring lines (at most)
_SPACING_SAMPLE = 20000


def trace_spacings(xy: np.ndarray, keys: np.ndarray) -> tuple[float | None, float | None]:
    """``(along, across)`` in map units: the usual distance between neighbouring traces of a
    line (``keys``: one line per trace, the traces of a line in order) and from a trace to the
    nearest trace of another line (the median of both); None when there is none (one trace
    per line; one line, or lines farther apart than 64 traces of their own)."""
    from scipy.spatial import cKDTree
    xy = np.asarray(xy, dtype=np.float64)
    keys = np.asarray(keys)
    ok = np.isfinite(xy).all(axis=1)
    xy, keys = xy[ok], keys[ok]
    if len(xy) < 2:
        return None, None
    same = keys[1:] == keys[:-1]
    gaps = np.hypot(*(xy[1:] - xy[:-1]).T)[same]
    gaps = gaps[gaps > 0]
    along = float(np.median(gaps)) if len(gaps) else None
    tree = cKDTree(xy)
    pick = np.unique(np.linspace(0, len(xy) - 1, min(len(xy), _SPACING_SAMPLE)).astype(int))
    k = min(len(xy), 64)
    dist, idx = tree.query(xy[pick], k=k)
    dist, idx = np.atleast_2d(dist), np.atleast_2d(idx)
    other = keys[idx] != keys[pick][:, None]
    found = other.any(axis=1)
    if found.sum() < 0.5 * len(pick):
        return along, None
    nearest = dist[found][np.arange(found.sum()), other[found].argmax(axis=1)]
    return along, float(np.median(nearest))


def offered_radius(xy: np.ndarray, keys: np.ndarray) -> float | None:
    """The radius of ``weighted_grid`` that fits the traces: ``RADIUS_SPACINGS`` times the
    larger of ``trace_spacings``, to the centimetre; None without either."""
    found = [s for s in trace_spacings(xy, keys) if s is not None and s > 0]
    if not found:
        return None
    return max(0.01, round(RADIUS_SPACINGS * max(found), 2))


def _grown(grid: np.ndarray) -> np.ndarray:
    """``grid`` with each empty cell that touches a filled one (above, below, left or right)
    given the mean of those neighbours."""
    padded = np.pad(grid, 1, constant_values=np.nan)
    near = np.stack([padded[:-2, 1:-1], padded[2:, 1:-1], padded[1:-1, :-2], padded[1:-1, 2:]])
    ok = np.isfinite(near)
    count = ok.sum(axis=0)
    mean = np.full(grid.shape, np.nan)
    np.divide(np.where(ok, near, 0.0).sum(axis=0), count, out=mean, where=count > 0)
    return np.where(np.isfinite(grid), grid, mean)


#: pairs of neighbouring traces looked at for the dominant frequency (at most)
_SPECTRUM_PAIRS = 200
#: the parts of the record behind time zero looked at (shares of it): from just behind the
#: direct wave to the middle of the record, where the reflections are; three parts, the
#: median of what they find counts
_SPECTRUM_PARTS = ((0.05, 0.4), (0.1, 0.5), (0.15, 0.6))
#: with at least this many traces looked at, what all of them share is taken off first
_BACKGROUND_TRACES = 16
#: points per octave of the smoothed spectrum, the running median over them (a band of
#: an octave or more stays, a line or bump narrower than about a third of an octave
#: vanishes), and by which factor a peak must stand above its surroundings
_PER_OCTAVE, _MEDIAN_POINTS, _PROMINENCE = 12, 9, 1.3


def dominant_frequency(values: np.ndarray, step: float, start: int = 0) -> float | None:
    """The frequency (Hz) at which the reflections in the traces of ``values`` (traces x
    samples, in recording order, ``step`` seconds apart) are strongest after sample
    ``start`` (time zero), measured from the data alone; None when the spectrum has no peak.

    What a radargram holds besides its reflections easily outweighs them in a spectrum: the
    slow drift of each trace ("wow"), the antenna's ringing and the direct wave (the same in
    every trace), the noise of the late record where a lossy ground has left no reflections,
    and interference lines. So the median trace of the traces looked at is taken off (what
    all share), only the record from just behind the direct wave to its middle counts, and
    the spectrum is the mean cross-spectrum of neighbouring traces: a reflection runs on
    from one trace to the next, noise does not, so noise averages out. The spectrum is
    smoothed on a logarithmic frequency axis wide enough to drop narrow lines, and its
    highest *local* peak is taken (the drift is a slope at the edge, not a peak). Three
    parts of the record are tried and the median of what they find is returned."""
    from scipy.ndimage import median_filter
    from scipy.signal import find_peaks

    values = np.asarray(values)
    nt = values.shape[0]
    if nt < 2:
        return None
    first = np.unique(np.linspace(0, nt - 2, min(nt - 1, _SPECTRUM_PAIRS)).astype(int))
    take = np.concatenate([first, first + 1])
    rows = np.nan_to_num(values[take, max(0, int(start)):].astype(np.float64))
    if len(rows) >= _BACKGROUND_TRACES:
        rows = rows - np.median(rows, axis=0)
    n = rows.shape[1]
    found = []
    for a, b in _SPECTRUM_PARTS:
        part = rows[:, int(a * n):int(b * n)]
        length = part.shape[1]
        if length < 32 or not len(part):
            continue
        part = (part - part.mean(axis=1, keepdims=True)) * np.hanning(length)
        size = 1 << int(np.ceil(np.log2(4 * length)))
        spectra = np.fft.rfft(part, size, axis=1)
        k = len(first)                          # trace i of a pair beside trace i + k
        cross = np.mean((spectra[:k] * np.conj(spectra[k:])).real, axis=0)
        amplitude = np.sqrt(np.clip(cross, 0.0, None))
        f = np.fft.rfftfreq(size, step)
        low, high = 2.0 / (length * step), f[-1]
        if not high > low or not amplitude[1:].max() > 0:
            continue
        octaves = np.arange(0, int(np.log2(high / low) * _PER_OCTAVE)) / _PER_OCTAVE
        axis = low * 2 ** octaves
        if len(axis) < _MEDIAN_POINTS:
            continue
        smooth = np.exp(np.interp(np.log(axis), np.log(f[1:]), np.log(amplitude[1:] + 1e-30)))
        smooth = median_filter(smooth, size=_MEDIAN_POINTS, mode="nearest")
        peaks, _ = find_peaks(np.log(smooth), prominence=np.log(_PROMINENCE))
        if len(peaks):
            found.append(float(axis[peaks[np.argmax(smooth[peaks])]]))
    return float(np.median(found)) if found else None
