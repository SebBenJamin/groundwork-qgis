"""What third-party context lies under the cursor on a section. QGIS-free."""
from __future__ import annotations

import numpy as np

from ..core.borehole_curves import value_at
from ..core.context import ContextItems, collar_height, is_column
from ..core.soundings import layer_at, method_label
from ..core.ties import strip_column
from .readout import format_value, unit_label
from ..core.numbers import fmt, fmt_digits, fmt_trim

MINUS = "\u2212"


def _signed(value: float) -> str:
    return fmt(value, 1, sign=True)                 # never "−0.0"


def _half_of(column_half_width_s):
    """A borehole's column half-width (metres of chainage) as a function of the point:
    callers pass one number for every column, or a function (columns differ per entry)."""
    if callable(column_half_width_s):
        return column_half_width_s
    return lambda _p: column_half_width_s


def _right_of(right_extent_s):
    """How far a borehole's curve tracks and layer text reach right of its column (metres
    of chainage), as a function of the point; none when not given."""
    if right_extent_s is None:
        return lambda _p: 0.0
    return right_extent_s if callable(right_extent_s) else (lambda _p: right_extent_s)


def _beside(p, s: float, half, right) -> bool:
    """``s`` is on the column or on its tracks and text (right of it). ``half(p)`` is one
    half-width, or a sounding's (left, right) reach."""
    h = half(p)
    left, right_h = h if isinstance(h, tuple) else (h, h)
    return p.s - left <= s <= p.s + right_h + right(p)


def _has_column(p) -> bool:
    """A borehole drawn as a column (which a tie strip steps aside for). Soundings do not
    count: the columns of a towed line would push the strip to the end of the line."""
    return p.kind == "borehole" and (bool(p.log) or bool(p.total_depth))


def _bottom(p) -> float:
    """How deep the drawn column of borehole or sounding ``p`` reaches."""
    if p.kind == "sounding":
        return float(p.bottom if p.bottom is not None else (p.total_depth or 0.0))
    return max([iv.bottom for iv in p.log] + [p.total_depth or 0.0])


def _depth_text(depth: float) -> str:
    return fmt_trim(depth, 2)                        # never finer than 1 cm


def sounding_line(p, depth: float) -> str | None:
    """"S1 (TEM), 5–12.35 m: 120 Ω·m, DOI 30.5 m, residual 0.851": the layer of sounding
    ``p`` at ``depth`` ("below 12.35 m" for the open last layer); None off the column."""
    if p.tops is None or p.values is None:
        return None
    tops = p.tops
    i = layer_at(tops, _bottom(p), depth)
    if i is None:
        return None
    where = (f"below {_depth_text(tops[i])} m" if i == len(tops) - 1
             else f"{_depth_text(tops[i])}\u2013{_depth_text(tops[i + 1])} m")
    parts = [f"{p.label} ({method_label(p.method)}), {where}: "
             f"{fmt_digits(float(p.values[i]))} \u03a9\u00b7m"]
    if p.doi is not None and np.isfinite(p.doi):
        parts.append(f"DOI {_depth_text(p.doi)} m")
    if p.residual is not None and np.isfinite(p.residual):
        parts.append(f"residual {fmt_digits(p.residual)}")
    return ", ".join(parts)


def _collar(p, surface) -> tuple[float | None, str]:
    s_z = float(np.interp(p.s, *surface)) if surface is not None and len(surface[0]) else None
    return collar_height(p.z_top, None, s_z) if p.z_top is None else (float(p.z_top),
                                                                      p.z_source or "field")


def curve_lines(p, depth: float, styles: dict | None = None) -> list[str]:
    """The curve values at ``depth`` (on a log scale, gaps where the line has none)."""
    out = []
    for c in p.curves:
        style = (styles or {}).get(c.key)
        v = value_at(c, depth, log=bool(style and style.log))
        if v is None:
            continue
        exact = bool(np.any(np.isclose(np.asarray(c.depth, float), depth)))
        out.append(f"{c.name}: {format_value(v)}" + (f" {c.unit}" if c.unit else "")
                   + ("" if exact else " (interpolated)"))
    return out


def strip_start(points, tie_s: float, strip_width_s: float,
                column_half_width_s, right_extent_s=None) -> float:
    """Chainage of a tie strip's left edge. The strip goes just right of the tie line;
    where a borehole column stands there it moves to the nearest free slot instead: left
    of the line when that is free, else just past the columns (a column centred on the
    line blocks both sides), on the nearer side, the right on a draw. Shared by
    ``context_render.draw_ties`` and the readout so both agree. Metres of chainage."""
    half, right = _half_of(column_half_width_s), _right_of(right_extent_s)
    cols = [(p.s - half(p), p.s + half(p) + right(p)) for p in points if _has_column(p)]

    def blocker(a: float, b: float):
        return next((c for c in cols if c[0] < b and c[1] > a), None)

    right = tie_s                           # left edge of a strip right of the line
    while (c := blocker(right, right + strip_width_s)) is not None:
        right = c[1]
    left = tie_s                            # right edge of a strip left of the line
    while (c := blocker(left - strip_width_s, left)) is not None:
        left = c[0]
    return right if right - tie_s <= tie_s - left else left - strip_width_s


def _dem_line(items: ContextItems, s: float, stations) -> str | None:
    if items.dem is None or len(items.dem[0]) < 1:
        return None
    ds, dz = (np.asarray(a, float) for a in items.dem)
    ok = np.isfinite(ds) & np.isfinite(dz)
    if not ok.any() or not ds[ok].min() <= s <= ds[ok].max():
        return None
    height = float(np.interp(s, ds[ok], dz[ok]))
    # a NaN neighbour means "no data" at s: the DEM line is left out there
    below = ds <= s
    above = ds >= s
    if below.any() and above.any():
        if not (np.isfinite(dz[below][np.argmax(ds[below])])
                and np.isfinite(dz[above][np.argmin(ds[above])])):
            return None
    text = f"DEM {fmt(height, 1)} m"
    if stations is not None and len(stations[0]) > 1 and stations[0][0] <= s <= stations[0][-1]:
        gap = float(np.interp(s, *stations)) - height
        text += f" (stations {_signed(gap)} m)"
    return text


def context_hits(items: ContextItems, s: float, z: float, tol_s: float,
                 column_half_width_s, strip_width_s: float | None = None,
                 surface=None, stations=None, right_extent_s=None) -> list[str]:
    """Readout lines for the context at the cursor (s, z), in the order band, crossing,
    borehole or sounding, tie, DEM. ``tol_s`` and the widths are metres of chainage (the
    dock converts its pixel and millimetre sizes); ``surface`` is the drawn topography,
    which a borehole or sounding without its own top elevation hangs from; ``stations`` is
    the station line."""
    half, right = _half_of(column_half_width_s), _right_of(right_extent_s)
    if strip_width_s is None:
        strip_width_s = 2.0 * (column_half_width_s if not callable(column_half_width_s)
                               else 0.0)
    lines: list[str] = []
    from ..core.context import strips_of
    for title, segs in strips_of(items.band):
        for seg in segs:
            if seg.s0 <= s <= seg.s1:
                lines.append(f"{title or 'Surface geology'}: {seg.label}")
                break
    for c in items.crossings:
        if abs(s - c.s) <= tol_s:
            source = f" \u00b7 {c.layer}" if c.layer and c.layer != c.label else ""
            lines.append(f"Crossing: {c.label}{source}, {fmt(c.angle_deg, 0)}\u00b0")
    for p in items.points:
        if not is_column(p) or not _beside(p, s, half, right):
            continue
        z_top = _collar(p, surface)[0]
        if z_top is None:
            continue
        depth = z_top - z
        if p.kind == "sounding":
            line = sounding_line(p, depth)
            if line is not None:
                lines.append(line)
            continue
        for iv in p.log:
            if iv.top <= depth <= iv.bottom:
                lines.append(f"Borehole {p.label} ({fmt(p.offset, 0, sign=True)} m): "
                             f"{fmt(iv.top, 1)}\u2013{fmt(iv.bottom, 1)} m {iv.text}")
                break
        lines += [f"Borehole {p.label} {line}"
                  for line in curve_lines(p, depth, items.curve_styles)]
    for tie in items.ties:
        start = strip_start(items.points, tie.s, strip_width_s, half, right)
        col = strip_column(tie)                 # the drawn strip's column, or none drawn
        if col is None or not start <= s <= start + strip_width_s:
            continue
        for top, bot, v in zip(col.z_top, col.z_bottom, col.values):
            if bot <= z <= top and np.isfinite(v):
                unit = unit_label(col.unit)
                lines.append(f"Tie {tie.other_name}: {format_value(float(v))}"
                             + (f" {unit}" if unit else ""))
                break
    from .field_notes_render import field_note_lines
    lines += field_note_lines(items.field_notes, s, tol_s)
    dem = _dem_line(items, s, stations)
    if dem is not None:
        lines.append(dem)
    return lines


def borehole_at(items: ContextItems, s: float, z: float, column_half_width_s,
                surface=None, right_extent_s=None):
    """The borehole or sounding whose drawn column is under (s, z), or ``None``."""
    half, right = _half_of(column_half_width_s), _right_of(right_extent_s)
    for p in items.points:
        if not is_column(p) or not _beside(p, s, half, right):
            continue
        z_top = _collar(p, surface)[0]
        if z_top is None:
            continue
        bottom = _bottom(p)
        if z_top - bottom - 0.2 <= z <= z_top + 0.2:
            return p
    return None


def borehole_details(items: ContextItems, s: float, z: float, column_half_width_s,
                     surface=None, right_extent_s=None) -> list[str]:
    """Full description of the borehole column under (s, z): name, offset, top with the
    source of its height (and the DEM when they disagree), the depth, every logged layer
    (the one at the cursor marked) and the curve values at the cursor depth. Empty when no
    column is hit. A sounding column: its layer at the cursor, as the readout says."""
    half, right = _half_of(column_half_width_s), _right_of(right_extent_s)
    for p in items.points:
        if not is_column(p) or not _beside(p, s, half, right):
            continue
        z_top, source = _collar(p, surface)
        if z_top is None:
            continue
        bottom = _bottom(p)
        if not z_top - bottom - 0.2 <= z <= z_top + 0.2:
            continue
        depth = z_top - z
        if p.kind == "sounding":
            line = sounding_line(p, min(max(depth, 0.0), bottom))
            return [line] if line is not None else []
        top = f"Top {fmt(z_top, 2)} m ({source}"
        if p.flagged and p.z_dem is not None:
            top += f"; DEM {fmt(p.z_dem, 2)} m, differs by {fmt(abs(z_top - p.z_dem), 2)} m"
        lines = [f"Borehole {p.label} ({fmt(p.offset, 0, sign=True)} m from the line)", top + ")",
                 f"Down to {fmt(bottom, 2)} m depth"]
        lines += [f"  {fmt(iv.top, 2)}–{fmt(iv.bottom, 2)} m  {iv.text}"
                  + ("  ← here" if iv.top <= depth <= iv.bottom else "") for iv in p.log]
        lines += curve_lines(p, depth, items.curve_styles)
        return lines
    return []
