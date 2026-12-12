"""Time slices of a project's radargrams: which radargrams there are, what reading them needs
and the slices themselves as ``SliceGrid``s in the store's CRS (no Qt widgets; the arithmetic
is ``core.time_slice``).

``prepare`` runs on the main thread (it reads the store and asks the provider what each read
needs), ``compute`` on any thread: radargram by radargram it reads the traces as the section
does (the same remembered read; nothing is kept in memory but one number per trace and
window), takes the picture-only filters the user ticked, counts the time window from that
radargram's own time zero, and puts the traces where the profile's line and the radargram's
sideways offset say (a radargram placed by coordinates, a coordinate file or its own GPS,
has each trace at the coordinates it was recorded at: the line and the offset serve the ones
that are not). A radargram that cannot be read is left out and named in the result.
The traces themselves are never changed.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from ..core.dataset_types import is_radar_kind
from ..core.time_slice import (SliceGrid, bin_grid, dominant_frequency, levelled, offset_xy,
                               window_values)
from ..core.trace_section import DisplayGain, display_values
from ..readers.errors import plain_error
from .data import RadarRead, _antenna_mhz, _number_or_nan, _reserved, run_job

#: the dewow window of a slice: this many periods of the radargram's dominant frequency (the
#: antenna's when the file states it, else measured from the traces); without either this
#: share of the recorded time. Found on the channels of a real array, where it brought the
#: slice of the raw files closest to the one of the survey software's processed copies
DEWOW_PERIODS = 1.1
DEWOW_SHARE = 1 / 15
#: a file larger than this is not read just to suggest a dewow window (bytes)
_SUGGEST_LIMIT = 64 << 20
NOT_A_TIME_SECTION = "it is not recorded in time"
NO_TIME_ZERO = "its time zero is not a number (set it in Dataset Info)"
OUTSIDE_RECORD = "its record holds no samples in the time window"
NO_LINE = "its profile has no line"


@dataclass(frozen=True)
class SliceOptions:
    """How a slice is made: the grid's ``cell`` (m), how many cells an empty one may lie from
    a filled one and still be filled (``fill``; 0 fills none), and the picture-only steps:
    ``dewow`` over ``dewow_window`` seconds (None: fitted to each radargram,
    ``dewow_window_of``), ``background`` (the mean trace of each radargram taken off) and
    ``level`` (radargrams, then profiles, brought to one median)."""
    cell: float = 0.05
    fill: int = 2
    dewow: bool = True
    dewow_window: float | None = None
    background: bool = True
    level: bool = True


@dataclass
class RadarProfile:
    """A profile that holds radargrams, with them."""
    id: str
    name: str
    datasets: list


@dataclass
class SliceLine:
    """One radargram prepared for a slice: its read, its profile's line (``Chainage``) and
    how far its antenna ran beside it (m, positive to the left)."""
    read: RadarRead
    profile_id: str
    name: str
    chainage: object
    offset: float = 0.0


@dataclass
class SliceResult:
    """``grids``: one ``SliceGrid`` per time window asked for, None where no trace has a
    sample in it; ``left_out``: (profile and radargram, why) of every radargram that is not
    in the slices; ``used``: how many are; ``cancelled``: stopped before the end (no grids)."""
    grids: list = field(default_factory=list)
    left_out: list = field(default_factory=list)
    used: int = 0
    cancelled: bool = False


def radar_profiles(store) -> list[RadarProfile]:
    """The store's profiles that hold radargrams, in the store's order."""
    out = []
    with store.reading():
        for profile in store.profiles():
            found = [d for d in store.datasets(profile.id) if is_radar_kind(d.kind)]
            if found:
                out.append(RadarProfile(profile.id, profile.name, found))
    return out


def has_radargrams(store) -> bool:
    return bool(radar_profiles(store))


def lateral_offset(dataset) -> float:
    """How far the radargram's antenna ran beside its profile's line (m; 0 without one)."""
    value = _number_or_nan((dataset.reader_options or {}).get("lateral_offset"))
    return float(value) if np.isfinite(value) else 0.0


def shared_velocity(profiles: list[RadarProfile]) -> float | None:
    """The radar velocity (m/s) all the radargrams of ``profiles`` are hung with, None when
    they differ or one has none."""
    found = set()
    for p in profiles:
        for d in p.datasets:
            v = _number_or_nan((d.reader_options or {}).get("velocity"))
            if not (np.isfinite(v) and v > 0):
                return None
            found.add(round(float(v), 3))
    return found.pop() if len(found) == 1 else None


def shortest_record(profiles: list[RadarProfile]) -> float | None:
    """The shortest recorded time (s) among the radargrams, None when none states one."""
    found = [_number_or_nan((d.provenance or {}).get("window"))
             for p in profiles for d in p.datasets]
    found = [w for w in found if np.isfinite(w) and w > 0]
    return min(found) if found else None


def prepare(store, provider, profile_ids) -> list[SliceLine]:
    """What the slices of ``profile_ids`` read, radargram by radargram (main thread)."""
    lines = []
    with store.reading():
        for pid in profile_ids:
            profile, reads = provider.radar_reads(pid)
            for read in reads:
                d = read.dataset
                name = f"{profile.name}: {d.name or d.id}" if profile is not None else d.id
                if profile is None and not read.error:
                    read.job, read.error = None, NO_LINE
                lines.append(SliceLine(read, pid, name,
                                       None if profile is None else profile.chainage,
                                       lateral_offset(d)))
    return lines


def dewow_window_of(provenance: dict, section, time_zero: float, skip: int = 0) -> float:
    """The dewow window (s) that fits a radargram: ``DEWOW_PERIODS`` periods of its antenna's
    frequency as the file states it, else of the dominant frequency of its traces after time
    zero; else ``DEWOW_SHARE`` of the recorded time."""
    f = _antenna_mhz((provenance or {}).get("frequency_mhz"))
    if f is not None:
        return DEWOW_PERIODS / (f * 1e6)
    start = int(np.clip(np.ceil((time_zero - section.first) / section.step), skip,
                        section.n_samples))
    try:
        measured = dominant_frequency(section.amplitudes[:, skip:], section.step, start - skip)
    except Exception:                           # noqa: BLE001 - a spectrum that gives nothing
        measured = None
    if measured:
        return DEWOW_PERIODS / measured
    window = _number_or_nan((provenance or {}).get("window"))
    if not (np.isfinite(window) and window > 0):
        window = section.n_samples * section.step
    return window * DEWOW_SHARE


def suggested_dewow(provider, profiles: list[RadarProfile]) -> float | None:
    """The dewow window (s) to offer for the radargrams of ``profiles``: from the antenna
    frequency when all state the same one; else measured on the smallest of their files
    (read as the section reads it; not a file above 64 MB); None when neither gives one (each
    radargram then gets its own, ``dewow_window_of``)."""
    datasets = [(p, d) for p in profiles for d in p.datasets]
    stated = {_antenna_mhz((d.provenance or {}).get("frequency_mhz")) for _p, d in datasets}
    if len(stated) == 1 and None not in stated:
        return DEWOW_PERIODS / (stated.pop() * 1e6)
    if stated != {None} or provider is None:
        return None
    try:
        sizes = [os.path.getsize(provider.source_path(d)) for _p, d in datasets]
        smallest = int(np.argmin(sizes))        # the first of several of one size
        if sizes[smallest] > _SUGGEST_LIMIT:
            return None
        pid, did = datasets[smallest][0].id, datasets[smallest][1].id
        read = next(r for r in provider.radar_reads(pid)[1] if r.dataset.id == did)
        result = read.result if read.result is not None else run_job(read.job)
        section = result.traces
        if section is None or section.domain != "time":
            return None
        time_zero = _time_zero(read.dataset, result.provenance)
        if not np.isfinite(time_zero):
            return None
        return dewow_window_of(result.provenance, section, time_zero,
                               _reserved(result.provenance))
    except Exception:                           # noqa: BLE001 - only a suggestion
        return None


def _time_zero(dataset, provenance: dict) -> float:
    """The radargram's time zero (s) as the section hangs it: the stored one, else the one
    its file states, else 0; NaN when the stored one is not a number."""
    value = (dataset.reader_options or {}).get("time_zero")
    if value is None:
        value = (provenance or {}).get("time_zero_file")
    return 0.0 if value is None else _number_or_nan(value)


class _LeftOut(Exception):
    """A radargram that is not in the slice, with the reason in the user's words."""


def _line_values(line: SliceLine, windows, options: SliceOptions):
    """(map position of each trace, one array of window values per window) of one
    radargram. Raises ``_LeftOut`` with the reason, or what reading it raises."""
    read = line.read
    if read.job is None:
        raise _LeftOut(read.error or NO_LINE)
    result = read.result if read.result is not None else run_job(read.job)
    section = result.traces
    if section is None or section.domain != "time":
        raise _LeftOut(NOT_A_TIME_SECTION)
    provenance = result.provenance if isinstance(result.provenance, dict) else {}
    time_zero = _time_zero(read.dataset, provenance)
    if not np.isfinite(time_zero):
        raise _LeftOut(NO_TIME_ZERO)
    skip = min(section.n_samples, _reserved(provenance))
    window = None
    if options.dewow:
        window = options.dewow_window or dewow_window_of(provenance, section, time_zero, skip)
    gain = DisplayGain(dewow_window=window, background="all" if options.background else "")
    values = display_values(section, gain, skip=skip)[:, skip:]
    first = section.first + skip * section.step
    per_window = [window_values(values, first, section.step, time_zero, a, b)
                  for a, b in windows]
    if not any(np.isfinite(v).any() for v in per_window):
        raise _LeftOut(OUTSIDE_RECORD)
    own = read.positions(section.n_traces) if read.positions is not None else None
    if own is not None:             # placed by coordinates: each trace where it was recorded
        return own, per_window
    s = section.x if read.dmap is None else np.asarray(read.dmap(section.x), dtype=np.float64)
    return offset_xy(line.chainage, s, line.offset), per_window


def compute(lines: list[SliceLine], windows, options: SliceOptions,
            progress: Callable[[float], None] | None = None,
            cancelled: Callable[[], bool] | None = None) -> SliceResult:
    """The slices of ``lines`` for each of ``windows`` ((from, to) in seconds after each
    radargram's time zero), on one grid each. ``progress`` is told the share done (0–1) after
    every radargram; ``cancelled`` is asked before each one."""
    windows = [(float(a), float(b)) for a, b in windows]
    out = SliceResult()
    xy, values, dataset_key, profile_key = [], [[] for _ in windows], [], []
    profile_numbers: dict[str, int] = {}
    for i, line in enumerate(lines):
        if cancelled is not None and cancelled():
            out.cancelled = True
            return out
        try:
            line_xy, per_window = _line_values(line, windows, options)
        except _LeftOut as exc:
            out.left_out.append((line.name, str(exc)))
        except Exception as exc:                # noqa: BLE001 - named, the rest is made
            path = line.read.job.path if line.read.job is not None else ""
            out.left_out.append((line.name, plain_error(exc, path) if path else str(exc)))
        else:
            xy.append(line_xy)
            for kept, new in zip(values, per_window):
                kept.append(new)
            dataset_key.append(np.full(len(line_xy), i))
            profile_key.append(np.full(len(line_xy),
                                       profile_numbers.setdefault(line.profile_id,
                                                                  len(profile_numbers))))
            out.used += 1
        if progress is not None:
            progress((i + 1) / len(lines))
    if not xy:
        out.grids = [None for _ in windows]
        return out
    xy = np.concatenate(xy)
    dataset_key, profile_key = np.concatenate(dataset_key), np.concatenate(profile_key)
    for per_line in values:
        v = np.concatenate(per_line)
        if not np.isfinite(v).any():
            out.grids.append(None)
            continue
        if options.level:
            v = levelled(levelled(v, dataset_key), profile_key)
        out.grids.append(bin_grid(xy, v, options.cell, options.fill))
    return out


def time_slices(store, provider, profile_ids, windows, options: SliceOptions | None = None,
                progress=None, cancelled=None) -> SliceResult:
    """``compute`` of what ``prepare`` finds: the slices of the radargrams on
    ``profile_ids`` in the store's CRS, at once (the plugin runs the two apart, in a task)."""
    return compute(prepare(store, provider, profile_ids), windows, options or SliceOptions(),
                   progress, cancelled)
