"""ImpulseRadar radar files (.iprh + .iprb), as the Raptor array saves them (no QGIS/Qt, no
library).

The layout is taken from real files (Raptor-45), not from a manual. A channel is a pair of
files with the same name: the text header ``.iprh`` and the samples ``.iprb``. Either file can
be chosen, the other must lie beside it. An array saves one such pair per channel and swath;
each pair is read on its own, as a radargram of its own.

The header is text, one ``KEY:value`` per line (the first line starts with a byte order mark).
Keys read by name, in any order; others are ignored::

    SAMPLES            samples per trace
    TIMEWINDOW         the recorded time in ns (the sample step is TIMEWINDOW / SAMPLES: the
                       real files' 80.078 ns / 410 samples are 5.12 GHz sampling)
    LAST TRACE         the number of traces (the real files' sizes agree with it exactly)
    ZERO LEVEL         the sample at which time zero lies (counted from 0; the direct wave of
                       the real files peaks 16 to 17 samples after it, in every channel)
    DISTANCE INTERVAL  the distance between traces in m (TRIG SOURCE "wheel")
    ANTENNA            e.g. "450 MHz"
    CHANNELS           the channels of the array
    CH_X_OFFSET        this channel's antenna across the array, in m (the real files' eight
                       channels lie 0.084 m apart from -0.295 to +0.295 m; CH_Y_OFFSET is 0)

The ``.iprb`` file holds the traces one after the other, each of SAMPLES little-endian 16-bit
signed integers. The samples are kept as stored.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np

from ..core.trace_section import TraceSection
from .base import Reader, ReaderResult
from .radar_info import (NANOSECOND, ArrayPlace, RadarInfo, check_position, named_after,
                         partner, provenance_of, trace_x)

SUFFIXES = (".iprb", ".iprh")
_BYTES_PER_SAMPLE = 2
#: sample sizes a file of another size could be written with, told in the refusal
_OTHER_SIZES = (1, 4, 8)


def _pair(path: Path) -> tuple[Path, Path]:
    """``(iprb, iprh)`` for either file of a channel; ValueError when the partner is missing."""
    name = path.name
    if path.suffix.lower() == ".iprh":
        data = partner(path, ".IPRB")
        if data is None:
            raise ValueError(f"{name}: the data file {path.stem}.IPRB is missing beside it.")
        return data, path
    head = partner(path, ".IPRH")
    if head is None:
        raise ValueError(f"{name}: the header file {path.stem}.IPRH is missing beside it.")
    return path, head


def read_header(path: Path) -> dict:
    """The ``KEY:value`` lines of a header file (keys upper case, values stripped)."""
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    out = {}
    for line in text.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            out.setdefault(" ".join(key.split()).upper(), value.strip())
    return out


def _number(head: dict, key: str, name: str, required: bool = True):
    value = head.get(key)
    if value is None or value == "":
        if required:
            raise ValueError(f"{name}: the header file gives no {key.lower()}.")
        return None
    try:
        v = float(value.split()[0].replace(",", "."))
    except (ValueError, IndexError):
        raise ValueError(f"{name}: {key.lower()} is not a number ({value!r}).") from None
    if not math.isfinite(v):
        raise ValueError(f"{name}: {key.lower()} is not a number ({value!r}).")
    return v


def _antenna(text: str) -> tuple[str, float | None]:
    """``(antenna, MHz)`` from the header's antenna ("450 MHz" is "450MHz", 450.0)."""
    text = (text or "").strip()
    found = re.match(r"^(\d+(?:[.,]\d+)?)\s*MHz$", text, re.IGNORECASE)
    if found:
        mhz = float(found.group(1).replace(",", "."))
        return f"{mhz:g}MHz", mhz
    return text, None


def _scan(path: Path) -> tuple[RadarInfo, Path]:
    """``(info, iprb path)``; reads the header file and the size of the data file."""
    data, head_path = _pair(path)
    name, head_name = data.name, head_path.name
    head = read_header(head_path)
    if "SAMPLES" not in head:
        raise ValueError(f"{head_name}: this is not an ImpulseRadar header file (it gives no "
                         "samples per trace).")
    ns = int(_number(head, "SAMPLES", head_name))
    window_ns = _number(head, "TIMEWINDOW", head_name)
    if ns < 1:
        raise ValueError(f"{head_name}: the header file gives no samples per trace.")
    if window_ns <= 0:
        raise ValueError(f"{head_name}: the header file gives no time window.")
    step = window_ns * NANOSECOND / ns

    notes = []
    size = data.stat().st_size
    listed = _number(head, "LAST TRACE", head_name, required=False)
    listed = int(listed) if listed is not None and listed >= 1 else None
    for nbytes in _OTHER_SIZES:
        if listed is not None and size == listed * ns * nbytes:
            raise ValueError(f"{name}: the file holds {nbytes} bytes per sample; Groundwork reads "
                             f"{_BYTES_PER_SAMPLE}-byte ImpulseRadar samples.")
    trace_size = ns * _BYTES_PER_SAMPLE
    n, rest = divmod(size, trace_size)
    if rest:
        raise ValueError(f"{name}: the file's size does not fit whole traces of {ns} samples "
                         f"of {_BYTES_PER_SAMPLE} bytes (it ends {rest} bytes into a trace).")
    if n < 2:
        raise ValueError(f"{name}: the file holds fewer than 2 traces.")
    if listed is not None and listed != n:
        notes.append(f"The header file lists {listed} traces, the data file holds {n}; {n} are "
                     "read.")

    level = _number(head, "ZERO LEVEL", head_name, required=False)
    time_zero = level * step if level is not None and 0 <= level < ns else None
    if time_zero is None and level is not None:
        notes.append(f"The header file gives the zero level {level:g}, which lies outside the "
                     f"{ns} samples; it is not taken as time zero.")

    trace_step = None
    interval = _number(head, "DISTANCE INTERVAL", head_name, required=False)
    trigger = head.get("TRIG SOURCE", "").strip()
    if interval is None or interval <= 0:
        notes.append("The file gives no distance between traces; enter the trace spacing.")
    elif trigger and "wheel" not in trigger.lower():
        notes.append(f"The traces were triggered by \"{trigger}\", not by the wheel; the distance "
                     "interval in the header is not used. Enter the trace spacing.")
    else:
        trace_step = interval

    channels = _number(head, "CHANNELS", head_name, required=False)
    if channels is not None and channels > 1:
        notes.append(f"The file is one channel of an array of {channels:.0f}; it is read as a "
                     "radargram of its own.")
    antenna, mhz = _antenna(head.get("ANTENNA", ""))
    info = RadarInfo(
        n_traces=int(n), n_samples=ns, step=step, window=window_ns * NANOSECOND, first=0.0,
        time_zero=time_zero, velocity=None, dielectric=None, antenna=antenna,
        frequency_mhz=mhz, trace_step=trace_step, start=0.0,
        length=(n - 1) * trace_step if trace_step is not None else None, notes=notes, bits=16)
    return info, data


def inspect(path) -> RadarInfo:
    """What the header file says, with the trace count checked against the data file's size
    (no samples are read)."""
    return _scan(Path(path))[0]


#: the end of an array file's name: "_A03" (the channel token), after the swath's name
_CHANNEL_NAME = re.compile(r"^(.+?)[_\-. ][A-Za-z]{1,2}(\d{1,3})$")
SIDE_NOTE = ("The ImpulseRadar files give each antenna's distance across the array but not "
             "which side is positive. Groundwork takes positive as left of the direction of "
             "travel: check it against a known feature.")


def array_place(path) -> ArrayPlace | None:
    """Which channel of which swath the file is, when its header says it is one channel of an
    array (CHANNELS above 1): the channel and the swath from the end of the file's name
    ("Line_001_A03": channel 3 of "Line_001"; the header holds no channel number), the offset
    from CH_X_OFFSET. None for a file that is no array channel or whose name has no such end.

    The sign: the header does not say which side CH_X_OFFSET counts to, and the files seen
    have no positions to compare with. The value is taken as stated (positive: left), and the
    place carries a note saying so."""
    data, head_path = _pair(Path(path))
    head = read_header(head_path)
    channels = _number(head, "CHANNELS", head_path.name, required=False)
    found = _CHANNEL_NAME.match(data.stem)
    if channels is None or channels < 2 or found is None:
        return None
    offset = _number(head, "CH_X_OFFSET", head_path.name, required=False)
    return ArrayPlace(found.group(1), int(found.group(2)),
                      None if offset is None else round(offset, 4),
                      SIDE_NOTE if offset is not None else "")


def sample_traces(path, limit: int = 2000) -> TraceSection:
    """Every k-th trace of the channel (at most ``limit``, the stride ``first_arrival``
    takes), for an estimate of time zero without keeping the whole file; ``x`` is each trace's
    index."""
    info, data = _scan(Path(path))
    k = max(1, math.ceil(info.n_traces / max(1, int(limit))))
    mm = np.memmap(data, dtype="<i2", mode="r", shape=(info.n_traces, info.n_samples))
    try:
        samples = np.array(mm[::k], dtype=np.int16)
    finally:
        del mm                                  # the file is closed again
    return TraceSection(samples, np.arange(0, info.n_traces, k), info.first, info.step, "time")


class ImpulseRadarReader(Reader):
    name = "impulseradar"
    label = "ImpulseRadar (.iprb + .iprh)"

    def companions(self, path: Path, options: dict) -> list[Path]:
        """The other file of the channel: either file is read with its partner."""
        path = Path(path)
        other = partner(path, ".IPRB" if path.suffix.lower() == ".iprh" else ".IPRH")
        return [] if other is None else [other]

    def sniff(self, path: Path) -> bool:
        """By the name alone (.iprb or .iprh); no file is opened."""
        try:
            return Path(path).suffix.lower() in SUFFIXES
        except Exception:
            return False

    def default_name(self, path: Path) -> str:
        """The channel file's name followed by the antenna the header file names: "Line_A01
        (450MHz)"."""
        _data, head_path = _pair(Path(path))
        return named_after(path, _antenna(read_header(head_path).get("ANTENNA", ""))[0])

    def read(self, path: Path, **options) -> ReaderResult:
        """Either file of the channel. Options: ``position`` ("file", the default | "spacing" |
        "table"), ``spacing`` and, for "table", the coordinate file with ``xy_to_distance``."""
        path = Path(path)
        check_position(options, path.name)
        info, data = _scan(path)
        provenance = provenance_of(self.name, data.name, info)
        file_x = None
        if info.trace_step is not None:
            file_x = info.start + np.arange(info.n_traces, dtype=np.float64) * info.trace_step
        x = trace_x(path, options, file_x, info.n_traces, provenance)
        traces = np.fromfile(data, dtype="<i2", count=info.n_traces * info.n_samples)
        amplitudes = np.ascontiguousarray(traces.reshape(info.n_traces, info.n_samples),
                                          dtype=np.int16)
        section = TraceSection(amplitudes, x, info.first, info.step, "time",
                               numbers=np.arange(1, info.n_traces + 1))
        return ReaderResult(None, "depth", provenance, traces=section)
