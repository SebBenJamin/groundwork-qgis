"""A scene as an Open Mining Format file, version 0.9 (the version Seequent's programs
read and the ``omf`` Python library 1.0 writes).

The file: a 60 byte header (magic number, version text, the project's id, where the JSON
starts), then the arrays, each compressed with zlib, then one JSON dictionary of every
object by its id; objects name each other by id and arrays by their place in the file.
Written here without the ``omf`` library (it has no ready-made package to install into
QGIS); the tests read these files back with that library.
"""
from __future__ import annotations

import json
import struct
import uuid
import zlib
from datetime import datetime, timezone

import numpy as np

from .scene import LINES, ON_VERTICES, POINTS, SURFACE, Scene

MAGIC = b"\x84\x83\x82\x81"
VERSION = b"OMF-v0.9.0"
GREY = (127, 127, 127)
GRADIENT = 128                          # the length of a colour scale in the format
#: where an attribute sits, in the format's words
_ON_CELLS = {POINTS: "vertices", LINES: "segments", SURFACE: "faces"}


class _File:
    """The open file with the objects gathered so far."""

    def __init__(self, handle):
        self.handle = handle
        self.objects: dict = {}
        self.now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def add(self, kind: str, **fields) -> str:
        uid = str(uuid.uuid4())
        self.objects[uid] = {"date_created": self.now, "date_modified": self.now, **fields,
                             "__class__": kind}
        return uid

    def array(self, kind: str, values, dtype: str) -> str:
        data = np.ascontiguousarray(np.asarray(values).astype(dtype))
        start = self.handle.tell()
        self.handle.write(zlib.compress(data.tobytes()))
        return self.add(kind, array={"start": start, "dtype": dtype,
                                     "length": self.handle.tell() - start})


def _colour(rgb) -> list:
    return [int(c) for c in (GREY if rgb is None else rgb)][:3]


def _gradient(colours) -> list:
    """The colour scale as the 128 colours the format asks for."""
    colours = np.asarray(colours, dtype=float).reshape(-1, 3)
    at = np.linspace(0.0, len(colours) - 1.0, GRADIENT)
    steps = np.arange(len(colours))
    ramp = np.c_[[np.interp(at, steps, colours[:, k]) for k in range(3)]].T
    return [[int(round(c)) for c in row] for row in ramp]


def _attributes(out: _File, element) -> list:
    made = []
    for v in element.values:
        where = "vertices" if v.on == ON_VERTICES else _ON_CELLS[element.kind]
        if v.texts is not None:                 # texts: a number per item and their legend
            words = sorted(set(str(t) for t in v.texts))
            index = {w: i for i, w in enumerate(words)}
            legend = out.add("Legend", name=v.name, description="",
                             values=out.add("StringArray", array=words))
            made.append(out.add(
                "MappedData", name=v.label, description="", location=where,
                array=out.array("ScalarArray", [index[str(t)] for t in v.texts], "<i8"),
                legends=[legend]))
            continue
        values = np.asarray(v.values, dtype=float)
        if v.colours is not None and v.limits is not None:
            lo, hi = (float(x) for x in v.limits)
            shown, name = values, v.label
            if v.log:                           # the format's colour scale is linear
                with np.errstate(divide="ignore", invalid="ignore"):
                    shown = np.where(values > 0, np.log10(values), np.nan)
                lo, hi, name = float(np.log10(lo)), float(np.log10(hi)), f"log10 {v.label}"
            gradient = out.add("ColorArray", array=_gradient(v.colours))
            colormap = out.add("ScalarColormap", name="", description="", gradient=gradient,
                               limits=[lo, hi])
            made.append(out.add("ScalarData", name=name, description="", location=where,
                                array=out.array("ScalarArray", shown, "<f8"),
                                colormap=colormap))
            if not v.log:
                continue
        made.append(out.add("ScalarData", name=v.label, description="", location=where,
                            array=out.array("ScalarArray", values, "<f8")))
    return made


def _element(out: _File, element) -> str:
    vertices = out.array("Vector3Array", element.vertices, "<f8")
    common = {"name": element.name, "description": element.description,
              "data": _attributes(out, element), "color": _colour(element.colour)}
    origin = [0.0, 0.0, 0.0]
    if element.kind == POINTS:
        geometry = out.add("PointSetGeometry", origin=origin, vertices=vertices)
        return out.add("PointSetElement", **common, textures=[], subtype="point",
                       geometry=geometry)
    if element.kind == LINES:
        geometry = out.add("LineSetGeometry", origin=origin, vertices=vertices,
                           segments=out.array("Int2Array", element.cells, "<i8"))
        return out.add("LineSetElement", **common, subtype="line", geometry=geometry)
    geometry = out.add("SurfaceGeometry", origin=origin, vertices=vertices,
                       triangles=out.array("Int3Array", element.cells, "<i8"))
    return out.add("SurfaceElement", **common, textures=[], subtype="surface",
                   geometry=geometry)


def write_omf(scene: Scene, path, author: str = "") -> int:
    """Write ``scene`` to ``path`` (an .omf file); returns the number of elements. An
    element without vertices is left out (the format has no empty element)."""
    elements = [e for e in scene.elements if len(e.vertices)]
    for element in elements:
        element.check()
    with open(path, "wb") as handle:
        out = _File(handle)
        project = uuid.uuid4()
        handle.write(MAGIC)
        handle.write(struct.pack("<32s", VERSION.ljust(32, b"\x00")))
        handle.write(struct.pack("<16s", project.bytes))
        handle.write(struct.pack("<Q", 0))
        ids = [_element(out, e) for e in elements]
        notes = " ".join(scene.notes)
        out.objects[str(project)] = {
            "date_created": out.now, "date_modified": out.now, "name": scene.name,
            "description": (scene.about() + (" " + notes if notes else "")).strip(),
            "author": author, "revision": "", "units": "m", "elements": ids,
            "origin": [0.0, 0.0, 0.0], "__class__": "Project"}
        start = handle.tell()
        handle.write(json.dumps(out.objects).encode("utf-8"))
        handle.seek(52)
        handle.write(struct.pack("<Q", start))
    return len(elements)
