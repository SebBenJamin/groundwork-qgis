"""Soundings drawn as resistivity columns on the section: their colours, the fade below the
depth of investigation, and dense lines."""
import numpy as np
import pytest

from test_context_render import _close, _img, _results, _x, _y
from test_interp_tools import dock  # noqa: F401


def _scale(vmin=1.0, vmax=1000.0):
    from groundwork_geophysics.core.colors import ColorScale
    return ColorScale("Spectral_r", vmin, vmax, True)


def _layer(scale, quantity="resistivity", visible=True, kind="ert_model", options=None):
    from groundwork_geophysics.core.model import Dataset
    from groundwork_geophysics.core.section_mesh import SectionMesh
    from groundwork_geophysics.section.data import LayerStyle, SectionLayer
    d = Dataset("h", "p1", "s1", kind, "x", 0, "", "r2_res_dat", dict(options or {}), {},
                quantity=quantity)
    mesh = SectionMesh(np.array([[0.0, 0], [4, 0], [0, -4]]), np.array([[0, 1, 2, -1]]),
                       np.array([7.0]), quantity=quantity)
    return SectionLayer(d, mesh, LayerStyle(visible=visible, scale=scale), None)


def _setting(**kw):
    from groundwork_geophysics.core.context_settings import SoundingSetting
    kw.setdefault("value_field", "rho")
    return SoundingSetting("pts", **kw)


def _rgb(colour):
    return colour.red(), colour.green(), colour.blue(), colour.alpha()


def _scale_rgb(scale, value):
    return tuple(int(c) for c in scale.rgba([value])[0])


def _graduated(field="rho"):
    from qgis.core import QgsFillSymbol, QgsGraduatedSymbolRenderer, QgsRendererRange
    from qgis.PyQt.QtGui import QColor
    ranges = []
    for lo, hi, rgb in ((0.0, 50.0, (10, 20, 200)), (50.0, 5000.0, (200, 30, 10))):
        sym = QgsFillSymbol.createSimple({})
        sym.setColor(QColor(*rgb))
        ranges.append(QgsRendererRange(lo, hi, sym, f"{lo}-{hi}"))
    return QgsGraduatedSymbolRenderer(field, ranges)


# -- colours --------------------------------------------------------------------------------
def test_colours_follow_a_visible_resistivity_layer_and_change_with_it(qgis_app):
    from groundwork_geophysics.section.sounding_draw import sounding_colours
    layer = _layer(_scale())
    hidden = _layer(_scale(100.0, 200.0), visible=False)
    velocity = _layer(_scale(500.0, 4000.0), quantity="p_velocity")
    colour_of = sounding_colours(_setting(), [hidden, velocity, layer], _graduated())
    for value in (3.0, 35.0, 700.0):
        assert _rgb(colour_of(value)) == _scale_rgb(_scale(), value)
    layer.style.scale = _scale(10.0, 100.0)
    again = sounding_colours(_setting(), [layer], None)
    assert _rgb(again(35.0)) == _scale_rgb(_scale(10.0, 100.0), 35.0) != _rgb(colour_of(35.0))


def test_the_fill_of_this_entry_lends_its_scale_first(qgis_app):
    from groundwork_geophysics.core.dataset_types import FILL_KIND
    from groundwork_geophysics.section.sounding_draw import sounding_colours
    model = _layer(_scale())
    other_fill = _layer(_scale(2.0, 20.0), kind=FILL_KIND, options={"layer_id": "else"})
    fill = _layer(_scale(5.0, 50.0), kind=FILL_KIND, options={"layer_id": "pts"})
    colour_of = sounding_colours(_setting(), [model, other_fill, fill], None)
    assert _rgb(colour_of(20.0)) == _scale_rgb(_scale(5.0, 50.0), 20.0)


def test_without_a_resistivity_layer_a_graduated_layer_table_style_colours(qgis_app):
    from groundwork_geophysics.section.sounding_draw import sounding_colours
    colour_of = sounding_colours(_setting(), [_layer(_scale(), quantity="p_velocity")],
                                 _graduated())
    assert _rgb(colour_of(35.0)) == (10, 20, 200, 255)
    assert _rgb(colour_of(800.0)) == (200, 30, 10, 255)
    assert colour_of(9000.0).alpha() == 0                   # in no class: not drawn, as QGIS


def test_qgis_style_ignores_the_section_scale(qgis_app):
    from groundwork_geophysics.section.sounding_draw import sounding_colours
    colour_of = sounding_colours(_setting(colour="style"), [_layer(_scale())], _graduated())
    assert _rgb(colour_of(35.0)) == (10, 20, 200, 255)


def test_other_renderers_give_their_first_symbols_colour(qgis_app):
    from qgis.core import QgsFillSymbol, QgsSingleSymbolRenderer
    from qgis.PyQt.QtGui import QColor
    from groundwork_geophysics.section.sounding_draw import sounding_colours
    sym = QgsFillSymbol.createSimple({})
    sym.setColor(QColor(1, 150, 2))
    colour_of = sounding_colours(_setting(colour="style"), [], QgsSingleSymbolRenderer(sym))
    assert _rgb(colour_of(35.0)) == _rgb(colour_of(3000.0)) == (1, 150, 2, 255)
    # a graduated style on another field says nothing about resistivity: its first colour
    other = sounding_colours(_setting(colour="style"), [], _graduated("thickness"))
    assert _rgb(other(800.0)) == (10, 20, 200, 255)


def test_no_usable_style_gives_the_default_resistivity_scale_over_the_values(qgis_app):
    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.section.sounding_draw import sounding_colours
    colour_of = sounding_colours(_setting(colour="style"), [], None, values=[4.0, 40.0, 400.0])
    auto = ColorScale.auto([4.0, 400.0], log=True, percentiles=(0, 100))
    assert _rgb(colour_of(4.0)) == _scale_rgb(auto, 4.0)
    assert _rgb(colour_of(40.0)) == _scale_rgb(auto, 40.0)
    assert _rgb(colour_of(400.0)) == _scale_rgb(auto, 400.0)


def test_fmt_digits():
    from groundwork_geophysics.core.numbers import fmt_digits
    assert [fmt_digits(v) for v in (35.0, 120.4, 1234.0, 0.01234, 8.123, 0.0)] == [
        "35", "120", "1230", "0.0123", "8.12", "0"]


# -- one column -------------------------------------------------------------------------------
def _sounding(s=50.0, tops=(0.0, 10.0, 20.0), values=(10.0, 100.0, 1000.0), bottom=40.0,
              doi=25.0, **kw):
    from groundwork_geophysics.core.context import ProjectedPoint
    kw.setdefault("bid", f"S{s:g}")
    return ProjectedPoint(s, 0.0, kw.pop("label", f"S{s:g}"), "sounding", kw.pop("z_top", 0.0),
                          entry=kw.pop("entry", 0), total_depth=bottom, layer_id="pts",
                          tops=np.asarray(tops, float), values=np.asarray(values, float),
                          bottom=bottom, doi=doi, method="tem", **kw)


def _draw(p, opts, colour_of, max_width_px=None, y_of_depth=lambda d: 20.0 + 5.0 * d):
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter
    from groundwork_geophysics.section.sounding_draw import draw_sounding
    img = QImage(400, 300, QImage.Format.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    painter = QPainter(img)
    try:
        rc = QgsRenderContext.fromQPainter(painter)
        rect = draw_sounding(painter, rc, 100.0, y_of_depth, p, opts, colour_of, {}, {},
                             max_width_px)
    finally:
        painter.end()
    return img, rect


def _blend(rgb, alpha):
    return tuple(alpha * c + (1 - alpha) * 255 for c in rgb[:3])


def test_one_column_has_the_scales_colours_fades_below_the_doi_and_ends_at_the_bottom(
        qgis_app):
    from groundwork_geophysics.section.borehole_draw import ColumnOptions
    from groundwork_geophysics.section.sounding_draw import FADE, scale_colours
    scale = _scale()
    img, rect = _draw(_sounding(), ColumnOptions(width_px=16), scale_colours(scale))
    y = lambda d: int(20 + 5 * d)                                       # noqa: E731
    assert _close(img.pixel(100, y(5)), _scale_rgb(scale, 10.0), tol=2)
    assert _close(img.pixel(100, y(15)), _scale_rgb(scale, 100.0), tol=2)
    assert _close(img.pixel(100, y(22)), _scale_rgb(scale, 1000.0), tol=2)    # above the DOI
    assert _close(img.pixel(100, y(32)), _blend(_scale_rgb(scale, 1000.0), FADE), tol=3)
    assert img.pixel(100, y(40) + 3) == 0xFFFFFFFF                     # ends at the bottom
    assert round(rect.top()) == y(0) and round(rect.bottom()) == y(40)
    assert round(rect.width()) == 16 + 2 * 4                         # with the DOI tick
    # the DOI tick on both sides of the column
    assert _close(img.pixel(90, y(25)), (0, 0, 0), tol=60)
    assert _close(img.pixel(110, y(25)), (0, 0, 0), tol=60)
    assert img.pixel(90, y(22)) == img.pixel(110, y(22)) == 0xFFFFFFFF


def test_no_doi_no_fade_and_no_tick(qgis_app):
    from groundwork_geophysics.section.borehole_draw import ColumnOptions
    from groundwork_geophysics.section.sounding_draw import scale_colours
    scale = _scale()
    img, _ = _draw(_sounding(doi=None), ColumnOptions(width_px=16), scale_colours(scale))
    assert _close(img.pixel(100, int(20 + 5 * 32)), _scale_rgb(scale, 1000.0), tol=2)
    assert all(img.pixel(x, y) == 0xFFFFFFFF for x in (90, 110) for y in range(20, 225))


def test_width_is_limited_never_below_one_pixel_and_narrow_columns_have_no_outline(qgis_app):
    from groundwork_geophysics.section.borehole_draw import ColumnOptions
    from groundwork_geophysics.section.sounding_draw import scale_colours
    colours = scale_colours(_scale())
    p = _sounding(doi=None)
    _, wide = _draw(p, ColumnOptions(width_px=16), colours, max_width_px=40.0)
    _, narrow = _draw(p, ColumnOptions(width_px=16), colours, max_width_px=6.0)
    _, thin = _draw(p, ColumnOptions(width_px=16), colours, max_width_px=0.2)
    assert round(wide.width()) == 16 and round(narrow.width()) == 6
    assert round(thin.width()) == 1
    img, _ = _draw(_sounding(doi=None, values=(10.0, 10.0, 10.0)), ColumnOptions(width_px=16),
                   colours, max_width_px=3.0)
    row = [img.pixel(x, 100) for x in range(95, 106)]
    fill = _scale_rgb(_scale(), 10.0)
    painted = [p for p in row if p != 0xFFFFFFFF]
    assert len(painted) == 3 and all(_close(p, fill, tol=2) for p in painted)   # no outline


def test_layer_text_names_the_resistivity(qgis_app):
    from groundwork_geophysics.section.borehole_draw import ColumnOptions
    from groundwork_geophysics.section.sounding_draw import layer_texts, scale_colours
    p = _sounding(values=(35.0, 120.4, 1234.0))
    assert [iv.text for iv in layer_texts(p)] == ["35 Ω·m", "120 Ω·m", "1230 Ω·m"]
    _, plain = _draw(p, ColumnOptions(width_px=16), scale_colours(_scale()))
    _, texted = _draw(p, ColumnOptions(width_px=16, layer_text=True), scale_colours(_scale()))
    assert texted.right() > plain.right() + 20


# -- on the section ---------------------------------------------------------------------------
def _section(points, **view):
    from groundwork_geophysics.core.context import ContextItems
    return ContextItems(points=points, sounding_views={0: _setting(**view)})


def test_section_draws_sounding_columns_in_the_models_scale(qgis_app):
    p = _sounding(60.0, tops=(0.0, 1.0), values=(10.0, 500.0), bottom=2.5, doi=None)
    scale = _scale()
    img = _img(_results(_section([p], column_px=20), layers=[_layer(scale)]))
    assert _close(img.pixel(_x(60.0), _y(-0.5)), _scale_rgb(scale, 10.0), tol=3)
    assert _close(img.pixel(_x(60.0), _y(-1.5)), _scale_rgb(scale, 500.0), tol=3)
    assert _close(img.pixel(_x(60.0) + 7, _y(-1.5)), _scale_rgb(scale, 500.0), tol=3)
    assert img.pixel(_x(60.0) + 13, _y(-1.5)) == 0xFFFFFFFF
    assert img.pixel(_x(60.0), _y(-2.7)) == 0xFFFFFFFF                 # ends at its bottom


def _painted_columns(img, y):
    return {x for x in range(img.width()) if img.pixel(x, y) != 0xFFFFFFFF}


def test_dense_line_columns_are_narrow_and_never_share_a_pixel_column(qgis_app):
    """200 soundings on 400 px: each column at most 2 px wide; no pixel column is painted by
    two soundings (every second one drawn alone paints none the others paint)."""
    ss = 40.0 + 0.2 * np.arange(200)                   # 2 px apart (10 px per metre)
    points = [_sounding(float(s), tops=(0.0, 1.0), values=(10.0, 500.0), bottom=2.0,
                        doi=None) for s in ss]
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter
    from groundwork_geophysics.section.borehole_draw import ColumnOptions
    from groundwork_geophysics.section.sounding_draw import (bounds_m, draw_sounding,
                                                            limits_px, scale_colours,
                                                            spacing_m)
    scale = _scale()
    row = _y(-0.5)
    full = _painted_columns(_img(_results(_section(points), layers=[_layer(scale)])), row)
    gaps = spacing_m(points)
    assert gaps[id(points[100])] == pytest.approx(0.2)
    bounds = bounds_m(points)

    def alone(pts):
        """``pts`` drawn as in the whole line (the same limit on each side as the section
        draws them), without the others."""
        img = QImage(400, 200, QImage.Format.Format_ARGB32)
        img.fill(0xFFFFFFFF)
        painter = QPainter(img)
        try:
            rc = QgsRenderContext.fromQPainter(painter)
            for p in pts:
                draw_sounding(painter, rc, 10.0 * p.s - 400.0, lambda d: 50.0 + 50.0 * d, p,
                              ColumnOptions(width_px=16), scale_colours(scale), {}, {},
                              None, limits_px(bounds[id(p)], lambda s: 10.0 * s - 400.0))
        finally:
            painter.end()
        return _painted_columns(img, row)

    evens, odds = alone(points[0::2]), alone(points[1::2])
    assert evens and odds and not evens & odds
    assert full == evens | odds
    widths = [len(alone([p])) for p in points]
    # inside the line 2 px; the first and the last reach their free outer side's half
    # column width (8 px) besides
    assert max(widths[1:-1]) <= 2 and min(widths) >= 1 and max(widths) <= 10
    lone = _painted_columns(_img(_results(_section([points[100]]), layers=[_layer(scale)])),
                            row)
    assert len(lone) > 10                               # alone it has its full width


def test_another_entrys_soundings_do_not_narrow_a_column(qgis_app):
    from groundwork_geophysics.core.context import ContextItems
    a = _sounding(60.0, tops=(0.0,), values=(10.0,), bottom=2.0, doi=None)
    b = _sounding(60.4, tops=(0.0,), values=(10.0,), bottom=2.0, doi=None, entry=1)
    items = ContextItems(points=[a, b], sounding_views={0: _setting(column_px=16),
                                                       1: _setting(column_px=2)})
    cols = _painted_columns(_img(_results(items, layers=[_layer(_scale())])), _y(-1.0))
    assert len([x for x in cols if x < _x(60.2)]) >= 8   # a keeps its 16 px (its half)


def test_sounding_labels_are_placed_last(qgis_app):
    from groundwork_geophysics.core.context import LogInterval, ProjectedPoint
    from groundwork_geophysics.section.context_render import _label_priority
    p = _sounding(60.0)
    bh = ProjectedPoint(60.0, 1.0, "B1", "borehole", 0.0, [LogInterval(0.0, 1.0, "Sand")])
    plain = ProjectedPoint(60.0, 1.0, "P", "point")
    assert _label_priority(p) > _label_priority(plain) > _label_priority(bh)


def test_z_range_reaches_a_soundings_bottom(qgis_app):
    from groundwork_geophysics.section.context_render import context_z_values
    p = _sounding(60.0, bottom=40.0, z_top=100.0)
    assert context_z_values(_section([p]), None) == [pytest.approx(60.0)]


def test_snap_targets_include_sounding_layer_tops(qgis_app, dock):
    from groundwork_geophysics.core.context import ContextItems
    p = _sounding(12.0, tops=(0.0, 2.5, 6.0), values=(10.0, 20.0, 30.0), bottom=9.0,
                  z_top=100.0)
    dock.provider.context_source = lambda profile: ContextItems(points=[p])
    bounds = set(dock.interp.snap_targets().boundaries)
    assert {(12.0, 100.0), (12.0, 97.5), (12.0, 94.0)} <= bounds
    assert (12.0, 91.0) not in bounds                   # the drawn bottom is no boundary


def _plan(items):
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter, QTransform
    from groundwork_geophysics.section.context_render import plan_labels
    img = QImage(400, 200, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        rc = QgsRenderContext.fromQPainter(painter)
        surface = (np.array([40.0, 80.0]), np.array([-1.5, -1.5]))
        return plan_labels(painter, rc, QTransform(10.0, 0.0, 0.0, -50.0, -400.0, 50.0),
                           items, surface)
    finally:
        painter.end()


def test_labels_of_columns_denser_than_their_labels_are_left_out(qgis_app):
    sparse = [_sounding(s) for s in (45.0, 60.0, 75.0)]          # 150 px apart
    dense = [_sounding(50.0 + 0.3 * i, label=f"TEM {i}") for i in range(20)]   # 3 px
    plan = _plan(_section(sparse))
    assert sorted(lab.text for lab in plan.values()) == ["S45", "S60", "S75"]
    assert _plan(_section(dense)) == {}


def test_with_two_models_the_columns_take_the_topmost_as_the_tie_strips(qgis_app):
    from groundwork_geophysics.section.sounding_draw import sounding_colours
    below, top = _layer(_scale(1.0, 1000.0)), _layer(_scale(10.0, 100.0))
    colour_of = sounding_colours(_setting(), [below, top], None)    # drawing order: last on top
    assert _rgb(colour_of(35.0)) == _scale_rgb(_scale(10.0, 100.0), 35.0)


def test_a_sounding_curve_nobody_styled_is_logarithmic_by_default(qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context_settings import (ContextSettings, SoundingSetting,
                                                            sounding_curve_key)
    from groundwork_geophysics.section.borehole_style import default_curve_styles
    setting = SoundingSetting("pts", log_layer_id="tab", value_field="rho")
    styles = default_curve_styles(ContextSettings(soundings=[setting]), QgsProject.instance())
    assert styles[sounding_curve_key(setting)].log


def test_a_smooth_models_many_tops_are_no_snap_targets(qgis_app, dock):
    from groundwork_geophysics.core.context import ContextItems
    smooth = _sounding(20.0, tops=tuple(float(i) for i in range(30)),
                       values=tuple(10.0 + i for i in range(30)), bottom=40.0, z_top=100.0)
    few = _sounding(12.0, tops=(0.0, 2.5), values=(10.0, 20.0), bottom=9.0, z_top=100.0)
    dock.provider.context_source = lambda profile: ContextItems(points=[few, smooth])
    targets = dock.interp.snap_targets()
    bounds = set(targets.boundaries)
    assert {(12.0, 100.0), (12.0, 97.5)} <= bounds and not any(s == 20.0 for s, _z in bounds)
    assert targets.array("boundaries") is targets.array("boundaries")     # made once


def test_hover_works_out_the_spacing_once_per_context(qgis_app, monkeypatch):
    from groundwork_geophysics.section import dock_context, sounding_draw
    calls = []
    real = sounding_draw.bounds_m
    monkeypatch.setattr(sounding_draw, "bounds_m", lambda pts, *a: calls.append(1) or real(pts))
    ctx = _section([_sounding(10.0), _sounding(20.0)])
    for _ in range(3):
        half = dock_context.half_widths(ctx, 0.1, 0.4)
        assert half(ctx.points[0])[1] > 0
        dock_context.right_extents(ctx, 0.1)(ctx.points[0])
    assert len(calls) == 1


def test_shown_again_counts_each_kind():
    from groundwork_geophysics.section.dock import counted
    assert counted(2, 1) == "2 boreholes and 1 sounding"
    assert counted(1, 0) == "1 borehole" and counted(0, 3) == "3 soundings"


# -- follow-up: columns meet on an uneven line; names over their own column ---------------------
def test_on_an_uneven_line_neighbouring_columns_meet_and_never_share_a_pixel(qgis_app):
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter
    from groundwork_geophysics.section.borehole_draw import ColumnOptions
    from groundwork_geophysics.section.sounding_draw import (bounds_m, draw_sounding, limits_px,
                                                            scale_colours)
    ss = np.cumsum([42.0, 1.2, 1.3, 1.1, 1.4, 1.25, 1.35])   # 11 to 14 px apart, 16 px wide
    points = [_sounding(float(s), tops=(0.0, 1.0), values=(10.0, 500.0), bottom=2.0, doi=None)
              for s in ss]
    scale = _scale()
    row = _y(-0.5)
    full = _painted_columns(_img(_results(_section(points), layers=[_layer(scale)])), row)
    first, last = _x(float(ss[0])), _x(float(ss[-1]))
    assert set(range(first, last + 1)) <= full                # no white slit between them
    bounds = bounds_m(points)

    def alone(p):
        img = QImage(400, 200, QImage.Format.Format_ARGB32)
        img.fill(0xFFFFFFFF)
        painter = QPainter(img)
        try:
            rc = QgsRenderContext.fromQPainter(painter)
            draw_sounding(painter, rc, 10.0 * p.s - 400.0, lambda d: 50.0 + 50.0 * d, p,
                          ColumnOptions(width_px=16), scale_colours(scale), {}, {}, None,
                          limits_px(bounds[id(p)], lambda s: 10.0 * s - 400.0))
        finally:
            painter.end()
        return _painted_columns(img, row)

    spans = [alone(p) for p in points]
    assert all(not a & b for i, a in enumerate(spans) for b in spans[i + 1:])
    assert set().union(*spans) == full


def test_names_stand_where_they_have_room_each_sounding_on_its_own(qgis_app):
    """Edwards TEM line 5 at about 1.45 px per metre: the name of the sounding at 0 m has
    room over its column; the two of a repeat 2 cm apart are each tried, and neither has
    room (each would reach over the other's half column); the dense ones do not."""
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter, QTransform
    from groundwork_geophysics.section.context_render import plan_labels
    names = ((0.0, "L5-20-1_Project49"), (54.289, "L5-20-2_Project48"),
             (63.783, "L5-20-3_Project47"), (138.897, "L5-40-1_Project45"),
             (138.919, "L5-20-4_Project46"), (169.119, "L5-100-1_Project50"),
             (242.435, "L5-40-2_Project52"), (242.454, "L5-100-1_Project51"),
             (513.02, "L5-40-3_Project44"), (625.036, "L5-40-4_Project43"))
    items = _section([_sounding(s, label=name, z_top=735.0) for s, name in names],
                     column_px=16)
    img = QImage(1100, 400, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        rc = QgsRenderContext.fromQPainter(painter)
        surface = (np.array([0.0, 625.036]), np.array([735.0, 735.0]))
        plan = plan_labels(painter, rc, QTransform(1.45, 0.0, 0.0, -1.0, 50.0, 1000.0),
                           items, surface)
    finally:
        painter.end()
    shown = sorted(lab.text for lab in plan.values())
    assert {"L5-20-1_Project49", "L5-40-3_Project44"} <= set(shown)
    assert "L5-40-4_Project43" in shown
    assert not {"L5-40-2_Project52", "L5-100-1_Project51"} & set(shown)
    assert not {"L5-20-2_Project48", "L5-20-3_Project47"} & set(shown)


def test_a_repeat_pair_is_two_half_columns_side_by_side(qgis_app):
    """Two soundings 3 cm apart: each its own column (the first along the line on the left),
    together as wide as one; no pixel painted by both."""
    a = _sounding(60.0, tops=(0.0,), values=(10.0,), bottom=2.0, doi=None)
    b = _sounding(60.03, tops=(0.0,), values=(500.0,), bottom=2.0, doi=None)
    scale = _scale()
    img = _img(_results(_section([a, b], column_px=16), layers=[_layer(scale)]))
    row = _y(-1.0)
    left = [x for x in range(img.width()) if _close(img.pixel(x, row), _scale_rgb(scale, 10.0),
                                                    tol=3)]
    right = [x for x in range(img.width()) if _close(img.pixel(x, row),
                                                     _scale_rgb(scale, 500.0), tol=3)]
    assert left and right and max(left) < min(right)
    assert 14 <= len(left) + len(right) <= 17


def test_soundings_without_a_pixel_of_their_own_are_counted(qgis_app):
    from groundwork_geophysics.section.sounding_draw import undrawn
    pts = [_sounding(40.0 + 0.02 * i) for i in range(100)]      # 2 m over 20 px
    n = undrawn(pts, lambda s: 10.0 * s - 400.0, lambda _p: 16)
    assert 70 <= n < 100                                      # each pixel holds one at most
    assert undrawn(pts[:2], lambda s: 10.0 * s - 400.0, lambda _p: 16) == 0
    assert undrawn([_sounding(40.0 + i) for i in range(30)], lambda s: 10.0 * s - 400.0,
                   lambda _p: 16) == 0


# -- polish: a line's free ends, outlines of touching columns ----------------------------------
def test_a_pair_at_a_lines_end_keeps_its_outer_half_width_at_any_zoom():
    """A repeat pair 3 cm apart (the whole line): each outer side reaches half the column
    width (8 of 16 px) at 10, 100 and 500 px per metre; the two meet half-way."""
    from groundwork_geophysics.section.sounding_draw import bounds_m, column_span, limits_px
    a, b = _sounding(60.0), _sounding(60.03)
    bounds = bounds_m([a, b])
    for ppm in (10.0, 100.0, 500.0):          # 0.3, 3 and 15 px apart: touching
        def to_px(s, ppm=ppm):
            return 200.0 + ppm * (s - 60.0)
        la, ra = column_span(to_px(a.s), 16, None, limits_px(bounds[id(a)], to_px))
        lb, rb = column_span(to_px(b.s), 16, None, limits_px(bounds[id(b)], to_px))
        assert ra == lb, ppm                                   # they meet, never overlap
        assert la == 192 and rb == round(to_px(b.s) + 8.0), ppm
        assert rb - la >= 16, ppm


def test_hover_takes_the_free_outer_side_as_drawn():
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.section.dock_context import half_widths
    a, b = _sounding(60.0), _sounding(60.03)
    ctx = ContextItems(points=[a, b], sounding_views={0: _setting(column_px=16)})
    per_px = 0.01                                              # 100 px per metre
    half = half_widths(ctx, per_px, per_px * 96 / 25.4)
    assert half(a) == (pytest.approx(0.08), pytest.approx(0.015))
    assert half(b) == (pytest.approx(0.015), pytest.approx(0.08))


def test_a_column_touching_its_neighbours_has_no_outline_a_free_one_keeps_it(qgis_app):
    """U7, restored: a column of 4 px or more narrowed to its neighbours' spacing has no
    outline; a free column keeps it."""
    from groundwork_geophysics.section.borehole_draw import ColumnOptions
    from groundwork_geophysics.section.sounding_draw import scale_colours
    colours = scale_colours(_scale())
    p = _sounding(doi=None, values=(10.0, 10.0, 10.0))
    fill = _scale_rgb(_scale(), 10.0)
    free, _ = _draw(p, ColumnOptions(width_px=16), colours, max_width_px=40.0)
    limited, _ = _draw(p, ColumnOptions(width_px=16), colours, max_width_px=10.0)
    assert not _close(free.pixel(92, 100), fill, tol=30)            # the outline at the edge
    assert all(_close(limited.pixel(x, 100), fill, tol=2) for x in range(95, 105))
    assert all(_close(limited.pixel(100, y), fill, tol=2) for y in (20, 60, 219))


def _draw_limited(p, limits):
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter

    from groundwork_geophysics.section.borehole_draw import ColumnOptions
    from groundwork_geophysics.section.sounding_draw import draw_sounding, scale_colours
    img = QImage(400, 300, QImage.Format.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    painter = QPainter(img)
    try:
        draw_sounding(painter, QgsRenderContext.fromQPainter(painter), 100.0,
                      lambda d: 20.0 + 5.0 * d, p, ColumnOptions(width_px=16),
                      scale_colours(_scale()), {}, {}, None, limits)
    finally:
        painter.end()
    return img


def test_a_column_cut_by_neighbours_on_both_sides_has_no_side_lines(qgis_app):
    """Inside a run of touching columns (cut half-way to each neighbour, 10 of 16 px): no
    line down either side, only its top and bottom (the run's frame)."""
    p = _sounding(doi=None, values=(10.0, 10.0, 10.0))
    fill = _scale_rgb(_scale(), 10.0)
    img = _draw_limited(p, (95.0, 105.0))
    assert all(_close(img.pixel(x, 100), fill, tol=2) for x in range(95, 105))
    assert img.pixel(94, 100) == img.pixel(105, 100) == 0xFFFFFFFF
    assert all(_close(img.pixel(x, 20), (0, 0, 0), tol=60) for x in range(95, 105))
    free = _draw_limited(p, (80.0, 120.0))                    # neighbours farther: free
    assert _close(free.pixel(92, 100), (0, 0, 0), tol=60)


def test_a_repeat_pair_is_one_frame_with_a_divider_down_the_middle(qgis_app):
    """Item 14: the two half columns (8 px each) are split by a divider, not by colour
    alone (until then this pinned the outer sides only)."""
    a = _sounding(60.0, tops=(0.0,), values=(10.0,), bottom=2.0, doi=None)
    b = _sounding(60.03, tops=(0.0,), values=(500.0,), bottom=2.0, doi=None)
    scale = _scale()
    img = _img(_results(_section([a, b], column_px=16), layers=[_layer(scale)]))
    mid = _y(-1.0)
    painted = sorted(_painted_columns(img, mid))
    dark = [x for x in painted if _close(img.pixel(x, mid), (0, 0, 0), tol=60)]
    assert dark == [painted[0], _x(60.015), painted[-1]]      # the outer sides and divider
    inner = [x for x in painted[1:-1] if x != _x(60.015)]
    assert all(_close(img.pixel(x, mid), _scale_rgb(scale, 10.0), tol=3)
               or _close(img.pixel(x, mid), _scale_rgb(scale, 500.0), tol=3) for x in inner)
    top = _y(0.0)
    assert all(_close(img.pixel(x, top), (0, 0, 0), tol=60) for x in painted)   # one frame


# -- a divider between soundings that share one outline ---------------------------------------
def _pair(bottom_b=2.0, values_b=(10.0,)):
    """A repeat pair 3 cm apart at 16 px: two half columns of 8 px meeting at pixel 200."""
    a = _sounding(60.0, tops=(0.0,), values=(10.0,), bottom=2.0, doi=None)
    b = _sounding(60.03, tops=(0.0,), values=values_b, bottom=bottom_b, doi=None)
    return _img(_results(_section([a, b], column_px=16), layers=[_layer(_scale())]))


def test_a_pair_with_the_same_model_is_split_by_a_divider(qgis_app):
    """Identical models: the pixel column where the two meet has the outline colour from
    the tops down to the bottoms, so the pair never reads as one sounding."""
    img = _pair()
    fill = _scale_rgb(_scale(), 10.0)
    boundary = _x(60.015)                                      # 200: b's first pixel
    assert _close(img.pixel(boundary - 3, _y(-1.0)), fill, tol=3)
    assert _close(img.pixel(boundary + 3, _y(-1.0)), fill, tol=3)
    for z in (-0.1, -0.5, -1.0, -1.5, -1.9):
        assert _close(img.pixel(boundary, _y(z)), (0, 0, 0), tol=60), z
    assert img.pixel(boundary, _y(-2.0) + 3) == 0xFFFFFFFF      # not below the bottoms


def test_a_step_between_different_bottoms_is_closed(qgis_app):
    """b ends at 1 m, a at 2 m: below b's bottom a's side is free and gets its line, so the
    outline of the pair is closed where the bottom line steps."""
    img = _pair(bottom_b=1.0)
    boundary = _x(60.015)
    for z in (-0.5, -0.9, -1.2, -1.5, -1.9):
        assert _close(img.pixel(boundary, _y(z)), (0, 0, 0), tol=60), z
    assert img.pixel(boundary + 3, _y(-1.5)) == 0xFFFFFFFF      # b ends at 1 m


def test_a_dense_line_has_no_dividers(qgis_app):
    """2 px columns (narrower than MIN_OUTLINE_PX): split by colour alone, no dividers."""
    ss = 40.0 + 0.2 * np.arange(200)
    points = [_sounding(float(s), tops=(0.0, 1.0), values=(10.0, 500.0), bottom=2.0,
                        doi=None) for s in ss]
    img = _img(_results(_section(points), layers=[_layer(_scale())]))
    row = _y(-0.5)
    fill = _scale_rgb(_scale(), 10.0)
    inner = range(_x(float(ss[0])) + 2, _x(float(ss[-1])) - 1)
    assert all(_close(img.pixel(x, row), fill, tol=3) for x in inner)


def test_a_wide_column_beside_a_narrow_one_keeps_its_frame_closed(qgis_app):
    """Review minor 1, at an overview zoom (10 px per metre, 16 px columns): a repeat pair
    3 cm apart and a third sounding 50 cm on, all with the same model. The pair's second
    column is 3 px wide (narrower than MIN_OUTLINE_PX): the wide ones beside it close their
    frame on their own edge pixel; the narrow one keeps its colour, as on a dense line."""
    pts = [_sounding(s, tops=(0.0,), values=(10.0,), bottom=2.0, doi=None)
           for s in (60.0, 60.03, 60.5)]
    img = _img(_results(_section(pts, column_px=16), layers=[_layer(_scale())]))
    fill = _scale_rgb(_scale(), 10.0)
    row = _y(-1.0)
    # a: [192, 200), b: [200, 203), c: [203, 213)
    assert _close(img.pixel(199, row), (0, 0, 0), tol=60)          # a's own right edge
    assert _close(img.pixel(203, row), (0, 0, 0), tol=60)          # c's own left edge
    assert all(_close(img.pixel(x, row), fill, tol=3) for x in (200, 201, 202))   # b
    assert all(_close(img.pixel(x, row), fill, tol=3) for x in range(193, 199))


def test_soundings_without_a_pixel_between_two_columns_do_not_hide_the_divider(qgis_app):
    """Review minor 2: three soundings at exactly one place: the middle one has no pixel of
    its own; the outer two touch and are split by a divider."""
    pts = [_sounding(60.0, tops=(0.0,), values=(10.0,), bottom=2.0, doi=None, label=f"S{i}",
                     bid=f"S{i}") for i in range(3)]
    img = _img(_results(_section(pts, column_px=16), layers=[_layer(_scale())]))
    fill = _scale_rgb(_scale(), 10.0)
    row = _y(-1.0)
    assert _close(img.pixel(200, row), (0, 0, 0), tol=60)
    assert _close(img.pixel(196, row), fill, tol=3) and _close(img.pixel(204, row), fill, tol=3)


# -- polish 2: names inside the plot -----------------------------------------------------------
def _plan_clipped(items, clip, surface_z=-1.5):
    """``plan_labels`` with the painter clipped to ``clip`` (the plot area), as the panel
    and plates draw; 10 px per metre along, 50 px per metre up, 0 m at y 50."""
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtCore import QRectF
    from qgis.PyQt.QtGui import QImage, QPainter, QTransform
    from groundwork_geophysics.section.context_render import plan_labels
    img = QImage(400, 300, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        painter.setClipRect(QRectF(*clip))
        rc = QgsRenderContext.fromQPainter(painter)
        surface = (np.array([40.0, 80.0]), np.array([surface_z, surface_z]))
        return plan_labels(painter, rc, QTransform(10.0, 0.0, 0.0, -50.0, -400.0, 50.0),
                           items, surface)
    finally:
        painter.end()


def test_a_name_that_would_cross_the_plot_edge_is_left_out_never_cut(qgis_app):
    """At 45 m the column stands on the plot's left edge (x 50): its name would be cut by
    the frame, so it is left out; the sounding itself is still drawn (not planned here)."""
    edge, inside = _sounding(45.0, label="EDGE-1"), _sounding(60.0, label="MID-1")
    plan = _plan_clipped(_section([edge, inside], column_px=16), (50, 0, 300, 300))
    shown = {lab.text for lab in plan.values()}
    assert shown == {"MID-1"}
    plan = _plan_clipped(_section([edge, inside], column_px=16), (0, 0, 400, 300))
    assert {lab.text for lab in plan.values()} == {"EDGE-1", "MID-1"}


def test_a_name_with_room_under_the_plot_top_is_drawn_inside_it(qgis_app):
    """The ground 30 px under the plot's top edge on a profile without a band or notes:
    the first label row would reach above the frame, but the name fits between the frame
    and the room kept for station numbers, so it is drawn there, inside the frame."""
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter
    from groundwork_geophysics.section.context_render import station_marks_px, mm
    p = _sounding(60.0, label="L5-20-1")
    surface_y = 50.0 + 50.0 * 1.5                         # the ground at -1.5 m: y 125
    img = QImage(10, 10, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        room = station_marks_px(mm(QgsRenderContext.fromQPainter(painter), 1.0))
    finally:
        painter.end()
    top = surface_y - room - 20.0                          # 20 px for a name of ~14 px
    plan = _plan_clipped(_section([p], column_px=16), (0, top, 400, 300 - top))
    (label,) = plan.values()
    assert label.text == "L5-20-1"
    assert top + 8 <= label.y <= surface_y - room          # under the frame, above the marks


# -- polish 2, fix round 1: only sounding names follow the new rules -----------------------------
_B, _M, _R = ("BH-LEFT", 40.0), ("BH-MID", 200.0), ("BH-RIGHT", 360.0)
_ROW0, _NOTE_ROW0, _NOTE_ROW1 = 104.05, 100.27, 85.27
_PLAIN = sorted([(n, x, _ROW0) for n, x in (_B, _M, _R, ("P3", 160.0), ("PT", 120.0),
                                             ("X-LINE", 260.0))])
_NOTED = sorted([(n, x, _NOTE_ROW0) for n, x in (_B, _R, ("P3", 160.0), ("PT", 120.0),
                                                  ("X-LINE", 260.0), ("wet ground", 200.0))]
                + [("BH-MID", 200.0, _NOTE_ROW1)])
#: the plan master (3722a50) makes of these cases, run on a worktree of master: boreholes at
#: both side edges are drawn (cut by the frame there, as always), nothing comes down under a
#: low top
AT_MASTER = {(band, notes, top): (_NOTED if notes else _PLAIN) if top < 90 else []
             for band in (False, True) for notes in (False, True) for top in (0.0, 70.0, 95.0)}


def _borehole_only(band, notes):
    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.core.context import (BandSegment, ContextItems, Crossing,
                                                    ProjectedPoint)
    from groundwork_geophysics.core.field_notes import FieldNote
    from groundwork_geophysics.core.ties import Tie, TieColumn
    col = TieColumn("P3 model", np.array([0.0, -1.0]), np.array([-1.0, -2.0]),
                    np.array([10.0, 500.0]), ColorScale(), "resistivity", "ohm.m")
    pts = [ProjectedPoint(44.0, 1.0, "BH-LEFT", "borehole", -2.0),
           ProjectedPoint(60.0, 1.0, "BH-MID", "borehole", -2.0),
           ProjectedPoint(76.0, 1.0, "BH-RIGHT", "borehole", -2.0),
           ProjectedPoint(52.0, 1.0, "PT", "point")]
    return ContextItems(
        points=pts, crossings=[Crossing(66.0, "X-LINE", "line", 90.0, rgb=(0, 0, 255))],
        ties=[Tie(56.0, "p3", "P3", 30.0, 0.0, [col])],
        band=[BandSegment(40.0, 80.0, "Sand")] if band else [],
        field_notes=[FieldNote("n", "p1", 41.0, 79.0, "wet ground")] if notes else [])


def _plan_case(items, top):
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtCore import QRectF
    from qgis.PyQt.QtGui import QImage, QPainter, QTransform
    from groundwork_geophysics.section.context_render import plan_labels
    img = QImage(400, 300, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        painter.setClipRect(QRectF(50.0, top, 300.0, 300.0 - top))
        rc = QgsRenderContext.fromQPainter(painter)
        surface = (np.array([40.0, 80.0]), np.array([-2.0, -2.0]))
        return plan_labels(painter, rc, QTransform(10.0, 0.0, 0.0, -50.0, -400.0, 50.0),
                           items, surface)
    finally:
        painter.end()


@pytest.fixture
def ui_font(qgis_app):
    from qgis.PyQt.QtGui import QFont
    was = qgis_app.font()
    qgis_app.setFont(QFont("Segoe UI", 9))           # the font master's plans were made in
    yield
    qgis_app.setFont(was)


@pytest.mark.parametrize("band", [False, True])
@pytest.mark.parametrize("notes", [False, True])
@pytest.mark.parametrize("top", [0.0, 70.0, 95.0])
def test_labels_of_a_profile_without_soundings_are_planned_as_at_master(ui_font, band, notes,
                                                                        top):
    """Boreholes, a plain point, a crossing, a tie and a field note, with and without a band,
    with note lanes, at both side edges and under a low top: the plan is master's."""
    plan = _plan_case(_borehole_only(band, notes), top)
    got = sorted((lab.text, round(lab.x, 2), round(lab.y, 2)) for lab in plan.values())
    assert got == AT_MASTER[(band, notes, top)]


def test_a_sounding_name_is_left_out_only_when_its_drawn_backing_would_cross_the_side(
        ui_font):
    """Review M2: the side rule takes the drawn text with its backing (``draw_label``), not
    the wider span kept between neighbouring labels."""
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter
    from groundwork_geophysics.section.context_render import set_label_font
    img = QImage(10, 10, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        set_label_font(painter, QgsRenderContext.fromQPainter(painter))
        half = (painter.fontMetrics().horizontalAdvance("S-EDGE") + 4) / 2
    finally:
        painter.end()
    for gap, shown in ((1.0, True), (-1.0, False)):     # backing 1 px inside / outside
        s = (50.0 + half + gap + 400.0) / 10.0
        plan = _plan_clipped(_section([_sounding(s, label="S-EDGE")], column_px=16),
                             (50, 0, 300, 300))
        assert bool(plan) is shown, gap


# -- the divider threshold: a towed line reads as one band ---------------------------------------
def _run(step_m, n=12):
    """``n`` soundings with one model, ``step_m`` apart from 50 m (10 px per metre, 16 px
    columns): each column ``10 * step_m`` px wide inside the run."""
    pts = [_sounding(50.0 + step_m * i, tops=(0.0,), values=(10.0,), bottom=2.0, doi=None,
                     label=f"T{i}", bid=f"T{i}") for i in range(n)]
    return _img(_results(_section(pts, column_px=16), layers=[_layer(_scale())])), pts


def test_a_run_of_5_px_columns_has_no_inner_lines_but_its_outer_frame(qgis_app):
    img, pts = _run(0.5)
    fill = _scale_rgb(_scale(), 10.0)
    row = _y(-1.0)
    first, last = _x(pts[0].s), _x(pts[-1].s)
    inner = range(first + 3, last - 2)
    assert all(_close(img.pixel(x, row), fill, tol=3) for x in inner)    # one band
    painted = sorted(_painted_columns(img, row))
    assert _close(img.pixel(painted[0], row), (0, 0, 0), tol=60)          # its free ends
    assert _close(img.pixel(painted[-1], row), (0, 0, 0), tol=60)
    top, bottom = _y(0.0), _y(-2.0)
    for y in (top, bottom):                     # top and bottom: one unbroken line, no ticks
        assert all(_close(img.pixel(x, y), (0, 0, 0), tol=60)
                   for x in range(painted[0], painted[-1] + 1)), y


def test_a_run_of_8_px_columns_has_a_divider_between_each(qgis_app):
    img, pts = _run(0.8)
    row = _y(-1.0)
    for a, b in zip(pts[1:-2], pts[2:-1]):                 # the inner boundaries
        boundary = _x((a.s + b.s) / 2)
        assert any(_close(img.pixel(x, row), (0, 0, 0), tol=60)
                   for x in (boundary - 1, boundary, boundary + 1)), boundary


# -- the style window says when its style does not show ---------------------------------------
def test_style_note_names_the_layer_whose_scale_the_columns_take(qgis_app):
    from dataclasses import replace
    from groundwork_geophysics.section.sounding_draw import style_hidden_note
    model = _layer(_scale())
    model.dataset = replace(model.dataset, name="Line 5 model")
    note = style_hidden_note(_setting(), [model])
    assert "“Line 5 model”" in note and "QGIS style" in note and "Context Layers" in note


def test_style_note_is_empty_when_the_style_shows(qgis_app):
    from groundwork_geophysics.section.sounding_draw import style_hidden_note
    model = _layer(_scale())
    assert style_hidden_note(_setting(colour="style"), [model]) == ""    # QGIS style chosen
    assert style_hidden_note(_setting(), []) == ""                       # nothing lends a scale
    assert style_hidden_note(_setting(), [_layer(_scale(), visible=False)]) == ""
    assert style_hidden_note(_setting(), [_layer(_scale(), quantity="p_velocity")]) == ""


# -- an entry's own colour scale ------------------------------------------------------------
def test_own_scale_colours_the_columns_whatever_the_section_shows(qgis_app):
    from dataclasses import asdict
    from groundwork_geophysics.section.sounding_draw import sounding_colours, style_hidden_note
    own = _scale(5.0, 50.0)
    setting = _setting(colour="own", scale=asdict(own))
    colour_of = sounding_colours(setting, [_layer(_scale())], _graduated())
    for value in (3.0, 20.0, 700.0):
        assert _rgb(colour_of(value)) == _scale_rgb(own, value)
    assert style_hidden_note(setting, [_layer(_scale())]) == ""     # its window is the scale's


def test_own_scale_not_set_yet_is_the_default_scale_over_the_values(qgis_app):
    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.section.sounding_draw import sounding_colours
    colour_of = sounding_colours(_setting(colour="own"), [_layer(_scale())], _graduated(),
                                 values=[4.0, 400.0])
    auto = ColorScale.auto([4.0, 400.0], log=True, percentiles=(0, 100))
    assert _rgb(colour_of(40.0)) == _scale_rgb(auto, 40.0)


# -- labels and curve tracks from the entries -------------------------------------------------
def _items(points, **kw):
    from groundwork_geophysics.core.context import ContextItems
    return ContextItems(points=points, **kw)


def test_section_label_joins_the_parts_the_entry_chose(qgis_app):
    from groundwork_geophysics.core.context import BoreholeView, LogInterval, ProjectedPoint
    from groundwork_geophysics.section.context_render import point_label
    surface = (np.array([0.0, 100.0]), np.array([50.0, 50.0]))
    snd = ProjectedPoint(20.4, 3.2, "S1", "sounding", z_top=51.26, entry=0)
    items = _items([snd], sounding_views={0: _setting(labels=["name", "distance"])})
    text = point_label(items, snd, surface)
    assert text.startswith("S1 · 20 m, ") and text.endswith("3 m")
    items.sounding_views[0] = _setting(labels=["elevation"])
    assert "51" in point_label(items, snd, surface)                  # its own top
    snd.z_top = None
    assert "50" in point_label(items, snd, surface)                  # else the ground there
    items.sounding_views[0] = _setting(labels=[])
    assert point_label(items, snd, surface) == ""                    # no label at all
    items.sounding_views[0] = _setting()                             # the name, as before
    assert point_label(items, snd, surface) == "S1"
    bh = ProjectedPoint(40.0, -2.0, "B7", "borehole", z_top=49.0, entry=0,
                        log=[LogInterval(0.0, 1.0, "sand")])
    items = _items([bh], borehole_views={0: BoreholeView()})
    assert point_label(items, bh, surface).startswith("B7 ")         # name and offset, as before
    items.borehole_views[0] = BoreholeView(labels=("name", "distance"))
    assert point_label(items, bh, surface).startswith("B7 · 40 m, ")


def test_curve_track_width_comes_from_the_entry(qgis_app):
    from groundwork_geophysics.core.context import BoreholeView, ProjectedPoint
    from groundwork_geophysics.section.context_render_points import section_options
    snd = ProjectedPoint(20.0, 0.0, "S1", "sounding", entry=0)
    bh = ProjectedPoint(40.0, 0.0, "B7", "borehole", entry=0)
    items = _items([snd, bh], sounding_views={0: _setting(track_px=90)},
                   borehole_views={0: BoreholeView(track_px=70)})
    assert section_options(None, items, snd).track_px == 90
    assert section_options(None, items, bh).track_px == 70
    items = _items([snd], sounding_views={0: _setting()})
    assert section_options(None, items, snd).track_px == 30          # as before
