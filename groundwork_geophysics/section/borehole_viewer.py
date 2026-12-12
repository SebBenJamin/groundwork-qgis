"""The borehole viewer: the current profile's boreholes and soundings side by side, in a
window of its own.

It shows what the section shows (the same gathered context, so the content is identical),
drawn with the same borehole and sounding drawing and the same QGIS styles. Two spacings
(even, or true distance with the ground line), elevation or depth, one vertical scale for
every column, free zoom and pan, display parts to switch on and off. A towed line (more than
``SOUNDING_LIMIT`` soundings) is shown where the section shows it, following its view.
Nothing links columns on its own: no correlation lines, no fills between columns."""
from __future__ import annotations

import json
from dataclasses import replace
from functools import partial

import numpy as np
from qgis.core import QgsSettings, QgsTextFormat
from qgis.gui import QgsFontButton
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPalette, QPen, QPolygonF
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                                 QHBoxLayout, QSpinBox,
                                 QLabel, QMenu, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..core.borehole_curves import CurveStyle, data_range
from ..core.borehole_layout import (ViewTransform, column_depth, even_gap, extent_z, fit,
                                    layout_even,
                                    vertical_exaggeration)
from ..core.context import borehole_key, collar_height
from ..core.context_settings import (COLUMN_PX_RANGE, LABEL_PARTS, OPACITY_RANGE,
                                     TRACK_PX_RANGE, sounding_curve_key)
from .borehole_draw import (ColumnOptions, SymbolPool, draw_borehole, draw_flag,
                            header_lines, layer_text_width, shown_curve_keys, text_font,
                            track_header_px)
from .sounding_draw import (EntryColours, bounds_m, column_span, draw_sounding, limits_px,
                            neighbour_widths, texted)
from ..core.numbers import fmt
from ..ids import LEGACY_ID

SCOPE = LEGACY_ID
OPTIONS_KEY = "borehole_viewer"
GEOMETRY_KEY = f"{LEGACY_ID}/borehole_viewer/geometry"
COLUMN_PX = 28
TRACK_PX = 60                # a curve track here: twice the section's (30 px there)
TRACK_FACTOR = 2             # ... whatever width the entries say for the section
GAP_PX = 40
MIN_GAP_PX = 12              # even spacing: the gaps shrink down to this to fit the window
AUTO_VE = 0.0                # the VE box's "Auto": the exaggeration that fills the window
VE_TIP = "Vertical exaggeration (Auto: fill the window)"
AXIS_PX = 52                 # left margin for the vertical axis
LABEL_PX = 54                # room above the columns for the labels
GROUND_RGB = (90, 140, 60)
AXIS_RGB = (60, 60, 60)
SHOW = (("lithology", "Lithology", True), ("text", "Layer text", False),
        ("ticks", "Depth ticks", False), ("flags", "Height flags", True),
        ("soundings", "Soundings", True), ("hidden", "Hidden boreholes", True))
#: more soundings than this on the profile: only those in the section's view are shown
SOUNDING_LIMIT = 60
DROPPED_NAMED = 10           # more labels left out than this are counted, not listed
IN_VIEW = "Showing the {shown} soundings in view of the section ({total} on this profile)."
SOME_SHOWN = "Showing {shown} of the {total} soundings on this profile."
HIDDEN_LONGEST = "Hidden boreholes and soundings"
NO_SOUNDINGS_SHOWN = ("This profile has soundings but no boreholes nearby. Tick Show › "
                      "Soundings to see them here.")
NONE_IN_VIEW = ("None of the {total} soundings on this profile lies in view of the section. "
                "Pan or zoom the section to them.")
NO_HEIGHTS_TIP = ("This profile has no heights yet: its soundings are drawn in depth (choose "
                  "a DEM or a reference height for elevations)")
OVERLAP_NOTE = "Columns overlap at true distance: choose Spacing › Even."
HIDDEN_OPACITY = 0.35       # a borehole hidden in the section, still shown here
BACKGROUND_RGB = (255, 255, 255)
HIDDEN_MARK = "hidden in section"
CLICK_PX = 4                 # a press and release closer than this is a click, not a pan
NO_BOREHOLES = ("This profile has no boreholes nearby. Add a borehole layer in "
                "Context Layers…, or open another profile in the section panel.")
ALL_HIDDEN = ("Every borehole of this profile is hidden in its section. Tick Show › Hidden "
              "boreholes to see them here.")
#: the label parts (``LABEL_PARTS``): kept in the entries, so the section labels alike
LABELS = (("name", "Name", True), ("elevation", "Elevation", False),
          ("distance", "Distance / offset", False))
LABELS_TIP = ("What the label of a borehole or sounding says, here and on the section "
              "(there in one line)")
TRACK_TIP = ("Width of a curve track beside a column on the section; here a track is "
             "twice as wide")


class BoreholeCanvas(QWidget):
    """Draws the columns; zoom with the wheel (Ctrl: vertical only, Shift: horizontal only),
    pan by dragging."""

    def __init__(self, viewer):
        super().__init__()
        self.viewer = viewer
        self.transform: ViewTransform | None = None
        self.column_rects: list = []          # [(ProjectedPoint, QRectF)] of the last paint
        self.dropped_labels: list[str] = []   # labels of the last paint left out for want of room
        self.overlapping = False              # last paint: columns overlap at true distance
        self.label_spans: list = []           # last paint: (point, (x0, x1)) of the labels
        self._drag = None
        self._press = None
        #: zoomed or panned by hand since the last fit (a change of look then keeps the view)
        self.navigated = False
        self.setMouseTracking(True)
        self.setMinimumSize(300, 240)

    # -- geometry ------------------------------------------------------------------------------
    def layer_font(self):
        """The font the layer text is drawn with (as ``borehole_draw`` picks it), for
        measuring how much room the text needs."""
        img = QImage(1, 1, QImage.Format.Format_ARGB32)
        dots = round(self.logicalDpiX() / 0.0254)
        img.setDotsPerMeterX(dots)
        img.setDotsPerMeterY(dots)
        painter = QPainter(img)
        try:
            from qgis.core import QgsRenderContext
            return text_font(painter, QgsRenderContext.fromQPainter(painter))
        finally:
            painter.end()

    def _widths(self, points) -> list[float]:
        """Each column's drawn width: the column, its curve tracks and its layer text."""
        v = self.viewer
        keys = tuple(v.chosen_curves())
        font = self.layer_font() if v.show_check["text"].isChecked() else None
        return [COLUMN_PX + len(shown_curve_keys(p, keys)) * (v.track_px() + 4)
                + (layer_text_width(texted(p) if p.kind == "sounding" else p, font)
                   if font is not None else 0.0) for p in points]

    def _even_room(self) -> float:
        return max(1.0, self.width() - AXIS_PX - 8.0)

    def _x_layout(self, points) -> list[float]:
        """Each column's centre in layout units (px for even, metres for true distance); even
        gaps shrink so the columns fit the window."""
        if self.viewer.mode == "even":
            widths = self._widths(points)
            gap = even_gap(widths, self._even_room(), GAP_PX, MIN_GAP_PX)
            return [c.x + COLUMN_PX / 2 for c in layout_even(widths, gap)]
        return [p.s for p in points]

    def off_view(self) -> tuple[int, int]:
        """Even spacing: how many columns of the last paint lie wholly left / right of the
        window; (0, 0) in true distance."""
        if self.viewer.mode != "even":
            return 0, 0
        left = sum(1 for _p, r in self.column_rects if r.right() < AXIS_PX)
        right = sum(1 for _p, r in self.column_rects if r.left() > self.width())
        return left, right

    def _z_top(self, p) -> float | None:
        surface = self.viewer.surface_at(p.s)
        return collar_height(p.z_top, None, surface)[0]

    def drawable(self) -> list:
        if self.viewer.axis == "depth":
            return list(self.viewer.columns)
        return [p for p in self.viewer.columns if self._z_top(p) is not None]

    def fit_view(self) -> None:
        self.navigated = False                  # a zoom or pan by hand since: True
        points = self.drawable()
        w, h = max(1, self.width()), max(1, self.height())
        if not points:
            self.transform = ViewTransform(0.0, 1.0, 0.0, 10.0)
            return
        if self.viewer.axis == "depth":
            ez = extent_z(points, "depth", self.viewer.surface_at)
            ez = (-ez[1], -ez[0])
        else:
            ez = extent_z(points, "elevation", self.viewer.surface_at)
        xs = self._x_layout(points)
        if self.viewer.mode == "even":
            t = fit((0.0, 1.0), ez, (w - AXIS_PX, h - self.label_room()), None)
            total = xs[-1] - COLUMN_PX / 2 + self._widths(points)[-1]
            spare = self._even_room() - total             # < 0: start at the left edge
            t = ViewTransform(-(AXIS_PX + max(0.0, spare / 2)), 1.0,
                              t.z0 + self.label_room() / t.z_scale, t.z_scale)
        else:
            pad = max(5.0, 0.05 * (max(xs) - min(xs)))
            extent_x, size = (min(xs) - pad, max(xs) + pad), (w - AXIS_PX, h - self.label_room())
            if self.viewer.is_auto_ve():                  # the exaggeration that fills both ways
                from .view_fit import AUTO_MAX, AUTO_MIN
                ve = vertical_exaggeration(fit(extent_x, ez, size, None))
                ve = min(max(ve, AUTO_MIN), AUTO_MAX)
                self.viewer.show_auto_ve(ve)
            else:
                ve = self.viewer.ve_spin.value()
                self.viewer.ve_spin.setToolTip(VE_TIP)
            t = fit(extent_x, ez, size, ve)
            t = ViewTransform(t.x0 - AXIS_PX / t.x_scale, t.x_scale,
                              t.z0 + self.label_room() / t.z_scale, t.z_scale)
        self.transform = t

    # -- painting ------------------------------------------------------------------------------
    def render_image(self, size=None) -> QImage:
        w, h = size or (max(1, self.width()), max(1, self.height()))
        img = QImage(int(w), int(h), QImage.Format.Format_ARGB32)
        img.fill(0xFFFFFFFF)
        painter = QPainter(img)
        try:
            self._paint(painter)
        finally:
            painter.end()
        return img

    def empty_hint(self) -> str:
        """What the empty canvas says: no boreholes on this profile, or all of them hidden;
        "" when some are shown."""
        v = self.viewer
        if not v.profile_id or v.columns:
            return ""
        if v.hidden and not v.show_check["hidden"].isChecked():
            return ALL_HIDDEN
        if v.sounding_total and not v.show_check["soundings"].isChecked():
            return NO_SOUNDINGS_SHOWN
        if v.sounding_total:                        # a towed line, none of it in view
            return NONE_IN_VIEW.format(total=_count(v.sounding_total))
        return NO_BOREHOLES

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor(*BACKGROUND_RGB))
            hint = self.empty_hint()
            if hint:
                self.column_rects = []
                self.dropped_labels = []
                self.overlapping = False
                painter.setPen(QPen(QColor(*AXIS_RGB)))
                painter.drawText(self.rect().adjusted(24, 24, -24, -24),
                                 int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                                 hint)
                return
            self._paint(painter)
        finally:
            painter.end()

    def _paint(self, painter) -> None:
        from qgis.core import QgsRenderContext
        if self.transform is None:
            self.fit_view()
        t, v = self.transform, self.viewer
        rc = QgsRenderContext.fromQPainter(painter)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        points = self.drawable()
        self.column_rects = []
        if v.mode == "true" and v.axis == "elevation":
            self._ground(painter)
        keys = tuple(v.chosen_curves())
        styles = v.curve_styles()
        ranges = v.curve_ranges(keys)
        xs = self._x_layout(points)
        font = text_font(painter, rc)
        header = {n: track_header_px(font, n) for n in (1, 2)}   # above the curve tracks
        colours = EntryColours(v.items, v.layers) if v.items is not None else None
        bounds = bounds_m(points) if v.mode == "true" else {}   # a dense line: narrower
        beside = neighbour_widths(points, bounds, lambda s: t.to_px(s, 0.0)[0],
                                  lambda _q: COLUMN_PX) if bounds else None
        pending = []                      # labels, placed after all columns (no overlaps)
        areas = []                        # (drawn area, column) of each column
        with SymbolPool(rc) as pool:      # each interval symbol started once per frame
            for p, x in zip(points, xs):
                z_top = self._z_top(p) if v.axis == "elevation" else 0.0
                px = t.to_px(x, 0.0)[0]
                if v.axis == "elevation":
                    y_of = (lambda zt: lambda d: t.to_px(0.0, zt - d)[1])(z_top)
                else:
                    y_of = lambda d: t.to_px(0.0, -d)[1]
                highlight = v.is_highlight(p)
                opts = ColumnOptions(width_px=COLUMN_PX, layer_text=v.show_check["text"].isChecked(),
                                     ticks=v.show_check["ticks"].isChecked(), curve_keys=keys,
                                     track_px=v.track_px(), highlight=highlight,
                                     track_backdrop=BACKGROUND_RGB)
                left, right = px - COLUMN_PX / 2, px + COLUMN_PX / 2
                if p.kind == "sounding":
                    lims = limits_px(bounds.get(id(p)), lambda s: t.to_px(s, 0.0)[0])
                    left, right = column_span(px, COLUMN_PX, None, lims)
                    area = draw_sounding(painter, rc, px, y_of, p, opts, colours(p.entry),
                                         styles, ranges, None, lims,
                                         beside(p) if beside is not None else None)
                else:
                    drawn = p if v.show_check["lithology"].isChecked() else replace(
                        p, log=[], total_depth=column_depth(p))
                    area = draw_borehole(painter, rc, px, y_of, drawn, opts, styles, ranges,
                                         pool)
                if v.is_hidden(p):                # still shown here, faded: a wash of the
                    wash = QColor(*BACKGROUND_RGB)    # background (symbols ignore opacity)
                    wash.setAlphaF(1.0 - HIDDEN_OPACITY)
                    painter.fillRect(area.adjusted(-1, -1, 1, 1), wash)
                col = QRectF(left, area.top(), right - left, area.height())
                if borehole_key(p) in v.selected:
                    painter.save()
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Highlight), 2))
                    painter.drawRect(col.adjusted(-3, -3, 3, 3))
                    painter.restore()
                self.column_rects.append((p, col))
                if v.show_check["flags"].isChecked() and p.flagged:
                    draw_flag(painter, px, col.top(), 5.0)
                label_y = col.top() - header.get(header_lines(p, keys, styles), 0.0)
                pending.append((p, px, label_y, z_top, highlight))
                areas.append((area, col))
        self.overlapping = v.mode == "true" and overlaps_neighbours(areas)
        self._draw_labels(painter, pending)
        self._axis(painter)
        if v.mode == "true":
            painter.setPen(QPen(QColor(*AXIS_RGB)))
            painter.drawText(QPointF(AXIS_PX + 4, painter.device().height() - 6),
                             f"VE {fmt(vertical_exaggeration(t), 1)}×")
        v.update_notes()

    def _ground(self, painter) -> None:
        topo = self.viewer.topo
        if topo is None or len(topo[0]) < 2:
            return
        t = self.transform
        pts = [QPointF(*t.to_px(float(s), float(z))) for s, z in zip(*topo) if np.isfinite(z)]
        if len(pts) > 1:
            painter.setPen(QPen(QColor(*GROUND_RGB), 1.5))
            painter.drawPolyline(QPolygonF(pts))

    def _label_lines(self, p, z_top) -> list[str]:
        from ..core.context import label_lines
        v = self.viewer
        lines = label_lines(p, v.label_parts(), z_top if v.axis == "elevation" else None)
        if v.is_hidden(p):
            lines.append(HIDDEN_MARK)
        return lines

    def _draw_labels(self, painter, pending) -> None:
        """The columns' labels, in rows so they never overlap (the clicked column's first),
        each centred on its own column, boreholes and soundings alike; only when the room
        above the columns is full is a label left out. A first label that would run over
        the axis title starts right of it."""
        v = self.viewer
        fmt = v.font_button.textFormat()
        title_right = 2.0 + _axis_font_metrics(painter).horizontalAdvance(self._axis_title()) + 4
        painter.save()
        painter.setFont(fmt.toQFont())
        painter.setPen(QPen(fmt.color()))
        fm = painter.fontMetrics()
        blocks = [(self._label_lines(p, z_top), x, y_top) for p, x, y_top, z_top, _h in pending]
        spans = [clear_of_title((x - w / 2 - 3, x + w / 2 + 3), title_right)
                 for lines, x, _y in blocks
                 for w in [max((fm.horizontalAdvance(t) for t in lines), default=0)]]
        highlight = next((i for i, item in enumerate(pending) if item[4]), None)
        line = self._label_line_px()            # as ``label_room`` measures the room
        block = max((len(lines) for lines, _x, _y in blocks), default=1) * line
        rows = max(1, int((self.label_room() - 10) // max(block, 1)))
        self.dropped_labels = []
        self.label_spans = []                   # (point, (x0, x1)) of each label drawn
        for (lines, _x, y_top), span, row, item in zip(
                blocks, spans, choose_viewer_labels(spans, highlight, rows), pending):
            if row is None and lines:
                self.dropped_labels.append(item[0].label)
            if row is None or not lines:
                continue
            x = (span[0] + span[1]) / 2
            self.label_spans.append((item[0], span))
            y = y_top - 10 - row * block
            for text in reversed(lines):
                painter.drawText(QPointF(x - fm.horizontalAdvance(text) / 2, y), text)
                y -= line
        painter.restore()

    def label_room(self) -> float:
        """Pixels above the columns for their labels: ``LABEL_PX``; with soundings shown,
        more when two rows of the labels as set (name, elevation, distance) need it, so a
        sounding and a borehole close together are both named, one row above the other
        (a profile with boreholes only keeps the room it always had)."""
        v = self.viewer
        if not any(p.kind == "sounding" for p in v.columns):
            return float(LABEL_PX)
        lines = sum(1 for key in ("name", "elevation", "distance")
                    if v.label_check[key].isChecked()
                    and (key != "elevation" or v.axis == "elevation")) or 1
        return max(float(LABEL_PX), 10 + 2 * lines * self._label_line_px() + 4)

    def _label_line_px(self) -> int:
        """The height of a label line in whole pixels, in the label font on this canvas:
        the room above the columns and the rows drawn in it are measured alike."""
        from qgis.PyQt.QtGui import QFontMetrics
        return QFontMetrics(self.viewer.font_button.textFormat().toQFont(), self).height()

    def _axis_title(self) -> str:
        return "Depth (m)" if self.viewer.axis == "depth" else "Elevation (m)"

    def _axis(self, painter) -> None:
        t, v = self.transform, self.viewer
        h = painter.device().height()
        top_z, bottom_z = t.from_px(0, self.label_room())[1], t.from_px(0, h)[1]
        span = max(top_z - bottom_z, 1e-6)
        step = next((s for s in (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500)
                     if s * t.z_scale >= 28), 1000)
        painter.save()
        painter.setPen(QPen(QColor(*AXIS_RGB)))
        painter.setFont(_axis_font(painter))
        painter.drawLine(QPointF(AXIS_PX - 4, self.label_room()), QPointF(AXIS_PX - 4, h))
        z = np.floor(top_z / step) * step
        while z >= bottom_z - 1e-9 and span > 0:
            y = t.to_px(0, z)[1]
            if y >= self.label_room():
                painter.drawLine(QPointF(AXIS_PX - 8, y), QPointF(AXIS_PX - 4, y))
                value = -z if v.axis == "depth" else z
                painter.drawText(QPointF(2, y + 4), tick_text(value))
            z -= step
        painter.drawText(QPointF(2, self.label_room() - 6), self._axis_title())
        painter.restore()

    # -- readout -------------------------------------------------------------------------------
    def readout_text(self, px: float, py: float) -> list[str]:
        from .context_readout import curve_lines, sounding_line
        if self.transform is None:
            return []
        for p, rect in self.column_rects:
            if not rect.left() - 2 <= px <= rect.right() + 2:
                continue
            z = self.transform.from_px(px, py)[1]
            if self.viewer.axis == "depth":
                depth, elevation = -z, None
            else:
                elevation = z
                depth = self._z_top(p) - z
            if depth < -0.05 or depth > column_depth(p) + 0.05:
                continue
            head = f"{p.label} · depth {fmt(depth, 2)} m"
            if elevation is not None:
                head += f" · elevation {fmt(elevation, 2)} m"
            lines = [head]
            if p.kind == "sounding":            # its layer (the curve says the same)
                layer = sounding_line(p, min(max(depth, 0.0), column_depth(p)))
                return lines + ([layer] if layer is not None else [])
            lines += [f"{fmt(iv.top, 2)}–{fmt(iv.bottom, 2)} m {iv.text}" for iv in p.log
                      if iv.top <= depth <= iv.bottom]
            return lines + curve_lines(p, depth)
        return []

    # -- interaction ---------------------------------------------------------------------------
    def wheelEvent(self, event):
        if self.transform is None:
            return
        f = 1.2 ** (event.angleDelta().y() / 120.0)
        mods = event.modifiers()
        fx = 1.0 if mods & Qt.KeyboardModifier.ControlModifier else f
        fz = 1.0 if mods & Qt.KeyboardModifier.ShiftModifier else f
        pos = event.position()
        self.transform = self.transform.zoom_at(pos.x(), pos.y(), fx, fz)
        self.navigated = True
        self.viewer.view_changed()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = self._press = event.position()

    def mouseReleaseEvent(self, event):
        press, self._drag, self._press = self._press, None, None
        if press is not None and event.button() == Qt.MouseButton.LeftButton:
            moved = event.position() - press
            if abs(moved.x()) + abs(moved.y()) <= CLICK_PX:
                ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                self.click_at(event.position(), ctrl)

    def column_at(self, pos):
        """The borehole whose column (with its label room) is under ``pos``, or ``None``."""
        for p, rect in self.column_rects:
            if rect.left() - 3 <= pos.x() <= rect.right() + 3 and \
                    rect.top() - self.label_room() <= pos.y() <= rect.bottom() + 3:
                return p
        return None

    def click_at(self, pos, ctrl: bool) -> None:
        """Select the column under ``pos`` (Ctrl: add or remove it); empty space clears."""
        v = self.viewer
        key = borehole_key(self.column_at(pos)) if self.column_at(pos) is not None else None
        if key is None:
            if not ctrl:
                v.selected.clear()
        elif ctrl:
            v.selected ^= {key}
        else:
            v.selected = {key}
        self.update()

    def column_menu(self, pos):
        """Hide in Section / Show in Section for the selection when the column under ``pos``
        is part of it, else for that column alone; ``None`` off the columns."""
        from .dock import HIDE_IN_SECTION, NO_ID_TIP, SHOW_IN_SECTION
        v = self.viewer
        point = self.column_at(pos)
        if point is None:
            return None
        key = borehole_key(point)
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        if key is None:
            action = menu.addAction(HIDE_IN_SECTION)
            action.setEnabled(False)
            action.setToolTip(NO_ID_TIP.replace("borehole", "sounding")
                              if point.kind == "sounding" else NO_ID_TIP)
            return menu
        keys = set(v.selected) if key in v.selected else {key}
        hidden = v.dock.provider.hidden_keys(v.profile_id) if v.profile_id else set()
        if keys - hidden:
            menu.addAction(HIDE_IN_SECTION).triggered.connect(
                partial(v.set_hidden, sorted(keys - hidden), True))
        if keys & hidden:
            menu.addAction(SHOW_IN_SECTION).triggered.connect(
                partial(v.set_hidden, sorted(keys & hidden), False))
        return menu

    def contextMenuEvent(self, event):
        menu = self.column_menu(QPointF(event.pos()))
        if menu is not None:
            menu.exec(event.globalPos())
            menu.deleteLater()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._drag is not None and self.transform is not None:
            d = pos - self._drag
            self._drag = pos
            self.transform = self.transform.panned(d.x(), d.y())
            self.navigated = True
            self.update()
            return
        self.viewer.show_readout(self.readout_text(pos.x(), pos.y()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_view()


class BoreholeViewer(QWidget):
    def __init__(self, dock, project, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.dock, self.project = dock, project
        self.profile_id: str | None = None
        self.profile_name = ""
        self.highlight: tuple | None = None   # (entry, label) of the clicked column ...
        self.highlight_kind = "borehole"      # ... a borehole's or a sounding's entry
        self.selected: set = set()          # (layer id, id) of selected columns
        self.hidden: set = set()            # ... of the boreholes and soundings hidden
        self.items = None
        self.layers: list = []              # the section's layers (sounding colours)
        self.boreholes: list = []
        self.soundings: list = []           # the shown ones (a towed line: those in view)
        self.sounding_total = 0             # soundings of the profile, shown or not
        self.columns: list = []             # boreholes and shown soundings, by chainage
        self._all_soundings: list = []
        self.in_view_note = ""
        self._frame_once = False            # show_profile: the framed sounding sets the view
        self._frame_hold = None             # (section stretch, the stretch moved onto it)
        self.topo = None
        self.local = False                  # soundings on a profile without heights: in depth
        self._elevation_asked = None        # ... unless asked for elevations on this profile
        self.mode, self.axis = "true", "elevation"
        self._curve_checks: dict[str, QCheckBox] = {}

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("True distance", "true")
        self.mode_combo.addItem("Even", "even")
        self.axis_combo = QComboBox()
        self.axis_combo.addItem("Elevation", "elevation")
        self.axis_combo.addItem("Depth", "depth")
        self.ve_spin = QDoubleSpinBox()
        self.ve_spin.setRange(AUTO_VE, 100.0)
        self.ve_spin.setSpecialValueText("Auto")     # the minimum: fill the window
        self.ve_spin.setValue(AUTO_VE)
        self.ve_spin.setToolTip(VE_TIP)
        self.ve_spin.setPrefix("VE ")
        self.ve_spin.setSuffix("×")
        from .view_fit import keep_auto_text_whole
        keep_auto_text_whole(self.ve_spin)
        fit_btn = QPushButton("Fit")
        self.style_btn = style_btn = QPushButton("Borehole Style…")
        curve_btn = QPushButton("Curve Style…")
        bar = QHBoxLayout()
        for w in (QLabel("Spacing"), self.mode_combo, QLabel("Axis"), self.axis_combo,
                  self.ve_spin, fit_btn):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(style_btn)
        bar.addWidget(curve_btn)

        panel = QWidget()
        side = QVBoxLayout(panel)
        show_box = QGroupBox("Show")
        show_layout = QVBoxLayout(show_box)
        self.show_check = {}
        for key, text, default in SHOW:
            box = QCheckBox(text)
            box.setChecked(default)
            box.toggled.connect(lambda _c: self._redraw(refit=False))
            show_layout.addWidget(box)
            self.show_check[key] = box
        self.show_check["hidden"].setToolTip(
            "Boreholes and soundings hidden in this profile's section, drawn faded here. "
            "Right-click a column to hide or show it; Ctrl+click selects several")
        self.show_check["hidden"].toggled.connect(lambda _c: self.refresh())
        self.show_check["soundings"].setToolTip(
            f"The soundings of this profile as resistivity columns; with more than "
            f"{SOUNDING_LIMIT}, those in view of the section")
        self.show_check["soundings"].toggled.connect(lambda _c: self._choose_soundings())
        side.addWidget(show_box)
        self.curves_box = QGroupBox("Curves")
        self.curves_layout = QVBoxLayout(self.curves_box)
        side.addWidget(self.curves_box)
        label_box = QGroupBox("Labels")
        label_box.setToolTip(LABELS_TIP)
        label_layout = QVBoxLayout(label_box)
        self.label_check = {}
        for key, text, default in LABELS:
            box = QCheckBox(text)
            box.setChecked(default)
            # more or fewer label lines need other room: fitted again, as for the look
            box.toggled.connect(lambda _c: self._look_changed())
            label_layout.addWidget(box)
            self.label_check[key] = box
        self.font_button = QgsFontButton()
        self.font_button.setMode(QgsFontButton.Mode.ModeTextRenderer)
        fmt = QgsTextFormat()
        fmt.setSize(9)
        self.font_button.setTextFormat(fmt)
        self.font_button.changed.connect(lambda: self._redraw(refit=False))
        font_row = QHBoxLayout()
        font_label = QLabel("Font")
        font_label.setBuddy(self.font_button)
        font_row.addWidget(font_label)
        font_row.addWidget(self.font_button, 1)
        label_layout.addLayout(font_row)
        side.addWidget(label_box)
        # how the section draws the columns: written to the borehole and soundings entries, so the
        # section follows (with layer text and the curves ticked above)
        section_box = QGroupBox("On the section")
        section_box.setToolTip("Applies to every borehole and soundings entry; layer text, "
                               "ticked curves and the labels are drawn on the section too")
        section_form = QFormLayout(section_box)
        self.column_spin = QSpinBox()
        self.column_spin.setRange(*COLUMN_PX_RANGE)
        self.column_spin.setSuffix(" px")
        self.column_spin.setValue(16)
        self.opacity_spin = QDoubleSpinBox()
        self.opacity_spin.setRange(*OPACITY_RANGE)
        self.opacity_spin.setSingleStep(0.1)
        self.opacity_spin.setDecimals(2)
        self.opacity_spin.setValue(1.0)
        self.track_spin = QSpinBox()
        self.track_spin.setRange(*TRACK_PX_RANGE)
        self.track_spin.setSingleStep(10)
        self.track_spin.setSuffix(" px")
        self.track_spin.setValue(TRACK_PX // TRACK_FACTOR)
        self.track_spin.setToolTip(TRACK_TIP)
        section_form.addRow("Column", self.column_spin)
        section_form.addRow("Opacity", self.opacity_spin)
        section_form.addRow("Curve track", self.track_spin)
        side.addWidget(section_box)
        side.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(panel)
        scroll.setWidgetResizable(True)
        # as wide as its content needs (never cut off, no sideways scrolling); it scrolls
        # only up and down
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # as wide as its longest texts: "Hidden boreholes and soundings" must not widen
        # the column (and shrink the canvas) when a profile with soundings opens
        hidden_box = self.show_check["hidden"]
        hidden_box.setText(HIDDEN_LONGEST)
        scroll.setMinimumWidth(panel.minimumSizeHint().width()
                               + scroll.verticalScrollBar().sizeHint().width() + 4)
        hidden_box.setText("Hidden boreholes")

        self.canvas = BoreholeCanvas(self)
        from .dock import Readout
        self.status = Readout(2)             # never resizes the canvas; tooltip: all of it
        self.status.setWordWrap(True)
        middle = QHBoxLayout()
        middle.addWidget(scroll)
        middle.addWidget(self.canvas, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addLayout(middle, 1)
        layout.addWidget(self.status)

        self.load_options()
        self._syncing = False
        self._detached = False
        self._saved_options = json.dumps(self.options())
        self._sync_look()
        self.show_check["text"].toggled.connect(lambda _c: self._look_changed())
        self.column_spin.valueChanged.connect(lambda _v: self._look_changed())
        self.opacity_spin.valueChanged.connect(lambda _v: self._look_changed())
        self.track_spin.valueChanged.connect(lambda _v: self._look_changed())
        self.mode_combo.currentIndexChanged.connect(
            lambda _i: self.set_mode(self.mode_combo.currentData()))
        self.axis_combo.currentIndexChanged.connect(
            lambda _i: self.set_axis(self.axis_combo.currentData()))
        self.ve_spin.valueChanged.connect(lambda _v: self._redraw())
        fit_btn.clicked.connect(lambda: self._redraw())
        style_btn.clicked.connect(self._style_menu)
        curve_btn.clicked.connect(self._curve_style)
        dock.profile_changed.connect(self._profile_changed)
        if hasattr(dock, "section_view_changed"):
            dock.section_view_changed.connect(self._section_view_changed)
        dock.provider.on_change.append(self.refresh)
        geometry = QgsSettings().value(GEOMETRY_KEY)
        from qgis.PyQt.QtWidgets import QApplication

        from ..ui.dialog_size import window_size
        screen = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        if geometry is not None and self.restoreGeometry(geometry):
            self.resize(self.size().boundedTo(screen.size()))       # the user's own size
        else:
            self.resize(window_size(screen))

    # -- content -------------------------------------------------------------------------------
    def surface_at(self, s: float) -> float | None:
        if self.topo is None or len(self.topo[0]) == 0:
            return None
        return float(np.interp(s, *self.topo))

    def show_profile(self, profile_id: str | None, highlight: tuple | None = None,
                     kind: str = "borehole") -> None:
        """Show ``profile_id``'s columns, ``highlight`` (entry, label) framed: of a borehole,
        or with ``kind`` "sounding" of a sounding (the two count their entries apart)."""
        self.profile_id, self.highlight = profile_id, highlight
        self.highlight_kind = kind
        profile = self.dock.current_profile()
        self.profile_name = profile.name if profile is not None and \
            profile.id == profile_id else (profile_id or "")
        self._frame_hold = None
        self._frame_once = True               # a towed line: open on the framed sounding,
        try:                                  # then follow the section
            self._pull()
        finally:
            self._frame_once = False
        self._redraw()

    def refresh(self) -> None:
        """The section's data changed (a restyle, an edit, Context layers Apply)."""
        if self.profile_id is not None:
            self._pull()
            self._redraw(refit=False)

    def _pull(self) -> None:
        provider = self.dock.provider
        show_hidden = self.show_check["hidden"].isChecked()
        self.items = provider.context(self.profile_id, include_hidden=show_hidden) \
            if self.profile_id else None
        self.hidden = provider.hidden_keys(self.profile_id) if self.profile_id else set()
        # a local section's surface is no height: boreholes without a collar stay unhung
        local = bool(self.profile_id) and provider.is_local(self.profile_id)
        self.topo = provider.topography(self.profile_id) \
            if self.profile_id and not local else None
        points = self.items.points if self.items else []
        self.boreholes = sorted((p for p in points if p.kind == "borehole"), key=lambda p: p.s)
        soundings = sorted((p for p in points if p.kind == "sounding"), key=lambda p: p.s)
        if local and soundings:               # as the section: hung from its drawn line
            soundings = _hung_from(soundings, provider.topography(self.profile_id))
        # soundings on a profile without heights hang from 0: drawn in depth, unless the user
        # asked for elevations on this profile
        depth = local and bool(soundings) and self._elevation_asked != self.profile_id
        if depth != self.local:
            self.local = depth
            self._show_axis()
        self._all_soundings = soundings
        self.sounding_total = len(soundings)
        try:                                  # their colour may follow the section's models
            self.layers = list(provider.layers(self.profile_id)) \
                if soundings and self.profile_id else []
        except Exception as exc:              # none to follow: the layer table's style
            from qgis.core import Qgis, QgsMessageLog

            from ..ids import NAME
            QgsMessageLog.logMessage(f"Borehole viewer: the section's layers could not be "
                                     f"read ({type(exc).__name__}: {exc}); the soundings "
                                     f"take their layer table's colours", NAME,
                                     Qgis.MessageLevel.Warning)
            self.layers = []
        self.canvas.column_rects = []         # the last paint was of other data: its
        self.canvas.dropped_labels = []       # notes go with it
        self.canvas.overlapping = False
        from .dock import hidden_words
        self.show_check["hidden"].setText(
            "Hidden " + hidden_words(bool(self.boreholes) or not soundings,
                                     bool(soundings)).lower())
        self._show_kinds()
        self._pick_soundings()
        self._sync_look()

    # -- soundings -----------------------------------------------------------------------------
    def _pick_soundings(self) -> None:
        """The soundings to show: all of them, or of a towed line (more than
        ``SOUNDING_LIMIT``) those within the stretch the section shows (when the viewer
        opens on a framed one outside it, the stretch moves onto it that once); without a
        stretch the ``SOUNDING_LIMIT`` nearest the framed one or the line's start. None with
        Show › Soundings off."""
        every = self._all_soundings if self.show_check["soundings"].isChecked() else []
        self.in_view_note = ""
        if len(every) > SOUNDING_LIMIT:
            stretch = self._section_stretch()
            framed = next((p for p in every if self.is_highlight(p)), None) \
                if self._frame_once else None
            if stretch is not None and framed is not None and \
                    not stretch[0] <= framed.s <= stretch[1]:
                half = (stretch[1] - stretch[0]) / 2
                moved = (framed.s - half, framed.s + half)
                # kept over refreshes until the section's view really changes
                self._frame_hold = (stretch, moved)
                stretch = moved
            elif self._frame_hold is not None and stretch == self._frame_hold[0]:
                stretch = self._frame_hold[1]
            else:
                self._frame_hold = None
            if stretch is not None:
                every = [p for p in every if stretch[0] <= p.s <= stretch[1]]
                self.in_view_note = IN_VIEW.format(shown=_count(len(every)),
                                                   total=_count(self.sounding_total))
            else:                             # no section view to follow
                centre = framed.s if framed is not None else every[0].s
                near = sorted(every, key=lambda p: abs(p.s - centre))[:SOUNDING_LIMIT]
                every = sorted(near, key=lambda p: p.s)
                self.in_view_note = SOME_SHOWN.format(shown=_count(len(every)),
                                                      total=_count(self.sounding_total))
        self.soundings = every
        self.columns = sorted(self.boreholes + self.soundings, key=lambda p: p.s)

    def _section_stretch(self) -> tuple[float, float] | None:
        stretch = getattr(self.dock, "visible_stretch", None)
        return stretch() if stretch is not None else None

    def _choose_soundings(self) -> None:
        self._pick_soundings()
        self.canvas.column_rects = []
        self._redraw()

    def _section_view_changed(self) -> None:
        """The section was zoomed or panned: a towed line follows it."""
        if self.profile_id is None or self.sounding_total <= SOUNDING_LIMIT or \
                not self.isVisible():
            return
        before = [id(p) for p in self.soundings]
        self._pick_soundings()
        if [id(p) for p in self.soundings] != before:
            self._redraw()
        else:
            self.update_notes()

    def is_highlight(self, p) -> bool:
        """``p`` is the clicked column (a borehole and a sounding entry are told apart)."""
        return self.highlight is not None and p.kind == self.highlight_kind and \
            (p.entry, p.label) == tuple(self.highlight)

    def is_hidden(self, point) -> bool:
        return borehole_key(point) in self.hidden

    def set_hidden(self, keys, hidden: bool, *_args) -> None:
        """Hide or show boreholes and soundings in this profile's section, on the panel's
        undo stack (as the section's right-click); the viewer follows (refresh)."""
        if self.profile_id is not None:
            keys = list(keys)
            sounding_keys = {borehole_key(p) for p in self._all_soundings}
            n_s = sum(1 for k in keys if k in sounding_keys)
            from .dock import counted, hidden_words
            what = counted(len(keys) - n_s, n_s)
            message = (f"{what} hidden in this section" if hidden else f"{what} shown again")
            self.dock._set_hidden(keys, hidden, message,
                                  what=hidden_words(len(keys) > n_s, n_s > 0).lower())

    # -- the look shared with the section (kept in the borehole and soundings entries) -------
    def _entries(self):
        from ..ui.context_dialog import read_settings
        return read_settings(self.project)

    def _sync_look(self) -> None:
        """Switches from the borehole and soundings entries (the section's settings)."""
        settings = self._entries()
        self._syncing = True
        try:
            entries = list(settings.boreholes) + list(settings.soundings)
            self.show_check["text"].setChecked(any(e.layer_text for e in entries))
            if entries:
                self.column_spin.setValue(int(entries[0].column_px))
                self.opacity_spin.setValue(float(entries[0].opacity))
                self.track_spin.setValue(int(entries[0].track_px))
                for key, box in self.label_check.items():
                    box.setChecked(key in entries[0].labels)
            self._rebuild_curves({k for b in settings.boreholes for k in b.section_curves}
                                 | {sounding_curve_key(s) for s in settings.soundings if s.curve})
        finally:
            self._syncing = False

    def label_parts(self) -> tuple:
        """The label parts ticked (of ``LABEL_PARTS``, in that order)."""
        return tuple(k for k in LABEL_PARTS if self.label_check[k].isChecked())

    def track_px(self) -> int:
        """A curve track's width here: ``TRACK_FACTOR`` times the section's."""
        return self.track_spin.value() * TRACK_FACTOR

    def _look_changed(self) -> None:
        """Layer text, curves, labels, a width or the opacity changed here: the section
        follows. What must fit changes with them: the view is fitted again, unless the user
        zoomed or panned since the last fit."""
        refit = not self.canvas.navigated
        if self._syncing:
            self._redraw(refit=refit)
            return
        from ..ui.context_dialog import write_settings
        settings = self._entries()
        from .context_layers import borehole_views
        chosen = self.chosen_curves()
        shown = set(self._curve_checks)           # curves of this profile (others are kept)
        for b in settings.boreholes:
            prefixes = tuple(f"{t.layer_id}:" for t in b.curve_tables)
            b.layer_text = self.show_check["text"].isChecked()
            b.column_px = self.column_spin.value()
            b.opacity = round(self.opacity_spin.value(), 2)
            b.labels, b.track_px = list(self.label_parts()), self.track_spin.value()
            b.section_curves = [k for k in b.section_curves if k not in shown] + [
                k for k in chosen if k.startswith(prefixes)]
        for s in settings.soundings:              # the same look, and a curve onto the section
            key = sounding_curve_key(s)
            s.layer_text = self.show_check["text"].isChecked()
            s.column_px = self.column_spin.value()
            s.opacity = round(self.opacity_spin.value(), 2)
            s.labels, s.track_px = list(self.label_parts()), self.track_spin.value()
            if key in shown:
                s.curve = key in chosen
        write_settings(self.project, settings)
        if settings.soundings and hasattr(self.dock.provider, "set_sounding_views"):
            # patched first, without a redraw: the boreholes' patch below redraws once
            self.dock.provider.set_sounding_views(dict(enumerate(settings.soundings)),
                                                  redraw=False)
        self.dock.provider.set_borehole_views(borehole_views(settings))
        self._redraw(refit=refit)

    def curve_check(self, key: str):
        return self._curve_checks.get(key)

    def _rebuild_curves(self, keep: set) -> None:
        for box in self._curve_checks.values():
            self.curves_layout.removeWidget(box)
            box.deleteLater()
        self._curve_checks = {}
        seen = self._curve_names()
        for key, text in seen.items():
            box = QCheckBox(text)
            box.setChecked(key in keep)
            box.toggled.connect(lambda _c: self._look_changed())
            self.curves_layout.addWidget(box)
            self._curve_checks[key] = box
        self.curves_box.setVisible(bool(seen))

    def _curve_names(self) -> dict:
        """Curve key -> its shown name, of the profile's boreholes and soundings (a
        sounding's resistivity curve: "Resistivity Ω·m", once for its entry)."""
        seen = {}
        for p in self.boreholes + self._all_soundings:
            for c in p.curves:
                seen.setdefault(c.key, f"{c.name} {c.unit}".strip())
        return seen

    def chosen_curves(self) -> list[str]:
        return [k for k, box in self._curve_checks.items() if box.isChecked()]

    def curve_styles(self) -> dict:
        """The curve styles by key; a sounding's resistivity curve nobody styled is drawn on
        a logarithmic scale."""
        styles = dict(self.items.curve_styles) if self.items is not None else {}
        for p in self._all_soundings:
            for c in p.curves:
                styles.setdefault(c.key, CurveStyle(log=True))
        return styles

    def curve_ranges(self, keys) -> dict:
        styles = self.curve_styles()
        out = {}
        for key in keys:
            style = styles.get(key)
            rng = data_range([c for p in self.columns for c in p.curves if c.key == key],
                             bool(style and style.log))
            if rng is not None:
                out[key] = rng
        return out

    def _profile_changed(self, profile_id) -> None:
        if profile_id:
            self.show_profile(profile_id, None)

    # -- modes ---------------------------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.mode_combo.blockSignals(True)
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(mode)))
        self.mode_combo.blockSignals(False)
        self.ve_spin.setEnabled(mode == "true")
        self._redraw()

    def set_axis(self, axis: str) -> None:
        if self.local and axis == "elevation":      # asked for, on a profile without heights
            self._elevation_asked = self.profile_id
            self.local = False
        self.axis = axis
        self._show_axis()
        self._redraw()

    @property
    def axis(self) -> str:
        """The vertical axis drawn: the chosen one; depth for the soundings of a profile
        without heights (``local``)."""
        return "depth" if self.local else self.chosen_axis

    @axis.setter
    def axis(self, axis: str) -> None:
        self.chosen_axis = axis

    def _show_axis(self) -> None:
        """The Axis box shows the axis drawn (and on a profile without heights, why)."""
        self.axis_combo.blockSignals(True)
        self.axis_combo.setCurrentIndex(max(0, self.axis_combo.findData(self.axis)))
        self.axis_combo.blockSignals(False)
        self.axis_combo.setToolTip(NO_HEIGHTS_TIP if self.local else "")

    def is_auto_ve(self) -> bool:
        return self.ve_spin.value() <= self.ve_spin.minimum()

    def show_auto_ve(self, ve: float) -> None:
        """The box itself says what Auto chose."""
        from ..core.numbers import fmt_trim
        self.ve_spin.setSpecialValueText(f"Auto ({fmt_trim(ve, 1)}×)")
        self.ve_spin.setToolTip(f"Vertical exaggeration: Auto, now {fmt_trim(ve, 1)}× (fills "
                                "the window)")

    def view_changed(self) -> None:
        """A zoom: a typed VE follows it; Auto stays Auto (the corner shows the VE now)."""
        if self.mode == "true" and self.canvas.transform is not None and not self.is_auto_ve():
            self.ve_spin.blockSignals(True)
            self.ve_spin.setValue(vertical_exaggeration(self.canvas.transform))
            self.ve_spin.blockSignals(False)

    def _redraw(self, refit: bool = True) -> None:
        self._save_if_changed()
        if refit or self.canvas.transform is None:
            self.canvas.fit_view()
        self.show_readout([])
        self.canvas.update()

    def notes(self) -> list[str]:
        """What the status line says besides the hover readout: which soundings of a towed
        line are shown, columns without a height, columns out of view (even spacing), labels
        left out for want of room."""
        out = [self.in_view_note] if self.in_view_note else []
        missing = [p.label for p in self.columns
                   if self.axis == "elevation" and self.canvas._z_top(p) is None]
        if missing:
            out.append(f"No height: {', '.join(missing)} (shown in depth mode)")
        left, right = self.canvas.off_view()
        one, many = self._column_words()
        if right:
            out.append(f"1 more {one} to the right (drag to see it)" if right == 1 else
                       f"{right} more {many} to the right (drag to see them)")
        if left:
            out.append(f"1 more {one} to the left" if left == 1 else
                       f"{left} more {many} to the left")
        if self.mode == "true" and self.canvas.overlapping:
            out.append(OVERLAP_NOTE)
        dropped = self.canvas.dropped_labels
        if len(dropped) > DROPPED_NAMED:              # a towed line: a count, not a list
            out.append(f"{len(dropped)} labels left out for want of room (hover a column)")
        elif dropped:
            out.append(f"Labels left out: {', '.join(dropped)}")
        return out

    def _column_words(self) -> tuple[str, str]:
        """What the columns shown are, in one and in many: boreholes, soundings or both."""
        kinds = {p.kind for p in self.columns}
        if kinds == {"sounding"}:
            return "sounding", "soundings"
        if kinds == {"borehole", "sounding"}:
            return "column", "columns"
        return "borehole", "boreholes"

    def show_readout(self, lines: list[str]) -> None:
        self._readout = list(lines)
        self.update_notes()

    def update_notes(self) -> None:
        """The status line: the hover readout, then the notes (set only when it changed)."""
        parts = ([" · ".join(self._readout)] if getattr(self, "_readout", None) else [])
        text = "    ".join(parts + self.notes())
        if self.status.text() != text:
            self.status.setText(text)

    # -- styles --------------------------------------------------------------------------------
    def _kinds(self) -> tuple[bool, bool]:
        """Whether the profile shows boreholes, and soundings."""
        return bool(self.boreholes), bool(self._all_soundings)

    def _show_kinds(self) -> None:
        """Title and style button name what the profile shows."""
        boreholes, soundings = self._kinds()
        what = "Boreholes and soundings" if boreholes and soundings else \
            "Soundings" if soundings else "Boreholes"
        self.setWindowTitle(f"{what} – {self.profile_name}")
        only = soundings and not boreholes
        self.style_btn.setText("Soundings Style…" if only else "Borehole Style…")
        self.style_btn.setToolTip("The colours of the soundings' resistivity: their layer "
                                  "table's style, or their own colour scale" if only else
                                  "The style of the boreholes' interval tables"
                                  + (" and of the soundings' layer tables" if soundings else ""))

    def _style_entries(self) -> list:
        """(index, entry, is_sounding) with a table to style: the borehole entries, and the
        soundings entries of this profile's soundings."""
        from ..ui.context_dialog import read_settings
        settings = read_settings(self.project)
        shown = {p.entry for p in self._all_soundings}
        return [(i, b, False) for i, b in enumerate(settings.boreholes) if b.log_layer_id] + [
            (i, s, True) for i, s in enumerate(settings.soundings)
            if s.log_layer_id and i in shown]

    def _style_menu(self) -> None:
        entries = self._style_entries()
        if not entries:
            boreholes, soundings = self._kinds()
            self.status.setText(
                "No soundings entry has a layer table (Context Layers… → Soundings)."
                if soundings and not boreholes else
                "No borehole entry has an interval table (Context Layers…).")
            return
        if len(entries) == 1:
            self.open_style(*entries[0])
            return
        menu = QMenu(self)
        for i, b, sounding in entries:
            layer = self.project.mapLayer(b.log_layer_id)
            name = layer.name() if layer else b.log_layer_id
            menu.addAction(name, lambda i=i, b=b, s=sounding: self.open_style(i, b, s))
        menu.exec(self.cursor().pos())

    def open_style(self, index: int, entry, sounding: bool = False) -> None:
        from ..ui.borehole_style_dialog import BoreholeStyleDialog
        if sounding and entry.colour == "own":
            self.open_scale(index)
            return
        try:
            if sounding:
                from .sounding_draw import style_hidden_note
                dlg = BoreholeStyleDialog(self.project, entry, [],
                                          self.dock.provider.notify_changed, self,
                                          title="Soundings style",
                                          shown_note=style_hidden_note(entry, self.layers))
            else:
                ids = [p.label for p in self.boreholes if p.entry == index]
                dlg = BoreholeStyleDialog(self.project, entry, ids,
                                          self.dock.provider.notify_changed, self,
                                          self.profile_name)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        dlg.exec()
        dlg.deleteLater()

    def open_scale(self, index: int) -> None:
        """The colour scale of soundings entry ``index`` (Colours: Own scale): ramp, minimum,
        maximum, logarithmic; Apply and OK save it to the entry and redraw."""
        from ..ui.soundings_scale import edit_own_scale
        values = [v for p in self._all_soundings if p.entry == index and p.values is not None
                  for v in p.values]

        def save(scale_dict: dict) -> None:
            from ..ui.context_dialog import write_settings
            settings = self._entries()
            if index >= len(settings.soundings):
                return
            settings.soundings[index].scale = scale_dict
            write_settings(self.project, settings)
            self.dock.provider.set_sounding_views(dict(enumerate(settings.soundings)))

        settings = self._entries()
        if index < len(settings.soundings):
            edit_own_scale(settings.soundings[index], values, save, self)

    def _curve_style(self) -> None:
        from ..ui.curve_style_dialog import CurveStyleDialog
        names = self._curve_names()
        if not names:
            self.status.setText("No curves for these boreholes (Context Layers…).")
            return
        dlg = CurveStyleDialog(self.project, names, self.dock.provider.notify_changed, self)
        dlg.exec()
        dlg.deleteLater()

    # -- options -------------------------------------------------------------------------------
    def options(self) -> dict:
        return {"mode": self.mode, "axis": self.chosen_axis, "ve": self.ve_spin.value(),
                "show": {k: b.isChecked() for k, b in self.show_check.items()},
                "font": self.font_button.textFormat().toQFont().toString(),
                "font_size": self.font_button.textFormat().size(),
                "font_colour": self.font_button.textFormat().color().name()}

    def save_options(self) -> None:
        text = json.dumps(self.options())
        self.project.writeEntry(SCOPE, OPTIONS_KEY, text)
        self._saved_options = text

    def _save_if_changed(self) -> None:
        """Options go into the project when they change (not on close: by then the project
        may already be cleared or another one loaded)."""
        if getattr(self, "_detached", True) or not hasattr(self, "_saved_options"):
            return
        if json.dumps(self.options()) != self._saved_options:
            self.save_options()

    def load_options(self) -> None:
        text, ok = self.project.readEntry(SCOPE, OPTIONS_KEY, "")
        try:
            data = json.loads(text) if ok and text else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        mode = data.get("mode") if data.get("mode") in ("true", "even") else "true"
        axis = data.get("axis") if data.get("axis") in ("elevation", "depth") else "elevation"
        self.mode, self.axis = mode, axis
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(mode)))
        self.axis_combo.setCurrentIndex(max(0, self.axis_combo.findData(axis)))
        self.ve_spin.setEnabled(mode == "true")
        if isinstance(data.get("ve"), (int, float)):
            self.ve_spin.setValue(float(data["ve"]))
        # (labels saved here by 0.17 are not read: they are kept in the entries now)
        for key, value in (data.get("show") or {}).items():
            if key in self.show_check and isinstance(value, bool):
                self.show_check[key].setChecked(value)
        if isinstance(data.get("font"), str):
            fmt = self.font_button.textFormat()
            font = QFont()
            if font.fromString(data["font"]):
                fmt.setFont(font)
            if isinstance(data.get("font_size"), (int, float)):
                fmt.setSize(float(data["font_size"]))
            if isinstance(data.get("font_colour"), str):
                fmt.setColor(QColor(data["font_colour"]))
            self.font_button.setTextFormat(fmt)

    def closeEvent(self, event):
        QgsSettings().setValue(GEOMETRY_KEY, self.saveGeometry())
        super().closeEvent(event)

    def detach(self) -> None:
        """Stop following the section (the plugin unloads or the project changes)."""
        self._detached = True
        for signal, slot in ((self.dock.profile_changed, self._profile_changed),
                             (getattr(self.dock, "section_view_changed", None),
                              self._section_view_changed)):
            try:
                if signal is not None:
                    signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        if self.refresh in self.dock.provider.on_change:
            self.dock.provider.on_change.remove(self.refresh)


#: the axis labels' size against the application's font: 10 px beside QGIS's default 12 px
AXIS_FONT_RATIO = 10 / 12


def _axis_font(painter) -> QFont:
    """The axes' font: a little smaller than the application's, so it follows QGIS's font
    size setting (10 px at the default size)."""
    from qgis.PyQt.QtGui import QFontInfo
    from qgis.PyQt.QtWidgets import QApplication
    font = QFont(painter.font())
    font.setPixelSize(max(6, round(QFontInfo(QApplication.font()).pixelSize() * AXIS_FONT_RATIO)))
    return font


def _axis_font_metrics(painter):
    from qgis.PyQt.QtGui import QFontMetricsF
    return QFontMetricsF(_axis_font(painter), painter.device())


def clear_of_title(span, title_right: float):
    """A label's (x0, x1) moved right so it starts after the axis title, when it would run
    over it; else unchanged."""
    x0, x1 = span
    return span if x0 >= title_right else (title_right, title_right + (x1 - x0))


def overlaps_neighbours(areas) -> bool:
    """Whether a column's drawn area (its curve tracks, layer text) reaches over another
    column: ``areas`` are (area, column) rectangles."""
    for i, (a, _c) in enumerate(areas):
        for j, (_a, d) in enumerate(areas):
            if i != j and a.left() < d.right() - 1 and a.right() > d.left() + 1:
                return True
    return False


def choose_viewer_labels(spans, highlight=None, rows: int = 1) -> list:
    """Row (0 = nearest the columns) of each column label, or None when there is no room:
    ``spans`` are their (x0, x1); the clicked column first, then left to right
    (``context_render.place_labels``)."""
    from .context_render import place_labels
    return place_labels([(a, b, 0 if i == highlight else 1)
                         for i, (a, b) in enumerate(spans)], rows)


def _hung_from(soundings: list, line) -> list:
    """Soundings of a local section with the height of its drawn line (as the section hangs
    them, ``data.without_heights``): their own heights mean nothing there."""
    from .data import without_height
    if line is None or not len(line[0]):
        return [without_height(p) for p in soundings]
    return [without_height(p, float(np.interp(p.s, *line))) for p in soundings]


def _count(n: int) -> str:
    """A count in the user's locale ("3,412", "3.412")."""
    from qgis.PyQt.QtCore import QLocale
    return QLocale().toString(int(n))


def tick_text(value: float) -> str:
    """An axis tick in QGIS's locale ("0,5", "180")."""
    from ..core.numbers import fmt_trim
    return fmt_trim(value, 3)
