"""IX1D (Interpex) ``.MDL`` model exports: one sounding's layered model (no QGIS/Qt).

Written from the IX1D manual ("Flat ASCII Model Export"), without a real file to check it
against. Covers that layout and refuses the rest: a header line with the data set name and
the northing, easting and elevation; a line of column names; one row per layer with
``layer  resistivity  thickness  depth  elevation``, the last (semi-infinite) layer with its
number and resistivity only. When the second column is named a conductivity (mS/m, written
for EM conductivity data), it is turned into resistivity. The depths must add up from the
thicknesses (bottom or top of each layer), else the columns are not what this reader expects.
Northing and easting both 0 are taken as no position (the elevation is kept); the CRS is
unknown.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from ..core.soundings import from_thicknesses
from .sounding_types import SoundingFile, SoundingReader
from .textcols import decode_bytes

_SNIFF_BYTES = 8192
_DEPTH_TOLERANCE = 0.01             # metres


def _number(token: str) -> float | None:
    try:
        v = float(token)
    except ValueError:
        return None
    return v if np.isfinite(v) else None


def _parse(text: str, whole: bool):
    """``(name, northing, easting, elevation, values, thicknesses, conductivity)`` of a model
    in the layout above, else None. ``whole``: the text is the whole file (not a sniffed
    head, whose last row may be cut)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 3:
        return None
    head = lines[0].split()
    coords = [_number(t) for t in head[-3:]]
    if len(head) < 3 or None in coords:
        return None
    name = lines[0][:list(re.finditer(r"\S+", lines[0]))[-3].start()].strip()
    columns = lines[1].split()
    if len(columns) < 2 or all(_number(c) is not None for c in columns):
        return None
    rows = lines[2:]
    if not whole:
        rows = rows[:-1] or rows                # the last line of a sniffed head may be cut
    values, thicknesses, depths = [], [], []
    for k, row in enumerate(rows, start=1):
        numbers = [_number(t) for t in row.split()]
        if None in numbers or not numbers or numbers[0] != k:
            return None
        if len(numbers) == 2:
            values.append(numbers[1])
            break
        if len(numbers) != 5:
            return None
        values.append(numbers[1])
        thicknesses.append(numbers[2])
        depths.append(numbers[3])
    else:
        if whole:
            return None                         # no semi-infinite last layer
    if whole and len(values) != len(rows):
        return None                             # rows after the last layer
    if depths:
        bottoms = np.cumsum(thicknesses)
        tops = bottoms - np.asarray(thicknesses)
        if not (np.allclose(depths, bottoms, rtol=0, atol=_DEPTH_TOLERANCE)
                or np.allclose(depths, tops, rtol=0, atol=_DEPTH_TOLERANCE)):
            return None
    conductivity = "COND" in columns[1].upper()
    return name, *coords, values, thicknesses, conductivity


class Ix1dMdlReader(SoundingReader):
    name = "ix1d_mdl"
    label = "IX1D model"

    def sniff(self, path: Path) -> bool:
        try:
            with open(path, "rb") as fh:
                head = fh.read(_SNIFF_BYTES)
            whole = len(head) < _SNIFF_BYTES
        except OSError:
            return False
        if not head or b"\0" in head:
            return False
        return _parse(decode_bytes(head), whole) is not None

    def read(self, path: Path, **options) -> SoundingFile:
        path = Path(path)
        fname = path.name
        try:
            text = decode_bytes(path.read_bytes())
        except OSError as exc:
            raise ValueError(f"{fname}: could not be opened ({exc.strerror or exc})") from None
        parsed = _parse(text, whole=True)
        if parsed is None:
            raise ValueError(f"{fname}: not an IX1D model this reader knows")
        name, northing, easting, elevation, values, thicknesses, conductivity = parsed
        notes = []
        values = np.asarray(values, dtype=float)
        if conductivity:
            with np.errstate(divide="ignore"):
                values = np.where(values > 0, 1000.0 / values, values)
            notes.append("Conductivity (mS/m) was converted to resistivity.")
        placed = not (northing == 0 and easting == 0)
        s = from_thicknesses(name or path.stem, values, thicknesses, name_in_file=name or "",
                             x=easting if placed else None, y=northing if placed else None,
                             elevation=elevation, source=fname)
        return SoundingFile([s], notes=notes)
