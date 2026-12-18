"""Radargrams delivered as SEG-Y, read through the library segyio (no QGIS/Qt).

SEG-Y holds seismic sections and radargrams alike; nothing in the standard says which. A file
counts as radar here by its content: its text header names radar (GPR, georadar, radar, a
radar program), or names its sample interval in picoseconds or nanoseconds, or a text file of
the same name beside it states the sample interval or the time window in ns or ps. Any other
SEG-Y file is a seismic section (``segy``); the user's choice of method can say otherwise.

The same machinery as the seismic reader (``segy``: segyio opens the file, the text header is
decoded there); what differs for radar:

- **The sample interval.** The binary header's field is meant in microseconds, which no radar
  interval fits. Exporters write it in picoseconds (Kontur Examiner, which says so in its text
  header), in tenths of a picosecond (MultichannelGPR: 967 for 0.0967 ns) or in nanoseconds.
  The reading is taken from what the file says (its text header, or the text file beside it);
  when nothing says, from the reading that gives a radar time window; the user can choose
  another (``interval_unit``) and the one used is always shown.
- **Positions.** Per trace, the first header pair (CDP, source, group X/Y) that is filled and
  changes along the traces, with the coordinate scalar applied, as "the file's own trace
  positions" (``position`` "gps", the radar readers' word for positions in the file); their
  CRS is the one the text header names (an EPSG code, a UTM zone), else asked. Repeated and
  missing fixes are kept as they are: no trace is dropped, merged or moved in order. A pair
  with one coordinate fixed and the other running from 0 is a distance along the line
  (MultichannelGPR's CDP X) and gives "Distance in the file". Elevations are read for the
  note only (never used to hang the radargram).
- **Channels.** A file whose in-line (or cross-line) numbers take a few values while the
  other varies holds every channel of a swath (Kontur: in-line = channel, cross-line = scan).
  Each channel is a radargram of its own, read from the one file by its traces' indices
  (``channel`` option, the header number); nothing is split into new files. A file with one
  channel whose name ends in a channel token ("…_C8") is one channel of a swath of files.
"""
from __future__ import annotations

import math
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..core.trace_section import TraceSection
from . import segy as _segy
from .base import Reader, ReaderResult
from .radar_info import (INTERVAL_UNITS, ArrayPlace, RadarInfo, SampleInterval, check_position,
                         partner, provenance_of, radar_source, split_source, trace_x)

SUFFIXES = _segy.SUFFIXES
#: the readings tried, in this order, when nothing states the unit
_TRIED = ("ps", "0.1ps", "ns")
#: s: a time window in this range is what a radar records (from 10 ns, a shallow
#: high-frequency array, to 600 ns, a 100 MHz antenna)
_USUAL_WINDOW = (10e-9, 600e-9)
#: s: and in this range it is at least possible (2 ns to 5 us)
_POSSIBLE_WINDOW = (2e-9, 5e-6)
#: an interval or window stated beside the file matches a reading within this share
_MATCH = 0.03
#: in-line or cross-line numbers that take more values than this are no channels of an
#: array but a 3D volume
MAX_CHANNELS = 64
#: bytes: a text file beside the SEG-Y file is read when it is no larger than this
_SIDE_SIZE = 64 * 1024
_FIELD_WORDS = {"cdp": "CDP X/Y", "source": "source X/Y", "group": "group (receiver) X/Y"}
_CHANNEL_WORDS = {"inline": "in-line", "crossline": "cross-line"}
#: a text header that names radar
_RADAR_WORDS = re.compile(r"(?i)(gpr\b|\bgeo-?radar|\bground[- ]penetrating|\bradar(gram)?s?\b)")
#: a text header line that names the sample interval's unit
_UNIT_LINE = re.compile(r"(?i)sampl\w*\s+interval\w*\b.*?\b(picoseconds?|nanoseconds?|ps|ns)\b")
#: a line of the text file beside the file: the sample interval, or the time window, in ns/ps
_SIDE_STEP = re.compile(r"(?i)^\s*(?:dt|sample\s*interval|sampling\s*interval|time\s*step)"
                        r"\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(ns|ps)\b")
_SIDE_WINDOW = re.compile(r"(?i)^\s*(?:time\s*window|tw|window|time\s*range)"
                          r"\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(ns|ps)\b")
_MHZ = re.compile(r"(?i)\b(\d{2,4}(?:\.\d+)?)\s*MHz\b")
_EPSG = re.compile(r"(?i)\bEPSG\s*[:=]?\s*(\d{4,5})\b")
_UTM = re.compile(r"(?i)\bUTM\b\D{0,12}?(\d{1,2})\s*([NS])(?:\b|orth|outh)")
_ETRS = re.compile(r"(?i)ETRS\s*-?\s*89")
#: the end of a channel file's name: "Duve_009_C8", "Line_ch3" (channel 8, 3 of the swath)
_CHANNEL_NAME = re.compile(r"^(.+?)[_\-. ]?(?:ch|c|a)(\d{1,3})$", re.IGNORECASE)
ONE_FILE_NOTE = ("All channels of a pass are in one SEG-Y file: each channel becomes a radargram "
                 "of its own, read from that file; the file is not split.")
GROUPED_NOTE = ("The SEG-Y files are grouped as one swath by their number of traces and samples, "
                "their sample interval and the end of their names (the channel).")
NO_DISTANCE = "The file holds no distances along the line."
#: bits per sample of the SEG-Y sample formats
_BITS = {1: 32, 2: 32, 3: 16, 5: 32, 8: 8}


@dataclass(frozen=True)
class Evidence:
    """What says that a SEG-Y file is radar, without segyio: ``said`` (the words), ``unit``
    (the text header names the sample interval's unit), ``side`` (the text file beside it)
    with the interval or window it states (s)."""
    said: str = ""
    unit: str | None = None
    side: str = ""
    side_step: float | None = None
    side_window: float | None = None

    @property
    def radar(self) -> bool:
        return bool(self.said)


@dataclass
class _Heads:
    """The headers of a file (no samples), as segyio gives them."""
    n: int
    n_samples: int
    raw_dt: float
    delay: float
    endian: str
    sample_format: int
    text: str
    coords: dict = field(default_factory=dict)       # field -> (n, 2), scalar applied
    flat: tuple = ()                                  # fields with one coordinate fixed
    scalar: int = 1
    geographic: bool = False
    elevation: np.ndarray | None = None               # m, scalar applied; None when empty
    lines: dict = field(default_factory=dict)         # "inline"/"crossline" -> (n,) ints
    channel_field: str | None = None
    channels: tuple = ()


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def _side_file(path: Path) -> Path | None:
    side = partner(path, ".txt")
    try:
        return side if side is not None and side.stat().st_size <= _SIDE_SIZE else None
    except OSError:
        return None


def evidence(path) -> Evidence:
    """What the text header (and a text file of the same name beside the file) says about
    radar; no library. An empty ``Evidence`` for a file that says nothing of it or cannot be
    read."""
    path = split_source(path)[0]
    try:
        with path.open("rb") as fh:
            text = _segy.decode_text(fh.read(3200))
    except OSError:
        return Evidence()
    said, unit = "", None
    found = _RADAR_WORDS.search(text)
    if found:
        said = "the text header names " + found.group(0).strip()
    for line in text.splitlines():
        m = _UNIT_LINE.search(line)
        if m:
            unit = "ps" if m.group(1).lower().startswith("p") else "ns"
            said = said or f"the text header gives the sample interval in {m.group(1).lower()}"
            break
    side, step, window = _side_file(path), None, None
    if side is not None:
        try:
            lines = side.read_text(encoding="latin-1").splitlines()
        except OSError:
            lines = []
        for line in lines:
            m = _SIDE_STEP.match(line)
            if m and step is None:
                step = _number(m.group(1)) * (1e-12 if m.group(2).lower() == "ps" else 1e-9)
            m = _SIDE_WINDOW.match(line)
            if m and window is None:
                window = _number(m.group(1)) * (1e-12 if m.group(2).lower() == "ps" else 1e-9)
        if step is not None or window is not None:
            said = said or f"{side.name} beside it gives radar times"
    return Evidence(said, unit, side.name if side is not None and (step or window) else "",
                    step, window)


def is_radar(path) -> bool:
    """Whether a SEG-Y file says it holds radar (``evidence``)."""
    return evidence(path).radar


def sample_interval(raw: float, n_samples: int, said: Evidence,
                    unit: str | None = None) -> SampleInterval:
    """How the sample interval field (``raw``) is read: the user's ``unit``; else the unit
    the text header names; else the one that gives the interval or window the text file
    beside it states; else the first reading (picoseconds, tenths of a picosecond,
    nanoseconds) that gives a usual radar time window, then a possible one, else
    picoseconds."""
    if unit in INTERVAL_UNITS:
        return SampleInterval(raw, unit, "chosen")
    if said.unit is not None:
        return SampleInterval(raw, said.unit, "text")
    if raw > 0 and (said.side_step or said.side_window):
        for u in _TRIED:
            step = raw * INTERVAL_UNITS[u]
            if said.side_step and abs(step - said.side_step) <= _MATCH * said.side_step:
                return SampleInterval(raw, u, "side", said.side, said.side_step)
            if said.side_window and \
                    abs(step * n_samples - said.side_window) <= _MATCH * said.side_window:
                return SampleInterval(raw, u, "side", said.side, None)
    for low, high in (_USUAL_WINDOW, _POSSIBLE_WINDOW):
        for u in _TRIED:
            if low <= raw * INTERVAL_UNITS[u] * n_samples <= high:
                return SampleInterval(raw, u, "window")
    return SampleInterval(raw, "ps", "window")


def stated_crs(text: str) -> str:
    """The CRS the text header names: an EPSG code, else a UTM zone (WGS84, or ETRS89 when
    the header names it); "" when it names none."""
    m = _EPSG.search(text)
    if m:
        return f"EPSG:{int(m.group(1))}"
    m = _UTM.search(text)
    if m and 1 <= int(m.group(1)) <= 60:
        zone, south = int(m.group(1)), m.group(2).upper() == "S"
        if _ETRS.search(text) and not south and 28 <= zone <= 38:
            return f"EPSG:{25800 + zone}"
        return f"EPSG:{(32700 if south else 32600) + zone}"
    return ""


#: the headers of the files read last, by (path, size, modification time): enough for the
#: channel files of a few swaths chosen at once, each of which Add Data asks several times
_CACHE: OrderedDict = OrderedDict()
_CACHE_SIZE = 128
_LOCK = threading.Lock()


def _heads(path: Path) -> _Heads:
    """The headers of the SEG-Y file ``path`` (cached while the file is unchanged)."""
    path = Path(path)
    stat = path.stat()
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    segyio = _segy._segyio()
    f, endian = _segy._open(segyio, path)
    with f:
        heads = _scan(segyio, f, path, endian)
    with _LOCK:
        _CACHE[key] = heads
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return heads


def _scan(segyio, f, path: Path, endian: str, until=None) -> _Heads:
    """The headers of the open file ``f``. ``until(heads)``: only what the positions need
    (``_position_heads``): no delay and no elevations, and the position fields only up to
    the first one ``until`` takes (the fields are read column by column, each a pass over
    the file)."""
    tf = segyio.TraceField

    def column(name):
        return np.asarray(f.attributes(getattr(tf, name))[:]).reshape(-1)

    def first(name):
        """The field of the first trace alone (a column is a pass over the whole file)."""
        return np.asarray(f.attributes(getattr(tf, name))[0]).reshape(-1)[0]

    n = int(f.tracecount)
    with path.open("rb") as fh:
        text = _segy.decode_text(fh.read(3200))
    heads = _Heads(n=n, n_samples=len(f.samples),
                   raw_dt=float(segyio.tools.dt(f, fallback_dt=0.0)),
                   delay=float(first("DelayRecordingTime")) if n and until is None
                   else 0.0, endian=endian,
                   sample_format=int(f.bin[segyio.BinField.Format]), text=text)
    if not n:
        return heads
    heads.lines = {"inline": column("INLINE_3D"), "crossline": column("CROSSLINE_3D")}
    counts = {k: len(np.unique(v)) for k, v in heads.lines.items()}
    for key, other in (("inline", "crossline"), ("crossline", "inline")):
        if 2 <= counts[key] <= MAX_CHANNELS and counts[other] > counts[key] and \
                (heads.channel_field is None or counts[key] < counts[heads.channel_field]):
            heads.channel_field = key
    if heads.channel_field is not None:
        heads.channels = tuple(int(v) for v in np.unique(heads.lines[heads.channel_field]))
    scalars = column("SourceGroupScalar")
    scalar = _powers(scalars)
    heads.scalar = int(scalars[0])
    units = int(first("CoordinateUnits"))
    heads.geographic = units in (2, 3)
    flat = []
    if units != 4:                                       # packed DMS: no positions
        for name in _segy.POSITION_FIELDS:
            raw = np.column_stack([column(_segy._XY[name][0]), column(_segy._XY[name][1])])
            if not raw.any() or len(np.unique(raw, axis=0)) < 2:
                continue
            if len(np.unique(raw[:, 0])) < 2 or len(np.unique(raw[:, 1])) < 2:
                flat.append(name)
            xy = _segy._scaled(raw, scalar[:, None])
            heads.coords[name] = xy / 3600.0 if units == 2 else xy
            heads.flat = tuple(flat)
            if until is not None and until(heads):
                return heads
    heads.flat = tuple(flat)
    if until is not None:
        return heads
    elevation = column("SourceSurfaceElevation")
    if not elevation.any():
        elevation = column("ReceiverGroupElevation")
    if elevation.any():
        heads.elevation = _segy._scaled(elevation, _powers(column("ElevationScalar")))
    return heads


def _powers(scalar: np.ndarray) -> np.ndarray:
    """A coordinate or elevation scalar as SEG-Y means it. The standard's values are 1, 10,
    100, 1000 and 10000 (negative: divide); a scalar of 2 to 9 is none of them and is an
    exponent of ten (MultichannelGPR writes -2 for positions in centimetres)."""
    s = np.asarray(scalar, dtype=np.int64)
    size = np.abs(s)
    return np.where((size >= 2) & (size <= 9), np.sign(s) * 10 ** size, s)


def _scalar_words(scalar: int) -> str:
    """"coordinate scalar -100", or for an exponent "coordinate scalar -2, read as 1/100"."""
    size = abs(int(scalar))
    if 2 <= size <= 9:
        factor = 10 ** size
        return (f"coordinate scalar {scalar}, read as "
                + (f"1/{factor}" if scalar < 0 else f"×{factor}"))
    return f"coordinate scalar {scalar}"


def _volume(heads: _Heads) -> tuple[int, int] | None:
    """``(in-lines, cross-lines)`` when the file is a 3D volume: both numbers vary, neither
    as few as the channels of an array, and their pairs fill at least half of the grid they
    span (a file that numbers its traces in both fields is no volume); else None."""
    if heads.channel_field is not None or not heads.lines:
        return None
    il, xl = heads.lines["inline"], heads.lines["crossline"]
    counts = len(np.unique(il)), len(np.unique(xl))
    if min(counts) < 2:
        return None
    pairs = len(np.unique(np.column_stack([il, xl]), axis=0))
    return counts if pairs >= 0.5 * counts[0] * counts[1] else None


def channel_sources(path) -> list[str]:
    """One radar source per channel when the file holds the channels of a swath
    ("<path>|channel=3"), else ``[path]``. Never raises: a file that cannot be read is
    given back as it is (its read says why)."""
    try:
        heads = _heads(split_source(path)[0])
    except Exception:                                    # noqa: BLE001 - said on reading
        return [str(path)]
    if heads.channel_field is None or "channel" in split_source(path)[1]:
        return [str(path)]
    return [radar_source(path, {"channel": c}) for c in heads.channels]


def _indices(heads: _Heads, channel, name: str) -> np.ndarray:
    """The trace indices of ``channel`` (all traces for a file of one channel)."""
    if heads.channel_field is None:
        if channel is not None:
            raise ValueError(f"{name}: the file holds one channel; channel {channel} is not in "
                             "it.")
        return np.arange(heads.n)
    if channel is None:
        raise ValueError(f"{name}: the file holds {len(heads.channels)} channels; choose one "
                         "(add the file again).")
    idx = np.flatnonzero(heads.lines[heads.channel_field] == int(channel))
    if not idx.size:
        raise ValueError(f"{name}: channel {channel} is not in the file (its "
                         f"{_CHANNEL_WORDS[heads.channel_field]} numbers are "
                         f"{heads.channels[0]} to {heads.channels[-1]}).")
    return idx


def _position_field(heads: _Heads, idx: np.ndarray) -> str | None:
    """The first header pair that is not a distance along the line (one coordinate 0
    throughout) and changes over the traces ``idx``."""
    for name in _segy.POSITION_FIELDS:
        xy = heads.coords.get(name)
        if xy is None or (name in heads.flat and not np.all(xy, axis=0).all()):
            continue
        if len(np.unique(xy[idx], axis=0)) >= 2:
            return name
    return None


def _distances(heads: _Heads, idx: np.ndarray) -> np.ndarray | None:
    """Distances along the line from a header pair whose Y is 0 throughout and whose X runs
    up from about 0 (MultichannelGPR's CDP X, in m once scaled); None when no pair is one."""
    for name in heads.flat:
        xy = heads.coords[name][idx]
        x = xy[:, 0]
        if np.any(xy[:, 1] != 0) or x.size < 2 or np.any(np.diff(x) < 0) or x[-1] <= x[0]:
            continue
        if abs(x[0]) <= max(1.0, 0.01 * (x[-1] - x[0])):
            return x.astype(np.float64)
    return None


@dataclass
class _Read:
    """A channel of a file as the headers give it."""
    info: RadarInfo
    file: Path
    idx: np.ndarray
    heads: _Heads
    channel: int | None
    field: str | None
    distances: np.ndarray | None


def _look(source, unit: str | None = None) -> _Read:
    file, named = split_source(source)
    unit = unit or named.get("interval_unit")
    channel = named.get("channel")
    heads = _heads(file)
    name = file.name
    if heads.n < 2:
        raise ValueError(f"{name}: the file holds fewer than 2 traces.")
    if heads.raw_dt <= 0:
        raise ValueError(f"{name}: the file gives no sample interval.")
    grid = _volume(heads)
    if grid is not None:
        raise ValueError(f"{name}: this is a 3D volume ({grid[0]} in-lines × {grid[1]} "
                         "cross-lines). Groundwork shows radargrams along lines and the "
                         "channels of a swath.")
    idx = _indices(heads, channel, name)
    said = evidence(file)
    interval = sample_interval(heads.raw_dt, heads.n_samples, said, unit)
    step = interval.step
    notes = []
    if heads.delay:
        notes.append(f"The trace headers give a delay of {heads.delay:g}; it is not applied: "
                     "the first sample is time 0.")
    pos_field = _position_field(heads, idx)
    positions, crs = {}, None
    if pos_field is not None:
        xy = heads.coords[pos_field][idx]
        positions = {"gps": (tuple(map(float, xy[0])), tuple(map(float, xy[-1])))}
        crs = "EPSG:4326" if heads.geographic else stated_crs(heads.text)
    distances = _distances(heads, idx)
    trace_step = (float(distances[-1] - distances[0]) / (distances.size - 1)
                  if distances is not None else None)
    mhz = _MHZ.search(heads.text)
    antenna = f"{float(mhz.group(1)):g}MHz" if mhz else ""
    n = int(idx.size)
    info = RadarInfo(
        n_traces=n, n_samples=heads.n_samples, step=step, window=step * heads.n_samples,
        first=0.0, time_zero=None, velocity=None, dielectric=None, antenna=antenna,
        frequency_mhz=float(mhz.group(1)) if mhz else None, trace_step=trace_step,
        start=float(distances[0]) if distances is not None else 0.0,
        length=float(distances[-1] - distances[0]) if distances is not None else None,
        positions=positions, notes=notes, bits=_BITS.get(heads.sample_format, 32),
        interval=interval, positions_crs=crs,
        positions_from=(f"{_FIELD_WORDS[pos_field]} fields ({_scalar_words(heads.scalar)})"
                        if pos_field else ""),
        no_distance=NO_DISTANCE)
    return _Read(info, file, idx, heads, channel, pos_field, distances)


def inspect(source, interval_unit: str | None = None) -> RadarInfo:
    """What the headers say about the radar source (a file, or one channel of it); no samples
    are read. ``interval_unit``: the reading of the sample interval (else the source's, else
    proposed, ``sample_interval``)."""
    return _look(source, interval_unit).info


def gps_positions(source) -> tuple[np.ndarray, int]:
    """``(easting and northing (n, 2) of each trace in the order recorded, 0)``: the trace
    headers' positions as they are, in the file's CRS (``RadarInfo.positions_crs``).
    ValueError when the headers hold none that change."""
    file, named = split_source(source)
    stat = Path(file).stat()
    with _LOCK:
        known = (str(Path(file)), stat.st_size, stat.st_mtime_ns) in _CACHE
    if known:                                   # the headers are at hand: as for a read
        found = _look(source)
        heads, field, idx, name = found.heads, found.field, found.idx, found.file.name
    else:                                       # only the header columns the positions need
        heads, field, idx, name = _position_heads(Path(file), named.get("channel"))
    if field is None:
        raise ValueError(f"{name}: the trace headers hold no positions; choose "
                         "another way to place the traces.")
    return np.array(heads.coords[field][idx], dtype=np.float64), 0


def _position_heads(file: Path, channel) -> tuple[_Heads, str | None, np.ndarray, str]:
    """(headers, position field, trace indices, file name) of ``channel`` of ``file`` as
    ``_look`` finds them, with only the header columns the positions need read (the trace
    numbers, scalar, units and the position fields up to the one taken); the same errors.
    These headers are not kept (``_heads`` keeps whole ones)."""
    name = file.name

    def found(heads) -> bool:
        try:
            idx = _indices(heads, channel, name)
        except ValueError:
            return False
        return _position_field(heads, idx) is not None

    segyio = _segy._segyio()
    f, endian = _segy._open(segyio, file)
    with f:
        heads = _scan(segyio, f, file, endian, until=found)
    if heads.n < 2:
        raise ValueError(f"{name}: the file holds fewer than 2 traces.")
    if heads.raw_dt <= 0:
        raise ValueError(f"{name}: the file gives no sample interval.")
    grid = _volume(heads)
    if grid is not None:
        raise ValueError(f"{name}: this is a 3D volume ({grid[0]} in-lines × {grid[1]} "
                         "cross-lines). Groundwork shows radargrams along lines and the "
                         "channels of a swath.")
    idx = _indices(heads, channel, name)
    return heads, _position_field(heads, idx), idx, name


def _samples(file: Path, idx: np.ndarray) -> np.ndarray:
    """The samples of the traces ``idx`` as segyio returns them, read trace by trace (a run
    of neighbouring traces at once), never the whole file."""
    segyio = _segy._segyio()
    f, _endian = _segy._open(segyio, file)
    with f:
        if idx.size and int(idx[-1]) - int(idx[0]) + 1 == idx.size and \
                np.all(np.diff(idx) == 1):
            return np.asarray(f.trace.raw[int(idx[0]):int(idx[-1]) + 1])
        first = np.asarray(f.trace.raw[int(idx[0])])
        out = np.empty((idx.size, first.size), dtype=first.dtype)
        out[0] = first
        for k, i in enumerate(idx[1:], 1):
            out[k] = f.trace.raw[int(i)]
        return out


def sample_traces(source, limit: int = 2000) -> TraceSection:
    """Every k-th trace of the channel (at most ``limit``, the stride ``first_arrival``
    takes), for an estimate of time zero; ``x`` is each trace's index."""
    found = _look(source)
    info = found.info
    k = max(1, math.ceil(info.n_traces / max(1, int(limit))))
    take = np.arange(0, info.n_traces, k)
    return TraceSection(_samples(found.file, found.idx[take]), take, info.first, info.step,
                        "time")


def array_place(source) -> ArrayPlace | None:
    """Which channel of which swath the source is: a channel of a file that holds them all
    (the swath is the file, the channel its header number), or a file of one channel whose
    name ends in a channel token ("Duve_009_C8": channel 8 of "Duve_009") grouped with the
    files of the same number of traces and samples and the same sample interval. The offset
    beside the line is never stated (it is measured from the positions). None for any other
    file."""
    found = _look(source)
    heads, name = found.heads, found.file
    if found.channel is not None:
        return ArrayPlace(name.stem, int(found.channel), None,
                          ONE_FILE_NOTE,
                          key=f"{heads.n} traces in {len(heads.channels)} channels")
    token = _CHANNEL_NAME.match(name.stem)
    if heads.channel_field is not None or token is None:
        return None
    return ArrayPlace(token.group(1), int(token.group(2)), None, GROUPED_NOTE,
                      key=f"{heads.n} traces of {heads.n_samples} samples at "
                          f"{heads.raw_dt:g}")


def note_of(found: _Read) -> str:
    """The sentence Dataset info shows under "Detected"."""
    parts = []
    if found.channel is not None:
        parts.append(f"channel {found.channel} of {len(found.heads.channels)} in the file "
                     f"({_CHANNEL_WORDS[found.heads.channel_field]} {found.channel})")
    if found.field is not None:
        parts.append("positions from the " + found.info.positions_from)
    elevation = found.heads.elevation
    if elevation is not None:
        e = elevation[found.idx]
        parts.append(f"elevations in the headers {np.min(e):.2f} to {np.max(e):.2f} m "
                     "(not used)")
    text = "; ".join(parts)
    return text[:1].upper() + text[1:]


class SegyRadarReader(Reader):
    name = "segy_radar"
    label = "SEG-Y radargram (segyio)"

    def sniff(self, path: Path) -> bool:
        """A .sgy / .segy file that says it holds radar (``evidence``: its text header or a
        text file of the same name beside it); no library is needed."""
        try:
            file = split_source(path)[0]
            return file.suffix.lower() in SUFFIXES and is_radar(file)
        except Exception:
            return False

    def companions(self, path: Path, options: dict) -> list[Path]:
        """The text file of the same name beside it, which can state the sample interval."""
        side = _side_file(split_source(path)[0])
        return [] if side is None else [side]

    def default_name(self, path: Path) -> str:
        """The file's name, with the channel for one channel of a file ("004 channel 3")."""
        file, named = split_source(path)
        return file.stem + (f" channel {named['channel']}" if "channel" in named else "")

    def read(self, path: Path, **options) -> ReaderResult:
        """The file, or one channel of it (``channel``, or a source naming it). Options:
        ``position`` ("file" | "spacing" | "table" | "gps": the positions in the trace
        headers), ``spacing``, ``interval_unit`` and, for "table", the coordinate file; for
        "table" and "gps" ``xy_to_distance`` (given the positions in the CRS stored as
        ``crs``, see ``section.data.map_crs_of``)."""
        source = radar_source(path, options)
        found = _look(source)
        file, info = found.file, found.info
        check_position(options, file.name)
        provenance = provenance_of(self.name, file.name, info)
        provenance.update({"channel": found.channel,
                           "channel_field": found.heads.channel_field,
                           "positions_field": found.field,
                           "interval_raw": info.interval.raw,
                           "interval_unit": info.interval.unit,
                           "note": note_of(found)})

        def gps():
            return np.array(found.heads.coords[found.field][found.idx], dtype=np.float64) \
                if found.field is not None else None
        x = trace_x(file, options, found.distances, info.n_traces, provenance,
                    gps if found.field is not None else None)
        amplitudes = _samples(file, found.idx)
        section = TraceSection(amplitudes, x, info.first, info.step, "time",
                               numbers=np.arange(1, info.n_traces + 1))
        return ReaderResult(None, "depth", provenance, traces=section)
