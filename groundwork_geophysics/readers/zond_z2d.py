"""ZondRes2D data file (``.z2d``): the measured readings, and the model the program saved
into the file (no QGIS/Qt).

Layout (ZondRes2D manual, "Data file format", and the program's example files)::

    C1  C2  P1  P2  [C1z ... P1y ...]  ro_a  res  [eta_a]  [weight]
    <one row per reading>           electrode x in metres along the line; * = no electrode
    [*** <x>]                       extra model nodes
    [geocoord x0 y0 x1 y1]
    [topo...]                       topography: rows "x elevation"
    [model]                         the model, see below

The measured value is ``ro_a`` (apparent resistivity, ohm.m). A file with only ``res``
(resistance V/I) gets the apparent resistivity of electrodes on flat ground,
``2 pi res / (1/AM - 1/AN - 1/BM + 1/BN)``, said in the dataset's details; that holds only
for electrodes at the surface and without topography, so a file with buried electrodes,
water or topography and no ``ro_a`` is refused, as is one with a negative ``res`` (the
manual defines it as an absolute value) or with only the signed ``SRes``.
With the option ``value="ip"`` the apparent polarizability ``eta_a`` (in %, as the
manual defines it) is read in its place. Decimal commas are read. A header
``*C1`` marks a remote electrode: it counts as absent in the picture. Nothing of a row is
left out: the weight column (0 to 1, the program's measure of quality) is not applied. The
file numbers no electrodes, so it gives a profile's stations no positions.

Not read, and refused with the reason: files with several IP time or frequency channels
(a first line ``time_#chann``) and time-lapse files (``res1 res2 ...``).

The ``model`` block is not described in the manual; its layout is taken from the example
files: a line of settings, the x of the nodes, the depths of the nodes, one flag per x node,
then for each column between two x nodes a row with one resistivity per layer. Further
tables of the same size follow (zeros in every example); they are not read. The depths
count from the surface, so the model hangs from the profile's heights.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.cell_centres import quads
from ..core.pseudo import remote_electrodes
from ..core.readings import Readings, check, readings_mesh
from ..core.section_mesh import SectionMesh
from .base import Reader, ReaderResult
from .textcols import decode_bytes

_ELECTRODES = ("c1", "c2", "p1", "p2")
_SNIFF_BYTES = 4096
#: a file is searched for its model block up to this size when the format is detected
_MODEL_SNIFF_BYTES = 8_000_000


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def _is_number(text: str) -> bool:
    try:
        _number(text)
        return True
    except ValueError:
        return False


def _header(line: str) -> list[str]:
    return [t.lower() for t in line.split()]


def _is_z2d_header(line: str) -> bool:
    names = [t.lstrip("*") for t in _header(line)]
    return all(e in names for e in _ELECTRODES)


def _head_lines(path: Path, size: int) -> list[str]:
    try:
        with open(path, "rb") as fh:
            text = decode_bytes(fh.read(size))
    except OSError:
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]


def _lines(path: Path) -> list[str]:
    return [line.strip() for line in decode_bytes(path.read_bytes()).splitlines()
            if line.strip()]


def _block_starts(lines: list[str]) -> dict:
    """{"data_end": index after the last reading, "topo": (key, index) or None,
    "model": index or None, "nodes": number of *** lines}."""
    out = {"data_end": len(lines), "topo": None, "model": None, "nodes": 0}
    for i, line in enumerate(lines[1:], start=1):
        first = line.split()[0].lower()
        if first == "***":
            out["nodes"] += 1
        elif first.startswith("topo") and out["topo"] is None:
            out["topo"] = (first, i)
        elif first == "model" and out["model"] is None:
            out["model"] = i
        elif first != "geocoord":
            continue
        out["data_end"] = min(out["data_end"], i)
    return out


def _topography(lines: list[str], blocks: dict) -> tuple[str, int]:
    """(the key as written, number of rows "x elevation") of the topography block."""
    if blocks["topo"] is None:
        return "", 0
    key, at = blocks["topo"]
    count = 0
    first = at + 2 if "#" in key else at + 1        # topo#: a line of settings comes first
    for line in lines[first:]:
        cells = line.split("!")[0].split()
        if len(cells) < 2 or not all(_is_number(c) for c in cells[:2]):
            break
        count += 1
    return key, count


class ZondZ2dReader(Reader):
    name = "zond_z2d"
    label = "ZondRes2D data (.z2d): measured values"

    def sniff(self, path: Path) -> bool:
        head = _head_lines(Path(path), _SNIFF_BYTES)
        return bool(head) and (_is_z2d_header(head[0]) or (
            "time_#chann" in head[0].lower() and len(head) > 1 and _is_z2d_header(head[1])))

    def read(self, path: Path, **options) -> ReaderResult:
        path = Path(path)
        name = path.name
        lines = _lines(path)
        if lines and "time_#chann" in lines[0].lower():
            raise ValueError(f"{name}: this file holds IP values in several time or "
                             "frequency channels; that layout is not read yet (only one "
                             "apparent polarizability per reading, the column eta_a, is)")
        if not lines or not _is_z2d_header(lines[0]):
            raise ValueError(f"{name}: not a ZondRes2D data file (the first line must name "
                             "the columns C1 C2 P1 P2)")
        raw = _header(lines[0])
        names = [t.lstrip("*") for t in raw]
        if len(set(names)) != len(names):
            raise ValueError(f"{name}: a column name appears twice in '{lines[0]}'")
        if any(n.startswith("res") and n[3:].isdigit() for n in names):
            raise ValueError(f"{name}: this is a time-lapse file (columns res1, res2, ...); "
                             "one picture per file is read, so save the time step you want "
                             "as a file of its own in ZondRes2D")
        blocks = _block_starts(lines)
        table = np.full((blocks["data_end"] - 1, len(names)), np.nan)
        for r, line in enumerate(lines[1:blocks["data_end"]]):
            cells = line.split()
            if len(cells) != len(names):
                raise ValueError(f"{name}: reading {r + 1} has {len(cells)} values for the "
                                 f"{len(names)} columns '{' '.join(raw)}'")
            for c, cell in enumerate(cells):
                if cell == "*":
                    continue
                try:
                    table[r, c] = _number(cell)
                except ValueError:
                    raise ValueError(f"{name}: reading {r + 1}, column {raw[c]}: "
                                     f"'{cell}' is not a number") from None
        if not len(table):
            raise ValueError(f"{name}: the file has no readings")
        col = {n: table[:, k] for k, n in enumerate(names)}
        given = {e: col[e] for e in _ELECTRODES}        # as written, remote ones too
        for k, n in enumerate(names):
            if raw[k].startswith("*") and n in _ELECTRODES:
                col[n] = np.full(len(table), np.nan)             # a remote electrode
        pos = self._positions(col)
        topo_key, topo_rows = _topography(lines, blocks)
        buried = any(np.nansum(np.abs(col[e + "z"])) > 0 for e in _ELECTRODES
                     if e + "z" in col)
        want_ip = options.get("value") == "ip"
        note = ""
        if want_ip:
            if "eta_a" not in col:
                raise ValueError(f"{name}: no IP values (a column eta_a) in "
                                 f"'{' '.join(raw)}'")
            measured, quantity, unit = col["eta_a"], "polarizability", "%"
        elif "ro_a" in col:
            measured, quantity, unit = col["ro_a"], "resistivity", "ohm.m"
        elif "res" in col:
            if buried or topo_key:
                raise ValueError(
                    f"{name}: the file gives resistances (res) and no apparent "
                    "resistivity (ro_a), with " + ("electrodes below the surface"
                                                   if buried else "topography")
                    + ": the geometric factor of such a layout is not worked out here. "
                    "Save the data with apparent resistivities in ZondRes2D.")
            if np.nanmin(col["res"]) < 0:
                raise ValueError(f"{name}: the column res holds negative resistances (it "
                                 "is an absolute value in ZondRes2D); no apparent "
                                 "resistivity is worked out from them")
            measured = col["res"] * self._flat_factor(col, given)
            quantity, unit = "resistivity", "ohm.m"
            note = "apparent resistivity worked out from res for electrodes on flat ground"
        else:
            raise ValueError(f"{name}: no measured value (ro_a or res) in "
                             f"'{' '.join(raw)}'")
        if not (np.isfinite(pos["c1"]) | np.isfinite(pos["c2"])).all() or \
                not (np.isfinite(pos["p1"]) | np.isfinite(pos["p2"])).all():
            raise ValueError(f"{name}: a reading has no current or no potential electrode "
                             "on the line")
        readings = Readings(pos["c1"], pos["c2"], pos["p1"], pos["p2"], measured,
                            np.full(len(table), np.nan), has_calculated=False,
                            quantity=quantity, unit=unit)
        check(readings)
        mesh = readings_mesh(readings, "measured")
        used = np.unique(np.concatenate([pos[e][np.isfinite(pos[e])] for e in _ELECTRODES]))
        provenance = {
            "reader": self.name, "source_name": name,
            "kind": "ip_measured" if want_ip else "ert_measured",
            "has_ip": "eta_a" in col,
            "has_model": blocks["model"] is not None,
            "n_readings": int(len(table)), "n_electrodes": int(len(used)),
            "columns": raw,
            "topography": topo_key, "topography_points": topo_rows,
            "electrodes_beside_line": any(e + "y" in col for e in _ELECTRODES),
            "electrodes_below_surface": bool(buried),
        }
        if note:
            provenance["note"] = note
        return ReaderResult(mesh, "depth", provenance)

    @staticmethod
    def _positions(col: dict) -> dict:
        """Electrode x per reading, a remote electrode (far off the line) as absent."""
        every = np.concatenate([col[e] for e in _ELECTRODES])
        finite = np.isfinite(every)
        places = np.unique(every[finite])
        remote = places[remote_electrodes(places)] if len(places) > 2 else np.array([])
        return {e: np.where(np.isin(col[e], remote), np.nan, col[e]) for e in _ELECTRODES}

    @staticmethod
    def _flat_factor(col: dict, pos: dict) -> np.ndarray:
        """Geometric factor of electrodes on flat ground; an absent electrode is at
        infinity. Electrodes beside the line (y columns) keep their true distance."""
        def y(e):
            v = col.get(e + "y")
            return np.zeros(len(pos[e])) if v is None else np.nan_to_num(v)

        def inverse(e1, e2):
            d = np.hypot(pos[e1] - pos[e2], y(e1) - y(e2))
            return np.where(np.isfinite(d) & (d > 0), 1.0 / np.where(d > 0, d, 1.0), 0.0)

        total = inverse("c1", "p1") - inverse("c1", "p2") - inverse("c2", "p1") \
            + inverse("c2", "p2")
        return np.abs(2.0 * np.pi / np.where(total != 0, total, np.nan))


class ZondZ2dModelReader(Reader):
    name = "zond_z2d_model"
    label = "ZondRes2D data (.z2d): the model saved in the file"

    def sniff(self, path: Path) -> bool:
        path = Path(path)
        head = _head_lines(path, _SNIFF_BYTES)
        if not head or not _is_z2d_header(head[0]):
            return False
        return any(line.lower() == "model" for line in _head_lines(path, _MODEL_SNIFF_BYTES))

    def read(self, path: Path, **options) -> ReaderResult:
        path = Path(path)
        name = path.name
        lines = _lines(path)
        if not lines or not _is_z2d_header(lines[0]):
            raise ValueError(f"{name}: not a ZondRes2D data file (the first line must name "
                             "the columns C1 C2 P1 P2)")
        blocks = _block_starts(lines)
        if blocks["model"] is None:
            raise ValueError(f"{name}: this file holds measured data and no model. Save the "
                             "file in ZondRes2D after the inversion (with the model), or "
                             "export the model as an XYZ text file.")
        if options.get("value") == "ip":
            raise ValueError(f"{name}: no IP values are read from the model in a ZondRes2D "
                             "file (only its resistivities are); export the polarizability "
                             "model as a text file")
        at = blocks["model"]
        try:
            x = np.array([_number(c) for c in lines[at + 2].split()])
            depth = np.array([_number(c) for c in lines[at + 3].split()])
            n_cols, n_layers = len(x) - 1, len(depth) - 1
            rows = [[_number(c) for c in line.split()]
                    for line in lines[at + 5:at + 5 + n_cols]]
        except (IndexError, ValueError):
            raise ValueError(f"{name}: the model in this file cannot be read (a line is "
                             "not numbers)") from None
        if n_cols < 1 or n_layers < 1 or (np.diff(x) <= 0).any() or (np.diff(depth) <= 0).any():
            raise ValueError(f"{name}: the model's node positions or depths do not increase")
        if len(rows) != n_cols or any(len(r) != n_layers for r in rows):
            raise ValueError(f"{name}: the model does not hold {n_cols} columns of "
                             f"{n_layers} values, as its nodes say")
        values = np.array(rows)                               # (column, layer)
        if (values <= 0).any():
            raise ValueError(f"{name}: {int((values <= 0).sum())} resistivity value(s) of "
                             "the model are zero or negative (invalid data)")
        ci, li = np.meshgrid(np.arange(n_cols), np.arange(n_layers), indexing="ij")
        boxes = np.column_stack([x[ci.ravel()], x[ci.ravel() + 1],
                                 depth[li.ravel()], depth[li.ravel() + 1]])
        verts, cells = quads(boxes)
        mesh = SectionMesh(verts, cells, values.ravel())
        topo_key, topo_rows = _topography(lines, blocks)
        return ReaderResult(mesh, "depth", {
            "reader": self.name, "source_name": name,
            "n_columns": int(n_cols), "n_layers": int(n_layers), "n_blocks": int(values.size),
            "uniform": bool(np.ptp(values) == 0),
            "settings": lines[at + 1],
            "topography": topo_key, "topography_points": topo_rows,
        })
