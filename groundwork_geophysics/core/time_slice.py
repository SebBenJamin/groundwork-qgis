"""Time slices of radar lines: a map of how strong the reflections are in one time window,
from many lines or the channels of an array (numpy, and scipy for the dominant frequency; no
QGIS/Qt).

A slice is a picture made from the traces, not data: each trace gives one number (the mean of
its absolute amplitudes in the window, counted from that line's time zero), the numbers are
levelled between lines (an array's antennas and passes differ in strength) and put on a
regular grid at the traces' map positions. The traces themselves are never changed.
"""
from __future__ import annotations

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
                  n: int | None = None) -> np.ndarray:
    """One number per trace of ``values`` (traces x samples): the mean absolute amplitude of
    the samples whose time after ``time_zero`` lies in ``[t_from, t_to)`` (seconds; ``first``
    and ``step`` the time of the first sample and between samples). NaN samples are left out;
    a trace without a sample in the window gives NaN.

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
    np.divide(np.where(ok, a, 0.0).sum(axis=1), count, out=out, where=count > 0)
    return out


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
    groups = int(inverse.max()) + 1
    # every group's median at once: its values sorted, the middle one or the mean of the
    # middle two (as np.median takes it)
    order = np.lexsort((values[ok], inverse[ok]))
    ranked = values[ok][order]
    count = np.bincount(inverse[ok], minlength=groups)
    begin = np.concatenate([[0], np.cumsum(count)[:-1]])
    upper = ranked[np.minimum(begin + count // 2, max(0, len(ranked) - 1))]
    lower = ranked[np.minimum(begin + (count - 1) // 2, max(0, len(ranked) - 1))]
    median = np.where(count % 2 == 1, upper, (lower + upper) / 2.0)
    use = (count >= _MIN_FOR_LEVEL) & (median > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        factor = target / median
    scaled = use[inverse]
    out[scaled] = values[scaled] * factor[inverse[scaled]]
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
    xy = np.asarray(xy, dtype=np.float64)
    values = np.asarray(values, dtype=np.float64)
    x0, y_top, rows, cols = grid_extent(xy, cell)
    ok = np.isfinite(xy).all(axis=1) & np.isfinite(values)
    col = np.clip(((xy[ok, 0] - x0) / cell).astype(np.int64), 0, cols - 1)
    row = np.clip(((y_top - xy[ok, 1]) / cell).astype(np.int64), 0, rows - 1)
    flat = row * cols + col
    total = np.bincount(flat, weights=values[ok], minlength=rows * cols)
    count = np.bincount(flat, minlength=rows * cols)
    grid = np.full(rows * cols, np.nan)
    np.divide(total, count, out=grid, where=count > 0)
    grid = grid.reshape(rows, cols)
    for _ in range(max(0, int(fill))):
        grid = _grown(grid)
    return SliceGrid(grid.astype(np.float32), x0, y_top, float(cell))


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


#: traces looked at for the dominant frequency, and where its search starts: after this
#: share of the trace behind time zero (the direct wave is left out), tried three times
_SPECTRUM_TRACES = 400
_SPECTRUM_STARTS = (0.1, 0.25, 0.4)
#: points per octave of the smoothed spectrum, the running median over them (a single
#: interference line vanishes, a bump of about half an octave stays), and by which factor a
#: peak must stand above its surroundings
_PER_OCTAVE, _MEDIAN_POINTS, _PROMINENCE = 12, 5, 1.3


def dominant_frequency(values: np.ndarray, step: float, start: int = 0) -> float | None:
    """The frequency (Hz) at which the traces of ``values`` (traces x samples, ``step``
    seconds apart) carry most of their signal after sample ``start`` (time zero), measured
    from the data alone; None when the spectrum has no peak.

    The slow drift of a trace ("wow") is the strongest part of a raw spectrum and an
    interference line the sharpest, so neither a plain maximum nor a centre of mass finds
    the antenna's band. Here the median spectrum of up to 400 traces is smoothed on a
    logarithmic frequency axis and its highest *local* peak is taken: the drift is a slope
    at the edge, not a peak. Three starts behind the direct wave are tried and the median of
    what they find is returned."""
    from scipy.ndimage import median_filter
    from scipy.signal import find_peaks

    values = np.asarray(values)
    n = values.shape[1]
    found = []
    for share in _SPECTRUM_STARTS:
        s0 = int(start + share * (n - start))
        part = values[:, s0:]
        length = part.shape[1]
        if length < 32 or not len(part):
            continue
        if len(part) > _SPECTRUM_TRACES:
            part = part[np.linspace(0, len(part) - 1, _SPECTRUM_TRACES).astype(int)]
        part = np.nan_to_num(part.astype(np.float64))
        part = (part - part.mean(axis=1, keepdims=True)) * np.hanning(length)
        size = 1 << int(np.ceil(np.log2(4 * length)))
        amplitude = np.median(np.abs(np.fft.rfft(part, size, axis=1)), axis=0)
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
