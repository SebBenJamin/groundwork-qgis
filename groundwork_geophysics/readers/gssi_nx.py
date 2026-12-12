"""GSSI Flex NX radar files (.nx), as the NX15 system saves a 2D scan.

The layout is taken from real files, not from a manual. A .nx file is a zip archive holding
JSON parts named after the scan:

- ``<name>-PROPERTIES.json``: how the scan was recorded (channels, samples per scan, bits per
  sample, the time range in ns, scans per unit with the unit, the dielectric, the position of
  time zero);
- ``<name>-RADARDATA.json``: one message per scan with the scan as base64 of little-endian
  32-bit floats;
- ``<name>-MARKS.json`` (not in every file): the marks set on the unit;
- ``<name>-META.json``: names and times, not read.

Each part is a list whose first entry counts the messages; the entries after it carry a
``Message``. The samples are kept as stored (float32). ``ChannelZeroPosition`` is the time of
the first sample relative to time zero in seconds (-1.99e-9 in the files seen, where the
surface pulse crosses zero 1.99 ns after the first sample), so the file states its time zero.
The files seen hold no map positions (the position message of every scan is empty).
"""
from __future__ import annotations

import base64
import json
import math
import zipfile
from pathlib import Path

import numpy as np

from ..core.trace_section import TraceSection
from .base import Reader, ReaderResult
from .radar_info import (NANOSECOND, RadarInfo, check_position, named_after, provenance_of,
                         trace_x, velocity_from_dielectric)

SUFFIX = ".nx"
#: the units of ``ScansPerUnit`` Groundwork takes as metres
_METRES = ("m", "meter", "meters", "metre", "metres")


def _part(archive: zipfile.ZipFile, ending: str, name: str, needed: bool = True):
    """The parsed JSON part whose name ends with ``ending``; None when it is absent and not
    ``needed``."""
    found = [n for n in archive.namelist() if n.upper().endswith(ending)]
    if not found:
        if needed:
            raise ValueError(f"{name}: the file holds no {ending} part; this is not a GSSI "
                             "Flex NX scan Groundwork can read.")
        return None
    try:
        return json.loads(archive.read(found[0]))
    except (ValueError, KeyError, zipfile.BadZipFile, OSError) as exc:
        raise ValueError(f"{name}: the part {found[0]} cannot be read ({exc}).") from None


def _messages(part) -> list:
    """The ``Message`` of every entry of a part that has one."""
    if not isinstance(part, list):
        return []
    return [e["Message"] for e in part if isinstance(e, dict) and isinstance(e.get("Message"),
                                                                           dict)]


def _number(value) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return v


def _open(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError(f"{path.name}: this is not a GSSI Flex NX file (a .nx file is a zip "
                         f"archive, and this one cannot be opened: {exc}).") from None


def _marks(archive: zipfile.ZipFile, name: str) -> list:
    """Sentences on the marks the file holds, as the file gives them."""
    try:
        part = _part(archive, "-MARKS.JSON", name, needed=False)
    except ValueError:
        return ["The file's marks cannot be read; they are left out."]
    notes = []
    for message in _messages(part):
        for mark in message.get("UserMarks") or []:
            if not isinstance(mark, dict):
                continue
            text = f"Mark \"{mark.get('Name', '')}\""
            position, time = _number(mark.get("Position")), _number(mark.get("TravelTime"))
            if math.isfinite(position):
                text += f" at scan {position:.0f}"
            if math.isfinite(time):
                text += f", {time / NANOSECOND:.2f} ns"
            notes.append(text + " (as the file gives it; marks are not drawn).")
        n = len(message.get("DistanceMarkers") or [])
        if n:
            notes.append(f"The file holds {n} distance markers; they are not used.")
    return notes


def _info(archive: zipfile.ZipFile, name: str) -> RadarInfo:
    part = _part(archive, "-PROPERTIES.JSON", name)
    messages = _messages(part)
    if not messages:
        raise ValueError(f"{name}: the file's properties are empty.")
    p = messages[0]
    nchan = p.get("NumberOfChannels")
    if isinstance(nchan, (int, float)) and nchan > 1:
        raise ValueError(f"{name}: this file holds {int(nchan)} channels; Groundwork reads "
                         "single-channel files.")
    bits = p.get("BitsPerSample")
    if bits != 32:
        raise ValueError(f"{name}: {bits}-bit GSSI Flex NX files are not supported yet.")
    nsamp = _number(p.get("SamplesPerScan"))
    if not (math.isfinite(nsamp) and nsamp >= 1):
        raise ValueError(f"{name}: the file gives no samples per scan.")
    nsamp = int(nsamp)
    rng = _number(p.get("ChannelZeroRange"))
    if not (math.isfinite(rng) and rng > 0):
        raise ValueError(f"{name}: the file gives no time range.")
    try:
        n = int(str(part[0].get("TotalMsgCount") or "").strip())
    except (ValueError, AttributeError, IndexError):
        n = 0
    if n < 2:
        raise ValueError(f"{name}: the file holds fewer than 2 scans.")

    notes = []
    spu, unit = _number(p.get("ScansPerUnit")), str(p.get("SystemUnits") or "").strip()
    trace_step = None
    if not (math.isfinite(spu) and spu > 0):
        notes.append("The file gives no scans per metre; enter the trace spacing.")
    elif unit.lower() not in _METRES:
        notes.append(f"The file counts {spu:g} scans per \"{unit}\", which Groundwork does not "
                     "take as metres; enter the trace spacing.")
    else:
        trace_step = 1.0 / spu
    position = _number(p.get("ChannelZeroPosition"))
    time_zero = -position if math.isfinite(position) and 0 <= -position < rng * NANOSECOND \
        else None
    if time_zero is None and math.isfinite(position) and position != 0:
        notes.append(f"The file gives a position of {position / NANOSECOND:g} ns; it is not "
                     "taken as time zero.")
    dielectric = _number(p.get("Dielectric"))
    dielectric = dielectric if velocity_from_dielectric(dielectric) is not None else None
    antenna = str(p.get("AntennaType") or p.get("System") or "").strip()
    antenna = "" if antenna.lower() == "unknown" else antenna
    notes.extend(_marks(archive, name))
    return RadarInfo(
        n_traces=n, n_samples=nsamp, step=rng * NANOSECOND / nsamp, window=rng * NANOSECOND,
        first=0.0, time_zero=time_zero, velocity=velocity_from_dielectric(dielectric),
        dielectric=dielectric, antenna=antenna, frequency_mhz=None, trace_step=trace_step,
        start=0.0, length=(n - 1) * trace_step if trace_step is not None else None,
        notes=notes, bits=32)


def inspect(path) -> RadarInfo:
    """What the file's properties say (no samples are read)."""
    path = Path(path)
    with _open(path) as archive:
        return _info(archive, path.name)


def _scans(archive: zipfile.ZipFile, name: str, info: RadarInfo) -> np.ndarray:
    """Every scan of the file (traces x samples, float32) in the order of the scan numbers.
    The count the properties give must be the count the file holds."""
    size = info.n_samples * 4
    rows, numbers = [], []
    for message in _messages(_part(archive, "-RADARDATA.JSON", name)):
        for m in message.get("messages") or []:
            if not (isinstance(m, dict) and isinstance(m.get("scanData"), str)):
                continue
            try:
                raw = base64.b64decode(m["scanData"], validate=True)
            except ValueError:
                raise ValueError(f"{name}: scan {len(rows) + 1} cannot be decoded.") from None
            if len(raw) != size:
                raise ValueError(f"{name}: scan {len(rows) + 1} holds {len(raw) // 4} samples, "
                                 f"the properties give {info.n_samples}.")
            rows.append(raw)
            numbers.append(_number(m.get("scanNumber")))
    if len(rows) != info.n_traces:
        raise ValueError(f"{name}: the properties give {info.n_traces} scans, the file holds "
                         f"{len(rows)}.")
    samples = np.frombuffer(bytearray().join(rows), dtype="<f4").reshape(len(rows), info.n_samples)
    numbers = np.asarray(numbers)
    if np.isfinite(numbers).all() and (np.diff(numbers) < 0).any():
        if np.unique(numbers).size != numbers.size:
            raise ValueError(f"{name}: the scans are out of order and some scan numbers come "
                             "twice.")
        samples = samples[np.argsort(numbers, kind="stable")]
    return samples


def sample_traces(path, limit: int = 2000) -> TraceSection:
    """Every k-th scan of the file (at most ``limit``), for an estimate of time zero when the
    file states none; ``x`` is each scan's index. The whole file is read for it."""
    path = Path(path)
    with _open(path) as archive:
        info = _info(archive, path.name)
        samples = _scans(archive, path.name, info)
    k = max(1, math.ceil(info.n_traces / max(1, int(limit))))
    return TraceSection(samples[::k], np.arange(0, info.n_traces, k), info.first, info.step,
                        "time")


class GssiNxReader(Reader):
    name = "gssi_nx"
    label = "GSSI Flex NX radar (.nx)"

    def sniff(self, path: Path) -> bool:
        """By the name alone (.nx); the file is not opened."""
        try:
            return Path(path).suffix.lower() == SUFFIX
        except Exception:
            return False

    def default_name(self, path: Path) -> str:
        """The file's name followed by the antenna the file names: "Scan 003 (NX15)"."""
        return named_after(path, inspect(path).antenna)

    def read(self, path: Path, **options) -> ReaderResult:
        """Options as for the GSSI .dzt reader: ``position`` ("file", the default | "spacing" |
        "table"), ``spacing`` and, for "table", the coordinate file with ``xy_to_distance``."""
        path = Path(path)
        check_position(options, path.name)
        with _open(path) as archive:
            info = _info(archive, path.name)
            samples = _scans(archive, path.name, info)
        provenance = provenance_of(self.name, path.name, info)
        file_x = None
        if info.trace_step is not None:
            file_x = info.start + np.arange(info.n_traces, dtype=np.float64) * info.trace_step
        x = trace_x(path, options, file_x, info.n_traces, provenance)
        section = TraceSection(samples, x, info.first, info.step, "time",
                               numbers=np.arange(1, info.n_traces + 1))
        return ReaderResult(None, "depth", provenance, traces=section)
