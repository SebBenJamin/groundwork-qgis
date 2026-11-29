"""Sounding models in a table whose columns the user assigns (no QGIS/Qt). Never detected:
the user chooses this reader and names the columns by their header text.

Two layouts:

* ``layout="per_layer"``: one row per layer, top layer first. ``value`` names the resistivity
  column; ``thickness``, ``bottom`` or ``top`` the depths (the first one given counts). ``id``
  names the soundings: a new one starts each time it changes from the row before (None: the
  whole file is one sounding named after the file); ``x``, ``y`` and ``elevation`` are
  constant per sounding. Rows whose chosen cells are all empty are left out.
* ``layout="per_sounding"``: one row per sounding. ``first_value`` and ``first_thickness`` or
  ``first_top`` name the first layer's columns; the further layers are the columns with the
  same name and the following numbers (``Rho_1``, ``Rho_2``, ...). ``name``, ``x``, ``y``,
  ``elevation`` and ``doi`` are single columns. A sounding with fewer layers leaves its last
  resistivity cells empty.

The last layer's thickness or bottom is not needed: it is the open one. The delimiter is
sniffed as for other text tables unless given (``delimiter``: "comma", "semicolon", "tab",
"space" or the character); commas inside cells are decimal points unless the delimiter is a
comma. The column names are the first line with at least the most common number of cells
(a leading ``#`` is part of its first name); lines before it are left out, and later lines
starting with ``#`` or ``//`` are comments. Text in a number column skips that sounding with a reason.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..core.soundings import Sounding
from .sounding_types import SoundingFile, SoundingReader, in_layer_order, layer_columns
from .textcols import _split, decode_bytes
from .texttable import DELIMITERS, _detect, _number

LAYOUTS = ("per_layer", "per_sounding")
OPTION_KEYS = {"per_layer": ("id", "value", "thickness", "top", "bottom", "x", "y", "elevation"),
               "per_sounding": ("name", "x", "y", "elevation", "doi", "first_value",
                                "first_thickness", "first_top")}
_TOP_TOLERANCE = 0.005          # metres: a first top this close to 0 is the top
_NUMBERED = re.compile(r"^(.*?)(\d+)(\D*)$")
_MISFIT = "the row's values do not fit its columns"


@dataclass
class _Table:
    names: list[str]
    rows: list[list[str]]        # every row as long as ``names``
    decimal_comma: bool


def _load(path: Path, delimiter: str | None) -> _Table:
    fname = path.name
    try:
        text = decode_bytes(path.read_bytes())
    except OSError as exc:
        raise ValueError(f"{fname}: could not be opened ({exc.strerror or exc})") from None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ValueError(f"{fname}: the file is empty")
    delim = _detect(list(enumerate(lines))) if delimiter is None else DELIMITERS.get(delimiter,
                                                                                     delimiter)
    decimal = delim != ","
    cells = [_split(s, delim) for s in lines]
    tally = Counter(len(c) for c in cells)
    common = max(tally, key=lambda n: (tally[n], n))
    # rows may be shorter than the column line (empty last cells are not counted)
    at = next(i for i, c in enumerate(cells) if len(c) >= common)
    header = cells[at]
    if sum(np.isfinite(_number(c, decimal)) for c in header) * 2 > len(header):
        raise ValueError(f"{fname}: has no line of column names")
    rows = [c for s, c in zip(lines[at + 1:], cells[at + 1:]) if not s.startswith(("#", "//"))]
    width = max([len(header)] + [len(r) for r in rows])
    names = [n or f"column {i}" for i, n in enumerate(header + [""] * (width - len(header)), 1)]
    return _Table(names, [r + [""] * (width - len(r)) for r in rows], decimal)


def table_columns(path, delimiter: str | None = None) -> list[str]:
    """The table's column names, as the import dialog offers them."""
    return _load(Path(path), delimiter).names


def _column(table: _Table, name: str | None, fname: str) -> int | None:
    if name is None:
        return None
    if name not in table.names:
        raise ValueError(f'{fname}: has no column "{name}"')
    return table.names.index(name)


def _numbers(cells: list[str], decimal: bool) -> np.ndarray:
    """The cells as floats, nan where empty or not a number."""
    return np.array([_number(c, decimal) for c in cells], dtype=float)


def _has_text(cells: list[str], decimal: bool) -> bool:
    return any(c.strip() and not np.isfinite(_number(c, decimal)) for c in cells)


def _numbered_kind(name: str) -> tuple[str, int] | None:
    m = _NUMBERED.match(name.strip())
    return (f"{m.group(1).casefold()}#{m.group(3).casefold()}", int(m.group(2))) if m else None


def _numbered(names: list[str], first: str, what: str, fname: str) -> list[int]:
    """Indices of ``first`` and the columns with the following layer numbers."""
    hit = _numbered_kind(first)
    if hit is None:
        raise ValueError(f'{fname}: the column "{first}" has no layer number')
    indices, gap = in_layer_order(layer_columns(names, _numbered_kind)[hit[0]], hit[1])
    if gap is not None:
        raise ValueError(f"{fname}: has no {what} column for layer {gap}")
    return indices


def _first_top(tops: np.ndarray) -> str | None:
    """Sets a first top within the tolerance of 0 to 0; the reason when it is not the top."""
    if np.isfinite(tops[0]):
        if abs(tops[0]) > _TOP_TOLERANCE:
            return "the first layer does not start at the top"
        tops[0] = 0.0
    return None


class SoundingTableReader(SoundingReader):
    name = "sounding_table"
    label = "Table of sounding layers"

    def sniff(self, path: Path) -> bool:
        return False                    # chosen by the user, never detected

    def read(self, path: Path, layout: str = "per_layer", delimiter: str | None = None,
             **columns) -> SoundingFile:
        path = Path(path)
        if layout not in LAYOUTS:
            raise ValueError(f"unknown table layout {layout!r}")
        unknown = sorted(set(columns) - set(OPTION_KEYS[layout]))
        if unknown:
            raise ValueError(f"unknown options for the {layout} layout: {', '.join(unknown)}")
        table = _load(path, delimiter)
        cols = {k: _column(table, columns.get(k), path.name) for k in OPTION_KEYS[layout]}
        if layout == "per_layer":
            return self._per_layer(path, table, cols)
        return self._per_sounding(path, table, cols, columns)

    def _per_layer(self, path: Path, table: _Table, cols: dict) -> SoundingFile:
        fname, dec = path.name, table.decimal_comma
        if cols["value"] is None:
            raise ValueError(f"{fname}: no resistivity column was chosen")
        depth = next(((k, cols[k]) for k in ("thickness", "bottom", "top")
                      if cols[k] is not None), None)
        if depth is None:
            raise ValueError(f"{fname}: no thickness, top or bottom column was chosen")
        chosen = [i for i in cols.values() if i is not None]
        groups: list[tuple[str, list[list[str]]]] = []
        for row in table.rows:
            if not any(row[i].strip() for i in chosen):
                continue                        # an empty line such as ",,,,"
            key = row[cols["id"]].strip() if cols["id"] is not None else path.stem
            if not groups or groups[-1][0] != key:
                groups.append((key, []))        # a new sounding each time the id changes
            groups[-1][1].append(row)
        soundings, skipped = [], []
        for name, rows in groups:
            values = _numbers([r[cols["value"]] for r in rows], dec)
            d = _numbers([r[depth[1]] for r in rows], dec)
            if depth[0] == "thickness":
                tops = np.r_[0.0, np.cumsum(d[:-1])]
            elif depth[0] == "bottom":
                tops = np.r_[0.0, d[:-1]]
            else:
                tops = d
            reason = _first_top(tops)
            place = {}
            for k in ("x", "y", "elevation"):
                if cols[k] is None:
                    continue
                cells = [r[cols[k]] for r in rows]
                if _has_text(cells, dec):
                    reason = reason or _MISFIT
                numbers = _numbers(cells, dec)
                found = np.unique(numbers[np.isfinite(numbers)])
                if len(found) > 1:
                    reason = reason or "the position or elevation differs between its rows"
                place[k] = float(found[0]) if len(found) else None
            if reason:
                skipped.append((name, reason))
                continue
            soundings.append(Sounding(name, tops, values, source=fname, **place))
        return SoundingFile(soundings, skipped=skipped)

    def _per_sounding(self, path: Path, table: _Table, cols: dict, chosen: dict) -> SoundingFile:
        fname, dec = path.name, table.decimal_comma
        if cols["first_value"] is None:
            raise ValueError(f"{fname}: no resistivity column was chosen")
        value_cols = _numbered(table.names, chosen["first_value"], "resistivity", fname)
        n = len(value_cols)
        if cols["first_thickness"] is not None:
            kind, what = "thickness", "thickness"
            depth_cols = _numbered(table.names, chosen["first_thickness"], what, fname)
            ok = len(depth_cols) in (n - 1, n)
        elif cols["first_top"] is not None:
            kind, what = "top", "top"
            depth_cols = _numbered(table.names, chosen["first_top"], what, fname)
            ok = len(depth_cols) == n
        else:
            raise ValueError(f"{fname}: no thickness or top column was chosen")
        if not ok:
            raise ValueError(f"{fname}: has {n} resistivity columns but {len(depth_cols)} "
                             f"{what} columns")
        soundings, skipped = [], []
        for row_no, row in enumerate(table.rows, start=1):
            name = (row[cols["name"]].strip() if cols["name"] is not None else "") or str(row_no)
            cells = [row[i] for i in value_cols]
            filled = [i for i, c in enumerate(cells) if c.strip()]
            n_row = filled[-1] + 1 if filled else 0
            values = _numbers(cells[:n_row], dec)
            if kind == "thickness":
                thk = _numbers([row[i] for i in depth_cols[:max(n_row - 1, 0)]], dec)
                tops = np.r_[0.0, np.cumsum(thk)] if n_row else np.empty(0)
                reason = None
            else:
                tops = _numbers([row[i] for i in depth_cols[:n_row]], dec)
                reason = _first_top(tops) if n_row else None
            scalars = {}
            for k in ("x", "y", "elevation", "doi"):
                if cols[k] is None:
                    continue
                if _has_text([row[cols[k]]], dec):
                    reason = reason or _MISFIT
                v = _number(row[cols[k]], dec)
                scalars[k] = float(v) if np.isfinite(v) else None
            if reason:
                skipped.append((name, reason))
                continue
            soundings.append(Sounding(name, tops, values, source=fname, **scalars))
        return SoundingFile(soundings, skipped=skipped)


def _key(name: str) -> str:
    m = re.match(r"[A-Za-z]+|#", name.strip())
    return m.group(0).casefold() if m else ""


def _is_numbered(name: str) -> bool:
    return bool(re.search(r"\d", name.strip()[len(_key(name)):]))


_GUESS = {"value": ("res", "rho", "resistivity"), "thickness": ("thk", "thickness"),
          "depth": ("dep", "depth"), "top": ("top",), "id": ("station", "name", "id"),
          "x": ("x", "easting"), "y": ("y", "northing"), "elevation": ("elevation",),
          "doi": ("doi",)}


def guess_table(path) -> dict:
    """A proposal for the reader's options from the header names: ``Res``/``Rho``/
    ``Resistivity`` the resistivity, ``Thk``/``Thickness`` the thickness, ``Dep``/``Depth``
    the bottom depth (when there is no thickness), ``Station``/``Name``/``ID`` the sounding,
    ``X``/``Easting``, ``Y``/``Northing``, ``Elevation``, ``DOI``; ``#``/``Layer`` and
    uncertainty (``STD``) columns are not used. Numbered resistivity columns (two or more)
    propose one row per sounding. None for an option nothing fits."""
    names = [n for n in table_columns(path) if "std" not in n.casefold()]

    def first(kind: str, numbered: bool | None = None) -> str | None:
        return next((n for n in names if _key(n) in _GUESS[kind]
                     and (numbered is None or _is_numbered(n) == numbered)), None)

    numbered_values = [n for n in names if _key(n) in _GUESS["value"] and _is_numbered(n)]
    if len(numbered_values) >= 2:
        thickness = first("thickness", True)
        return {"layout": "per_sounding", "delimiter": None, "name": first("id"),
                "x": first("x"), "y": first("y"), "elevation": first("elevation"),
                "doi": first("doi"), "first_value": numbered_values[0],
                "first_thickness": thickness,
                "first_top": None if thickness else first("top", True)}
    thickness = first("thickness")
    bottom = None if thickness else first("depth")
    return {"layout": "per_layer", "delimiter": None, "id": first("id"),
            "value": first("value"), "thickness": thickness,
            "top": None if thickness or bottom else first("top"), "bottom": bottom,
            "x": first("x"), "y": first("y"), "elevation": first("elevation")}
