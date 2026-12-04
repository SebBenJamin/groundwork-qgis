"""Boreholes, soundings and plain points drawn on the section (glyphs only; labels are
placed by ``context_render``)."""
from __future__ import annotations

import numpy as np
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF

from ..core.borehole_curves import data_range
from ..core.context import collar_height
from .borehole_draw import ColumnOptions, SymbolPool, column_depth, draw_borehole, draw_flag
from .context_render import line_pen, mm

COLUMN_WIDTH = 2.5          # mm: boreholes without a Context layers entry (older callers)
SECTION_TRACK_PX = 30       # a curve track on the section, unless its entry says another
FLAG_MM = 1.4
DIAMOND_HALF = 1.2          # mm
STICK_RGB = (60, 60, 60)    # point with a depth field: a stick down to that depth
STICK_WIDTH = 0.6           # mm


def _diamond(painter, x: float, y: float, half: float) -> None:
    painter.setPen(QPen(QColor(0, 0, 0), 1))
    painter.setBrush(QBrush(QColor(0, 0, 0)))
    painter.drawPolygon(QPolygonF([QPointF(x, y - half), QPointF(x + half, y),
                                   QPointF(x, y + half), QPointF(x - half, y)]))


def column_px(rc, items, p) -> float:
    """The width of borehole or sounding ``p``'s column from its entry, in pixels (a
    sounding of a dense line is drawn narrower: ``sounding_draw.column_width_px``)."""
    if p.kind == "sounding":
        setting = items.sounding_views.get(p.entry)
        return float(setting.column_px) if setting is not None else mm(rc, COLUMN_WIDTH)
    view = items.borehole_views.get(p.entry)
    return float(view.column_px) if view is not None else mm(rc, COLUMN_WIDTH)


CHAR_PX = 6.0               # a layer-text character, for hit tests and tie-strip room


def right_extent_px(items, p) -> float:
    """How far the section draws right of borehole ``p``'s column: its curve tracks and
    layer text (pixels; the text estimated from its longest line)."""
    from .borehole_draw import TEXT_GAP_PX, TRACK_GAP_PX, shown_curve_keys
    if p.kind == "sounding":
        return _sounding_extent_px(items, p)
    view = items.borehole_views.get(p.entry)
    if view is None:
        return 0.0
    px = len(shown_curve_keys(p, view.curve_keys)) * (track_px(view) + TRACK_GAP_PX)
    if view.layer_text:
        px += TEXT_GAP_PX + CHAR_PX * max((len(iv.text) for iv in p.log), default=0)
    return px


def _sounding_extent_px(items, p) -> float:
    from .borehole_draw import TEXT_GAP_PX, TRACK_GAP_PX, shown_curve_keys
    from .sounding_draw import layer_texts
    setting = items.sounding_views.get(p.entry)
    if setting is None:
        return 0.0
    px = len(shown_curve_keys(p, _sounding_curve_keys(setting))) * (track_px(setting)
                                                                    + TRACK_GAP_PX)
    if setting.layer_text:
        px += TEXT_GAP_PX + CHAR_PX * max((len(iv.text) for iv in layer_texts(p)), default=0)
    return px


def track_px(view) -> float:
    """The width of a curve track of this entry (a borehole view or a sounding setting)."""
    return float(getattr(view, "track_px", SECTION_TRACK_PX) or SECTION_TRACK_PX)


def point_labels(items, p) -> tuple:
    """The label parts of borehole or sounding ``p`` from its entry (the viewer's Labels
    box sets them); a plain point, or a column without an entry: its name."""
    views = {"sounding": items.sounding_views, "borehole": items.borehole_views}
    view = views.get(p.kind, {}).get(p.entry)
    return tuple(getattr(view, "labels", ("name",))) if view is not None else ("name",)


def _sounding_curve_keys(setting) -> tuple:
    from ..core.context_settings import sounding_curve_key
    return (sounding_curve_key(setting),) if setting.curve else ()


def section_options(rc, items, p) -> ColumnOptions:
    if p.kind == "sounding":
        setting = items.sounding_views.get(p.entry)
        if setting is None:
            return ColumnOptions(width_px=mm(rc, COLUMN_WIDTH))
        return ColumnOptions(width_px=float(setting.column_px), opacity=setting.opacity,
                             layer_text=setting.layer_text,
                             curve_keys=_sounding_curve_keys(setting),
                             track_px=track_px(setting))
    view = items.borehole_views.get(p.entry)
    if view is None:
        return ColumnOptions(width_px=mm(rc, COLUMN_WIDTH))
    return ColumnOptions(width_px=float(view.column_px), opacity=view.opacity,
                         layer_text=view.layer_text, curve_keys=tuple(view.curve_keys),
                         track_px=track_px(view))


def section_ranges(items) -> dict:
    """Each curve key's scale over the profile's boreholes and soundings (the style's
    min/max win later)."""
    out = {}
    keys = {k for v in items.borehole_views.values() for k in v.curve_keys}
    keys |= {k for v in items.sounding_views.values() for k in _sounding_curve_keys(v)}
    for key in keys:
        style = items.curve_styles.get(key)
        rng = data_range([c for p in items.points for c in p.curves if c.key == key],
                         bool(style and style.log))
        if rng is not None:
            out[key] = rng
    return out


def draw_points(painter, rc, wt, items, surface, host_layers=()) -> None:
    """``host_layers``: the viewed profile's snapshot layers (soundings take their colour
    scale from them, ``sounding_draw.sounding_colours``)."""
    if not items.points or surface is None or len(surface[0]) < 1:
        return
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    half = mm(rc, DIAMOND_HALF)
    ranges = section_ranges(items)
    soundings = _SoundingLook(rc, wt, items, host_layers, painter)
    with SymbolPool(rc) as pool:
        _draw_all(painter, rc, wt, items, surface, half, ranges, pool, soundings)


class _SoundingLook:
    """What drawing a frame's soundings needs once: each entry's colours, the spacing of
    the columns and the visible stretch (columns outside it are not drawn). Points come
    sorted by chainage, so a column wholly on its predecessor's pixels is left out."""

    def __init__(self, rc, wt, items, host_layers, painter):
        from .sounding_draw import EntryColours, bounds_m, neighbour_widths
        self.rc, self.items, self.wt = rc, items, wt
        self.colours = EntryColours(items, host_layers)      # entry -> colour of a value
        self._last: dict[int, tuple[int, int]] = {}         # entry -> last pixel span drawn
        has = any(p.kind == "sounding" for p in items.points)
        self.bounds = bounds_m(items.points) if has else {}
        self.beside = neighbour_widths(items.points, self.bounds, self._to_px,
                                       lambda q: column_px(rc, items, q)) if has else None
        clip = painter.clipBoundingRect() if painter.hasClipping() else None
        self.span = None if clip is None or clip.isEmpty() else (clip.left(), clip.right())

    def _to_px(self, s: float) -> float:
        return self.wt.map(QPointF(s, 0.0)).x()

    def limits(self, p) -> tuple | None:
        """Pixel x half-way to the neighbouring places, left and right (``limits_px``)."""
        from .sounding_draw import limits_px
        return limits_px(self.bounds.get(id(p)), self._to_px)

    def skipped(self, x: float, p, opts) -> bool:
        """Not drawn: outside the visible stretch, or (a plain column of a line denser than
        the pixels) on pixel columns the previous column of its entry already covers."""
        if self.span is not None:
            reach = column_px(self.rc, self.items, p) / 2 + right_extent_px(self.items, p) + 8
            if x + reach < self.span[0] or x - reach > self.span[1]:
                return True
        if opts.layer_text or opts.curve_keys:
            return False
        from .sounding_draw import column_span
        left, right = column_span(x, opts.width_px, None, self.limits(p))
        last = self._last.get(p.entry)
        if last is not None and last[0] <= left and right <= last[1]:
            return True
        self._last[p.entry] = (left, right)
        return False


def _draw_all(painter, rc, wt, items, surface, half, ranges, pool, soundings) -> None:
    from .sounding_draw import draw_sounding
    for p in items.points:
        z_surf = float(np.interp(p.s, *surface))
        z_top = collar_height(p.z_top, None, z_surf)[0]
        top = wt.map(QPointF(p.s, z_top))
        x = top.x()
        if p.kind == "sounding" and column_depth(p) > 0:
            opts = section_options(rc, items, p)
            if soundings.skipped(x, p, opts):
                continue
            draw_sounding(painter, rc, x, lambda d, s=p.s, z=z_top: wt.map(QPointF(s, z - d)).y(),
                          p, opts, soundings.colours(p.entry),
                          items.curve_styles, ranges, None, soundings.limits(p),
                          soundings.beside(p))
            if p.flagged:
                draw_flag(painter, x, top.y(), mm(rc, FLAG_MM))
        elif p.kind == "borehole" and column_depth(p) > 0:
            draw_borehole(painter, rc, x, lambda d, s=p.s, z=z_top: wt.map(QPointF(s, z - d)).y(),
                          p, section_options(rc, items, p), items.curve_styles, ranges, pool)
            if p.flagged:
                draw_flag(painter, x, top.y(), mm(rc, FLAG_MM))
        else:
            y = wt.map(QPointF(p.s, z_surf)).y()
            if p.depth:
                painter.setPen(line_pen(rc, STICK_RGB, STICK_WIDTH))
                bottom = wt.map(QPointF(p.s, z_surf - p.depth)).y()
                painter.drawLine(QPointF(x, y), QPointF(x, bottom))
            _diamond(painter, x, y, half)
