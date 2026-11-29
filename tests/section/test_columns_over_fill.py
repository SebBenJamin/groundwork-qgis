"""Sounding columns are the data; a fill is interpolated between them: the columns are always
drawn above every model layer, the fill included (round 2, item 13)."""
import numpy as np
import pytest

from groundwork_geophysics.core.context import ContextItems, ProjectedPoint

CRS = "EPSG:25832"


def _sounding(s, label):
    return ProjectedPoint(s, 1.0, label, "sounding", 100.0, entry=0, bid=label, layer_id="pts",
                          z_source="field", tops=np.array([0.0, 5.0]),
                          values=np.array([10.0, 1000.0]), bottom=12.0, total_depth=12.0,
                          method="tem")


@pytest.fixture
def filled(qgis_app, tmp_path):
    from groundwork_geophysics.core.context_settings import SoundingSetting
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.sounding_draw import RendererColours
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "f.gpkg", CRS)
    p = profile_from_polyline("F", CRS, np.array([[0.0, 0.0], [100.0, 0.0]]))
    st.save_profile(p)
    prov = SectionDataProvider(st)
    setting = SoundingSetting("pts", method="tem", log_layer_id="tbl", colour="style",
                              column_px=24)
    prov.context_source = lambda profile: ContextItems(
        points=[_sounding(20.0, "A"), _sounding(60.0, "B")], sounding_views={0: setting},
        sounding_styles={0: RendererColours(colour=(0, 0, 255, 255))})    # columns blue
    prov.add_fill(p.id, "pts")
    return st, p, prov


def _render(results):
    from qgis.core import QgsProfileRenderContext, QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter, QTransform
    img = QImage(400, 200, QImage.Format.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    painter = QPainter(img)
    try:
        ctx = QgsProfileRenderContext(QgsRenderContext.fromQPainter(painter))
        ctx.setWorldTransform(QTransform(4.0, 0.0, 0.0, -10.0, 0.0, 1050.0))  # z 105 at top
        results.renderResults(ctx)
    finally:
        painter.end()
    return img


def _request(xy):
    from qgis.core import (QgsCoordinateReferenceSystem, QgsLineString, QgsPoint,
                           QgsProfileRequest)
    req = QgsProfileRequest(QgsLineString([QgsPoint(float(x), float(y)) for x, y in xy]))
    req.setCrs(QgsCoordinateReferenceSystem(CRS))
    return req


@pytest.mark.parametrize("on_top", [False, True])
def test_a_column_is_painted_over_its_fill(filled, on_top):
    from qgis.PyQt.QtGui import QColor

    from groundwork_geophysics.section.profile_source import WorkbenchProfileSource
    st, p, prov = filled
    fill = next(la for la in prov.layers(p.id) if la.dataset.kind == "sounding_fill")
    if on_top:                                           # whatever the order in the list
        prov.set_layer_order(p.id, [fill.dataset.id])
    gen = WorkbenchProfileSource(prov).createProfileGenerator(_request(p.xy))
    assert gen.generateProfile()
    img = _render(gen.takeResults())
    column = QColor(img.pixel(80, 80))                   # s = 20, z = 97: inside the fill
    between = QColor(img.pixel(160, 80))                 # s = 40: the fill alone
    assert between.blue() < 200 or between.red() > 100   # the fill's own colours
    assert (column.red(), column.green(), column.blue()) == (0, 0, 255), column.name()
