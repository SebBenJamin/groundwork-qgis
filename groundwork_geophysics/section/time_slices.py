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

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from ..core.dataset_types import is_radar_kind
from ..core.time_slice import (ENVELOPE_MARGIN, SliceGrid, bin_grid, dominant_frequency,
                               envelope, levelled, offered_radius, offset_xy, running_levelled,
                               weighted_grid, window_samples, window_values)
from ..core.trace_section import DisplayGain, display_columns, display_values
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
    ``level`` (radargrams, then profiles, brought to one median).

    ``gridding``: "cells" each cell the mean of the traces in it (and ``fill``), "weighted"
    the weighted mean of the traces within ``radius`` metres (``core.time_slice
    .weighted_grid``; None: ``offered_radius`` of the traces at hand). ``measure``: what is
    taken of each trace in the window (``core.time_slice.MEASURES``). ``running``: after
    the levelling, each radargram brought to its profile's level place by place, over
    ``running_length`` metres along the line (``core.time_slice.running_levelled``). The
    defaults give the slices as they always were."""
    cell: float = 0.05
    fill: int = 2
    dewow: bool = True
    dewow_window: float | None = None
    background: bool = True
    level: bool = True
    gridding: str = "cells"
    radius: float | None = None
    measure: str = "mean"
    running: bool = False
    running_length: float = 10.0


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
    in the slices; ``used``: how many are; ``cancelled``: stopped before the end (no grids);
    ``radius``: the radius (m) the weighted gridding used, None for the cells' way."""
    grids: list = field(default_factory=list)
    left_out: list = field(default_factory=list)
    used: int = 0
    cancelled: bool = False
    radius: float | None = None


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


def dewow_window_of(provenance: dict, section, time_zero: float, skip: int = 0,
                    kept_in: Path | None = None) -> float:
    """The dewow window (s) that fits a radargram: ``DEWOW_PERIODS`` periods of its antenna's
    frequency as the file states it, else of the dominant frequency of its traces after time
    zero; else ``DEWOW_SHARE`` of the recorded time. ``kept_in``: the radargram's remembered
    read (``ReadJob.cache_file``): the dominant frequency is measured once for it and its
    time zero and kept beside it (``_kept_frequency``)."""
    f = _antenna_mhz((provenance or {}).get("frequency_mhz"))
    if f is not None:
        return DEWOW_PERIODS / (f * 1e6)
    key = None if kept_in is None else \
        f"{Path(kept_in).stem}|{float(time_zero)!r}|{int(skip)}"
    found, measured = (False, None) if key is None else _kept_frequency(Path(kept_in).parent,
                                                                         key)
    if not found:
        try:
            measured = _measured_frequency(section, time_zero, skip)
        except Exception:                       # noqa: BLE001 - a spectrum that gives nothing
            measured = None                     # (not kept: next time it is tried again)
        else:
            if key is not None:
                _keep_frequency(Path(kept_in).parent, key, measured)
    if measured:
        return DEWOW_PERIODS / measured
    window = _number_or_nan((provenance or {}).get("window"))
    if not (np.isfinite(window) and window > 0):
        window = section.n_samples * section.step
    return window * DEWOW_SHARE


def _measured_frequency(section, time_zero: float, skip: int) -> float | None:
    """The dominant frequency (Hz) of the radargram's traces after time zero; None when its
    spectrum has no peak. What measuring raises (a lack of memory) is raised."""
    start = int(np.clip(np.ceil((time_zero - section.first) / section.step), skip,
                        section.n_samples))
    return dominant_frequency(section.amplitudes[:, skip:], section.step, start - skip)


#: the format of the dominant frequencies kept in the cache folder (``FREQUENCIES_FILE``): a
#: file of another format is not used. It MUST be raised whenever what that file holds
#: changes or the frequency is measured differently (``core.time_slice.dominant_frequency``,
#: ``_measured_frequency``): the frequencies are keyed by the remembered read
#: (``core.read_cache.READ_FORMAT``), not by the plugin's version
FREQUENCY_FORMAT = 2                    # 2: measured on the reflections (half before)
FREQUENCIES_FILE = "dewow_frequencies.json"
_frequency_lock = threading.Lock()
#: cache folder -> {key: Hz or None} read from its file and measured since (this session)
_frequencies: dict[Path, dict] = {}
#: cache folders with frequencies not written yet (``save_frequencies``)
_frequencies_new: set[Path] = set()


def _known_frequencies(folder: Path) -> dict:
    """The frequencies kept in ``folder`` (``_frequency_lock`` held)."""
    known = _frequencies.get(folder)
    if known is None:
        known = {}
        try:
            kept = json.loads((folder / FREQUENCIES_FILE).read_text(encoding="utf-8"))
            if kept.get("format") == FREQUENCY_FORMAT:
                for key, hz in dict(kept.get("frequencies") or {}).items():
                    if hz is None or isinstance(hz, float):
                        known[str(key)] = hz
        except (OSError, ValueError, TypeError, AttributeError):
            pass                                # none kept, or not readable: measured again
        _frequencies[folder] = known
    return known


def _kept_frequency(folder: Path, key: str) -> tuple[bool, float | None]:
    """(whether it is known, the dominant frequency) of ``key`` in ``folder``."""
    with _frequency_lock:
        known = _known_frequencies(folder)
        return key in known, known.get(key)


def _keep_frequency(folder: Path, key: str, hz: float | None) -> None:
    with _frequency_lock:
        _known_frequencies(folder)[key] = None if hz is None else float(hz)
        _frequencies_new.add(folder)


def save_frequencies() -> None:
    """Write the frequencies measured since the last time beside the remembered reads (any
    thread; whole or not at all; a folder that cannot be written: measured again)."""
    with _frequency_lock:
        folders = list(_frequencies_new)
        _frequencies_new.clear()
        for folder in folders:
            target = folder / FREQUENCIES_FILE
            part = target.with_name(f"{target.name}.{os.getpid()}-{threading.get_ident()}.part")
            try:
                folder.mkdir(parents=True, exist_ok=True)
                part.write_text(json.dumps({"format": FREQUENCY_FORMAT,
                                            "frequencies": _frequencies[folder]}),
                                encoding="utf-8")
                os.replace(part, target)
            except OSError:
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass


#: the dominant frequencies kept for the radargrams agree when at least this share of them
#: lies within ``_AGREE`` (a factor) of their median
_AGREE_SHARE, _AGREE = 2 / 3, 1.5
#: and are worth a statement when at least this many radargrams have one
_AGREE_LEAST = 3


def known_frequency(store, profiles: list[RadarProfile]) -> float | None:
    """The dominant frequency (Hz) of the radargrams of ``profiles`` as it was measured
    already and kept beside their remembered reads (nothing is read or measured here): the
    median of theirs, when at least three have one (or all, when there are fewer) and they
    agree (two thirds within a factor 1.5 of it; a radargram whose spectrum showed no peak
    does not agree). None otherwise: then nothing is said about it."""
    from .data import cache_folder
    try:
        with _frequency_lock:
            kept = dict(_known_frequencies(cache_folder(store)))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if not kept:
        return None
    by_dataset: dict[str, list] = {}
    for key, hz in kept.items():
        by_dataset.setdefault(key.split("|", 1)[0].rsplit("-", 1)[0], []).append(hz)
    ids = [d.id for p in profiles for d in p.datasets]
    found = []
    for i in ids:
        values = by_dataset.get(i)
        if values:
            numbers = [v for v in values if v]
            found.append(float(np.median(numbers)) if numbers else None)
    if not found or len(found) < min(_AGREE_LEAST, len(ids)):
        return None
    numbers = [v for v in found if v]
    if not numbers:
        return None
    median = float(np.median(numbers))
    agree = sum(1 for v in numbers if median / _AGREE <= v <= median * _AGREE)
    return median if agree >= _AGREE_SHARE * len(found) else None


def dewow_is_measured(profiles: list[RadarProfile]) -> bool:
    """Whether ``suggested_dewow`` reads a radargram for its suggestion: none of the
    radargrams of ``profiles`` states its antenna's frequency."""
    return {_antenna_mhz((d.provenance or {}).get("frequency_mhz"))
            for p in profiles for d in p.datasets} == {None}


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
        window = dewow_window_of(result.provenance, section, time_zero,
                                 _reserved(result.provenance), read.job.cache_file)
        save_frequencies()
        return window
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
    """(map position of each trace, one array of window values per window, the distance of
    each trace along its profile) of one radargram. Raises ``_LeftOut`` with the reason, or
    what reading it raises."""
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
        window = options.dewow_window or dewow_window_of(provenance, section, time_zero, skip,
                                                         read.job.cache_file)
    gain = DisplayGain(dewow_window=window, background="all" if options.background else "")
    first = section.first + skip * section.step
    per_window = _window_values(section, gain, skip, first, time_zero, windows,
                                options.measure)
    if not any(np.isfinite(v).any() for v in per_window):
        raise _LeftOut(OUTSIDE_RECORD)
    # the positions kept with the read: the file's headers are not read again
    own = read.positions(section.n_traces, result.positions) if read.positions is not None \
        else None
    s = section.x if read.dmap is None else np.asarray(read.dmap(section.x), dtype=np.float64)
    if own is not None:             # placed by coordinates: each trace where it was recorded
        return own, per_window, s
    return offset_xy(line.chainage, s, line.offset), per_window, s


def _window_values(section, gain: DisplayGain, skip: int, first: float, time_zero: float,
                   windows, measure: str = "mean") -> list:
    """One array of window values per window of the radargram's traces filtered by ``gain``:
    only the samples the windows hold are filtered (``display_columns``, the same values as
    the filters over the whole record), all of them when the filters cannot work on a part.
    ``measure``: what is taken of each trace (``core.time_slice.MEASURES``); the envelope
    is taken over the windows and ``ENVELOPE_MARGIN`` samples (or the windows' span) on
    either side."""
    ns = section.n_samples - skip
    spans = [window_samples(ns, first, section.step, time_zero, a, b) for a, b in windows]
    spans = [(lo, hi) for lo, hi in spans if hi > lo]
    if not spans:
        return [np.full(section.n_traces, np.nan) for _ in windows]
    lo, hi = min(s[0] for s in spans), max(s[1] for s in spans)
    if measure == "envelope":                   # the envelope needs the wavelets around
        margin = max(ENVELOPE_MARGIN, hi - lo)
        lo, hi = max(0, lo - margin), min(ns, hi + margin)
    values = display_columns(section, gain, lo, hi, skip=skip)
    if values is None:
        values, lo = display_values(section, gain, skip=skip)[:, skip:], 0
    if measure == "envelope":
        values = envelope(values)
    return [window_values(values, first, section.step, time_zero, a, b, start=lo, n=ns,
                          measure=measure) for a, b in windows]


def compute(lines: list[SliceLine], windows, options: SliceOptions,
            progress: Callable[[float], None] | None = None,
            cancelled: Callable[[], bool] | None = None) -> SliceResult:
    """The slices of ``lines`` for each of ``windows`` ((from, to) in seconds after each
    radargram's time zero), on one grid each. ``progress`` is told the share done (0–1) after
    every radargram; ``cancelled`` is asked before each one."""
    windows = [(float(a), float(b)) for a, b in windows]
    out = SliceResult()
    xy, values, dataset_key, profile_key, along = [], [[] for _ in windows], [], [], []
    profile_numbers: dict[str, int] = {}
    try:
        for i, line in enumerate(lines):
            if cancelled is not None and cancelled():
                out.cancelled = True
                return out
            try:
                got = _line_values(line, windows, options)
            except Exception as exc:            # noqa: BLE001 - named, the rest is made
                got = exc
            _take(out, line, got, i, xy, values, dataset_key, profile_key, profile_numbers,
                  along)
            if progress is not None:
                progress((i + 1) / len(lines))
    finally:
        save_frequencies()                      # the dewow windows measured: kept
    if not xy:
        out.grids = [None for _ in windows]
        return out
    xy = np.concatenate(xy)
    dataset_key, profile_key = np.concatenate(dataset_key), np.concatenate(profile_key)
    along = np.concatenate(along)
    if options.gridding == "weighted":
        out.radius = options.radius if options.radius else offered_radius(xy, dataset_key)
    for per_line in values:
        v = np.concatenate(per_line)
        if not np.isfinite(v).any():
            out.grids.append(None)
            continue
        if options.level:
            v = levelled(levelled(v, dataset_key), profile_key)
        if options.running:
            v = running_levelled(v, dataset_key, profile_key, along, options.running_length)
        out.grids.append(weighted_grid(xy, v, options.cell, out.radius) if out.radius
                         else bin_grid(xy, v, options.cell, options.fill))
    return out


def _take(out: SliceResult, line: SliceLine, got, i: int, xy, values, dataset_key,
          profile_key, profile_numbers, along) -> None:
    """One radargram's values into the lists of ``compute`` (its order), or its reason into
    ``left_out``."""
    if isinstance(got, _LeftOut):
        out.left_out.append((line.name, str(got)))
    elif isinstance(got, Exception):
        path = line.read.job.path if line.read.job is not None else ""
        out.left_out.append((line.name, plain_error(got, path) if path else str(got)))
    else:
        line_xy, per_window, s = got
        xy.append(line_xy)
        along.append(np.asarray(s, dtype=np.float64))
        for kept, new in zip(values, per_window):
            kept.append(new)
        dataset_key.append(np.full(len(line_xy), i))
        profile_key.append(np.full(len(line_xy),
                                   profile_numbers.setdefault(line.profile_id,
                                                              len(profile_numbers))))
        out.used += 1


def time_slices(store, provider, profile_ids, windows, options: SliceOptions | None = None,
                progress=None, cancelled=None) -> SliceResult:
    """``compute`` of what ``prepare`` finds: the slices of the radargrams on
    ``profile_ids`` in the store's CRS, at once (the plugin runs the two apart, in a task)."""
    return compute(prepare(store, provider, profile_ids), windows, options or SliceOptions(),
                   progress, cancelled)
