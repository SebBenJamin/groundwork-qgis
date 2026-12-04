"""Plate layout items: a tunable colour bar and a borehole legend."""
import pytest


def test_colour_bar_ticks_auto_step_list():
    from groundwork_geophysics.plates.items import colour_bar_ticks
    assert colour_bar_ticks(1.0, 1000.0, True, "auto") == [1.0, 10.0, 100.0, 1000.0]
    assert colour_bar_ticks(0.0, 100.0, False, "step:25") == [0.0, 25.0, 50.0, 75.0, 100.0]
    assert colour_bar_ticks(1.0, 1000.0, True, "list:5, 50,500, 5000") == [5.0, 50.0, 500.0]
    assert colour_bar_ticks(0.0, 10.0, False, "auto") == [0.0, 2.0, 4.0, 6.0, 8.0, 10.0]
    assert colour_bar_ticks(5.0, 5.0, False, "auto") == [5.0]
    # under three decades: 1-2-5 steps, so a narrow log range still gets labels
    assert colour_bar_ticks(10.5, 141.6, True, "auto") == [20.0, 50.0, 100.0]


def test_colour_bar_renders_log_scale_tick_labels(qgis_app):
    from groundwork_geophysics.plates.items import default_settings, tick_labels
    assert tick_labels([1.0, 10.0, 100.0, 1000.0], default_settings()) == [
        "1", "10", "100", "1000"]                     # never "1.000" (German locale)


def _layout():
    from qgis.core import QgsPrintLayout, QgsProject
    layout = QgsPrintLayout(QgsProject.instance())
    layout.initializeDefaults()
    return layout


def test_colour_bar_settings_survive_write_read(qgis_app):
    from qgis.core import QgsReadWriteContext
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtXml import QDomDocument

    from groundwork_geophysics.plates.items import ColourBarItem, register_items
    register_items()
    layout = _layout()
    bar = ColourBarItem(layout)
    bar.setId("wb_colourbar_1_1")
    bar.frame_id, bar.dataset_id = "f1", "d1"
    bar.ticks, bar.title, bar.unit = "list:1,10,100", "Resistivity", "Ω·m"
    bar.settings.setOrientation(Qt.Orientation.Horizontal)
    layout.addLayoutItem(bar)
    doc = QDomDocument()
    elem = layout.writeXml(doc, QgsReadWriteContext())
    doc.appendChild(elem)
    other = _layout()
    other.readXml(doc.documentElement(), doc, QgsReadWriteContext())
    got = other.itemById("wb_colourbar_1_1")
    assert isinstance(got, ColourBarItem)
    assert (got.frame_id, got.dataset_id, got.ticks, got.title, got.unit) == (
        "f1", "d1", "list:1,10,100", "Resistivity", "Ω·m")
    assert got.settings.orientation() == Qt.Orientation.Horizontal


def test_borehole_legend_lists_only_classes_present(qgis_app):
    from qgis.core import QgsCategorizedSymbolRenderer, QgsFields, QgsField, QgsFeature
    from qgis.core import QgsFillSymbol, QgsRendererCategory
    from qgis.PyQt.QtCore import QMetaType

    from groundwork_geophysics.core.context import LogInterval
    from groundwork_geophysics.plates.items import legend_rows
    fields = QgsFields()
    fields.append(QgsField("lithology", QMetaType.Type.QString))
    renderer = QgsCategorizedSymbolRenderer("lithology", [
        QgsRendererCategory(v, QgsFillSymbol.createSimple({}), v)
        for v in ("sand", "clay", "peat")])

    def iv(text):
        f = QgsFeature(fields)
        f["lithology"] = text
        return LogInterval(0.0, 1.0, text, None, f)

    rows = legend_rows([iv("clay"), iv("sand"), iv("sand")], renderer, fields)
    assert [label for label, _sym in rows] == ["sand", "clay"]          # style order
    rows = legend_rows([iv("loam")], None, fields)                      # unstyled: neutral
    assert [label for label, _sym in rows] == ["loam"]


def test_items_registered_once(qgis_app):
    from qgis.core import QgsApplication

    from groundwork_geophysics.plates.items import (BOREHOLE_LEGEND_TYPE, COLOUR_BAR_TYPE,
                                                   register_items)
    register_items()
    register_items()
    reg = QgsApplication.layoutItemRegistry()
    assert reg.itemMetadata(COLOUR_BAR_TYPE) is not None
    assert reg.itemMetadata(BOREHOLE_LEGEND_TYPE) is not None


def test_borehole_legend_lists_curves_shown(qgis_app):
    """Spec: the borehole legend also lists the curves shown (name, unit, line style)."""
    import numpy as np

    from groundwork_geophysics.core.borehole_curves import CurveStyle
    from groundwork_geophysics.core.context import BoreholeView, Curve, ProjectedPoint
    from groundwork_geophysics.plates.items import curve_rows

    def curve(key, name, unit):
        return Curve(key, name, unit, np.array([0.0, 1.0]), np.array([1.0, 2.0]))

    a = ProjectedPoint(1.0, 0.0, "B1", "borehole", entry=0,
                       curves=[curve("k:gr", "GR", "API"), curve("k:res", "Res", "")])
    b = ProjectedPoint(2.0, 0.0, "B2", "borehole", entry=0, curves=[curve("k:gr", "GR", "API")])
    styles = {"k:gr": CurveStyle(colour="#ff0000", dash="dot")}
    rows = curve_rows([a, b], {0: BoreholeView(curve_keys=("k:gr",))}, styles)
    assert [label for label, _ in rows] == ["GR (API)"]          # only shown, once
    assert rows[0][1].dash == "dot"
    assert curve_rows([a], {}, styles) == []                      # entry not drawn


# -- soundings on plates -------------------------------------------------------------------------
def _sounding_point(entry=0, values=(80.0, 15.0, 300.0)):
    import numpy as np

    from groundwork_geophysics.core.context import ProjectedPoint
    return ProjectedPoint(25.0, 0.5, "T1", "sounding", 101.0, entry=entry, total_depth=30.0,
                          bid="T1", layer_id="pts", tops=np.array([0.0, 4.0, 12.0]),
                          values=np.array(values), bottom=30.0, method="tem")


def _sounding_setting(**kw):
    from groundwork_geophysics.core.context_settings import SoundingSetting
    return SoundingSetting("pts", log_layer_id="tab", value_field="rho", method="tem", **kw)


def test_sounding_rows_name_method_and_unit(qgis_app):
    from qgis.PyQt.QtGui import QColor

    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.plates.items import sounding_rows
    from groundwork_geophysics.section.sounding_draw import RendererColours
    views = {0: _sounding_setting()}
    rows = sounding_rows([_sounding_point()], views, {})
    assert [label for label, _ in rows] == ["TEM soundings · Resistivity (Ω·m), 15–300"]
    assert isinstance(rows[0][1], ColorScale)                     # the default ramp
    classes = RendererColours(ranges=((0.0, 50.0, (10, 20, 200, 255)),
                                      (50.0, 5000.0, (200, 30, 10, 255))))
    rows = sounding_rows([_sounding_point()], views, {0: classes})
    assert [label for label, _ in rows] == ["TEM soundings · Resistivity (Ω·m)", "below 50",
                                            "50–5000"]
    assert rows[0][1] is None and rows[1][1] == QColor(10, 20, 200)
    one = RendererColours(colour=(1, 150, 2, 255))
    assert sounding_rows([_sounding_point()], views, {0: one})[0][1] == QColor(1, 150, 2)
    assert sounding_rows([], views, {}) == []


def test_a_shown_resistivity_model_lends_its_scale_bar(qgis_app):
    from groundwork_geophysics.core.model import Dataset
    from groundwork_geophysics.core.plates import FrameLook, ModelLook
    from groundwork_geophysics.plates.items import lends_scale
    model = Dataset("m", "p", "", "ert_model", "", 0, "", "r2_res_dat", {}, {})
    speed = Dataset("v", "p", "", "srt_model", "", 0, "", "x", {}, {}, quantity="p_velocity")
    look = FrameLook([ModelLook("m")])
    assert lends_scale(_sounding_setting(), look, [model, speed])
    assert not lends_scale(_sounding_setting(colour="style"), look, [model])
    assert not lends_scale(_sounding_setting(), FrameLook([ModelLook("v")]), [model, speed])
    assert not lends_scale(_sounding_setting(), FrameLook([ModelLook("m", visible=False)]),
                           [model])


@pytest.fixture
def plate_env(qgis_app, store_with_model):
    """As ``test_build.env``, the profile with one TEM sounding."""
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.plates.items import register_items, set_context_provider
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.project_actions import use_store
    st, p, _ = store_with_model
    prj = QgsProject.instance()
    prj.clear()
    use_store(st, prj)
    prov = SectionDataProvider(st)
    prov.context_source = lambda profile: ContextItems(
        points=[_sounding_point()], sounding_views={0: _sounding_setting()})
    register_items()
    set_context_provider(prov)
    yield st, p, prov, prj
    from groundwork_geophysics.plates.sources import detach_frame_items, unregister_frame_sources
    detach_frame_items(prj)
    unregister_frame_sources()
    set_context_provider(None)
    prj.removeAllMapLayers()
    prj.clear()


def test_a_plate_with_soundings_renders_and_its_legend_names_their_resistivity(plate_env):
    from qgis.core import QgsLayoutExporter

    from groundwork_geophysics.core.plates import FrameLook, FrameSpec, ModelLook, PlateSpec
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = plate_env
    plate = PlateSpec("pl9", "9", "Soundings", "A4_landscape",
                      [FrameSpec("f1", p.id, FrameLook())])          # columns, no model
    layout = create_or_update_plate(prj, st, prov, plate)
    legend = layout.itemById("wb_legend_boreholes")
    assert any("Resistivity (Ω·m)" in label and label.startswith("TEM soundings")
               for label, _ in legend.rows())
    image = QgsLayoutExporter(layout).renderPageToImage(0)
    assert not image.isNull()
    # with the profile's resistivity model shown, its colour bar explains the columns
    plate = PlateSpec("pl9", "9", "Soundings", "A4_landscape",
                      [FrameSpec("f1", p.id, FrameLook([ModelLook(st.datasets(p.id)[0].id)]))])
    layout = create_or_update_plate(prj, st, prov, plate)
    assert not any("Resistivity" in label for label, _ in
                   layout.itemById("wb_legend_boreholes").rows())


def test_the_legend_heading_names_soundings(plate_env):
    from groundwork_geophysics.core.plates import FrameLook, FrameSpec, PlateSpec
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = plate_env
    plate = PlateSpec("pl8", "8", "Soundings", "A4_landscape",
                      [FrameSpec("f1", p.id, FrameLook())])
    layout = create_or_update_plate(prj, st, prov, plate)
    title = layout.itemById("wb_legend_boreholes_title")
    assert title.text() == "Soundings"
    title.setText("Profile columns")                               # the user's own words
    create_or_update_plate(prj, st, prov, plate)
    assert title.text() == "Profile columns"


# -- final fix wave B ---------------------------------------------------------------------------
def test_open_ended_classes_read_below_and_above(qgis_app):
    from groundwork_geophysics.plates.items import class_label
    from groundwork_geophysics.ui.soundings_import import OPEN_TOP
    assert class_label(0.0, 18.0) == "below 18"
    assert class_label(32.0, OPEN_TOP) == "above 32"
    assert class_label(18.0, 32.0) == "18–32"


def test_columns_coloured_as_a_model_are_still_named_in_the_legend(plate_env):
    from groundwork_geophysics.core.plates import FrameLook, FrameSpec, ModelLook, PlateSpec
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = plate_env
    plate = PlateSpec("pl7", "7", "TEM over ERT", "A4_landscape",
                      [FrameSpec("f1", p.id, FrameLook([ModelLook(st.datasets(p.id)[0].id)]))])
    layout = create_or_update_plate(prj, st, prov, plate)
    legend = layout.itemById("wb_legend_boreholes")
    assert legend.rows() == [("TEM soundings · coloured as the model (Ω·m)", None)]
    assert layout.itemById("wb_legend_boreholes_title").text() == "Soundings"
    assert legend.isVisible()


def test_another_entrys_fill_lends_its_scale_as_on_the_section(qgis_app):
    from groundwork_geophysics.core.dataset_types import FILL_KIND
    from groundwork_geophysics.core.model import Dataset
    from groundwork_geophysics.core.plates import FrameLook, ModelLook
    from groundwork_geophysics.plates.items import lends_scale
    other = Dataset("f", "p", "", FILL_KIND, "", 0, "", "fill", {"layer_id": "else"}, {},
                    quantity="resistivity")
    assert lends_scale(_sounding_setting(), FrameLook([ModelLook("f")]), [other])


def test_a_plate_without_columns_prints_no_empty_column_legend(plate_env):
    from groundwork_geophysics.core.plates import FrameLook, FrameSpec, PlateSpec
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = plate_env
    plate = PlateSpec("pl6", "6", "No columns", "A4_landscape",
                      [FrameSpec("f1", p.id, FrameLook(boreholes=False))])
    layout = create_or_update_plate(prj, st, prov, plate)
    assert not layout.itemById("wb_legend_boreholes").isVisible()
    assert not layout.itemById("wb_legend_boreholes_title").isVisible()
    plate.frames[0].look.boreholes = True
    layout = create_or_update_plate(prj, st, prov, plate)
    assert layout.itemById("wb_legend_boreholes").isVisible()


def test_the_method_names_the_soundings_shown(plate_env):
    from groundwork_geophysics.core.plates import FrameLook, FrameSpec, ModelLook, PlateSpec
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = plate_env
    plate = PlateSpec("pl5", "5", "TEM", "A4_landscape", [FrameSpec("f1", p.id, FrameLook())])
    layout = create_or_update_plate(prj, st, prov, plate)
    assert layout.itemById("wb_stamp_method").text() == "TEM"         # columns, no model
    fill = prov.add_fill(p.id, "pts")
    plate = PlateSpec("pl5", "5", "TEM", "A4_landscape",
                      [FrameSpec("f1", p.id, FrameLook([ModelLook(fill.id)], boreholes=False))])
    layout = create_or_update_plate(prj, st, prov, plate)
    assert layout.itemById("wb_stamp_method").text() == "TEM"


def test_a_ticked_sounding_curve_does_not_make_the_plate_one_of_boreholes(plate_env):
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.plates import FrameLook, FrameSpec, PlateSpec
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = plate_env
    prov.context_source = lambda profile: ContextItems(
        points=[_sounding_point()], sounding_views={0: _sounding_setting(curve=True)})
    plate = PlateSpec("pl4", "4", "Curve", "A4_landscape", [FrameSpec("f1", p.id, FrameLook())])
    layout = create_or_update_plate(prj, st, prov, plate)
    assert layout.itemById("wb_legend_boreholes_title").text() == "Soundings"


def test_a_column_legend_the_user_hid_stays_hidden(plate_env):
    from groundwork_geophysics.core.plates import FrameLook, FrameSpec, PlateSpec
    from groundwork_geophysics.core.soundings import OPEN_TOP
    from groundwork_geophysics.plates.build import create_or_update_plate
    assert OPEN_TOP == 1e9
    st, p, prov, prj = plate_env
    plate = PlateSpec("pl3", "3", "Hidden", "A4_landscape", [FrameSpec("f1", p.id, FrameLook())])
    layout = create_or_update_plate(prj, st, prov, plate)
    legend = layout.itemById("wb_legend_boreholes")
    legend.setVisibility(False)                                  # the user's choice
    layout = create_or_update_plate(prj, st, prov, plate)
    assert not layout.itemById("wb_legend_boreholes").isVisible()


def test_an_entry_with_its_own_scale_prints_that_scale_and_borrows_none(qgis_app):
    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.core.model import Dataset
    from groundwork_geophysics.core.plates import FrameLook, ModelLook
    from groundwork_geophysics.plates.items import lends_scale, sounding_rows
    from groundwork_geophysics.section.sounding_draw import RendererColours
    scale = {"cmap": "viridis", "vmin": 5.0, "vmax": 500.0, "log": True, "ramp": "",
             "lut": None}
    setting = _sounding_setting(colour="own", scale=scale)
    model = Dataset("m", "p", "", "ert_model", "", 0, "", "r2_res_dat", {}, {})
    assert not lends_scale(setting, FrameLook([ModelLook("m")]), [model])
    classes = RendererColours(ranges=((0.0, 50.0, (10, 20, 200, 255)),))
    rows = sounding_rows([_sounding_point()], {0: setting}, {0: classes})
    assert [label for label, _ in rows] == ["TEM soundings · Resistivity (Ω·m), 5–500"]
    assert isinstance(rows[0][1], ColorScale) and rows[0][1].cmap == "viridis"
