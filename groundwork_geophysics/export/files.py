"""A scene written as open files for other programs: tables (CSV), VTK files (ParaView,
PyVista), a drawing (DXF) and a text that says what is where. ``export_scene`` writes the
formats asked for, the OMF file included, into one folder."""
from __future__ import annotations

import base64
import csv
import errno
import itertools
import os
import re
import shutil
import struct
import time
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
    says yes, ``Stopped`` is raised.

    The files are written into a folder of their own inside ``folder`` and put in their
    places, where they replace files of the same name, once all of them are written. So an
    export that is stopped or fails leaves ``folder`` as it was."""
    folder = Path(folder)
    made = _make_folder(folder)
    stage = None
    try:
        stage = _stage(folder)
        new, old = stage / "n", stage / "o"
        new.mkdir()
        old.mkdir()
        result = _write_all(scene, new, formats, author, progress, cancelled)
        _put_in_place(new, old, folder, cancelled)
        result.folder = folder
        result.files = [folder / p.relative_to(new) for p in result.files]
    except BaseException as exc:
        if stage is not None and not isinstance(exc, _NotPutBack):
            _remove(stage)
        _remove_empty(made)
        raise
    _remove(stage)
    if progress is not None:
        progress(100.0)
    return result


def _write_all(scene: Scene, folder: Path, formats, author: str, progress,
               cancelled) -> Result:
    """``export_scene``'s files written into the empty ``folder``."""
    result = Result(folder, notes=list(scene.notes))
    stem = file_name(scene.name)
    steps = [f for f in (OMF, DXF, VTK, CSV) if f in formats]
    listing = []

    def part(i: int):
        """``progress`` within the i-th format, told as a fraction of it."""
        if progress is None:
            return None
        return lambda fraction: progress(100.0 * (i + fraction) / max(1, len(steps)))

    for i, code in enumerate(steps):
        _ask(cancelled)
        if progress is not None:
            progress(100.0 * i / max(1, len(steps)))
        if code == OMF:
            from .omf import write_omf
            path = folder / f"{stem}.omf"
            write_omf(scene, path, author)
            made = [path]
            listing.append((path.name, "Everything in one file, Open Mining Format 0.9: "
                            "profiles, stations, models with their values and colour "
                            "scales, soundings, boreholes, interpretation."))
        elif code == DXF:
            path = folder / f"{stem}.dxf"
            write_dxf(scene, path, cancelled, part(i))
            made = [path]
            listing.append((path.name, "A 3D drawing: profile lines, stations with their "
                            "numbers, soundings and boreholes with their texts, the "
                            "interpretation, and the contour lines of the models whose "
                            "section shows contours. One drawing layer per thing. Model "
                            "cells are not in the drawing."))
        elif code == VTK:
            made = write_vtk(scene, folder / "vtk", stem, cancelled, part(i))
            listing.append((f"vtk/{stem}.vtm", "Opens everything at once in ParaView or "
                            "PyVista (pyvista.read); the .vtp files beside it are one per "
                            "profile, model and so on. Models carry their values per cell "
                            "and, as \"colour\", the colour Groundwork shows them in."))
        else:
            made = write_csv(scene, folder / "csv", cancelled, part(i))
            listing.append(("csv/", "Tables, comma separated, decimal point, UTF-8. One "
                            "file per kind; models one file each in csv/models, one row "
                            "per cell at its centre."))
        result.files += made
    _ask(cancelled)
    readme = folder / README
    readme.write_text(readme_text(scene, listing), encoding="utf-8")
    result.files.append(readme)
    return result


class Stopped(Exception):
    """The user stopped the export while its files were written (none of them is left)."""


def _ask(cancelled) -> None:
    if cancelled is not None and cancelled():
        raise Stopped()


# -- the files put in their places ----------------------------------------------------------
class _NotPutBack(OSError):
    """An earlier export's files could not all be put back; they are kept where it says."""


def _make_folder(folder: Path) -> list:
    """``folder`` made with the folders above it; the ones that were missing."""
    missing = []
    at = folder
    while not at.exists() and at != at.parent:
        missing.insert(0, at)
        at = at.parent
    folder.mkdir(parents=True, exist_ok=True)
    return missing


def _remove_empty(folders: list) -> None:
    for folder in reversed(folders):
        try:
            folder.rmdir()
        except OSError:                         # something else was put into it meanwhile
            pass


def _stage(folder: Path) -> Path:
    """A new folder inside ``folder`` (so that its files only need to be renamed), its name
    short: paths are limited in length on Windows."""
    for n in itertools.count(1):
        stage = folder / f"~gw{n}"
        try:
            stage.mkdir()
            return stage
        except FileExistsError:                 # another export's
            continue


#: seconds between tries when a file is held for a moment (a virus scanner, an indexer)
_WAITS = (0.05, 0.1, 0.2, 0.4)


def _move(source: Path, target: Path) -> None:
    """``source`` renamed to ``target``, replacing it."""
    for wait in (*_WAITS, None):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def _remove(stage: Path) -> None:
    for wait in (*_WAITS, 0.0):
        shutil.rmtree(stage, ignore_errors=True)
        if not stage.exists():
            return
        time.sleep(wait)


def _put_in_place(new: Path, old: Path, folder: Path, cancelled) -> None:
    """What is in ``new`` moved to the same places in ``folder``; the files it replaces are
    kept in ``old`` meanwhile. Stopped or failed (a file is open in another program),
    everything is moved back; ``_NotPutBack`` when that fails too."""
    _check_replaceable(new, folder)
    made: list = []                             # folders
    moved: list = []                            # (from, to), in order
    try:
        _place(new, old, folder, cancelled, made, moved)
    except BaseException as exc:
        for source, target in reversed(moved):
            try:
                _move(target, source)
            except OSError:                     # the others are still put back
                pass
        _remove_empty(made)
        if any(not p.is_dir() for p in old.rglob("*")):
            raise _NotPutBack(f"{exc or 'Cancelled'}. Earlier files could not be put back; "
                              f"they are kept in {old}") from exc
        raise


def _check_replaceable(new: Path, folder: Path) -> None:
    """``PermissionError`` when a file in ``new`` has the name of a folder or of a
    read-only file in ``folder``: renaming would move these away, writing never did."""
    for item in new.iterdir():
        target = folder / item.name
        if not target.exists():
            continue
        if item.is_dir() and target.is_dir():
            _check_replaceable(item, target)
        elif item.is_dir() or target.is_dir() or not os.access(target, os.W_OK):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(target))


def _place(new: Path, old: Path, folder: Path, cancelled, made: list, moved: list) -> None:
    """``_put_in_place`` of one folder. A folder in it is moved as a whole where nothing
    else is in its place (there may be tens of thousands of files), or else file by file."""
    for i, item in enumerate(sorted(new.iterdir())):
        if i % 50 == 0:
            _ask(cancelled)
        target, aside = folder / item.name, old / item.name
        if not item.is_dir():
            if os.path.lexists(target):
                _move(target, aside)
                moved.append((target, aside))
            _move(item, target)
            moved.append((item, target))
        elif not _move_folder(item, target, aside, moved):
            aside.mkdir()
            made += _make_folder(target)
            _place(item, aside, target, cancelled, made, moved)


def _move_folder(item: Path, target: Path, aside: Path, moved: list) -> bool:
    """The folder ``item`` moved to ``target`` as a whole, the one there to ``aside``; False
    (nothing moved) when that holds anything else than ``item`` does, is a link, or a file
    in either is open."""
    there = target.exists()
    if there and (_is_link(target) or not _holds_all(item, target)):
        return False
    try:
        if there:
            _move(target, aside)
            moved.append((target, aside))
        _move(item, target)
    except OSError:
        if there and moved and moved[-1] == (target, aside):
            _move(aside, target)
            moved.pop()
        return False
    moved.append((item, target))
    return True


def _is_link(path: Path) -> bool:
    return path.is_symlink() or getattr(os.path, "isjunction", lambda _p: False)(path)


def _holds_all(new: Path, there: Path) -> bool:
    """Everything in the folder ``there`` is in ``new`` too, by name."""
    names = {os.path.normcase(p.name): p for p in new.iterdir()}
    for item in there.iterdir():
        other = names.get(os.path.normcase(item.name))
        if other is None:
            return False
        if item.is_dir() and (_is_link(item) or not _holds_all(other, item)):
            return False
    return True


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


def write_csv(scene: Scene, folder, cancelled=None, progress=None) -> list:
    """The elements' tables: one file per group with the element's name first; the models
    one file each (they are long and differ in their columns). ``cancelled()`` is asked
    between files (``Stopped``)."""
    from .gather import MODELS
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out, taken = [], set()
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


def write_vtk(scene: Scene, folder, stem: str, cancelled=None, progress=None) -> list:
    """One .vtp per element in a folder per group, and ``<stem>.vtm`` that names them all
    (a multi-block file: groups, in them the elements). ``cancelled()`` is asked between
    files (``Stopped``)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out, blocks = [], []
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
            path.write_text(vtp_text(element), encoding="utf-8")
            out.append(path)
            inner.append(f'<DataSet index="{len(inner)}" name={quoteattr(element.name)} '
                         f'file={quoteattr(file_name(group) + "/" + name)}/>')
        blocks.append(f'<Block index="{g}" name={quoteattr(group)}>\n'
                      + "\n".join(inner) + "\n</Block>")
    vtm = folder / f"{stem}.vtm"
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
    is left, nor one that was at ``path`` before: ``export_scene`` has it written into a
    folder of its own.

    OGR's DXF writer writes every value with a write of its own (and copies its file line by
    line when it is closed), and it looks a new entity's layer up in a plain list of the
    layers it has to add: a survey with thousands of soundings took a minute and a half. So
    the drawing is written into memory and goes to disk at once, and its layers are named
    in the header it starts from (as it would add them, in the same order).

    Held in memory at once, a large drawing would be there twice when OGR closes it. So the
    entities are made as they are written (their layers are worked out beforehand,
    ``_drawing_plan``), and a drawing of more than ``_DXF_PIECE`` entities is written in
    pieces: each piece a drawing of its own in memory whose handles go on from the piece
    before (as one drawing would number them), its entities gathered in a file beside the
    drawing; the drawing is then put together from them and the last piece's header (its
    handle seed, the extents of all pieces) and end. It is the same file as one written in
    one go."""
    path = Path(path)
    if path.exists():
        path.unlink()
    try:
        return _write_drawing(scene, path, *_drawing_plan(scene), cancelled, progress)
    except _OtherLayers:                        # not as planned: the layers as they come
        names = list(dict.fromkeys(layer for layer, _k, _c, _s in _drawing(scene)))
        total = sum(1 for _e in _drawing(scene))
        return _write_drawing(scene, path, names, total, cancelled, progress)


def _write_drawing(scene: Scene, path: Path, names: list, total: int, cancelled,
                   progress) -> int:
    """``write_dxf`` with the drawing's layers ``names`` (in the order they first come)
    and about ``total`` entities; ``_OtherLayers`` (no file left) when the entities' layers
    are not those."""
    import uuid

    from osgeo import gdal
    folder = f"/vsimem/groundwork_{uuid.uuid4().hex}"
    options = []
    header = _header_text(names)
    # pieces only when the header names every layer: OGR adds none when it closes a piece,
    # so each piece's header and end are the drawing's
    pieces = header is not None and total > _DXF_PIECE and \
        len(_plain_layers(names)) == len([n for n in names if n != "0"])
    if header is not None:
        gdal.FileFromMemBuffer(f"{folder}/header.dxf", header.encode("ascii"))
        options = [f"HEADER={folder}/header.dxf"]
    part = path.with_name(path.name + ".part")
    done = False
    try:
        told = _Told(cancelled, progress, total, names)
        if not pieces or not _write_pieces(_drawing(scene), folder, options, path, part,
                                           told):
            # in one go (a piece did not look as expected: written again in one go)
            told = _Told(cancelled, progress, total, names)
            mem = f"{folder}/{path.name}"
            _write_piece(_drawing(scene), mem, options, None, told, None)
            told.check_all()
            _from_memory(mem, path)
        else:
            told.check_all()
        done = True
    finally:
        try:
            gdal.RmdirRecursive(folder)
        except RuntimeError:                    # nothing there (exceptions switched on)
            pass
        part.unlink(missing_ok=True)
        if not done:
            path.unlink(missing_ok=True)
    return told.count


class _OtherLayers(Exception):
    """The drawing's entities are on other layers than planned (``_drawing_plan``)."""


#: entities a piece of a large drawing holds (``write_dxf``): some 30 MB of DXF text
_DXF_PIECE = 100_000
#: where OGR puts a drawing's entities between its header and its end
_ENTITIES = b"  2\nENTITIES\n"
_END = b"  0\nENDSEC\n  0\nSECTION\n  2\nOBJECTS\n"
#: the header's extents, which OGR sets when it closes a drawing from what it holds (its
#: other such value, $HANDSEED, is the last piece's own)
_EXTMIN, _EXTMAX = b"$EXTMIN", b"$EXTMAX"


#: entities written between two questions whether the export was stopped
_ASK_EVERY = 2000


class _Told:
    """Asks ``cancelled()`` (``Stopped``) and tells ``progress(fraction)`` every
    ``_ASK_EVERY`` entities of a drawing of about ``total``, and checks that the entities'
    layers first come in the order of ``layers`` (``_OtherLayers``)."""

    def __init__(self, cancelled, progress, total: int, layers: list):
        self.cancelled, self.progress, self.total, self.count = cancelled, progress, total, 0
        self.layers, self.seen = layers, set()

    def step(self, layer: str) -> None:
        if self.count % _ASK_EVERY == 0:
            if self.cancelled is not None and self.cancelled():
                raise Stopped()
            if self.progress is not None:
                self.progress(min(1.0, self.count / max(1, self.total)))
        self.count += 1
        if layer not in self.seen:
            if len(self.seen) >= len(self.layers) or self.layers[len(self.seen)] != layer:
                raise _OtherLayers()
            self.seen.add(layer)

    def check_all(self) -> None:
        """Every layer planned came."""
        if len(self.seen) != len(self.layers):
            raise _OtherLayers()


def _write_pieces(entities, folder: str, options: list, path: Path, part: Path,
                  told: _Told) -> bool:
    """``entities`` as the drawing ``path``, written in pieces of ``_DXF_PIECE`` (see
    ``write_dxf``); False (``path`` not written) when a piece does not look as expected
    (its entities not once between its header and its end, or no handle at their end)."""
    from osgeo import gdal
    mem = f"{folder}/piece.dxf"
    first, last, extents = None, None, {}
    with open(part, "wb") as out:
        while True:
            if not _write_piece(entities, mem, options, first, told, _DXF_PIECE):
                break
            text = _read_memory(mem)
            gdal.Unlink(mem)
            if text.count(_ENTITIES) != 1 or text.count(_END) != 1:
                return False
            head, rest = text.split(_ENTITIES)
            body, tail = rest.split(_END)
            out.write(body)
            # the next piece goes on with the handle after this one's last entity's
            at = body.rfind(b"\n  5\n") + 5
            handle = body[at:body.find(b"\n", at)] if at >= 5 else b""
            if not re.fullmatch(rb"[0-9A-F]+", handle):
                return False
            first = int(handle, 16) + 1
            for name, pick in ((_EXTMIN, min), (_EXTMAX, max)):
                extents[name] = _extent(head, name, extents.get(name), pick)
            last = (head, tail)
    if last is None:
        return False
    head, tail = last
    for name in (_EXTMIN, _EXTMAX):             # of the whole drawing, not the last piece
        if extents[name] is not None:
            head = head.replace(_variable(head, name), extents[name][0])
    with open(path, "wb") as f, open(part, "rb") as entities_file:
        f.write(head + _ENTITIES)
        while True:
            data = entities_file.read(1 << 24)
            if not data:
                break
            f.write(data)
        f.write(_END + tail)
    return True


def _variable(head: bytes, name: bytes) -> bytes:
    """The header variable ``name`` as written: its name and (code, value) lines."""
    start = head.index(name + b"\n")
    end = head.find(b"\n  9\n", start)
    return head[start:end if end >= 0 else head.index(b"\n  0\n", start)]


def _extent(head: bytes, name: bytes, before, pick):
    """(text, {code: (value, text)}) of the header's extent ``name`` merged with
    ``before`` by ``pick`` (min or max) per coordinate, each value's text as OGR wrote it;
    None when the header has none."""
    try:
        text = _variable(head, name)
    except ValueError:
        return before
    lines = text.split(b"\n")[1:]
    values = {lines[i].strip(): (float(lines[i + 1]), lines[i + 1])
              for i in range(0, len(lines) - 1, 2)}
    if before is not None:
        values = {code: pick(v, before[1].get(code, v), key=lambda x: x[0])
                  for code, v in values.items()}
    lines = [text.split(b"\n")[0]] + [part for i in range(0, len(lines) - 1, 2)
                                      for part in (lines[i], values[lines[i].strip()][1])]
    return b"\n".join(lines), values


def _read_memory(mem: str) -> bytes:
    from osgeo import gdal
    f = gdal.VSIFOpenL(mem, "rb")
    if f is None:
        raise OSError(f"cannot read {mem}")
    try:
        gdal.VSIFSeekL(f, 0, 2)
        size = gdal.VSIFTellL(f)
        gdal.VSIFSeekL(f, 0, 0)
        return bytes(gdal.VSIFReadL(1, size, f))
    finally:
        gdal.VSIFCloseL(f)


def _write_piece(entities, mem: str, options: list, first, told: _Told, limit) -> int:
    """Up to ``limit`` (None: all) of ``entities`` as the drawing ``mem`` (closed when it
    returns), its first handle ``first`` (None: OGR's own first); the number written. None
    left to write after a piece: no drawing is made. The entities are made a batch at a
    time and then written (made and written by turns one by one, both went slower)."""
    from osgeo import ogr
    entities = iter(entities)

    def batch(count: int) -> list:
        n = _BATCH if limit is None else min(_BATCH, limit - count)
        return list(itertools.islice(entities, n))
    items = batch(0)
    if not items and first is not None:
        return 0
    ds = ogr.GetDriverByName("DXF").CreateDataSource(
        mem, options=options + ([] if first is None else [f"FIRST_ENTITY={first}"]))
    if ds is None:
        raise OSError(f"cannot create {mem}")
    count = 0
    try:
        lyr = ds.CreateLayer("entities", None, ogr.wkbUnknown)
        defn = lyr.GetLayerDefn()
        i_layer = defn.GetFieldIndex("Layer")
        while items:
            for layer, kind, coords, style in items:
                told.step(layer)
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
            count += len(items)
            items = batch(count) if limit is None or count < limit else []
    finally:
        lyr = ds = None                         # closed: OGR puts the drawing together
    return count


#: entities made at once before they are written (``_write_piece``)
_BATCH = 5000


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


def _drawing_plan(scene: Scene) -> tuple[list, int]:
    """The layers of ``_drawing``'s entities in the order they first come, and how many
    entities there are, worked out without making them (the layers are checked as the
    entities are written, ``_Told``)."""
    from .gather import BOREHOLES, SOUNDINGS, STATIONS
    names, total = {}, 0
    for e in scene.elements:
        texts = next((v.texts for v in e.values if v.texts is not None), None)
        n = 0
        if e.kind == POINTS:
            n = len(e.vertices) * (2 if e.group == STATIONS and texts is not None else 1)
        elif e.kind == LINES:
            cells = np.asarray(e.cells).reshape(-1, 2)
            if len(cells):                      # a run more wherever one does not go on
                n = 1 + int(np.count_nonzero(cells[1:, 0] != cells[:-1, 1]))
            if e.group in (BOREHOLES, SOUNDINGS):
                if texts is not None:
                    said = sum(1 for text, _c in zip(texts, cells) if text)
                else:
                    table = e.table.columns if e.table is not None else {}
                    said = min(len(cells), len(table.get("resistivity_ohm.m", [])))
                n += 1 + said
        if n:
            names.setdefault(dxf_text(f"{e.group} - {e.name}"), None)
        total += n
        for level, _xyz in e.contours:
            unit = e.values[0].unit if e.values else ""
            names.setdefault(dxf_text(f"Contours - {e.name} - {level} {unit}".strip()), None)
            total += 1
    return list(names), total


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
    plain = _plain_layers(layers)
    if not plain or len(plain) > _MOST_LAYERS:
        return None
    records = "".join(_LAYER_ZERO.replace("  5\n10\n", f"  5\n{_FIRST_HANDLE + i:X}\n")
                      .replace("  2\n0\n", f"  2\n{name}\n") for i, name in enumerate(plain))
    return text.replace(_LAYER_ZERO, _LAYER_ZERO + records)


def _plain_layers(layers: list) -> list:
    """The layers (once each, in order) that ``_header_text`` names in the header: not "0",
    no other differing only in case, no spaces at an end, printable."""
    names = list(dict.fromkeys(layers))
    folded: dict = {}
    for name in names:
        folded[name.casefold()] = folded.get(name.casefold(), 0) + 1
    return [n for n in names if n != "0" and folded[n.casefold()] == 1 and n == n.strip()
            and n.isprintable()]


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
