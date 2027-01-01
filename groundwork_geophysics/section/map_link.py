"""Map side of the section panel: a marker following the section cursor, the way of the
shown channel of an array radar, and a map tool that opens profiles (and the channel of a
swath) by clicking them and moves the section guide line on hover."""
from __future__ import annotations

import math
from contextlib import nullcontext

import numpy as np
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry,
                       QgsPointXY, QgsProject)
from qgis.gui import QgsMapTool, QgsRubberBand, QgsVertexMarker
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QApplication

PICK_PX = 10        # click distance (pixels) that selects a profile line
HOVER_PX = 30       # mouse distance (pixels) from the open profile that moves the guide
#: a click with Pick Profile on Map that finds nothing
NOTHING_NEAR = "No profile or channel within reach of the click: zoom in."
BOREHOLE_PICK_PX = 6  # click distance (pixels) that opens a borehole of the open profile
TRACK_WIDTH = 2     # pen width (pixels) of the shown channel's way on the map


def _store_crs(dock) -> QgsCoordinateReferenceSystem | None:
    if dock.provider is None:
        return None
    return QgsCoordinateReferenceSystem(dock.provider.store.crs_authid)


def _transform(src, dst) -> QgsCoordinateTransform | None:
    """Transform between two CRSs, or ``None`` when no transform is needed."""
    if src is None or dst is None or not src.isValid() or not dst.isValid() or src == dst:
        return None
    return QgsCoordinateTransform(src, dst, QgsProject.instance())


def shown_place(provider, profile):
    """Where the channel shown on ``profile`` ran (``core.channel_place``); None for a profile
    without channels, or with its channels as separate layers: the line counts."""
    place_of = getattr(provider, "channel_place", None)
    try:
        return None if place_of is None else place_of(profile)
    except Exception:                               # the store is gone or cannot be read
        return None


def cursor_xy(provider, profile, s: float) -> tuple[float, float, bool]:
    """(x, y, on a channel): the map position (store CRS) of the section's cursor at distance
    ``s`` along ``profile``: on the way of the channel shown when the profile has channels
    (then to the centimetre), else on its line. The map's marker and the readout's X and Y
    both ask here."""
    place = shown_place(provider, profile)
    x, y = (float(v) for v in (profile.chainage if place is None else place).to_xy(s))
    return x, y, place is not None


class ProfilePickTool(QgsMapTool):
    """Click a profile line to open it, or a channel of an array radar's swath to open its
    profile with that channel shown; hover near the open profile to move the guide; Esc ends
    the tool."""

    def __init__(self, map_canvas, dock):
        super().__init__(map_canvas)
        self.dock = dock
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _to_store(self, map_point, px: float):
        """(x, y) of ``map_point`` in the store CRS and ``px`` pixels as store distance."""
        canvas = self.canvas()
        mupp = canvas.mapUnitsPerPixel()
        p0 = QgsPointXY(map_point)
        p1 = QgsPointXY(p0.x() + px * mupp, p0.y())
        tr = _transform(canvas.mapSettings().destinationCrs(), _store_crs(self.dock))
        if tr is not None:
            try:
                p0, p1 = tr.transform(p0), tr.transform(p1)
            except Exception:                       # outside the CRS' valid area
                return None, 0.0
        return np.array([p0.x(), p0.y()]), math.hypot(p1.x() - p0.x(), p1.y() - p0.y())

    def profile_at(self, map_point):
        """Nearest profile within ``PICK_PX`` of ``map_point``, or ``None``."""
        hit = self._line_at(map_point)
        return None if hit is None else hit[1]

    def target_at(self, map_point) -> tuple[str, str | None] | None:
        """(profile id, dataset id) a click at ``map_point`` opens: the channel of an array
        radar that ran nearest, when one ran within ``PICK_PX`` (its swath may lie under a
        time slice: only the ways count, and among swaths the channels' ways, not the
        profiles' lines); else the nearest profile line within ``PICK_PX`` with no channel
        (None), as for any profile. A profile without channels (or with its channels as
        separate layers) whose line lies nearer than every channel is opened as before.
        None when nothing is that near."""
        line = self._line_at(map_point)
        provider = self.dock.provider
        at = getattr(provider, "channel_at", None)
        if at is None:
            return None if line is None else (line[1].id, None)
        xy, tol = self._to_store(map_point, PICK_PX)
        channel = None
        if xy is not None:
            # the first click on swaths not looked at before may read their channels'
            # positions from the files
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                channel = at(xy, tol)
            finally:
                QApplication.restoreOverrideCursor()
        if channel is not None and (line is None or channel[2] <= line[0]
                                    or provider.channel_group(line[1].id) is not None):
            return channel[0], channel[1]
        return None if line is None else (line[1].id, None)

    def _line_at(self, map_point):
        """(distance, profile) of the nearest profile line within ``PICK_PX``, or None."""
        if self.dock.provider is None:
            return None
        xy, tol = self._to_store(map_point, PICK_PX)
        if xy is None:
            return None
        best = None
        for profile in self.dock.provider.store.profiles():
            try:
                _, offset = profile.chainage.project(xy)
            except ValueError:                      # degenerate geometry
                continue
            dist = abs(float(offset[0]))
            if dist <= tol and (best is None or dist < best[0]):
                best = (dist, profile)
        return best

    def borehole_at(self, map_point) -> tuple[int, str] | None:
        """(entry, label) of a borehole of the open profile within ``BOREHOLE_PICK_PX`` of
        ``map_point`` (compared as chainage and offset), or ``None``."""
        hit = self.column_at(map_point)
        return None if hit is None or hit[0] != "borehole" else hit[1:]

    def column_at(self, map_point) -> tuple[str, int, str] | None:
        """(kind, entry, label) of the borehole or sounding of the open profile nearest to
        ``map_point`` within ``BOREHOLE_PICK_PX`` (compared as chainage and offset), or
        ``None``; ``entry`` indexes the boreholes or the soundings by ``kind``."""
        profile = self.dock.current_profile()
        if profile is None or self.dock.provider is None:
            return None
        xy, tol = self._to_store(map_point, BOREHOLE_PICK_PX)
        if xy is None:
            return None
        try:
            s, offset = profile.chainage.project(xy)
            items = self.dock.provider.drawn_context(profile.id)
        except Exception:                           # degenerate geometry or no context
            return None
        best = None
        for p in (items.points if items is not None else []):
            if p.kind not in ("borehole", "sounding"):
                continue
            dist = math.hypot(float(s[0]) - p.s, float(offset[0]) - p.offset)
            if dist <= tol and (best is None or dist < best[0]):
                best = (dist, p)
        return None if best is None else (best[1].kind, best[1].entry, best[1].label)

    def chainage_at(self, map_point) -> float | None:
        """Chainage on the open profile within ``HOVER_PX`` of ``map_point``, or ``None``."""
        profile = self.dock.current_profile()
        if profile is None:
            return None
        xy, tol = self._to_store(map_point, HOVER_PX)
        if xy is None:
            return None
        s, offset = profile.chainage.project(xy)
        return float(s[0]) if abs(float(offset[0])) <= tol else None

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        reading = getattr(getattr(self.dock.provider, "store", None), "reading", None)
        with nullcontext() if reading is None else reading():   # the file opened once
            hit = self.column_at(event.mapPoint())
            target = None if hit is not None else self.target_at(event.mapPoint())
        if hit is not None:
            self.dock.column_clicked(*hit)
            return
        if target is None:                          # said, not silent: the user zooms in
            say = getattr(getattr(self.dock, "layer_list", None), "say", None)
            if say is not None:
                say(NOTHING_NEAR)
            return
        profile_id, dataset_id = target
        if dataset_id is not None:                  # the channel first: one drawing
            self.dock.provider.set_shown_channel(profile_id, dataset_id)
        if dataset_id is None or self.dock.current_profile_id() != profile_id:
            self.dock.open_profile(profile_id)      # an open swath keeps its view
        self.dock.show()
        self.dock.raise_()

    def canvasMoveEvent(self, event):
        self.dock.show_cursor(self.chainage_at(event.mapPoint()))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.canvas().unsetMapTool(self)        # the action's button is released with it
        else:
            super().keyPressEvent(event)

    def deactivate(self):
        if not sip.isdeleted(self.dock):
            self.dock.show_cursor(None)
        super().deactivate()


class MapLink:
    """Owns the map marker, the line along the shown channel and the pick tool; ``unload``
    removes them from the canvas. Marker and line are canvas items: no layer, nothing kept."""

    def __init__(self, iface, dock):
        self.dock = dock
        self.map_canvas = iface.mapCanvas()
        self.marker = QgsVertexMarker(self.map_canvas)
        self.marker.setIconType(QgsVertexMarker.IconType.ICON_CIRCLE)
        self.marker.setColor(QColor(200, 0, 0))
        self.marker.setFillColor(QColor(255, 255, 255, 160))
        self.marker.setIconSize(12)
        self.marker.setPenWidth(3)
        self.marker.setZValue(1000)
        self.marker.hide()
        # the way of the channel shown, in QGIS's own selection colour (Settings)
        self.track = QgsRubberBand(self.map_canvas, Qgis.GeometryType.Line)
        self.track.setColor(self.map_canvas.selectionColor())
        self.track.setWidth(TRACK_WIDTH)
        self.track.setZValue(999)
        self.track.hide()
        self._provider = None                       # the one whose changes the line follows
        self._track_timer = QTimer()                # steps in a burst: one line, the last
        self._track_timer.setSingleShot(True)
        self._track_timer.timeout.connect(self._update_track)
        self.tool = ProfilePickTool(self.map_canvas, dock)
        dock.cursor_moved.connect(self._cursor_moved)
        dock.cursor_left.connect(self._cursor_left)
        dock.zoom_map_requested.connect(self.zoom_to_profile)
        dock.channel_changed.connect(self._track_later)
        dock.profile_changed.connect(self._track_later)
        dock.visibilityChanged.connect(self._panel_shown)
        self.map_canvas.destinationCrsChanged.connect(self._track_later)
        self._track_later()

    def zoom_to_profile(self, profile_id: str) -> None:
        """Zoom the map to the profile's line with a margin, and flash the line."""
        from qgis.core import QgsRectangle
        try:
            profile = self.dock.provider.store.profile(profile_id)
        except (AttributeError, KeyError):
            return
        xy = profile.chainage.xy
        store_crs = _store_crs(self.dock)
        box = QgsRectangle(float(xy[:, 0].min()), float(xy[:, 1].min()),
                           float(xy[:, 0].max()), float(xy[:, 1].max()))
        tr = _transform(store_crs, self.map_canvas.mapSettings().destinationCrs())
        if tr is not None:
            try:
                box = tr.transformBoundingBox(box)
            except Exception:                           # outside the CRS' valid area
                return
        # a margin of a fifth of the line's longer side on each side, at least 10 map units
        # (a short, straight N–S or E–W line has a box of zero width)
        margin = max(0.2 * max(box.width(), box.height()), 10.0)
        self.map_canvas.setExtent(box.buffered(margin))
        self.map_canvas.refresh()
        line = QgsGeometry.fromPolylineXY([QgsPointXY(float(x), float(y)) for x, y in xy])
        self.map_canvas.flashGeometries([line], store_crs)

    def _cursor_moved(self, s: float, _z: float) -> None:
        profile = self.dock.current_profile()
        if self.marker is None or profile is None or not 0.0 <= s <= profile.chainage.length:
            self._cursor_left()
            return
        point = QgsPointXY(*cursor_xy(self.dock.provider, profile, s)[:2])
        tr = _transform(_store_crs(self.dock),
                        self.map_canvas.mapSettings().destinationCrs())
        if tr is not None:
            try:
                point = tr.transform(point)
            except Exception:
                self._cursor_left()
                return
        self.marker.setCenter(point)
        self.marker.show()

    def _cursor_left(self) -> None:
        if self.marker is not None:
            self.marker.hide()

    def _place(self, profile):
        """Where the channel shown on ``profile`` ran, or None (``shown_place``)."""
        return shown_place(self.dock.provider, profile)

    def _panel_shown(self, shown: bool) -> None:
        if not shown:
            self._cursor_left()
        self._track_later()

    def _track_later(self, *_args) -> None:
        if self.track is not None:
            self._track_timer.start(0)

    def _follow(self, provider) -> None:
        """Hear of changes in ``provider`` (a moved line, another sideways distance)."""
        if provider is self._provider:
            return
        if self._provider is not None and self._track_later in self._provider.on_change:
            self._provider.on_change.remove(self._track_later)
        self._provider = provider
        if provider is not None and hasattr(provider, "on_change"):
            provider.on_change.append(self._track_later)

    def _update_track(self) -> None:
        """Draw the way of the channel the section shows, while the panel is open on a
        profile with channels; no line otherwise."""
        if self.track is None or sip.isdeleted(self.dock):
            return
        self._follow(self.dock.provider)
        profile = self.dock.current_profile()
        place = None if profile is None or not self.dock.isVisible() else self._place(profile)
        if place is None:
            self.track.hide()
            return
        line = QgsGeometry.fromPolylineXY([QgsPointXY(float(x), float(y))
                                           for x, y in place.path()])
        tr = _transform(_store_crs(self.dock), self.map_canvas.mapSettings().destinationCrs())
        try:
            if tr is not None:
                line.transform(tr)
        except Exception:                           # outside the CRS' valid area
            self.track.hide()
            return
        self.track.setColor(self.map_canvas.selectionColor())   # as the settings say now
        self.track.setToGeometry(line, None)
        self.track.show()

    def unload(self) -> None:
        self._track_timer.stop()
        self._follow(None)
        try:
            self.dock.cursor_moved.disconnect(self._cursor_moved)
            self.dock.cursor_left.disconnect(self._cursor_left)
            self.dock.zoom_map_requested.disconnect(self.zoom_to_profile)
            self.dock.channel_changed.disconnect(self._track_later)
            self.dock.profile_changed.disconnect(self._track_later)
            self.dock.visibilityChanged.disconnect(self._panel_shown)
        except (TypeError, RuntimeError):           # dock already gone
            pass
        try:
            self.map_canvas.destinationCrsChanged.disconnect(self._track_later)
        except (TypeError, RuntimeError):
            pass
        if self.track is not None:
            self.map_canvas.scene().removeItem(self.track)
            self.track = None
        if self.tool is not None:
            if self.map_canvas.mapTool() is self.tool:
                self.map_canvas.unsetMapTool(self.tool)
            self.tool.deleteLater()
            self.tool = None
        if self.marker is not None:
            self.map_canvas.scene().removeItem(self.marker)
            self.marker = None
