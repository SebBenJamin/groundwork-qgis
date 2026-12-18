"""Show in 3D: the models and boreholes the user ticked, as two temporary layers for QGIS's
3D view (and Qgis2threejs), never stored in the GeoPackage.

Each ticked model stands as its section shows it ("Models in 3D" holds one vertical 3D
polygon per model cell under its profile, coloured as the section draws it; a smooth model
is a point cloud, contours are lines), as a point cloud whatever the section shows, or in
its profile's section picture (3D Tiles: the profile's picture models in one picture, as the
section stacks them, optionally with the interpretation). "Boreholes in 3D" holds one round
column per log interval of the boreholes the ticked profiles' sections show, at their map
position. "Ground in 3D" holds the section's ground line of every profile with something
ticked, so the profiles stay readable with the terrain off. The choice lives in
the project (entry ``view3d``); while a 3D view is open, the layers are refilled from it
whenever the data, the section's colour scale or its fade change, and when the store is
opened (``sync``); without one, only what was deleted is taken out (``prune``). Their styles (2D
and 3D) are written once when a layer is created and are the user's afterwards; they travel
with the project file like any layer's."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from qgis.core import (Qgis, QgsFeature, QgsFillSymbol, QgsGeometry,
                       QgsLineString, QgsLineSymbol, QgsMessageLog, QgsPolygon,
                       QgsProject, QgsProperty, QgsSingleSymbolRenderer, QgsSymbolLayer,
                       QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor

from ..core.dataset_types import is_fill_kind, is_radar_kind, is_trace_kind
from ..ids import LEGACY_ID
from .project_actions import SCOPE, plugin_group, station_radius
from .qgis_objects import as_kind, handed_over

MODELS_NAME = "Models in 3D"
BOREHOLES_NAME = "Boreholes in 3D"
CONTOURS_NAME = "Contours in 3D"
GROUND_NAME = "Ground in 3D"
NAMES_GROUP = "Profile names in 3D"
#: borehole names float this far above their column's collar; QGIS draws all texts of one
#: annotation layer at one height, so the names are grouped by collar height in steps of
#: BOREHOLE_NAME_STEP_M, one small layer per step, in this group
BOREHOLE_NAMES_GROUP = "Borehole names in 3D"
BOREHOLE_NAME_LIFT_M, BOREHOLE_NAME_STEP_M = 1.0, 0.5
#: every layer Show in 3D makes sits in this group of the plugin's, collapsed, so one tick
#: hides or shows all of them and the Layers panel stays short
VIEW3D_GROUP = "3D View"
#: a profile's name floats this far above the start of its ground line: a share of the
#: profile's length, at least NAME_LIFT_M
NAME_LIFT_SHARE, NAME_LIFT_M = 0.03, 1.0
SMOOTH_GROUP = "Smooth models in 3D"
PICTURES_GROUP = "Section pictures in 3D"
#: how a ticked model stands in 3D: as its section shows it (cells, a point cloud or contour
#: lines, by its display there), as a point cloud whatever the section shows (with the
#: section's contour lines when it shows them), or in its profile's section picture
REPRESENTATIONS = ("section", "cloud", "picture")
ENTRY = "view3d"
#: project entry: the kinds of 3D layer the plugin has made in this project (a kind new in an
#: update is made when needed; one the user removed is not made again by itself)
ENTRY_MADE = "view3d_made"
_FLAG = f"{LEGACY_ID}/view3d"              # custom property: "models", "boreholes", ... "cloud"
_DATASET = f"{LEGACY_ID}/view3d_dataset"   # a cloud's dataset id
_PROFILE = f"{LEGACY_ID}/view3d_profile"   # a section picture's profile id
_NAME_ITEM = f"{LEGACY_ID}/view3d_name_item"   # a name layer: the id of the plugin's text
_CALLOUTS_SET = f"{LEGACY_ID}/view3d_callouts_set"   # a name layer: callouts switched off once
_GIVEN_NAME = f"{LEGACY_ID}/view3d_given_name"  # a picture: the layer name the plugin gave
_HEIGHT = f"{LEGACY_ID}/view3d_height"     # a borehole names layer: its collar height step
_NEEDS = "groundwork3dNeeds"            # Qt property on the project: what the last sync showed
#: points of a smooth curtain are at least this far apart (m), along and across
CLOUD_SPACING = 0.05
#: a point cloud's 3D level of detail (px): QGIS's default 3 shows a thinned-out cloud from a
#: distance, and eye-dome lighting darkens each lone point until the curtain looks black; 0.5
#: (0.14) still did so with eleven curtains in view. The curtains are small (about 150 000
#: points each), so full detail costs little
CLOUD_SCREEN_ERROR = 0.1
#: what clouds made earlier carry: QGIS's own default (before 0.14), and 0.14's 0.5
_EARLIER_SCREEN_ERRORS = (3.0, 0.5)
#: a cloud: the detail the plugin last gave it (``True``: 0.14's 0.5)
_CLOUD_DETAIL_SET = f"{LEGACY_ID}/view3d_cloud_detail_set"
_SMOOTH, _LINES = ("smooth", "smooth+contours"), ("contours", "smooth+contours")
#: features one 3D chunk may hold: QGIS shows a layer split into chunks in pieces when
#: zoomed out, so a curtain layer is kept in one chunk
MAX_CHUNK = 5_000_000
_MODEL_FIELDS = ("&field=profile_id:string&field=profile:string&field=dataset_id:string"
                 "&field=dataset:string&field=value:double&field=coverage:double"
                 "&field=resolved:integer&field=color:string&field=faded:integer")
#: a cell the section fades (``faded`` = 1) is drawn this see-through in 3D: the 3D style's
#: rule for it (the section's own floor, FADE_ALPHA)
FADED_RULE, OPAQUE_RULE = '"faded" = 1', 'coalesce("faded", 0) <> 1'
_BOREHOLE_FIELDS = ("&field=profile_id:string&field=borehole:string&field=layer:string"
                    "&field=top:double&field=bottom:double&field=text:string"
                    "&field=color:string&field=height:double")
_CONTOUR_FIELDS = ("&field=profile_id:string&field=profile:string&field=dataset_id:string"
                   "&field=dataset:string&field=level:double&field=color:string")
_GROUND_FIELDS = "&field=profile_id:string&field=profile:string"
#: a section picture's 2D visibility ends at this scale (1:1): the 2D map would decode its
#: textures on every redraw to draw nothing useful; the 3D view ignores scale ranges
PICTURE_2D_SCALE = 1.0
#: layer id -> {dataset id: (signature of what its cells were made from, their feature ids)}
_built: dict[str, dict] = {}
_FILLED = "groundworkFilled"            # Qt property: this layer object was filled


@dataclass(frozen=True)
class Choice:
    models: frozenset = field(default_factory=frozenset)       # dataset ids
    boreholes: frozenset = field(default_factory=frozenset)    # profile ids
    #: dataset id -> "cloud" or "picture"; a model not in it stands as its section shows it
    looks: dict = field(default_factory=dict, hash=False)
    interpretation: bool = False        # the section pictures show the interpretation
    borehole_width: float | None = None     # the columns' diameter (m); None: automatic
    station_size: float | None = None       # the station spheres' diameter (m); None: automatic

    def __post_init__(self):
        looks = {str(k): v for k, v in dict(self.looks or {}).items()
                 if v in REPRESENTATIONS[1:]}
        object.__setattr__(self, "looks", looks)

    def look_of(self, dataset_id: str) -> str:
        """The dataset's representation, one of ``REPRESENTATIONS``."""
        return self.looks.get(dataset_id, REPRESENTATIONS[0])

    def look_for(self, dataset) -> str:
        """``dataset``'s representation: a reflection section only stands in its profile's
        section picture, whatever look is stored for it."""
        if is_trace_kind(dataset.kind):
            return "picture"
        return self.look_of(dataset.id)


def representations(dataset) -> tuple:
    """The representations ``dataset`` can stand as in 3D: a reflection section has no cells
    to show or grid, only its section picture."""
    return ("picture",) if is_trace_kind(dataset.kind) else REPRESENTATIONS


def in_3d(kind: str) -> bool:
    """True for the kinds the 3D view can show: models (a soundings fill among them) and
    reflection sections."""
    return kind.endswith("_model") or is_fill_kind(kind) or is_trace_kind(kind)


def _size(value) -> float | None:
    try:
        size = float(value)
    except (TypeError, ValueError):
        return None
    return size if np.isfinite(size) and size > 0 else None


def read_choice(project: QgsProject) -> Choice:
    text = project.readEntry(SCOPE, ENTRY, "")[0]
    try:
        data = json.loads(text) if text else {}
        models = frozenset(str(i) for i in data.get("models", []))
        looks = data.get("looks")
        if not isinstance(looks, dict):          # saved before a look per model
            looks = {m: "picture" for m in models} if data.get("look") == "pictures" else {}
        return Choice(models, frozenset(str(i) for i in data.get("boreholes", [])), looks,
                      bool(data.get("interpretation", False)),
                      _size(data.get("borehole_width")), _size(data.get("station_size")))
    except (ValueError, AttributeError, TypeError):
        return Choice()


def write_choice(project: QgsProject, choice: Choice) -> None:
    project.writeEntry(SCOPE, ENTRY, json.dumps({
        "models": sorted(choice.models), "boreholes": sorted(choice.boreholes),
        "looks": dict(sorted(choice.looks.items())), "interpretation": choice.interpretation,
        "borehole_width": choice.borehole_width, "station_size": choice.station_size}))


def auto_borehole_width(store) -> float:
    """The borehole columns' diameter (m) without a chosen width: from the station spacing."""
    return 4 * station_radius(store)


def auto_station_size(store) -> float:
    """The station spheres' diameter (m) without a chosen size: from the station spacing."""
    return 2 * station_radius(store)


def layers_3d(project: QgsProject) -> dict[str, QgsVectorLayer]:
    """The 3D vector layers in the project by kind ("models", "boreholes", "contours",
    "ground")."""
    out = {}
    for layer in project.mapLayers().values():
        kind = layer.customProperty(_FLAG) if isinstance(layer, QgsVectorLayer) else None
        if kind in _KINDS:
            out[kind] = layer
    return out


def clouds_3d(project: QgsProject) -> dict:
    """The point-cloud curtains in the project by dataset id."""
    from qgis.core import QgsPointCloudLayer
    return {layer.customProperty(_DATASET): layer for layer in project.mapLayers().values()
            if isinstance(layer, QgsPointCloudLayer) and layer.customProperty(_FLAG) == "cloud"}


def _picture_layers(project: QgsProject) -> list:
    from qgis.core import QgsTiledSceneLayer
    return [layer for layer in project.mapLayers().values()
            if isinstance(layer, QgsTiledSceneLayer)
            and layer.customProperty(_FLAG) == "picture"]


def pictures_3d(project: QgsProject) -> dict:
    """The section pictures (3D Tiles) in the project by profile id."""
    return {layer.customProperty(_PROFILE): layer for layer in _picture_layers(project)
            if layer.customProperty(_PROFILE)}


def cloud_folder(store) -> Path:
    """Where the point-cloud curtains are written: ``<store stem>_3d`` beside the store."""
    path = Path(store.path)
    return path.with_name(f"{path.stem}_3d")


def _log(message: str) -> None:
    QgsMessageLog.logMessage(message, "Groundwork", Qgis.MessageLevel.Warning)


# -- styles ---------------------------------------------------------------------------------
def _colour_material():
    from qgis._3d import QgsAbstractMaterialSettings, QgsPhongMaterialSettings
    material = QgsPhongMaterialSettings()
    props = material.dataDefinedProperties()
    for prop in (QgsAbstractMaterialSettings.Property.Diffuse,
                 QgsAbstractMaterialSettings.Property.Ambient):
        props.setProperty(prop, QgsProperty.fromField("color"))
    material.setDataDefinedProperties(props)
    material.setShininess(0.0)
    return material


def _one_chunk(renderer) -> None:
    tiling = renderer.tilingSettings()
    tiling.setMaximumChunkFeatures(MAX_CHUNK)
    renderer.setTilingSettings(tiling)


def _style_models(layer: QgsVectorLayer) -> None:
    fill = QgsFillSymbol.createSimple({"outline_style": "no"})
    fill.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.FillColor,
                                               QgsProperty.fromField("color"))
    layer.setRenderer(QgsSingleSymbolRenderer(fill))
    _style_models_3d(layer)


def _style_models_3d(layer: QgsVectorLayer) -> None:
    """Each cell in its section colour; a cell the section fades as see-through as there."""
    try:
        from qgis._3d import Qgs3DTypes, QgsPolygon3DSymbol, QgsRuleBased3DRenderer
    except ImportError:                         # a QGIS built without 3D
        return
    from ..core.gridding import FADE_ALPHA
    root = QgsRuleBased3DRenderer.Rule(None)
    for expression, opacity, text in ((OPAQUE_RULE, 1.0, "Cells"),
                                      (FADED_RULE, FADE_ALPHA, "Faded cells (low coverage)")):
        symbol = QgsPolygon3DSymbol()
        symbol.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
        symbol.setExtrusionHeight(0.0)
        # each cell is two faces a little behind the plane on either side; hiding back
        # faces leaves the one behind, so an interpretation drawn in the plane is in front
        symbol.setAddBackFaces(False)
        symbol.setCullingMode(Qgs3DTypes.CullingMode.Back)
        material = _colour_material()
        material.setOpacity(opacity)
        symbol.setMaterialSettings(material)
        root.appendChild(QgsRuleBased3DRenderer.Rule(symbol, expression, text))
    renderer = QgsRuleBased3DRenderer(root)
    _one_chunk(renderer)
    layer.setRenderer3D(renderer)


def _plain_models_3d(layer: QgsVectorLayer) -> bool:
    """The cells' 3D style is the plugin's own from before faded cells: one symbol coloured
    by the "color" field (a style of the user's own is anything else, and stays)."""
    renderer = layer.renderer3D()
    if renderer is None or renderer.type() != "vector":
        return False
    try:
        from qgis._3d import QgsAbstractMaterialSettings, QgsVectorLayer3DRenderer
        from qgis.PyQt import sip
        symbol = sip.cast(renderer, QgsVectorLayer3DRenderer).symbol()
        prop = symbol.materialSettings().dataDefinedProperties().property(
            QgsAbstractMaterialSettings.Property.Diffuse)
    except Exception:                           # an odd renderer: the user's
        return False
    return prop.isActive() and prop.field() == "color"


def _upgrade_models(layer: QgsVectorLayer) -> None:
    """A cells layer made before faded cells: the "faded" field (and a refill), and the
    see-through style for them while its 3D style is still the plugin's plain one."""
    if layer.fields().indexOf("faded") < 0:
        from qgis.core import QgsField
        from qgis.PyQt.QtCore import QMetaType
        layer.dataProvider().addAttributes([QgsField("faded", QMetaType.Type.Int)])
        layer.updateFields()
        layer.dataProvider().truncate()
        _built.pop(layer.id(), None)
    if _plain_models_3d(layer):
        _style_models_3d(layer)


def _style_boreholes(layer: QgsVectorLayer) -> None:
    """Each interval a round column in its colour: the base extruded by the "height" field
    (a polygon, so the 3D view can identify it; lines cannot be picked there)."""
    fill = QgsFillSymbol.createSimple({"outline_style": "no"})
    fill.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.FillColor,
                                               QgsProperty.fromField("color"))
    layer.setRenderer(QgsSingleSymbolRenderer(fill))
    try:
        from qgis._3d import QgsPolygon3DSymbol, QgsVectorLayer3DRenderer
    except ImportError:                         # a QGIS built without 3D
        return
    from qgis.core import QgsAbstract3DSymbol
    symbol = QgsPolygon3DSymbol()
    symbol.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
    props = symbol.dataDefinedProperties()
    props.setProperty(QgsAbstract3DSymbol.Property.ExtrusionHeight,
                      QgsProperty.fromField("height"))
    symbol.setDataDefinedProperties(props)
    symbol.setMaterialSettings(_colour_material())
    renderer = QgsVectorLayer3DRenderer(symbol)
    _one_chunk(renderer)
    layer.setRenderer3D(renderer)


def _style_contours(layer: QgsVectorLayer) -> None:
    _style_lines(layer, 2.0)


def _style_ground(layer: QgsVectorLayer) -> None:
    from ..section.profile_source import GROUND_COLOUR
    _style_lines(layer, 2.0, QColor(GROUND_COLOUR))


def _style_lines(layer: QgsVectorLayer, width: float, colour: QColor | None = None) -> None:
    """Lines in their "color" field's colour, or all in ``colour``; in 3D as simple lines."""
    line = QgsLineSymbol.createSimple({})
    if colour is None:
        line.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.StrokeColor,
                                                   QgsProperty.fromField("color"))
    else:
        line.setColor(colour)
    layer.setRenderer(QgsSingleSymbolRenderer(line))
    try:
        from qgis._3d import (QgsAbstractMaterialSettings, QgsLine3DSymbol,
                              QgsSimpleLineMaterialSettings, QgsVectorLayer3DRenderer)
    except ImportError:                         # a QGIS built without 3D
        return
    symbol = QgsLine3DSymbol()
    symbol.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
    # simple lines keep each vertex's height; a wide (buffered) line lies flat at height 0,
    # which turns a vertical borehole into a disc at sea level
    symbol.setRenderAsSimpleLines(True)
    symbol.setWidth(width)                     # pixels
    material = QgsSimpleLineMaterialSettings()
    if colour is None:
        props = material.dataDefinedProperties()
        props.setProperty(QgsAbstractMaterialSettings.Property.Ambient,
                          QgsProperty.fromField("color"))
        material.setDataDefinedProperties(props)
    else:
        material.setAmbient(colour)
    symbol.setMaterialSettings(material)
    renderer = QgsVectorLayer3DRenderer(symbol)
    _one_chunk(renderer)
    layer.setRenderer3D(renderer)


_KINDS = {"models": ("MultiPolygonZ", _MODEL_FIELDS, MODELS_NAME, _style_models),
          "boreholes": ("PolygonZ", _BOREHOLE_FIELDS, BOREHOLES_NAME, _style_boreholes),
          "contours": ("LineStringZ", _CONTOUR_FIELDS, CONTOURS_NAME, _style_contours),
          "ground": ("LineStringZ", _GROUND_FIELDS, GROUND_NAME, _style_ground)}
#: the kinds the project's "made" record knows (a kind new in an update comes by itself)
_MADE_KINDS = set(_KINDS) | {"names", "bhnames"}


def _view3d_group(project: QgsProject):
    """The plugin's "3D View" group (made collapsed when missing)."""
    top = plugin_group(project.layerTreeRoot())
    group = top.findGroup(VIEW3D_GROUP)
    if group is None:
        group = top.addGroup(VIEW3D_GROUP)
        group.setExpanded(False)
    return group


def _subgroup(project: QgsProject, name: str):
    """A group in "3D View" (made collapsed when missing)."""
    parent = _view3d_group(project)
    group = parent.findGroup(name)
    if group is None:
        group = parent.addGroup(name)
        group.setExpanded(False)
    return group


def _is_3d_layer(layer) -> bool:
    return layer is not None and layer.customProperty(_FLAG) in (
        *_KINDS, "cloud", "picture", "name", "bhname")


def _settle_groups(project: QgsProject) -> None:
    """Move the 3D layers and groups an older version put straight into the plugin's group
    into "3D View"; ones the user moved anywhere else stay where they are."""
    top = plugin_group(project.layerTreeRoot())
    from qgis.core import QgsLayerTreeGroup, QgsLayerTreeLayer
    loose = [node for node in top.children()
             if (isinstance(node, QgsLayerTreeLayer) and _is_3d_layer(node.layer()))
             or (isinstance(node, QgsLayerTreeGroup)
                 and node.name() in (SMOOTH_GROUP, PICTURES_GROUP, NAMES_GROUP,
                                     BOREHOLE_NAMES_GROUP))]
    if not loose:
        return
    group = _view3d_group(project)
    for node in loose:
        group.addChildNode(node.clone())
        top.removeChildNode(node)


def _create(store, project: QgsProject, kind: str) -> QgsVectorLayer:
    geometry, fields, name, style = _KINDS[kind]
    layer = QgsVectorLayer(f"{geometry}?crs={store.crs_authid}{fields}", name, "memory")
    layer.setCustomProperty(_FLAG, kind)
    layer.setCustomProperty("skipMemoryLayersCheck", 1)     # no "scratch layer" warning
    layer.setReadOnly(True)
    style(layer)
    project.addMapLayer(layer, False)
    _view3d_group(project).addLayer(layer)
    return layer


def _layer(store, project, kind: str, wanted: bool, create: bool) -> QgsVectorLayer | None:
    """The kind's layer when ``wanted`` (created only when ``create``); else it is removed."""
    layer = layers_3d(project).get(kind)
    if not wanted:
        if layer is not None:
            _built.pop(layer.id(), None)
            project.removeMapLayer(layer.id())
        return None
    if layer is None and create:
        layer = _create(store, project, kind)
    return layer


def _edit(layer: QgsVectorLayer, drop_ids, features, update: bool = True) -> list[int]:
    """Delete ``drop_ids`` and add ``features`` through the provider (by id, so a filter on
    the layer never hides a feature from it); the ids of the added features. Without
    ``update`` the caller asks the 3D view to rebuild the layer once, after all its edits
    (``_updated``)."""
    provider = layer.dataProvider()
    if drop_ids:
        provider.deleteFeatures(list(drop_ids))
    added = []
    if features:
        ok, out = provider.addFeatures(features)
        added = [f.id() for f in out] if ok else []
    if update:
        _updated(layer)
    return added


def _updated(layer: QgsVectorLayer) -> None:
    """The layer's features changed: its extent, the map and the 3D view follow."""
    layer.updateExtents()
    layer.triggerRepaint()
    try:
        layer.trigger3DUpdate()
    except AttributeError:
        pass


def _fresh(layer: QgsVectorLayer) -> dict:
    """The layer's build record; a new one (and an emptied layer) when this layer object was
    never filled in this session, e.g. a memory layer read back empty from a project file.
    The mark is a Qt property, which a project file does not keep."""
    built = _built.get(layer.id())
    if built is None or not layer.property(_FILLED):
        layer.dataProvider().truncate()
        layer.setProperty(_FILLED, True)
        built = _built[layer.id()] = {}
    return built


# -- models ---------------------------------------------------------------------------------
def _signature(section_layer, profile) -> tuple:
    mesh, style = section_layer.mesh, section_layer.style
    sc = style.scale
    cov = mesh.coverage
    return (hash(mesh.vertices.tobytes()), hash(mesh.values.tobytes()),
            None if cov is None else hash(cov.tobytes()), hash(profile.xy.tobytes()),
            None if sc is None else (sc.cmap, sc.vmin, sc.vmax, sc.log, sc.ramp, sc.lut),
            style.fade_coverage, style.coverage_threshold, style.fade_mode)


def _threshold(section_layer) -> float | None:
    from ..core.gridding import default_threshold
    style, mesh = section_layer.style, section_layer.mesh
    if not style.fade_coverage or mesh.coverage is None:
        return None
    if style.coverage_threshold is not None:
        return float(style.coverage_threshold)
    return default_threshold(mesh.coverage, getattr(mesh, "coverage_cut", None))


def _model_features(layer, profile, dataset, section_layer, gap: float) -> list[QgsFeature]:
    return cell_features(layer.fields(), profile, dataset, section_layer, gap)


def cell_features(fields, profile, dataset, section_layer, gap: float) -> list[QgsFeature]:
    """The model's cells as features with ``fields`` (any thread: plain NumPy and feature
    objects, no layer)."""
    from ..core.colors import ColorScale
    from ..core.view3d import curtain_arrays, faces_wkb
    mesh = section_layer.mesh
    scale = section_layer.style.scale or ColorScale.auto(mesh.values)
    cells = curtain_arrays(mesh, profile.chainage, scale.rgba(mesh.values),
                           _threshold(section_layer), gap,
                           keep_faded=section_layer.style.fade_mode != "blank")
    head = [profile.id, profile.name, dataset.id, dataset.name or dataset.id]
    colours = ["#%02x%02x%02x" % tuple(rgb) for rgb in cells.rgb.tolist()]
    out = []
    for wkb, value, cov, resolved, colour, faded in zip(
            faces_wkb(cells), cells.value.tolist(), cells.coverage.tolist(),
            cells.resolved.astype(int).tolist(), colours, cells.faded.astype(int).tolist()):
        f = QgsFeature(fields)
        geometry = QgsGeometry()
        geometry.fromWkb(wkb)
        f.setGeometry(geometry)
        f.setAttributes(head + [value, cov, resolved, colour, faded])
        out.append(f)
    return out


def _chosen_models(store, choice: Choice) -> list[tuple]:
    """(profile, dataset) of every chosen model that still exists. The store is asked for
    all datasets at once, not once per profile, and not at all when no model is chosen."""
    if not choice.models:
        return []
    of_profile: dict[str, list] = {}
    for d in store.datasets():
        if d.id in choice.models and in_3d(d.kind):
            of_profile.setdefault(d.profile_id, []).append(d)
    if not of_profile:
        return []
    return [(profile, d) for profile in store.profiles()
            for d in of_profile.get(profile.id, ())]


def paints_interpretation(store, choice: Choice) -> bool:
    """Whether a section picture of the choice paints the interpretation: only then does an
    edit of the interpretation change anything in 3D."""
    if not choice.interpretation or not choice.models:
        return False
    if any(choice.looks.get(m) == "picture" for m in choice.models):
        return True
    return any(choice.look_for(d) == "picture" for _p, d in _chosen_models(store, choice))


def _drop(layer, built: dict, dataset_id: str, update: bool = True) -> bool:
    entry = built.pop(dataset_id, None)
    if entry is not None:
        _edit(layer, entry[1], [], update)
    return entry is not None


#: the answers of the refill under way (``one_refill``), else None
_refill: dict | None = None


@contextmanager
def one_refill():
    """One refill of the 3D layers (preparing, filling, the box of what is shown), with no
    return to the event loop inside: the chosen models are gathered (``_gather``) and each
    profile asked whether it is local once while the section data stays as it is (the
    provider's ``answers_key``), not by each step again. Nested refills are one refill."""
    global _refill
    if _refill is not None:
        yield
        return
    _refill = {"local": {}, "gathered": None}
    try:
        yield
    finally:
        _refill = None


def _answers_key(provider, profile_id: str):
    """The provider's ``answers_key`` (None for one without: nothing is remembered)."""
    key = getattr(provider, "answers_key", None)
    try:
        return None if key is None else (id(provider), profile_id, *key(profile_id))
    except Exception:
        return None


def _is_local(provider, profile_id: str) -> bool:
    memo = _refill
    key = None if memo is None else _answers_key(provider, profile_id)
    if key is not None and key in memo["local"]:
        return memo["local"][key]
    try:
        answer = bool(provider.is_local(profile_id))
    except Exception:
        answer = False
    if key is not None:
        memo["local"][key] = answer
    return answer


def _gather(store, provider, choice: Choice) -> list[tuple]:
    """(profile, dataset, section layer or None) of every chosen model that still exists;
    None for a model on a local profile (no real heights: not in 3D) or one whose profile
    could not be read (logged). Inside ``one_refill`` gathered once for the same choice
    while the section data stays as it is."""
    memo = _refill
    if memo is None:
        return _gather_now(store, provider, choice)
    key = (id(store), _answers_key(provider, ""))
    kept = memo["gathered"]
    if key[1] is not None and kept is not None and kept[0] == key and kept[1] == choice:
        return list(kept[2])
    gathered = _gather_now(store, provider, choice)
    # the key after the gather: reading the models may have told a change
    after = (id(store), _answers_key(provider, ""))
    memo["gathered"] = (after, choice, list(gathered)) if after == key else None
    return gathered


def _gather_now(store, provider, choice: Choice) -> list[tuple]:
    out, by_profile = [], {}
    for profile, d in _chosen_models(store, choice):
        if profile.id not in by_profile:
            by_profile[profile.id] = {}
            if not _is_local(provider, profile.id):
                try:
                    layers = {la.dataset.id: la for la in provider.layers(profile.id)}
                    # asked again now that the context is gathered: the light answer may
                    # have counted soundings that give no ground (no layers left)
                    if not _is_local(provider, profile.id):
                        by_profile[profile.id] = layers
                except Exception as exc:
                    _log(f"3D view: profile '{profile.name}' could not be built: {exc}")
        out.append((profile, d, by_profile[profile.id].get(d.id)))
    return _one_channel(store, provider, out)


def _one_channel(store, provider, gathered: list) -> list:
    """``gathered`` (``_gather``) with the channels of an array radar that share one row in
    the section taken as one: of a swath any of whose channels is chosen, only the channel
    the section shows stands in 3D (as the section draws it), whichever of them were chosen.
    Channels shown as separate layers stay as chosen."""
    group_of = getattr(provider, "channel_group", None)
    if group_of is None:
        return gathered
    groups, out, done = {}, [], set()
    for profile, d, la in gathered:
        if not is_radar_kind(d.kind):
            out.append((profile, d, la))
            continue
        if profile.id not in groups:
            try:
                groups[profile.id] = group_of(profile.id)
            except Exception:                   # noqa: BLE001 - as chosen, then
                groups[profile.id] = None
        group = groups[profile.id]
        if group is None or group.index_of(d.id) is None:
            out.append((profile, d, la))
            continue
        if profile.id in done:
            continue
        done.add(profile.id)
        shown = group.current.dataset_id
        if d.id != shown:                       # the shown one, chosen or not
            d = next((x for x in store.datasets(profile.id) if x.id == shown), None)
            la = None
            if d is not None and not _is_local(provider, profile.id):
                try:
                    la = next((x for x in provider.layers(profile.id)
                               if x.dataset.id == shown), None)
                except Exception as exc:        # noqa: BLE001
                    _log(f"3D view: profile '{profile.name}' could not be built: {exc}")
        if d is not None:
            out.append((profile, d, la))
    return out


class PlaceLine:
    """Where a section picture hangs when it shows one channel of an array radar: along the
    channel's own way on the map (``core.channel_place``) by distance along the profile, as
    the pieces drawn on that channel stand."""

    def __init__(self, place, bends):
        self._place, self.bends = place, [float(s) for s in bends]

    def to_xy(self, s) -> np.ndarray:
        return self._place.to_xy(s)

    def left(self, s) -> np.ndarray:
        """(n, 2) unit vectors to the left of the channel's way at the distances ``s``
        (taken over a metre: the way is known to the centimetre)."""
        s = np.atleast_1d(np.asarray(s, float))
        d = (np.atleast_2d(self._place.to_xy(s + 0.5))
             - np.atleast_2d(self._place.to_xy(s - 0.5))).astype(float)
        d /= np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-12)[:, None]
        return np.column_stack([-d[:, 1], d[:, 0]])

    def signature(self) -> bytes:
        return np.ascontiguousarray(self._place.path(), dtype=float).tobytes()


def picture_place(provider, profile, layers):
    """Where the section picture of ``layers`` hangs when it is not on the profile's line:
    a ``PlaceLine`` along the shown channel's way when the picture shows that channel of an
    array radar and nothing else, and the channel ran beside the line; else None (on the
    line: a picture that also holds a model stays with the model)."""
    from ..core.channel_place import ChannelTrack
    from ..core.view3d import bend_chainages
    shown_of = getattr(provider, "shown_channel", None)
    if shown_of is None or len(layers) != 1:
        return None
    try:
        shown = shown_of(profile.id)
        if shown is None or shown.dataset_id != layers[0].dataset.id:
            return None
        place = provider.channel_place(profile, shown.dataset_id)
    except Exception:                           # noqa: BLE001 - on the line, then
        return None
    if place is None:
        return None
    if isinstance(place, ChannelTrack):
        length = float(profile.chainage.length)
        try:                                    # the track's real bends, as for a line
            bends = ChannelTrack(place.knots, place.xy, max(0.3, 0.01 * length)).knots[1:-1]
        except ValueError:
            bends = []
        return PlaceLine(place, bends)
    if not shown.offset:
        return None                             # on the line itself
    return PlaceLine(place, bend_chainages(profile.chainage))


def _shown(section_layer) -> bool:
    """A model with cells to show (as cells, a point cloud, contour lines or a picture)."""
    return section_layer is not None and section_layer.mesh is not None


def _pictured(section_layer) -> bool:
    """A layer a section picture can paint: a model with cells or a reflection section."""
    return section_layer is not None and (section_layer.mesh is not None
                                          or section_layer.traces is not None)


def _as_cells(section_layer) -> bool:
    """Cells unless the section draws the model smooth or as contours."""
    return section_layer.style.mode not in _SMOOTH + _LINES


def _stack_gaps(provider, cells, pictured) -> tuple[dict, dict]:
    """How far each curtain stands back from its profile's plane, so that no two share one
    and flicker: the cell models (by dataset id) and the section picture (by profile id) of
    a profile, in the section's stacking order, the top one closest (``curtain_gap``) and
    each one below a gap further back."""
    from ..core.view3d import curtain_gap
    by_profile: dict = {}
    for profile, d, _la in cells:
        by_profile.setdefault(profile.id, (profile, set(), set()))[1].add(d.id)
    for profile, d, _la in pictured:
        by_profile.setdefault(profile.id, (profile, set(), set()))[2].add(d.id)
    cell_gaps, picture_gaps = {}, {}
    for pid, (profile, cell_ids, picture_ids) in by_profile.items():
        try:
            order = {la.dataset.id: i for i, la in enumerate(provider.layers(pid))}
        except Exception:                       # unreadable: any order, still apart
            order = {}
        items = [(order.get(did, -1), did) for did in cell_ids]
        if picture_ids:
            items.append((max(order.get(did, -1) for did in picture_ids), ""))
        items.sort(reverse=True)                # the top one first
        base = curtain_gap(profile.chainage.length)
        for k, (_i, did) in enumerate(items):
            if did:
                cell_gaps[did] = base * (k + 1)
            else:
                picture_gaps[pid] = base * (k + 1)
    return cell_gaps, picture_gaps


def _sync_models(store, project, chosen, create: bool, gaps: dict):
    """The cells of ``chosen`` (those shown as cells) in "Models in 3D", each model's faces
    ``gaps[dataset id]`` back from the plane."""
    from ..core.view3d import curtain_gap
    old = layers_3d(project).get("models")
    if old is not None and not QgsWkbTypes.isMultiType(old.wkbType()):
        _built.pop(old.id(), None)                  # saved while cells were one face
        project.removeMapLayer(old.id())
        create = True
    layer = _layer(store, project, "models", bool(chosen), create)
    if layer is None:
        return None
    _upgrade_models(layer)
    built = _fresh(layer)
    ready = dict(_cells_ready)                  # taken now, or out of date after this fill
    _cells_ready.clear()
    names = layer.fields().names()
    changed = False                             # the 3D view rebuilds the layer once
    for profile, d, section_layer in chosen:
        if not _shown(section_layer):
            changed |= _drop(layer, built, d.id, update=False)
            if section_layer is not None and section_layer.error:
                _log(f"3D view: '{d.name or d.id}' left out: {section_layer.error}")
            continue
        gap = gaps.get(d.id) or curtain_gap(profile.chainage.length)
        signature = (_signature(section_layer, profile), profile.name, d.name, gap)
        if d.id in built and built[d.id][0] == signature:
            continue
        # made in the Prepare 3D task; let go of here once in the layer
        made = ready.pop((d.id, signature), None)
        try:
            if made is not None and made[0] == names:
                features = made[1]
            else:
                features = _model_features(layer, profile, d, section_layer, gap)
        except Exception as exc:
            _log(f"3D view: '{d.name or d.id}' could not be shown: {exc}")
            changed |= _drop(layer, built, d.id, update=False)
            continue
        made = None
        old = built[d.id][1] if d.id in built else []
        built[d.id] = (signature, _edit(layer, old, features, update=False))
        features = None
        changed = True
    wanted = {d.id for _p, d, _la in chosen}
    for gone in [i for i in built if i not in wanted]:
        changed |= _drop(layer, built, gone, update=False)
    if changed:
        _updated(layer)
    return layer


#: (dataset id, cells signature) -> (field names, features): cells made in the Prepare 3D
#: task (``cells_pending``, ``keep_cells``), taken by the next fill (``_sync_models``)
_cells_ready: dict = {}


def _cell_plan(provider, gathered, choice: Choice) -> list:
    """(profile, dataset, section layer, gap, signature) of the models shown as cells, as
    ``_sync`` and ``_sync_models`` work them out."""
    from ..core.view3d import curtain_gap
    look = {d.id: choice.look_for(d) for _p, d, _la in gathered}
    cells = [(p, d, la) for p, d, la in gathered
             if look[d.id] == "section" and (not _shown(la) or _as_cells(la))]
    pictured = [(p, d, la) for p, d, la in gathered if look[d.id] == "picture"]
    gaps, _picture_gaps = _stack_gaps(provider, [c for c in cells if _shown(c[2])],
                                      [c for c in pictured if _pictured(c[2])])
    out = []
    for profile, d, section_layer in cells:
        if not _shown(section_layer):
            continue
        gap = gaps.get(d.id) or curtain_gap(profile.chainage.length)
        out.append((profile, d, section_layer, gap,
                    (_signature(section_layer, profile), profile.name, d.name, gap)))
    return out


def model_fields():
    """The fields of "Models in 3D" (a copy)."""
    from qgis.core import QgsFields
    geometry, fields, _name, _style = _KINDS["models"]
    return QgsFields(QgsVectorLayer(f"{geometry}?{fields.lstrip('&')}", "", "memory").fields())


def cells_pending(project, provider, gathered, choice: Choice) -> list:
    """(profile, dataset, section layer, gap, signature) of the models whose cells the next
    fill would make anew and that are not made yet (main thread)."""
    layer = layers_3d(project).get("models")
    built = _built.get(layer.id(), {}) if layer is not None and layer.property(_FILLED) \
        else {}
    return [plan for plan in _cell_plan(provider, gathered, choice)
            if not (plan[1].id in built and built[plan[1].id][0] == plan[4])
            and (plan[1].id, plan[4]) not in _cells_ready]


def short_hash(value) -> str:
    """A short name for ``value`` (within one session: ``hash`` of arrays is not stable)."""
    return hashlib.sha1(repr(value).encode(), usedforsecurity=False).hexdigest()[:10]


def keep_cells(dataset_id: str, signature, fields, features) -> None:
    """Cells made in the Prepare 3D task, for the next fill (main thread)."""
    _cells_ready[(dataset_id, signature)] = (fields.names(), features)


# -- smooth models as point clouds, contours as lines ---------------------------------------
def _field(section_layer, topo):
    """The section's smooth grid of the model and the colour scale it is drawn with."""
    from ..core.colors import ColorScale
    from ..core.view3d import field_grid
    style = section_layer.style
    scale = style.scale or ColorScale.auto(section_layer.mesh.values)
    grid = field_grid(section_layer.mesh, topo, replace(style, scale=scale),
                      _threshold(section_layer))
    return grid, scale


def _cloud_signature(section_layer, profile, topo) -> str:
    """A short stable fingerprint of what a cloud is made of (also its file name)."""
    mesh, style = section_layer.mesh, section_layer.style
    sc = style.scale
    h = hashlib.sha1(usedforsecurity=False)
    for a in (mesh.vertices, mesh.values, mesh.coverage, profile.xy,
              *(() if topo is None else topo)):
        if a is not None:
            h.update(np.ascontiguousarray(a, dtype=float).tobytes())
    h.update(repr((None if sc is None else (sc.cmap, sc.vmin, sc.vmax, sc.log, sc.ramp, sc.lut),
                   style.grid_cell, style.fade_coverage, style.coverage_threshold,
                   style.fade_mode, CLOUD_SPACING, style.interpolation.key())).encode())
    return h.hexdigest()[:10]


def _trace_signature(section_layer, profile, topo) -> str:
    """``_cloud_signature`` of a reflection section: the read (its file and read options,
    else its samples), how it hangs, its colours and display options."""
    from ..section.display_render import _placement
    placed, style = section_layer.traces, section_layer.style
    sc = style.scale
    h = hashlib.sha1(usedforsecurity=False)
    read = None if section_layer.level_cache is None else section_layer.level_cache[1]
    h.update(read.encode() if read else
             np.ascontiguousarray(placed.section.amplitudes).tobytes())
    h.update(_placement(placed).encode())
    for a in (profile.xy, *(() if topo is None else topo)):
        h.update(np.ascontiguousarray(a, dtype=float).tobytes())
    h.update(repr((None if sc is None else (sc.cmap, sc.vmin, sc.vmax, sc.log, sc.ramp, sc.lut),
                   style.clip_percent, style.gain)).encode())
    from ..section.display_render import swath_limits, swath_of
    swath = None if style.clip_percent is None else swath_of(section_layer)
    if swath is not None:                       # clipped with its swath: by all its channels
        h.update(repr(swath_limits(swath, style.clip_percent)).encode())
    return h.hexdigest()[:10]


def cloud_path(store, dataset_id: str, profile, section_layer, topo) -> Path:
    """Where the model's point cloud is (or will be): named by what it is made of."""
    signature = _cloud_signature(section_layer, profile, topo)
    return cloud_folder(store) / f"{dataset_id}-{signature}.las"


def _write_cloud(path: Path, crs_authid: str, profile, section_layer, topo) -> int:
    """The model's smooth field as a LAS file at ``path``; the number of points (0: none)."""
    from qgis.core import QgsCoordinateReferenceSystem

    from ..core.las import write_las
    from ..core.view3d import field_points
    grid, scale = _field(section_layer, topo)
    pts = field_points(grid, profile.chainage, scale, CLOUD_SPACING)
    if not len(pts.value):
        return 0
    wkt = QgsCoordinateReferenceSystem(crs_authid).toWkt(Qgis.CrsWktVariant.Wkt1Gdal)
    with np.errstate(divide="ignore", invalid="ignore"):
        log10 = np.log10(np.where(pts.value > 0, pts.value, np.nan))
    path.parent.mkdir(parents=True, exist_ok=True)
    write_las(path, pts.xyz, pts.rgb, {"Value": pts.value, "Log10Value": log10}, wkt)
    return len(pts.value)


def _smooth_group(project: QgsProject):
    return _subgroup(project, SMOOTH_GROUP)


def _new_cloud(project: QgsProject, path: Path, name: str, dataset_id: str):
    from qgis.core import QgsPointCloudLayer, QgsPointCloudRgbRenderer
    layer = QgsPointCloudLayer(str(path), name, "pdal")
    rgb = QgsPointCloudRgbRenderer()                # the section's own colours
    rgb.setRedAttribute("Red")
    rgb.setGreenAttribute("Green")
    rgb.setBlueAttribute("Blue")
    layer.setRenderer(rgb)
    layer.setCustomProperty(_FLAG, "cloud")
    layer.setCustomProperty(_DATASET, dataset_id)
    try:
        from qgis._3d import QgsPointCloudLayer3DRenderer
        renderer = QgsPointCloudLayer3DRenderer()
        renderer.convertFrom2DRenderer(rgb)
        renderer.setMaximumScreenError(CLOUD_SCREEN_ERROR)
        layer.setRenderer3D(renderer)
        layer.setSync3DRendererTo2DRenderer(True)   # the 3D look follows the 2D style
        layer.setCustomProperty(_CLOUD_DETAIL_SET, CLOUD_SCREEN_ERROR)
    except ImportError:                             # a QGIS built without 3D
        pass
    project.addMapLayer(layer, False)
    _smooth_group(project).addLayer(layer)
    return layer


def _given_detail(layer) -> float | None:
    """The detail the plugin last gave ``layer`` (0.14 stored ``True``: 0.5), or None."""
    value = layer.customProperty(_CLOUD_DETAIL_SET)
    if value in (None, "", False, "false"):
        return None
    if value is True or value == "true":
        return 0.5
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _cloud_detail(layer) -> None:
    """A cloud made earlier: today's 3D level of detail, once, while it still has the value
    it was made with (QGIS's default, or 0.14's 0.5); a value the user set stays."""
    if _given_detail(layer) == CLOUD_SCREEN_ERROR:
        return
    layer.setCustomProperty(_CLOUD_DETAIL_SET, CLOUD_SCREEN_ERROR)
    try:
        from qgis._3d import QgsPointCloudLayer3DRenderer
        from qgis.core import QgsAbstract3DRenderer
    except ImportError:                             # a QGIS built without 3D
        return
    renderer = as_kind(layer.renderer3D(), "pointcloud", QgsAbstract3DRenderer,
                       QgsPointCloudLayer3DRenderer)
    if renderer is None or all(abs(renderer.maximumScreenError() - v) > 1e-9
                               for v in _EARLIER_SCREEN_ERRORS):
        return
    renderer = renderer.clone()
    renderer.setMaximumScreenError(CLOUD_SCREEN_ERROR)
    layer.setRenderer3D(renderer)
    handed_over(renderer)


#: curtain files this session moved a cloud away from, deleted once nothing holds them
_stale: set[Path] = set()
#: <dataset id>-<signature>.las (a cloud) or .json (a picture's tileset)
_OWN_NAME = re.compile(r".+-[0-9a-f]{10}\.(las|json)$")


def _companions(path: Path) -> set:
    """A curtain file with the files that belong to it: QGIS's index of a cloud, the glTF
    of a tileset."""
    if path.suffix == ".las":
        return {path, path.with_name(path.name[:-4] + ".copc.laz")}
    return {path, path.with_suffix(".glb")}


def _let_go(path: Path) -> None:
    """Mark a curtain file the plugin wrote (and what belongs to it) for deletion; never a
    file it did not write."""
    if _OWN_NAME.match(path.name):
        _stale.update(_companions(path))


def _delete_stale(in_use: set) -> None:
    """Delete the curtain files let go of that no cloud uses; a file QGIS still holds open
    stays marked for a later sync."""
    for path in list(_stale):
        if path in in_use:
            _stale.discard(path)
            continue
        try:
            path.unlink(missing_ok=True)
            _stale.discard(path)
        except OSError:
            pass


#: <profile id>-<signature>.json or .glb: a section picture's two files
_PICTURE_NAME = re.compile(r".+-[0-9a-f]{10}\.(json|glb)$")


def _sweep_pictures(folder: Path, keep: set) -> None:
    """Delete the section pictures in ``folder`` (the plugin's own, by their names) that are
    not among ``keep`` (tileset files; their glTF is kept with them): ones a session left
    behind that ended before it could tidy up, or that were written for another number of
    pictures. Without this they would pile up, megabytes each. A file still held open
    stays for the next time."""
    kept = set().union(*(_companions(f) for f in keep)) if keep else set()
    try:
        files = [f for f in folder.iterdir() if _PICTURE_NAME.fullmatch(f.name)]
    except OSError:                             # no folder yet
        return
    for path in files:
        if path not in kept:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def release_heavy_pictures(store, project: QgsProject) -> int:
    """For a project saved before the section pictures shared one budget of pixels
    (``section.picture.TOTAL_PIXELS``): when the pictures its layers show hold more than
    that together, their glTF files (the plugin's own, in its folder) are deleted, so that
    a 3D view cannot load them and run the computer out of memory before the next fill
    (``sync``) has written them anew within the budget. The layers stay as they are and
    show nothing until then. Returns how many pictures were let go (0: within budget)."""
    from ..core.tiles3d import glb_pixels
    from ..section.picture import TOTAL_PIXELS
    folder = cloud_folder(store)
    files = [f.with_suffix(".glb") for f in map(_picture_file, _picture_layers(project))
             if f is not None and f.parent == folder and _OWN_NAME.match(f.name)]
    # the budget counts whole pictures; rounding each side to pixels may add a little
    if sum(glb_pixels(f) for f in files) <= TOTAL_PIXELS * 1.02:
        return 0
    gone = 0
    for path in files:
        try:
            path.unlink(missing_ok=True)
            gone += 1
        except OSError:                         # held open: the fill replaces it later
            pass
    if gone:
        _log(f"3D view: {gone} section pictures were more than a 3D view can hold in "
             "memory together. They are drawn anew, coarser, when a 3D view opens.")
    return gone


def _drop_cloud(project, layer) -> None:
    _let_go(Path(layer.source()))
    project.removeMapLayer(layer.id())


# -- looks not shown: their files stay for a switch back -------------------------------------
def _layer_signature(section_layer, profile, topo) -> str:
    """What a section picture shows of one of its layers (for a model: its cloud's
    signature, ``_cloud_signature``)."""
    if section_layer.mesh is not None:
        return _cloud_signature(section_layer, profile, topo)
    return _trace_signature(section_layer, profile, topo)


def _name_signature(path: Path, owner: str) -> str:
    """The signature in the name of a file ``<owner>-<signature>.las`` or ``.json``."""
    stem = path.name.rsplit(".", 1)[0]
    return stem[len(owner) + 1:] if stem.startswith(f"{owner}-") else ""


class _Looks:
    """The record of the clouds and pictures in the 3D folder (``cache_files.KEPT_LOOKS``),
    for one fill: what each file shown is made of (its parts: dataset id -> the signature of
    what it shows of that model), and which files of a look the user switched away from are
    kept, so that switching back takes them up instead of making them again. A kept file
    stays while every model it shows is still in the project and, where the fill has read
    it (``gathered``), shows the same as when it was made; then a switch back finds it under
    the name the fill works out (the name is the signature). Otherwise it is deleted as
    before; deleting one by hand only means it is made again."""

    def __init__(self, store, gathered=(), topo_of=None):
        from ..section.cache_files import read_looks
        self.folder = cloud_folder(store)
        self.files = read_looks(self.folder)
        self._before = json.dumps(self.files, sort_keys=True)
        self.by_id = {d.id: (profile, la) for profile, d, la in gathered}
        self.topo_of = topo_of

    def judge(self, record: dict) -> bool | None:
        """True: every model of ``record`` is read in this fill and shows the same as when
        its file was made; False: one shows otherwise now; None: not every one can be told
        (not ticked, or not readable now)."""
        parts = record.get("parts") or {}
        if not parts:
            return False
        told = True
        for did, signature in parts.items():
            hit = self.by_id.get(did)
            if hit is None or not _pictured(hit[1]) or self.topo_of is None:
                told = False
                continue
            profile, la = hit
            if record.get("look") == "picture" and profile.id != record.get("owner"):
                return False
            if record.get("look") == "cloud" and la.mesh is None:
                told = False
                continue
            if _layer_signature(la, profile, self.topo_of(profile.id)) != signature:
                return False
        return True if told else None

    def shown(self, path: Path, look: str, owner: str, parts: dict) -> None:
        """``path`` is shown as ``owner``'s ``look``: a file of the same look kept for the
        same model or profile no longer fits it and goes."""
        entry = {"look": look, "owner": owner, "parts": dict(parts), "kept": 0}
        if self.files.get(path.name) == entry:
            return
        self.files[path.name] = entry
        for name, other in list(self.files.items()):
            if name != path.name and other.get("kept") and other.get("look") == look \
                    and other.get("owner") == owner:
                self._delete(name)

    def keep(self, path: Path | None, look: str, owner: str) -> bool:
        """Keep ``path``, shown as ``owner``'s ``look`` until now, for a switch back; False
        (let it go as before) when it is not the plugin's file, is not all there, or cannot
        be told to fit its model now."""
        from ..section.cache_files import same_path
        if path is None or same_path(path.parent) != same_path(self.folder) \
                or not _OWN_NAME.match(path.name) \
                or not all(f.exists() for f in _companions(path) if f.suffix != ".laz"):
            return False
        record = self.files.get(path.name)
        if record is None and look == "cloud":        # shown before the record was kept
            record = {"look": look, "owner": owner,
                      "parts": {owner: _name_signature(path, owner)}, "kept": 0}
        if record is None or record.get("look") != look or record.get("owner") != owner \
                or self.judge(record) is not True:
            return False
        record = dict(record, kept=time.time())
        self.shown(path, look, owner, record["parts"])  # an older one kept for it goes
        self.files[path.name] = record
        _stale.difference_update(_companions(path))
        return True

    def kept_paths(self) -> set:
        return {self.folder / name for name, r in self.files.items() if r.get("kept")}

    def check(self, store, in_use: set) -> None:
        """After a fill: forget the files neither shown nor kept, and delete the kept ones
        that no longer fit: their model or profile is gone, or shows otherwise now."""
        from ..section.cache_files import kept_look, same_path
        shown = {same_path(p) for p in in_use}
        ids = None
        for name, record in list(self.files.items()):
            path = self.folder / name
            if not path.exists():
                if record.get("kept"):
                    self._delete(name)              # what is left of it goes too
                else:
                    self.files.pop(name, None)
                continue
            if same_path(path) in shown:
                if record.get("kept"):              # taken up again
                    self.files[name] = dict(record, kept=0)
                continue
            if not record.get("kept"):
                self.files.pop(name, None)          # let go of, as before
                continue
            if ids is None:
                ids = ({d.id for d in store.datasets()}, {p.id for p in store.profiles()})
            if not kept_look(record, *ids) or self.judge(record) is False:
                self._delete(name)

    def _delete(self, name: str) -> None:
        self.files.pop(name, None)
        for path in _companions(self.folder / name):
            try:
                path.unlink(missing_ok=True)
            except OSError:                         # held open: deleted by a later fill
                _stale.add(path)

    def save(self) -> None:
        from ..section.cache_files import write_looks
        if json.dumps(self.files, sort_keys=True) != self._before:
            write_looks(self.folder, self.files)
            self._before = json.dumps(self.files, sort_keys=True)


def _sync_clouds(store, provider, project, chosen, may_create, retry, topo_of,
                 looks: _Looks | None = None) -> dict:
    """A point cloud for each of ``chosen`` (shown models standing as a cloud). The file of
    one no longer wanted is kept by ``looks`` when it still fits its model."""
    wanted = {d.id: (p, d, la) for p, d, la in chosen}
    existing = clouds_3d(project)
    for did, layer in existing.items():
        if did not in wanted:
            if looks is not None and looks.keep(Path(layer.source()), "cloud", did):
                project.removeMapLayer(layer.id())
            else:
                _drop_cloud(project, layer)
    out = {}
    for did, (profile, d, section_layer) in wanted.items():
        layer = existing.get(did)
        allowed = may_create(f"cloud:{did}")       # noted for every cloud shown
        if layer is None and not allowed:
            continue                            # e.g. the user removed it
        if layer is not None:
            _cloud_detail(layer)
        topo = topo_of(profile.id)
        failed = False
        try:
            path = cloud_path(store, did, profile, section_layer, topo)
            if layer is not None and layer.isValid() and Path(layer.source()) == path \
                    and path.exists():
                out[did] = layer
                if looks is not None:
                    looks.shown(path, "cloud", did, {did: _name_signature(path, did)})
                continue
            # the same signature always gives the same file: one already there is reused
            count = 1 if path.exists() else _write_cloud(path, store.crs_authid, profile,
                                                         section_layer, topo)
        except Exception as exc:
            _log(f"3D view: '{d.name or d.id}' could not be shown smooth: {exc}")
            count, failed = 0, True
        if not count:
            if not failed:
                _log(f"3D view: '{d.name or d.id}' has nothing to show smooth")
            if layer is not None:
                _drop_cloud(project, layer)
            retry(f"cloud:{did}")               # comes back by itself once it has points
            continue
        _stale.difference_update(_companions(path))
        if layer is None:
            layer = _new_cloud(project, path, d.name or d.id, did)
        else:
            _let_go(Path(layer.source()))
            layer.setDataSource(str(path), layer.name(), "pdal")    # the user's style stays
            layer.trigger3DUpdate()     # a new source alone leaves the 3D view's old content
        out[did] = layer
        if looks is not None:
            looks.shown(path, "cloud", did, {did: _name_signature(path, did)})
    _drop_empty_group(project, SMOOTH_GROUP)
    return out


def _drop_empty_group(project: QgsProject, name: str) -> None:
    group = project.layerTreeRoot().findGroup(name)
    if group is not None and not group.children():
        group.parent().removeChildNode(group)


# -- section pictures (3D Tiles) -------------------------------------------------------------
def _picture_source(path: Path) -> str:
    """A tileset's layer source, through QGIS's own encoding (a "#" in a folder name is not
    taken for a URL fragment)."""
    from qgis.core import QgsProviderRegistry
    return QgsProviderRegistry.instance().encodeUri("cesiumtiles", {"path": str(path)})


def _picture_file(layer) -> Path | None:
    """The tileset file a picture layer shows (also an older "url=file:///…" source)."""
    from qgis.core import QgsProviderRegistry
    from qgis.PyQt.QtCore import QUrl
    source = layer.source()
    if source.startswith("url="):
        local = QUrl(source[4:]).toLocalFile()
    else:
        local = QgsProviderRegistry.instance().decodeUri("cesiumtiles", source).get("path")
    return Path(local) if local else None


def _symbol_text(symbol) -> str:
    from qgis.core import QgsSymbolLayerUtils
    try:
        return QgsSymbolLayerUtils.symbolProperties(symbol)
    except Exception:                            # never let a fingerprint stop a picture
        return repr(symbol)


def _interp_signature(interpretation) -> str:
    """A fingerprint of the interpretation a picture paints: its pieces in drawing order,
    their names, symbols (the 2D style) and the attributes that drive them."""
    if not interpretation:
        return ""
    pieces, features, symbols = interpretation[:3]
    h = hashlib.sha1(usedforsecurity=False)
    if len(interpretation) > 4 and interpretation[4]:       # the pieces drawn paler
        h.update(repr(sorted(interpretation[4])).encode())
    for piece in pieces:
        feat = features.get(piece.feature_id)
        h.update(repr((piece.id, piece.kind, [(float(s), float(z)) for s, z in piece.vertices],
                       None if feat is None else feat.name)).encode())
        entry = symbols.get(piece.id)
        if entry is None:
            continue
        symbol, feature = entry if isinstance(entry, tuple) else (entry, None)
        h.update(_symbol_text(symbol).encode())
        if feature is not None:
            h.update(repr(feature.attributes()).encode())
    return h.hexdigest()


def _picture_signature(layers, profile, topo, interpretation=None, gap: float = 0.0,
                       place=None, level: int = 0, signatures=None) -> str:
    """A short stable fingerprint of what a profile's picture shows: everything the section
    draws of its models (in their order) and, when painted in, the interpretation; where it
    hangs when that is not the profile's line (``place``, a ``PlaceLine``); and its
    ``level`` (``picture.budget_level``) when that makes it coarser: a picture the level
    leaves as it is keeps its file, at level 0 the one it always had. ``signatures``: the
    layers' ``_layer_signature`` when worked out already."""
    from ..section import picture
    h = hashlib.sha1(usedforsecurity=False)
    for i, section_layer in enumerate(layers):
        style = section_layer.style
        h.update((signatures[i] if signatures is not None
                  else _layer_signature(section_layer, profile, topo)).encode())
        h.update(repr((section_layer.dataset.id, style.mode, style.contour_step,
                       tuple(style.contour_major), tuple(style.contour_minor),
                       style.opacity) + _contour_look(style)).encode())
    h.update(repr((picture.PX_PER_M, picture.MAX_PIXELS, picture.LABEL_SHARE,
                   picture.LENGTH_SHARE, 2, round(gap, 6))).encode())
    h.update(_interp_signature(interpretation).encode())
    if place is not None:
        h.update(place.signature())
    if picture.coarser_at(layers, topo, interpretation, level):
        h.update(repr(("level", int(level))).encode())
    return h.hexdigest()[:10]


def _png(image) -> bytes:
    from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG", 50)              # quicker than the default, about as small
    buffer.close()
    return bytes(data)


def ecef_transform(crs_authid: str, transform_context):
    """The transform from the store's CRS to the earth-centred one of 3D tiles (EPSG:4978).
    Made on the main thread only: when the first transform of a QGIS session that involves
    EPSG:4978 is made in another thread, the main thread gets invalid ones from then on
    (QGIS 4.2), and the 3D view can no longer place any tiles."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform
    return QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs_authid),
                                  QgsCoordinateReferenceSystem("EPSG:4978"),
                                  transform_context)


def _write_picture(path: Path, crs_authid: str, transform_context, profile, layers, topo,
                   interpretation=None, gap: float | None = None, base=None,
                   to_ecef=None, place=None, level: int = 0) -> bool:
    """The profile's section picture of ``layers`` (bottom first; with ``interpretation``
    over them) as a tileset at ``path`` (and its glTF beside it), each face ``gap`` back from
    the plane, on the colour ``base``; False when nothing is painted. The plane follows the
    profile's line, or ``place`` (a ``PlaceLine``: the way of the channel pictured). Runs in
    any thread when given copies and ``to_ecef`` (``ecef_transform``, made on the main
    thread): a "Preparing 3D" task paints the pictures. ``level``: the picture's share of
    the pixels all pictures shown have together (``picture.budget_level``)."""
    from qgis.core import QgsCoordinateTransform, QgsVector3D

    from ..core.tiles3d import enu_axes, glb, tileset
    from ..core.view3d import bend_chainages, curtain_gap, left_normals, picture_strip
    from ..section.picture import level_pixels, section_pictures
    bends = bend_chainages(profile.chainage) if place is None else place.bends
    gap = gap or curtain_gap(profile.chainage.length)
    raw = []
    for pic in section_pictures(layers, topo, interpretation, base, level_pixels(level)):
        if not pic.alpha.any():
            continue
        sz, tris = picture_strip(pic.alpha, pic.s0, pic.s1, pic.z0, pic.z1, bends, step=0.5)
        # two faces, as for the cells: the strip's triangles face the right of the line and
        # stand ``gap`` to its left; their reversed copy faces left and stands to the right
        n = len(sz)
        raw.append((np.vstack([sz, sz]), np.vstack([tris, tris[:, ::-1] + n]),
                    _png(pic.image), n))
    if not raw:
        return False
    sz = np.vstack([r[0] for r in raw])
    if place is None:
        xy = np.atleast_2d(profile.chainage.to_xy(sz[:, 0])).reshape(-1, 2)
        side = left_normals(profile.chainage, sz[:, 0]) * gap
    else:
        xy = np.atleast_2d(place.to_xy(sz[:, 0])).reshape(-1, 2).astype(float)
        side = place.left(sz[:, 0]) * gap
    first = np.concatenate([np.r_[np.ones(r[3]), -np.ones(r[3])] for r in raw])
    xy = xy + side * first[:, None]
    if to_ecef is None:
        to_ecef = ecef_transform(crs_authid, transform_context)
    else:
        to_ecef = QgsCoordinateTransform(to_ecef)       # this thread's own copy
    ecef = np.array([[q.x(), q.y(), q.z()] for q in
                     (to_ecef.transform(QgsVector3D(float(x), float(y), float(z)))
                      for (x, y), z in zip(xy, sz[:, 1]))])
    origin = ecef.mean(axis=0)
    east, north, up = enu_axes(origin)
    local = ecef - origin
    enu = np.column_stack([local @ east, local @ north, local @ up])
    gltf = np.column_stack([enu[:, 0], enu[:, 2], -enu[:, 1]])          # glTF is y-up
    pieces, start = [], 0
    for psz, tris, png, _n in raw:
        end = start + len(psz)
        pieces.append((gltf[start:end], psz[:, 2:4], tris, png))
        start = end
    lo, hi = enu.min(axis=0), enu.max(axis=0)
    path.parent.mkdir(parents=True, exist_ok=True)
    model = path.with_suffix(".glb")
    for target, data in ((model, glb(pieces)),
                         (path, json.dumps(tileset(model.name, east, north, up, origin,
                                                   (lo + hi) / 2,
                                                   np.maximum((hi - lo) / 2, 0.5)),
                                           indent=1).encode())):
        part = target.with_name(target.name + ".part")
        part.write_bytes(data)
        part.replace(target)
    return True


def _busy(work, *args):
    """``work(*args)`` under a busy cursor: painting a picture takes a moment."""
    from qgis.PyQt.QtGui import QGuiApplication
    QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        return work(*args)
    finally:
        QGuiApplication.restoreOverrideCursor()


def _new_picture(project: QgsProject, path: Path, name: str, profile_id: str):
    from qgis.core import QgsTiledSceneLayer
    layer = QgsTiledSceneLayer(_picture_source(path), name, "cesiumtiles")
    layer.setCustomProperty(_FLAG, "picture")
    layer.setCustomProperty(_GIVEN_NAME, name)
    layer.setCustomProperty(_PROFILE, profile_id)
    # kept out of the 2D map, which would decode the picture on every redraw (QGIS's 3D
    # view does not look at scale ranges); the user may switch it on again, it stays theirs
    layer.setScaleBasedVisibility(True)
    layer.setMinimumScale(PICTURE_2D_SCALE)
    try:
        from qgis._3d import QgsTiledSceneLayer3DRenderer
        layer.setRenderer3D(QgsTiledSceneLayer3DRenderer())
    except ImportError:                             # a QGIS built without 3D
        pass
    project.addMapLayer(layer, False)
    _subgroup(project, PICTURES_GROUP).addLayer(layer)
    return layer


def _follow_name(layer, name: str) -> None:
    """The layer takes ``name`` (its profile's, renamed) unless the user renamed it: only a
    name the plugin gave follows (one made before it was noted counts as given)."""
    given = layer.customProperty(_GIVEN_NAME)
    if given is not None and layer.name() != given:
        return                                      # the user's own name
    if layer.name() != name:
        layer.setName(name)
    if given != name:
        layer.setCustomProperty(_GIVEN_NAME, name)


def _drop_picture(project, layer) -> None:
    path = _picture_file(layer)
    if path is not None:
        _let_go(path)
    project.removeMapLayer(layer.id())


def _interpretation(provider, profile_id: str):
    """(pieces, features, symbols) of the interpretation the section draws on the profile
    (the version it shows; a compared version and crossing marks stay out), or None. On a
    profile of an array radar with pieces drawn on other channels than the one shown, two
    more: None (no compared version) and the ids of those pieces, drawn paler as in the
    section (``interp_render.draw_interpretation``)."""
    memo = _refill
    key = None if memo is None else _answers_key(provider, profile_id)
    if key is not None and key in memo.setdefault("interp", {}):
        return memo["interp"][key]
    answer = _interpretation_now(provider, profile_id)
    after = None if key is None else _answers_key(provider, profile_id)
    if after is not None and after[:3] == key[:3]:  # no change told meanwhile (the context
        memo["interp"][after] = answer          # may have been gathered): the same for the
    return answer                               # fill as for preparing


def _interpretation_now(provider, profile_id: str):
    try:
        snap = provider.snapshot(profile_id)
    except Exception as exc:
        _log(f"3D view: the interpretation of a section picture could not be gathered: {exc}")
        return None
    if not snap.interpretation:
        return None
    pale = snap.pale_pieces()
    if pale:
        return snap.interpretation, snap.interp_features, snap.interp_symbols, None, pale
    return snap.interpretation, snap.interp_features, snap.interp_symbols


def _section_order(provider, profile_id: str, layers: list) -> list:
    """``layers`` in the order the section draws them (bottom first)."""
    try:
        order = {la.dataset.id: i for i, la in enumerate(provider.layers(profile_id))}
    except Exception:
        return layers
    return sorted(layers, key=lambda la: order.get(la.dataset.id, len(order)))


def picture_plan(store, provider, profile, layers, topo, interpretation: bool, gap,
                 level: int = 0):
    """What a profile's section picture of ``layers`` needs: (its layers in the section's
    order, the interpretation or None, its gap, its file, where it hangs when not on the
    line: ``picture_place``). The same plan gives the same file, so a picture painted
    beforehand (``view3d_prepare``) is picked up by the fill. ``level``: ``picture_level``
    of all the pictures shown."""
    return _picture_plan(store, provider, profile, layers, topo, interpretation, gap,
                         level)[:5]


def _picture_plan(store, provider, profile, layers, topo, interpretation: bool, gap,
                  level: int = 0):
    """``picture_plan`` and the picture's parts: dataset id -> ``_layer_signature``."""
    from ..core.view3d import curtain_gap
    layers = _section_order(provider, profile.id, layers)
    interp = _interpretation(provider, profile.id) if interpretation else None
    gap = gap or curtain_gap(profile.chainage.length)
    place = picture_place(provider, profile, layers)
    signatures = [_layer_signature(la, profile, topo) for la in layers]
    signature = _picture_signature(layers, profile, topo, interp, gap, place, level,
                                   signatures)
    path = cloud_folder(store) / f"{profile.id}-{signature}.json"
    parts = {la.dataset.id: s for la, s in zip(layers, signatures)}
    return layers, interp, gap, path, place, parts


def picture_level(count: int) -> int:
    """How coarse each of ``count`` section pictures is drawn so that all of them together
    stay within the 3D view's memory (``section.picture.budget_level``; 0: full detail)."""
    from ..section.picture import budget_level
    return budget_level(count)


def pictured_by_profile(provider, gathered, choice) -> dict:
    """profile id -> (profile, its shown models to picture, its picture's gap)."""
    look = {d.id: choice.look_for(d) for _p, d, _la in gathered}
    cells = [(p, d, la) for p, d, la in gathered
             if look[d.id] == "section" and _shown(la) and _as_cells(la)]
    pictured = [(p, d, la) for p, d, la in gathered if look[d.id] == "picture" and _pictured(la)]
    _cell_gaps, gaps = _stack_gaps(provider, cells, pictured)
    out: dict = {}
    for profile, _d, section_layer in pictured:
        out.setdefault(profile.id, [profile, [], gaps.get(profile.id)])[1].append(section_layer)
    return {pid: tuple(v) for pid, v in out.items()}


def _sync_pictures(store, provider, project, chosen, interpretation: bool, may_create, retry,
                   topo_of, gaps: dict, planned: set, looks: _Looks | None = None) -> dict:
    """One section picture per profile of the ``chosen`` models (shown ones), all of them in
    it as the section stacks them; with ``interpretation``, the profile's interpretation
    painted over them; ``gaps[profile id]`` back from the plane. By profile id. ``planned``
    is filled with the file of every picture wanted, also of one that is not shown. The
    picture of a profile no longer pictured is kept by ``looks`` when it still fits."""
    wanted: dict = {}
    for profile, _d, section_layer in chosen:
        if _pictured(section_layer):
            wanted.setdefault(profile.id, (profile, []))[1].append(section_layer)
    existing = pictures_3d(project)
    for layer in _picture_layers(project):
        pid = layer.customProperty(_PROFILE)
        if pid not in wanted and existing.get(pid) is layer and looks is not None \
                and looks.keep(_picture_file(layer), "picture", pid):
            project.removeMapLayer(layer.id())
        elif pid not in wanted or existing.get(pid) is not layer:
            _drop_picture(project, layer)           # also one saved per model, before 0.14
    level = picture_level(len(wanted))          # many pictures: each coarser, not more memory
    out = {}
    for pid, (profile, layers) in wanted.items():
        layer = existing.get(pid)
        allowed = may_create(f"picture:{pid}")
        if layer is None and not allowed:       # e.g. the user removed it
            # its painted files stay: the preparation would only paint them again
            planned.update(cloud_folder(store).glob(f"{pid}-*.json"))
            continue
        if layer is not None:
            _follow_name(layer, profile.name)
        topo = topo_of(pid)
        failed = False
        try:
            layers, interp, gap, path, place, parts = _picture_plan(
                store, provider, profile, layers, topo, interpretation, gaps.get(pid), level)
            planned.add(path)
            ready = path.exists() and path.with_suffix(".glb").exists()
            if layer is not None and layer.isValid() and _picture_file(layer) == path \
                    and ready:
                out[pid] = layer
                if looks is not None:
                    looks.shown(path, "picture", pid, parts)
                continue
            # the same signature always gives the same files: ones already there are reused
            painted = ready or _busy(lambda: _write_picture(
                path, store.crs_authid, project.transformContext(), profile, layers,
                topo, interp, gap, place=place, level=level))
        except Exception as exc:
            _log(f"3D view: the section picture of '{profile.name}' could not be drawn: {exc}")
            painted, failed = False, True
        if not painted:
            if not failed:
                _log(f"3D view: the section picture of '{profile.name}' has nothing to show")
            if layer is not None:
                _drop_picture(project, layer)
            retry(f"picture:{pid}")
            continue
        _stale.difference_update(_companions(path))
        if layer is None:
            layer = _new_picture(project, path, profile.name, pid)
        else:
            old = _picture_file(layer)
            if old is not None:
                _let_go(old)
            layer.setDataSource(_picture_source(path), layer.name(), "cesiumtiles")
            layer.trigger3DUpdate()     # a new source alone leaves the 3D view's old content
        out[pid] = layer
        if looks is not None:
            looks.shown(path, "picture", pid, parts)
    _drop_empty_group(project, PICTURES_GROUP)
    return out


def forget_shown(project: QgsProject) -> None:
    """Start afresh for a newly opened store: QGIS reuses its project object, so what the
    last project showed must not count as "before" (it would add layers by itself)."""
    project.setProperty(_NEEDS, None)


def contour_signature(profile, dataset, section_layer, topo) -> tuple:
    """What a model's 3D contour lines depend on."""
    style = section_layer.style
    return (_cloud_signature(section_layer, profile, topo), style.contour_step,
            tuple(style.contour_major), tuple(style.contour_minor), profile.name, dataset.name
            ) + _contour_look(style)


def _contour_look(style) -> tuple:
    """A picked contour colour and width (nothing when there is none: older signatures
    stay the same)."""
    if style.contour_colour is None and style.contour_width is None:
        return ()
    return (style.contour_colour, style.contour_width)


def contours_path(store, dataset_id: str, signature: tuple) -> Path:
    """Where a model's 3D contour lines are kept: ``<dataset id>-<hash>.contours.npz``."""
    digest = hashlib.sha1(repr(signature).encode("utf-8", "replace"), usedforsecurity=False).hexdigest()[:10]
    return cloud_folder(store) / f"{dataset_id}-{digest}.contours.npz"


def _contour_rows(path: Path, profile, dataset, section_layer, topo) -> list:
    """(level, xyz) of the model's 3D contour lines, kept at ``path`` so a project opened
    again is not re-gridded."""
    from ..core.gridding import contour_levels
    from ..core.view3d import field_contours
    rows = _load_contours(path)
    if rows is not None:
        return rows
    style = section_layer.style
    grid, scale = _field(section_layer, topo)
    levels = [v for v, _major in contour_levels(scale, style.contour_step,
                                                style.contour_major, style.contour_minor)]
    rows = [(float(level), np.asarray(xyz, dtype=float))
            for level, xyz in field_contours(grid, profile.chainage, scale, levels)]
    _save_contours(path, rows, dataset.id)
    return rows


def _load_contours(path: Path) -> list | None:
    try:
        with np.load(path, allow_pickle=False) as data:
            levels, ends, xyz = data["levels"], data["ends"], data["xyz"]
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
        return None
    from ..core.cache_use import note_use
    note_use(path)                              # for a cache limit: used just now
    starts = np.concatenate([[0], ends[:-1]]).astype(int)
    return [(float(v), xyz[a:b]) for v, a, b in zip(levels, starts, ends.astype(int))]


def _save_contours(path: Path, rows: list, dataset_id: str) -> None:
    """Keep ``rows`` at ``path`` and drop the dataset's older contour files (never raises)."""
    levels = np.array([v for v, _xyz in rows], dtype=float)
    ends = np.cumsum([len(xyz) for _v, xyz in rows]).astype(np.int64)
    xyz = np.concatenate([xyz for _v, xyz in rows]) if rows else np.zeros((0, 3))
    from ..core.read_cache import _temporary
    tmp = _temporary(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "wb") as f:
            np.savez(f, levels=levels, ends=ends, xyz=xyz)
        os.replace(tmp, path)
        for old in path.parent.glob(f"{dataset_id}-*.contours.npz"):
            if old != path:
                old.unlink(missing_ok=True)
    except OSError:
        pass


def _contour_features(layer, store, profile, dataset, section_layer, topo,
                      signature) -> list[QgsFeature]:
    from ..core.colors import ColorScale
    from ..section.display_render import contour_colour
    scale = section_layer.style.scale or ColorScale.auto(section_layer.mesh.values)
    out = []
    path = contours_path(store, dataset.id, signature)
    for level, xyz in _contour_rows(path, profile, dataset, section_layer, topo):
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry(QgsLineString(xyz[:, 0].tolist(), xyz[:, 1].tolist(),
                                                xyz[:, 2].tolist())))
        f.setAttributes([profile.id, profile.name, dataset.id, dataset.name or dataset.id,
                         float(level), contour_colour(section_layer.style, scale, level).name()])
        out.append(f)
    return out


def _sync_contours(store, project, chosen, may_create, topo_of):
    """The contour lines of ``chosen`` (shown models with the section's lines)."""
    # noted only while lines are needed: a model switched to contours later gets its layer
    layer = _layer(store, project, "contours", bool(chosen),
                   may_create("contours") if chosen else False)
    if layer is None:
        return None
    built = _fresh(layer)
    for profile, d, section_layer in chosen:
        style, topo = section_layer.style, topo_of(profile.id)
        signature = contour_signature(profile, d, section_layer, topo)
        if d.id in built and built[d.id][0] == signature:
            continue
        try:
            features = _contour_features(layer, store, profile, d, section_layer, topo,
                                         signature)
        except Exception as exc:
            _log(f"3D view: contours of '{d.name or d.id}' could not be shown: {exc}")
            _drop(layer, built, d.id)
            continue
        old = built[d.id][1] if d.id in built else []
        built[d.id] = (signature, _edit(layer, old, features))
    wanted = {d.id for _p, d, _la in chosen}
    for gone in [i for i in built if i not in wanted]:
        _drop(layer, built, gone)
    return layer


# -- the ground line -------------------------------------------------------------------------
def _ground_rows(store, provider, profile_ids: set, topo_of) -> list[tuple]:
    """(profile, xyz) of the section's ground line of each of ``profile_ids`` with real
    heights."""
    rows = []
    for profile in store.profiles():
        if profile.id not in profile_ids or _is_local(provider, profile.id):
            continue
        line = topo_of(profile.id)
        if line is None:
            continue
        s, z = (np.asarray(a, dtype=float) for a in line)
        ok = np.isfinite(s) & np.isfinite(z)
        if ok.sum() < 2:
            continue
        try:
            xy = np.atleast_2d(profile.chainage.to_xy(s[ok])).reshape(-1, 2)
        except (ValueError, IndexError) as exc:
            _log(f"3D view: the ground line of '{profile.name}' could not be shown: {exc}")
            continue
        rows.append((profile, np.column_stack([xy, z[ok]])))
    return rows


def _sync_ground(store, project, rows, may_create):
    """The ground line of every profile in ``rows`` (``_ground_rows``: those with something
    ticked and real heights), in "Ground in 3D"."""
    layer = _layer(store, project, "ground", bool(rows),
                   may_create("ground") if rows else False)
    if layer is None:
        return None
    signature = [(profile.id, profile.name, xyz.tobytes()) for profile, xyz in rows]
    built = _fresh(layer)
    if built.get("rows") == signature:
        return layer
    features = []
    for profile, xyz in rows:
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry(QgsLineString(xyz[:, 0].tolist(), xyz[:, 1].tolist(),
                                                xyz[:, 2].tolist())))
        f.setAttributes([profile.id, profile.name])
        features.append(f)
    layer.dataProvider().truncate()
    _edit(layer, [], features)
    built["rows"] = signature
    return layer


# -- profile names --------------------------------------------------------------------------
def names_3d(project: QgsProject) -> dict:
    """The profile names in 3D (one annotation layer per profile) by profile id."""
    from qgis.core import QgsAnnotationLayer
    return {layer.customProperty(_PROFILE): layer for layer in project.mapLayers().values()
            if isinstance(layer, QgsAnnotationLayer) and layer.customProperty(_FLAG) == "name"
            and layer.customProperty(_PROFILE)}


def _name_format(store, project):
    """The text format of the map's profile labels (QGIS's default without labels)."""
    from qgis.core import QgsTextFormat

    from .project_actions import store_layers
    profiles = store_layers(store, project).get("profiles")
    try:
        if profiles is not None and profiles.labeling() is not None:
            return QgsTextFormat(profiles.labeling().settings().format())
    except Exception:                               # rule-based or odd labelling: defaults  # nosec B110
        pass
    return QgsTextFormat()


def _new_name(store, project: QgsProject, profile_id: str, name: str, fmt,
              flag: str = "name", group: str = NAMES_GROUP):
    """An annotation layer for one profile's name (or, with ``flag`` and ``group``, other
    texts), drawn in 3D by QGIS's annotation 3D renderer in the map labels' format; kept out
    of the 2D map (the map labels them already)."""
    from qgis.core import QgsAnnotationLayer, QgsCoordinateReferenceSystem
    layer = QgsAnnotationLayer(name, QgsAnnotationLayer.LayerOptions(project.transformContext()))
    layer.setCrs(QgsCoordinateReferenceSystem(store.crs_authid))
    layer.setCustomProperty(_FLAG, flag)
    if profile_id:
        layer.setCustomProperty(_PROFILE, profile_id)
    layer.setScaleBasedVisibility(True)
    layer.setMinimumScale(PICTURE_2D_SCALE)
    try:
        from qgis._3d import QgsAnnotationLayer3DRenderer
        renderer = QgsAnnotationLayer3DRenderer()
        renderer.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
        renderer.setTextFormat(fmt)
        # no callout lines: with the terrain off they run down to height 0 (the user can
        # switch them on in the layer's 3D View properties)
        renderer.setShowCalloutLines(False)
        layer.setRenderer3D(renderer)
    except ImportError:                             # a QGIS built without 3D
        pass
    project.addMapLayer(layer, False)
    _subgroup(project, group).addLayer(layer)
    return layer


def _own_name_item(layer):
    """(id, item) of the plugin's text in a name layer, or (None, None): the item whose id
    the layer keeps (or the only item of a layer made before it kept one)."""
    from qgis.core import QgsAnnotationItem, QgsAnnotationPointTextItem
    items = layer.items()
    own = layer.customProperty(_NAME_ITEM)
    if own is None and len(items) == 1:
        own = next(iter(items))
    item = as_kind(items[own], "pointtext", QgsAnnotationItem,
                   QgsAnnotationPointTextItem) if own in items else None
    return (own, item) if item is not None else (None, None)


def _fill_name(layer, name: str, x: float, y: float, z: float, fmt) -> None:
    """The plugin's text item ``name`` at (x, y), drawn at height ``z``; items the user
    added to the layer stay, and nothing is set that is already so (a text format the user
    gave the 3D view stays)."""
    from qgis.core import QgsAnnotationPointTextItem, QgsPointXY
    own, item = _own_name_item(layer)
    changed = False
    if (item is None or item.text() != name
            or abs(item.point().x() - x) > 1e-6 or abs(item.point().y() - y) > 1e-6):
        new = QgsAnnotationPointTextItem(name, QgsPointXY(x, y))
        new.setFormat(fmt)
        if own is None:
            own = layer.addItem(new)
        else:
            layer.replaceItem(own, new)
        changed = True
    if layer.customProperty(_NAME_ITEM) != own:
        layer.setCustomProperty(_NAME_ITEM, own)
    if layer.name() != name:
        layer.setName(name)
    try:
        from qgis._3d import QgsAnnotationLayer3DRenderer
        from qgis.core import QgsAbstract3DRenderer
    except ImportError:                             # a QGIS built without 3D
        return
    renderer = as_kind(layer.renderer3D(), "annotation", QgsAbstract3DRenderer,
                       QgsAnnotationLayer3DRenderer)
    callouts_settled = bool(layer.customProperty(_CALLOUTS_SET))
    if renderer is not None and (abs(renderer.zOffset() - z) > 1e-6 or not callouts_settled):
        renderer = renderer.clone()
        renderer.setZOffset(z)
        if not callouts_settled:            # once (a layer made before they were off)
            renderer.setShowCalloutLines(False)
        layer.setRenderer3D(renderer)
        handed_over(renderer)
        changed = True
    if not callouts_settled:
        layer.setCustomProperty(_CALLOUTS_SET, True)
    if changed:
        layer.trigger3DUpdate()         # the 3D view reloads an annotation layer only on this


def _remove_texts(project, layer) -> None:
    """Remove an annotation layer of texts in 3D. Emptied and reloaded first: the 3D view
    reloads an annotation layer only when asked to, so the texts of a layer that is just
    removed could stay standing in an open view."""
    layer.clear()
    layer.trigger3DUpdate()
    project.removeMapLayer(layer.id())


def _sync_names(store, project, rows, may_create) -> dict:
    """Each profile of ``rows`` (``_ground_rows``) with its name a little above the start
    of its ground line, as QGIS draws text annotations in 3D. An annotation layer draws all
    its items at one height, so each profile has its own, in "Profile names in 3D"."""
    replaced = False
    for layer in list(project.mapLayers().values()):
        if isinstance(layer, QgsVectorLayer) and layer.customProperty(_FLAG) == "names":
            _built.pop(layer.id(), None)            # made as lettering before 0.14
            project.removeMapLayer(layer.id())
            replaced = True
    wanted = {profile.id: (profile, xyz) for profile, xyz in rows}
    existing = names_3d(project)
    for pid, layer in existing.items():
        if pid not in wanted:
            _remove_texts(project, layer)
    fmt = _name_format(store, project) if wanted else None
    out = {}
    for pid, (profile, xyz) in wanted.items():
        layer = existing.get(pid)
        allowed = may_create(f"names:{pid}")
        if layer is None and not (allowed or replaced):
            continue                                # e.g. the user removed it
        x, y, z = (float(v) for v in xyz[0])
        height = z + max(NAME_LIFT_M, NAME_LIFT_SHARE * profile.chainage.length)
        if layer is None:
            layer = _new_name(store, project, pid, profile.name, fmt)
        _fill_name(layer, profile.name, x, y, height, fmt)
        out[pid] = layer
    _drop_empty_group(project, NAMES_GROUP)
    return out


def borehole_names_3d(project: QgsProject) -> list:
    """The borehole name layers in 3D (one per collar height step)."""
    from qgis.core import QgsAnnotationLayer
    return [layer for layer in project.mapLayers().values()
            if isinstance(layer, QgsAnnotationLayer) and layer.customProperty(_FLAG) == "bhname"]


def _height_step(z: float) -> float:
    return round(round(z / BOREHOLE_NAME_STEP_M) * BOREHOLE_NAME_STEP_M, 3)


def _set_height(layer, z: float) -> bool:
    """The annotation layer's 3D height; True when it changed."""
    try:
        from qgis._3d import QgsAnnotationLayer3DRenderer
        from qgis.core import QgsAbstract3DRenderer
    except ImportError:                             # a QGIS built without 3D
        return False
    renderer = as_kind(layer.renderer3D(), "annotation", QgsAbstract3DRenderer,
                       QgsAnnotationLayer3DRenderer)
    if renderer is None or abs(renderer.zOffset() - z) <= 1e-6:
        return False
    renderer = renderer.clone()
    renderer.setZOffset(z)
    layer.setRenderer3D(renderer)
    handed_over(renderer)
    return True


def _sync_borehole_names(store, project, names, may_create) -> list:
    """``names`` ((label, x, y, collar height) of the boreholes shown) as texts a little above
    their columns: one annotation layer per collar height step (QGIS draws all of a layer's
    texts at one height), named after its boreholes, in "Borehole names in 3D". The plugin
    owns their texts; a layer the user removed is not made again by itself."""
    from qgis.core import QgsAnnotationPointTextItem, QgsPointXY
    steps: dict = {}
    for label, x, y, z in names:
        steps.setdefault(_height_step(z), []).append((str(label), float(x), float(y)))
    existing = {}
    for layer in borehole_names_3d(project):
        try:
            step = float(layer.customProperty(_HEIGHT))
        except (TypeError, ValueError):
            step = None
        if step not in steps or step in existing:
            _remove_texts(project, layer)
        else:
            existing[step] = layer
    fmt = _name_format(store, project) if steps else None
    out = []
    for step, items in sorted(steps.items()):
        items = sorted(items)
        title = ", ".join(label for label, _x, _y in items)
        title = title if len(title) <= 40 else title[:39] + "…"
        layer = existing.get(step)
        allowed = may_create(f"bhnames:{step:g}")
        if layer is None:
            if not allowed:
                continue                            # e.g. the user removed it
            layer = _new_name(store, project, "", title, fmt, "bhname", BOREHOLE_NAMES_GROUP)
            layer.setCustomProperty(_HEIGHT, step)
        have = sorted((item.text(), item.point().x(), item.point().y())
                      for item in layer.items().values()
                      if isinstance(item, QgsAnnotationPointTextItem))
        changed = False
        if have != items:
            layer.clear()
            for label, x, y in items:
                item = QgsAnnotationPointTextItem(label, QgsPointXY(x, y))
                item.setFormat(fmt)
                layer.addItem(item)
            changed = True
        if layer.name() != title:
            layer.setName(title)
        changed = _set_height(layer, step + BOREHOLE_NAME_LIFT_M) or changed
        if changed:
            layer.trigger3DUpdate()     # the 3D view reloads an annotation layer only on this
        out.append(layer)
    _drop_empty_group(project, BOREHOLE_NAMES_GROUP)
    return out


# -- boreholes ------------------------------------------------------------------------------
def _interval_colour(text: str, symbol) -> tuple:
    """The colour the section draws an interval in: its class's fill, the outline of a
    switched-off class, or the neutral colour of an unstyled text."""
    from ..section.borehole_style import default_symbol
    symbol = symbol if symbol is not None else default_symbol(text)
    first = symbol.symbolLayer(0) if symbol.symbolLayerCount() else None
    colour = symbol.color()
    if first is not None and hasattr(first, "brushStyle") \
            and first.brushStyle() == Qt.BrushStyle.NoBrush and hasattr(first, "strokeColor"):
        colour = first.strokeColor()
    return colour.red(), colour.green(), colour.blue()


def _surface_line(provider, profile_id: str):
    """The section's drawn surface (s, z) of a profile, or None."""
    try:
        surface = provider.surface(profile_id)
    except Exception:
        return None
    return None if surface is None else surface.line


def _surface_at(line, s: float) -> float | None:
    import numpy as np
    if line is None:
        return None
    return float(np.interp(s, line[0], line[1]))


def _borehole_rows(store, provider, project, choice: Choice, notes: dict | None = None,
                   only: str | None = None, seen: set | None = None) -> list[tuple]:
    """(profile id, label, source layer name, ``BoreholeInterval``) of the ticked profiles'
    boreholes and soundings (a sounding: one interval per layer; a column near two profiles
    once, with the first). A local profile shows neither in 3D: its heights mean nothing
    there. ``notes`` (when given) is told what the rows came from besides the section data:
    "layers" (source layer id -> its name), "failed" (a profile could not be gathered),
    "claimed" (profile id -> the columns it holds) and "parts" (profile id -> what its
    soundings coloured by the section's scale take their colours from, ``_colour_part``).
    ``only``: the rows of that profile alone, its columns not among ``seen``."""
    from ..core.context import is_column
    notes = {} if notes is None else notes
    notes.update(layers={}, failed=False, claimed={}, parts={})
    rows, seen = [], set() if seen is None else set(seen)
    for profile in store.profiles():
        if profile.id not in choice.boreholes or _is_local(provider, profile.id):
            continue                                # a local section has no place in 3D
        if only is not None and profile.id != only:
            continue
        try:
            # the columns only: the ties would read the models of every crossing profile
            items = provider.drawn_context(profile.id, ties=False)
        except Exception as exc:
            _log(f"3D view: boreholes of '{profile.name}' could not be gathered: {exc}")
            notes["failed"] = True
            continue
        claimed = notes["claimed"][profile.id] = []
        if items is not None:
            part = _colour_part(provider, profile.id, items)
            if part is not None:
                notes["parts"][profile.id] = part
        line, colours = None, None
        for point in [] if items is None else items.points:
            if not is_column(point):
                continue
            key = _column_key(point)
            if key in seen:
                continue
            seen.add(key)
            claimed.append(key)
            surface = None
            if point.z_top is None:                 # only then is the drawn surface needed
                line = _surface_line(provider, profile.id) if line is None else line
                surface = _surface_at(line, point.s)
            source = project.mapLayer(point.layer_id) if point.layer_id else None
            name = source.name() if source is not None else ""
            if point.layer_id:
                notes["layers"][point.layer_id] = name
            if point.kind == "sounding":
                colours = _sounding_colours(provider, profile.id, items) if colours is None \
                    else colours
                intervals = _sounding_intervals(point, surface, colours)
            else:
                from ..core.view3d import borehole_intervals
                intervals = borehole_intervals(point, surface, _interval_colour)
            for iv in intervals:
                rows.append((profile.id, point.label, name, iv))
    return rows


def _colour_part(provider, profile_id: str, items):
    """What the colours of the profile's soundings coloured by its section's scale depend
    on that a redraw may change: the sounding entries' settings and the scales they take
    (``section_scale``); None when none is coloured so."""
    from ..core.context_settings import SoundingSetting
    from ..section.sounding_draw import section_scale
    entries = sorted({p.entry for p in items.points if p.kind == "sounding"})
    settings = {e: items.sounding_views.get(e) or SoundingSetting("") for e in entries}
    by_section = [e for e in entries if settings[e].colour not in ("own", "style")]
    if not by_section:
        return None
    try:
        layers = provider.layers(profile_id)
    except Exception:                       # as ``_sounding_colours``: no scale to lend
        layers = []
    return (repr(sorted(settings.items())),
            tuple(repr(section_scale(settings[e], layers)) for e in by_section))


def _column_key(point) -> tuple:
    from ..core.context import column_key
    return (point.kind, column_key(point) or (round(point.x or 0, 3), round(point.y or 0, 3),
                                              point.label))


def _sounding_colours(provider, profile_id: str, items):
    """The profile's soundings coloured as its section colours them (``EntryColours``)."""
    from ..section.sounding_draw import EntryColours
    try:
        layers = provider.layers(profile_id)
    except Exception:                       # no models to lend a scale: the layer's style
        layers = []
    return EntryColours(items, layers)


def _sounding_intervals(point, surface, colours) -> list:
    from ..core.view3d import sounding_intervals
    from ..section.sounding_draw import resistivity_text
    colour_of = colours(point.entry)

    def rgb(value: float) -> tuple | None:
        c = colour_of(value)
        return None if c.alpha() == 0 else (c.red(), c.green(), c.blue())
    return sounding_intervals(point, surface, rgb, resistivity_text)


def profiles_with_boreholes(store, provider) -> set:
    """The ids of the store's profiles whose section shows boreholes."""
    return profiles_with_boreholes_of(provider, [p.id for p in store.profiles()])


def profiles_with_boreholes_of(provider, profile_ids) -> set:
    """Those of ``profile_ids`` whose section shows boreholes (a profile whose context cannot
    be gathered just now counts as one that may: it is not left out for a passing
    error)."""
    ids = list(profile_ids)
    try:
        return provider.profiles_showing_boreholes(ids)
    except Exception:                       # cannot tell just now: none is left out
        return set(ids)


def profiles_with_soundings_of(provider, profile_ids, project) -> set:
    """Those of ``profile_ids`` whose section shows soundings and that have a place in 3D
    (not local); none when the project has no sounding entry (nothing is gathered then)."""
    from .context_dialog import read_settings
    ids = list(profile_ids)
    if not read_settings(project).soundings:
        return set()
    try:
        shown = provider.profiles_showing_soundings(ids)
    except Exception:                       # cannot tell just now: none is left out
        shown = set(ids)
    return {pid for pid in shown if not _is_local(provider, pid)}


def _disc(x: float, y: float, z: float, radius: float, sides: int = 16) -> QgsPolygon:
    """A flat round base at height ``z``: extruded upward, a borehole interval's column."""
    a = np.linspace(0.0, 2 * np.pi, sides + 1)
    a[-1] = 0.0                                     # closed exactly
    ring = QgsLineString((x + radius * np.cos(a)).tolist(), (y + radius * np.sin(a)).tolist(),
                         [float(z)] * (sides + 1))
    return QgsPolygon(ring)


def _collars(rows) -> list:
    """(label, x, y, collar height) of each borehole in ``_borehole_rows``' rows, once."""
    out = {}
    for _pid, label, _lid, iv in rows:
        key = (label, round(iv.x, 3), round(iv.y, 3))
        collar = iv.z_top + iv.top
        out[key] = max(out.get(key, collar), collar)
    return [(label, x, y, z) for (label, x, y), z in out.items()]


def _sync_boreholes(store, provider, project, choice: Choice, create: bool, may_create):
    """The columns of the ticked profiles' boreholes in "Boreholes in 3D", and their names
    above them."""
    known = {p.id for p in store.profiles()}
    wanted = bool(choice.boreholes & known)
    old = layers_3d(project).get("boreholes")
    if old is not None and old.geometryType() != QgsWkbTypes.GeometryType.PolygonGeometry:
        _built.pop(old.id(), None)                  # saved while boreholes were lines
        project.removeMapLayer(old.id())
        create = True
    layer = _layer(store, project, "boreholes", wanted, create)
    if layer is None:
        _sync_borehole_names(store, project, [], may_create)
        return None
    radius = (choice.borehole_width or auto_borehole_width(store)) / 2
    built = _fresh(layer)
    hidden = _hidden(store, choice)
    key = _rows_key(store, provider, choice, radius, hidden)
    if key is not None and built.get("rows_key") == key and "rows" in built \
            and all(_layer_name(project, lid) == name
                    for lid, name in built.get("row_layers", {}).items()):
        # nothing the columns are made of has changed since they were built: the section
        # data told no change, the same boreholes are ticked and hidden, the same size
        _sync_borehole_names(store, project, built["collars"], may_create)
        built["hidden"] = hidden
        return layer
    notes: dict = {}
    rows = _borehole_rows(store, provider, project, choice, notes)
    collars = _collars(rows)
    _sync_borehole_names(store, project, collars, may_create)
    signature = [(pid, label, lid, iv) for pid, label, lid, iv in rows] + [radius]
    built["hidden"] = hidden
    built["parts"], built["claimed"] = notes["parts"], notes["claimed"]
    # remembered only when every profile could be gathered (a passing error is tried again)
    # and no change was told meanwhile
    after = _rows_key(store, provider, choice, radius, hidden)
    same = key is not None and after is not None and \
        all(a[2] == b[2] for a, b in zip(key[0], after[0]))
    built["rows_key"] = after if same and not notes["failed"] else None
    built["row_layers"], built["collars"] = notes["layers"], collars
    if built.get("rows") == signature:
        return layer
    features = []
    for pid, label, lid, iv in rows:
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry(_disc(iv.x, iv.y, iv.z_bottom, radius)))
        f.setAttributes([pid, label, lid, iv.top, iv.bottom, iv.text, QColor(*iv.rgb).name(),
                         float(iv.z_top - iv.z_bottom)])
        features.append(f)
    layer.dataProvider().truncate()
    fids = _edit(layer, [], features)
    built["rows"] = signature
    built["fids"] = fids if len(fids) == len(rows) else None
    return layer


def _recolour_boreholes(store, provider, project, choice: Choice, layer) -> bool:
    """A redraw: the soundings coloured by their section's scale take the scale it has now
    (only the profiles whose scale changed are gathered again, and only the colours of
    their columns change). False when that is not enough (hidden boreholes, other sounding
    settings, columns that differ in more than colour): the boreholes are refilled then."""
    built = _built.get(layer.id(), {})
    if built.get("hidden") != _hidden(store, choice):
        return False
    parts = built.get("parts") or {}
    changed = {}
    for pid, part in parts.items():
        try:
            items = provider.drawn_context(pid, ties=False)
        except Exception:
            return False
        now = None if items is None else _colour_part(provider, pid, items)
        if now != part:
            if now is None or now[0] != part[0]:    # other settings: more than colours
                return False
            changed[pid] = now
    if not changed:
        return True
    rows, fids, claimed = built.get("rows"), built.get("fids"), built.get("claimed") or {}
    if rows is None or fids is None:
        return False
    field = layer.fields().indexOf("color")
    values: dict = {}
    for pid in changed:
        others = {k for p, keys in claimed.items() if p != pid for k in keys}
        notes: dict = {}
        new = _borehole_rows(store, provider, project, choice, notes, only=pid, seen=others)
        span = [i for i, row in enumerate(rows[:-1]) if row[0] == pid]
        if notes["failed"] or len(new) != len(span) or any(
                rows[i][:3] != row[:3]
                or replace(rows[i][3], rgb=row[3].rgb) != row[3] for i, row in zip(span, new)):
            return False
        for i, row in zip(span, new):
            if rows[i][3].rgb != row[3].rgb:
                values[fids[i]] = {field: QColor(*row[3].rgb).name()}
            rows[i] = row
        parts[pid] = changed[pid]
    if values:
        layer.dataProvider().changeAttributeValues(values)
        _updated(layer)
    return True


def _rows_key(store, provider, choice: Choice, radius: float, hidden: tuple):
    """What the borehole columns depend on besides the section data: the provider's change
    count and whether each ticked profile's context is still the one gathered
    (``answers_key``: a context dropped and gathered anew counts as changed); None when the
    provider cannot say."""
    states = tuple(_answers_key(provider, pid) for pid in sorted(choice.boreholes))
    if any(state is None for state in states):
        return None
    return (states, tuple(p.id for p in store.profiles()), radius, hidden)


def _layer_name(project, layer_id: str) -> str:
    layer = project.mapLayer(layer_id)
    return layer.name() if layer is not None else ""


def _hidden(store, choice: Choice) -> tuple:
    """The boreholes hidden in the ticked profiles' sections (what a redraw may change)."""
    out = []
    for pid in sorted(choice.boreholes):
        try:
            out.append((pid, tuple(sorted(store.hidden_boreholes(pid)))))
        except Exception:  # nosec B112
            continue
    return tuple(out)


def shown_summary(layers: dict) -> str:
    """What ``sync`` put into 3D, in words: "1 234 model cells, 2 point clouds, …"."""
    from qgis.PyQt.QtCore import QLocale
    loc, parts = QLocale(), []

    def count(n: int, one: str, many: str) -> None:
        if n:                                   # "0 borehole intervals" says nothing
            parts.append(f"{loc.toString(n)} {one if n == 1 else many}")
    if "models" in layers:
        count(layers["models"].featureCount(), "model cell", "model cells")
    count(len(layers.get("clouds") or ()), "point cloud", "point clouds")
    if "contours" in layers:
        count(layers["contours"].featureCount(), "contour line", "contour lines")
    count(len(layers.get("pictures") or ()), "section picture", "section pictures")
    if "boreholes" in layers:
        count(layers["boreholes"].featureCount(), "borehole interval", "borehole intervals")
    if "ground" in layers:
        count(layers["ground"].featureCount(), "ground line", "ground lines")
    if not parts:
        return "nothing that could be built"
    return ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]


def shown_box(store, provider, project: QgsProject) -> tuple | None:
    """(xmin, ymin, xmax, ymax, zmin, zmax) in the store's CRS of what the project's choice
    shows in 3D: the ticked models under their profile lines (in any look) and the borehole
    columns; ``None`` when nothing is shown. From the models themselves, as a section
    picture's own extent is in the earth frame and a fresh point cloud has no heights yet."""
    with one_refill(), store.reading():         # one open store for its questions
        return _shown_box(store, provider, project)


def _shown_box(store, provider, project: QgsProject) -> tuple | None:
    from ..section.data import layer_bounds
    xs, ys, zs = [], [], []
    for profile, _d, section_layer in _gather(store, provider, read_choice(project)):
        bounds = layer_bounds(section_layer) if _pictured(section_layer) else None
        if bounds is None:
            continue
        try:
            s0, s1, z0, z1 = bounds
            line = profile.chainage
            bends = line.xy
            along = line.project(bends)[0]
            xy = np.vstack([line.to_xy(np.linspace(s0, s1, 65)),
                            bends[(along > s0) & (along < s1)]])
        except (ValueError, IndexError, AttributeError):
            continue
        xs += [float(xy[:, 0].min()), float(xy[:, 0].max())]
        ys += [float(xy[:, 1].min()), float(xy[:, 1].max())]
        zs += [z0, z1]
    layer = layers_3d(project).get("boreholes")
    if layer is not None and layer.featureCount() > 0:
        box = layer.extent3D()
        x, y, z = ((box.xMinimum(), box.xMaximum()), (box.yMinimum(), box.yMaximum()),
                   (box.zMinimum(), box.zMaximum()))
        if np.isfinite(x + y + z).all():
            xs, ys, zs = xs + list(x), ys + list(y), zs + list(z)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys), min(zs), max(zs)


def prune(store, project: QgsProject) -> None:
    """Take out what ``sync`` would take out because its model or profile is no longer
    chosen or no longer there, without building or writing anything: with no 3D view open,
    a deleted model's cloud (drawn in 2D too), picture and cells, or a deleted profile's
    name, ground line and boreholes, must not stay in the Layers panel and the saved project.
    Everything else waits for a 3D view (``sync``)."""
    choice = read_choice(project)
    with store.reading():                       # one open store for its questions
        chosen = _chosen_models(store, choice)
        profiles = {p.id for p in store.profiles()}
    models = {d.id for _p, d in chosen}
    pictured = {p.id for p, d in chosen if choice.look_for(d) == "picture"}
    as_picture = {d.id for _p, d in chosen if choice.look_for(d) == "picture"}
    columns = set(choice.boreholes) & profiles
    ticked = {p.id for p, _d in chosen} | columns
    for dataset_id, layer in clouds_3d(project).items():
        if dataset_id not in models or dataset_id in as_picture:
            _drop_cloud(project, layer)
    for layer in _picture_layers(project):
        if layer.customProperty(_PROFILE) not in pictured:
            _drop_picture(project, layer)
    for profile_id, layer in names_3d(project).items():
        if profile_id not in ticked:
            project.removeMapLayer(layer.id())
    if not columns:                             # which ones stay waits for a sync
        for layer in borehole_names_3d(project):
            project.removeMapLayer(layer.id())
    shared = layers_3d(project)
    for kind, key, keep in (("models", "dataset_id", models), ("contours", "dataset_id", models),
                            ("ground", "profile_id", ticked), ("boreholes", "profile_id", columns)):
        if kind in shared:
            _prune_features(project, shared[kind], key, keep)
    for group in (SMOOTH_GROUP, PICTURES_GROUP, NAMES_GROUP, BOREHOLE_NAMES_GROUP,
                  VIEW3D_GROUP):
        _drop_empty_group(project, group)
    in_use = {Path(la.source()) for la in clouds_3d(project).values()}
    in_use |= {f for f in map(_picture_file, pictures_3d(project).values()) if f is not None}
    looks = _Looks(store)                       # nothing read: only what is gone is told
    with store.reading():
        looks.check(store, in_use)
    looks.save()
    _delete_stale(set().union(*(_companions(f) for f in in_use)) if in_use else set())


def _prune_features(project, layer, key: str, keep: set) -> None:
    """``prune`` for a shared 3D layer: the features whose ``key`` is not in ``keep`` go
    (and the layer, when nothing is kept), and so does their part of the build record."""
    if not keep:
        _built.pop(layer.id(), None)
        project.removeMapLayer(layer.id())
        return
    gone = [f.id() for f in layer.dataProvider().getFeatures() if f[key] not in keep]
    if not gone:
        return
    _edit(layer, gone, [])
    built = _built.get(layer.id(), {})
    built.pop("rows", None)                     # the ground lines' or boreholes' rows
    for dataset_id in [k for k in built if k not in ("hidden",) and k not in keep]:
        built.pop(dataset_id)


def sync(store, provider, project: QgsProject, create: bool = False,
         boreholes: bool = True) -> dict:
    """Fill the 3D layers for the project's choice, each model in its representation: as
    its section draws it (cells in "Models in 3D", a smooth one as a point cloud of its own,
    contours in "Contours in 3D"), as a point cloud, or in its profile's section picture
    (``out["clouds"]``: dataset id -> cloud layer; ``out["pictures"]``: profile id ->
    picture layer), with the ground line of every profile that shows something. A layer is
    created when
    ``create`` (the user asked) or when a model's mode newly needs it, never just because the
    project was opened; it is removed when nothing needs it any more. Ids that no longer
    exist are ignored; a model that cannot be read is left out (and logged). Without
    ``boreholes`` (only a section style changed) the borehole layer is left as it is, but
    for soundings coloured by their section's scale (``sounding_colours``). Cells are built
    without asking: the question before cells that need much of the free memory belongs to
    Show in 3D's Apply and OK (``plugin._cells_fit``, ``view3d_prepare.cells_too_big``)."""
    with one_refill(), store.reading():         # one open store for all its questions
        return _sync(store, provider, project, create, boreholes)


def _sync(store, provider, project: QgsProject, create: bool, boreholes: bool) -> dict:
    choice = read_choice(project)
    gathered = _gather(store, provider, choice)
    _settle_groups(project)
    before = project.property(_NEEDS)
    needs: set[str] = set()
    try:
        text = project.readEntry(SCOPE, ENTRY_MADE, "")[0]
        made = set(json.loads(text)) if text else None
    except (TypeError, ValueError):
        made = None
    known = (made or set()) | _made_now(project)

    def may_create(kind: str) -> bool:
        needs.add(kind)
        # a kind this project never had (one added by an update) comes by itself; a project
        # without the record (made before it) waits for OK, as it always did
        base = kind.split(":")[0]
        new_kind = made is not None and base in _MADE_KINDS and base not in known
        return create or new_kind or (before is not None and kind not in before.split("\n"))

    topos: dict = {}

    def topo_of(profile_id: str):
        if profile_id not in topos:
            topos[profile_id] = _surface_line(provider, profile_id)
        return topos[profile_id]

    out = {}
    looks = _Looks(store, gathered, topo_of)
    look = {d.id: choice.look_for(d) for _p, d, _la in gathered}
    cells = [(p, d, la) for p, d, la in gathered
             if look[d.id] == "section" and (not _shown(la) or _as_cells(la))]
    smooth = [(p, d, la) for p, d, la in gathered if _shown(la) and (
        look[d.id] == "cloud" or (look[d.id] == "section" and la.style.mode in _SMOOTH))]
    lines = [(p, d, la) for p, d, la in gathered
             if _shown(la) and look[d.id] != "picture" and la.style.mode in _LINES]
    pictured = [(p, d, la) for p, d, la in gathered if look[d.id] == "picture"]
    cell_gaps, picture_gaps = _stack_gaps(provider, [c for c in cells if _shown(c[2])],
                                          [c for c in pictured if _pictured(c[2])])
    models = _sync_models(store, project, cells, may_create("models") if cells else create,
                          cell_gaps)
    if models is not None:
        out["models"] = models
    clouds = _sync_clouds(store, provider, project, smooth, may_create, needs.discard,
                          topo_of, looks)
    if clouds:
        out["clouds"] = clouds
    contours = _sync_contours(store, project, lines, may_create, topo_of)
    if contours is not None:
        out["contours"] = contours
    planned: set = set()
    pictures = _sync_pictures(store, provider, project, pictured, choice.interpretation,
                              may_create, needs.discard, topo_of, picture_gaps, planned,
                              looks)
    if pictures:
        out["pictures"] = pictures
    ticked = {p.id for p, _d, _la in gathered} | set(choice.boreholes)
    rows = _ground_rows(store, provider, ticked, topo_of)
    ground = _sync_ground(store, project, rows, may_create)
    if ground is not None:
        out["ground"] = ground
    names = _sync_names(store, project, rows, may_create)
    if names:
        out["names"] = names
    in_use = {Path(la.source()) for la in clouds_3d(project).values()}
    in_use |= {f for f in map(_picture_file, pictures_3d(project).values()) if f is not None}
    looks.check(store, in_use)
    looks.save()
    _delete_stale(set().union(*(_companions(f) for f in in_use)) if in_use else set())
    _sweep_pictures(cloud_folder(store), in_use | planned | looks.kept_paths())
    layer = layers_3d(project).get("boreholes")
    if not boreholes and layer is not None:
        # a redraw: of the boreholes, only hiding or showing one in a section can change,
        # and the colours of soundings coloured by their section's scale
        boreholes = not _recolour_boreholes(store, provider, project, choice, layer)
    if boreholes or layer is None:
        layer = _sync_boreholes(store, provider, project, choice, create, may_create)
    elif before is not None:    # a redraw: the borehole names stay as the last sync left them
        needs.update(k for k in before.split("\n") if k.startswith("bhnames:"))
    if layer is not None:
        out["boreholes"] = layer
    project.setProperty(_NEEDS, "\n".join(sorted(needs)))
    now = known | _made_now(project)
    # noted once Show in 3D was used (OK, or a layer of the plugin's): a project that never
    # used it stays unmodified
    if now != made and (create or now):
        project.writeEntry(SCOPE, ENTRY_MADE, json.dumps(sorted(now)))
    _drop_empty_group(project, VIEW3D_GROUP)
    return out


def _made_now(project: QgsProject) -> set:
    """The kinds of 3D layer the project holds now (for the "made" record)."""
    return (set(layers_3d(project)) | ({"names"} if names_3d(project) else set())
            | ({"bhnames"} if borehole_names_3d(project) else set()))
