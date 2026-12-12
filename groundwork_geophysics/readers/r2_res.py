"""R2 / ResIPy ``f00N_res.dat`` reader (no QGIS/Qt).

Layout verified against ResIPy source (gitlab.com/hkex/resipy, src/resipy/meshTools.py,
Mesh.writeAttr): for 2D meshes, tab-separated, no header, one row per element centroid:
``x  z  value  log10(value)`` (z = elevation); 3D meshes write ``x y z value log10`` (five
columns), which this reader rejects. File name pattern ``f\\d{3}_res.dat`` (R2 iteration
output), N gives the iteration / file index. A renamed file is recognised by content:
four columns where column 3 is log10 of column 2.

cR2 (complex resistivity) writes the same file name with, per its manual, seven columns:
``x  z  magnitude  phase (mrad)  log10(magnitude)  log10(real conductivity)
log10(imaginary conductivity)``; the last one is left out on rows where it has no value
(a positive phase), and both conductivities on some rows of real files, so rows hold five
to seven numbers. The magnitude is read as the
resistivity; with the option ``value="ip"`` the phase is read instead.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .base import (Reader, ReaderResult, chosen_z_kind, is_log10_pair, mesh_from_points,
                   mesh_from_resistivity_points)
from .textcols import read_columns, sniff_columns

_NAME = re.compile(r"f(\d{3})_res\.dat", re.IGNORECASE)


def _cr2_rows(path: Path, limit: int | None = None) -> np.ndarray | None:
    """(rows, 5) x, z, magnitude, phase, log10(magnitude) of a cR2 result, or None when the
    file is not one: every row five to seven numbers and not every row five (that is a 3D
    R2 result), column 5 the log10 of column 3."""
    rows, widths = [], set()
    try:
        with open(path, "r", encoding="latin-1") as fh:
            for line in fh:
                cells = line.split()
                if not cells:
                    continue
                if len(cells) not in (5, 6, 7):
                    return None
                widths.add(len(cells))
                rows.append([float(c) for c in cells[:5]])
                if limit is not None and len(rows) >= limit:
                    break
    except (OSError, ValueError):
        return None
    arr = np.array(rows, dtype=float)
    return arr if len(arr) and widths != {5} and is_log10_pair(arr, 2, 4) else None


class R2ResReader(Reader):
    name = "r2_res_dat"
    label = "R2 / ResIPy resistivity (f00N_res.dat)"

    def sniff(self, path: Path) -> bool:
        if _NAME.fullmatch(Path(path).name) is not None:
            return True
        probe = sniff_columns(path)
        if probe is not None and probe[1].shape[1] == 4 and is_log10_pair(probe[1], 2, 3):
            return True
        return _cr2_rows(Path(path), 20) is not None

    def read(self, path: Path, **options) -> ReaderResult:
        path = Path(path)
        want_ip = options.get("value") == "ip"
        cr2 = _cr2_rows(path)
        if cr2 is not None:
            z_kind = chosen_z_kind(options, "elevation")
            if want_ip:
                mesh, n_masked, kind = mesh_from_points(cr2[:, 0], cr2[:, 1], cr2[:, 3],
                                                        path.name, z_kind, "phase", "mrad")
            else:
                mesh, n_masked, kind = mesh_from_resistivity_points(
                    cr2[:, 0], cr2[:, 1], cr2[:, 2], path.name, z_kind)
            m = _NAME.fullmatch(path.name)
            index = int(m.group(1)) if m else None
            return ReaderResult(mesh, z_kind, {
                "reader": self.name, "source_name": path.name, "file_index": index,
                "iteration": index, "n_points": int(len(cr2)), "n_masked": n_masked,
                "reconstruction": kind, "software": "cR2", "has_ip": True})
        if want_ip:
            raise ValueError(f"{path.name}: no IP values: this is an R2 resistivity result "
                             "(a cR2 result holds magnitude and phase)")
        _header, arr = read_columns(path)
        if arr.shape[1] == 5:
            raise ValueError(f"{path.name}: 5 columns look like a 3D R2 result (x y z rho log rho); "
                             "only 2D sections (4 columns) are supported")
        if arr.shape[1] != 4:
            raise ValueError(f"{path.name}: expected 4 columns (x, z, resistivity, log10), "
                             f"found {arr.shape[1]}")
        z_kind = chosen_z_kind(options, "elevation")
        mesh, n_masked, kind = mesh_from_resistivity_points(arr[:, 0], arr[:, 1], arr[:, 2],
                                                            path.name, z_kind)
        m = _NAME.fullmatch(path.name)
        index = int(m.group(1)) if m else None
        return ReaderResult(mesh, z_kind, {
            "reader": self.name,
            "source_name": path.name,
            "file_index": index,
            "iteration": index,
            "n_points": int(arr.shape[0]),
            "n_masked": n_masked,
            "reconstruction": kind,
        })
