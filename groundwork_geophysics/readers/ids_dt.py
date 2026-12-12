"""IDS GeoRadar array files (``.dt`` as the recorder saves them, and the survey software's
processed copies ``.d00``), one channel per file (no QGIS/Qt, no library).

The layout is taken from real files of a 7-channel array, not from a manual. A file is a
series of blocks of 1,028 bytes: a 4-byte tag (padded with zeros) and 1,024 bytes of payload.
The header blocks come first, up to the first block tagged ``R``; then every block is one
trace of 512 little-endian 16-bit signed integers. The header blocks are found by their tags,
not by their number: a raw file has 10 (``V0 FX FC FT GI AA AC1 AM0 ATR H``), a processed copy
15, the extra ones naming the filters that were applied (``FO`` blocks, text).

What is read, and where it lies::

    V0 (V00)  text, ten numbers; the third is the recorded time window in seconds (90 ns in
              every file seen), the seventh to ninth the distance between traces in m
              (0.0448, the same in every file; the lines' GPS positions of 159 files
              come 1.2 % further apart in the median)
    H  (H00)  eleven little-endian integers, then the text of V0 again (a few files have V0
              blank; this copy is then read): the block size 1,028, the trace count, the
              samples per trace (512), the trace count and the samples again
    FT (FT0)  text, a time in seconds: 0 in the raw files; in the processed copies the time
              that the "Move start time" filter set (37 samples = 6.5 ns in most channels). The
              samples of a processed copy lie where the raw ones do (they were not moved), so
              the time is taken as the time of time zero after the first sample
    FO        text, one per filter applied, listed in a note

    AC1       four little-endian integers: 1, the channel, 1, the channel (in all 98 files
              of 14 swaths the channel agrees with the one in the file's name)
    ATR       text, eight numbers: for the file's transmitting and receiving antenna each the
              position across the array in m, 0, 270 and 200 (the last two are not told to be
              the antenna frequency); the channel lies midway between the two (the seven
              channels: -0.36 to +0.36 m, 0.12 m apart; in every one of the 98 files this is the
              median signed distance of the file's GPS positions from the track of the middle
              channel, positive to the left of the direction the traces run)

Not read: ``FC``, ``FX`` and ``FQ`` (meanings not known). The samples are kept as stored.
"""
from __future__ import annotations

import math
import re
import struct
from pathlib import Path

import numpy as np

from ..core.trace_section import TraceSection
from .base import Reader, ReaderResult
from .radar_info import (NANOSECOND, ArrayPlace, RadarInfo, check_position, provenance_of,
                         trace_x)

BLOCK = 1028
TAG = 4
PAYLOAD = BLOCK - TAG
TRACE_TAG = b"R\0\0\0"
_BYTES_PER_SAMPLE = 2
#: header blocks looked through before the file is taken for one without traces
_MAX_HEADER_BLOCKS = 64
#: how many numbers the text of V0 / H holds, and where the ones read lie
_NUMBERS = 10
_WINDOW, _STEP = 2, (6, 7, 8)
_NUMBER = re.compile(r"[-+]?\d+(?:\.\d*)?(?:[EeDd][-+]?\d+)?")


def _is_processed_suffix(suffix: str) -> bool:
    """``.d00``, ``.d01``, …: the survey software's copies of a ``.dt`` file."""
    return re.fullmatch(r"\.d\d\d", suffix.lower()) is not None


def _tag(raw: bytes) -> bytes:
    return raw[:TAG].rstrip(b"\0")


def _text(payload: bytes) -> str:
    return payload.replace(b"\0", b" ").decode("latin-1").strip()


def _numbers(text: str) -> list[float]:
    """The numbers of a header text, in order (Fortran ``D`` exponents too)."""
    return [float(m.replace("D", "E").replace("d", "e")) for m in _NUMBER.findall(text)]


def _head_blocks(path: Path) -> tuple[dict, list, int]:
    """``(blocks by tag, filter names, header block count)`` of a file; ValueError when the
    file is not one of these."""
    name = path.name
    blocks, filters, k = {}, [], 0
    with path.open("rb") as fh:
        first = fh.read(BLOCK)
        if len(first) < TAG + 4 or not _tag(first).startswith(b"V0"):
            raise ValueError(f"{name}: this is not an IDS GeoRadar file (its first block is not "
                             "the header block of those files).")
        stated = struct.unpack("<i", first[TAG:TAG + 4])[0]
        if stated != BLOCK or len(first) < BLOCK:
            raise ValueError(f"{name}: the file is written in blocks of {stated} bytes; "
                             f"Groundwork reads these files in blocks of {BLOCK} bytes "
                             f"({PAYLOAD // _BYTES_PER_SAMPLE} samples per trace).")
        raw = first
        while raw[:TAG] != TRACE_TAG:
            tag = _tag(raw)
            blocks.setdefault(tag, raw[TAG:])
            if tag.startswith(b"FO") and _text(raw[TAG:]):
                filters.append(_text(raw[TAG:]))
            k += 1
            raw = fh.read(BLOCK)
            if len(raw) < BLOCK or k > _MAX_HEADER_BLOCKS:
                raise ValueError(f"{name}: the file holds no traces after its header blocks.")
    return blocks, filters, k


def _starting(blocks: dict, prefix: bytes):
    """The payload of the first header block whose tag starts with ``prefix``, else None."""
    for tag, payload in blocks.items():
        if tag.startswith(prefix):
            return payload
    return None


def _scan(path: Path) -> tuple[RadarInfo, int]:
    """``(info, header block count)``; reads the header blocks and the tags of the trace
    blocks, not the samples."""
    name = path.name
    blocks, filters, k = _head_blocks(path)
    h = _starting(blocks, b"H")
    if h is None or len(h) < 44:
        raise ValueError(f"{name}: the file has no block with the trace and sample counts.")
    count, ns, count2, ns2 = struct.unpack("<4i", h[4:20])
    if ns != ns2 or ns < 1:
        raise ValueError(f"{name}: the file gives {ns} and {ns2} samples per trace.")
    if ns * _BYTES_PER_SAMPLE != PAYLOAD:
        raise ValueError(f"{name}: the file gives {ns} samples per trace; Groundwork reads "
                         f"traces of {PAYLOAD // _BYTES_PER_SAMPLE} samples, one per block.")
    version = _starting(blocks, b"V0") or b""
    numbers = _numbers(_text(version[4:]))
    if len(numbers) < _NUMBERS:
        numbers = _numbers(_text(h[44:]))
    if len(numbers) < _NUMBERS or not numbers[_WINDOW] > 0:
        raise ValueError(f"{name}: the file's header gives no time window.")
    window = numbers[_WINDOW]

    notes = []
    size = path.stat().st_size
    n_blocks, rest = divmod(size, BLOCK)
    n = n_blocks - k
    if rest:
        notes.append(f"The file ends inside a block: the last {rest} bytes are left out.")
    if n < 2:
        raise ValueError(f"{name}: the file holds fewer than 2 traces.")
    blocks_mm = np.memmap(path, dtype=np.uint8, mode="r", offset=k * BLOCK, shape=(n, BLOCK))
    try:
        other = np.flatnonzero((blocks_mm[:, :TAG] != np.frombuffer(TRACE_TAG, np.uint8)).any(1))
        if other.size:
            odd = _tag(bytes(blocks_mm[other[0], :TAG]))
            raise ValueError(f"{name}: block {k + int(other[0]) + 1} among the traces is tagged "
                             f"{odd!r}, not as a trace; the layout of this file is not known.")
    finally:
        del blocks_mm
    if count != n or count2 != n:
        notes.append(f"The header lists {count} traces, the file holds {n}; {n} are read.")

    spacing = [numbers[i] for i in _STEP]
    trace_step = None
    if spacing[0] > 0 and spacing[0] == spacing[1] == spacing[2]:
        trace_step = spacing[0]
    else:
        notes.append("The file gives no single distance between traces; enter the trace "
                     "spacing.")
    start = _starting(blocks, b"FT")
    shift = _numbers(_text(start))[:1] if start is not None else []
    time_zero = shift[0] if shift and 0 < shift[0] < window else None
    if shift and shift[0] != 0 and time_zero is None:
        notes.append(f"The file gives a start time of {shift[0] / NANOSECOND:g} ns, outside its "
                     "time window; it is not taken as time zero.")
    if filters:
        notes.append("The survey software has processed this file (" + ", ".join(filters)
                     + "); the samples are read as stored.")
    info = RadarInfo(
        n_traces=int(n), n_samples=ns, step=window / ns, window=window, first=0.0,
        time_zero=time_zero, velocity=None, dielectric=None, antenna="", frequency_mhz=None,
        trace_step=trace_step, start=0.0,
        length=(n - 1) * trace_step if trace_step is not None else None, notes=notes, bits=16)
    return info, k


def inspect(path) -> RadarInfo:
    """What the header blocks say, with the trace count checked against the file's size (no
    samples are read)."""
    return _scan(Path(path))[0]


#: "LA040034": the channel (two digits) between the system's letters and the swath's number
_CHANNEL_NAME = re.compile(r"^(\D*)(\d{2})(\d+)$")


def array_place(path) -> ArrayPlace | None:
    """Which channel of which swath the file is: the channel from the header block AC1 (its
    two numbers must agree), else from the name; the swath from the name without the channel's
    two digits ("LA040034": swath "LA0034", channel 4); the offset from the block ATR (the
    middle of the transmitting and receiving antenna, positive to the left). None when no
    channel is found or the name does not hold it; the offset is None when ATR is missing or
    not eight numbers."""
    path = Path(path)
    blocks, _filters, _k = _head_blocks(path)
    found = _CHANNEL_NAME.match(path.stem)
    ac1 = blocks.get(b"AC1")
    channel = None
    if ac1 is not None and len(ac1) >= 16:
        _one, first, _one2, second = struct.unpack("<4i", ac1[:16])
        channel = first if first == second and first >= 1 else None
    if channel is None and found is not None:
        channel = int(found.group(2))
    if channel is None or found is None or int(found.group(2)) != channel:
        return None
    numbers = _numbers(_text(_starting(blocks, b"ATR") or b""))
    offset = None
    if len(numbers) >= 8:
        offset = round((numbers[0] + numbers[4]) / 2, 4)
    return ArrayPlace(found.group(1) + found.group(3), channel, offset)


def _samples(path: Path, info: RadarInfo, head: int, step: int = 1) -> np.ndarray:
    record = np.dtype([("tag", "V4"), ("s", "<i2", (info.n_samples,))])
    mm = np.memmap(path, dtype=record, mode="r", offset=head * BLOCK, shape=(info.n_traces,))
    try:
        return np.array(mm["s"][::step], dtype=np.int16)
    finally:
        del mm                                  # the file is closed again


def sample_traces(path, limit: int = 2000) -> TraceSection:
    """Every k-th trace of the file (at most ``limit``, the stride ``first_arrival`` takes),
    for an estimate of time zero without keeping the whole file; ``x`` is each trace's index."""
    path = Path(path)
    info, head = _scan(path)
    k = max(1, math.ceil(info.n_traces / max(1, int(limit))))
    return TraceSection(_samples(path, info, head, k), np.arange(0, info.n_traces, k),
                        info.first, info.step, "time")


class IdsDtReader(Reader):
    name = "ids_dt"
    label = "IDS GeoRadar array file (.dt, .d00)"

    def sniff(self, path: Path) -> bool:
        """A ``.dt`` file, or a processed copy such as ``.d00``, whose first block is the
        header block of these files (the first 8 bytes are read)."""
        try:
            path = Path(path)
            suffix = path.suffix.lower()
            if suffix != ".dt" and not _is_processed_suffix(suffix):
                return False
            with path.open("rb") as fh:
                first = fh.read(TAG + 4)
            # any block size is taken here, so that a file with another one is refused with
            # the reason and not passed over (the size is a small positive number)
            return (len(first) == TAG + 4 and _tag(first).startswith(b"V0")
                    and 0 < struct.unpack("<i", first[TAG:])[0] < 1 << 20)
        except Exception:
            return False

    def read(self, path: Path, **options) -> ReaderResult:
        """Options: ``position`` ("file", the default | "spacing" | "table"), ``spacing`` and,
        for "table", the coordinate file with ``xy_to_distance``."""
        path = Path(path)
        check_position(options, path.name)
        info, head = _scan(path)
        provenance = provenance_of(self.name, path.name, info)
        file_x = None
        if info.trace_step is not None:
            file_x = info.start + np.arange(info.n_traces, dtype=np.float64) * info.trace_step
        x = trace_x(path, options, file_x, info.n_traces, provenance)
        section = TraceSection(_samples(path, info, head), x, info.first, info.step, "time",
                               numbers=np.arange(1, info.n_traces + 1))
        return ReaderResult(None, "depth", provenance, traces=section)
