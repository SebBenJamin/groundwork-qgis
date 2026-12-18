"""Aarhus Workbench and SPIA layered models: the ``.xyz`` export and its CSV twin (no QGIS/Qt).

Covers two layouts and refuses the rest:

* the ``.xyz`` export: a header block of lines starting with ``/`` (a key line, then its
  value line(s)); the last of them names the columns; whitespace-separated rows follow. Read
  from the header: ``DUMMY`` (default 9999), ``NUMBER OF LAYERS`` / ``NUMLAYER``,
  ``COORDINATE SYSTEM`` / ``EPSG`` and ``DATA TYPE`` / ``DATATYPE`` (``DTTEM``/``DTTTEM``:
  TEM). A SPIA model name may hold blanks; it takes the values a row has beyond the columns.
* the comma-separated twin: the column line first, no header block; dummy 9999, CRS and
  method unknown.

Columns are found by name, in any case. Layer columns end in their layer number
(``RHO_I_3``, ``RHO_3``, ``RHO[2]``, ``RHO_I[2]``), counted from the smallest number present
(0 or 1). Resistivity from ``RHO``, else ``1000 / SIGMA`` (mS/m); tops from ``DEP_TOP``, else
the summed ``THK``, else ``DEP_BOT`` shifted down one layer. Columns with ``STD`` are
uncertainties and not read. The dummy value anywhere means "missing".
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import numpy as np

from ..core.soundings import Sounding
from .sounding_types import SoundingFile, SoundingReader, in_layer_order, layer_columns

DEFAULT_DUMMY = 9999.0
_SNIFF_BYTES = 8192
_LAYER = re.compile(r"^(RHO|SIGMA|DEP_TOP|DEP_BOT|THK)(?:_I)?(?:_(\d+)|\[(\d+)\])$")
_LAYER_KEYS = ("NUMBER OF LAYERS", "NUMLAYER")
_POSITIONS = (("UTMX", "UTMY"), ("X", "Y"), ("EASTING", "NORTHING"), ("E_UTM*", "N_UTM*"))
_TOP_TOLERANCE = 0.005          # metres: a first top this close to 0 is the top
#: identifiers (line and record numbers) are never the dummy value: 9999 is a record
_NO_DUMMY = float("nan")


def _layer_column(name: str) -> tuple[str, int] | None:
    """``(kind, number)`` of a layer column, None for any other column."""
    name = name.strip().upper()
    if "STD" in name:
        return None
    m = _LAYER.match(name)
    return (m.group(1), int(m.group(2) or m.group(3))) if m else None


def _columns(line: str) -> list[str]:
    return [c.strip() for c in line.split(",")] if "," in line else line.split()


def _index(cols: list[str], *names: str) -> int | None:
    """Index of the first of ``names`` present (``NAME*``: a column starting with NAME)."""
    upper = [c.upper() for c in cols]
    for n in names:
        if n.endswith("*"):
            hit = next((i for i, c in enumerate(upper) if c.startswith(n[:-1])), None)
        else:
            hit = upper.index(n) if n in upper else None
        if hit is not None:
            return hit
    return None


def _header_value(header: list[str], *keys: str) -> str | None:
    """The value line after the first of ``keys`` found as a key line of the header."""
    texts = [h.strip()[1:].strip() for h in header]
    for key in keys:
        for i, t in enumerate(texts[:-1]):
            if t.upper() == key:
                return texts[i + 1]
    return None


def _crs(value: str | None) -> str:
    if not value:
        return ""
    m = re.search(r"epsg\s*:\s*(\d+)", value, re.IGNORECASE) or re.match(r"\s*(\d{4,6})\b", value)
    return f"EPSG:{m.group(1)}" if m else ""


def _number(text: str | None) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _text(token: str | None, dummy: float) -> str:
    """A text field as written; "" when missing or the dummy; whole numbers without ".0"."""
    text = (token or "").strip()
    v = _number(text)
    if v is None:
        return text
    if _is_dummy(v, dummy) or not np.isfinite(v):
        return ""
    return str(int(v)) if v.is_integer() else text


def _field(tokens: list[str], i: int | None) -> str | None:
    return tokens[i] if i is not None and i < len(tokens) else None


def _is_dummy(v, dummy: float):
    return np.abs(np.asarray(v, dtype=float) - dummy) <= 1e-6 * max(1.0, abs(dummy))


def _floats(rows: list[list[str]], width: int) -> tuple[np.ndarray, np.ndarray]:
    """The rows as a float array (an empty field is nan) and, per row, whether a field holds
    something that is not a number: such a row does not fit its columns."""
    if not rows:
        return np.empty((0, width)), np.zeros(0, dtype=bool)
    try:
        return np.array(rows, dtype=float), np.zeros(len(rows), dtype=bool)
    except ValueError:
        out = np.full((len(rows), width), np.nan)
        bad = np.zeros(len(rows), dtype=bool)
        for i, row in enumerate(rows):
            for j, tok in enumerate(row):
                v = _number(tok)
                if v is not None:
                    out[i, j] = v
                elif tok.strip():
                    bad[i] = True
        return out, bad


def _layers(cols: list[str]) -> tuple[dict[str, list[int]], dict[str, int]]:
    """Per layer kind, the column indices in layer order, and per kind whose numbers are not
    consecutive (left out of the first) the first missing number."""
    out, gaps = {}, {}
    for kind, by_number in layer_columns(cols, _layer_column).items():
        indices, gap = in_layer_order(by_number)
        if gap is None:
            out[kind] = indices
        else:
            gaps[kind] = gap
    return out, gaps


def _name_with_blanks(raw: str, tokens: list[str], width: int, i_name: int,
                      i_line: int | None) -> list[str]:
    """The row's tokens with the surplus taken into the name column (a SPIA name such as
    "Station1_Smooth inv.  #5 *", blanks kept), when the value after the name is then a
    number as its column expects; else ``tokens`` unchanged (the row does not fit)."""
    extra = len(tokens) - width
    after = i_name + extra + 1
    # the value after the name must be a number, unless the next column is the line, which
    # may be text such as "L2"
    if after < len(tokens) and i_name + 1 != i_line and _number(tokens[after]) is None:
        return tokens
    spans = [m.span() for m in re.finditer(r"\S+", raw)]
    joined = raw[spans[i_name][0]:spans[i_name + extra][1]]
    return tokens[:i_name] + [joined] + tokens[after:]


class WorkbenchXyzReader(SoundingReader):
    name = "workbench_xyz"
    label = "Aarhus Workbench / SPIA model"

    def sniff(self, path: Path) -> bool:
        try:
            with open(path, "rb") as fh:
                head = fh.read(_SNIFF_BYTES)
        except OSError:
            return False
        if not head or b"\0" in head:
            return False
        lines = head.decode("utf-8-sig", "replace").splitlines()
        first = lines[0].strip() if lines else ""
        if first.startswith("/"):
            if any(ln.strip()[1:].strip().upper() in _LAYER_KEYS
                   for ln in lines if ln.strip().startswith("/")):
                return True
            first = first[1:]                  # a column line marked with "/", no header
        kinds = [k[0] for k in map(_layer_column, _columns(first)) if k]
        return (kinds.count("RHO") >= 2 or kinds.count("SIGMA") >= 2) and \
            any(k in ("DEP_TOP", "DEP_BOT", "THK") for k in kinds)

    def read(self, path: Path, **options) -> SoundingFile:
        path = Path(path)
        fname = path.name
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            raise ValueError(f"{fname}: could not be opened ({exc.strerror or exc})") from None
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if not lines:
            raise ValueError(f"{fname}: the file is empty")

        header: list[str] = []
        while len(header) < len(lines) and lines[len(header)].lstrip().startswith("/"):
            header.append(lines[len(header)])
        if header:
            column_line, data = header[-1].lstrip()[1:], lines[len(header):]
        else:
            column_line, data = lines[0], lines[1:]
        dummy = _number((_header_value(header, "DUMMY") or "").split(" ")[0])
        dummy = DEFAULT_DUMMY if dummy is None else dummy
        data_type = (_header_value(header, "DATA TYPE", "DATATYPE") or "").upper()
        method = "tem" if data_type.startswith(("DTTEM", "DTTTEM")) else ""
        crs = _crs(_header_value(header, "COORDINATE SYSTEM", "EPSG"))
        stated = _number((_header_value(header, *_LAYER_KEYS) or "").split(" ")[0])

        comma = "," in column_line
        cols = _columns(column_line)
        layers, gaps = _layers(cols)
        notes = []
        if "RHO" in gaps or ("SIGMA" in gaps and "RHO" not in layers):
            kind, what = ("RHO", "resistivity") if "RHO" in gaps else ("SIGMA", "conductivity")
            raise ValueError(f"{fname}: has no {what} column for layer {gaps[kind]}")
        if "RHO" in layers:
            value_cols, conductivity = layers["RHO"], False
        elif "SIGMA" in layers:
            value_cols, conductivity = layers["SIGMA"], True
            notes.append("Conductivity (mS/m) was converted to resistivity.")
        else:
            raise ValueError(f"{fname}: has no layer resistivities")
        n = len(value_cols)
        if stated is not None and int(stated) != n:
            raise ValueError(f"{fname}: says {int(stated)} layers but has {n} resistivity columns")
        depth_kind, depth_cols = None, []
        if n > 1:
            for kind, want in (("DEP_TOP", n), ("THK", n - 1), ("DEP_BOT", n - 1)):
                if len(layers.get(kind, ())) == want:
                    depth_kind, depth_cols = kind, layers[kind]
                    break
            else:
                raise ValueError(f"{fname}: has no layer depths or thicknesses")

        pos = next((p for p in ((_index(cols, a), _index(cols, b)) for a, b in _POSITIONS)
                    if None not in p), (None, None))
        scalars = {"x": pos[0], "y": pos[1], "elevation": _index(cols, "ELEVATION"),
                   "doi": _index(cols, "DOI_STANDARD", "DOI"),
                   "doi_conservative": _index(cols, "DOI_CONSERVATIVE"),
                   "residual": _index(cols, "RESDATA")}
        i_line = _index(cols, "LINE_NO", "LINE")
        i_name = _index(cols, "MODEL_NAME", "STATION", "NAME")
        i_record = _index(cols, "RECORD", "FID")
        scalar_names = [k for k, v in scalars.items() if v is not None]
        numeric = value_cols + depth_cols + [scalars[k] for k in scalar_names]

        rows = csv.reader(data) if comma else (ln.split() for ln in data)
        width = len(cols)
        tokens_kept, names, line_texts, skipped, given = [], [], [], [], []
        for row_no, (raw, tokens) in enumerate(zip(data, rows), start=1):
            if raw.lstrip().startswith("/"):
                continue
            if len(tokens) > width and not comma and i_name is not None:
                tokens = _name_with_blanks(raw, tokens, width, i_name, i_line)
            line = _text(_field(tokens, i_line), _NO_DUMMY)    # an identifier, never a dummy
            name = (_field(tokens, i_name) or "").strip()
            if _number(name) is not None and _is_dummy(_number(name), dummy):
                name = ""
            in_file = name
            if not name:
                record = _text(_field(tokens, i_record), _NO_DUMMY) or str(row_no)
                name = f"{line}/{record}" if line else record
            if len(tokens) < width:
                skipped.append((name, "the row is cut short"))
                continue
            if len(tokens) > width:
                skipped.append((name, "the row's values do not fit its columns"))
                continue
            tokens_kept.append([tokens[i] for i in numeric])
            names.append(name)
            given.append(in_file)
            line_texts.append(line)

        a, misfit = _floats(tokens_kept, len(numeric))
        a[_is_dummy(a, dummy)] = np.nan
        values = a[:, :n]
        if conductivity:
            with np.errstate(divide="ignore", invalid="ignore"):
                values = np.where(values > 0, 1000.0 / values, values)
        d = a[:, n:n + len(depth_cols)]
        if depth_kind == "DEP_TOP":
            tops = d.copy()
        elif depth_kind == "THK":
            tops = np.column_stack([np.zeros(len(d)), np.cumsum(d, axis=1)])
        elif depth_kind == "DEP_BOT":
            tops = np.column_stack([np.zeros(len(d)), d])
        else:
            tops = np.zeros((len(a), 1))
        near_zero = np.abs(tops[:, 0]) <= _TOP_TOLERANCE
        tops[near_zero, 0] = 0.0
        extras = a[:, n + len(depth_cols):]

        soundings = []
        for i, name in enumerate(names):
            if misfit[i]:
                skipped.append((name, "the row's values do not fit its columns"))
                continue
            if np.isfinite(tops[i, 0]) and not near_zero[i]:
                skipped.append((name, "the first layer does not start at the top"))
                continue
            kw = {k: (float(extras[i, j]) if np.isfinite(extras[i, j]) else None)
                  for j, k in enumerate(scalar_names)}
            soundings.append(Sounding(name, tops[i], values[i], line=line_texts[i], crs=crs,
                                      source=fname, name_in_file=given[i], **kw))
        return SoundingFile(soundings, method=method, crs=crs, skipped=skipped, notes=notes)
