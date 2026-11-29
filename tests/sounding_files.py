"""Small sounding model files for the tests, written in the layouts the sounding readers
read: an Aarhus Workbench export (``header="workbench"``), a SPIA export (``header="spia"``)
and the comma-separated twin without a header block; an IPI2Win ``.res`` result, an IX1D
``.MDL`` model export, and tables of layers (one row per layer, or one row per sounding)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

DUMMY = 9999


def _thicknesses(n_layers: int) -> np.ndarray:
    return np.round(1.0 * 1.25 ** np.arange(max(n_layers - 1, 0)), 3)


def model(i: int, n_layers: int) -> tuple[np.ndarray, np.ndarray]:
    """Sounding ``i``'s ``(tops, resistivities)`` as the writers write them."""
    tops = np.r_[0.0, np.cumsum(_thicknesses(n_layers))]
    rho = 10.0 * (np.arange(n_layers) + 1) + i
    return tops, rho


def _table(n_soundings, n_layers, numbering, header, doi, dummy_rows, names, quantity,
           depths, rho_name, x0=500000.0) -> tuple[list[str], list[list[str]]]:
    spia = header == "spia"
    k = [str(numbering + j) for j in range(n_layers)]
    kb = k[:-1]
    cols = ["LINE_NO"] + (["MODEL_NAME"] if spia or names else []) + [
        "UTMX", "UTMY", "FID", "RECORD", "ELEVATION", "ALT", "NUMDATA", "RESDATA", "RESTOTAL"]
    if quantity == "rho":
        cols += [rho_name.format(n) for n in k] + [f"RHO_I_STD{n}" for n in k]
    cols += [f"SIGMA_I_{n}" for n in k] if quantity in ("rho", "sigma") else []
    cols += [f"DEP_TOP_{n}" for n in k] if "top" in depths else []
    cols += [f"DEP_BOT_{n}" for n in kb] if "bot" in depths else []
    cols += [f"THK_{n}" for n in kb] + [f"THK_STD_{n}" for n in kb] if "thk" in depths else []
    cols += ["DOI_CONSERVATIVE", "DOI_STANDARD"] if doi else []
    rows = []
    for i in range(n_soundings):
        tops, rho = model(i, n_layers)
        if i in dummy_rows:
            rho[min(1, n_layers - 1)] = DUMMY
        row = ["2" if spia else "100"]
        if "MODEL_NAME" in cols:
            row.append(names[i] if names else f"Station{i + 1}")
        row += [f"{x0 + 10.0 * i:.2f}", f"{6200000 + 5.0 * i:.2f}", str(i + 1), str(i + 1),
                f"{70.0 + 0.1 * i:.1f}", str(DUMMY), "14", f"{0.4 + 0.01 * i:.3E}", "3.140E-01"]
        sigma = [f"{1000.0 / r:.5E}" if r != DUMMY else str(DUMMY) for r in rho]
        if quantity == "rho":
            row += [f"{r:.5E}" if r != DUMMY else str(DUMMY) for r in rho]
            row += ["1.05000E+00"] * n_layers
        row += sigma if quantity in ("rho", "sigma") else []
        row += [f"{t:.5E}" for t in tops] if "top" in depths else []
        row += [f"{t:.5E}" for t in tops[1:]] if "bot" in depths else []
        thk = np.diff(tops)
        row += [f"{t:.5E}" for t in thk] + ["1.00100E+00"] * len(thk) if "thk" in depths else []
        bottom = tops[-1] + 5.0
        row += [f"{0.8 * bottom:.5E}", f"{bottom:.5E}"] if doi else []
        rows.append(row)
    return cols, rows


def workbench_xyz(path, n_soundings=3, n_layers=4, numbering=1, header="workbench", doi=True,
                  dummy_rows=(), names=None, epsg=32632, header_layers=None, quantity="rho",
                  depths=("top", "bot", "thk"), rho_name="RHO_I_{}", x0=500000.0) -> Path:
    """Write a whitespace-separated model file with a ``/`` header block in the Workbench or
    SPIA dialect. ``dummy_rows``: soundings whose second resistivity is the dummy 9999;
    ``header_layers``: the layer count the header states (default ``n_layers``);
    ``quantity``: "rho" (resistivity and conductivity columns), "sigma" (only conductivity)
    or "none"; ``depths``: which of DEP_TOP, DEP_BOT, THK are written; ``x0``: the first
    sounding's easting (the next ones 10 m apart)."""
    path = Path(path)
    nl = n_layers if header_layers is None else header_layers
    cols, rows = _table(n_soundings, n_layers, numbering, header, doi, dummy_rows, names,
                        quantity, depths, rho_name, x0)
    if header == "spia":
        head = ["/HEADER:", "/DUMMY", f"/{DUMMY}", "/FILEVERSION", "/1", "/EXTENDEDMODELFILE",
                "/", "/NUMDATAS", "/3", "/X VALUES", "/   1.5490E-5   1.7500E-5   2.0000E-5",
                "/NUMLAYER", f"/{nl}", "/EXPORT DATE", "/06-02-2020 10:16:52", "/DATATYPE",
                "/DTTEM", "/EPSG", f"/{epsg} WGS 84 UTM zone {epsg % 100}N (epsg:{epsg})",
                "/EXPORTED FROM", "/SPIA64 3.3.2.0", "/EXPORT USER", "/user"]
    else:
        head = ["/INFO", "/Aarhus Workbench export file.", "/WB VERSION", "/6.6.0.2",
                "/DUMMY", f"/{DUMMY}", "/DATA TYPE", "/DTTTEM", "/COORDINATE SYSTEM",
                f"/WGS 84 UTM zone {epsg % 100}N (epsg:{epsg})", "/NUMBER OF LAYERS", f"/{nl}",
                "/MODEL UNIT", "/Resistivity (Ohm-m) / conductivity (mS/m)",
                "/LENGTH UNIT", "/Meter"]
    head.append("/ " + "  ".join(cols))
    lines = head + ["  ".join(r) for r in rows]
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    return path


def workbench_csv(path, n_soundings=3, n_layers=4, numbering=1, doi=True, dummy_rows=(),
                  names=None, quantity="rho", depths=("top", "bot", "thk"),
                  rho_name="RHO_I_{}") -> Path:
    """Write the comma-separated twin: the column line first, no header block, SPIA's
    columns (with MODEL_NAME)."""
    path = Path(path)
    cols, rows = _table(n_soundings, n_layers, numbering, "spia", doi, dummy_rows, names,
                        quantity, depths, rho_name)
    lines = [",".join(cols)] + [",".join(r) for r in rows]
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    return path


def _g(v: float) -> str:
    """A number as IPI2Win and IX1D write it: up to 4 significant digits."""
    return f"{v:.4g}"


def ipi2win_res(path, name, values, thicknesses, error=7.09) -> Path:
    """Write an IPI2Win ``.res`` result: title, array, count, point name, the layer count with
    the fit error, the resistivities and the thicknesses, each followed by IPI2Win's text."""
    path = Path(path)
    n = len(values)
    lines = [f"Sondeo {name}", "Schlumberger resistividad ", "1", name,
             f" {n}   {error}     nLayers, Err_Rok, Err_Etak ",
             "".join(f"{_g(v):>9}" for v in values) + f"  {'0' * n}fix   Ro",
             "".join(f"{_g(t):>9}" for t in thicknesses) + f"  {'0' * (n - 1)}fix   h"]
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    return path


def ix1d_mdl(path, name, values, thicknesses, northing=5650000.0, easting=640000.0,
             elevation=250.0, column="Resistivity") -> Path:
    """Write an IX1D model export as its manual describes it: the data set name with northing,
    easting and elevation; a column line; ``layer resistivity thickness depth elevation`` per
    layer, the last (semi-infinite) layer with its number and resistivity only."""
    path = Path(path)
    lines = [f"{name}  {northing:.2f}  {easting:.2f}  {elevation:.2f}",
             f"Layer  {column}  Thickness  Depth  Elevation"]
    depth = 0.0
    for k, (v, t) in enumerate(zip(values, thicknesses), start=1):
        depth += t
        lines.append(f"{k}  {_g(v)}  {_g(t)}  {_g(depth)}  {_g(elevation - depth)}")
    lines.append(f"{len(values)}  {_g(values[-1])}")
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    return path


def _cell(v, decimal_comma: bool) -> str:
    text = "" if v is None else f"{v:g}"
    return text.replace(".", ",") if decimal_comma else text


def layer_table(path, models, names=None, delimiter=",", decimal_comma=False,
                thickness=True) -> Path:
    """Write one row per layer in the ``#,Res,ResSTD,Thk,ThkSTD,Dep,DepSTD`` form (``Dep``:
    the layer's bottom); the open last layer has empty depth cells. ``models``: one
    ``(values, thicknesses)`` per sounding; ``names``: a ``Station`` column with ``X`` and
    ``Y`` in front (sounding i at 1000 + 10 i, 2000); ``thickness=False`` leaves out
    ``Thk``/``ThkSTD``."""
    path = Path(path)
    cols = ["#", "Res", "ResSTD"] + (["Thk", "ThkSTD"] if thickness else []) + ["Dep", "DepSTD"]
    if names:
        cols = ["Station", "X", "Y"] + cols
    lines = [delimiter.join(cols)]
    for i, (values, thicknesses) in enumerate(models):
        bottoms = np.cumsum(thicknesses)
        for k, v in enumerate(values):
            closed = k < len(thicknesses)
            row = [k + 1, v, 1.39] + ([thicknesses[k] if closed else None,
                                       1 if closed else None] if thickness else [])
            row += [bottoms[k] if closed else None, 1 if closed else None]
            if names:
                row = [None, 1000.0 + 10 * i, 2000.0] + row
            cells = [_cell(c, decimal_comma) for c in row]
            if names:
                cells[0] = names[i]
            lines.append(delimiter.join(cells))
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    return path


def wide_table(path, models, names, delimiter=",", decimal_comma=False, depths="thk") -> Path:
    """Write one row per sounding: ``Name,X,Y,Elevation,DOI``, then ``Rho_1``... and
    ``Thk_1``... (``depths="thk"``) or ``Top_1``... (``depths="top"``) for the most layers
    any sounding has; a sounding with fewer layers leaves its last cells empty. Sounding i
    stands at 1000 + 10 i, 2000, 50 + i, with a DOI 5 m below its last top."""
    path = Path(path)
    n = max(len(v) for v, _ in models)
    cols = ["Name", "X", "Y", "Elevation", "DOI"] + [f"Rho_{k}" for k in range(1, n + 1)]
    cols += ([f"Thk_{k}" for k in range(1, n)] if depths == "thk"
             else [f"Top_{k}" for k in range(1, n + 1)])
    lines = [delimiter.join(cols)]
    for i, (values, thicknesses) in enumerate(models):
        tops = np.r_[0.0, np.cumsum(thicknesses)]
        pad = n - len(values)
        row = [1000.0 + 10 * i, 2000.0, 50.0 + i, tops[-1] + 5.0] + list(values) + [None] * pad
        row += (list(thicknesses) + [None] * pad if depths == "thk"
                else list(tops) + [None] * pad)
        lines.append(delimiter.join([names[i]] + [_cell(c, decimal_comma) for c in row]))
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    return path
