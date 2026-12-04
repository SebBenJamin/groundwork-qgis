"""Borehole intervals drawn with a QGIS renderer stored in the project per interval table."""
import pytest

from test_context_layers import AUTH, _add, _gatherer, _layer, profile, project  # noqa: F401


def _fields(*names):
    from qgis.core import QgsField, QgsFields
    from qgis.PyQt.QtCore import QMetaType
    out = QgsFields()
    for n in names:
        out.append(QgsField(n, QMetaType.Type.QString))
    return out


def _feature(fields, **values):
    from qgis.core import QgsFeature
    f = QgsFeature(fields)
    for k, v in values.items():
        f[k] = v
    return f


def _categorized(field="lithology", value="Sand", rgb=(240, 220, 120)):
    from qgis.core import QgsCategorizedSymbolRenderer, QgsFillSymbol, QgsRendererCategory
    sym = QgsFillSymbol.createSimple({"color": ",".join(map(str, rgb))})
    return QgsCategorizedSymbolRenderer(field, [QgsRendererCategory(value, sym, value)])


def _rgb(symbol):
    c = symbol.color()
    return c.red(), c.green(), c.blue()


def test_save_load_round_trip(project):
    from groundwork_geophysics.section.borehole_style import load_renderer, save_renderer
    save_renderer(project, "logs1", _categorized())
    back = load_renderer(project, "logs1")
    assert back is not None and back.type() == "categorizedSymbol"
    cat = back.categories()[0]
    assert cat.value() == "Sand" and _rgb(cat.symbol()) == (240, 220, 120)
    save_renderer(project, "logs1", None)
    assert load_renderer(project, "logs1") is None


def test_no_renderer_gives_label_colour(qgis_app):
    from groundwork_geophysics.core.lithology import label_colour
    from groundwork_geophysics.section.borehole_style import interval_symbols
    fields = _fields("lithology")
    (sym, feat), = interval_symbols(None, fields, [_feature(fields, lithology="Sand")],
                                    texts=["Sand"])
    assert _rgb(sym) == label_colour("Sand") and feat["lithology"] == "Sand"


def test_renderer_on_missing_field_falls_back(qgis_app):
    from groundwork_geophysics.core.lithology import label_colour
    from groundwork_geophysics.section.borehole_style import interval_symbols
    fields = _fields("lithology")
    (sym, _f), = interval_symbols(_categorized(field="gone"), fields,
                                  [_feature(fields, lithology="Sand")], texts=["Sand"])
    assert _rgb(sym) == label_colour("Sand")


def test_rule_with_bad_expression_falls_back(qgis_app):
    from qgis.core import QgsFillSymbol, QgsRuleBasedRenderer
    from groundwork_geophysics.core.lithology import label_colour
    from groundwork_geophysics.section.borehole_style import interval_symbols
    # built from a symbol: QGIS owns every rule (no Python-made rules handed over)
    renderer = QgsRuleBasedRenderer(QgsFillSymbol.createSimple({"color": "255,0,0"}))
    renderer.rootRule().children()[0].setFilterExpression("\"lithology\" = = 'x' (((")
    fields = _fields("lithology")
    (sym, _f), = interval_symbols(renderer, fields,
                                  [_feature(fields, lithology="Clay")], texts=["Clay"])
    assert _rgb(sym) == label_colour("Clay")


def test_gatherer_attaches_symbols(project, profile):
    from groundwork_geophysics.core.context_settings import BoreholeSetting, ContextSettings
    from groundwork_geophysics.section.borehole_style import save_renderer
    bh = _layer(project, "Point", "BH", "bid:string")
    _add(bh, "POINT(20 1)", ["B1"])
    log = _layer(project, "NoGeometry", "Log",
                 "bid:string&field=top:double&field=bot:double&field=lith:string"
                 "&field=code:string")
    _add(log, None, ["B1", 0.0, 2.0, "fine sand", "S"])
    _add(log, None, ["B1", 2.0, 3.0, "clay", "T"])
    # styled on a field the gatherer does not otherwise read
    save_renderer(project, log.id(), _categorized(field="code", value="S", rgb=(10, 200, 30)))
    g = _gatherer(project, ContextSettings(boreholes=[BoreholeSetting(
        bh.id(), "bid", "", log.id(), "bid", "top", "bot", "lith")]))
    p = g.items_for(profile).points[0]
    g.close()
    from groundwork_geophysics.core.lithology import label_colour
    assert _rgb(p.log[0].symbol) == (10, 200, 30)
    assert _rgb(p.log[1].symbol) == label_colour("clay")      # no category: neutral default
    assert p.log[0].feature["code"] == "S"


def test_curve_styles_round_trip(project):
    from groundwork_geophysics.core.borehole_curves import CurveStyle
    from groundwork_geophysics.section.borehole_style import curve_styles, save_curve_styles
    assert curve_styles(project) == {}
    styles = {"t:gr": CurveStyle(colour="#ff0000", log=True, vmin=1.0, vmax=1000.0)}
    save_curve_styles(project, styles)
    assert curve_styles(project) == styles


def test_gatherer_carries_views_and_curve_styles(project, profile):
    from groundwork_geophysics.core.borehole_curves import CurveStyle
    from groundwork_geophysics.core.context_settings import BoreholeSetting, ContextSettings
    from groundwork_geophysics.section.borehole_style import save_curve_styles
    bh = _layer(project, "Point", "BH", "bid:string")
    _add(bh, "POINT(20 1)", ["B1"])
    save_curve_styles(project, {"t:gr": CurveStyle(colour="#123456")})
    g = _gatherer(project, ContextSettings(boreholes=[BoreholeSetting(
        bh.id(), "bid", column_px=22, opacity=0.5, layer_text=True,
        section_curves=["t:gr"])]))
    items = g.items_for(profile)
    g.close()
    v = items.borehole_views[0]
    assert (v.column_px, v.opacity, v.layer_text, v.curve_keys) == (22, 0.5, True, ("t:gr",))
    assert items.curve_styles["t:gr"].colour == "#123456"
    assert items.mirrored(100.0).borehole_views == items.borehole_views


def test_style_loaded_once_per_entry_and_shared_per_class(project, profile, monkeypatch):
    """Performance: one load of the stored style per interval table and gather (not one per
    borehole), and intervals of the same class share one symbol copy."""
    from groundwork_geophysics.core.context_settings import BoreholeSetting, ContextSettings
    from groundwork_geophysics.section import borehole_style
    bh = _layer(project, "Point", "BH", "bid:string")
    for i, x in enumerate((10, 30, 50, 70)):
        _add(bh, f"POINT({x} 1)", [f"B{i}"])
    log = _layer(project, "NoGeometry", "Log",
                 "bid:string&field=top:double&field=bot:double&field=lith:string")
    for i in range(4):
        _add(log, None, [f"B{i}", 0.0, 1.0, "sand"])
        _add(log, None, [f"B{i}", 1.0, 2.0, "Sand"])
    borehole_style.save_renderer(project, log.id(), _categorized(field="lith", value="sand"))
    loads = []
    real = borehole_style.load_renderer
    monkeypatch.setattr(borehole_style, "load_renderer",
                        lambda *a: loads.append(1) or real(*a))
    g = _gatherer(project, ContextSettings(boreholes=[BoreholeSetting(
        bh.id(), "bid", "", log.id(), "bid", "top", "bot", "lith")]))
    items = g.items_for(profile)
    g.close()
    assert len(loads) == 1
    sands = [iv.symbol for p in items.points for iv in p.log if iv.text == "sand"]
    assert len(sands) == 4 and all(s is sands[0] for s in sands)


def test_snapshot_copy_clones_each_distinct_symbol_once(qgis_app):
    import copy

    from qgis.core import QgsFillSymbol

    from groundwork_geophysics.core.context import ContextItems, LogInterval, ProjectedPoint
    sym = QgsFillSymbol.createSimple({})
    pts = [ProjectedPoint(float(i), 0.0, f"B{i}", "borehole", 10.0,
                          [LogInterval(0.0, 1.0, "sand", sym), LogInterval(1.0, 2.0, "sand", sym)])
           for i in range(3)]
    copied = copy.deepcopy(ContextItems(points=pts))
    syms = [iv.symbol for p in copied.points for iv in p.log]
    assert all(s is syms[0] for s in syms) and syms[0] is not sym



def test_bad_curve_style_values_fall_back_one_by_one(project):
    """Minor 2: a hand-edited project with wrong values gives the default for that value,
    never a crash later when drawing."""
    import json

    from groundwork_geophysics.core.borehole_curves import CurveStyle
    from groundwork_geophysics.section.borehole_style import (CURVE_STYLES_KEY, STYLE_SCOPE,
                                                             curve_styles)
    project.writeEntry(STYLE_SCOPE, CURVE_STYLES_KEY, json.dumps({"k": {
        "colour": "red", "width_mm": "x", "dash": "wiggly", "fill": "up", "log": "yes",
        "vmin": "abc", "vmax": float("inf"), "fill_colour": "#11223344"}}))
    s = curve_styles(project)["k"]
    d = CurveStyle()
    assert (s.colour, s.width_mm, s.dash, s.fill, s.log, s.vmin, s.vmax) == (
        d.colour, d.width_mm, d.dash, d.fill, d.log, None, None)
    assert s.fill_colour == "#11223344"


def test_curve_style_dialog_rejects_nan_and_inf(qgis_app):
    from groundwork_geophysics.ui.curve_style_dialog import _number
    assert _number("nan") is None and _number("inf") is None and _number("2,5") == 2.5



def test_class_switched_off_is_left_unfilled(qgis_app):
    """Minor 6: a category the user unticked draws no fill (not a neutral colour); values
    without any class still get their neutral colour."""
    from groundwork_geophysics.core.lithology import label_colour
    from groundwork_geophysics.section.borehole_style import interval_symbols
    fields = _fields("lithology")
    r = _categorized()
    r.updateCategoryRenderState(0, False)
    (off, _f), (other, _g) = interval_symbols(
        r, fields, [_feature(fields, lithology="Sand"), _feature(fields, lithology="Clay")],
        texts=["Sand", "Clay"])
    from qgis.PyQt.QtCore import Qt
    assert off.symbolLayer(0).brushStyle() == Qt.BrushStyle.NoBrush
    assert _rgb(other) == label_colour("Clay")


def _two_curves():
    from groundwork_geophysics.core.context_settings import (BoreholeSetting, ContextSettings,
                                                            CurveField, CurveTableSetting)
    return ContextSettings(boreholes=[BoreholeSetting("bh", "id", curve_tables=[
        CurveTableSetting("t", "id", "d", [CurveField("toc", "%"), CurveField("clay", "%")])])])


def test_each_curve_without_a_style_gets_its_own_colour(project):
    """Curves nobody styled yet differ in colour (from QGIS's colour ramps, in the order of
    the Context layers settings), so two curves side by side are told apart."""
    from groundwork_geophysics.section.borehole_style import curve_styles
    styles = curve_styles(project, _two_curves())
    assert set(styles) == {"t:toc", "t:clay"}
    assert styles["t:toc"].colour != styles["t:clay"].colour
    assert styles["t:toc"].fill_colour.startswith(styles["t:toc"].colour)   # same hue, see-through
    assert curve_styles(project, _two_curves()) == styles                   # stable


def test_a_saved_curve_style_is_kept_over_the_default(project):
    from groundwork_geophysics.core.borehole_curves import CurveStyle
    from groundwork_geophysics.section.borehole_style import curve_styles, save_curve_styles
    save_curve_styles(project, {"t:clay": CurveStyle(colour="#8b4513", fill="left")})
    styles = curve_styles(project, _two_curves())
    assert styles["t:clay"] == CurveStyle(colour="#8b4513", fill="left")
    assert styles["t:toc"].colour != "#8b4513"


def test_the_curve_style_dialog_starts_from_the_curves_own_colours(project):
    from groundwork_geophysics.section.borehole_style import curve_styles
    from groundwork_geophysics.ui.context_dialog import write_settings
    from groundwork_geophysics.ui.curve_style_dialog import CurveStyleDialog
    write_settings(project, _two_curves())
    dlg = CurveStyleDialog(project, {"t:toc": "toc %", "t:clay": "clay %"}, lambda: None)
    shown = {k: row.style().colour for k, row in dlg.rows.items()}
    assert shown == {k: s.colour for k, s in curve_styles(project, _two_curves()).items()}
    dlg.deleteLater()


def test_curve_caption_is_kept_and_a_wrong_value_gives_the_default(project):
    import json

    from groundwork_geophysics.core.borehole_curves import CurveStyle
    from groundwork_geophysics.section.borehole_style import (CURVE_STYLES_KEY, STYLE_SCOPE,
                                                               curve_styles, save_curve_styles)
    save_curve_styles(project, {"t:gr": CurveStyle(caption=False)})
    assert curve_styles(project)["t:gr"].caption is False
    project.writeEntry(STYLE_SCOPE, CURVE_STYLES_KEY,
                       json.dumps({"t:gr": {"caption": "no"}, "t:old": {"colour": "#112233"}}))
    styles = curve_styles(project)
    assert styles["t:gr"].caption is True          # not a yes/no value: the default
    assert styles["t:old"].caption is True         # saved before the option existed


def test_curve_style_dialog_saves_the_name_switch(qgis_app, project):
    from groundwork_geophysics.section.borehole_style import curve_styles
    from groundwork_geophysics.ui.curve_style_dialog import CurveStyleDialog
    dlg = CurveStyleDialog(project, {"t:gr": "gr API"}, lambda: None)
    row = dlg.rows["t:gr"]
    assert row.caption.isChecked() and row.caption.toolTip()
    row.caption.setChecked(False)
    dlg.accept()
    assert curve_styles(project)["t:gr"].caption is False
