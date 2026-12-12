"""Sensors & Software pulseEKKO radar lines (.dt1 + .hd), read by Groundwork itself (no
QGIS/Qt, no library).

What is covered, and nothing else: a line as a pair of files with the same name, the text
header ``.hd`` and the trace file ``.dt1``; samples of 2-byte integers or 4-byte floating-point
numbers; positions in metres. Either file can be chosen, the other must lie beside it. Refused
with a plain message: a missing partner, a header file without the number of traces, points per
trace or time window, traces with another sample size than 2 or 4 bytes per point (or one the
file's size does not fit) or another number of points than the header file gives, 4-byte
samples that are not numbers, positions in other units than metres, and fewer than two whole
traces.

The ``.hd`` file is text: a first line (a file mark, "1234" in the real files), a comment, a
date, then ``KEY = value`` lines. Keys used::

    NUMBER OF TRACES      NUMBER OF PTS/TRC     TOTAL TIME WINDOW (ns)
    TIMEZERO AT POINT     STARTING POSITION     STEP SIZE USED
    POSITION UNITS        NOMINAL FREQUENCY (MHz)   SURVEY MODE
    ANTENNA SEPARATION    DATA TYPE (only compared with the traces)

The ``.dt1`` file holds the traces one after the other, each a 128-byte header followed by the
samples as little-endian numbers. The trace header (byte offset, type, field)::

      0  float32  trace number
      4  float32  position (in POSITION UNITS)
      8  float32  number of points per trace
     12  float32  topographic data
     16  float32  (not used)
     20  float32  number of bytes per point (2, or 4 in files of an array radar)
     24  float32  time window (ns) in the description; in every real file seen the sampling
                  interval in ps (150 ns / 750 points: 200; 80 ns / 200 points: 400)
     28  float32  number of stacks
     32  float64  x 3  GPS longitude, latitude, elevation (an array radar fills them; zero
                  in the files of other instruments)
     56  float32  x 6  receiver x, y, z and transmitter x, y, z (an array radar: metres across
                  the array, y the position along the line)
     80  float32  time zero adjustment in the description; in the files of an array radar a
                  count (the sample the instrument noted as time zero), the same in every trace
     84  float32  zero flag (0 data ok, 1 zero data)
     88  float32  (not used)
     92  float32  time of day the trace was recorded (seconds after midnight)
     96  float32  comment flag
    100  char[28] comment

Where the meanings come from: Sensors & Software's pulseEKKO file format description as the
open reader RGPR (readDT1.R, readHD) reads it field by field; USGS Open-File Report 02-166
(GPR_SAMP) for the 128-byte trace header, the int16 samples, the pairing of ``.dt1`` and
``.hd`` by name and "TOTAL TIME WINDOW" as the time per trace; files of a multi-channel
pulseEKKO array for the rest (4-byte samples while the header file says ``DATA TYPE = I*2``;
GPS as float64; the antennas' places). Older descriptions list the GPS fields as six float32;
the two readings differ, so the bytes count as GPS positions only when they read as plausible
longitudes and latitudes in nearly every trace (``gps_positions``).

Times: the sample step is TOTAL TIME WINDOW / NUMBER OF PTS/TRC (the real lines: 150 ns /
750 points = 0.2 ns, an interval the instrument offers; RGPR does the same), the first sample
is at 0. Time zero is (TIMEZERO AT POINT − 1) × step: the points are counted from 1, as RGPR
reads them. The real lines' trace headers give a time window (200 ns) other than the header
file (150 ns); the header file's is used, and a note says so.

Positions: the trace headers' positions when they increase from trace to trace, else
STARTING POSITION + i × STEP SIZE USED.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..core.trace_section import TraceSection
from .base import Reader, ReaderResult
from .radar_info import (NANOSECOND, ArrayPlace, RadarInfo, check_position, named_after,
                         partner, provenance_of, trace_x)

SUFFIXES = (".dt1", ".hd")
TRACE_HEADER = 128
#: bytes per sample the reader takes: 2-byte integers, 4-byte floating-point numbers
_SAMPLE_BYTES = {2: "<i2", 4: "<f4"}
_METRES = ("m", "metre", "metres", "meter", "meters")
# float32 word numbers in the trace header (counted from 0)
_POSITION, _POINTS, _BYTES, _WINDOW, _T0_ADJUST, _TIME_OF_DAY = 1, 2, 5, 6, 20, 23
_RX, _TX = slice(14, 17), slice(17, 20)    # receiver and transmitter x, y, z
_GPS = slice(32, 56)                       # bytes of the three GPS numbers
#: share of the traces that must hold a plausible GPS fix for the fixes to be offered
_GPS_SHARE = 0.9
#: the sampling interval in ps in the trace header's "time window" word matches within this
_INTERVAL_TOLERANCE = 0.01
#: the end of an array file's name before the swath's own name: "-ch3-sq1"
_COMBINATION = re.compile(r"[-_. ]*(?:ch|sq)\d+", re.IGNORECASE)
SIDE_NOTE = ("The antennas' places across the array in the trace headers are taken as positive "
             "to the right of the direction of travel: a file's offset beside the line is minus "
             "the middle of its receiver and transmitter. A new profile measures it from the "
             "coordinates instead.")
GROUPED_BY_CONTENT = ("The files are grouped as one swath by their number of traces and the "
                      "time of day the first trace was recorded.")
GROUPED_BY_NAME = ("The files are grouped as one swath by their names (the traces carry no "
                   "time of day).")


@dataclass
class _Scan:
    """What reading the trace headers of a line gives."""
    info: RadarInfo
    dt1: Path
    x: np.ndarray | None             # the file's own distances
    bytes_per_point: int
    gps: np.ndarray | None           # (n, 2) longitude, latitude; NaN without a fix; None
    heads: np.ndarray                # (n, 32) the trace headers' float32 words


def _pair(path: Path) -> tuple[Path, Path]:
    """``(dt1, hd)`` for either file of a line; ValueError when the partner is missing."""
    name = path.name
    if path.suffix.lower() == ".hd":
        dt1 = partner(path, ".DT1")
        if dt1 is None:
            raise ValueError(f"{name}: the trace file {path.stem}.DT1 is missing beside it.")
        return dt1, path
    hd = partner(path, ".HD")
    if hd is None:
        raise ValueError(f"{name}: the header file {path.stem}.HD is missing beside it.")
    return path, hd


def read_hd(path: Path) -> dict:
    """The ``KEY = value`` lines of a header file (keys upper case, values stripped)."""
    out = {}
    for line in Path(path).read_text(encoding="latin-1").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            out.setdefault(" ".join(key.split()).upper(), value.strip())
    return out


def _number(hd: dict, key: str, name: str, required: bool = True):
    value = hd.get(key)
    if value is None or value == "":
        if required:
            raise ValueError(f"{name}: the header file gives no {key}.")
        return None
    try:
        v = float(value.split()[0])
    except (ValueError, IndexError):
        raise ValueError(f"{name}: {key} is not a number ({value!r}).") from None
    if not np.isfinite(v):
        raise ValueError(f"{name}: {key} is not a number ({value!r}).")
    return v


def _sample_size(name: str, head: np.ndarray, size: int, pts: int, hd: dict,
                 notes: list) -> int:
    """Bytes per sample (2 or 4) from the first trace header, when the size of the file fits
    it; ValueError saying why when it does not. A header file that names another sample type
    is wrong about it (the real files of an array radar say ``I*2`` for float samples): the
    trace headers and the file's size decide, and a note says so."""
    said = float(head[_BYTES])
    if said not in (2.0, 4.0):
        raise ValueError(f"{name}: the traces hold {said:g} bytes per point; Groundwork reads "
                         "pulseEKKO samples of 2 bytes (integers) or 4 bytes (floating-point "
                         "numbers).")
    got = int(said)
    other = 6 - got
    fits = {b: size % (TRACE_HEADER + pts * b) == 0 for b in (2, 4)}
    if not fits[got] and fits[other]:
        raise ValueError(f"{name}: the trace headers say {got} bytes per point but the size "
                         f"of the file fits {other}; Groundwork does not guess which is right.")
    kind = re.match(r"\s*([A-Za-z])\s*\*\s*(\d+)", hd.get("DATA TYPE", ""))
    if kind is not None and int(kind.group(2)) != got:
        notes.append(f"The header file says DATA TYPE = {hd['DATA TYPE']}; the trace headers "
                     f"and the size of the file give {got} bytes per point, and those are "
                     "used.")
    return got


def _check_floats(name: str, samples: np.ndarray) -> None:
    """ValueError unless the 4-byte samples read as floating-point numbers: finite, and not
    mostly the tiny numbers that integers give when read as floats."""
    if not np.isfinite(samples).all():
        raise ValueError(f"{name}: the 4-byte samples are not floating-point numbers.")
    used = np.abs(samples[samples != 0])
    if used.size and np.mean(used < 1e-30) > 0.5:
        raise ValueError(f"{name}: the 4-byte samples are not floating-point numbers; "
                         "Groundwork reads 4-byte pulseEKKO samples as floating-point numbers.")


def _fixes(raw_heads: np.ndarray) -> np.ndarray | None:
    """Longitude and latitude (n, 2) of each trace from the three float64 GPS numbers of its
    header, NaN where it has none (not numbers, zero, or outside +-180 and +-90 degrees);
    None unless nearly every trace has one and they are not all the same place."""
    gps = np.ascontiguousarray(raw_heads[:, _GPS]).view("<f8").reshape(len(raw_heads), 3)
    lon, lat = gps[:, 0], gps[:, 1]
    with np.errstate(invalid="ignore"):
        ok = np.isfinite(lon) & np.isfinite(lat) & (np.abs(lon) <= 180) & (np.abs(lat) <= 90) \
            & ~((lon == 0) & (lat == 0))
    if ok.mean() < _GPS_SHARE or len(np.unique(np.c_[lon[ok], lat[ok]], axis=0)) < 2:
        return None
    return np.where(ok[:, None], np.c_[lon, lat], np.nan)


def _scan(path: Path) -> _Scan:
    """Reads the trace headers (not the samples, bar the first traces of 4-byte files)."""
    dt1, hd_path = _pair(path)
    name, hd_name = dt1.name, hd_path.name
    hd = read_hd(hd_path)
    n_listed = int(_number(hd, "NUMBER OF TRACES", hd_name))
    pts = int(_number(hd, "NUMBER OF PTS/TRC", hd_name))
    window_ns = _number(hd, "TOTAL TIME WINDOW", hd_name)
    if pts < 1:
        raise ValueError(f"{hd_name}: the header file gives no points per trace.")
    if window_ns <= 0:
        raise ValueError(f"{hd_name}: the header file gives no time window.")
    units = hd.get("POSITION UNITS", "m").strip().lower() or "m"
    if units not in _METRES:
        raise ValueError(f"{hd_name}: the positions are in {hd.get('POSITION UNITS')}; Groundwork "
                         "reads pulseEKKO lines with positions in metres.")

    notes = []
    size = dt1.stat().st_size
    with dt1.open("rb") as fh:
        first = np.frombuffer(fh.read(TRACE_HEADER), dtype="<f4")
    if len(first) < TRACE_HEADER // 4:
        raise ValueError(f"{name}: the file holds fewer than 2 whole traces.")
    if first[_POINTS] != pts:
        raise ValueError(f"{name}: the traces hold {first[_POINTS]:g} points each, the header "
                         f"file gives {pts}.")
    bytes_pp = _sample_size(name, first, size, pts, hd, notes)
    trace_size = TRACE_HEADER + pts * bytes_pp
    n, rest = divmod(size, trace_size)
    if n < 2:
        raise ValueError(f"{name}: the file holds fewer than 2 whole traces.")
    if rest:
        notes.append(f"The file ends inside a trace: the last {rest} bytes are left out.")
    if n != n_listed:
        notes.append(f"The header file lists {n_listed} traces, the trace file holds {n} whole "
                     f"traces; {n} are read.")
    with dt1.open("rb") as fh:
        raw = np.fromfile(fh, dtype=np.uint8, count=n * trace_size).reshape(n, trace_size)
    raw_heads = np.ascontiguousarray(raw[:, :TRACE_HEADER])
    heads = raw_heads.view("<f4")
    if bytes_pp == 4:
        some = np.ascontiguousarray(raw[:min(n, 64), TRACE_HEADER:]).view("<f4")
        _check_floats(name, some)

    step = window_ns * NANOSECOND / pts
    point = _number(hd, "TIMEZERO AT POINT", hd_name, required=False)
    time_zero = (point - 1.0) * step if point is not None and point >= 1 else None
    _check_window_word(heads, window_ns, pts, notes)
    _check_time_zero_word(heads, pts, notes)
    fixes = _fixes(raw_heads)
    positions = {}
    if fixes is not None:
        have = np.flatnonzero(np.isfinite(fixes[:, 0]))
        positions = {"gps": (tuple(map(float, fixes[have[0]])), tuple(map(float, fixes[have[-1]])))}
        if len(have) < n:
            notes.append(f"{n - len(have)} of {n} traces have no GPS fix; when the traces are "
                         "placed by the GPS positions, those are placed between the fixes by "
                         "trace number.")
    elif raw_heads[:, _GPS].any():
        notes.append("The trace headers hold numbers in the GPS fields that are not "
                     "positions; place the traces with a coordinate file.")
    mode = hd.get("SURVEY MODE", "").strip()
    if mode and mode.lower() != "reflection":
        notes.append(f"The survey mode is {mode}: the traces may not be a profile along the "
                     "line.")

    start = _number(hd, "STARTING POSITION", hd_name, required=False) or 0.0
    given = _number(hd, "STEP SIZE USED", hd_name, required=False)
    trace_step = given if given is not None and given > 0 else None
    pos = heads[:, _POSITION].astype(np.float64)
    if np.isfinite(pos).all() and (np.diff(pos) > 0).all():
        x = pos
    elif trace_step is not None:
        x = start + np.arange(n, dtype=np.float64) * trace_step
        notes.append("The trace headers' positions do not increase along the line; the traces "
                     "are placed by the starting position and the step size.")
    else:
        x = None
    freq = _number(hd, "NOMINAL FREQUENCY", hd_name, required=False)
    info = RadarInfo(
        n_traces=int(n), n_samples=pts, step=step, window=window_ns * NANOSECOND, first=0.0,
        time_zero=time_zero, velocity=None, dielectric=None,
        antenna=f"{freq:g}MHz" if freq else "", frequency_mhz=freq, trace_step=trace_step,
        start=float(x[0]) if x is not None else float(start),
        length=float(x[-1] - x[0]) if x is not None else None, positions=positions,
        notes=notes, bits=8 * bytes_pp)
    return _Scan(info, dt1, x, bytes_pp, fixes, heads)


def _check_window_word(heads: np.ndarray, window_ns: float, pts: int, notes: list) -> None:
    """The trace header's "time window" word against the header file's window. In every real
    file seen it holds the sampling interval in picoseconds (150 ns / 750 points: 200; 80 ns /
    200 points: 400) and not the window in ns that the description says; either is
    consistent with the header file, anything else is said."""
    word = float(heads[0, _WINDOW])
    if not (np.isfinite(word) and word > 0):
        return
    interval_ps = window_ns / pts * 1000.0
    if abs(word - window_ns) <= 1e-3 or abs(word - interval_ps) <= _INTERVAL_TOLERANCE * \
            interval_ps + 1e-6:
        return
    notes.append(f"The trace headers give a time window of {word:g} ns, the header file "
                 f"{window_ns:g} ns; the header file's is used.")


def _check_time_zero_word(heads: np.ndarray, pts: int, notes: list) -> None:
    """The trace header's "time zero adjustment" word. In the files of an array radar it holds
    the same whole number in every trace, within the record (the sample the instrument noted
    as time zero; the header file's time zero is used): that is no adjustment. Numbers that
    differ from trace to trace, or are not whole samples of the record, are an adjustment
    the reader does not apply, and a note says so."""
    word = heads[:, _T0_ADJUST]
    if not np.any(word != 0):
        return
    first = word[0]
    constant = bool(np.all(word == first))
    if constant and np.isfinite(first) and first == round(first) and 1 <= first <= pts:
        return
    notes.append("The trace headers carry time zero adjustments; they are not applied.")


def inspect(path) -> RadarInfo:
    """What the header file and the trace headers say (no samples are read)."""
    return _scan(Path(path)).info


def gps_positions(path) -> tuple[np.ndarray, int]:
    """``(longitude and latitude (n, 2) of each trace in the order they were recorded, the
    number of traces that had no fix)`` from the GPS numbers of the trace headers (WGS84
    degrees). A trace without a fix lies between the fixes before and after it by trace number
    (the nearest fix beyond the first and the last). ValueError when the headers hold no GPS
    positions that read as such in nearly every trace."""
    found = _scan(Path(path))
    if found.gps is None:
        raise ValueError(f"{found.dt1.name}: the trace headers hold no GPS positions; choose "
                         "another way to place the traces.")
    ok = np.isfinite(found.gps[:, 0])
    k = np.arange(len(ok), dtype=np.float64)
    lonlat = np.column_stack([np.interp(k, k[ok], found.gps[ok, j]) for j in (0, 1)])
    return lonlat, int((~ok).sum())


def array_place(path) -> ArrayPlace | None:
    """Which combination of which pass the file is, when its trace headers place a receiver
    and a transmitter across an array (their x positions are the same in every trace and not
    both 0): the offset beside the line is minus the middle of the two (positive: left; the
    sign is taken from one array, see ``SIDE_NOTE``). The pass is what the files recorded
    together have in common: the number of traces and the time of day of the first trace
    (``ArrayPlace.key``), named after the file's name without its ``ch1``/``sq2`` parts and
    that time; where the traces hold no time of day, the name alone groups them (the place's
    note says which). Several files of a swath can lie at the same offset (two combinations
    with the same middle): they are told apart by ``variant`` (the file's name) and ``label``
    (the antennas' separation). None for a file that is no array file, and for one that
    cannot be read."""
    found = _scan(Path(path))
    rx, tx = found.heads[:, _RX], found.heads[:, _TX]
    x = np.c_[rx[:, 0], tx[:, 0]]
    if not np.isfinite(x).all() or not x.any() or np.ptp(x, axis=0).max() > 1e-3:
        return None
    middle = float(np.mean(x[0]))
    separation = float(abs(x[0, 0] - x[0, 1]))
    stem = found.dt1.stem
    base = _COMBINATION.sub("", stem) or stem
    seconds = float(found.heads[0, _TIME_OF_DAY])
    n = found.info.n_traces
    label = f"antennas {round(separation, 2):g} m apart"
    if np.isfinite(seconds) and seconds > 0:
        t = int(round(seconds))
        swath = f"{base} {t // 3600 % 24:02d}:{t // 60 % 60:02d}:{t % 60:02d}"
        return ArrayPlace(swath, 0, round(-middle, 4), SIDE_NOTE + " " + GROUPED_BY_CONTENT,
                          variant=stem, label=label, key=f"{n} traces at {seconds:g} s")
    if base == stem:
        return None                       # neither content nor name tells the swath
    return ArrayPlace(base, 0, round(-middle, 4), SIDE_NOTE + " " + GROUPED_BY_NAME,
                      variant=stem, label=label)


def sample_traces(path, limit: int = 2000) -> TraceSection:
    """Every k-th trace of the line (at most ``limit``, the stride ``first_arrival`` takes),
    for an estimate of time zero without keeping the whole line; ``x`` is each trace's
    index. (The trace headers are still scanned whole, as ``inspect`` does.)"""
    found = _scan(Path(path))
    info = found.info
    k = max(1, math.ceil(info.n_traces / max(1, int(limit))))
    dtype = _SAMPLE_BYTES[found.bytes_per_point]
    record = np.dtype([("h", "V128"), ("s", dtype, (info.n_samples,))])
    mm = np.memmap(found.dt1, dtype=record, mode="r", shape=(info.n_traces,))
    try:
        samples = np.array(mm["s"][::k], dtype=dtype)
    finally:
        del mm                                  # the file is closed again
    return TraceSection(samples, np.arange(0, info.n_traces, k), info.first, info.step, "time")


class PulseEkkoReader(Reader):
    name = "pulseekko"
    label = "Sensors & Software pulseEKKO (.dt1 + .hd)"

    def companions(self, path: Path, options: dict) -> list[Path]:
        """The other file of the line: either file is read with its partner."""
        path = Path(path)
        other = partner(path, ".DT1" if path.suffix.lower() == ".hd" else ".HD")
        return [] if other is None else [other]

    def sniff(self, path: Path) -> bool:
        """By the name: a .dt1, or a .hd with a .dt1 of the same name beside it (a directory
        look; no file is opened)."""
        try:
            path = Path(path)
            suffix = path.suffix.lower()
            if suffix == ".dt1":
                return True
            return suffix == ".hd" and partner(path, ".DT1") is not None
        except Exception:
            return False

    def default_name(self, path: Path) -> str:
        """The line's name followed by the antenna's nominal frequency from the header file
        (only that file is read): "LINE00 (250MHz)"."""
        _dt1, hd_path = _pair(Path(path))
        freq = _number(read_hd(hd_path), "NOMINAL FREQUENCY", hd_path.name, required=False)
        return named_after(path, f"{freq:g}MHz" if freq else "")

    def read(self, path: Path, **options) -> ReaderResult:
        """Either file of the line. Options: ``position`` ("file", the default | "spacing" |
        "table" | "gps"), ``spacing`` and, for "table", ``positions_file`` /
        ``positions_table`` / ``positions_columns``; for "table" and "gps" ``xy_to_distance``
        (the GPS positions are longitude and latitude, WGS84: ``xy_to_distance`` is given
        them as ``EPSG:4326``, see ``section.data.map_crs_of``). Hang options are the
        provider's."""
        path = Path(path)
        check_position(options, path.name)
        found = _scan(path)
        info, dt1 = found.info, found.dt1
        provenance = provenance_of(self.name, dt1.name, info)

        def gps():
            lonlat, _missing = gps_positions(path)
            return lonlat
        x = trace_x(path, options, found.x, info.n_traces, provenance, gps)
        dtype = _SAMPLE_BYTES[found.bytes_per_point]
        record = np.dtype([("h", "V128"), ("s", dtype, (info.n_samples,))])
        traces = np.fromfile(dt1, dtype=record, count=info.n_traces)["s"]
        amplitudes = np.ascontiguousarray(traces, dtype=np.dtype(dtype).newbyteorder("="))
        section = TraceSection(amplitudes, x, info.first, info.step, "time",
                               numbers=np.arange(1, info.n_traces + 1))
        return ReaderResult(None, "depth", provenance, traces=section)
