"""Import Soundings… without widgets: the files read (``read_files``), what the user chose
(``ImportPlan``), and ``run_import``, which writes the soundings into the Groundwork project
(``store.soundings_table``), adds the two tables to the QGIS project with a resistivity
style, builds or extends the Context Layers entry and, when asked, makes a profile per line.

A file with exactly one sounding names it after the file (program exports carry model names
such as "1" or "Station1_Smooth inv. #5 *" and several files may share a point name); files
with several soundings keep the names they hold."""
from __future__ import annotations

import math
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
from ..core.numbers import fmt_count, fmt_digits
from ..readers.sounding_base import detect_soundings, read_soundings, sounding_reader

TABLE_READER = "sounding_table"
TABLE_WORDS = "Table: assign the columns"
DIFFERENT_CRS = "The files use different coordinate systems; import them separately."
NO_POSITION = "without a position"
NO_POINT = "without a matching point"
_OWN_REASONS = (NO_POSITION, NO_POINT)
_NAMED_UP_TO = 3                    # a reason left out this often or less names the soundings
UNIT = "Ω·m"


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


@dataclass
class ImportResult:
    setting: SoundingSetting
    entry: int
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
        """Plain lines for the dialog and ``read_files``: refused files, the readers' notes,
        and the left-out soundings counted by reason."""
        out = [message for _name, message in self.refused] + list(self.notes)
        for reason, names in _by_reason(self.skipped).items():
            n = len(names)
            out.append(f"{fmt_count(n)} sounding{'' if n == 1 else 's'} left out: {reason}")
        return out


def _by_reason(pairs) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for name, reason in pairs:
        groups.setdefault(reason, []).append(name)
    return groups


def file_reader(path, reader: str | None = None, table_ready: bool = False) -> str | None:
    """The reader that reads ``path``: ``reader``, else the detected one, else the table
    reader once its columns are assigned (``table_ready``), else None."""
    if reader:
        return reader
    found = detect_soundings(path)
    if found:
        return found[0]
    return TABLE_READER if table_ready else None


def format_words(path, reader: str | None = None, table_ready: bool = False) -> str:
    """A file's format in the user's words ("Aarhus Workbench / SPIA model"), or that its
    columns still need assigning."""
    name = file_reader(path, reader, table_ready)
    return sounding_reader(name).label if name else TABLE_WORDS


def read_all(files, reader: str | None = None, reader_options: dict | None = None
             ) -> FilesRead:
    """Read every file; one that cannot be read is named in ``refused`` and the others are
    kept. Raises ValueError when no file gives a sounding, and ``DIFFERENT_CRS`` when the
    files name two coordinate systems."""
    options = dict(reader_options or {})
    soundings, skipped, notes, refused = [], [], [], []
    methods, crss = [], []
    for path in (Path(p) for p in files):
        name = file_reader(path, reader, bool(options))
        if name is None:
            refused.append((path.name, f"{path.name}: could not recognise the file as "
                                       "sounding models; assign its columns"))
            continue
        try:
            got = read_soundings(path, name, **(options if name == TABLE_READER else {}))
        except (OSError, ValueError) as exc:
            refused.append((path.name, str(exc)))
            continue
        found = list(got.soundings)
        if len(found) == 1 and not got.skipped:
            found = [replace(found[0], name=path.stem)]
        soundings += found
        skipped += got.skipped
        notes += got.notes
        methods.append(got.method)
        crss.append(got.crs)
    if not soundings:
        raise ValueError("; ".join(m for _n, m in refused) or "No sounding was found.")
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


def propose_matches(names: list[str], layer, name_field: str) -> dict:
    """Per sounding name the feature of ``layer`` with the same name (letters and digits
    compared, case ignored), None when no feature or more than one fits."""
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
        for s in soundings:
            fid = plan.matches.get(s.name)
            if fid is None:
                left.append((s.name, NO_POINT))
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
def default_sounding_style(layer) -> None:
    """A graduated style on the resistivity of a sounding layer table, kept for the table as
    Soundings Style… keeps it: logarithmic classes, four per decade, from the data's range
    rounded outward to whole decades, in the colours of the section's default resistivity
    ramp."""
    from ..core.colors import ColorScale
    from ..section.borehole_style import save_renderer
    from ..section.ramps import ramp_for_cmap
    from ..store.soundings_table import FIELDS
    name = FIELDS["value_field"]
    index = layer.fields().indexOf(name)
    if index < 0:
        return
    lo, hi = _number(layer.minimumValue(index)), _number(layer.maximumValue(index))
    if lo is None or hi is None or lo <= 0:
        return
    first, last = math.floor(math.log10(lo)), math.ceil(math.log10(hi))
    last = max(last, first + 1)
    breaks = 10.0 ** (np.arange(4 * first, 4 * last + 1) / 4.0)
    ramp = ramp_for_cmap(ColorScale().cmap)
    n = len(breaks) - 1
    ranges = []
    for i, (a, b) in enumerate(zip(breaks[:-1], breaks[1:])):
        symbol = QgsFillSymbol.createSimple({})
        symbol.setColor(ramp.color(i / (n - 1) if n > 1 else 0.0))
        ranges.append(QgsRendererRange(float(a), float(b), symbol,
                                       f"{fmt_digits(a, 2)} – {fmt_digits(b, 2)} {UNIT}"))
    renderer = QgsGraduatedSymbolRenderer(name, ranges)
    renderer.setSourceColorRamp(ramp.clone())
    save_renderer(layer.project(), layer.id(), renderer)


# -- profiles ---------------------------------------------------------------------------------
def profiles_for_lines(soundings: list, xy, elevations, method: str, crs_authid: str
                       ) -> list[tuple]:
    """One (profile, station set) per distinct non-empty line with at least two soundings at
    different places, through them in file order; the station heights are the soundings'
    elevations (none where a sounding has none). Named "{Method} line {line}"."""
    from ..core.model import profile_from_positions
    from ..core.placement import Positions
    by_line: dict[str, list[int]] = {}
    for i, s in enumerate(soundings):
        line = (s.line or "").strip()
        if line:
            by_line.setdefault(line, []).append(i)
    label = sounding_core.method_label(method)
    out = []
    for line, rows in by_line.items():
        seen, keep = set(), []
        for i in rows:                              # one station per place (to 1 cm)
            place = (round(float(xy[i][0]), 2), round(float(xy[i][1]), 2))
            if place not in seen:
                seen.add(place)
                keep.append(i)
        if len(keep) < 2:
            continue
        z = [np.nan if elevations[i] is None else float(elevations[i]) for i in keep]
        xyz = np.column_stack([np.asarray([xy[i] for i in keep], dtype=float), z])
        positions = Positions(xyz, names=[soundings[i].name for i in keep])
        out.append(profile_from_positions(f"{label} line {line}", crs_authid, positions,
                                          method=method))
    return out


def _free_name(name: str, taken: set[str]) -> str:
    out, k = name, 2
    while out.casefold() in taken:
        out, k = f"{name} ({k})", k + 1
    taken.add(out.casefold())
    return out


# -- the message ------------------------------------------------------------------------------
def import_message(imported: int, lines: int, left_out: list, refused: list,
                   profiles: int = 0) -> str:
    """"212 soundings on 4 lines imported.", "30 soundings imported; 3 left out: 2 without
    a position, 1 (VES 7): a resistivity is zero or negative." and the files not read."""
    text = f"{fmt_count(imported)} sounding{'' if imported == 1 else 's'}"
    if lines:
        text += f" on {fmt_count(lines)} line{'' if lines == 1 else 's'}"
    text += " imported"
    if left_out:
        parts = []
        for reason, names in _by_reason(left_out).items():
            n = len(names)
            if reason in _OWN_REASONS:
                parts.append(f"{fmt_count(n)} {reason}")
            elif n <= _NAMED_UP_TO:
                parts.append(f"{n} ({', '.join(names)}): {reason}")
            else:
                parts.append(f"{fmt_count(n)}: {reason}")
        text += f"; {fmt_count(len(left_out))} left out: {', '.join(parts)}"
    text += "."
    if refused:
        n = len(refused)
        text += f" {n} file{'' if n == 1 else 's'} not read: {', '.join(refused)}."
    if profiles:
        text += f" {profiles} profile{'' if profiles == 1 else 's'} made."
    return text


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


def _write(store, kept, xy, heights, method, crs, tables):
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
                                   append_to=tables)
        except (ValueError, RuntimeError) as exc:
            if tables is not None and "coordinate reference system" in str(exc):
                raise ValueError("The soundings could not be added: the entry's soundings "
                                 "layer is in another coordinate system than its table in the "
                                 "Groundwork project.") from None
            if tables is not None and "not a soundings table" in str(exc):
                raise ValueError("The soundings could not be added: the entry's layers are no "
                                 "longer soundings tables of this Groundwork project.") from None
            raise ValueError(f"The soundings could not be saved: {exc}") from None


def run_import(plan: ImportPlan, store, project, settings: ContextSettings) -> ImportResult:
    """Import as ``plan`` says into ``store`` and ``project``; ``settings.soundings`` gets
    the new entry (or keeps the one added to). Raises ValueError with a plain message when
    nothing can be imported. Once the soundings are written, the entry is made whatever
    follows: a style or profile that fails is said in the message (a retry would write the
    soundings twice)."""
    got = read_all(plan.files, plan.reader, plan.reader_options)
    kept, xy, heights, left, source = _placed(plan, got.soundings, project, got.crs)
    left_out = list(got.skipped) + left
    if not kept:
        raise ValueError("No sounding has a position: nothing was imported.")
    if not plan.method.strip():
        raise ValueError("Choose the method of the soundings: TEM or VES.")
    if not source.isValid():
        raise ValueError("Choose the coordinate system of the positions: the files do not "
                         "name one.")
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
    point_table, layer_table, ids = _write(store, kept, _moved(xy, source, target, project),
                                           heights, plan.method, target, tables)
    label = sounding_core.method_label(plan.method)
    problems = []
    if entry is None:
        try:
            points = _add_layer(project, f"{store.path}|layername={point_table}",
                                f"{label} soundings")
            table = _add_layer(project, f"{store.path}|layername={layer_table}",
                               f"{label} sounding layers")
        except RuntimeError as exc:
            raise ValueError(f"The soundings were saved in the Groundwork project (tables "
                             f"{point_table} and {layer_table}), but {exc}: add them to the "
                             "project and set up an entry for them; do not import the files "
                             "again.") from None
        entry = _new_setting(points, table, plan.method, settings.buffer)
        settings.soundings.append(entry)
        index = len(settings.soundings) - 1
        try:
            default_sounding_style(table)
        except Exception as exc:                    # noqa: BLE001 - the entry is kept
            problems.append(f"No style was made for the layers ({exc}).")
    else:
        index = plan.append_to
        for layer_id in (entry.layer_id, entry.log_layer_id):
            _refresh(project.mapLayer(layer_id))
    made = []
    if plan.profiles_per_line:
        try:
            made = _make_profiles(store, project, kept, _moved(xy, source, store_crs, project),
                                  heights, plan.method)
        except (ValueError, OSError, RuntimeError) as exc:
            problems.append(f"No profile was made for the lines: {exc}")
    lines = len({(s.line or "").strip() for s in kept} - {""})
    message = import_message(len(ids), lines, left_out, [n for n, _m in got.refused],
                             len(made))
    if problems:
        message += " " + " ".join(problems)
    return ImportResult(entry, index, len(ids), left_out, made, message)


def _make_profiles(store, project, soundings, xy, heights, method) -> list[str]:
    from .project_actions import refresh_layers
    taken = {p.name.casefold() for p in store.profiles()}
    names = []
    for profile, sset in profiles_for_lines(soundings, xy, heights, method, store.crs_authid):
        name = _free_name(profile.name, taken)
        store.save_import(replace(profile, name=name), replace(sset, name=name), None)
        names.append(name)
    if names:
        refresh_layers(store, project)
    return names
