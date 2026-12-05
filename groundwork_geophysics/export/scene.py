"""A Groundwork project as plain 3D elements, in the project's coordinates: what every
export format is written from. QGIS-free.

An element is points, lines (segments between vertices) or a surface (triangles), with
values attached to its vertices or to its cells (a line's segments, a surface's triangles).
A table gives the same content as rows for people and for programs that read tables.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

POINTS, LINES, SURFACE = "points", "lines", "surface"
ON_VERTICES, ON_CELLS = "vertices", "cells"


@dataclass
class Values:
    """One attribute of an element: a number per vertex or cell, or (``texts``) a text per
    vertex or cell. ``colours`` (n, 3; 0..255) with ``limits`` is the colour scale the
    numbers are shown with in Groundwork; ``log``: the scale is logarithmic."""
    name: str
    values: np.ndarray | None = None
    on: str = ON_CELLS
    unit: str = ""
    colours: np.ndarray | None = None
    limits: tuple | None = None
    log: bool = False
    texts: list | None = None

    @property
    def label(self) -> str:
        return f"{self.name} ({self.unit})" if self.unit else self.name

    def __len__(self) -> int:
        return len(self.texts) if self.texts is not None else len(self.values)


@dataclass
class Table:
    """Rows for a CSV file: ``columns`` maps a column name to its values (all of one
    length); ``about`` says in a sentence what a row is."""
    name: str
    columns: dict
    about: str = ""

    def __len__(self) -> int:
        return len(next(iter(self.columns.values()))) if self.columns else 0


@dataclass
class Element:
    kind: str                           # POINTS, LINES or SURFACE
    name: str
    #: what it is, for sorting and folder names: "Profiles", "Stations", "Models",
    #: "Soundings", "Boreholes", "Interpretation"
    group: str
    vertices: np.ndarray                # (n, 3) x, y, z
    cells: np.ndarray | None = None     # (m, 2) segments or (m, 3) triangles
    values: list = field(default_factory=list)
    description: str = ""
    colour: tuple | None = None         # (r, g, b) of the whole element
    table: Table | None = None
    #: contour lines of a model for a drawing: [(level text, (k, 3) vertices), ...]
    contours: list = field(default_factory=list)

    def __post_init__(self):
        self.vertices = np.asarray(self.vertices, dtype=float).reshape(-1, 3)
        if self.cells is not None:
            width = 2 if self.kind == LINES else 3
            self.cells = np.asarray(self.cells, dtype=np.int64).reshape(-1, width)

    def count(self, on: str) -> int:
        if on == ON_VERTICES or self.cells is None:
            return len(self.vertices)
        return len(self.cells)

    def check(self) -> None:
        """Raise ValueError when the element does not hold together."""
        if self.kind not in (POINTS, LINES, SURFACE):
            raise ValueError(f"{self.name}: unknown kind {self.kind!r}")
        if self.kind != POINTS and self.cells is None:
            raise ValueError(f"{self.name}: {self.kind} without cells")
        if self.cells is not None and len(self.cells) and (
                self.cells.min() < 0 or self.cells.max() >= len(self.vertices)):
            raise ValueError(f"{self.name}: a cell names a vertex that is not there")
        for v in self.values:
            if len(v) != self.count(v.on):
                raise ValueError(f"{self.name}: {v.name} has {len(v)} values for "
                                 f"{self.count(v.on)} {v.on}")


@dataclass
class Scene:
    """Everything that is exported. ``crs``: the coordinate reference system's id
    ("EPSG:25832") and ``crs_name`` its name; ``notes``: what the reader should know (a
    profile without real heights, what was left out)."""
    name: str
    crs: str
    crs_name: str = ""
    elements: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    source: str = ""                    # "Groundwork 0.19.0"

    def groups(self) -> list:
        seen = []
        for e in self.elements:
            if e.group not in seen:
                seen.append(e.group)
        return seen

    def about(self) -> str:
        """One paragraph for a file's description field."""
        crs = f"{self.crs} ({self.crs_name})" if self.crs_name else self.crs
        text = f"Coordinates: {crs}; x = easting, y = northing, z = elevation; metres."
        return f"Exported from {self.source}. {text}" if self.source else text
