"""Context lines for the section panel's readout (the dock supplies the plot scale)."""
from __future__ import annotations

from .context_readout import context_hits
from .topography import station_line

TOLERANCE_PX = 4.0
COLUMN_MM = 2.5         # borehole column width without an entry (context_render_points)
STRIP_MM = 3.0          # tie strip width, beside the tie line (see context_readout.strip_start)


def context_lines(dock, s: float, z: float) -> list[str]:
    """What third-party context lies under (s, z) of the dock's open profile; the canvas
    distance is forward chainage, as is the provider's context."""
    ctx, stations = _context(dock)
    if ctx is None:
        return []
    rng, area = dock.canvas.visibleDistanceRange(), dock.canvas.plotArea()
    if area.width() <= 0 or rng.upper() <= rng.lower():
        return []
    per_px = (rng.upper() - rng.lower()) / area.width()
    per_mm = per_px * dock.logicalDpiX() / 25.4
    return context_hits(ctx, s, z, TOLERANCE_PX * per_px, half_widths(ctx, per_px, per_mm),
                        STRIP_MM * per_mm, surface=dock._topo, stations=stations,
                        right_extent_s=right_extents(ctx, per_px))


def _context(dock) -> tuple:
    """(context items, station line) of the dock's open profile, cached on the dock like
    ``_layers``: no store reads per mouse move or view change."""
    dock._current_layers()                  # fills the cached drawn topography
    if dock._ctx is None:
        pid = dock._profile.id
        dock._ctx = (dock.provider.drawn_context(pid),
                     station_line(dock.provider.store.station_sets(pid)))
    return dock._ctx


def _has_soundings(ctx) -> bool:
    return ctx is not None and any(p.kind == "sounding" for p in ctx.points)


#: (the context, its sounding spacing, each point's right extent in px) of the last context
#: hovered: worked out once per gathered context, not on every mouse move
_KEPT: list = []


def _kept(ctx) -> tuple[dict, dict]:
    """The bounds of the soundings' columns (``sounding_draw.bounds_m``) and a memo of right
    extents of ``ctx``."""
    if _KEPT and _KEPT[0][0] is ctx:
        return _KEPT[0][1], _KEPT[0][2]
    from .sounding_draw import bounds_m
    bounds = bounds_m(ctx.points) if any(p.kind == "sounding" for p in ctx.points) else {}
    _KEPT[:] = [(ctx, bounds, {})]
    return bounds, _KEPT[0][2]


def right_extents(ctx, per_px: float):
    """How far a borehole's curve tracks and layer text reach right of its column, in
    metres of chainage, per point (as drawn)."""
    from .context_render_points import right_extent_px
    extents = _kept(ctx)[1]

    def reach(p):
        px = extents.get(id(p))
        if px is None:
            px = extents[id(p)] = right_extent_px(ctx, p)
        return px * per_px
    return reach


def half_widths(ctx, per_px: float, per_mm: float):
    """A borehole column's half-width in metres of chainage, per point; a sounding's (left,
    right) reach from its chainage, as drawn: on a dense line no farther than half-way to
    its neighbours on each side (``sounding_draw.bounds_m``)."""
    bounds = _kept(ctx)[0]

    def half(p):
        if p.kind == "sounding":
            setting = ctx.sounding_views.get(p.entry)
            h = (setting.column_px if setting is not None
                 else COLUMN_MM * per_mm / per_px) / 2 * per_px
            # as drawn (``sounding_draw.column_span``): only a side facing a neighbour is
            # limited; a line's free outer side reaches half the column width
            lo, hi = bounds.get(id(p)) or (None, None)
            return (h if lo is None else max(0.5 * per_px, min(h, p.s - lo)),
                    h if hi is None else max(0.5 * per_px, min(h, hi - p.s)))
        view = ctx.borehole_views.get(p.entry)
        return view.column_px / 2 * per_px if view is not None else COLUMN_MM / 2 * per_mm
    return half


UNDRAWN_NOTE = ("Zoomed out: {n} of {total} soundings share a pixel with a neighbour and are "
                "not drawn; zoom in to see each.")


STACKED_NOTE = ("{n} of {total} soundings stand at the same place as soundings on both sides "
                "and are not drawn at any zoom.")

#: (the context, the view) of the last note and the note: worked out once per context and
#: view, not again for every redraw of an unchanged view
_NOTE: list = []


def undrawn_note(dock) -> str:
    """The line saying how many soundings have no pixel of their own at the section's
    current zoom (more soundings than pixels), and how many stand at the same place as their
    neighbours on both sides (none of their own at any zoom); "" when every sounding is
    drawn. Widths as painted (``context_render_points.column_px``)."""
    from qgis.core import QgsRenderContext

    from .context_render_points import column_px
    from .sounding_draw import stacked, undrawn
    if dock._profile is None:
        return ""
    if dock._ctx is not None and not _has_soundings(dock._ctx[0]):
        return ""                                    # nothing to count: no canvas questions
    rng, area = dock.canvas.visibleDistanceRange(), dock.canvas.plotArea()
    if area.width() <= 0 or rng.upper() <= rng.lower():
        return ""
    ctx = _context(dock)[0]                          # fills the cached context
    if not _has_soundings(ctx):
        return ""
    lo, hi, dpi = rng.lower(), rng.upper(), dock.logicalDpiX()
    view = (lo, hi, area.width(), dpi)
    if _NOTE and _NOTE[0][0] is ctx and _NOTE[0][1] == view:
        return _NOTE[0][2]
    points = [p for p in (ctx.points if ctx is not None else []) if p.kind == "sounding"]
    note = ""
    if points:
        per_px = (hi - lo) / area.width()
        rc = QgsRenderContext()
        rc.setScaleFactor(dpi / 25.4)
        n = undrawn(points, lambda s: (s - lo) / per_px, lambda p: column_px(rc, ctx, p),
                    (lo, hi))
        same = stacked(points, (lo, hi))
        parts = ([UNDRAWN_NOTE.format(n=n - same, total=len(points))] if n > same else []) + \
            ([STACKED_NOTE.format(n=same, total=len(points))] if same else [])
        note = " · ".join(parts)
    _NOTE[:] = [(ctx, view, note)]
    return note


def column_hit(dock, s: float, z: float):
    """(kind, entry, label) of the borehole or sounding column under (s, z) of the open
    profile, or ``None``; ``entry`` indexes the boreholes or the soundings by ``kind``."""
    p = borehole_point(dock, s, z)
    return None if p is None else (p.kind, p.entry, p.label)


def borehole_point(dock, s: float, z: float):
    """The borehole or sounding (``ProjectedPoint``) whose column is under (s, z), or
    ``None``."""
    from .context_readout import borehole_at
    rng, area = dock.canvas.visibleDistanceRange(), dock.canvas.plotArea()
    if area.width() <= 0 or rng.upper() <= rng.lower():
        return None
    per_px = (rng.upper() - rng.lower()) / area.width()
    per_mm = per_px * dock.logicalDpiX() / 25.4
    context_lines(dock, s, z)                   # fills the cached context
    if dock._ctx is None or dock._ctx[0] is None:
        return None
    return borehole_at(dock._ctx[0], s, z, half_widths(dock._ctx[0], per_px, per_mm),
                       dock._topo, right_extents(dock._ctx[0], per_px))


#: the details line of a piece drawn on a channel of an array radar
DRAWN_ON = "Drawn on"


def drawn_on(provider, piece) -> str:
    """"Channel 4": the channel of its profile's array radar ``piece`` was drawn on, named
    as the channels' row names it; "" for a piece without a channel (also one whose channel
    is no longer on the profile)."""
    from .layer_list import channel_name
    if not piece.channel_dataset:
        return ""
    try:
        group = provider.channels(piece.profile_id)
    except Exception:                       # an unreadable store: the details go on without
        return ""
    return "" if group is None else channel_name(group, piece.channel_dataset)


def click_details(dock, s: float, z: float) -> list[str]:
    """What a click at (s, z) hits: a borehole column (full log) and interpretation pieces
    (all attributes, including the user's own fields)."""
    from .context_readout import borehole_details
    from .interp_edit import pick_piece

    lines: list[str] = []
    rng, area = dock.canvas.visibleDistanceRange(), dock.canvas.plotArea()
    erng = dock.canvas.visibleElevationRange()
    if area.width() <= 0 or area.height() <= 0 or rng.upper() <= rng.lower():
        return lines
    per_px = (rng.upper() - rng.lower()) / area.width()
    per_px_z = (erng.upper() - erng.lower()) / area.height()
    per_mm = per_px * dock.logicalDpiX() / 25.4
    context_lines(dock, s, z)                   # fills the cached context
    if dock._ctx is not None and dock._ctx[0] is not None:
        lines += borehole_details(dock._ctx[0], s, z,
                                  half_widths(dock._ctx[0], per_px, per_mm), dock._topo,
                                  right_extents(dock._ctx[0], per_px))
    store = dock.provider.store
    version = dock.provider.shown_interp_version()
    if version is not None:
        hidden = dock.provider.hidden_pieces(dock._profile.id)    # not drawn: not hit
        pieces = [p for p in store.pieces(version, dock._profile.id) if p.id not in hidden]
        hit = pick_piece(pieces, s, z, 3 * per_px * dock.logicalDpiX() / 25.4,
                         3 * per_px_z * dock.logicalDpiX() / 25.4)
        if hit is not None:
            feat = next((f for f in store.features(version) if f.id == hit.piece.feature_id),
                        None)
            if feat is not None:
                if lines:
                    lines.append("")
                title = " · ".join(x for x in (feat.name, feat.type) if x) or "(unnamed)"
                lines.append(f"Interpretation {title} ({hit.piece.kind})")
                channel = drawn_on(dock.provider, hit.piece)
                if channel:
                    lines.append(f"  {DRAWN_ON}: {channel}")
                for label, value in (("Confidence", feat.confidence), ("Note", feat.note),
                                     ("Author", feat.author), ("Modified", feat.modified)):
                    if value:
                        lines.append(f"  {label}: {value}")
                for k, v in feat.extra.items():
                    if v not in (None, ""):
                        lines.append(f"  {k}: {v}")
    return lines
