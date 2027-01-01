"""Gather third-party context for one profile from the layers chosen in 'Context Layers…'.

Runs on the main thread only (it reads QGIS layers) and hands back a plain-data
``ContextItems``. Every layer is gathered in its own try/except: a missing or invalid
layer, or a renamed field, logs one warning (once per gatherer and problem) and that layer
is skipped. Layers are never modified; no spatial index is created on user data."""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import astuple, dataclass, fields
from pathlib import Path
from typing import Callable

import numpy as np
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsExpression, QgsFeature, QgsFeatureRequest, QgsGeometry, QgsMapLayer,
                       QgsMessageLog, QgsProject, QgsRectangle, QgsTask, QgsVariantUtils)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QTimer

from ..core.lithology import label_colour
from ..core.context import (BandSegment, ContextItems, Crossing, Curve, LogInterval,
                            ProjectedPoint, collar_height, line_crossings, polygon_intervals,
                            project_points)
from ..core.context_settings import SoundingSetting, curve_key, sounding_curve_key
from ..core.soundings import Sounding, draw_bottom, problem, step_curve
from ..core.model import Profile
from ..ids import NAME
from ..ui.context_dialog import read_settings
from .crossing_lines import active_line_settings, line_colour
from .dem_sampling import sample_point, sample_points, sample_profile

LOG_TAG = NAME
DEBOUNCE_MS = 300
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_VOLTAGE_FIELD = ("volt", "spannung")
_GEOMETRY = {"line": Qgis.GeometryType.Line, "point": Qgis.GeometryType.Point,
             "polygon": Qgis.GeometryType.Polygon}
_SIGNALS = ("featureAdded", "featureDeleted", "geometryChanged", "attributeValueChanged",
            "dataChanged")
_STYLE_SIGNALS = ["rendererChanged", "styleChanged"]
_ALL_SIGNALS = _SIGNALS + ("selectionChanged",) + tuple(_STYLE_SIGNALS)
#: a sounding layer's soundings are gathered again on these (fields, filter and the end of
#: an editing session as well)
_SOUNDING_SIGNALS = _SIGNALS + ("updatedFields", "subsetStringChanged", "afterCommitChanges",
                                "afterRollBack")
#: more ids than this near a line: the whole layer table is read (a long IN list is
#: evaluated row by row)
MAX_FILTER_IDS = 300


def voltage_label(value: str, field: str) -> str:
    """Only a field whose name holds "volt" or "spannung" is read as a voltage: its first
    number becomes kV ('380000;110000' -> '380 kV'; >= 1000 means volts). Any other field,
    or a value without a number, is returned unchanged."""
    if not any(w in field.lower() for w in _VOLTAGE_FIELD):
        return value
    match = _NUMBER.search(value)
    if match is None:
        return value
    number = float(match.group().replace(",", "."))
    return f"{number / 1000 if number >= 1000 else number:g} kV"


def _text(value) -> str:
    return "" if QgsVariantUtils.isNull(value) else str(value).strip()


_DECIMAL_COMMA = re.compile(r"\s*-?\d+,\d+\s*")


def _number(value) -> float | None:
    """A finite number; text with a decimal comma ("0,4" from a German CSV) is read too."""
    if isinstance(value, str) and _DECIMAL_COMMA.fullmatch(value):
        value = value.replace(",", ".")
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if np.isfinite(out) else None


def _depth(value) -> float | None:
    """A usable stick depth: a positive finite number, else ``None`` (NULL, text, <= 0)."""
    out = None if QgsVariantUtils.isNull(value) else _number(value)
    return out if out is not None and out > 0 else None


def _value(value) -> float:
    """A curve sample: a finite number, else nan (NULL, text)."""
    out = None if QgsVariantUtils.isNull(value) else _number(value)
    return np.nan if out is None else out


REMOTE_PROVIDERS = ("WFS", "OAPIF", "arcgisfeatureserver")


def is_remote(layer) -> bool:
    """A layer served over the web (its features are fetched, often slowly)."""
    return layer.providerType() in REMOTE_PROVIDERS


@dataclass
class BandJob:
    """What fetching one strip needs, prepared on the main thread: a thread-safe feature
    source, never the layer itself."""
    source: object                  # QgsVectorLayerFeatureSource
    rect: object                    # QgsRectangle in the layer's CRS
    fields: object                  # QgsFields
    attributes: list
    transform: object | None        # QgsCoordinateTransform to the store CRS, or None
    renderer: object | None         # a clone of a styled renderer, else None
    context: object | None          # QgsRenderContext for it
    label_field: str
    layer_name: str
    title: str
    strip: int
    xy: np.ndarray


def run_band(job: BandJob) -> list[BandSegment]:
    """The strip's units along the profile (any thread)."""
    from qgis.core import QgsFeatureRequest, QgsGeometry
    request = QgsFeatureRequest().setFilterRect(job.rect)
    request.setSubsetOfAttributes(job.attributes, job.fields)
    polygons, labels, colours = [], [], {}
    if job.renderer is not None:
        job.renderer.startRender(job.context, job.fields)
    try:
        for feature in job.source.getFeatures(request):
            geom = QgsGeometry(feature.geometry())
            if geom.isNull():
                continue
            if job.transform is not None:
                geom.transform(job.transform)
            label = (_text(feature[job.label_field]) if job.label_field else "") \
                or job.layer_name
            if job.renderer is not None and label not in colours:   # first feature decides
                job.context.expressionContext().setFeature(feature)
                symbols = job.renderer.symbolsForFeature(feature, job.context)
                if symbols:
                    c = symbols[0].color()
                    colours[label] = (c.red(), c.green(), c.blue())
            for poly in (geom.asMultiPolygon() if geom.isMultipart() else [geom.asPolygon()]):
                rings = [np.array([[q.x(), q.y()] for q in ring]) for ring in poly
                         if len(ring) >= 3]
                if rings:
                    polygons.append((rings[0], rings[1:]))
                    labels.append(label)
    finally:
        if job.renderer is not None:
            job.renderer.stopRender(job.context)
    if not polygons:
        return []
    segments = polygon_intervals(job.xy, polygons, labels)
    for seg in segments:
        seg.rgb = colours.get(seg.label) or label_colour(seg.label)
        seg.strip, seg.title = job.strip, job.title
    return segments


def _load_strip(path: Path) -> list[BandSegment] | None:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        return [BandSegment(float(a), float(b), str(label),
                            None if rgb is None else tuple(int(c) for c in rgb), int(strip),
                            str(title)) for a, b, label, rgb, strip, title in rows]
    except (OSError, ValueError, TypeError):
        return None


def _save_strip(path: Path, segments: list[BandSegment]) -> None:
    rows = [[s.s0, s.s1, s.label, None if s.rgb is None else list(s.rgb), s.strip, s.title]
            for s in segments]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        from ..core.read_cache import _temporary
        tmp = _temporary(path)
        tmp.write_text(json.dumps(rows), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _id_text(value) -> str:
    """A borehole id as text: stripped, and a whole number without ".0" (7, 7.0 and " 7 "
    are the same borehole; Excel imports often store ids as Real)."""
    if QgsVariantUtils.isNull(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _id_literal(bid: str, numeric: bool) -> str:
    """``bid`` as an expression literal: a number with every digit kept when ``numeric``
    and it reads as one, else quoted text."""
    if numeric:
        try:
            value = float(bid)
        except ValueError:
            value = math.nan
        if math.isfinite(value):
            return str(int(value)) if value.is_integer() else repr(value)
    return QgsExpression.quotedString(bid)


def _ids_filter(field: str, ids, remote: bool = False, numeric: bool = False) -> str:
    """Rows whose id may be one of ``ids``; the caller re-checks every row with
    ``_id_text``. Local tables: compared as stripped text, whatever the field's type. Remote
    (WFS/OAPIF) tables: a plain equality (or IN) the server can run (trim/to_string would
    make QGIS download the whole table)."""
    column = QgsExpression.quotedColumnRef(field)
    if remote:
        lhs, literals = column, [_id_literal(i, numeric) for i in ids]
    else:
        lhs, literals = f"trim(to_string({column}))", [QgsExpression.quotedString(i)
                                                       for i in ids]
    if len(literals) == 1:
        return f"{lhs} = {literals[0]}"
    return f"{lhs} IN ({', '.join(literals)})"


def _id_filter(field: str, bid: str, remote: bool = False, numeric: bool = False) -> str:
    """``_ids_filter`` for one id."""
    return _ids_filter(field, [bid], remote, numeric)


def _ids_request_filter(layer, field: str, ids) -> str:
    idx = layer.fields().indexOf(field)
    numeric = idx >= 0 and layer.fields().at(idx).isNumeric()
    return _ids_filter(field, sorted(ids), layer.providerType() in REMOTE_PROVIDERS, numeric)


def _id_request_filter(layer, field: str, bid: str) -> str:
    return _ids_request_filter(layer, field, [bid])


class _Skip(Exception):
    """A layer cannot be used; the message is logged once and the layer skipped."""


class ContextGatherer:
    def __init__(self, project, crs_authid: str, on_change: Callable[[], None],
                 exclude: Callable[[], set[str]] = lambda: set(),
                 cache_dir: Path | None = None):
        """``cache_dir``: where strips from web layers are remembered (None: never)."""
        self._project = project
        self._cache_dir = None if cache_dir is None else Path(cache_dir)
        #: fetch a strip from a web layer that is not remembered yet in a QGIS task (the
        #: section is drawn without it meanwhile) instead of waiting for it
        self.background = False
        self._fetching: dict[Path, object] = {}         # cache file -> its running task
        self._fetched_strips: dict[Path, list] = {}     # also when it could not be written
        self._failed_strips: set[Path] = set()          # until Refresh Web Layers
        self._closed = False
        self._exclude = exclude
        self._crs_authid = crs_authid
        self._on_change = on_change
        #: told instead of ``on_change`` when only strips from web layers arrived (None:
        #: ``on_change``); a change of the layers meanwhile tells ``on_change``
        self.on_strips: Callable[[], None] | None = None
        self._strips_only = False
        self._logged: set[tuple[str, str]] = set()
        #: ids of the layers the last gather skipped (warned in the message log)
        self.skipped: set[str] = set()
        self._recording = False             # True while items_for gathers
        self._watched: dict[str, QgsMapLayer] = {}
        self._drop_slots: dict[str, Callable[[], None]] = {}
        self._watch_key: tuple = ()
        #: sounding entries already gathered: key -> points; a layer's change drops its own
        self._soundings_kept: dict[tuple, list[ProjectedPoint]] = {}
        #: a sounding layer table read whole, once: its id -> (the layer, the fields read,
        #: id -> [(top, resistivity)]); dropped with the table's soundings on any change
        self._table_rows: dict[str, tuple] = {}
        self._bump_slots: dict[str, Callable[[], None]] = {}
        self._last_settings = None
        self._last_active: frozenset[str] | None = None
        self._root = project.layerTreeRoot()
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self._fire)
        project.layersRemoved.connect(self._removed)
        project.layersAdded.connect(self._active_set_maybe_changed)
        self._root.visibilityChanged.connect(self._active_set_maybe_changed)
        self._root.addedChildren.connect(self._active_set_maybe_changed)   # tree node may follow layersAdded

    # -- public ---------------------------------------------------------------------------
    def items_for(self, profile: Profile) -> ContextItems:
        """The profile's gathered context; ``skipped`` then names the layers this gather
        skipped (the light paths ``borehole_keys``/``sounding_keys`` never add to it)."""
        self._recording = True
        try:
            return self._items_for(profile)
        finally:
            self._recording = False

    def _items_for(self, profile: Profile) -> ContextItems:
        settings = read_settings(self._project)
        active = active_line_settings(self._project, settings, self._exclude())
        self._last_settings = settings
        self._last_active = frozenset(layer.id() for layer, _s in active)
        self.skipped = set()
        self._watch(settings, active)
        chain = profile.chainage
        xy = chain.xy
        pad = settings.buffer
        box = QgsRectangle(xy[:, 0].min() - pad, xy[:, 1].min() - pad,
                           xy[:, 0].max() + pad, xy[:, 1].max() + pad)
        items = ContextItems(dem_tolerance=settings.dem_tolerance)
        dem_layer = self._try(settings.dem_layer_id, "DEM", lambda: self._raster(settings.dem_layer_id))
        if dem_layer is not None:
            items.dem = self._try(settings.dem_layer_id, "DEM",
                                  lambda: sample_profile(dem_layer, chain, self._crs_authid,
                                                         self._project))
            if items.dem is None:
                self._warn(settings.dem_layer_id, "DEM has no data along the profile")
        for _layer, s in active:
            items.crossings += self._try(s.layer_id, "line layer", lambda: self._lines(
                s, xy, box)) or []
        for s in settings.point_layers:
            items.points += self._try(s.layer_id, "point layer", lambda: self._points(
                s, xy, box, settings.buffer)) or []
        from .borehole_style import curve_styles
        items.borehole_views = borehole_views(settings)
        items.curve_styles = curve_styles(self._project, settings)
        for index, b in enumerate(settings.boreholes):
            items.points += self._try(b.layer_id, "borehole layer", lambda: self._boreholes(
                b, xy, box, settings.buffer, dem_layer, index, settings.dem_tolerance)) or []
        items.sounding_views = dict(enumerate(settings.soundings))
        items.sounding_styles = {i: self._sounding_style(sd)
                                 for i, sd in enumerate(settings.soundings)}
        for index, sd in enumerate(settings.soundings):
            items.points += self._try(sd.layer_id, "sounding layer", lambda: self._soundings(
                sd, xy, index, dem_layer, settings.dem_tolerance)) or []
        for strip, b in enumerate(settings.shown_bands()):
            items.band += self._try(b.layer_id, "strip layer", lambda: self._band(
                b, xy, box, strip)) or []
        items.crossings.sort(key=lambda c: c.s)
        items.points.sort(key=lambda p: p.s)
        return items

    def borehole_keys(self, profiles: list[Profile]) -> dict[str, list]:
        """Per profile id: ``borehole_key`` of each borehole within the search distance of
        its line (None for one without an id), read from the borehole layers alone (no logs,
        DEM, strips or crossing lines), one request per layer for all ``profiles``. Show in
        3D… asks this for every profile; a live layer once per profile took seconds each."""
        out: dict[str, list] = {p.id: [] for p in profiles}
        if not profiles:
            return out
        settings = read_settings(self._project)
        pad = settings.buffer
        xy_all = np.vstack([p.chainage.xy for p in profiles])
        box = QgsRectangle(xy_all[:, 0].min() - pad, xy_all[:, 1].min() - pad,
                           xy_all[:, 0].max() + pad, xy_all[:, 1].max() + pad)
        for b in settings.boreholes:
            def found_near(b=b):
                layer = self._vector(b.layer_id, "point", (b.id_field,))
                return self._point_features(layer, box, (b.id_field,))
            found = self._try(b.layer_id, "borehole layer", found_near) or []
            for p in profiles:
                out[p.id] += [(b.layer_id, _id_text(f[b.id_field]))
                              if _id_text(f[b.id_field]) else None
                              for (f, _xy), _so in _project(p.chainage.xy, found, pad)]
        return out

    def height_layer_ids(self) -> list[str]:
        """The ids of the layers a profile may take its heights from: the elevation model,
        and the soundings with an elevation field with their layer tables."""
        settings = read_settings(self._project)
        ids = [settings.dem_layer_id]
        for sd in settings.soundings:
            if sd.elevation_field:
                ids += [sd.layer_id, sd.log_layer_id]
        return [i for i in ids if i]

    def sounding_keys(self, profiles: list[Profile], elevated: bool = False
                      ) -> dict[str, list]:
        """Per profile id: ``borehole_key`` of each sounding within its entry's search
        distance of the line (None for one without an id), read from the point layers alone
        (no layer tables, DEM, strips or crossing lines), one request per entry for all
        ``profiles``: the light path ``borehole_keys`` is for boreholes. ``elevated``: only
        the soundings with an elevation of their own (the entry's elevation field), those a
        profile without other heights takes its ground line from."""
        out: dict[str, list] = {p.id: [] for p in profiles}
        if not profiles:
            return out
        xy_all = np.vstack([p.chainage.xy for p in profiles])
        for sd in read_settings(self._project).soundings:
            if elevated and (not sd.elevation_field or not sd.log_layer_id
                             or self._project.mapLayer(sd.log_layer_id) is None):
                continue                        # no layers: these soundings give no ground
            wanted = (sd.id_field, sd.elevation_field) if elevated else (sd.id_field,)

            def found_near(sd=sd, wanted=wanted):
                layer = self._vector(sd.layer_id, "point", wanted)
                pad = sd.distance
                box = QgsRectangle(xy_all[:, 0].min() - pad, xy_all[:, 1].min() - pad,
                                   xy_all[:, 0].max() + pad, xy_all[:, 1].max() + pad)
                found = self._point_features(layer, box, wanted)
                if elevated:
                    found = [(f, xy) for f, xy in found
                             if _height(f[sd.elevation_field]) is not None]
                return found
            found = self._try(sd.layer_id, "sounding layer", found_near) or []
            for p in profiles:
                out[p.id] += [(sd.layer_id, _id_text(f[sd.id_field]))
                              if sd.id_field and _id_text(f[sd.id_field]) else None
                              for (f, _xy), _so in _project(p.chainage.xy, found, sd.distance)]
        return out

    def shown_sounding_ids(self, profiles: list[Profile], layer_id: str) -> dict[str, list]:
        """Per profile id: the ids of the soundings of point layer ``layer_id`` its section
        shows (before those hidden in it are left out), once per entry of that layer: those
        ``items_for`` gathers - within the entry's search distance of the line, with an id
        and usable layers in the layer table - without gathering anything else (no DEM,
        strips, boreholes or crossing lines); the point layer is asked once for all
        ``profiles``. Fill on all asks this of every profile: gathering each profile's whole
        context took half a minute on 2 000 profiles."""
        out: dict[str, list] = {p.id: [] for p in profiles}
        if not profiles:
            return out
        for sd in read_settings(self._project).soundings:
            if sd.layer_id != layer_id:
                continue
            got = self._try(sd.layer_id, "sounding layer",
                            lambda sd=sd: self._shown_ids(sd, profiles)) or {}
            for pid, ids in got.items():
                out[pid] += ids
        return out

    def _shown_ids(self, setting: SoundingSetting, profiles: list[Profile]) -> dict:
        """``shown_sounding_ids`` for one entry, found as ``_soundings`` finds them."""
        if not setting.id_field:
            raise _Skip("no id field is chosen")
        names = (setting.id_field, setting.name_field, setting.elevation_field,
                 setting.doi_field, setting.residual_field)
        layer = self._vector(setting.layer_id, "point", names)
        if not (setting.log_layer_id and setting.log_id_field and setting.top_field
                and setting.value_field):
            raise _Skip(f"no layer table is chosen for '{layer.name()}'")
        try:
            table = self._vector(setting.log_layer_id, None, (
                setting.log_id_field, setting.top_field, setting.value_field))
        except _Skip as exc:
            raise _Skip(f"the layer table of '{layer.name()}': {exc}") from None
        distance = setting.distance
        found: dict[str, list] = {}
        if self._to_store(layer) is None and math.isfinite(distance):
            # one request on the box around every line; each line takes those in its box
            xy_all = np.vstack([p.chainage.xy for p in profiles])
            values, where = self._sounding_places(layer, xy_all, distance, names)
            pts = np.array(where, dtype=float).reshape(-1, 2)
            ids = [_id_text(v[0]) for v in values]
            grow = distance + 1.0
            for p in profiles:
                xy = p.chainage.xy
                rows = np.flatnonzero(
                    (pts[:, 0] >= xy[:, 0].min() - grow) & (pts[:, 0] <= xy[:, 0].max() + grow)
                    & (pts[:, 1] >= xy[:, 1].min() - grow) & (pts[:, 1] <= xy[:, 1].max() + grow))
                near = project_points(xy, pts[rows], distance) if len(rows) else []
                found[p.id] = [ids[rows[i]] for i, _s, _o in near]
        else:                                   # another CRS: each line's own request
            for p in profiles:
                found[p.id] = [f[0] for f in self._sounding_points(
                    layer, p.chainage.xy, distance, names)]
        count = layer.featureCount()
        usable: dict[str, bool] = {}
        for p in profiles:                      # the layer rows asked as the gather asks
            ids = {sid for sid in found[p.id] if sid and sid not in usable}
            if not ids:
                continue
            many = len(found[p.id])
            whole = many > MAX_FILTER_IDS or (count > 0 and many > count / 2)
            rows = self._sounding_rows(table, setting, ids, whole)
            for sid in ids:
                usable[sid] = usable_layers(sid, rows.get(sid)) is None
        return {pid: [sid for sid in sids if sid and usable.get(sid)]
                for pid, sids in found.items()}

    def close(self) -> None:
        self._closed = True
        self._timer.stop()
        self._soundings_kept.clear()
        self._table_rows.clear()
        for task in list(self._fetching.values()):
            try:
                task.cancel()
            except RuntimeError:
                pass
        self._fetching.clear()
        self._unwatch()
        try:
            self._project.layersRemoved.disconnect(self._removed)
        except (TypeError, RuntimeError):
            pass
        try:
            signals = (self._project.layersAdded, self._root.visibilityChanged,
                       self._root.addedChildren)
        except RuntimeError:                              # the project is already deleted
            return
        for signal in signals:
            try:
                signal.disconnect(self._active_set_maybe_changed)
            except (TypeError, RuntimeError):
                pass

    # -- change watching ------------------------------------------------------------------
    def _watch(self, settings, active=()) -> None:
        line_ids = [layer.id() for layer, _s in active]
        selected = {layer.id() for layer, s in active if s.selected_only}
        wanted = {}
        for layer_id in _layer_ids(settings, line_ids):
            layer = self._project.mapLayer(layer_id)
            if layer is not None:
                wanted[layer_id] = layer
        sounding_ids = {i for sd in settings.soundings for i in (sd.layer_id, sd.log_layer_id)
                        if i}
        sounding_tables = {sd.log_layer_id for sd in settings.soundings if sd.log_layer_id}
        key = (frozenset(line_ids), frozenset(selected), frozenset(sounding_ids))
        if (key == self._watch_key and set(wanted) == set(self._watched)
                and all(wanted[k] is self._watched[k] for k in wanted)):
            return
        self._unwatch()
        for layer in wanted.values():
            slot = self._drop_slot(layer)
            layer.willBeDeleted.connect(slot)
            self._drop_slots[layer.id()] = slot
            names = list(_SIGNALS)
            band_ids = {b.layer_id for b in settings.shown_bands()}
            if layer.id() in line_ids or layer.id() in band_ids \
                    or layer.id() in sounding_tables:           # colours come from styles
                names += _STYLE_SIGNALS
            if layer.id() in selected:
                names.append("selectionChanged")
            for name in names:
                signal = getattr(layer, name, None)
                if signal is not None:
                    signal.connect(self._kick)
            if layer.id() in sounding_ids:              # its soundings are gathered again
                bump = self._bump_slot(layer.id())
                for name in _SOUNDING_SIGNALS:
                    getattr(layer, name).connect(bump)
                self._bump_slots[layer.id()] = bump
        for k in [k for k in self._soundings_kept     # changes there were not followed
                  if k[0] not in self._bump_slots or k[1] not in self._bump_slots]:
            del self._soundings_kept[k]
        for k in [k for k in self._table_rows if k not in self._bump_slots]:
            del self._table_rows[k]
        self._watched = wanted
        self._watch_key = key

    def _unwatch(self) -> None:
        watched, self._watched = self._watched, {}
        slots, self._drop_slots = self._drop_slots, {}
        bumps, self._bump_slots = self._bump_slots, {}
        for layer in watched.values():
            if sip.isdeleted(layer):
                continue
            bump = bumps.get(layer.id())
            for name, slot in [(n, self._kick) for n in _ALL_SIGNALS] + [
                    ("willBeDeleted", slots.get(layer.id()))] + [
                    (n, bump) for n in (_SOUNDING_SIGNALS if bump is not None else ())]:
                try:
                    getattr(layer, name).disconnect(slot)
                except (TypeError, RuntimeError, AttributeError):   # never connected
                    pass

    def _drop_slot(self, layer):
        layer_id = layer.id()

        def drop():
            """The layer is going away: forget it (its signals die with it) and refresh."""
            self._watched.pop(layer_id, None)
            self._drop_slots.pop(layer_id, None)
            self._bump_slots.pop(layer_id, None)
            self._forget_soundings(layer_id)
            self._kick()
        return drop

    def _bump_slot(self, layer_id: str):
        def bump(*_args):
            """A sounding layer changed: its soundings are gathered again, and redrawn."""
            self._forget_soundings(layer_id)
            self._kick()
        return bump

    def _forget_soundings(self, layer_id: str) -> None:
        for key in [k for k in self._soundings_kept if layer_id in k[:2]]:
            del self._soundings_kept[key]
        self._table_rows.pop(layer_id, None)

    def _active_set_maybe_changed(self, *_args) -> None:
        """A layer was added or a visibility toggled: redraw only if that changes which
        line layers are active."""
        if self._last_settings is None:
            return
        try:
            active = active_line_settings(self._project, self._last_settings, self._exclude())
            ids = frozenset(layer.id() for layer, _s in active)
            if ids != self._last_active:
                self._last_active = ids
                self._kick()
        except Exception as exc:                        # a Qt slot must never raise
            self._warn("active_set", f"live check failed: {type(exc).__name__}: {exc}")

    def _removed(self, layer_ids) -> None:
        if any(i in self._watched for i in layer_ids):
            self._kick()

    def _kick(self, *_args) -> None:
        self._strips_only = False
        self._timer.start()

    def _kick_strips(self) -> None:
        if not self._timer.isActive():
            self._strips_only = True
        self._timer.start()

    def _fire(self) -> None:
        strips_only, self._strips_only = self._strips_only, False
        try:
            if strips_only and self.on_strips is not None:
                self.on_strips()
                return
            self._on_change()
        except Exception as exc:                        # a callback must not break the timer
            self._warn("on_change", f"refresh failed: {type(exc).__name__}: {exc}")

    # -- logging / layer access -----------------------------------------------------------
    def _warn(self, key: str, message: str, once: str | None = None) -> None:
        """Log ``message`` once per ``key`` and ``once`` (default: the message itself)."""
        mark = (key, message if once is None else once)
        if mark in self._logged:
            return
        self._logged.add(mark)
        QgsMessageLog.logMessage(f"Context: {message}", LOG_TAG, Qgis.MessageLevel.Warning)

    def _try(self, layer_id: str, what: str, fn):
        try:
            return fn()
        except _Skip as exc:
            self._warn(layer_id, f"{what} skipped: {exc}")
        except Exception as exc:
            self._warn(layer_id, f"{what} skipped: {type(exc).__name__}: {exc}")
        if self._recording:
            self.skipped.add(layer_id)
        return None

    def _vector(self, layer_id: str, geometry: str | None, fields: tuple = ()):
        layer = self._project.mapLayer(layer_id) if layer_id else None
        if layer is None:
            raise _Skip(f"layer {layer_id or '(none)'} is not in the project")
        if not layer.isValid() or not hasattr(layer, "getFeatures"):
            raise _Skip(f"layer '{layer.name()}' is not a valid vector layer")
        if geometry is not None and layer.geometryType() != _GEOMETRY[geometry]:
            raise _Skip(f"layer '{layer.name()}' is not a {geometry} layer")
        names = layer.fields().names()
        for name in fields:
            if name and name not in names:
                raise _Skip(f"layer '{layer.name()}' has no field '{name}'")
        return layer

    def _raster(self, layer_id: str):
        if not layer_id:
            return None
        layer = self._project.mapLayer(layer_id)
        if layer is None or not layer.isValid() or not hasattr(layer, "rasterUnitsPerPixelX"):
            raise _Skip(f"layer {layer_id} is not a valid raster layer")
        return layer

    def _features(self, layer, box: QgsRectangle, fields: tuple, fids: set[int] | None = None):
        """Features whose bbox meets ``box`` (store CRS) with only ``fields`` read, and
        whose id is in ``fids`` when that is given; yields (feature, geometry in the
        store CRS)."""
        ct = self._to_store(layer)
        rect = box if ct is None else ct.transformBoundingBox(
            box, Qgis.TransformDirection.Reverse)
        request = QgsFeatureRequest().setFilterRect(rect)
        request.setSubsetOfAttributes([f for f in fields if f], layer.fields())
        for feature in layer.getFeatures(request):
            if fids is not None and feature.id() not in fids:
                continue
            geom = QgsGeometry(feature.geometry())
            if geom.isNull():
                continue
            if ct is not None:
                geom.transform(ct)
            yield feature, geom

    def _to_store(self, layer):
        store = QgsCoordinateReferenceSystem(self._crs_authid)
        if layer.crs() == store:
            return None
        return QgsCoordinateTransform(layer.crs(), store, self._project)

    # -- one method per kind of layer -----------------------------------------------------
    def _lines(self, setting, xy, box) -> list[Crossing]:
        layer = self._vector(setting.layer_id, "line", (setting.label_field,))
        fids = None
        if setting.selected_only:
            fids = set(layer.selectedFeatureIds())
            if not fids:
                return []
        rgb = line_colour(setting, layer)
        out = []
        for feature, geom in self._features(layer, box, (setting.label_field,), fids):
            label = _text(feature[setting.label_field]) if setting.label_field else ""
            if label:
                label = voltage_label(label, setting.label_field)
            parts = geom.asMultiPolyline() if geom.isMultipart() else [geom.asPolyline()]
            for part in parts:
                if len(part) >= 2:
                    pts = np.array([[p.x(), p.y()] for p in part])
                    out += line_crossings(xy, pts, label or layer.name(), "line", rgb,
                                          layer.name())
        return out

    def _points(self, setting, xy, box, buffer) -> list[ProjectedPoint]:
        names = (setting.label_field, setting.depth_field)
        layer = self._vector(setting.layer_id, "point", names)
        found = self._point_features(layer, box, names)
        return [ProjectedPoint(s, off, _text(f[setting.label_field]) if setting.label_field
                               and _text(f[setting.label_field]) else layer.name(), "point",
                               depth=_depth(f[setting.depth_field]) if setting.depth_field
                               else None)
                for (f, _p), (s, off) in _project(xy, found, buffer)]

    def _point_features(self, layer, box, fields):
        out = []
        for feature, geom in self._features(layer, box, fields):
            try:
                p = geom.asMultiPoint()[0] if geom.isMultipart() else geom.asPoint()
            except (IndexError, TypeError, ValueError):   # empty geometry: skip the feature
                continue
            out.append((feature, (p.x(), p.y())))
        return out

    def _boreholes(self, b, xy, box, buffer, dem_layer, entry: int = -1,
                   tolerance: float = 1.0) -> list[ProjectedPoint]:
        wanted = tuple(f for f in (b.id_field, b.elevation_field, b.total_depth_field) if f)
        layer = self._vector(b.layer_id, "point", wanted)
        found = self._point_features(layer, box, wanted)
        with self._styler(b) as styler:
            return self._borehole_points(b, xy, found, buffer, dem_layer, entry, tolerance,
                                         layer, styler)

    def _styler(self, b):
        """The entry's interval style, prepared once for all its boreholes in this gather."""
        import contextlib

        from . import borehole_style
        if not b.log_layer_id:
            return contextlib.nullcontext(None)
        try:
            log_layer = self._vector(b.log_layer_id, None, ())
        except Exception:                           # reported by _log for each borehole
            return contextlib.nullcontext(None)
        return borehole_style.interval_styler(self._project, b.log_layer_id, log_layer.fields())

    def _borehole_points(self, b, xy, found, buffer, dem_layer, entry, tolerance, layer,
                         styler) -> list[ProjectedPoint]:
        out = []
        for (feature, (x, y)), (s, off) in _project(xy, found, buffer):
            bid = _id_text(feature[b.id_field])
            field_z = _number(feature[b.elevation_field]) if b.elevation_field else None
            dem_z = None
            if dem_layer is not None:
                try:
                    dem_z = sample_point(dem_layer, x, y, self._crs_authid, self._project)
                except Exception as exc:
                    self._warn(b.layer_id, f"DEM sample at borehole failed: "
                                           f"{type(exc).__name__}: {exc}")
            dem_z = dem_z if dem_z is not None and np.isfinite(dem_z) else None
            z_top, source = collar_height(field_z, dem_z, None)
            log = self._log(b, bid, styler) if bid else []
            curves = [c for t in b.curve_tables for c in self._curves(t, bid)] if bid else []
            total = _depth(feature[b.total_depth_field]) if b.total_depth_field else None
            flagged = (source == "field" and dem_z is not None
                       and abs(z_top - dem_z) > tolerance)
            out.append(ProjectedPoint(s, off, bid or layer.name(), "borehole", z_top, log,
                                      entry=entry, z_source=source, z_dem=dem_z,
                                      total_depth=total, curves=curves, flagged=flagged,
                                      bid=bid, layer_id=b.layer_id, x=float(x), y=float(y)))
        return out

    def _curves(self, t, bid: str) -> list[Curve]:
        """The curves of one curve table for borehole ``bid``, sorted by depth."""
        if not (t.layer_id and t.id_field and t.depth_field and t.curves):
            return []
        names = [c.field for c in t.curves]
        fields = (t.id_field, t.depth_field, *names)
        try:
            layer = self._vector(t.layer_id, None, fields)
            request = QgsFeatureRequest().setFilterExpression(
                _id_request_filter(layer, t.id_field, bid))
            request.setSubsetOfAttributes(list(fields), layer.fields())
            rows = []
            for f in layer.getFeatures(request):
                if _id_text(f[t.id_field]) != bid:
                    continue
                d = _number(f[t.depth_field])
                if d is not None:
                    rows.append((d, [_value(f[n]) for n in names]))
        except _Skip as exc:
            self._warn(t.layer_id, f"curve table skipped: {exc}")
            return []
        except Exception as exc:
            self._warn(t.layer_id, f"curve table skipped: {type(exc).__name__}: {exc}")
            return []
        if not rows:
            return []
        rows.sort(key=lambda r: r[0])
        depth = np.array([r[0] for r in rows], float)
        return [Curve(curve_key(t.layer_id, c.field), c.field, c.unit, depth,
                      np.array([r[1][i] for r in rows], float))
                for i, c in enumerate(t.curves)]

    def _log(self, b, bid: str, styler=None) -> list[LogInterval]:
        if not b.log_layer_id:
            return []
        from .borehole_style import default_symbol
        fields = (b.log_id_field, b.top_field, b.bottom_field, b.lithology_field)
        try:
            layer = self._vector(b.log_layer_id, None, fields)
            styled = styler.used if styler is not None else set()
            request = QgsFeatureRequest().setFilterExpression(
                _id_request_filter(layer, b.log_id_field, bid))
            request.setSubsetOfAttributes(sorted({f for f in fields if f} | styled),
                                          layer.fields())
            rows, features, swapped = [], [], 0
            for f in layer.getFeatures(request):
                if _id_text(f[b.log_id_field]) != bid:
                    continue
                top, bottom = _number(f[b.top_field]), _number(f[b.bottom_field])
                if top is not None and bottom is not None:
                    swapped += top > bottom
                    rows.append(LogInterval(min(top, bottom), max(top, bottom),
                                            _text(f[b.lithology_field])
                                            if b.lithology_field else ""))
                    features.append(QgsFeature(f))
            if swapped:
                self._warn(b.log_layer_id, f"{swapped} interval(s) of borehole {bid} have their "
                                           f"top below the bottom; used swapped")
            pairs = (styler.symbols(features, [r.text for r in rows]) if styler is not None
                     else [(default_symbol(r.text), f) for r, f in zip(rows, features)])
            for row, (symbol, feature) in zip(rows, pairs):
                row.symbol, row.feature = symbol, feature
        except _Skip as exc:
            self._warn(b.log_layer_id, f"log table skipped: {exc}")
            return []
        except Exception as exc:
            self._warn(b.log_layer_id, f"log table skipped: {type(exc).__name__}: {exc}")
            return []
        return sorted(rows, key=lambda r: (r.top, r.bottom))

    def _soundings(self, setting: SoundingSetting, xy, entry: int, dem_layer,
                   tolerance: float) -> list[ProjectedPoint]:
        """The entry's soundings within its own ``distance`` of the line, with their layers:
        one request on the point layer, one on the layer table for all the ids found, the
        DEM in one pass. Kept until either layer changes or the entry's data settings do."""
        key = (setting.layer_id, setting.log_layer_id, entry, _sounding_data(setting),
               np.asarray(xy, dtype=float).tobytes(), dem_layer.id() if dem_layer else "",
               tolerance)
        kept = self._soundings_kept.get(key)
        if kept is not None:
            return list(kept)
        if not setting.id_field:
            raise _Skip("no id field is chosen")
        names = (setting.id_field, setting.name_field, setting.elevation_field,
                 setting.doi_field, setting.residual_field)
        layer = self._vector(setting.layer_id, "point", names)
        if not (setting.log_layer_id and setting.log_id_field and setting.top_field
                and setting.value_field):
            raise _Skip(f"no layer table is chosen for '{layer.name()}'")
        try:
            table = self._vector(setting.log_layer_id, None, (
                setting.log_id_field, setting.top_field, setting.value_field))
        except _Skip as exc:
            raise _Skip(f"the layer table of '{layer.name()}': {exc}") from None
        found = self._sounding_points(layer, xy, setting.distance, names)
        count = layer.featureCount()
        whole = len(found) > MAX_FILTER_IDS or (count > 0 and len(found) > count / 2)
        rows = self._sounding_rows(table, setting, {f[0] for f in found if f[0]}, whole)
        out = self._sounding_columns(setting, entry, found, rows, dem_layer, tolerance,
                                     layer, table)
        if len(self._soundings_kept) >= 64:
            del self._soundings_kept[next(iter(self._soundings_kept))]
        self._soundings_kept[key] = out
        return list(out)

    def _sounding_style(self, setting: SoundingSetting):
        """The entry's layer table style as plain colours: the one saved for the table
        (Soundings Style), else the table layer's own QGIS renderer."""
        from .borehole_style import load_renderer
        from .sounding_draw import RendererColours, renderer_colours
        if not setting.log_layer_id:
            return RendererColours()
        try:
            renderer = load_renderer(self._project, setting.log_layer_id)
            if renderer is None:
                layer = self._project.mapLayer(setting.log_layer_id)
                renderer = layer.renderer() if hasattr(layer, "renderer") else None
            return renderer_colours(renderer, setting.value_field)
        except Exception as exc:                    # a broken style: the default colours
            self._warn(setting.log_layer_id, f"sounding style skipped: "
                                             f"{type(exc).__name__}: {exc}")
            return RendererColours()

    def _sounding_places(self, layer, xy, pad: float, names) -> tuple[list, list]:
        """(the ``names`` fields' values, (x, y) in the store's CRS) of the points in the box
        around ``xy`` grown by ``pad``, from one request."""
        box = QgsRectangle(xy[:, 0].min() - pad, xy[:, 1].min() - pad,
                           xy[:, 0].max() + pad, xy[:, 1].max() + pad)
        ct = self._to_store(layer)
        rect = box if ct is None else ct.transformBoundingBox(
            box, Qgis.TransformDirection.Reverse)
        index = [layer.fields().indexOf(n) if n else -1 for n in names]
        request = QgsFeatureRequest().setFilterRect(rect)
        request.setSubsetOfAttributes([i for i in index if i >= 0])
        values, where = [], []
        for feature in layer.getFeatures(request):
            geom = feature.geometry()
            if geom.isNull():
                continue
            try:
                p = geom.asMultiPoint()[0] if geom.isMultipart() else geom.asPoint()
            except (IndexError, TypeError, ValueError):   # empty geometry: skip the feature
                continue
            if ct is not None:
                p = ct.transform(p)
            attrs = feature.attributes()
            values.append([attrs[i] if i >= 0 else None for i in index])
            where.append((p.x(), p.y()))
        return values, where

    def _sounding_points(self, layer, xy, distance: float, names) -> list[tuple]:
        """(id, name, elevation, DOI, residual, x, y, s, offset) of the points within
        ``distance`` of the line, from one request on the box around it."""
        values, where = self._sounding_places(layer, xy, distance, names)
        if not where:
            return []
        out = []
        for i, s, off in project_points(xy, np.array(where), distance):
            sid, name, z, doi, residual = values[i]
            out.append((_id_text(sid), _text(name) if name is not None else "",
                        _height(z), _height(doi), _height(residual), *where[i], s, off))
        return out

    def _sounding_rows(self, table, setting, ids: set[str], whole: bool) -> dict:
        """id -> [(top, resistivity)] of the layer table's rows for ``ids``: one request,
        filtered on the ids unless ``whole`` (many ids, or most of the table, are wanted).
        A row without a usable top has the top nan (its sounding is then left out)."""
        out: dict[str, list] = {}
        if not ids:
            return out
        wanted = (setting.log_id_field, setting.top_field, setting.value_field)
        if table.id() in self._bump_slots and not is_remote(table):
            # a local table followed for changes: read whole once, looked up per profile
            kept = self._table_rows.get(table.id())
            if kept is None or kept[0] is not table or kept[1] != wanted:
                kept = (table, wanted, self._all_sounding_rows(table, wanted))
                self._table_rows[table.id()] = kept
            return {sid: list(kept[2][sid]) for sid in ids if sid in kept[2]}
        i_id, i_top, i_value = (table.fields().indexOf(f) for f in wanted)
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)
        request.setSubsetOfAttributes([i_id, i_top, i_value])
        if not whole:
            request.setFilterExpression(_ids_request_filter(table, setting.log_id_field, ids))
        for feature in table.getFeatures(request):
            attrs = feature.attributes()
            sid = attrs[i_id]
            sid = sid if type(sid) is str and sid in ids else _id_text(sid)
            if sid not in ids:
                continue
            top, value = _height(attrs[i_top]), _height(attrs[i_value])
            out.setdefault(sid, []).append((math.nan if top is None else top,
                                            math.nan if value is None else value))
        return out

    @staticmethod
    def _all_sounding_rows(table, wanted: tuple) -> dict:
        """id -> [(top, resistivity)] of every row of the layer table (``_sounding_rows``
        for all ids at once), in the table's order."""
        i_id, i_top, i_value = (table.fields().indexOf(f) for f in wanted)
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)
        request.setSubsetOfAttributes([i_id, i_top, i_value])
        out: dict[str, list] = {}
        for feature in table.getFeatures(request):
            attrs = feature.attributes()
            sid = attrs[i_id]
            sid = sid if type(sid) is str and sid == sid.strip() else _id_text(sid)
            if not sid:
                continue
            top, value = _height(attrs[i_top]), _height(attrs[i_value])
            out.setdefault(sid, []).append((math.nan if top is None else top,
                                            math.nan if value is None else value))
        return out

    def _sounding_columns(self, setting, entry, found, rows, dem_layer, tolerance, layer,
                          table) -> list[ProjectedPoint]:
        dem = np.full(len(found), np.nan)
        if dem_layer is not None and found:
            try:
                dem = sample_points(dem_layer, [(f[5], f[6]) for f in found],
                                    self._crs_authid, self._project)
            except Exception as exc:
                self._warn(setting.layer_id, f"DEM sample at soundings failed: "
                                             f"{type(exc).__name__}: {exc}")
        key = sounding_curve_key(setting)
        reasons: Counter = Counter()
        out = []
        for (sid, name, field_z, doi, residual, x, y, s, off), dem_z in zip(found, dem):
            if not sid:
                reasons["no id"] += 1
                continue
            why = usable_layers(sid, rows.get(sid))
            if why is not None:
                reasons[f"no layers in '{table.name()}'" if why == NO_LAYERS else why] += 1
                continue
            layers = rows[sid]                  # sorted by their tops
            tops = np.array([r[0] for r in layers], float)
            values = np.array([r[1] for r in layers], float)
            dem_z = float(dem_z) if np.isfinite(dem_z) else None
            z_top, source = collar_height(field_z, dem_z, None)
            bottom = draw_bottom(tops, doi, setting.draw_to, setting.draw_depth)
            depth, steps = step_curve(tops, values, bottom)
            flagged = source == "field" and dem_z is not None and abs(z_top - dem_z) > tolerance
            out.append(ProjectedPoint(
                s, off, name or sid, "sounding", z_top, entry=entry, z_source=source,
                z_dem=dem_z, total_depth=bottom, flagged=flagged,
                curves=[Curve(key, "Resistivity", "Ω·m", depth, steps)], bid=sid,
                layer_id=setting.layer_id, x=float(x), y=float(y), tops=tops, values=values,
                bottom=bottom, doi=doi, residual=residual, method=setting.method))
        if reasons:
            why = "; ".join(f"{text}: {n}" for text, n in sorted(reasons.items()))
            self._warn(setting.layer_id, f"sounding layer '{layer.name()}': "
                                         f"{sum(reasons.values())} of {len(found)} soundings "
                                         f"left out ({why})",
                       once=f"soundings left out: {sorted(reasons)}")
        return out

    def _band(self, setting, xy, box, strip: int = 0) -> list[BandSegment]:
        """Units along the profile. Colours come from the band layer's own style, so the band
        matches the map; a single-symbol style says nothing about units, so each label then
        gets its own colour. Only features near the profile are read (never the whole
        layer: a WFS would download it all). A strip from a web layer is remembered in the
        cache folder, and fetched in the background when ``background`` is set."""
        layer = self._vector(setting.layer_id, "polygon", (setting.label_field,))
        if self._cache_dir is None or not is_remote(layer):
            return run_band(self._band_job(layer, setting, xy, box, strip))
        path = self._strip_file(layer, setting, xy, box, strip)
        kept = self._fetched_strips.get(path)
        if kept is None:
            kept = _load_strip(path)
        if kept is not None:
            return kept
        if path in self._failed_strips:
            return []                           # asked again with Refresh Web Layers
        job = self._band_job(layer, setting, xy, box, strip)
        if self.background:
            self._fetch_later(path, job)
            return []
        segments = run_band(job)
        self._fetched_strips[path] = segments
        _save_strip(path, segments)
        return segments

    def _band_job(self, layer, setting, xy, box, strip: int) -> BandJob:
        from qgis.core import (QgsExpressionContextUtils, QgsRenderContext,
                               QgsVectorLayerFeatureSource)
        renderer = layer.renderer()
        styled = renderer is not None and renderer.type() != "singleSymbol"
        attributes = [setting.label_field] if setting.label_field else []
        context = None
        if styled:
            context = QgsRenderContext()
            context.expressionContext().appendScopes(
                QgsExpressionContextUtils.globalProjectLayerScopes(layer))
            renderer = renderer.clone()
            renderer.startRender(context, layer.fields())
            attributes += sorted(renderer.usedAttributes(context))
            renderer.stopRender(context)
        ct = self._to_store(layer)
        rect = box if ct is None else ct.transformBoundingBox(
            box, Qgis.TransformDirection.Reverse)
        return BandJob(QgsVectorLayerFeatureSource(layer), rect, layer.fields(),
                       [a for a in attributes if a], ct, renderer if styled else None, context,
                       setting.label_field, layer.name(), setting.title or layer.name(),
                       strip, np.asarray(xy, dtype=float))

    def _strip_file(self, layer, setting, xy, box, strip: int) -> Path:
        renderer = layer.renderer()
        key = (layer.source(), layer.subsetString(), setting.label_field, setting.title,
               renderer.dump() if renderer is not None else "", strip, self._crs_authid,
               np.asarray(xy, dtype=float).tobytes().hex(), box.toString(6))
        digest = hashlib.sha1(repr(key).encode("utf-8", "replace"), usedforsecurity=False).hexdigest()[:12]
        return self._cache_dir / f"strip-{digest}.json"

    def _fetch_later(self, path: Path, job: BandJob) -> None:
        """Fetch the strip in a QGIS task; when done it is remembered and the section
        redrawn."""
        from qgis.core import QgsApplication
        if path in self._fetching:
            return
        task = _StripTask(job)
        task.taskCompleted.connect(lambda: self._fetched(path, task))
        task.taskTerminated.connect(lambda: self._fetch_failed(path, task))
        self._fetching[path] = task
        QgsApplication.taskManager().addTask(task)

    def _fetched(self, path: Path, task) -> None:
        if self._closed or path in self._fetched_strips:
            self._fetching.pop(path, None)
            return
        self._fetching.pop(path, None)
        self._fetched_strips[path] = task.segments
        _save_strip(path, task.segments)
        self._kick_strips()

    def _fetch_failed(self, path: Path, task) -> None:
        self._fetching.pop(path, None)
        if self._closed:
            return
        self._failed_strips.add(path)           # a dead service is not asked on every change
        if task.error is not None:
            self._warn(str(path), f"strip layer '{task.job.layer_name}' could not be "
                                  f"fetched: {task.error}")

    def uses_web_layers(self) -> bool:
        """Whether a shown strip comes from a web layer."""
        for b in read_settings(self._project).shown_bands():
            layer = self._project.mapLayer(b.layer_id)
            if layer is not None and layer.isValid() and is_remote(layer):
                return True
        return False

    def finish_fetches(self) -> bool:
        """Wait for the strip fetches still running and keep what they got (a plate must
        not go out without its strip); whether there were any."""
        running = list(self._fetching.items())
        for path, task in running:
            task.waitForFinished(120000)
            if task.status() == QgsTask.TaskStatus.Complete:
                self._fetched_strips[path] = task.segments
                _save_strip(path, task.segments)
            else:
                self._failed_strips.add(path)
            self._fetching.pop(path, None)
        return bool(running)

    def refresh_web_layers(self) -> None:
        """Forget the remembered strips from web layers and fetch them again."""
        self._fetched_strips.clear()
        self._failed_strips.clear()
        if self._cache_dir is not None:
            for old in self._cache_dir.glob("strip-*.json"):
                try:
                    old.unlink()
                except OSError:
                    pass
        self._kick()


class _StripTask(QgsTask):
    """Fetches one strip from a web layer off the main thread."""

    def __init__(self, job: BandJob):
        super().__init__(f"Fetching {job.layer_name}", QgsTask.Flag.CanCancel)
        self.job = job
        self.segments: list[BandSegment] = []
        self.error: Exception | None = None

    def run(self) -> bool:
        try:
            self.segments = run_band(self.job)
        except Exception as exc:                        # reported on the main thread
            self.error = exc
            return False
        return not self.isCanceled()


def borehole_views(settings) -> dict:
    """How the section draws each borehole entry (from its settings, set in the viewer)."""
    from ..core.context import BoreholeView
    return {i: BoreholeView(b.column_px, b.opacity, b.layer_text, tuple(b.section_curves),
                            tuple(b.labels), b.track_px)
            for i, b in enumerate(settings.boreholes)}


NO_LAYERS = "no layers"


def usable_layers(sid: str, layers: list | None) -> str | None:
    """Why the sounding ``sid`` with ``layers`` ([(top, value)] from its layer table) is not
    drawn (``NO_LAYERS``, "a layer without a top" or ``core.soundings.problem``'s reason);
    None when it is. ``layers`` is sorted by top in place."""
    if not layers:
        return NO_LAYERS
    if any(math.isnan(r[0]) for r in layers):
        return "a layer without a top"
    layers.sort(key=lambda r: r[0])
    return problem(Sounding(sid, np.array([r[0] for r in layers], float),
                            np.array([r[1] for r in layers], float)))


def _project(xy, found, buffer):
    """[(item, (s, offset))] for the (feature, (x, y)) pairs within ``buffer``."""
    if not found:
        return []
    hits = project_points(xy, np.array([p for _f, p in found]), buffer)
    return [(found[i], (s, off)) for i, s, off in hits]


#: what only changes how soundings are drawn, not what is gathered
_SOUNDING_LOOK = ("column_px", "opacity", "layer_text", "colour", "curve", "labels",
                  "track_px", "scale")


def _sounding_data(setting: SoundingSetting) -> tuple:
    return tuple(v for f, v in zip(fields(setting), astuple(setting))
                 if f.name not in _SOUNDING_LOOK)


def _height(value) -> float | None:
    """A finite number (an elevation, depth, DOI), else ``None`` (NULL, text)."""
    if type(value) is float:                        # the usual case, fast
        return value if math.isfinite(value) else None
    return None if QgsVariantUtils.isNull(value) else _number(value)


def _layer_ids(settings, line_ids=()) -> list[str]:
    ids = list(line_ids) + [s.layer_id for s in settings.point_layers]
    for b in settings.boreholes:
        ids += [b.layer_id, b.log_layer_id] + [c.layer_id for c in b.curve_tables]
    ids += [i for sd in settings.soundings for i in (sd.layer_id, sd.log_layer_id)]
    ids += [b.layer_id for b in settings.shown_bands()]
    ids.append(settings.dem_layer_id)
    return [i for i in ids if i]
