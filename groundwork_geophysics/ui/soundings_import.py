"""Import Soundings… without widgets: the files read (``read_files``), what the user chose
(``ImportPlan``), and ``run_import``, which writes the soundings into the Groundwork project
(``store.soundings_table``), adds the two tables to the QGIS project with a resistivity
style, builds or extends the Context Layers entry and, when asked, makes a profile per line.

A file with exactly one sounding names it after the file (program exports carry model names
such as "1" or "Station1_Smooth inv. #5 *" and several files may share a point name); of
several such files the ending all their names share is dropped ("_SMOOTH_inv"). Files with
several soundings keep the names they hold."""
from __future__ import annotations

import math
import re
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsFeatureRequest, QgsFillSymbol,
                       QgsGraduatedSymbolRenderer, QgsPointXY, QgsProviderRegistry,
                       QgsRendererRange, QgsVectorLayer)

from ..core import soundings as sounding_core
from ..core.context_settings import ContextSettings, SoundingSetting
from ..core.numbers import fmt_count, fmt_digits, fmt_trim
from ..readers.sounding_base import detect_soundings, read_soundings, sounding_reader
from ..readers.sounding_table import table_problem

TABLE_READER = "sounding_table"
TABLE_WORDS = "Table: assign the columns"
DIFFERENT_CRS = "The files use different coordinate systems; import them separately."
NO_POSITION = "without a position"
NO_POINT = "without a matching point"
SEVERAL_POINTS = "with more than one matching point"
TWICE = "the same sounding twice"
STORED = "already imported"
_OWN_REASONS = (NO_POSITION, NO_POINT, SEVERAL_POINTS, TWICE, STORED)
_NAMED_UP_TO = 3                    # a reason left out this often or less names the soundings
UNIT = "Ω·m"


class WrittenError(ValueError):
    """The import failed after the soundings were written into the Groundwork project: a
    retry would write them twice."""


class ImportCancelled(Exception):
    """The user stopped the import before the soundings were written: nothing was."""


@dataclass
class ImportPlan:
    """What the import dialog's user chose."""
    files: list
    reader: str | None = None                 # None: each file's detected reader
    reader_options: dict = field(default_factory=dict)  # for the table reader
    method: str = ""
    positions: str = "file"                   # "file" | "layer"
    file_crs: str = ""                        # authid or "WKT:…" of the files' positions
    position_layer_id: str = ""
    position_name_field: str = ""
    position_elevation_field: str = ""
    matches: dict = field(default_factory=dict)   # sounding name -> feature id or None
    elevation: str = "file"                   # "file" | "layer" | "none"
    append_to: int | None = None              # index of an existing entry
    profiles_per_line: bool = False
    # repeats of soundings already in the project / within these files: True leaves out
    # every repeat, False none, None (as the dialog starts) only those exactly the same as
    # the other sounding; one only nearly the same is imported then
    leave_out_stored: bool | None = None
    leave_out_twice: bool | None = None


@dataclass
class ImportResult:
    setting: SoundingSetting | None           # None: nothing new, nothing made
    entry: int | None
    imported: int
    left_out: list                            # [(sounding name, reason)]
    profiles: list                            # names of the profiles made
    message: str


@dataclass
class FilesRead:
    """What the files gave: the usable soundings, the common method and CRS ("" when they
    do not say), the soundings left out by the readers, the readers' notes, and the files
    that could not be read with their message."""
    soundings: list
    method: str
    crs: str
    skipped: list
    notes: list
    refused: list

    def note_lines(self) -> list[str]:
        """Plain lines for the dialog and ``read_files``: the files not read, the readers'
        notes and each sounding the readers left out, with its reason."""
        return ([message for _name, message in self.refused] + list(dict.fromkeys(self.notes))
                + [f"{name}: {reason}" for name, reason in self.skipped])


def _by_reason(pairs) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for name, reason in pairs:
        groups.setdefault(reason, []).append(name)
    return groups


def file_reader(path, reader: str | None = None, table_ready: bool = False) -> str | None:
    """The reader that reads ``path``: ``reader``, else the detected one, else the table
    reader once its columns are assigned (``table_ready``) for a file that can be a table,
    else None."""
    if reader:
        return reader
    found = detect_soundings(path)
    if found:
        return found[0]
    return TABLE_READER if table_ready and table_problem(path) is None else None


def _reason(message: str, fname: str) -> str:
    """A reader's message without the file name and the "no usable sounding" around it."""
    text = message[len(fname) + 2:] if message.startswith(f"{fname}: ") else message
    m = re.fullmatch(r"no usable sounding \((.*)\)", text)
    return m.group(1) if m else text


def file_line(path, refused: dict, table_ready: bool = False) -> tuple[str, bool]:
    """The file's line in the import dialog's list and whether it will be read: its format
    in the user's words, that a table's columns still need assigning, or why it is not read
    ("not a text file", "not a table of soundings", a reader's reason); ``refused``: the
    message of each file not read, by file name."""
    name, words, tail, readable = file_parts(path, refused, table_ready)
    return name + words + tail, readable


def file_parts(path, refused: dict, table_ready: bool = False) -> tuple[str, str, str, bool]:
    """``file_line`` in its parts: the file name, " – " and its format in the user's words
    (or ""), ": not read — " and why (or ""), and whether it will be read."""
    path = Path(path)
    name = file_reader(path, None, table_ready)
    if name is None:
        problem = table_problem(path)
        return ((path.name, "", f": not read — {problem}", False) if problem
                else (path.name, f" – {TABLE_WORDS}", "", True))
    message = refused.get(path.name)
    words = f" – {sounding_reader(name).label}"
    if message:
        return path.name, words, f": not read — {_reason(message, path.name)}", False
    return path.name, words, "", True


def format_words(path, reader: str | None = None, table_ready: bool = False) -> str:
    """A file's format in the user's words ("Aarhus Workbench / SPIA model"), or that its
    columns still need assigning."""
    name = file_reader(path, reader, table_ready)
    return sounding_reader(name).label if name else TABLE_WORDS


def read_all(files, reader: str | None = None, reader_options: dict | None = None,
             strict: bool = True) -> FilesRead:
    """Read every file; one that cannot be read is named in ``refused`` and the others are
    kept. Raises ValueError when no file gives a sounding (unless ``strict`` is False: the
    result then has none), and ``DIFFERENT_CRS`` when the files name two coordinate
    systems."""
    options = dict(reader_options or {})
    soundings, skipped, notes, refused = [], [], [], []
    methods, crss, singles = [], [], []
    for path in (Path(p) for p in files):
        name = file_reader(path, reader, bool(options))
        if name is None:
            problem = table_problem(path)
            refused.append((path.name, f"{path.name}: {problem}" if problem else
                            f"{path.name}: could not recognise the file as sounding models; "
                            "assign its columns"))
            continue
        try:
            got = read_soundings(path, name, **(options if name == TABLE_READER else {}))
        except (OSError, ValueError) as exc:
            refused.append((path.name, str(exc)))
            continue
        found = list(got.soundings)
        if len(found) == 1 and not got.skipped:
            singles.append((len(soundings), path.stem))
        soundings += found
        skipped += got.skipped
        notes += got.notes
        methods.append(got.method)
        crss.append(got.crs)
    if not soundings and strict:
        raise ValueError("; ".join(m for _n, m in refused) or "No sounding was found.")
    stems = sounding_core.names_from_stems([stem for _i, stem in singles])
    for (i, _stem), name in zip(singles, stems):
        soundings[i] = replace(soundings[i], name=name)
    named = {c for c in crss if c}
    if len(named) > 1:
        raise ValueError(DIFFERENT_CRS)
    said = {m for m in methods if m}
    return FilesRead(soundings, said.pop() if len(said) == 1 else "",
                     named.pop() if named else "", skipped, notes, refused)


def read_files(files, reader: str | None, reader_options: dict | None
               ) -> tuple[list, str, str, list[str]]:
    """(soundings, method, CRS, plain notes incl. the left-out counts by reason)."""
    got = read_all(files, reader, reader_options)
    return got.soundings, got.method, got.crs, got.note_lines()


# -- positions --------------------------------------------------------------------------------
def _text(value) -> str:
    if value is None or (hasattr(value, "isNull") and value.isNull()):
        return ""
    return str(value)


def _number(value) -> float | None:
    try:
        v = float(_text(value) or "nan")
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def point_names(layer, name_field: str) -> list[tuple[int, str]]:
    """(feature id, name) of every feature of ``layer``, the name from ``name_field``."""
    request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)
    request.setSubsetOfAttributes([name_field], layer.fields())
    return [(f.id(), _text(f[name_field]).strip()) for f in layer.getFeatures(request)]


def point_places(layer, name_field: str) -> list[tuple[int, str, tuple | None]]:
    """(feature id, name, (x, y) or None) of every feature of ``layer``."""
    request = QgsFeatureRequest()
    request.setSubsetOfAttributes([name_field], layer.fields())
    out = []
    for f in layer.getFeatures(request):
        g = f.geometry()
        p = None if g is None or g.isNull() or g.isEmpty() else g.centroid().asPoint()
        out.append((f.id(), _text(f[name_field]).strip(), None if p is None else (p.x(), p.y())))
    return out


def propose_matches(names: list[str], layer, name_field: str) -> dict:
    """Per sounding name the feature of ``layer`` that fits it (``soundings.fitting_names``:
    the same name with letters and digits compared and case ignored, else the name a file
    name starts with), None when no feature or more than one fits."""
    points = point_names(layer, name_field) if layer is not None and name_field else []
    hits = sounding_core.match_names(names, [n for _fid, n in points])
    return {n: (points[i][0] if i is not None else None) for n, i in zip(names, hits)}


def _crs(text: str) -> QgsCoordinateReferenceSystem:
    if text.startswith("WKT:"):
        return QgsCoordinateReferenceSystem.fromWkt(text[4:])
    return QgsCoordinateReferenceSystem(text) if text else QgsCoordinateReferenceSystem()


def _placed(plan: ImportPlan, soundings: list, project, files_crs: str):
    """(kept soundings, their x/y, their elevations, left out, the positions' CRS)."""
    kept, xy, heights, left = [], [], [], []
    if plan.positions == "layer":
        layer = project.mapLayer(plan.position_layer_id)
        if layer is None:
            raise ValueError("The layer with the positions is not in the project any more.")
        crs = layer.crs()
        unmatched = [s.name for s in soundings if plan.matches.get(s.name) is None]
        several = set()
        if unmatched and plan.position_name_field:
            names = [n for _fid, n in point_names(layer, plan.position_name_field)]
            fits = sounding_core.fitting_names(unmatched, names)
            several = {n for n, hits in zip(unmatched, fits) if len(hits) > 1}
        for s in soundings:
            fid = plan.matches.get(s.name)
            if fid is None:
                left.append((s.name, SEVERAL_POINTS if s.name in several else NO_POINT))
                continue
            f = layer.getFeature(fid)
            geometry = f.geometry() if f.isValid() else None
            if geometry is None or geometry.isNull() or geometry.isEmpty():
                left.append((s.name, NO_POSITION))
                continue
            p = geometry.centroid().asPoint()
            kept.append(s)
            xy.append((p.x(), p.y()))
            if plan.elevation == "layer" and plan.position_elevation_field:
                heights.append(_number(f[plan.position_elevation_field]))
            else:
                heights.append(s.elevation if plan.elevation == "file" else None)
        return kept, xy, heights, left, crs
    crs = _crs(plan.file_crs or files_crs)
    for s in soundings:
        if s.x is None or s.y is None or not (math.isfinite(s.x) and math.isfinite(s.y)):
            left.append((s.name, NO_POSITION))
            continue
        kept.append(s)
        xy.append((float(s.x), float(s.y)))
        heights.append(s.elevation if plan.elevation == "file" else None)
    return kept, xy, heights, left, crs


def _moved(xy, source, target, project) -> list[tuple[float, float]]:
    if source == target:
        return list(xy)
    ct = QgsCoordinateTransform(source, target, project)
    out = []
    try:
        for x, y in xy:
            p = ct.transform(QgsPointXY(x, y))
            out.append((p.x(), p.y()))
    except QgsCsException:
        raise ValueError(f"A position cannot be moved from {source.userFriendlyIdentifier()} "
                         f"into {target.userFriendlyIdentifier()}: check the coordinate "
                         "system of the positions.") from None
    return out


def _gdal_crs(crs: QgsCoordinateReferenceSystem) -> str:
    """The CRS as GDAL reads it: an EPSG code, else WKT (a custom QGIS CRS has no code GDAL
    knows)."""
    authid = crs.authid()
    if authid.upper().startswith("EPSG:"):
        return authid
    return crs.toWkt(Qgis.CrsWktVariant.Preferred)


def position_problem(xy, crs: QgsCoordinateReferenceSystem) -> str | None:
    """Why the positions do not fit ``crs`` (longitude/latitude under a projected system,
    values beyond ±180/±90 under a geographic one), else None."""
    from ..core.roles import looks_like_degrees
    pts = np.asarray(xy, dtype=float).reshape(-1, 2)
    if not len(pts) or not crs.isValid():
        return None
    name = crs.userFriendlyIdentifier()
    if crs.isGeographic():
        if (np.abs(pts[:, 0]) > 180).any() or (np.abs(pts[:, 1]) > 90).any():
            return (f"The positions are not longitude and latitude in degrees, as {name} "
                    "has them: choose the coordinate system of the positions.")
    elif looks_like_degrees(pts):
        return (f"The positions look like longitude and latitude in degrees, not like {name}: "
                "choose the coordinate system of the positions (for example EPSG:4326).")
    return None


def profile_offsets(store, xy) -> np.ndarray | None:
    """Each position's distance (in the store's CRS, as ``xy``) to the nearest profile of
    the Groundwork project; None when it has no profile."""
    profiles = [p for p in store.profiles() if len(p.xy) >= 2]
    pts = np.asarray(xy, dtype=float).reshape(-1, 2)
    if not profiles or not len(pts):
        return None
    return np.min([np.abs(p.chainage.project(pts)[1]) for p in profiles], axis=0)


def _near_box(pts: np.ndarray, line_xy, reach: float) -> np.ndarray:
    """The indices of ``pts`` inside the line's bounding box grown by ``reach`` and a metre
    more: no other point can lie within ``reach`` of the line."""
    xy = np.asarray(line_xy, dtype=float)
    grow = reach + 1.0
    with np.errstate(invalid="ignore"):
        inside = ((pts[:, 0] >= np.nanmin(xy[:, 0]) - grow)
                  & (pts[:, 0] <= np.nanmax(xy[:, 0]) + grow)
                  & (pts[:, 1] >= np.nanmin(xy[:, 1]) - grow)
                  & (pts[:, 1] <= np.nanmax(xy[:, 1]) + grow))
    return np.flatnonzero(inside)


def profile_reach(store, xy, within: float | None = None) -> np.ndarray | None:
    """Each position's distance (in the store's CRS, as ``xy``) to the nearest profile it
    lies beside, counted as the section counts (``core.context.project_points``: one beyond
    a profile's end is not beside it), inf beside none; None when the project has no
    profile. With ``within``, only distances up to it are worked out: a position farther
    from every profile it lies beside is inf (fast on thousands of profiles)."""
    from ..core.context import project_points
    profiles = [p for p in store.profiles() if len(p.xy) >= 2]
    pts = np.asarray(xy, dtype=float).reshape(-1, 2)
    if not profiles or not len(pts):
        return None
    out = np.full(len(pts), np.inf)
    bounded = within is not None and math.isfinite(within)
    for p in profiles:
        line = p.chainage.xy
        rows = _near_box(pts, line, within) if bounded else np.arange(len(pts))
        if not len(rows):
            continue
        for i, _s, off in project_points(line, pts[rows], np.inf):
            out[rows[i]] = min(out[rows[i]], abs(off))
    if bounded:
        out[out > within] = np.inf
    return out


#: the end of the import's message when the soundings give profiles their ground line
GROUND_WORDS = ("Profiles without an elevation model or station heights take their ground "
                "line from these soundings.")


def gives_ground(store, xy, heights, distance: float, settings, project) -> bool:
    """Whether a sounding with an elevation (``heights``, aligned with ``xy`` in the store's
    CRS) lies within ``distance`` beside a profile that has no other ground: no station
    heights or model with elevations (``section.data.has_own_heights``, as the section
    decides), and no elevation model with data along it."""
    from ..core.context import project_points
    from ..section.data import has_own_heights
    pts = np.asarray([q for q, h in zip(xy, heights) if h is not None and math.isfinite(h)],
                     dtype=float).reshape(-1, 2)
    if not len(pts):
        return False
    with store.reading():                       # one open file for every profile's questions
        for p in store.profiles():
            if len(p.xy) < 2 or has_own_heights(store, p.id):
                continue
            line = p.chainage.xy
            rows = _near_box(pts, line, distance) if math.isfinite(distance) else \
                np.arange(len(pts))
            if len(rows) and project_points(line, pts[rows], distance) and \
                    not _dem_covers(settings, project, p, store.crs_authid):
                return True
    return False


def _dem_covers(settings, project, profile, crs_authid: str) -> bool:
    """Whether Context Layers' elevation model has data along ``profile`` (as the section
    takes its ground from it)."""
    from ..section.dem_sampling import sample_profile
    from ..section.topography import dem_line
    layer = project.mapLayer(settings.dem_layer_id) if settings.dem_layer_id else None
    if layer is None:
        return False
    try:
        return dem_line(sample_profile(layer, profile.chainage, crs_authid, project)) is not None
    except Exception:                               # noqa: BLE001 - unreadable: no ground
        return False


def distance_words(km: float) -> str:
    """'These soundings lie about 5 000 km from the profiles of this project.'"""
    return f"These soundings lie about {fmt_count(km)} km from the profiles of this project."


#: km: soundings farther than this from every profile are named in the import dialog
FAR_KM = 50.0


def far_from_profiles(store, project, xy, crs) -> float | None:
    """How far (km) the nearest of the positions (in ``crs``) lies from a profile of the
    project when that is more than ``FAR_KM``, else None (also when the project has no
    profile or the positions cannot be moved into its CRS)."""
    try:
        moved = _moved(xy, crs, QgsCoordinateReferenceSystem(store.crs_authid), project)
    except ValueError:
        return None
    offsets = profile_offsets(store, moved)
    if offsets is None or not np.isfinite(offsets).any():
        return None
    km = float(np.nanmin(offsets)) / 1000.0
    return km if km > FAR_KM else None


#: two models are the same when each top and resistivity agrees to this share (a program's
#: CSV twin of a model file keeps three digits), tops also to 1 cm
SAME_SHARE = 0.01


def _layers_key(s) -> tuple[np.ndarray, np.ndarray]:
    return np.asarray(s.tops, dtype=float), np.asarray(s.values, dtype=float)


def _same_layers(a: tuple, b: tuple) -> bool:
    (ta, va), (tb, vb) = a, b
    return (len(ta) == len(tb) and len(va) == len(vb)
            and bool(np.all(np.abs(ta - tb) <= np.maximum(0.01, SAME_SHARE * np.abs(tb))))
            and bool(np.all(np.abs(va - vb) <= SAME_SHARE * np.abs(vb))))


def _equal_layers(a: tuple, b: tuple) -> bool:
    """Exactly the same tops and resistivities."""
    (ta, va), (tb, vb) = a, b
    return (np.array_equal(ta, tb, equal_nan=True)
            and np.array_equal(va, vb, equal_nan=True))


def _cell(x: float, y: float) -> tuple[int, int]:
    return int(math.floor(x / 0.01)), int(math.floor(y / 0.01))


class _Places:
    """Soundings by place (to 1 cm) and layers, to find one that equals another."""

    def __init__(self):
        self._by_cell: dict[tuple[int, int], list[tuple[float, float, tuple]]] = {}

    def add(self, x: float, y: float, key: tuple) -> None:
        self._by_cell.setdefault(_cell(x, y), []).append((x, y, key))

    def has(self, x: float, y: float, key: tuple) -> bool:
        return self.match(x, y, key) > 0

    def match(self, x: float, y: float, key: tuple) -> int:
        """2 when a sounding at the place has exactly these layers, 1 when only within
        ``SAME_SHARE``, 0 when none has."""
        cx, cy = _cell(x, y)
        best = 0
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for px, py, pkey in self._by_cell.get((cx + dx, cy + dy), ()):
                    if math.hypot(px - x, py - y) <= 0.01 + 1e-9 and _same_layers(pkey, key):
                        if _equal_layers(pkey, key):
                            return 2
                        best = 1
        return best


def _stored_places(setting: SoundingSetting, project) -> tuple[_Places, object] | None:
    """The soundings of an entry by place and layers, in its point layer's CRS (None when
    its layers are not in the project or lack the fields)."""
    from ..core.soundings import Sounding
    points, table = project.mapLayer(setting.layer_id), project.mapLayer(setting.log_layer_id)
    fields = (setting.log_id_field, setting.top_field, setting.value_field)
    if points is None or table is None or not setting.id_field or not all(fields) or \
            any(table.fields().indexOf(f) < 0 for f in fields) or \
            points.fields().indexOf(setting.id_field) < 0:
        return None
    layers: dict[str, list[tuple[float, float]]] = {}
    request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)
    request.setSubsetOfAttributes(list(fields), table.fields())
    for f in table.getFeatures(request):
        top, value = _number(f[setting.top_field]), _number(f[setting.value_field])
        if top is not None and value is not None:
            layers.setdefault(_text(f[setting.log_id_field]), []).append((top, value))
    places = _Places()
    request = QgsFeatureRequest().setSubsetOfAttributes([setting.id_field], points.fields())
    for f in points.getFeatures(request):
        g = f.geometry()
        rows = sorted(layers.get(_text(f[setting.id_field]), ()))
        if g is None or g.isNull() or g.isEmpty() or not rows:
            continue
        p = g.centroid().asPoint()
        s = Sounding("", [t for t, _v in rows], [v for _t, v in rows])
        places.add(p.x(), p.y(), _layers_key(s))
    return places, points.crs()


#: how "the same sounding" is decided, for the import dialog's tick boxes
SAME_WORDS = "the same position within 1 cm and the same layers"


#: ... and how one that is only nearly the same is
NEAR_WORDS = "the same position within 1 cm and layers within 1 %"


def repeats(kept, xy, entries, source, project) -> list[frozenset]:
    """Per sounding the kinds of repeat it is: ``STORED`` when it equals one stored in an
    entry of the project, ``TWICE`` when it equals an earlier one of the same import
    (``SAME_WORDS``, the layers within ``SAME_SHARE``); both, one or none. ``xy`` in
    ``source``."""
    return [kinds for kinds, _exact in repeat_kinds(kept, xy, entries, source, project)]


def repeat_kinds(kept, xy, entries, source, project) -> list[tuple[frozenset, frozenset]]:
    """Per sounding (``repeats``' kinds, those of them where the other sounding has exactly
    the same tops and resistivities): a record that only nearly equals another is the
    user's to leave out, not left out by default."""
    stored = [s for s in (_stored_places(e, project) for e in entries) if s is not None]
    moved = [_moved(xy, source, crs, project) if crs.isValid() else None for _p, crs in stored]
    seen = _Places()
    out: list[tuple[frozenset, frozenset]] = []
    for i, (s, (x, y)) in enumerate(zip(kept, xy)):
        key = _layers_key(s)
        kinds, exact = set(), set()
        found = max((places.match(*m[i], key) for (places, _c), m in zip(stored, moved)
                     if m is not None), default=0)
        for kind, level in ((STORED, found), (TWICE, seen.match(x, y, key))):
            if level:
                kinds.add(kind)
            if level == 2:
                exact.add(kind)
        out.append((frozenset(kinds), frozenset(exact)))
        seen.add(x, y, key)
    return out


def leave_out_doubles(kept, xy, heights, entries, source, project,
                      stored: bool | None = None, twice: bool | None = None) -> tuple:
    """(kept, xy, heights, left out) without the soundings that equal one stored in an entry
    of the project (``STORED``) or an earlier one of the same import (``TWICE``): the same
    place to 1 cm and the same layers (``repeats``). Per kind True leaves out every such
    repeat, False none (imported like any other sounding), None only those exactly the
    same as the other sounding, so one only nearly the same is imported."""
    def leaves(choice, kind, kinds, exact) -> bool:
        return kind in kinds and (choice is True or (choice is None and kind in exact))

    out_kept, out_xy, out_heights, left = [], [], [], []
    for s, q, h, (kinds, exact) in zip(kept, xy, heights,
                                       repeat_kinds(kept, xy, entries, source, project)):
        why = STORED if leaves(stored, STORED, kinds, exact) else \
            TWICE if leaves(twice, TWICE, kinds, exact) else None
        if why is not None:
            left.append((s.name, why))
        else:
            out_kept.append(s)
            out_xy.append(q)
            out_heights.append(h)
    return out_kept, out_xy, out_heights, left


# -- entries ---------------------------------------------------------------------------------
def _table_of(layer, store) -> str | None:
    """The table name when ``layer`` is a table of the Groundwork GeoPackage, else None."""
    if layer is None or layer.providerType() != "ogr":
        return None
    parts = QgsProviderRegistry.instance().decodeUri("ogr", layer.source())
    path, name = parts.get("path") or "", parts.get("layerName") or ""
    try:
        same = bool(path) and Path(path).resolve() == Path(store.path).resolve()
    except OSError:
        return None
    return name if same and name else None


_SOUNDING_TABLE = re.compile(r"soundings(_\d+)?(_layers)?")


def sounding_table_ids(store, project) -> set[str]:
    """Ids of the project's layers that are soundings tables an import made in the
    Groundwork project: the plugin's own layers, never offered as the user's points."""
    if store is None:
        return set()
    out = set()
    for layer in project.mapLayers().values():
        name = _table_of(layer, store) if isinstance(layer, QgsVectorLayer) else None
        if name and _SOUNDING_TABLE.fullmatch(name):
            out.add(layer.id())
    return out


def store_tables(setting: SoundingSetting, store, project) -> tuple[str, str] | None:
    """(point table, layer table) when the entry's two layers are tables of the Groundwork
    project (an import can add to them), else None (the user's own layers are never
    written)."""
    points = _table_of(project.mapLayer(setting.layer_id), store)
    layers = _table_of(project.mapLayer(setting.log_layer_id), store)
    return (points, layers) if points and layers else None


def append_targets(entries: list, store, project, method: str) -> list[int]:
    """Indices of the entries an import of ``method`` can add to."""
    want = (method or "").strip().casefold()
    return [i for i, s in enumerate(entries)
            if want and (s.method or "").strip().casefold() == want
            and store_tables(s, store, project) is not None]


def _new_setting(points, table, method: str, distance: float) -> SoundingSetting:
    from ..store.soundings_table import FIELDS
    return SoundingSetting(points.id(), log_layer_id=table.id(), method=method,
                           distance=distance, **FIELDS)


# -- style ------------------------------------------------------------------------------------
OPEN_TOP = sounding_core.OPEN_TOP      # the upper bound of the open last class


def _default_key(table_id: str) -> str:
    return f"sounding_default_style/{table_id}"


def default_class_breaks(values) -> np.ndarray:
    """The class bounds of the default style: four per decade, over the range the section's
    automatic colour scale takes (2nd to 98th percentile), at least two classes; the first
    class starts at 0 and the last ends at ``OPEN_TOP``, so outliers take the end colours."""
    from ..core.colors import ColorScale
    scale = ColorScale.auto(values, log=True)
    first = math.floor(4 * math.log10(scale.vmin) + 1e-9)
    last = max(math.ceil(4 * math.log10(scale.vmax) - 1e-9), first + 2)
    breaks = 10.0 ** (np.arange(first, last + 1) / 4.0)
    breaks[0], breaks[-1] = 0.0, OPEN_TOP
    return breaks


def _class_label(a: float, b: float) -> str:
    if a <= 0:
        return f"< {fmt_digits(b, 2)} {UNIT}"
    if b >= OPEN_TOP:
        return f"> {fmt_digits(a, 2)} {UNIT}"
    return f"{fmt_digits(a, 2)} – {fmt_digits(b, 2)} {UNIT}"


def table_values(soundings) -> list[float]:
    """The resistivities ``store.soundings_table`` writes for ``soundings`` (one per layer
    row) as ``default_sounding_style`` reads them back: finite ones only."""
    out = []
    for s in soundings:
        for _top, _bottom, value in zip(s.tops, s.bottoms, s.values):
            v = float(value)
            if math.isfinite(v):
                out.append(v)
    return out


def default_sounding_style(layer, values=None) -> None:
    """A graduated style on the resistivity of a sounding layer table, kept for the table as
    Soundings Style… keeps it: logarithmic classes (``default_class_breaks``) in the colours
    of the section's default resistivity ramp. Remembered as the import's default, so that
    an import added to the table makes it again only while nobody changed it. ``values``:
    the table's resistivities when the caller has them (``table_values`` of what a new
    table was written from); else they are read from the table."""
    from ..core.colors import ColorScale
    from ..section.borehole_style import STYLE_SCOPE, save_renderer
    from ..section.ramps import ramp_for_cmap
    from ..store.soundings_table import FIELDS
    name = FIELDS["value_field"]
    if layer.fields().indexOf(name) < 0:
        return
    if values is None:
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)
        request.setSubsetOfAttributes([name], layer.fields())
        values = (_number(f[name]) for f in layer.getFeatures(request))
    values = [v for v in values if v is not None and v > 0]
    if not values:
        return
    breaks = default_class_breaks(values)
    ramp = ramp_for_cmap(ColorScale().cmap)
    n = len(breaks) - 1
    ranges = []
    for i, (a, b) in enumerate(zip(breaks[:-1], breaks[1:])):
        symbol = QgsFillSymbol.createSimple({})
        symbol.setColor(ramp.color(i / (n - 1) if n > 1 else 0.0))
        ranges.append(QgsRendererRange(float(a), float(b), symbol, _class_label(a, b)))
    renderer = QgsGraduatedSymbolRenderer(name, ranges)
    renderer.setSourceColorRamp(ramp.clone())
    project = layer.project()
    save_renderer(project, layer.id(), renderer)
    project.writeEntry(STYLE_SCOPE, _default_key(layer.id()), _style_text(project, layer.id()))


def _style_text(project, table_id: str) -> str:
    from ..section.borehole_style import STYLE_SCOPE, style_key
    return project.readEntry(STYLE_SCOPE, style_key(table_id), "")[0]


def has_default_style(project, table_id: str) -> bool:
    """Whether the table's style is still the one the import made."""
    from ..section.borehole_style import STYLE_SCOPE
    made = project.readEntry(STYLE_SCOPE, _default_key(table_id), "")[0]
    return bool(made) and made == _style_text(project, table_id)


# -- profiles ---------------------------------------------------------------------------------
#: metres: a profile made from a line keeps each sounding within this of its line (or within
#: the entry's search distance when that is smaller)
LINE_TOLERANCE = 1.0


def lines_of(soundings: list) -> dict[str, list[int]]:
    """The soundings' indices per distinct non-empty line, in file order."""
    by_line: dict[str, list[int]] = {}
    for i, s in enumerate(soundings):
        line = (s.line or "").strip()
        if line:
            by_line.setdefault(line, []).append(i)
    return by_line


def profiles_for_lines(soundings: list, xy, elevations, method: str, crs_authid: str,
                       distance: float = LINE_TOLERANCE) -> list[tuple]:
    """One (profile, station set) per distinct non-empty line with at least two soundings at
    different places (``core.model.profile_along``: ordered along the line's main direction,
    the line simplified to within ``LINE_TOLERANCE`` or ``distance`` of each sounding); the
    station heights are the soundings' elevations (none where a sounding has none). Named
    "{Method} line {line}"."""
    from ..core.model import profile_along
    tolerance = min(LINE_TOLERANCE, max(float(distance), 0.0))
    by_line = lines_of(soundings)
    label = sounding_core.method_label(method)
    out = []
    for line, rows in by_line.items():
        keep = _one_per_place(rows, xy)
        if len(keep) < 2:
            continue
        z = [np.nan if elevations[i] is None else float(elevations[i]) for i in keep]
        xyz = np.column_stack([np.asarray([xy[i] for i in keep], dtype=float), z])
        out.append(profile_along(f"{label} line {line}", crs_authid, xyz,
                                 [soundings[i].name for i in keep], method, tolerance))
    return out


def _one_per_place(rows: list[int], xy) -> list[int]:
    """The rows without those at a place (to 1 cm) an earlier row has."""
    seen, keep = set(), []
    for i in rows:
        place = (round(float(xy[i][0]), 2), round(float(xy[i][1]), 2))
        if place not in seen:
            seen.add(place)
            keep.append(i)
    return keep


def lines_without_profile(soundings: list, xy) -> int:
    """How many lines have fewer than two places, so that no profile is made for them."""
    return sum(1 for rows in lines_of(soundings).values() if len(_one_per_place(rows, xy)) < 2)


def _free_name(name: str, taken: set[str]) -> str:
    out, k = name, 2
    while out.casefold() in taken:
        out, k = f"{name} ({k})", k + 1
    taken.add(out.casefold())
    return out


# -- the message ------------------------------------------------------------------------------
def _plural(n: int, word: str) -> str:
    return f"{fmt_count(n)} {word}{'' if n == 1 else 's'}"


def left_out_words(left_out: list) -> str:
    """"3 left out: 2 without a position (A, B), 1 (VES 7): a resistivity is zero or
    negative"; up to ``_NAMED_UP_TO`` soundings of a reason are named; a single reason of
    the import's own is not counted twice ("24 left out: already imported")."""
    groups = _by_reason(left_out)
    parts = []
    for reason, names in groups.items():
        n = len(names)
        named = f" ({', '.join(names)})" if n <= _NAMED_UP_TO else ""
        if reason in _OWN_REASONS:
            parts.append((reason if len(groups) == 1 else f"{fmt_count(n)} {reason}") + named)
        elif named:
            parts.append(f"{n}{named}: {reason}")
        else:
            parts.append(f"{fmt_count(n)}: {reason}")
    return f"{fmt_count(len(left_out))} left out: {', '.join(parts)}"


def import_message(imported: int, lines: int, left_out: list, refused: list,
                   profiles: int = 0, notes=()) -> str:
    """"212 soundings on 4 lines imported.", "30 soundings imported; 3 left out: 2 without
    a position (A, B), 1 (VES 7): a resistivity is zero or negative.", the files not read,
    the profiles made and the readers' notes."""
    text = _plural(imported, "sounding") if imported else "No sounding"
    if lines and imported:
        text += f" on {_plural(lines, 'line')}"
    text += " imported"
    if left_out:
        text += "; " + left_out_words(left_out)
    text += "."
    if refused:
        text += f" {_plural(len(refused), 'file')} not read: {', '.join(refused)}."
    if profiles:
        text += f" {_plural(profiles, 'profile')} made."
    for note in dict.fromkeys(notes):
        text += f" {note}"
    return text


#: the result of an import into a project without a profile: where the soundings are
NO_PROFILE_WORDS = ("The soundings are on the map; they show on any profile drawn within "
                    "{distance} of them.")


def reach_words(offsets, distance: float) -> str:
    """How many of the soundings lie within ``distance`` of a profile, when not all do."""
    if offsets is None or not len(offsets):
        return ""
    near = int(np.count_nonzero(np.asarray(offsets) <= distance + 1e-9))
    if near == len(offsets):
        return ""
    d = f"{fmt_trim(distance, 2)} m"
    if near == 0:
        return (f"None of them lies within {d} of a profile: raise “Search distance for these "
                "soundings” in Context Layers › Soundings.")
    return f"{fmt_count(near)} of {fmt_count(len(offsets))} lie within {d} of a profile."


# -- the import -------------------------------------------------------------------------------
def _add_layer(project, uri: str, name: str):
    from .project_actions import plugin_group
    layer = QgsVectorLayer(uri, name, "ogr")
    if not layer.isValid():
        raise RuntimeError(f"QGIS cannot open the layer “{name}”")
    project.addMapLayer(layer, False)
    plugin_group(project.layerTreeRoot()).addLayer(layer)
    return layer


def _refresh(layer) -> None:
    if layer is None:
        return
    layer.dataProvider().reloadData()
    layer.updateExtents()
    layer.triggerRepaint()


@contextmanager
def _gdal_errors():
    """GDAL, OGR and OSR raise inside the block only (as ``store.gpkg_store`` does)."""
    from osgeo import gdal, ogr, osr
    with ExitStack() as stack:
        for module in (gdal, ogr, osr):
            stack.enter_context(module.ExceptionMgr(useExceptions=True))
        yield


def _write(store, kept, xy, heights, method, crs, tables, progress=None):
    from osgeo import osr

    from ..store.soundings_table import write_soundings
    text = _gdal_crs(crs)
    with _gdal_errors():
        try:
            osr.SpatialReference().SetFromUserInput(text)
        except RuntimeError:
            raise ValueError(f"The soundings cannot be saved in the Groundwork project in "
                             f"{crs.userFriendlyIdentifier()}; choose a coordinate system "
                             "with an EPSG code.") from None
        try:
            return write_soundings(Path(store.path), kept, xy, heights, method, text,
                                   append_to=tables, progress=progress)
        except (ValueError, RuntimeError) as exc:
            if tables is not None and "coordinate reference system" in str(exc):
                raise ValueError("The soundings could not be added: the entry's soundings "
                                 "layer is in another coordinate system than its table in the "
                                 "Groundwork project.") from None
            if tables is not None and "not a soundings table" in str(exc):
                raise ValueError("The soundings could not be added: the entry's layers are no "
                                 "longer soundings tables of this Groundwork project.") from None
            raise ValueError(f"The soundings could not be saved: {exc}") from None


def run_import(plan: ImportPlan, store, project, settings: ContextSettings,
               progress=None) -> ImportResult:
    """Import as ``plan`` says into ``store`` and ``project``; ``settings.soundings`` gets
    the new entry (or keeps the one added to). Raises ValueError with a plain message when
    nothing can be imported. A sounding that equals one of the same import or one already in
    an entry is left out; when none is left, nothing is made (the result has no setting).
    Once the soundings are written, the entry is made whatever follows: a style or profile
    that fails is said in the message (a retry would write the soundings twice).
    ``progress(percent, can_stop)`` is told how far the import is; while ``can_stop`` it may
    raise ``ImportCancelled`` (nothing is written then), afterwards the import goes on to
    its end."""
    step = progress or (lambda _percent, _can_stop: None)
    step(0, True)
    got = read_all(plan.files, plan.reader, plan.reader_options)
    step(10, True)
    kept, xy, heights, left, source = _placed(plan, got.soundings, project, got.crs)
    left_out = list(got.skipped) + left
    if not kept:
        raise ValueError("No sounding has a position: nothing was imported.")
    if not plan.method.strip():
        raise ValueError("Choose the method of the soundings: TEM or VES.")
    if not source.isValid():
        raise ValueError("Choose the coordinate system of the positions: the files do not "
                         "name one.")
    problem = position_problem(xy, source) if plan.positions == "file" else None
    if problem:
        raise ValueError(problem)
    store_crs = QgsCoordinateReferenceSystem(store.crs_authid)
    entry = None
    tables = None
    target = store_crs
    if plan.append_to is not None:
        entry = settings.soundings[plan.append_to]
        tables = store_tables(entry, store, project)
        if tables is None:
            raise ValueError("The soundings can only be added to an entry whose layers were "
                             "imported into this Groundwork project.")
        target = project.mapLayer(entry.layer_id).crs()
    moved = _moved(xy, source, target, project)
    kept, moved, heights, doubles = leave_out_doubles(kept, moved, heights, settings.soundings,
                                                      target, project, plan.leave_out_stored,
                                                      plan.leave_out_twice)
    left_out += doubles
    refused = [n for n, _m in got.refused]
    if not kept:
        message = import_message(0, 0, left_out, refused) + " No set, layer or profile was made."
        return ImportResult(None, None, 0, left_out, [], message)
    step(15, True)
    point_table, layer_table, ids = _write(store, kept, moved, heights, plan.method, target,
                                           tables, lambda done: step(15 + 55 * done, True))
    step(70, False)
    try:
        return _after_write(plan, store, project, settings, got, kept, moved, heights,
                            target, store_crs, entry, (point_table, layer_table), ids,
                            left_out, refused, step)
    except WrittenError:
        raise
    except (ValueError, OSError, RuntimeError) as exc:    # written: a retry writes twice
        raise WrittenError(f"The soundings were saved in the Groundwork project (tables "
                           f"{point_table} and {layer_table}), but then: {exc} Do not import "
                           "the files again.") from None


def _after_write(plan, store, project, settings, got, kept, moved, heights, target,
                 store_crs, entry, tables, ids, left_out, refused,
                 step=lambda _percent, _can_stop: None) -> ImportResult:
    """Everything ``run_import`` does once the soundings are written: the layers and the
    entry, the style, the profiles, the message."""
    point_table, layer_table = tables
    label = sounding_core.method_label(plan.method)
    problems = []
    if entry is None:
        try:
            points = _add_layer(project, f"{store.path}|layername={point_table}",
                                f"{label} soundings")
            table = _add_layer(project, f"{store.path}|layername={layer_table}",
                               f"{label} sounding layers")
        except RuntimeError as exc:
            raise WrittenError(f"The soundings were saved in the Groundwork project (tables "
                               f"{point_table} and {layer_table}), but {exc}: add them to "
                               "the project and set up an entry for them; do not import the "
                               "files again.") from None
        entry = _new_setting(points, table, plan.method, settings.buffer)
        settings.soundings.append(entry)
        index = len(settings.soundings) - 1
        try:
            default_sounding_style(table, table_values(kept))   # what was just written
        except Exception as exc:                    # noqa: BLE001 - the entry is kept
            problems.append(f"No style was made for the layers ({exc}).")
    else:
        index = plan.append_to
        for layer_id in (entry.layer_id, entry.log_layer_id):
            _refresh(project.mapLayer(layer_id))
        if has_default_style(project, entry.log_layer_id):
            try:                                    # the classes span the new values too
                default_sounding_style(project.mapLayer(entry.log_layer_id))
            except Exception as exc:                # noqa: BLE001 - the soundings are kept
                problems.append(f"The style of the layers was not renewed ({exc}).")
    on_store = _moved(moved, target, store_crs, project)
    step(80, False)
    made = []
    if plan.profiles_per_line:
        made, failed = _make_profiles(store, project, kept, on_store, heights, plan.method,
                                      entry.distance, lambda done: step(80 + 15 * done, False))
        if failed:
            problems.append(failed)
        single = lines_without_profile(kept, on_store)
        if single:
            problems.append(f"{_plural(single, 'line')} with a single sounding got no "
                            "profile.")
    step(95, False)
    lines = len({(s.line or "").strip() for s in kept} - {""})
    message = import_message(len(ids), lines, left_out, refused, len(made), got.notes)
    offsets = profile_reach(store, on_store, within=entry.distance + 1e-9)  # as reach_words
    reach = reach_words(offsets, entry.distance)
    if offsets is None and len(on_store):           # no profile in the project yet
        reach = NO_PROFILE_WORDS.format(distance=f"{fmt_trim(entry.distance, 2)} m")
    ground = gives_ground(store, on_store, heights, entry.distance, settings, project)
    message = " ".join([message] + problems + ([reach] if reach else [])
                       + ([GROUND_WORDS] if ground else []))
    return ImportResult(entry, index, len(ids), left_out, made, message)


def _full_stop(text: str) -> str:
    """``text`` ending as a sentence (a full stop added unless it has one)."""
    return text if text.rstrip().endswith((".", "!", "?")) else text.rstrip() + "."


def _make_profiles(store, project, soundings, xy, heights, method, distance, progress=None
                   ) -> tuple[list[str], str]:
    """(names of the profiles made, what failed or ""). All are saved in one transaction;
    should that fail, they are saved one by one, so that those before the one that fails
    are kept and it is said which failed. ``progress(fraction)`` is told how far it is."""
    from .project_actions import refresh_layers
    taken = {p.name.casefold() for p in store.profiles()}
    names, failed = [], ""
    try:
        pairs = profiles_for_lines(soundings, xy, heights, method, store.crs_authid, distance)
    except (ValueError, OSError, RuntimeError) as exc:
        return [], _full_stop(f"No profile was made for the lines: {exc}")
    named = []
    for profile, sset in pairs:
        name = _free_name(profile.name, taken)
        named.append((replace(profile, name=name), replace(sset, name=name), None))
    try:
        store.save_imports(named, None if progress is None or not named
                           else lambda k: progress(k / len(named)))
    except (ValueError, OSError, RuntimeError):
        pass                                    # one by one: as far as it goes
    else:
        names = [profile.name for profile, _s, _d in named]
        if names:
            refresh_layers(store, project)
        return names, failed
    taken = {p.name.casefold() for p in store.profiles()}
    for profile, sset in pairs:
        name = _free_name(profile.name, taken)
        try:
            store.save_import(replace(profile, name=name), replace(sset, name=name), None)
        except (ValueError, OSError, RuntimeError) as exc:
            failed = (f"No profile was made for {profile.name}"
                      + (" and the lines after it" if profile is not pairs[-1][0] else "")
                      + _full_stop(f": {exc}"))
            break
        names.append(name)
    if names:
        refresh_layers(store, project)
    return names, failed
