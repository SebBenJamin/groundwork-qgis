"""RES2DINV inversion result (``.INV``) reader (no QGIS/Qt).

Layout, worked out from result files of RES2DINV 3.54 (Wenner data, no topography, no IP)
and checked against the program's own picture of one of them; not verified against the
program's documentation:

* the data file is repeated first: title, unit electrode spacing, array type, number of
  readings, kind of x location, IP flag, then one reading per line;
* ``INVERSION RESULTS`` with ``INITIAL RMS ERROR``, ``NUMBER OF LAYERS``, ``NUMBER OF BLOCKS``;
* per ``ITERATION n``: ``MODEL RESISTIVITY``, then per ``LAYER k`` a line ``blocks, depth of
  the layer's bottom`` (the last layer has no depth), one line ``right edge, resistivity``
  per block and the last block's resistivity alone on a line; then ``CALCULATED APPARENT
  RESISTIVITY``;
* after the last iteration a table ``Block No.  Sensitivity  % Uncertainity`` (blocks layer
  by layer from the top, left to right) and a table of the RMS error per iteration.

The blocks of a layer are equally wide: the first begins one width before its right edge,
the last ends one width after the edge before it. The last layer is drawn as thick as the
layers grow (the thickness before it times the last growth factor), as the program draws
it. Depths are below the surface, distances along the line as in the data.

Not read: files with IP values (their layout is not known here), the readings and the
calculated apparent resistivities.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from ..core.cell_centres import quads
from ..core.section_mesh import SectionMesh
from .base import Reader, ReaderResult
from .textcols import decode_bytes

_RESULTS = "INVERSION RESULTS"
_ITERATION = re.compile(r"ITERATION\s+(\d+)\s*$", re.IGNORECASE)
_LAYER = re.compile(r"LAYER\s+(\d+)\s*$", re.IGNORECASE)
_RMS_ROW = re.compile(r"\s*(\d+)\s+[-\d.]+\s+[-\d.]+\s+([-\d.]+)\s*$")
_SNIFF_BYTES = 4096


def _numbers(line: str) -> list[float]:
    """The numbers of a comma or blank separated line; ValueError when a cell is not one."""
    return [float(cell) for cell in line.replace(",", " ").split()]


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


class Res2dinvInvReader(Reader):
    name = "res2dinv_inv"
    label = "RES2DINV inversion result (.INV)"

    def sniff(self, path: Path) -> bool:
        path = Path(path)
        if path.suffix.lower() != ".inv":
            return False
        try:
            with open(path, "rb") as f:
                head = decode_bytes(f.read(_SNIFF_BYTES)).splitlines()
        except OSError:
            return False
        # title, spacing, array type, number of readings, x location, IP flag
        return len(head) > 6 and all(_is_number(line.strip()) for line in head[1:6])

    def read(self, path: Path, **options) -> ReaderResult:
        path = Path(path)
        lines = [line.strip() for line in decode_bytes(path.read_bytes()).splitlines()]
        name = path.name
        if len(lines) < 7 or not all(_is_number(line) for line in lines[1:6]):
            raise ValueError(f"{name}: this is not a RES2DINV result file (the six header "
                             "lines are missing)")
        if _RESULTS not in lines:
            raise ValueError(f"{name}: no inversion results in this file: it looks like a "
                             "RES2DINV data file. Add the result file (.INV) the program "
                             "saved after the inversion.")
        if int(float(lines[5])) != 0:
            raise ValueError(f"{name}: this result holds IP values; that layout is not "
                             "read yet (only resistivity results are)")
        start = lines.index(_RESULTS)
        iterations = self._iterations(lines, start, name)
        if not iterations:
            raise ValueError(f"{name}: the file holds no iteration with model resistivities")
        wanted = options.get("iteration")
        if wanted is None:
            number = max(iterations)
        elif int(wanted) in iterations:
            number = int(wanted)
        else:
            raise ValueError(f"{name}: no iteration {wanted} (the file holds "
                             f"{min(iterations)} to {max(iterations)})")
        layers = self._layers(lines, iterations[number], name)
        boxes, values, extended = self._boxes(layers, name)
        stated = self._stated(lines, start, "NUMBER OF BLOCKS")
        if stated is not None and stated != len(values):
            raise ValueError(f"{name}: the file says {stated} blocks, its layers hold "
                             f"{len(values)}")
        if (values <= 0).any():
            raise ValueError(f"{name}: {int((values <= 0).sum())} resistivity value(s) are "
                             "zero or negative (invalid data)")
        sensitivity = self._sensitivity(lines, start, len(values))
        verts, cells = quads(boxes)
        mesh = SectionMesh(verts, cells, values, coverage=sensitivity)
        rms = self._rms(lines, start)
        provenance = {
            "reader": self.name,
            "source_name": name,
            "title": lines[0],
            "unit_electrode_spacing": float(lines[1]),
            "array_type": int(float(lines[2])),
            "n_readings": int(float(lines[3])),
            "iteration": number,
            "iterations": sorted(iterations),
            "n_layers": len(layers),
            "n_blocks": int(len(values)),
            "last_layer_bottom": extended,
            "has_sensitivity": sensitivity is not None,
            "software": next((line for line in reversed(lines)
                              if line.upper().startswith("RES2DINV")), ""),
        }
        if number in rms:
            provenance["rms_percent"] = rms[number]
        return ReaderResult(mesh, "depth", provenance)

    # -- parts of the file ------------------------------------------------------------------
    @staticmethod
    def _stated(lines: list, start: int, heading: str) -> int | None:
        """The whole number on the line after ``heading``, or None."""
        for i in range(start, min(start + 12, len(lines) - 1)):
            if lines[i].upper() == heading and _is_number(lines[i + 1]):
                return int(float(lines[i + 1]))
        return None

    @staticmethod
    def _iterations(lines: list, start: int, name: str) -> dict:
        """{iteration number: index of its MODEL RESISTIVITY line}."""
        found = {}
        for i in range(start, len(lines)):
            m = _ITERATION.match(lines[i])
            if m and i + 1 < len(lines) and lines[i + 1].upper() == "MODEL RESISTIVITY":
                found[int(m.group(1))] = i + 1
        return found

    @staticmethod
    def _layers(lines: list, at: int, name: str) -> list:
        """[(bottom depth or None, right edges, resistivities)] of the iteration whose
        MODEL RESISTIVITY line is ``at``, top layer first."""
        layers, i = [], at + 1
        while i < len(lines) and _LAYER.match(lines[i]):
            number = int(_LAYER.match(lines[i]).group(1))
            try:
                head = _numbers(lines[i + 1])
                count = int(head[0])
                bottom = head[1] if len(head) > 1 else None
                rows = [_numbers(line) for line in lines[i + 2:i + 2 + count]]
            except (ValueError, IndexError):
                raise ValueError(f"{name}: layer {number} cannot be read (a line is not "
                                 "numbers)") from None
            if len(rows) != count or any(len(r) != 2 for r in rows[:-1]) \
                    or len(rows[-1]) != 1:
                raise ValueError(f"{name}: layer {number} does not hold the {count} blocks "
                                 "its first line says")
            layers.append((bottom, np.array([r[0] for r in rows[:-1]]),
                           np.array([r[-1] for r in rows])))
            i += 2 + count
        if not layers:
            raise ValueError(f"{name}: the iteration holds no layer")
        return layers

    @staticmethod
    def _boxes(layers: list, name: str) -> tuple[np.ndarray, np.ndarray, float]:
        """(boxes (n, 4) x left, x right, depth top, depth bottom; values; the bottom given
        to the last layer), blocks layer by layer."""
        bottoms = [b for b, _e, _v in layers]
        if any(b is None for b in bottoms[:-1]):
            raise ValueError(f"{name}: a layer above the last one has no depth")
        tops = [0.0] + [float(b) for b in bottoms[:-1]]
        last = bottoms[-1]
        if last is None:                            # as thick as the layers grow
            thick = np.diff(np.array(tops))
            if len(thick) == 0:
                raise ValueError(f"{name}: the only layer has no depth")
            growth = thick[-1] / thick[-2] if len(thick) > 1 and thick[-2] > 0 else 1.0
            last = tops[-1] + thick[-1] * growth
        boxes, values = [], []
        for (_b, edges, v), top, bottom in zip(layers, tops, bottoms[:-1] + [last]):
            if len(edges) == 0:
                raise ValueError(f"{name}: a layer of one block has no edge to place it by")
            width = float(np.median(np.diff(edges))) if len(edges) > 1 else None
            if width is None or width <= 0:
                raise ValueError(f"{name}: the block edges of a layer do not increase")
            right = np.r_[edges, edges[-1] + width]
            left = np.r_[edges[0] - width, edges]
            boxes.append(np.column_stack([left, right, np.full(len(v), top),
                                          np.full(len(v), bottom)]))
            values.append(v)
        return np.vstack(boxes), np.concatenate(values), float(last)

    @staticmethod
    def _sensitivity(lines: list, start: int, n_blocks: int) -> np.ndarray | None:
        """The sensitivity of each block, or None when the file has no such table or it
        does not hold every block."""
        head = next((i for i in range(start, len(lines))
                     if lines[i].lower().startswith("block no.")), None)
        if head is None:
            return None
        out = []
        for line in lines[head + 1:head + 1 + n_blocks]:
            cells = line.split()
            if len(cells) < 2 or not all(_is_number(c) for c in cells[:2]) \
                    or int(float(cells[0])) != len(out) + 1:
                return None
            out.append(float(cells[1]))
        return np.array(out) if len(out) == n_blocks else None

    @staticmethod
    def _rms(lines: list, start: int) -> dict:
        """{iteration: RMS error in %} from the table at the end of the file."""
        head = next((i for i in range(len(lines) - 1, start, -1)
                     if lines[i].lower().startswith("iteration")
                     and "rms error" in lines[i].lower()), None)
        out = {}
        if head is not None:
            for line in lines[head + 1:]:
                m = _RMS_ROW.match(line)
                if not m:
                    break
                out[int(m.group(1))] = float(m.group(2))
        return out
