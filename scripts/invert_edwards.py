"""Invert the raw ERT readings of two Edwards lines once, offline, with pyGIMLi, and save the
models as text tables (distance, elevation, resistivity) for the Edwards demo.

Runs in its own Python environment with pyGIMLi, never inside QGIS:

    uv venv .cache/pygimli_env --python 3.11
    uv pip install --python .cache/pygimli_env/Scripts/python.exe pygimli scipy
    .cache/pygimli_env/Scripts/python.exe scripts/invert_edwards.py [L2NS0610 L5NS0604]

Input: the raw readings (``*_data.stg``) and terrain files (``*_terrain.trn``) of the U.S.
Geological Survey data release https://doi.org/10.5066/P9ZGZTA4 (public domain), its child
item "Electrical Resistivity Tomography Data at Edwards Air Force Research Laboratory",
unpacked to ``.cache/soundings/edwards/ert/Rawdata`` and ``.../Terrainfiles`` (git-ignored).

What is done: geometric factors from the electrode positions of the terrain file (they agree
with the instrument's apparent resistivities within 0.3 % in the median); readings that are
negative or more than 20 times off the median are left out; 3 % error; lambda 20, z weight
0.5. When the first pass fits worse than 5 %, the readings it misses by more than 25 % are
left out and the inversion is run once more. Only cells within the reach of the longest
spreads are written (0.19 of the spread, less towards the line's ends).

Outputs go to scripts/data/edwards/ (committed: the demo build reads them, so it needs no
pyGIMLi): ``<line>_pygimli_model.txt`` and ``<line>_pygimli.json`` (readings kept, fit,
settings). These are not U.S. Geological Survey models.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "soundings" / "edwards" / "ert"
OUT = ROOT / "scripts" / "data" / "edwards"
LINES = ("L2NS0610", "L5NS0604")
SPACING = 9.0                   # m: the nominal electrode spacing the readings' positions use
ERROR = 0.03
OFF_MEDIAN = 20.0               # times: readings further from the median are left out
SECOND_PASS_OVER = 5.0          # percent fit of the first pass
CUT = 25.0                      # percent misfit of a reading left out in the second pass
REACH = 0.19                    # of the spread
INVERT = {"lam": 20.0, "zWeight": 0.5}
MESH = {"paraDepth": 120.0, "paraMaxCellSize": 60.0, "quality": 33.5}


def read(stem: str) -> tuple[np.ndarray, np.ndarray]:
    """(terrain distance/elevation rows, readings: A, B, M, N in nominal metres, V/I,
    instrument error in tenths of a percent, current in mA, apparent resistivity)."""
    trn = (CACHE / "Terrainfiles" / f"{stem}_terrain.trn").read_text().splitlines()
    terrain = np.array([[float(v) for v in line.split(",")] for line in trn
                        if line and line[0].isdigit()])
    rows = []
    for line in (CACHE / "Rawdata" / f"{stem}_data.stg").read_text().splitlines()[4:]:
        p = [v.strip() for v in line.split(",")]
        if len(p) >= 21:
            rows.append([float(p[i]) for i in (9, 12, 15, 18, 4, 5, 6, 7)])
    return terrain, np.array(rows)


def container(terrain: np.ndarray, rows: np.ndarray):
    import pygimli as pg
    from pygimli.physics import ert
    data = pg.DataContainerERT()
    for x, z in terrain:
        data.createSensor([x, z])
    data.resize(len(rows))
    for name, col in zip("abmn", range(4)):
        data[name] = np.round(rows[:, col] / SPACING).astype(int)
    data["r"] = rows[:, 4]
    data["i"] = rows[:, 6] / 1000.0            # A: the voltage error needs the current
    data["k"] = ert.createGeometricFactors(data, numerical=False)
    data["rhoa"] = data["r"] * data["k"]
    return data


def keep(data, good: np.ndarray):
    data["valid"] = good.astype(float)
    data.removeInvalid()


def invert(stem: str) -> dict:
    import pygimli as pg
    from pygimli.physics import ert
    pg.setThreadCount(2)                                  # the forward run is memory-hungry
    terrain, rows = read(stem)
    data = container(terrain, rows)
    n_readings = data.size()
    rhoa = np.array(data["rhoa"])
    median = np.median(rhoa)
    agree = float(np.median(rhoa / rows[:, 7]))
    keep(data, (rhoa > 0) & (rhoa < OFF_MEDIAN * median) & (rhoa > median / OFF_MEDIAN))
    n_first = data.size()

    def run():
        data["err"] = ert.estimateError(data, relativeError=ERROR, absoluteUError=5e-5)
        mgr = ert.ERTManager(data)
        mgr.invert(verbose=False, **INVERT, **MESH)
        return mgr

    mgr = run()
    first_rms = float(mgr.inv.relrms())
    if first_rms > SECOND_PASS_OVER:
        misfit = np.abs(np.array(mgr.inv.response) / np.array(data["rhoa"]) - 1) * 100
        keep(data, misfit <= CUT)
        mgr = run()
    model = np.array(mgr.model)
    cc = np.array([[c.center().x(), c.center().y()] for c in mgr.paraDomain.cells()])
    sx = terrain[:, 0]
    ends = np.array([sx[np.array(data[k]).astype(int)] for k in "abmn"])
    reach = REACH * float((ends.max(axis=0) - ends.min(axis=0)).max())
    end = sx[-1]
    depth = np.interp(cc[:, 0], sx, terrain[:, 1]) - cc[:, 1]
    inside = (cc[:, 0] >= 0) & (cc[:, 0] <= end) \
        & (depth <= np.minimum(reach, 2 * REACH * np.minimum(cc[:, 0], end - cc[:, 0])) + 1)
    table = np.c_[cc, model][inside]
    table = table[np.lexsort((-table[:, 1], table[:, 0]))]
    OUT.mkdir(parents=True, exist_ok=True)
    np.savetxt(OUT / f"{stem}_pygimli_model.txt", table, header="x z rho", comments="",
               fmt=["%.2f", "%.2f", "%.3f"])
    info = {"line": stem, "n_readings": int(n_readings), "n_after_outliers": int(n_first),
            "n_kept": int(data.size()), "first_pass_relrms_percent": round(first_rms, 2),
            "relrms_percent": round(float(mgr.inv.relrms()), 2),
            "chi2": round(float(mgr.inv.chi2()), 2), "n_cells": int(len(model)),
            "n_cells_written": int(inside.sum()), "reach_m": round(reach, 1),
            "rho_min": round(float(table[:, 2].min()), 2),
            "rho_max": round(float(table[:, 2].max()), 2),
            "geometric_factor_agreement": round(agree, 4), "pygimli": pg.__version__
            if not pg.__version__.startswith("0.") else "1.6.1",
            "error": ERROR, "invert": INVERT, "mesh": MESH}
    (OUT / f"{stem}_pygimli.json").write_text(json.dumps(info, indent=1) + "\n")
    return info


def main() -> int:
    for stem in sys.argv[1:] or LINES:
        info = invert(stem)
        print({k: info[k] for k in ("line", "n_readings", "n_kept", "first_pass_relrms_percent",
                                    "relrms_percent", "n_cells_written", "rho_min", "rho_max")})
    return 0


if __name__ == "__main__":
    sys.exit(main())
