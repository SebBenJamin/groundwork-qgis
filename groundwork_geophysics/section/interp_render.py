"""Interpretation pieces drawn on the section with their QGIS layer symbols.

Symbols are resolved on the main thread (``piece_symbols``) from the derived layers' renderers
and travel in the snapshot as clones, so the map, the section and later the plates share one
style. Letters are drawn at ``label_point`` in the symbol's colour.
"""
from __future__ import annotations

from qgis.core import (Qgis, QgsFeature, QgsField, QgsFields, QgsFillSymbol, QgsLineSymbol,
                       QgsMarkerSymbol, QgsRenderContext, QgsSymbol)
from qgis.PyQt.QtCore import QMetaType, QPointF
from qgis.PyQt.QtGui import QColor, QFont, QPen, QPolygonF

from ..core.interpretation import label_point

LETTER_SIZE_MM = 3.5
LAYER_BY_KIND = {"polygon": "interp_polygons_3d", "line": "interp_lines_3d",
                 "point": "interp_points_3d"}
_DEFAULT = {"polygon": QgsFillSymbol, "line": QgsLineSymbol, "point": QgsMarkerSymbol}


def _feature_for(fields, feat, piece=None) -> QgsFeature:
    f = QgsFeature(fields)
    if piece is not None:
        for name, value in (("feature_id", piece.feature_id), ("piece_id", piece.id),
                            ("profile_id", piece.profile_id), ("version_id", piece.version_id)):
            if fields.indexOf(name) >= 0:
                f[name] = value
    if feat is not None:
        for name in ("type", "name", "confidence", "note", "author"):
            if fields.indexOf(name) >= 0:
                f[name] = getattr(feat, name)
        for k, v in feat.extra.items():
            if fields.indexOf(k) >= 0:
                f[k] = v
    return f


def _fallback(kind: str):
    """A symbol that never hides the model: an outline without fill for polygons."""
    if kind == "polygon":
        return QgsFillSymbol.createSimple({"style": "no", "outline_style": "solid"})
    return _DEFAULT[kind].createSimple({})


def piece_symbols(pieces, features, layers: dict, twins: dict | None = None) -> dict:
    """piece id -> (cloned QgsSymbol, QgsFeature with the layer's fields) from the derived
    layer's renderer (main thread only); the feature drives data-defined properties.
    ``twins`` maps a frozen version's feature id to the current version's feature with the
    same name and type: frozen copies have new ids, and the layer style is keyed by id."""
    out = {}
    twins = twins or {}
    for p in pieces:
        layer = layers.get(LAYER_BY_KIND[p.kind])
        sym = None
        qf = _feature_for(layer.fields(), features.get(p.feature_id), p) \
            if layer is not None else QgsFeature()
        if layer is not None and layer.renderer() is not None:
            look_up = QgsFeature(qf)
            twin = twins.get(p.feature_id)
            if twin and layer.fields().indexOf("feature_id") >= 0:
                look_up["feature_id"] = twin
            rc = QgsRenderContext()
            renderer = layer.renderer().clone()
            renderer.startRender(rc, layer.fields())
            try:
                syms = renderer.symbolsForFeature(look_up, rc)
                sym = syms[0].clone() if syms else None
            finally:
                renderer.stopRender(rc)
        out[p.id] = (sym or _fallback(p.kind), QgsFeature(qf))
    return out


#: why a piece is not drawn: what the user switched off in QGIS's Layers panel
OFF_LAYER = "the layer '{layer}' is switched off in the Layers panel"
OFF_GROUP = "the group '{group}' is switched off in the Layers panel"
OFF_SYMBOL = "the symbol '{symbol}' of the layer '{layer}' is switched off in the Layers panel"
#: the end of the names of the interpretation layers with heights ("Interpretation lines
#: (3D)"), which tells them from the footprints on the map; left out where a sentence names
#: the layer: the section draws with these layers, so they are the ones to tick
_3D_MARK = " (3D)"


def shown_layer_name(name: str) -> str:
    """A layer's name as a message says it: "Interpretation lines (3D)" is "Interpretation
    lines" (the only layer of that name the user sees besides the footprints)."""
    return name[:-len(_3D_MARK)] if name.endswith(_3D_MARK) else name


def _switched_off_node(layer, root) -> str | None:
    """Why ``layer`` is not drawn in QGIS: its own tick or that of a group above it is off
    in the layer tree (the nearest such node named); None when it shows or is not in the
    tree."""
    from qgis.core import QgsLayerTreeGroup
    node = root.findLayer(layer.id()) if root is not None else None
    if node is None or node.isVisible():
        return None
    while node is not None and node is not root:
        if not node.itemVisibilityChecked():
            if isinstance(node, QgsLayerTreeGroup):
                return OFF_GROUP.format(group=node.name())
            return OFF_LAYER.format(layer=shown_layer_name(node.name()))
        node = node.parent()
    return None


class _LegendSwitch:
    """Whether a feature's legend entry is unticked: the layer's style draws it with every
    entry ticked but not as the legend stands."""

    def __init__(self, layer):
        self.layer = layer
        self.rc = QgsRenderContext()
        self.renderer = layer.renderer().clone() if layer.renderer() is not None else None
        self.all_on = None
        if self.renderer is None:
            return
        self.all_on = self.renderer.clone()
        for item in self.all_on.legendSymbolItems():
            if item.isCheckable():
                self.all_on.checkLegendSymbolItem(item.ruleKey(), True)
        self.renderer.startRender(self.rc, layer.fields())
        self.all_on.startRender(self.rc, layer.fields())

    def off(self, feature) -> str | None:
        if self.renderer is None:
            return None
        self.rc.expressionContext().setFeature(feature)
        if self.renderer.willRenderFeature(feature, self.rc) and \
                self.renderer.symbolsForFeature(feature, self.rc):
            return None
        if not self.all_on.symbolsForFeature(feature, self.rc):
            return None                         # no entry of its own: not the user's switch
        labels = {item.ruleKey(): item.label() for item in self.renderer.legendSymbolItems()}
        keys = [k for k in self.all_on.legendKeysForFeature(feature, self.rc)
                if not self.renderer.legendSymbolItemChecked(k)]
        return OFF_SYMBOL.format(symbol=labels.get(keys[0], "") if keys else "",
                                 layer=shown_layer_name(self.layer.name()))

    def close(self) -> None:
        if self.renderer is not None:
            self.renderer.stopRender(self.rc)
            self.all_on.stopRender(self.rc)


def hidden_reasons(pieces, features, layers: dict, root=None) -> dict:
    """piece id -> why the piece is switched off in QGIS's Layers panel (``OFF_LAYER``,
    ``OFF_GROUP``, ``OFF_SYMBOL``): its layer or a group above it is unticked, or the legend
    entry its feature falls into. Pieces drawn are not listed; nothing is changed. ``root``:
    the layer tree (the project's by default). Main thread only."""
    if root is None:
        from qgis.core import QgsProject
        root = QgsProject.instance().layerTreeRoot()
    out, nodes, switches = {}, {}, {}
    try:
        for p in pieces:
            layer = layers.get(LAYER_BY_KIND.get(p.kind, ""))
            if layer is None:
                continue
            if layer.id() not in nodes:
                nodes[layer.id()] = _switched_off_node(layer, root)
            why = nodes[layer.id()]
            if why is None:
                if layer.id() not in switches:
                    switches[layer.id()] = _LegendSwitch(layer)
                why = switches[layer.id()].off(
                    _feature_for(layer.fields(), features.get(p.feature_id), p))
            if why:
                out[p.id] = why
    finally:
        for switch in switches.values():
            switch.close()
    return out


def twin_features(frozen_features, current_features) -> dict:
    """frozen feature id -> current feature id with the same (name, type)."""
    current = {(f.name, f.type): f.id for f in current_features}
    return {f.id: current[(f.name, f.type)] for f in frozen_features
            if (f.name, f.type) in current}


COMPARE_OPACITY = 0.35
#: a piece drawn on another channel of an array radar than the one shown: its own symbol and
#: name, this much of their strength
OTHER_CHANNEL_OPACITY = 0.4


def draw_interpretation(painter, rc, wt, pieces, features, symbols, compare=None,
                        pale=None) -> None:
    """``pieces`` with their symbols and names; ``compare`` (a frozen version's pieces)
    first, faint and without names. The pieces whose id is in ``pale`` (drawn on another
    channel than the one shown) come before the others, paler, in their own style."""
    if compare:
        painter.save()
        painter.setOpacity(COMPARE_OPACITY)
        try:
            _draw_pieces(painter, rc, wt, compare, {}, symbols)
        finally:
            painter.restore()
    if pale:
        painter.save()
        painter.setOpacity(painter.opacity() * OTHER_CHANNEL_OPACITY)
        try:
            _draw_pieces(painter, rc, wt, [p for p in pieces if p.id in pale], features,
                         symbols)
        finally:
            painter.restore()
        pieces = [p for p in pieces if p.id not in pale]
    _draw_pieces(painter, rc, wt, pieces, features, symbols)


def _draw_pieces(painter, rc, wt, pieces, features, symbols) -> None:
    for p in pieces:
        entry = symbols.get(p.id)
        if entry is None:
            continue
        sym, feature = entry if isinstance(entry, tuple) else (entry, None)
        if feature is None or not feature.fields().count():
            fields = QgsFields()
            fields.append(QgsField("name", QMetaType.Type.QString))
            feature = QgsFeature(fields)
        pts = QPolygonF([wt.map(QPointF(float(s), float(z))) for s, z in p.vertices])
        rc.expressionContext().setFeature(feature)
        rc.expressionContext().setFields(feature.fields())
        sym.startRender(rc, feature.fields())
        try:
            if p.kind == "polygon":
                sym.renderPolygon(pts, None, feature, rc)
            elif p.kind == "line":
                sym.renderPolyline(pts, feature, rc)
            else:
                sym.renderPoint(pts[0], feature, rc)
        finally:
            sym.stopRender(rc)
        feat = features.get(p.feature_id)
        if feat is not None and feat.name:
            s, z = label_point(p)
            at = wt.map(QPointF(s, z))
            font = QFont(painter.font())
            font.setBold(True)
            font.setPixelSize(max(8, round(rc.convertToPainterUnits(LETTER_SIZE_MM,
                                                                    Qgis.RenderUnit.Millimeters))))
            painter.save()
            painter.setFont(font)
            colour = QColor(sym.color())
            colour.setAlpha(255)                    # fills are translucent, names never
            painter.setPen(QPen(colour, 1))
            painter.drawText(at + QPointF(3, -3), feat.name)
            painter.restore()


CROSS_FILL_ALPHA = 110          # polygon bars stay translucent over the tie strip
CROSS_POINT_MM = 1.6


def _mark_colour(symbols, piece_id: str) -> QColor | None:
    entry = symbols.get(piece_id)
    if entry is None:
        return None
    sym = entry[0] if isinstance(entry, tuple) else entry
    colour = QColor(sym.color())
    colour.setAlpha(255)
    return colour


def draw_crossing_marks(painter, rc, wt, crossings, points, features, symbols,
                        views=None) -> None:
    """A crossing profile's interpretation at the tie, over its strip (``strip_start``, as
    ``draw_ties``): polygons as bars, lines as ticks, points as diamonds, with names."""
    from qgis.PyQt.QtCore import QRectF, Qt
    from qgis.PyQt.QtGui import QBrush, QPainter

    from .context_readout import strip_start
    from .context_render import TIE_STRIP_WIDTH, mm
    from ..core.context import ContextItems
    from .context_render_points import column_px, right_extent_px
    items = ContextItems(borehole_views=dict(views or {}))

    width = mm(rc, TIE_STRIP_WIDTH)
    px_per_m = abs(wt.map(QPointF(1.0, 0.0)).x() - wt.map(QPointF(0.0, 0.0)).x()) or 1.0
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    font = QFont(painter.font())
    font.setBold(True)
    font.setPixelSize(max(8, round(mm(rc, LETTER_SIZE_MM * 0.8))))
    painter.setFont(font)
    for s, marks in crossings:
        start = strip_start(points, s, width / px_per_m,
                            lambda q: column_px(rc, items, q) / 2 / px_per_m,
                            lambda q: right_extent_px(items, q) / px_per_m)
        x0 = wt.map(QPointF(start, 0.0)).x()
        x1 = x0 + width
        for m in marks:
            colour = _mark_colour(symbols, m.piece_id)
            if colour is None:
                continue
            y0 = wt.map(QPointF(s, m.z_top)).y()
            y1 = wt.map(QPointF(s, m.z_bottom)).y()
            pen = QPen(colour, max(1.0, mm(rc, 0.5)))
            painter.setPen(pen)
            if m.kind == "polygon":
                fill = QColor(colour)
                fill.setAlpha(CROSS_FILL_ALPHA)
                painter.setBrush(QBrush(fill))
                painter.drawRect(QRectF(QPointF(x0, min(y0, y1)), QPointF(x1, max(y0, y1))))
            elif m.kind == "line":
                ext = mm(rc, 1.0)
                painter.drawLine(QPointF(x0 - ext, y0), QPointF(x1 + ext, y0))
            else:
                r = mm(rc, CROSS_POINT_MM) / 2
                cx = (x0 + x1) / 2
                painter.setBrush(QBrush(colour))
                painter.drawPolygon(QPolygonF([QPointF(cx, y0 - r), QPointF(cx + r, y0),
                                               QPointF(cx, y0 + r), QPointF(cx - r, y0)]))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            feat = features.get(m.feature_id)
            if feat is not None and feat.name:
                painter.drawText(QPointF(x1 + 2, min(y0, y1) + font.pixelSize()), feat.name)
    painter.restore()
