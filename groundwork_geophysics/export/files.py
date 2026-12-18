"""A scene written as open files for other programs: tables (CSV), VTK files (ParaView,
PyVista), a drawing (DXF) and a text that says what is where. ``export_scene`` writes the
formats asked for, the OMF file included, into one folder."""
from __future__ import annotations

import base64
import csv
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr  # nosec B406

import numpy as np

from .scene import LINES, ON_VERTICES, POINTS, SURFACE, Scene

OMF, CSV, VTK, DXF = "omf", "csv", "vtk", "dxf"
#: (code, what the user reads)
FORMATS = ((OMF, "Open Mining Format (.omf): Leapfrog and other Seequent programs, mining "
                 "and geological modelling"),
           (DXF, "Drawing (.dxf): AutoCAD, Civil 3D, BricsCAD and other CAD programs"),
           (VTK, "VTK files (.vtp, .vtm): ParaView, PyVista and other Python tools"),
           (CSV, "Tables (.csv): spreadsheets, Oasis montaj, any program that reads tables"))
README = "README.txt"
#: columns written to the centimetre (positions are never finer)
_METRES = ("x", "y", "z", "z_top", "z_bottom", "distance_m", "depth_top_m", "depth_bottom_m")
_TRANSLIT = {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss",
             "·": "-", "Ω": "Ohm"}


@dataclass
class Result:
    folder: Path
    files: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def size(self) -> int:
        return sum(p.stat().st_size for p in self.files)


def file_name(text: str) -> str:
    """``text`` as a file name: nothing a file system refuses, never empty."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(text)).strip(" .")
    return name[:120] or "unnamed"


def _unique(name: str, taken: set) -> str:
    out, n = name, 1
    while out.lower() in taken:
        n += 1
        out = f"{name} ({n})"
    taken.add(out.lower())
    return out


def export_scene(scene: Scene, folder, formats=(OMF, DXF, VTK, CSV), author: str = "",
                 progress=None, cancelled=None) -> Result:
    """Write ``scene`` into ``folder`` (made when missing) in ``formats`` and the README
    beside them; what a format cannot hold is in the result's notes and in the README.
    ``progress(0..100)`` is told how far it is; ``cancelled()`` is asked as it goes: when it
    says yes, ``Stopped`` is raised and none of the files this export wrote is left."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    result = Result(folder, notes=list(scene.notes))
    stem = file_name(scene.name)
    steps = [f for f in (OMF, DXF, VTK, CSV) if f in formats]
    listing = []
    written: list = []                          # every file of this export, as it is made

    def part(i: int):
        """``progress`` within the i-th format, told as a fraction of it."""
        if progress is None:
            return None
        return lambda fraction: progress(100.0 * (i + fraction) / max(1, len(steps)))

    def stop_here() -> None:
        if cancelled is not None and cancelled():
            raise Stopped()

    try:
        for i, code in enumerate(steps):
            stop_here()
            if progress is not None:
                progress(100.0 * i / max(1, len(steps)))
            if code == OMF:
                from .omf import write_omf
                path = folder / f"{stem}.omf"
                written.append(path)
                write_omf(scene, path, author)
                made = [path]
                listing.append((path.name, "Everything in one file, Open Mining Format 0.9: "
                                "profiles, stations, models with their values and colour "
                                "scales, soundings, boreholes, interpretation."))
            elif code == DXF:
                path = folder / f"{stem}.dxf"
                written.append(path)
                write_dxf(scene, path, cancelled, part(i))
                made = [path]
                listing.append((path.name, "A 3D drawing: profile lines, stations with their "
                                "numbers, soundings and boreholes with their texts, the "
                                "interpretation, and the contour lines of the models whose "
                                "section shows contours. One drawing layer per thing. Model "
                                "cells are not in the drawing."))
            elif code == VTK:
                made = write_vtk(scene, folder / "vtk", stem, cancelled, written, part(i))
                listing.append((f"vtk/{stem}.vtm", "Opens everything at once in ParaView or "
                                "PyVista (pyvista.read); the .vtp files beside it are one per "
                                "profile, model and so on. Models carry their values per cell "
                                "and, as \"colour\", the colour Groundwork shows them in."))
            else:
                made = write_csv(scene, folder / "csv", cancelled, written, part(i))
                listing.append(("csv/", "Tables, comma separated, decimal point, UTF-8. One "
                                "file per kind; models one file each in csv/models, one row "
                                "per cell at its centre."))
            result.files += made
        stop_here()
        readme = folder / README
        readme.write_text(readme_text(scene, listing), encoding="utf-8")
        result.files.append(readme)
    except Stopped:
        for path in written:
            Path(path).unlink(missing_ok=True)
        raise
    if progress is not None:
        progress(100.0)
    return result


class Stopped(Exception):
    """The user stopped the export while its files were written (none of them is left)."""


# -- tables ---------------------------------------------------------------------------------
def _cell(column: str, value) -> str:
    if isinstance(value, (float, np.floating)):
        if not np.isfinite(value):
            return ""
        return f"{value:.2f}" if column in _METRES else f"{value:.6g}"
    return str(value)


def _column(column: str, values) -> list[str]:
    """``_cell`` of every value of a column: a column of floats (an array or a list of them)
    formatted in one pass, the finite ones found with NumPy; any other column value by
    value."""
    if isinstance(values, np.ndarray) and values.dtype.kind == "f" and values.ndim == 1:
        floats = values.tolist()
    elif isinstance(values, list) and all(type(v) is float for v in values):
        floats = values
    else:
        return [_cell(column, v) for v in values]
    fmt = "{:.2f}".format if column in _METRES else "{:.6g}".format
    out = list(map(fmt, floats))
    for i in np.flatnonzero(~np.isfinite(np.asarray(floats, dtype=float))).tolist():
        out[i] = ""
    return out


def _write_table(path: Path, columns: list, rows) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)


def write_csv(scene: Scene, folder, cancelled=None, written=None, progress=None) -> list:
    """The elements' tables: one file per group with the element's name first; the models
    one file each (they are long and differ in their columns). ``cancelled()`` is asked
    between files (``Stopped``); each file is added to ``written`` before it is made."""
    from .gather import MODELS
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out, taken = [], set()
    written = [] if written is None else written
    groups = scene.groups()
    for g, group in enumerate(groups):
        if progress is not None:
            progress(g / max(1, len(groups)))
        tables = [(e.name, e.table) for e in scene.elements
                  if e.group == group and e.table is not None and len(e.table)]
        if not tables:
            continue
        if group == MODELS:
            (folder / "models").mkdir(exist_ok=True)
            for name, table in tables:
                if cancelled is not None and cancelled():
                    raise Stopped()
                path = folder / "models" / f"{_unique(file_name(name), taken)}.csv"
                written.append(path)
                cols = list(table.columns)
                _write_table(path, cols, zip(*[_column(c, table.columns[c]) for c in cols]))
                out.append(path)
            continue
        cols = []
        for _name, table in tables:
            cols += [c for c in table.columns if c not in cols]
        head = "element" if "name" in cols else "name"
        rows = []
        for name, table in tables:
            n = len(table)
            data = [_column(c, table.columns[c]) if c in table.columns
                    else [""] * n for c in cols]
            rows += [[name, *row] for row in zip(*data)]
        if cancelled is not None and cancelled():
            raise Stopped()
        path = folder / f"{file_name(group)}.csv"
        written.append(path)
        _write_table(path, [head, *cols], rows)
        out.append(path)
    return out


# -- VTK ------------------------------------------------------------------------------------
def _b64(array, dtype: str) -> str:
    data = np.ascontiguousarray(np.asarray(array).astype(dtype)).tobytes()
    return base64.b64encode(np.uint32(len(data)).tobytes() + data).decode("ascii")


def _data_array(name: str, array, dtype: str, vtk_type: str, components: int = 1) -> str:
    return (f'<DataArray type="{vtk_type}" Name={quoteattr(name)} '
            f'NumberOfComponents="{components}" format="binary">{_b64(array, dtype)}'
            f'</DataArray>')


def _string_array(name: str, texts) -> str:
    codes = " ".join(" ".join(str(b) for b in str(t).encode("utf-8")) + " 0" for t in texts)
    return (f'<Array type="String" Name={quoteattr(name)} NumberOfTuples="{len(texts)}" '
            f'format="ascii">{codes.strip()}</Array>')


def _scale_colours(values) -> np.ndarray | None:
    """A colour (r, g, b) per value from the attribute's colour scale, or None."""
    if values.colours is None or values.limits is None or values.values is None:
        return None
    v = np.asarray(values.values, dtype=float)
    lo, hi = (float(x) for x in values.limits)
    with np.errstate(invalid="ignore", divide="ignore"):
        if values.log:
            t = (np.log10(v) - np.log10(lo)) / ((np.log10(hi) - np.log10(lo)) or 1.0)
        else:
            t = (v - lo) / ((hi - lo) or 1.0)
    colours = np.asarray(values.colours).reshape(-1, 3)
    index = np.clip(np.nan_to_num(t, nan=0.0) * (len(colours) - 1), 0, len(colours) - 1)
    return colours[np.rint(index).astype(int)].astype(np.uint8)


def _attributes(element, on: str) -> str:
    parts = []
    for v in element.values:
        if v.on != on and not (element.cells is None and on == ON_VERTICES):
            continue
        if v.texts is not None:
            parts.append(_string_array(v.label, v.texts))
            continue
        parts.append(_data_array(v.label, v.values, "<f8", "Float64"))
        colours = _scale_colours(v)
        if colours is not None:
            parts.append(_data_array("colour", colours, "u1", "UInt8", 3))
    return "".join(parts)


def _connectivity(tag: str, cells) -> str:
    cells = np.zeros((0, 2), np.int64) if cells is None else cells
    width = cells.shape[1] if len(cells) else 1
    return (f"<{tag}>" + _data_array("connectivity", cells.reshape(-1), "<i8", "Int64")
            + _data_array("offsets", np.arange(1, len(cells) + 1) * width, "<i8", "Int64")
            + f"</{tag}>")


def vtp_text(element) -> str:
    """One element as a VTK PolyData file (XML, the arrays base64 inside)."""
    n = len(element.vertices)
    lines = element.cells if element.kind == LINES else None
    polys = element.cells if element.kind == SURFACE else None
    verts = np.arange(n).reshape(-1, 1) if element.kind == POINTS else None
    on_points = _attributes(element, ON_VERTICES)
    on_cells = "" if element.kind == POINTS else _attributes(element, "cells")
    count = lambda c: 0 if c is None else len(c)                         # noqa: E731
    return ('<?xml version="1.0"?>\n<VTKFile type="PolyData" version="1.0" '
            'byte_order="LittleEndian" header_type="UInt32">\n<PolyData>'
            f'<Piece NumberOfPoints="{n}" NumberOfVerts="{count(verts)}" '
            f'NumberOfLines="{count(lines)}" NumberOfStrips="0" '
            f'NumberOfPolys="{count(polys)}">\n'
            f"<PointData>{on_points}</PointData>\n<CellData>{on_cells}</CellData>\n"
            "<Points>" + _data_array("Points", element.vertices, "<f8", "Float64", 3)
            + "</Points>\n" + _connectivity("Verts", verts) + "\n"
            + _connectivity("Lines", lines) + "\n" + _connectivity("Strips", None) + "\n"
            + _connectivity("Polys", polys) + "\n</Piece></PolyData>\n</VTKFile>\n")


def write_vtk(scene: Scene, folder, stem: str, cancelled=None, written=None,
              progress=None) -> list:
    """One .vtp per element in a folder per group, and ``<stem>.vtm`` that names them all
    (a multi-block file: groups, in them the elements). ``cancelled()`` is asked between
    files (``Stopped``); each file is added to ``written`` before it is made."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out, blocks = [], []
    written = [] if written is None else written
    done, total = 0, max(1, len(scene.elements))
    for g, group in enumerate(scene.groups()):
        (folder / file_name(group)).mkdir(exist_ok=True)
        taken, inner = set(), []
        for element in (e for e in scene.elements if e.group == group):
            if done % 50 == 0:
                if cancelled is not None and cancelled():
                    raise Stopped()
                if progress is not None:
                    progress(done / total)
            done += 1
            element.check()
            name = f"{_unique(file_name(element.name), taken)}.vtp"
            path = folder / file_name(group) / name
            written.append(path)
            path.write_text(vtp_text(element), encoding="utf-8")
            out.append(path)
            inner.append(f'<DataSet index="{len(inner)}" name={quoteattr(element.name)} '
                         f'file={quoteattr(file_name(group) + "/" + name)}/>')
        blocks.append(f'<Block index="{g}" name={quoteattr(group)}>\n'
                      + "\n".join(inner) + "\n</Block>")
    vtm = folder / f"{stem}.vtm"
    written.append(vtm)
    vtm.write_text('<?xml version="1.0"?>\n<VTKFile type="vtkMultiBlockDataSet" '
                   'version="1.0" byte_order="LittleEndian" header_type="UInt32">\n'
                   f"<!-- {escape(scene.about())} -->\n<vtkMultiBlockDataSet>\n"
                   + "\n".join(blocks) + "\n</vtkMultiBlockDataSet>\n</VTKFile>\n",
                   encoding="utf-8")
    return [vtm, *out]


# -- drawing --------------------------------------------------------------------------------
def dxf_text(text: str) -> str:
    """``text`` as a DXF layer name: DXF files are ANSI, and layer names may not contain
    <>/\\":;?*|=`,."""
    text = "".join("_" if c in '<>/\\":;?*|=`,' else c for c in str(text)) or "unnamed"
    for a, b in _TRANSLIT.items():
        text = text.replace(a, b)
    return text.encode("ascii", "replace").decode("ascii").replace("?", "_")[:200]


def _label(text: str) -> str:
    text = dxf_text(text).replace('"', "'")
    return f'LABEL(t:"{text}",s:1g,p:1)'


def write_dxf(scene: Scene, path, cancelled=None, progress=None) -> int:
    """The scene's lines, points and texts as a 3D drawing (OGR's DXF writer), a drawing
    layer per element; a model gives its contour lines, a layer per level. Returns the
    number of entities written. ``progress(fraction)`` is told how far it is and
    ``cancelled()`` asked as it goes; when that says yes, ``Stopped`` is raised and no file
    is left.

    OGR's DXF writer writes every value with a write of its own (and copies its file line by
    line when it is closed), and it looks a new entity's layer up in a plain list of the
    layers it has to add: a survey with thousands of soundings took a minute and a half. So
    the drawing is written into memory and goes to disk at once, and its layers are named
    in the header it starts from (as it would add them, in the same order)."""
    import uuid

    from osgeo import gdal, ogr
    path = Path(path)
    driver = ogr.GetDriverByName("DXF")
    if path.exists():
        path.unlink()
    entities = list(_drawing(scene))
    folder = f"/vsimem/groundwork_{uuid.uuid4().hex}"
    mem = f"{folder}/{path.name}"
    options = []
    header = _header_text([layer for layer, _k, _c, _s in entities])
    if header is not None:
        gdal.FileFromMemBuffer(f"{folder}/header.dxf", header.encode("ascii"))
        options = [f"HEADER={folder}/header.dxf"]
    ds = driver.CreateDataSource(mem, options=options)
    if ds is None:
        raise OSError(f"cannot create {path}")
    count = 0
    done = False
    try:
        lyr = ds.CreateLayer("entities", None, ogr.wkbUnknown)
        defn = lyr.GetLayerDefn()
        i_layer = defn.GetFieldIndex("Layer")
        for layer, kind, coords, style in entities:
            if count % 2000 == 0:
                if cancelled is not None and cancelled():
                    raise Stopped()
                if progress is not None:
                    progress(count / len(entities))
            f = ogr.Feature(defn)
            f.SetFieldString(i_layer, layer)
            xyz = np.ascontiguousarray(coords, dtype="<f8").reshape(-1, 3)
            if kind == POINTS:
                wkb = _POINT_WKB + xyz[0].tobytes()
            else:
                wkb = _LINE_WKB + struct.pack("<I", len(xyz)) + xyz.tobytes()
            f.SetGeometryDirectly(ogr.CreateGeometryFromWkb(wkb))
            if style:
                f.SetStyleString(style)
            lyr.CreateFeature(f)
            count += 1
        lyr = None
        ds = None                               # the drawing is finished (in memory)
        _from_memory(mem, path)
        done = True
    finally:
        lyr = ds = None
        try:
            gdal.RmdirRecursive(folder)
        except RuntimeError:                    # nothing there (exceptions switched on)
            pass
        if not done:
            path.unlink(missing_ok=True)
    return count


def _drawing(scene: Scene):
    """(layer name as written, POINTS or LINES, the point or the line's vertices, style or
    None) of every entity of the drawing, in the order they are written."""
    from .gather import BOREHOLES, SOUNDINGS, STATIONS
    for e in scene.elements:
        layer = dxf_text(f"{e.group} - {e.name}")
        texts = next((v.texts for v in e.values if v.texts is not None), None)
        if e.kind == POINTS:
            for i, p in enumerate(e.vertices):
                yield layer, POINTS, p, None
                if e.group == STATIONS and texts is not None:
                    yield layer, POINTS, p, _label(texts[i])
        elif e.kind == LINES:
            for run in _runs(e.cells):
                yield layer, LINES, e.vertices[run], None
            if e.group in (BOREHOLES, SOUNDINGS):
                yield layer, POINTS, e.vertices[0], _label(e.name)
                table = e.table.columns if e.table is not None else {}
                said = texts if texts is not None else [
                    f"{v:.4g} Ohm.m" for v in table.get("resistivity_ohm.m", [])]
                for (a, b), text in zip(e.cells, said):
                    if text:
                        yield (layer, POINTS, (e.vertices[a] + e.vertices[b]) / 2,
                               _label(text))
        for level, xyz in e.contours:
            unit = e.values[0].unit if e.values else ""
            yield dxf_text(f"Contours - {e.name} - {level} {unit}".strip()), LINES, xyz, None


#: well-known binary of a 3D point and the start of a 3D line (little endian, 25D types)
_POINT_WKB = struct.pack("<BI", 1, 0x80000001)
_LINE_WKB = struct.pack("<BI", 1, 0x80000002)
#: the layer "0" of OGR's DXF header, which a layer it adds is a copy of
_LAYER_ZERO = ("  0\nLAYER\n  5\n10\n330\n2\n100\nAcDbSymbolTableRecord\n100\n"
               "AcDbLayerTableRecord\n  2\n0\n 70\n     0\n 62\n     7\n  6\nContinuous\n"
               "370\n    -3\n390\nF\n")
#: layer handles in the header from here (OGR's entities start at 20000 hex)
_FIRST_HANDLE = 0x1000
_MOST_LAYERS = 0x1E000


def _header_text(layers: list) -> str | None:
    """OGR's own DXF header with the drawing's layers in its layer table, each a copy of
    layer 0 as OGR adds a layer, in the order OGR would add them; None (OGR adds them
    itself) when that header is not found as expected. A name that differs from another
    only in case, or has spaces at an end, is left for OGR to add, as before."""
    from osgeo import gdal
    found = gdal.FindFile("gdal", "header.dxf")
    if not found:
        return None
    try:
        with open(found, encoding="ascii", newline="") as f:
            text = f.read().replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return None
    if text.count(_LAYER_ZERO) != 1:
        return None
    names = list(dict.fromkeys(layers))
    folded: dict = {}
    for name in names:
        folded[name.casefold()] = folded.get(name.casefold(), 0) + 1
    plain = [n for n in names if n != "0" and folded[n.casefold()] == 1 and n == n.strip()
             and n.isprintable()]
    if not plain or len(plain) > _MOST_LAYERS:
        return None
    records = "".join(_LAYER_ZERO.replace("  5\n10\n", f"  5\n{_FIRST_HANDLE + i:X}\n")
                      .replace("  2\n0\n", f"  2\n{name}\n") for i, name in enumerate(plain))
    return text.replace(_LAYER_ZERO, _LAYER_ZERO + records)


def _from_memory(mem: str, path: Path, chunk: int = 1 << 24) -> None:
    """The in-memory file ``mem`` written to ``path`` in large pieces."""
    from osgeo import gdal
    f = gdal.VSIFOpenL(mem, "rb")
    if f is None:
        raise OSError(f"cannot write {path}")
    try:
        with open(path, "wb") as out:
            while True:
                data = gdal.VSIFReadL(1, chunk, f)
                if not data:
                    break
                out.write(data)
    finally:
        gdal.VSIFCloseL(f)


def _runs(cells) -> list:
    """Segments joined into runs of vertex numbers, a new run wherever one segment does
    not start where the last ended."""
    runs: list = []
    for a, b in np.asarray(cells).tolist():
        if runs and runs[-1][-1] == a:
            runs[-1].append(b)
        else:
            runs.append([a, b])
    return runs


# -- the text beside the files --------------------------------------------------------------
def readme_text(scene: Scene, listing) -> str:
    crs = f"{scene.crs} ({scene.crs_name})" if scene.crs_name else scene.crs
    lines = [scene.name, "=" * len(scene.name), "",
             f"Exported from {scene.source}." if scene.source else "Exported from Groundwork.",
             "", "Coordinates", "-----------",
             f"Coordinate reference system: {crs}.",
             "x = easting, y = northing, z = elevation, all in metres. Distances along a "
             "profile and depths are metres. None of these files stores the coordinate "
             "reference system itself: set it in the program you open them in.",
             "", "Files", "-----"]
    lines += [f"{name}\n    {text}" for name, text in listing]
    lines += ["", "Contents", "--------"]
    for group in scene.groups():
        elements = [e for e in scene.elements if e.group == group]
        lines.append(f"{group} ({len(elements)})")
        for e in elements:
            values = ", ".join(v.label for v in e.values)
            lines.append(f"    {e.name}" + (f": {values}" if values else ""))
    lines += ["", "What the things are", "-------------------",
              "Profiles: the profile's line on the ground, in 3D.",
              "Stations: the electrodes or geophones at their surveyed positions.",
              "Models: every cell of an inverted model, standing under its profile, with "
              "its value (and coverage where the model has one). Nothing is interpolated, "
              "smoothed or left out. A four-sided cell is two triangles with the same "
              "value.",
              "Soundings and boreholes: a vertical line per layer or interval at the map "
              "position, from the top down.",
              "Interpretation: the lines, outlines and points drawn on the sections, in "
              "3D. A drawn area is its closed outline."]
    if scene.notes:
        lines += ["", "Not in this export", "------------------"]
        lines += [f"- {note}" for note in scene.notes]
    return "\n".join(lines) + "\n"
