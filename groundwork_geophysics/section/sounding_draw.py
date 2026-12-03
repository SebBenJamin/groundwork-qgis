"""One sounding drawn as a resistivity column, for the section (and the viewer, 3D, plates).

A column at screen position ``x_px``: one box per layer down to the sounding's ``bottom``,
coloured by its resistivity (``sounding_colours``), paler below the depth of investigation
with a tick on both sides there; an outline, which a run of touching columns has along its
outer edge (top, bottom and the free ends) and, where two columns of ``MIN_DIVIDER_PX`` or
more meet, down the pixel column they share (each column draws that line over its own
depth, so a step between different bottoms is closed); depth
ticks, the curve track and layer text through the helpers ``draw_borehole`` uses.
Widths are screen pixels; ``y_of_depth`` maps depth below the top to pixel y. Boxes are
drawn on whole pixels without antialiasing, so columns of a dense line meet but never share
a pixel column."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import numpy as np
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPen

from ..core.borehole_curves import CurveStyle
from ..core.colors import ColorScale
from ..core.context import LogInterval
from ..core.dataset_types import FILL_KIND, READINGS_KINDS
from ..core.numbers import fmt_digits
from .borehole_draw import (HIGHLIGHT_RGB, OUTLINE_MM, OUTLINE_RGB, TEXT_GAP_PX, TICK_PX,
                            TRACK_GAP_PX, ColumnOptions, _pen, _texts, _ticks, _track,
                            shown_curve_keys)

FADE = 0.35                 # of the column's opacity, below the depth of investigation
MIN_OUTLINE_PX = 4.0        # narrower columns get no outline
#: two touching columns are split by a line only when both are this wide (a towed line of
#: narrower columns reads as one band, framed along its outer edge)
MIN_DIVIDER_PX = 8.0
UNIT = "Ω·m"
_CLEAR = QColor(0, 0, 0, 0)


# -- colours ----------------------------------------------------------------------------------
@dataclass(frozen=True)
class RendererColours:
    """A layer table's QGIS renderer as plain colours (safe for worker threads): the classes
    ``(lower, upper, (r, g, b, a))`` of a graduated renderer on the resistivity, or the one
    colour of any other renderer; neither when there is no usable renderer."""
    ranges: tuple = ()
    colour: tuple | None = None


def _rgba(colour) -> tuple:
    return colour.red(), colour.green(), colour.blue(), colour.alpha()


def _same_field(attribute: str, field: str) -> bool:
    name = (attribute or "").strip().strip('"')
    return not field or name.casefold() == field.casefold()


def renderer_colours(renderer, value_field: str = "") -> RendererColours:
    """``renderer`` (a ``QgsFeatureRenderer`` or None) as ``RendererColours``: a graduated
    renderer on ``value_field`` by its classes (switched-off classes left out), any other its
    first symbol's colour. Main thread."""
    if renderer is None:
        return RendererColours()
    from qgis.core import QgsGraduatedSymbolRenderer, QgsRenderContext
    if isinstance(renderer, QgsGraduatedSymbolRenderer) and \
            _same_field(renderer.classAttribute(), value_field):
        ranges = tuple((float(r.lowerValue()), float(r.upperValue()), _rgba(r.symbol().color()))
                       for r in renderer.ranges() if r.renderState() and r.symbol() is not None)
        if ranges:
            return RendererColours(ranges=ranges)
    try:
        symbols = renderer.symbols(QgsRenderContext())
    except Exception:                               # a broken renderer: no colour from it
        symbols = []
    return RendererColours(colour=_rgba(symbols[0].color())) if symbols else RendererColours()


def scale_colours(scale: ColorScale) -> Callable[[float], QColor]:
    """``scale`` as a colour per value, exactly as ``ColorScale.rgba`` colours a model (a
    value it cannot place is clear); one table lookup per value."""
    if scale.lut:
        table = np.asarray(scale.lut, dtype=np.uint8).reshape(-1, 4)
        n = len(table)

        def index(t: float) -> int:
            return int(np.rint(t * (n - 1)))
    else:
        from matplotlib import colormaps
        cmap = colormaps[scale.cmap]
        n = cmap.N
        table = np.rint(cmap(np.arange(n)) * 255).astype(np.uint8)

        def index(t: float) -> int:                 # as matplotlib maps a float in [0, 1]
            return min(int(t * n), n - 1)
    colours: list = [None] * n
    lo, hi, log = float(scale.vmin), float(scale.vmax), bool(scale.log)
    if log:
        lo, hi = math.log10(lo), math.log10(hi)

    def colour_of(value: float) -> QColor:
        v = float(value)
        if not math.isfinite(v) or (log and v <= 0):
            return _CLEAR
        t = ((math.log10(v) if log else v) - lo) / (hi - lo)
        i = index(min(1.0, max(0.0, t)))
        if colours[i] is None:
            colours[i] = QColor(*(int(c) for c in table[i]))
        return colours[i]
    return colour_of


def _graduated(ranges: tuple) -> Callable[[float], QColor]:
    classes = [(lo, hi, QColor(*rgba)) for lo, hi, rgba in ranges]

    def colour_of(value: float) -> QColor:
        v = float(value)
        return next((c for lo, hi, c in classes if lo <= v <= hi), _CLEAR)   # as QGIS
    return colour_of


def _layer_scale(layer) -> ColorScale | None:
    if layer.style.scale is not None:
        return layer.style.scale
    try:
        return ColorScale.auto(layer.mesh.values, log=True)
    except ValueError:
        return None


def scale_lender(setting, layers):
    """The section layer whose scale a sounding entry's columns take: its own visible fill,
    else the topmost visible resistivity model, as the tie strips take theirs (``layers`` in
    drawing order, the last on top; measured data never lend theirs); None without."""
    shown = [la for la in (layers or ()) if la.style.visible and la.mesh is not None]
    fills = [la for la in shown if la.dataset.kind == FILL_KIND
             and (la.dataset.reader_options or {}).get("layer_id") == setting.layer_id]
    models = [la for la in shown if getattr(la.mesh, "quantity", "") == "resistivity"
              and la.dataset.kind not in READINGS_KINDS]
    for la in fills[::-1] + models[::-1]:
        if _layer_scale(la) is not None:
            return la
    return None


def section_scale(setting, layers) -> ColorScale | None:
    """The section scale a sounding entry's columns take (``scale_lender``'s); None without."""
    lender = scale_lender(setting, layers)
    return None if lender is None else _layer_scale(lender)


#: shown in the Soundings style window while the style it edits is not what the columns show
STYLE_HIDDEN_NOTE = ("On this profile the columns take the colours of “{name}” (Colours: "
                     "Scale of the section), so this style does not show here. It shows on "
                     "profiles without a resistivity model or fill. To use it everywhere, "
                     "set Colours to “QGIS style” in Context Layers… › Soundings.")


def style_hidden_note(setting, layers) -> str:
    """``STYLE_HIDDEN_NOTE`` naming the layer that lends its scale, when the entry's columns
    on a profile with these section ``layers`` do not show the layer table's style; else ""."""
    if setting.colour != "section":
        return ""
    lender = scale_lender(setting, layers)
    if lender is None:
        return ""
    return STYLE_HIDDEN_NOTE.format(name=lender.dataset.name or "the section's model")


def default_scale(values) -> ColorScale:
    """The section's default resistivity scale over the range of ``values``."""
    v = np.asarray(list(values), dtype=float)
    v = v[np.isfinite(v) & (v > 0)]
    if not v.size:
        return ColorScale()
    return ColorScale.auto(v, log=True, percentiles=(0, 100))


def sounding_colours(setting, layers, renderer, values=()) -> Callable[[float], QColor]:
    """The colour of a resistivity in a sounding entry's columns. "section": the scale of
    the entry's visible fill, else of the topmost visible resistivity layer; without one, and
    for "style", the layer table's renderer (a ``QgsFeatureRenderer`` or its
    ``RendererColours``): a graduated one by value, any other its first symbol's colour;
    without a usable renderer the default resistivity scale over ``values`` (the gathered
    resistivities). "own": the entry's own scale (``context_settings.own_scale``), the
    default scale over ``values`` until one is set."""
    if setting.colour == "own":
        from ..core.context_settings import own_scale
        scale = own_scale(setting)
        if scale is None:                           # none set yet: over the values
            scale = default_scale(values)
        return scale_colours(scale)
    if setting.colour != "style":
        scale = section_scale(setting, layers)
        if scale is not None:
            return scale_colours(scale)
    looks = renderer if isinstance(renderer, RendererColours) else \
        renderer_colours(renderer, setting.value_field)
    if looks.ranges:
        return _graduated(looks.ranges)
    if looks.colour is not None:
        fixed = QColor(*looks.colour)
        return lambda _value: fixed
    return scale_colours(default_scale(values))


class EntryColours:
    """``sounding_colours`` of each sounding entry of ``items`` (a ``ContextItems``), made
    once per entry: the section, the viewer, the 3D view and plates colour alike.
    ``layers``: the profile's section layers the "section" colour takes its scale from."""

    def __init__(self, items, layers=()):
        self.items, self.layers = items, layers
        self._colours: dict[int, Callable[[float], QColor]] = {}

    def __call__(self, entry: int) -> Callable[[float], QColor]:
        if entry not in self._colours:
            from ..core.context_settings import SoundingSetting
            setting = self.items.sounding_views.get(entry) or SoundingSetting("")
            values = [v for p in self.items.points if p.kind == "sounding"
                      and p.entry == entry and p.values is not None for v in p.values]
            self._colours[entry] = sounding_colours(
                setting, self.layers, self.items.sounding_styles.get(entry), values)
        return self._colours[entry]


# -- spacing ----------------------------------------------------------------------------------
def _by_entry(points):
    """Each entry's soundings by chainage (a tie keeps their order in ``points``)."""
    by_entry: dict[int, list] = {}
    for p in points:
        if p.kind == "sounding":
            by_entry.setdefault(p.entry, []).append(p)
    return [sorted(group, key=lambda q: q.s) for group in by_entry.values()]


def spacing_m(points) -> dict:
    """``id(point)`` -> metres along the line to the nearest other sounding of the same
    entry (0 for a repeat at the same chainage), None when it has no other. Every sounding
    counts on its own. Only soundings are listed."""
    out: dict = {}
    for ordered in _by_entry(points):
        s = np.array([q.s for q in ordered], dtype=float)
        gaps = np.diff(s)
        near = np.full(len(s), np.inf)
        if len(gaps):
            near[:-1] = np.minimum(near[:-1], gaps)
            near[1:] = np.minimum(near[1:], gaps)
        for q, g in zip(ordered, near):
            out[id(q)] = float(g) if np.isfinite(g) else None
    return out


def bounds_m(points) -> dict:
    """``id(point)`` -> (lo, hi): the chainages half-way to the neighbouring soundings of
    the same entry on the left and on the right (None where there is none). A column
    reaches at most there on each side, so the columns of a dense line always meet and
    never overlap, however uneven the spacing; two repeats a few centimetres apart are two
    half columns side by side, the first along the line on the left. Only soundings are
    listed."""
    out: dict = {}
    for ordered in _by_entry(points):
        s = np.array([q.s for q in ordered], dtype=float)
        mids = (s[:-1] + s[1:]) / 2
        for i, q in enumerate(ordered):
            out[id(q)] = (float(mids[i - 1]) if i > 0 else None,
                          float(mids[i]) if i < len(mids) else None)
    return out


def limits_px(bounds, to_px) -> tuple | None:
    """``bounds`` (lo, hi chainage, from ``bounds_m``) in pixels by ``to_px`` (chainage ->
    x), ordered left to right; None without bounds."""
    if bounds is None or bounds == (None, None):
        return None
    lo, hi = (None if b is None else float(to_px(b)) for b in bounds)
    if to_px(1.0) < to_px(0.0):                     # chainage runs right to left
        lo, hi = hi, lo
    return lo, hi


def column_width_px(width_px: float, max_width_px: float | None) -> float:
    """A column's drawn width: ``width_px``, at most ``max_width_px``, never below 1 px."""
    w = float(width_px) if max_width_px is None else min(float(width_px), float(max_width_px))
    return max(1.0, w)


def touches(width_px: float, max_width_px: float | None) -> bool:
    """Whether a column's width is limited by its neighbours: it touches them and is drawn
    without an outline (a towed line reads as one band, not a fence of outlines)."""
    return max_width_px is not None and float(max_width_px) < float(width_px)


def column_span(x_px: float, width_px: float, max_width_px: float | None,
                limits: tuple | None = None) -> tuple[int, int]:
    """The whole pixel columns ``[left, right)`` a column at ``x_px`` is painted on; with
    ``limits`` (left, right pixel x half-way to the neighbours, ``limits_px``) never past
    them on either side (neighbours share the pixel boundary: they meet, never overlap); a
    column with no pixel of its own there gets ``left >= right`` (``undrawn``)."""
    w = column_width_px(width_px, max_width_px)
    left, right = _px(x_px - w / 2), _px(x_px + w / 2)
    if limits is not None:
        lo, hi = limits
        # only a side facing a neighbour is limited: the free outer side of a line's first
        # and last column always reaches half the column width, at any zoom
        if lo is not None:
            left = max(left, _px(lo))
        if hi is not None:
            right = min(right, _px(hi))
        return left, right              # left >= right: no pixel of its own here
    return left, max(left + 1, right)


def undrawn(points, to_px, width_px, within: tuple | None = None) -> int:
    """How many soundings of ``points`` have no pixel of their own when chainage maps to
    pixel x by ``to_px`` (more soundings than pixels): they are not painted at this zoom.
    ``width_px``: each sounding's column width setting, as a function of the point;
    ``within``: count only those in this stretch of chainage (the view)."""
    bounds = bounds_m(points)
    n = 0
    for p in points:
        if p.kind == "sounding" and (within is None or within[0] <= p.s <= within[1]):
            left, right = column_span(to_px(p.s), width_px(p), None,
                                      limits_px(bounds.get(id(p)), to_px))
            n += right <= left
    return n


def stacked(points, within: tuple | None = None) -> int:
    """How many soundings of ``points`` stand at exactly the chainage of a neighbour on each
    side (the middle ones of three or more at one place): they have no pixel of their own
    at any zoom. ``within``: count only those in this stretch of chainage."""
    n = 0
    for p, (lo, hi) in _in_view(points, bounds_m(points), within):
        n += lo is not None and lo == hi == p.s
    return n


def _in_view(points, bounds, within):
    """(sounding, its bounds) of ``points`` within the stretch ``within`` (all: None)."""
    for p in points:
        if p.kind == "sounding" and (within is None or within[0] <= p.s <= within[1]):
            yield p, bounds.get(id(p)) or (None, None)


def neighbour_widths(points, bounds, to_px, width_px) -> Callable:
    """A function: sounding of ``points`` -> the pixel widths (left, right) of the columns
    it meets on screen: its nearest neighbours of the same entry that have a pixel of their
    own (one without, e.g. the middle one of three at one place, is passed over); None where
    there is none. Chainage maps to pixel x by ``to_px``; ``bounds``: ``bounds_m(points)``;
    ``width_px``: a sounding's column width setting, as a function of the point. Worked out
    per sounding asked for, each width once."""
    place: dict = {}
    for ordered in _by_entry(points):
        for i, q in enumerate(ordered):
            place[id(q)] = (ordered, i)
    flip = to_px(1.0) < to_px(0.0)
    widths: dict = {}

    def width(q) -> float:
        if id(q) not in widths:
            left, right = column_span(to_px(q.s), width_px(q), None,
                                      limits_px(bounds.get(id(q)), to_px))
            widths[id(q)] = float(right - left)
        return widths[id(q)]

    def met(ordered, i, step) -> float | None:
        i += step
        while 0 <= i < len(ordered):
            w = width(ordered[i])
            if w > 0:
                return w
            i += step
        return None

    def of(p) -> tuple:
        if id(p) not in place:
            return None, None
        ordered, i = place[id(p)]
        before, after = met(ordered, i, -1), met(ordered, i, 1)
        return (after, before) if flip else (before, after)
    return of


def open_sides(x_px: float, width_px: float, max_width_px: float | None,
               limits: tuple | None) -> tuple[bool, bool]:
    """Whether the column's left and right sides are its own: not cut half-way to a
    neighbour by ``limits``. A column narrowed by ``max_width_px`` (``touches``) has
    neither."""
    if touches(width_px, max_width_px):
        return False, False
    if limits is None:
        return True, True
    left, right = column_span(x_px, width_px, max_width_px, limits)
    free_left, free_right = column_span(x_px, width_px, max_width_px)
    return left == free_left, right == free_right


# -- drawing ----------------------------------------------------------------------------------
def resistivity_text(value: float) -> str:
    """"35 Ω·m": three significant digits."""
    return f"{fmt_digits(value)} {UNIT}"


def _layers(p) -> list[tuple[float, float, float]]:
    """(top, bottom, resistivity) per layer down to ``p.bottom``."""
    tops = np.asarray(p.tops if p.tops is not None else [], dtype=float)
    values = np.asarray(p.values if p.values is not None else [], dtype=float)
    bottom = float(p.bottom if p.bottom is not None else (p.total_depth or 0.0))
    out = []
    for i, top in enumerate(tops):
        below = float(tops[i + 1]) if i + 1 < len(tops) else bottom
        below = min(below, bottom)
        if below > top:
            out.append((float(top), below, float(values[i])))
    return out


def layer_texts(p) -> list[LogInterval]:
    """The layers of ``p`` as intervals with their resistivity as text (layer text)."""
    return [LogInterval(a, b, resistivity_text(v)) for a, b, v in _layers(p)]


class _Texted:
    """What ``borehole_draw._texts`` reads of a borehole: its intervals."""

    def __init__(self, log):
        self.log = log


def texted(p) -> _Texted:
    """Sounding ``p``'s layer texts as ``borehole_draw`` reads a borehole's (to measure)."""
    return _Texted(layer_texts(p))


def _px(v: float) -> int:
    """The nearest whole pixel, halves always up (``round`` rounds halves to even, which
    would make columns of one width differ by a pixel)."""
    return math.floor(v + 0.5)


def _doi(p, bottom: float) -> float | None:
    d = p.doi
    if d is None or not math.isfinite(d) or d < 0 or d > bottom:
        return None
    return float(d)


def _run_outline(painter, col: QRectF, sides: tuple[bool, bool],
                 dividers: tuple[bool, bool] = (False, False),
                 edges: tuple[bool, bool] = (False, False)) -> None:
    """The outline of a column that touches a neighbour: its top and bottom, its free
    sides, and a divider on each side in ``dividers``: the pixel column shared with that
    neighbour (``right`` is the right neighbour's first; ``left`` its own first), over this
    column's own depth. A run of touching columns (a repeat pair, a towed line) is framed
    along its outer edge; where both of two columns are wide enough the two draw their
    divider on the same pixel column, from the higher top down to the deeper bottom. A side
    in ``edges`` meets a column too narrow for a line: the line goes on this column's own
    edge pixel, so its frame is closed and the narrow one keeps its colour."""
    left, right, top, bottom = col.left(), col.right(), col.top(), col.bottom()
    end = right if sides[1] else right - 1          # the neighbour's line starts at ``right``
    painter.drawLine(QPointF(left, top), QPointF(end, top))
    painter.drawLine(QPointF(left, bottom), QPointF(end, bottom))
    if sides[0] or dividers[0] or edges[0]:     # its own first pixel either way
        painter.drawLine(QPointF(left, top), QPointF(left, bottom))
    if sides[1] or dividers[1]:
        painter.drawLine(QPointF(right, top), QPointF(right, bottom))
    elif edges[1]:
        painter.drawLine(QPointF(right - 1, top), QPointF(right - 1, bottom))


def draw_sounding(painter, rc, x_px: float, y_of_depth: Callable[[float], float], p,
                  opts: ColumnOptions, colour_of: Callable[[float], QColor], styles: dict,
                  ranges: dict, max_width_px: float | None = None,
                  limits: tuple | None = None, beside: tuple | None = None) -> QRectF:
    """Draw sounding ``p``; returns the drawn area (column, tick, track, text) for hit
    tests. ``max_width_px`` limits the width (the distance to the next sounding);
    ``limits`` (``limits_px``) bound it on each side half-way to its neighbours;
    ``beside``: the neighbours' pixel widths, left and right (``neighbour_widths``): a side
    it shares with a neighbour gets a divider when both are ``MIN_DIVIDER_PX`` or wider, and
    a line on its own edge pixel when only this one is."""
    layers = _layers(p)
    bottom = layers[-1][1] if layers else float(p.bottom or 0.0)
    left, right = column_span(x_px, opts.width_px, max_width_px, limits)
    w = right - left
    sides = open_sides(x_px, opts.width_px, max_width_px, limits)
    y_top, y_bottom = _px(y_of_depth(0.0)), _px(y_of_depth(bottom))
    if w <= 0:          # no pixel of its own at this zoom: not painted (zooming in shows it)
        return QRectF(QPointF(x_px, min(y_top, y_bottom)), QPointF(x_px, max(y_top, y_bottom)))
    col = QRectF(QPointF(left, min(y_top, y_bottom)), QPointF(right, max(y_top, y_bottom)))
    area = QRectF(col)
    doi = _doi(p, bottom)
    y_doi = None if doi is None else _px(y_of_depth(doi))
    base = max(0.0, min(1.0, opts.opacity))
    # each boundary's pixel row once: the layer tops, then the bottom
    rows = [_px(y_of_depth(top)) for top, _b, _v in layers] + [y_bottom]
    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for i, (top, below, value) in enumerate(layers):
            colour = colour_of(value)
            if colour.alpha() == 0:
                continue
            y_a, y_b = rows[i], rows[i + 1]
            if doi is None or doi >= below:
                parts = [(y_a, y_b, base)]
            elif doi > top:                         # the DOI lies in this layer
                parts = [(y_a, y_doi, base), (y_doi, y_b, base * FADE)]
            else:
                parts = [(y_a, y_b, base * FADE)]
            for ya, yb, opacity in parts:
                if ya == yb:
                    continue
                painter.setOpacity(opacity)
                painter.fillRect(QRectF(left, min(ya, yb), right - left, abs(yb - ya)), colour)
        painter.setOpacity(base)
        pen = _pen(rc, OUTLINE_RGB, OUTLINE_MM)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(pen)
        if all(sides):
            if w >= MIN_OUTLINE_PX:
                painter.drawRect(col)
        elif not touches(opts.width_px, max_width_px):      # cut half-way to a neighbour
            met = tuple(not own and w >= MIN_DIVIDER_PX and n is not None
                        for own, n in zip(sides, beside or (None, None)))
            narrow = tuple(n is not None and n < MIN_DIVIDER_PX for n in beside or (None, None))
            _run_outline(painter, col, sides,
                         tuple(m and not s for m, s in zip(met, narrow)),
                         tuple(m and s for m, s in zip(met, narrow)))
        if y_doi is not None:
            # as long as the room beside the column allows (none on a dense line)
            tick = TICK_PX if max_width_px is None else min(TICK_PX, (max_width_px - w) / 2)
            if limits is not None:
                room = [left - limits[0] if limits[0] is not None else TICK_PX,
                        limits[1] - right if limits[1] is not None else TICK_PX]
                tick = min(tick, *room)
            if tick >= 1.0:
                y = y_doi
                painter.setPen(pen)
                painter.drawLine(QPointF(left - tick, y), QPointF(left, y))
                painter.drawLine(QPointF(right, y), QPointF(right + tick, y))
                area = area.united(QRectF(left - tick, y - 1, right - left + 2 * tick, 2))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if opts.ticks:
            _ticks(painter, rc, col, y_of_depth, bottom)
        edge = col.right()
        for key in shown_curve_keys(p, opts.curve_keys):
            track = QRectF(edge + TRACK_GAP_PX, col.top(), float(opts.track_px), col.height())
            curve = next((c for c in p.curves if c.key == key), None)
            if opts.track_backdrop is not None:
                painter.fillRect(track, QColor(*opts.track_backdrop))
            _track(painter, rc, track, y_of_depth, curve, styles.get(key) or CurveStyle(),
                   ranges.get(key))
            edge = track.right()
            area = area.united(track)
        if opts.layer_text:
            area = area.united(_texts(painter, rc, edge + TEXT_GAP_PX, col, y_of_depth,
                                      _Texted(layer_texts(p))))
    finally:
        painter.restore()
    if opts.highlight:
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(*HIGHLIGHT_RGB), 2))
        painter.drawRect(col.adjusted(-1, -1, 1, 1))
        painter.restore()
    return area
