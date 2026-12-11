"""Section pictures for the 3D view: a profile's models painted by the section's own drawing
code (cells, smooth field, contour lines and labels, each model's opacity and coverage fade,
stacked bottom first as the panel stacks them) over their joint extent, optionally with the
interpretation over them as the panel draws it, on the panel's background colour: QGIS draws
a tiled scene's textures opaque, so a see-through texel would show black. Long pictures come
in pieces a graphics card can take."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from qgis.core import QgsRenderContext
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QImage, QPainter, QTransform

PX_PER_M = 100                  # pixels per metre, along and across
MAX_PIXELS = 8_000_000          # per model: long lines get coarser instead of heavier
#: (each picture is held by the graphics card, and decoded again for every 2D map redraw)
#: All the section pictures of a 3D view together have no more pixels than this: the 3D view
#: holds every picture it shows, whatever the camera looks at. 64 million pixels are 256 MB
#: decoded (4 bytes a pixel), a third more with the smaller copies the graphics card keeps
#: for views from afar (about 340 MB), and about twice that again while the decoded pictures
#: also stand in main memory: under 1 GB in all, which a laptop whose graphics share its
#: memory still has beside QGIS and the data. Eight pictures of ``MAX_PIXELS`` fill it, so
#: up to eight profiles look as they always did; more share it (``budget_level``).
TOTAL_PIXELS = 64_000_000
#: A picture's level halves its pixels once per step (0: ``MAX_PIXELS``). Coarse steps, so
#: that ticking one profile more seldom rewrites every picture. Level 6 leaves 1/64 of the
#: pixels, 1/8 along and down: coarser than that a section is no longer worth showing, and
#: Show in 3D asks for fewer profiles instead (``most_pictures``).
COARSEST_LEVEL = 6
MAX_PX = 8192                   # the longest side of one piece
LABEL_SHARE = 1 / 25            # contour label text height as a share of the picture height
#: ... and never more than this share of its length: a section as deep as it is long (a
#: seismic line of 8 km reaching 10 km down) would otherwise get text 400 m tall
LENGTH_SHARE = 1 / 100


def label_height(s0: float, s1: float, z0: float, z1: float) -> float:
    """Text height in metres for a picture of this extent (line widths scale with it)."""
    return min(LABEL_SHARE * (z1 - z0), LENGTH_SHARE * (s1 - s0))


@dataclass
class Picture:
    image: QImage               # opaque (RGB), row 0 at z1, column 0 at s0
    alpha: np.ndarray           # (rows, columns) where the section painted something, 0-255
    s0: float
    s1: float
    z0: float
    z1: float


def budget_level(count: int) -> int:
    """The level at which ``count`` section pictures together stay within ``TOTAL_PIXELS``
    (0: each may have ``MAX_PIXELS``, as a picture alone). Beyond ``most_pictures`` it is
    coarser than ``COARSEST_LEVEL``: the total holds for any number."""
    level = 0
    while count * level_pixels(level) > TOTAL_PIXELS:
        level += 1
    return level


def level_pixels(level: int) -> int:
    """The pixels one picture may have at ``level``."""
    return max(1, MAX_PIXELS >> max(0, int(level)))


def full_detail_pictures() -> int:
    """So many section pictures have full detail together (8)."""
    return TOTAL_PIXELS // MAX_PIXELS


def most_pictures() -> int:
    """So many section pictures can be shown together, at ``COARSEST_LEVEL`` (512)."""
    return TOTAL_PIXELS // level_pixels(COARSEST_LEVEL)


def data_density(layers) -> tuple[float, float] | None:
    """(traces per metre along, samples per metre down) of ``layers`` when all of them are
    trace sections (the densest of them; the usual spacing, so a few doubled traces do not
    count); None when a model with cells is among them: cells have sharp edges at any
    scale."""
    along = down = 0.0
    for layer in layers:
        placed = getattr(layer, "traces", None)
        if placed is None:
            return None
        for values, axis in ((placed.section.x, 0), (placed.depths, 1)):
            steps = np.diff(np.asarray(values, float))
            steps = steps[steps > 0]
            # one trace or one sample has no spacing: that way stays at PX_PER_M
            density = 1.0 / float(np.median(steps)) if len(steps) else float(PX_PER_M)
            if axis == 0:
                along = max(along, density)
            else:
                down = max(down, density)
    return (along, down) if along > 0 and down > 0 else None


def resolution(layers, box, drawn_over: bool = False,
               max_pixels: int = MAX_PIXELS) -> tuple[float, float]:
    """(pixels per metre along, down) of the picture of ``layers`` over ``box`` (s0, s1, z0,
    z1): ``PX_PER_M``, fewer for a picture of more than ``max_pixels``, and never more than
    the data has when the picture holds trace sections only (``data_density``): a radargram
    with a trace every 4.5 cm gets 22 columns a metre, not 100. Only such a picture has
    pixels that are not square; with lines or text ``drawn_over`` (the interpretation) or a
    model with cells in it, the pixels stay square, so pens and letters keep their shape."""
    s0, s1, z0, z1 = box
    area = max((s1 - s0) * (z1 - z0), 1e-9)
    density = None if drawn_over else data_density(layers)
    if density is None:
        ppm = min(PX_PER_M, math.sqrt(max_pixels / area))
        return ppm, ppm
    along, down = min(PX_PER_M, density[0]), min(PX_PER_M, density[1])
    pixels = area * along * down
    if pixels > max_pixels:
        factor = math.sqrt(max_pixels / pixels)
        along, down = along * factor, down * factor
    return along, down


def coarser_at(layers, topo, interpretation, level: int) -> bool:
    """Whether the picture of ``layers`` (with ``interpretation`` over them) has fewer
    pixels at ``level`` than alone: a picture small enough for the level stays as it is."""
    if level <= 0:
        return False
    pieces = list(interpretation[0]) if interpretation else []
    box = joint_extent(layers, topo, pieces)
    return resolution(layers, box, bool(pieces), level_pixels(level)) != \
        resolution(layers, box, bool(pieces))


def extent(mesh, topo) -> tuple[float, float, float, float]:
    """(s0, s1, z0, z1) a model's picture covers: the mesh, raised to the ground above it
    (the smooth field fills up to the surface)."""
    return _raised(mesh.bounds(), topo)


def _raised(bounds, topo) -> tuple[float, float, float, float]:
    """``bounds`` (s0, s1, z0, z1) raised to the ground above them."""
    s0, s1, z0, z1 = (float(v) for v in bounds)
    if topo is not None and len(topo[0]) > 1:
        ts, tz = (np.asarray(a, float) for a in topo)
        inside = (ts >= s0) & (ts <= s1)
        ends = np.interp([s0, s1], ts, tz)
        z1 = max(z1, float(ends.max()), float(tz[inside].max()) if inside.any() else z1)
    return s0, s1, z0, z1


def joint_extent(layers, topo, pieces=()) -> tuple[float, float, float, float]:
    """(s0, s1, z0, z1) of several models' pictures together, widened to the interpretation
    ``pieces`` drawn over them. A trace section counts with its picture's box; a layer that
    failed does not count."""
    from .data import layer_bounds
    boxes = [_raised(b, topo) for b in map(layer_bounds, layers) if b is not None]
    for piece in pieces:
        v = np.asarray(piece.vertices, float).reshape(-1, 2)
        if len(v):
            boxes.append((v[:, 0].min(), v[:, 0].max(), v[:, 1].min(), v[:, 1].max()))
    return (float(min(b[0] for b in boxes)), float(max(b[1] for b in boxes)),
            float(min(b[2] for b in boxes)), float(max(b[3] for b in boxes)))


def section_pictures(layers, topo, interpretation=None, base=None,
                     max_pixels: int = MAX_PIXELS) -> list[Picture]:
    """``layers`` (one section layer with a mesh, or a profile's several, bottom first) as
    the panel draws them, in pieces; ``interpretation`` (pieces, features, symbols as in the
    section's snapshot) is painted over them, names included; on the colour ``base`` (a
    QColor; None: the panel's, read here, so only on the main thread). All pieces together
    have at most ``max_pixels`` (``level_pixels``: the picture's share of a 3D view)."""
    from .display_render import LABEL_MM, build_drawing
    layers = list(layers) if isinstance(layers, (list, tuple)) else [layers]
    drawings = [build_drawing(layer, topo) for layer in layers]
    pieces = list(interpretation[0]) if interpretation else []
    s0, s1, z0, z1 = joint_extent(layers, topo, pieces)
    along, down = resolution(layers, (s0, s1, z0, z1), bool(pieces), max_pixels)
    cuts = np.linspace(s0, s1, max(1, math.ceil((s1 - s0) * along / MAX_PX)) + 1)
    label_px = label_height(s0, s1, z0, z1) * down
    out = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        painted = _paint(drawings, interpretation if pieces else None, a, b, z0, z1, along,
                         down, label_px / LABEL_MM)
        out.append(Picture(_flatten(painted, base), _alpha(painted), float(a), float(b),
                           z0, z1))
    return out


def _alpha(image: QImage) -> np.ndarray:
    raw = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), np.uint8)
    rows = raw.reshape(image.height(), image.bytesPerLine())
    return rows[:, :image.width() * 4].reshape(image.height(), image.width(), 4)[..., 3].copy()


def panel_colour():
    """The colour the section panel is drawn on (main thread)."""
    from qgis.PyQt.QtGui import QGuiApplication, QPalette
    return QGuiApplication.palette().color(QPalette.ColorRole.Base)


def _flatten(image: QImage, base=None) -> QImage:
    """``image`` on ``base`` (the panel's colour when None), without transparency."""
    out = QImage(image.size(), QImage.Format.Format_RGB888)
    out.fill(base if base is not None else panel_colour())
    painter = QPainter(out)
    try:
        painter.drawImage(0, 0, image)
    finally:
        painter.end()
    return out


def _paint(drawings, interpretation, s0, s1, z0, z1, along: float, down: float,
           px_per_mm: float) -> QImage:
    from .profile_source import paint_layers
    w = max(2, min(MAX_PX, round((s1 - s0) * along)))
    h = max(2, min(MAX_PX, round((z1 - z0) * down)))
    image = QImage(w, h, QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        sx, sz = w / (s1 - s0), h / (z1 - z0)
        wt = QTransform(sx, 0.0, 0.0, -sz, -s0 * sx, z1 * sz)
        rc = QgsRenderContext.fromQPainter(painter)
        rc.setScaleFactor(px_per_mm)
        paint_layers(painter, drawings, wt, rc)
        if interpretation is not None:
            from .interp_render import draw_interpretation
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            draw_interpretation(painter, rc, wt, *interpretation)
    finally:
        painter.end()
    return image
