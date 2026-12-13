"""What the header of a radar file says, shared by the GSSI and pulseEKKO readers (no QGIS/Qt).

Everything is in SI units: times in seconds, distances in metres, velocity in m/s. The readers
fill ``RadarInfo`` from the file alone; nothing here is estimated from the samples (time zero
from the data is ``core.trace_section.first_arrival``'s job). The trace positions a read asks
for (``position`` "file", "spacing", "table" or "gps") are worked out here for all readers.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..core.trace_section import C_M_PER_NS

#: how a read places the traces: the file's own distances, a spacing, a coordinate file, or
#: the GPS positions the file's trace headers hold
POSITIONS = ("file", "spacing", "table", "gps")
#: the CRS of the GPS positions a file holds (longitude, latitude)
GPS_CRS = "EPSG:4326"
#: the speed of light in m/s
LIGHT = C_M_PER_NS * 1e9
NANOSECOND = 1e-9


#: the units a SEG-Y radar file's sample interval field can be read in: seconds per count
INTERVAL_UNITS = {"ps": 1e-12, "0.1ps": 1e-13, "ns": 1e-9}
#: the units in words ("read as picoseconds")
INTERVAL_WORDS = {"ps": "picoseconds", "0.1ps": "tenths of a picosecond", "ns": "nanoseconds"}


@dataclass(frozen=True)
class SampleInterval:
    """How the sample interval field of a radar file that does not state its unit (SEG-Y: the
    microsecond field holds a radar interval) is read: ``raw`` the number the file states,
    ``unit`` the reading (``INTERVAL_UNITS``), ``why`` what the reading rests on ("chosen":
    the user's; "text": the file's text header names the unit; "side": ``source``, a text
    file beside it, states the interval (``stated``, s) or the time window; "window": nothing
    states it, the reading gives a radar time window)."""
    raw: float
    unit: str
    why: str
    source: str = ""
    stated: float | None = None

    @property
    def step(self) -> float:
        """The sample interval in seconds."""
        return self.raw * INTERVAL_UNITS[self.unit]


@dataclass
class RadarInfo:
    """What a radar file's headers say (no samples read)."""
    n_traces: int
    n_samples: int
    step: float                    # s between samples
    window: float                  # s, the recorded time range
    first: float                   # s, time of the first sample relative to the file's own zero
    time_zero: float | None        # s, only when the file states it
    velocity: float | None         # m/s, only from a dielectric the file states
    dielectric: float | None
    antenna: str                   # as the file names it, e.g. "270MHz"
    frequency_mhz: float | None
    trace_step: float | None       # m between traces, None without a distance from the file
    start: float                   # m, distance of the first trace
    length: float | None           # m, first to last trace
    positions: dict = field(default_factory=dict)  # as SegyInfo.positions; {} without map fixes
    notes: list = field(default_factory=list)      # plain sentences the user should know
    bits: int = 16                 # bits per stored sample
    #: the traces' map positions share positions or run back along the line
    #: (``track.repeats``); False while a reader reads no map positions
    repeats: bool = False
    #: the leading samples of every trace that are not radar data (GSSI: a scan counter and
    #: marks); kept as stored, they are left out of what is drawn and estimated
    reserved: int = 0
    #: how the sample interval was read, for a file that does not state its unit (SEG-Y)
    interval: SampleInterval | None = None
    #: the CRS of the positions in ``positions`` (key "gps"): None for GPS fixes in WGS84
    #: degrees; for a file's own map positions (SEG-Y trace headers) the CRS the file names
    #: ("EPSG:32632"), "" when it names none (then asked)
    positions_crs: str | None = None
    #: where those positions are taken from, in words ("the source X/Y fields")
    positions_from: str = ""
    #: the sentence for a file without distances along the line ("" for the radar default:
    #: recorded without a distance wheel)
    no_distance: str = ""


@dataclass(frozen=True)
class ArrayPlace:
    """Which channel of which swath an array radar's file is: ``swath`` is the swath's name (what
    the files of one swath have in common), ``channel`` the antenna (counted from 1; 0 when the
    file has no number of it), ``offset`` how far that antenna sits beside the survey line in
    m, positive to the LEFT of the direction the traces run (None when the file does not
    say). ``note``: a sentence for the user when the file does not let the side be known, or
    how the swath was found.

    Several files of a swath can be one channel or lie at one offset (the transmitter and
    receiver combinations of a pulseEKKO array): ``variant`` tells them apart (what the file
    adds to the swath) and ``label`` is what the table shows beside the file's name where the
    files of the swath differ in it. ``key``: what identifies the swath when the swath's name is
    not all of it (the contents the files share); files are one swath when ``group`` is the
    same."""
    swath: str
    channel: int
    offset: float | None = None
    note: str = ""
    variant: str = ""
    label: str = ""
    key: str = ""

    @property
    def group(self) -> str:
        """What the files of one swath have in common."""
        return self.key + "\n" + self.swath if self.key else self.swath


#: the dataset kind and method a radar read gives (``core.dataset_types``)
KIND, METHOD = "gpr_section", "gpr"


#: the readers of radar files; each module has ``inspect`` and ``sample_traces``
READERS = ("gssi_dzt", "gssi_nx", "pulseekko", "impulseradar", "ids_dt", "segy_radar")

#: a radar source: a file, or one channel of a file that holds the channels of a swath
#: (SEG-Y), written "<path>|channel=3;interval_unit=ps". The reader options that pick what
#: is read from the file go after the mark, so that functions that take a path alone
#: (``inspect``, ``sample_traces``, ``array_place``, ``gps_positions``) read the same as the
#: dataset; the file on disk is the part before it.
SOURCE_MARK = "|"
SOURCE_KEYS = ("channel", "interval_unit")


def split_source(source) -> tuple[Path, dict]:
    """``(the file, the reader options the source names)`` of a radar source; a plain path
    gives ``(path, {})``. "channel" is an int, the others strings."""
    text = str(source)
    head, mark, tail = text.rpartition(SOURCE_MARK)
    if not mark or "=" not in tail:
        return Path(text), {}
    options = {}
    for part in tail.split(";"):
        key, eq, value = part.partition("=")
        if not eq or key not in SOURCE_KEYS:
            return Path(text), {}
        if key == "channel":
            try:
                options[key] = int(value)
            except ValueError:
                return Path(text), {}
        else:
            options[key] = value
    return Path(head), options


def radar_source(path, options: dict | None = None) -> str:
    """The radar source of ``path`` (a file or a source) read with ``options``: the options
    of ``SOURCE_KEYS`` among them added to (and over) those the source names; the plain path
    when there are none."""
    file, named = split_source(path)
    for key in SOURCE_KEYS:
        value = (options or {}).get(key)
        if value is not None and value != "":
            named[key] = value
    if not named:
        return str(file)
    return str(file) + SOURCE_MARK + ";".join(f"{k}={named[k]}" for k in SOURCE_KEYS
                                              if k in named)


def file_of(source) -> Path:
    """The file on disk a radar source is read from."""
    return split_source(source)[0]


def shown_name(source) -> str:
    """A radar source as the user reads it: the file's name, and the channel when the source
    is one channel of a file ("2025-01-17-004.sgy, channel 3")."""
    file, named = split_source(source)
    return f"{file.name}, channel {named['channel']}" if "channel" in named else file.name


def module_of(reader: str):
    """The module of the radar reader named ``reader`` (the GSSI .dzt one for any other
    name)."""
    from importlib import import_module
    return import_module(f".{reader if reader in READERS else READERS[0]}", __package__)


#: the key of a radar dataset's provenance under which what its file said about its place in
#: an array is kept: {"swath": ``ArrayPlace.group`` ("" for a file that is no channel of an
#: array), "channel": its number (0: the file states none)}
ARRAY_PLACE = "array_place"


def has_array_place(reader: str) -> bool:
    """Whether the files of the radar reader ``reader`` can say that they are one channel of
    an array."""
    return reader in READERS and getattr(module_of(reader), "array_place", None) is not None


def array_place(reader: str, path, strict: bool = False) -> ArrayPlace | None:
    """Which channel of which swath the file ``path`` of the radar reader ``reader`` is, from
    the reader's own ``array_place``; None for a reader that has none, for a file that is not
    one channel of an array, and for one that cannot be read (``strict``: that one raises
    OSError or ValueError instead, so that "no channel" is told from "not known")."""
    found = getattr(module_of(reader), "array_place", None)
    if found is None:
        return None
    try:
        return found(Path(path))
    except (OSError, ValueError):
        if strict:
            raise
        return None


def velocity_from_dielectric(dielectric) -> float | None:
    """The radar velocity (m/s) of a relative dielectric constant: c / sqrt(eps); None when the
    value is missing, not finite or below 1."""
    try:
        eps = float(dielectric)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(eps) and eps >= 1.0):
        return None
    return LIGHT / math.sqrt(eps)


def no_wheel_message(name: str) -> str:
    return f"{name}: this file was recorded without a distance wheel; enter the trace spacing."


def _positive(value, what: str, name: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = float("nan")
    if not (math.isfinite(v) and v > 0):
        raise ValueError(f"{name}: the {what} must be greater than 0.")
    return v


def check_position(options: dict, name: str) -> str:
    """The ``position`` option (default "file"); ValueError for an unknown one."""
    position = options.get("position") or "file"
    if position not in POSITIONS:
        raise ValueError(f"{name}: unknown trace position {position!r}; expected one of "
                         f"{', '.join(POSITIONS)}")
    return position


def trace_x(path: Path, options: dict, file_x, n: int, provenance: dict,
            gps=None) -> np.ndarray:
    """Distance of each of ``n`` traces as ``options`` ask: ``position`` "file" (``file_x``,
    the file's own distances, None when the file has none), "spacing" (``spacing`` m apart
    from 0), "table" (the coordinate file, as the SEG-Y reader reads it; trace numbers
    1..n) or "gps" (``gps()``: longitude and latitude of each trace, as the reader gets
    them from the file; a reader with none gives no ``gps``); ``xy_to_distance`` puts the
    positions on the line, the traces in the order they were recorded."""
    name = path.name
    position = check_position(options, name)
    provenance["position"] = position
    if position == "file":
        if file_x is None:
            raise ValueError(no_wheel_message(name))
        return np.asarray(file_x, dtype=np.float64)
    if position == "spacing":
        return np.arange(n, dtype=np.float64) * _positive(options.get("spacing"),
                                                          "trace spacing", name)
    from .segy import SegyReader, _place          # the coordinate file is read as for SEG-Y
    if position == "gps":
        if gps is None:
            raise ValueError(f"{name}: the file holds no GPS positions; choose another way to "
                             "place the traces.")
        return _place(gps(), options.get("xy_to_distance"), name, provenance)
    return SegyReader._table_x(path, options, np.arange(1, n + 1), options.get("xy_to_distance"),
                               provenance)


def provenance_of(reader: str, name: str, info: RadarInfo) -> dict:
    """The provenance both radar readers record. ``reserved_samples``: how many leading
    samples of every trace are not radar data."""
    return {"reader": reader, "kind": KIND, "method": METHOD, "source_name": name,
            "n_traces": info.n_traces, "reserved_samples": info.reserved,
            "n_samples": info.n_samples, "step": info.step, "window": info.window,
            "antenna": info.antenna, "frequency_mhz": info.frequency_mhz,
            "trace_step": info.trace_step, "dielectric": info.dielectric,
            "time_zero_file": info.time_zero, "bits": info.bits, "notes": list(info.notes),
            "repeats": info.repeats}


def named_after(path: Path, antenna: str) -> str:
    """A radar dataset's name: the file's stem, followed by the antenna in brackets when one
    is known ("AAA_____023 (270MHz)")."""
    antenna = (antenna or "").strip()
    return f"{Path(path).stem} ({antenna})" if antenna else Path(path).stem


def partner(path: Path, suffix: str) -> Path | None:
    """The file beside ``path`` with the same name and the suffix ``suffix`` (any case);
    None when there is none."""
    from .coordinate_files import listing
    stem, want = path.stem.lower(), suffix.lower()
    exact = path.with_suffix(suffix)
    on_disk = listing(path.parent).get(exact.name.lower())   # its name as written on disk
    if on_disk is not None and on_disk.is_file():
        return on_disk
    if exact.is_file():
        return exact
    try:
        for p in path.parent.iterdir():
            if p.stem.lower() == stem and p.suffix.lower() == want and p.is_file():
                return p
    except OSError:
        return None
    return None
