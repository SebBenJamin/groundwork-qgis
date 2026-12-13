"""The borehole viewer window: the current profile's boreholes side by side."""
import numpy as np
import pytest

from test_context_render import _close


class _Profile:
    def __init__(self, pid, name):
        self.id, self.name = pid, name


def _bh(s, label, z_top, intervals, entry=0, **kw):
    from groundwork_geophysics.core.context import LogInterval, ProjectedPoint
    from groundwork_geophysics.section.borehole_style import default_symbol
    log = []
    for top, bottom, text, rgb in intervals:
        sym = default_symbol(text)
        if rgb is not None:
            from qgis.PyQt.QtGui import QColor
            sym.setColor(QColor(*rgb))
        log.append(LogInterval(top, bottom, text, sym))
    return ProjectedPoint(s, 1.0, label, "borehole", z_top, log, entry=entry, **kw)


@pytest.fixture
def fake_dock(qgis_app):
    from qgis.PyQt.QtCore import QObject, pyqtSignal

    from groundwork_geophysics.core.context import ContextItems, ProjectedPoint

    class Provider:
        def __init__(self):
            self.on_change = []
            self.items = {
                "p1": ContextItems(points=[
                    _bh(10.0, "RK15", 25.0, [(0, 2, "sand", (200, 20, 20))]),
                    _bh(40.0, "RK16", 24.0, [(0, 3, "clay", (20, 20, 200))], entry=1),
                    _bh(80.0, "RK19", None, [(0, 1, "peat", None)]),
                    ProjectedPoint(50.0, 0.0, "pylon", "point")]),
                "p2": ContextItems(points=[_bh(5.0, "X1", 30.0, [(0, 1, "a", None)])])}
            self.changed = 0
            self.hidden = {}                    # profile -> {(layer id, borehole id)}

        def context(self, pid, include_hidden=False):
            from dataclasses import replace

            from groundwork_geophysics.core.context import borehole_key
            items = self.items.get(pid)
            hidden = self.hidden.get(pid, set())
            if items is None or include_hidden or not hidden:
                return items
            return replace(items, points=[p for p in items.points
                                          if borehole_key(p) not in hidden])

        def hidden_keys(self, pid):
            return set(self.hidden.get(pid, set()))

        def set_boreholes_hidden(self, pid, keys, hidden):
            have = self.hidden.setdefault(pid, set())
            (have.update if hidden else have.difference_update)(set(keys))
            for callback in list(self.on_change):
                callback()

        def topography(self, pid):
            return None

        def is_local(self, pid):
            return False

        def notify_changed(self):
            self.changed += 1

        def set_borehole_views(self, views):
            self.views = views

    class Dock(QObject):
        profile_changed = pyqtSignal(object)
        section_view_changed = pyqtSignal()

        def __init__(self):
            super().__init__()
            self.provider = Provider()
            self.profile = _Profile("p1", "Transect 3")
            self.hidden_calls = []
            self.stretch = None                 # what the section shows: (s0, s1)

        def current_profile(self):
            return self.profile

        def visible_stretch(self):
            return self.stretch

        def _set_hidden(self, keys, hidden, message="", what=""):
            """As the section dock: on the undo stack (recorded here)."""
            self.hidden_calls.append((list(keys), hidden))
            self.provider.set_boreholes_hidden(self.profile.id, list(keys), hidden)

    return Dock()


@pytest.fixture
def viewer(fake_dock, qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_viewer import BoreholeViewer
    v = BoreholeViewer(fake_dock, QgsProject.instance())
    v.resize(900, 600)
    v.show_profile("p1", (1, "RK16"))
    v.show()
    qgis_app.processEvents()
    yield v
    v.close()
    v.deleteLater()


def test_viewer_lists_every_borehole_entry_of_the_profile(viewer):
    assert [p.label for p in viewer.boreholes] == ["RK15", "RK16", "RK19"]   # no pylon
    assert "Transect 3" in viewer.windowTitle()


def test_heightless_borehole_listed_not_drawn_in_elevation(viewer):
    viewer.set_axis("elevation")
    viewer.canvas.render_image()
    drawn = [p.label for p, _r in viewer.canvas.column_rects]
    assert drawn == ["RK15", "RK16"] and "RK19" in viewer.status.text()
    viewer.set_axis("depth")
    viewer.canvas.render_image()
    assert [p.label for p, _r in viewer.canvas.column_rects] == ["RK15", "RK16", "RK19"]


def test_highlighted_borehole_drawn_with_frame(viewer):
    from groundwork_geophysics.section.borehole_draw import HIGHLIGHT_RGB
    img = viewer.canvas.render_image()
    rect = dict((p.label, r) for p, r in viewer.canvas.column_rects)["RK16"]
    y = int(rect.center().y())
    edge = [img.pixel(int(rect.left()) - 1 + dx, y) for dx in range(3)]
    assert any(_close(px, HIGHLIGHT_RGB, tol=40) for px in edge)


def test_mode_switch_changes_column_x_positions(viewer):
    viewer.set_mode("even")
    viewer.canvas.render_image()
    even = [r.center().x() for _p, r in viewer.canvas.column_rects]
    gaps = np.diff(even)
    assert np.allclose(gaps, gaps[0], atol=1.0)                    # equal spacing
    viewer.set_axis("depth")                                       # all three drawn
    viewer.set_mode("true")
    viewer.canvas.render_image()
    true = [r.center().x() for _p, r in viewer.canvas.column_rects]
    # chainages 10, 40, 80: gaps in the ratio 30 : 40
    assert (true[1] - true[0]) / (true[2] - true[1]) == pytest.approx(0.75, rel=0.01)


def test_depth_axis_hangs_all_columns_from_zero(viewer):
    viewer.set_axis("depth")
    viewer.canvas.render_image()
    tops = {round(r.top()) for _p, r in viewer.canvas.column_rects}
    assert len(tops) == 1


def test_elevation_axis_puts_columns_at_their_collar(viewer):
    viewer.set_axis("elevation")
    viewer.canvas.render_image()
    rects = dict((p.label, r) for p, r in viewer.canvas.column_rects)
    assert rects["RK15"].top() < rects["RK16"].top()                  # 25 m above 24 m


def test_no_correlation_lines_between_columns(viewer):
    viewer.set_mode("even")
    img = viewer.canvas.render_image()
    rects = [r for _p, r in viewer.canvas.column_rects]
    a, b = rects[0], rects[1]
    y = int((max(a.top(), b.top()) + min(a.bottom(), b.bottom())) / 2)
    gap = [img.pixel(x, y) for x in range(int(a.right()) + 3, int(b.left()) - 3)]
    assert gap and all(px == 0xFFFFFFFF for px in gap)


def test_follows_section_profile_change(viewer, fake_dock, qgis_app):
    fake_dock.profile = _Profile("p2", "Transect 4")
    fake_dock.profile_changed.emit("p2")
    qgis_app.processEvents()
    assert [p.label for p in viewer.boreholes] == ["X1"]
    assert "Transect 4" in viewer.windowTitle()


def test_refreshes_on_provider_change(viewer, fake_dock):
    fake_dock.provider.items["p1"].points.pop(0)
    for cb in list(fake_dock.provider.on_change):
        cb()
    assert [p.label for p in viewer.boreholes] == ["RK16", "RK19"]


def test_readout_names_borehole_depth_and_interval(viewer):
    viewer.set_axis("elevation")
    viewer.canvas.render_image()
    rect = dict((p.label, r) for p, r in viewer.canvas.column_rects)["RK15"]
    lines = viewer.canvas.readout_text(rect.center().x(), rect.top() + rect.height() * 0.25)
    assert lines[0].startswith("RK15") and any("sand" in ln for ln in lines)


def test_options_round_trip_through_project(viewer, fake_dock):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_viewer import BoreholeViewer
    viewer.set_mode("even")
    viewer.set_axis("depth")
    viewer.show_check["ticks"].setChecked(True)
    viewer.save_options()
    other = BoreholeViewer(fake_dock, QgsProject.instance())
    assert (other.mode, other.axis) == ("even", "depth")
    assert other.show_check["ticks"].isChecked()
    other.deleteLater()


def test_ve_spin_only_in_true_distance(viewer):
    viewer.set_mode("even")
    assert not viewer.ve_spin.isEnabled()
    viewer.set_mode("true")
    assert viewer.ve_spin.isEnabled()


def test_curve_style_dialog_saves_and_calls_back(qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_style import curve_styles
    from groundwork_geophysics.ui.curve_style_dialog import CurveStyleDialog
    calls = []
    dlg = CurveStyleDialog(QgsProject.instance(), {"t:gr": "gr API"}, lambda: calls.append(1))
    row = dlg.rows["t:gr"]
    row.log.setChecked(True)
    row.vmin.setText("1")
    row.vmax.setText("1000")
    row.fill.setCurrentText("left")
    dlg.accept()
    s = curve_styles(QgsProject.instance())["t:gr"]
    assert (s.log, s.vmin, s.vmax, s.fill) == (True, 1.0, 1000.0, "left")
    assert len(s.fill_colour) == 9 and calls == [1]


# -- the viewer is the one place for how boreholes look (the section follows) ------------
def _two_entries(project):
    from groundwork_geophysics.core.context_settings import (BoreholeSetting, ContextSettings,
                                                            CurveField, CurveTableSetting)
    from groundwork_geophysics.ui.context_dialog import write_settings
    write_settings(project, ContextSettings(boreholes=[
        BoreholeSetting("cores", "id", curve_tables=[CurveTableSetting(
            "t", "id", "d", [CurveField("gr", "API")])]),
        BoreholeSetting("state", "name")]))


def _curve_bh(qgis_app, fake_dock):
    from groundwork_geophysics.core.context import Curve
    p = fake_dock.provider.items["p1"].points[0]
    p.curves = [Curve("t:gr", "gr", "API", np.array([0.0, 2.0]), np.array([10.0, 90.0]))]


def test_viewer_layer_text_and_curves_reach_the_section_settings(fake_dock, qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_viewer import BoreholeViewer
    from groundwork_geophysics.ui.context_dialog import read_settings
    prj = QgsProject.instance()
    _two_entries(prj)
    _curve_bh(qgis_app, fake_dock)
    v = BoreholeViewer(fake_dock, prj)
    v.show_profile("p1")
    before = fake_dock.provider.changed
    v.show_check["text"].setChecked(True)
    v.curve_check("t:gr").setChecked(True)
    v.column_spin.setValue(24)
    v.opacity_spin.setValue(0.6)
    cores, state = read_settings(prj).boreholes
    assert cores.layer_text and state.layer_text
    assert cores.section_curves == ["t:gr"] and state.section_curves == []   # only its table
    assert (cores.column_px, state.column_px) == (24, 24)
    assert cores.opacity == pytest.approx(0.6)
    # the section redraws from the new look without gathering everything again (I4)
    assert fake_dock.provider.changed == before
    assert fake_dock.provider.views[0].column_px == 24 and fake_dock.provider.views[0].layer_text
    v.deleteLater()


def test_viewer_starts_from_the_section_settings(fake_dock, qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_viewer import BoreholeViewer
    from groundwork_geophysics.ui.context_dialog import read_settings, write_settings
    prj = QgsProject.instance()
    _two_entries(prj)
    s = read_settings(prj)
    s.boreholes[0].layer_text, s.boreholes[0].section_curves = True, ["t:gr"]
    s.boreholes[0].column_px = 30
    write_settings(prj, s)
    _curve_bh(qgis_app, fake_dock)
    v = BoreholeViewer(fake_dock, prj)
    v.show_profile("p1")
    assert v.show_check["text"].isChecked() and v.curve_check("t:gr").isChecked()
    assert v.column_spin.value() == 30
    v.deleteLater()



def test_section_curves_of_other_profiles_are_kept(fake_dock, qgis_app):
    """I3: a curve ticked for the section stays ticked when the look is changed while a
    profile without that curve is shown."""
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context_settings import CurveField, CurveTableSetting
    from groundwork_geophysics.section.borehole_viewer import BoreholeViewer
    from groundwork_geophysics.ui.context_dialog import read_settings, write_settings
    prj = QgsProject.instance()
    _two_entries(prj)
    s = read_settings(prj)
    s.boreholes[0].curve_tables = [CurveTableSetting("t", "id", "d", [CurveField("gr"),
                                                                     CurveField("res")])]
    s.boreholes[0].section_curves = ["t:res"]
    write_settings(prj, s)
    _curve_bh(qgis_app, fake_dock)                     # this profile only has "gr"
    v = BoreholeViewer(fake_dock, prj)
    v.show_profile("p1")
    v.column_spin.setValue(20)
    assert read_settings(prj).boreholes[0].section_curves == ["t:res"]
    v.curve_check("t:gr").setChecked(True)
    assert sorted(read_settings(prj).boreholes[0].section_curves) == ["t:gr", "t:res"]
    v.deleteLater()



def test_options_saved_when_changed_not_on_close(fake_dock, qgis_app):
    """Minor 1: options are written when they change; closing a detached viewer (project
    being cleared) writes nothing into whatever project is current then."""
    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_viewer import OPTIONS_KEY, SCOPE, BoreholeViewer
    prj = QgsProject.instance()
    prj.removeEntry(SCOPE, OPTIONS_KEY)
    v = BoreholeViewer(fake_dock, prj)
    v.set_mode("even")
    assert '"even"' in prj.readEntry(SCOPE, OPTIONS_KEY, "")[0]
    prj.removeEntry(SCOPE, OPTIONS_KEY)               # the project is cleared ...
    v.detach()
    v.close()                                         # ... then the viewer closes
    assert prj.readEntry(SCOPE, OPTIONS_KEY, "")[0] == ""
    v.deleteLater()


def test_settings_column_never_cut_off(viewer, qgis_app):
    """Usability review 2: the settings column was clipped (Font button a cut-off box)."""
    from qgis.PyQt.QtWidgets import QScrollArea
    scroll = next(w for w in viewer.findChildren(QScrollArea) if w.widget() is not None
                  and w.widget().findChild(type(viewer.font_button)) is not None)
    from qgis.PyQt.QtCore import Qt
    qgis_app.processEvents()
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert scroll.minimumWidth() >= scroll.widget().minimumSizeHint().width()


# -- even spacing reaches every column ----------------------------------------------------------
def _rects(viewer):
    viewer.canvas.render_image()
    return dict((p.label, r) for p, r in viewer.canvas.column_rects)


def test_even_text_room_is_the_measured_text(viewer):
    from groundwork_geophysics.section.borehole_draw import layer_text_width
    viewer.set_axis("depth")
    viewer.set_mode("even")
    viewer.show_check["text"].setChecked(True)
    rects = _rects(viewer)
    rk15 = next(p for p in viewer.boreholes if p.label == "RK15")
    room = rects["RK16"].left() - rects["RK15"].right()
    assert room == pytest.approx(layer_text_width(rk15, viewer.canvas.layer_font()) + 40, abs=1)
    assert room < 90 + 40


def test_even_fit_shows_all_columns_when_they_fit(viewer, qgis_app):
    viewer.set_axis("depth")
    viewer.set_mode("even")
    viewer.show_check["text"].setChecked(True)
    viewer.resize(520, 600)
    qgis_app.processEvents()
    viewer.set_mode("even")                                        # Fit
    width = viewer.canvas.width()
    rects = _rects(viewer)
    assert len(rects) == 3
    from groundwork_geophysics.section.borehole_viewer import COLUMN_PX
    widths = viewer.canvas._widths(viewer.boreholes)          # column + its layer text
    assert all(0 <= r.left() and r.left() + w <= width for r, w in zip(rects.values(), widths))
    assert all(w > COLUMN_PX for w in widths)


def _many(fake_dock, n=12):
    from groundwork_geophysics.core.context import ContextItems
    fake_dock.provider.items["p3"] = ContextItems(points=[
        _bh(10.0 * i, f"B{i}", 20.0, [(0, 2, "a very long layer description of the core", None)])
        for i in range(n)])


def test_even_fit_names_columns_off_to_the_right(viewer, fake_dock, qgis_app):
    _many(fake_dock)
    viewer.resize(520, 600)
    viewer.show_profile("p3")
    viewer.set_axis("depth")
    viewer.set_mode("even")
    viewer.show_check["text"].setChecked(True)
    viewer.set_mode("even")
    viewer.canvas.render_image()
    left, right = viewer.canvas.off_view()
    assert left == 0 and right > 0
    assert f"{right} more boreholes to the right (drag to see them)" in viewer.status.text()
    c = viewer.canvas
    c.transform = c.transform.panned(-c.width(), 0)
    c.render_image()
    assert c.off_view()[0] > 0
    assert f"{c.off_view()[0]} more boreholes to the left" in viewer.status.text()


# -- Auto VE ---------------------------------------------------------------------------------------
def _fresh(fake_dock, qgis_app, pid="p1", options=None):
    """A viewer on a project without saved viewer options (or with ``options``)."""
    import json

    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_viewer import OPTIONS_KEY, SCOPE, BoreholeViewer
    prj = QgsProject.instance()
    prj.removeEntry(SCOPE, OPTIONS_KEY)
    if options is not None:
        prj.writeEntry(SCOPE, OPTIONS_KEY, json.dumps(options))
    v = BoreholeViewer(fake_dock, prj)
    v.resize(900, 600)
    v.show_profile(pid)
    labels = (options or {}).get("labels")
    if labels:                      # the labels are kept in the entries: ticked here as the
        v._syncing = True           # entries would say, without writing any
        for key, on in labels.items():
            v.label_check[key].setChecked(on)
        v._syncing = False
    v.show()
    qgis_app.processEvents()
    return v


def _ctrl_wheel(canvas):
    from qgis.PyQt.QtCore import QPoint, QPointF, Qt
    from qgis.PyQt.QtGui import QWheelEvent
    pos = QPointF(canvas.width() / 2, canvas.height() / 2)
    canvas.wheelEvent(QWheelEvent(pos, pos, QPoint(0, 0), QPoint(0, 120),
                                  Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
                                  Qt.ScrollPhase.NoScrollPhase, False))


def test_ve_auto_by_default_fills_the_height(fake_dock, qgis_app):
    v = _fresh(fake_dock, qgis_app, options={"mode": "true", "axis": "elevation"})
    try:
        assert v.ve_spin.value() == 0.0 and v.is_auto_ve()
        rects = _rects(v)
        text = v.ve_spin.specialValueText()
        assert text.startswith("Auto (") and text.endswith("×)")
        tops, bottoms = [r.top() for r in rects.values()], [r.bottom() for r in rects.values()]
        assert max(bottoms) - min(tops) >= 0.7 * v.canvas.height()
    finally:
        v.close()
        v.deleteLater()


def test_typed_ve_kept(fake_dock, qgis_app):
    from groundwork_geophysics.core.borehole_layout import vertical_exaggeration
    v = _fresh(fake_dock, qgis_app, options={"mode": "true", "axis": "elevation"})
    try:
        v.ve_spin.setValue(5.0)
        assert vertical_exaggeration(v.canvas.transform) == pytest.approx(5.0)
        _ctrl_wheel(v.canvas)
        assert v.ve_spin.value() == pytest.approx(5.0 * 1.2)
    finally:
        v.close()
        v.deleteLater()


def test_auto_stays_auto_on_zoom(fake_dock, qgis_app):
    v = _fresh(fake_dock, qgis_app, options={"mode": "true", "axis": "elevation"})
    try:
        _ctrl_wheel(v.canvas)
        assert v.ve_spin.value() == 0.0
    finally:
        v.close()
        v.deleteLater()


def test_auto_ve_clamped(fake_dock, qgis_app):
    from groundwork_geophysics.core.context import ContextItems
    fake_dock.provider.items["flat"] = ContextItems(points=[
        _bh(100.0 * i, f"F{i}", 20.0, [(0, 0.1, "a", None)]) for i in range(6)])
    v = _fresh(fake_dock, qgis_app, pid="flat", options={"mode": "true", "axis": "elevation"})
    try:
        v.canvas.render_image()
        assert v.ve_spin.specialValueText() == "Auto (50×)"
        v.set_axis("depth")
        v.canvas.render_image()
    finally:
        v.close()
        v.deleteLater()


def test_old_project_ve_kept(fake_dock, qgis_app):
    v = _fresh(fake_dock, qgis_app, options={"ve": 5.0})
    w = None
    try:
        assert v.ve_spin.value() == 5.0
        w = _fresh(fake_dock, qgis_app)
        assert w.ve_spin.value() == 0.0
    finally:
        for x in (v, w):
            if x is not None:
                x.close()
                x.deleteLater()


# -- labels left out are named ---------------------------------------------------------------------
def _close_together(fake_dock):
    from groundwork_geophysics.core.context import ContextItems
    fake_dock.provider.items["close"] = ContextItems(points=[
        _bh(10.0 + 0.3 * i, f"RK1{i}", 20.0, [(0, 2, "sand", None)]) for i in range(3)])


def test_dropped_labels_are_named(fake_dock, qgis_app):
    _close_together(fake_dock)
    v = _fresh(fake_dock, qgis_app, pid="close",
               options={"mode": "true", "axis": "elevation",
                        "labels": {"name": True, "elevation": True, "distance": True}})
    try:
        v.canvas.render_image()
        dropped = v.canvas.dropped_labels
        assert dropped
        assert f"Labels left out: {', '.join(dropped)}" in v.status.text()
    finally:
        v.close()
        v.deleteLater()


def test_notes_once(viewer):
    viewer.set_axis("elevation")
    viewer.canvas.render_image()
    rect = dict((p.label, r) for p, r in viewer.canvas.column_rects)["RK15"]
    viewer.show_readout(viewer.canvas.readout_text(rect.center().x(), rect.center().y()))
    viewer.canvas.render_image()
    viewer.canvas.render_image()
    text = viewer.status.text()
    assert text.count("No height") == 1 and text.startswith("RK15")


def test_wording(viewer):
    from qgis.PyQt.QtWidgets import QLabel, QPushButton
    assert any(b.text() == "Curve Style…" for b in viewer.findChildren(QPushButton))
    font_label = next(lb for lb in viewer.findChildren(QLabel) if lb.text() == "Font")
    assert font_label.buddy() is viewer.font_button


def test_notes_cleared_on_a_profile_without_boreholes(fake_dock, qgis_app):
    """Final review: the last profile's "Labels left out" stayed under an empty profile."""
    from groundwork_geophysics.core.context import ContextItems
    _close_together(fake_dock)
    fake_dock.provider.items["none"] = ContextItems(points=[])
    v = _fresh(fake_dock, qgis_app, pid="close",
               options={"mode": "true", "axis": "elevation",
                        "labels": {"name": True, "elevation": True, "distance": True}})
    try:
        v.canvas.render_image()
        assert "Labels left out" in v.status.text()
        v.show_profile("none")
        v.canvas.repaint()
        qgis_app.processEvents()
        assert v.status.text() == ""
    finally:
        v.close()
        v.deleteLater()


def test_all_hidden_says_so(fake_dock, qgis_app):
    """Final review: with every borehole hidden and Show › Hidden boreholes off, the viewer
    sent the user to add a borehole layer."""
    from groundwork_geophysics.core.context import ContextItems, ProjectedPoint
    from groundwork_geophysics.section.borehole_viewer import ALL_HIDDEN, NO_BOREHOLES
    fake_dock.provider.items["hid"] = ContextItems(points=[
        ProjectedPoint(5.0, 1.0, "H1", "borehole", 20.0, [], entry=0, bid="H1", layer_id="L1",
                       total_depth=2.0)])
    fake_dock.provider.hidden["hid"] = {("L1", "H1")}
    v = _fresh(fake_dock, qgis_app, pid="hid")
    try:
        v.show_check["hidden"].setChecked(False)
        assert v.canvas.empty_hint() == ALL_HIDDEN != NO_BOREHOLES
        v.show_check["hidden"].setChecked(True)
        assert v.canvas.empty_hint() == ""
    finally:
        v.show_check["hidden"].setChecked(True)
        v.close()
        v.deleteLater()


def test_only_boreholes_with_the_curve_get_room_for_its_track(fake_dock, qgis_app):
    """Even spacing leaves room for a curve track only where the borehole has the curve."""
    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_viewer import COLUMN_PX, BoreholeViewer
    prj = QgsProject.instance()
    _two_entries(prj)
    _curve_bh(qgis_app, fake_dock)
    v = BoreholeViewer(fake_dock, prj)
    v.show_profile("p1")
    v.curve_check("t:gr").setChecked(True)
    with_curve = [p for p in v.boreholes if p.curves]
    widths = dict(zip((p.label for p in v.boreholes), v.canvas._widths(v.boreholes)))
    assert with_curve and widths[with_curve[0].label] > COLUMN_PX
    assert all(widths[p.label] == COLUMN_PX for p in v.boreholes if not p.curves)
    v.deleteLater()


def test_a_label_sits_above_the_curve_headers(fake_dock, qgis_app, monkeypatch):
    """With curve tracks shown, a borehole's name goes above their headers (name and scale
    lines), not into them."""
    from qgis.core import QgsProject

    from groundwork_geophysics.section.borehole_draw import track_header_px
    from groundwork_geophysics.section.borehole_viewer import BoreholeViewer
    prj = QgsProject.instance()
    _two_entries(prj)
    _curve_bh(qgis_app, fake_dock)
    v = BoreholeViewer(fake_dock, prj)
    v.show_profile("p1")
    seen = {}
    monkeypatch.setattr(type(v.canvas), "_draw_labels",
                        lambda self, painter, pending: seen.update(
                            {p.label: y for p, _x, y, _z, _h in pending}))
    v.canvas.render_image((800, 600))
    plain = dict(seen)
    v.curve_check("t:gr").setChecked(True)
    v.canvas.render_image((800, 600))
    with_curve = next(p.label for p in v.boreholes if p.curves)
    header = track_header_px(v.canvas.layer_font())
    assert seen[with_curve] == pytest.approx(plain[with_curve] - header, abs=1)
    assert all(seen[p.label] == pytest.approx(plain[p.label], abs=1)
               for p in v.boreholes if not p.curves and p.label in plain)   # drawn ones
    v.deleteLater()


# -- soundings stand with the boreholes --------------------------------------------------------
SOUNDING_KEY = "tab:rho"


def _snd(s, label, z_top=24.0, entry=0, tops=(0.0, 4.0, 12.0), values=(80.0, 15.0, 300.0),
         bottom=30.0, layer_id="S1"):
    from groundwork_geophysics.core.context import Curve, ProjectedPoint
    from groundwork_geophysics.core.soundings import step_curve
    tops, values = np.array(tops, float), np.array(values, float)
    depth, steps = step_curve(tops, values, bottom)
    return ProjectedPoint(s, 0.5, label, "sounding", z_top, entry=entry, total_depth=bottom,
                          curves=[Curve(SOUNDING_KEY, "Resistivity", "Ω·m", depth, steps)],
                          bid=label, layer_id=layer_id, tops=tops, values=values,
                          bottom=bottom, method="tem")


def _with_soundings(fake_dock, pid="mix", n=0, step=10.0):
    """Three boreholes and five soundings (or ``n`` soundings ``step`` m apart)."""
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.context_settings import SoundingSetting
    if n:
        points = [_snd(step * i, f"T{i}") for i in range(n)]
    else:
        points = [_bh(10.0, "RK15", 25.0, [(0, 2, "sand", (200, 20, 20))], bid="RK15",
                      layer_id="L1"),
                  _snd(20.0, "S0"), _snd(30.0, "S1"),
                  _bh(40.0, "RK16", 24.0, [(0, 3, "clay", (20, 20, 200))], bid="RK16",
                      layer_id="L1"),
                  _snd(50.0, "S2"), _snd(60.0, "S3"), _snd(70.0, "S4"),
                  _bh(80.0, "RK19", 23.0, [(0, 1, "peat", None)], bid="RK19", layer_id="L1")]
    setting = SoundingSetting("S1", log_layer_id="tab", value_field="rho", method="tem")
    fake_dock.provider.items[pid] = ContextItems(points=points, sounding_views={0: setting})
    return pid


def test_soundings_stand_with_the_boreholes_in_chainage_order(fake_dock, qgis_app):
    v = _fresh(fake_dock, qgis_app, pid=_with_soundings(fake_dock),
               options={"mode": "true", "axis": "elevation"})
    try:
        assert [p.label for p in v.columns] == ["RK15", "S0", "S1", "RK16", "S2", "S3", "S4",
                                                "RK19"]
        v.canvas.render_image()
        assert [p.label for p, _r in v.canvas.column_rects] == [p.label for p in v.columns]
        v.show_check["soundings"].setChecked(False)              # Show › Soundings off
        assert [p.label for p in v.columns] == ["RK15", "RK16", "RK19"]
        v.canvas.render_image()
        assert [p.label for p, _r in v.canvas.column_rects] == ["RK15", "RK16", "RK19"]
        assert v.options()["show"]["soundings"] is False         # remembered as the others
    finally:
        v.show_check["soundings"].setChecked(True)
        v.close()
        v.deleteLater()


def test_a_sounding_column_takes_its_resistivity_colours(fake_dock, qgis_app):
    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.section.sounding_draw import default_scale
    v = _fresh(fake_dock, qgis_app, pid=_with_soundings(fake_dock),
               options={"mode": "even", "axis": "depth"})
    try:
        img = v.canvas.render_image()
        rect = dict((p.label, r) for p, r in v.canvas.column_rects)["S2"]
        scale = default_scale([80.0, 15.0, 300.0])
        assert isinstance(scale, ColorScale)
        y = int(v.canvas.transform.to_px(0.0, -8.0)[1])          # 8 m: the 15 ohm.m layer
        want = tuple(int(c) for c in scale.rgba([15.0])[0][:3])
        assert _close(img.pixel(int(rect.center().x()), y), want, tol=6)
    finally:
        v.close()
        v.deleteLater()


def test_the_sounding_curve_track_is_logarithmic_without_a_saved_style(fake_dock, qgis_app):
    v = _fresh(fake_dock, qgis_app, pid=_with_soundings(fake_dock))
    try:
        assert v.curve_check(SOUNDING_KEY) is not None
        assert v.curve_check(SOUNDING_KEY).text() == "Resistivity Ω·m"
        assert v.curve_styles()[SOUNDING_KEY].log
        from groundwork_geophysics.core.borehole_curves import CurveStyle
        fake_dock.provider.items["mix"].curve_styles = {SOUNDING_KEY: CurveStyle(log=False)}
        assert not v.curve_styles()[SOUNDING_KEY].log             # the user's own style wins
    finally:
        v.close()
        v.deleteLater()


def test_a_towed_line_shows_the_soundings_in_view_of_the_section(fake_dock, qgis_app):
    pid = _with_soundings(fake_dock, n=500, step=2.0)              # 0 .. 998 m
    fake_dock.stretch = (100.0, 194.0)
    v = _fresh(fake_dock, qgis_app, pid=pid, options={"mode": "true", "axis": "elevation"})
    try:
        assert [p.label for p in v.columns] == [f"T{i}" for i in range(50, 98)]
        v.canvas.render_image()
        assert ("Showing the 48 soundings in view of the section (500 on this profile)."
                in v.status.text())
        fake_dock.stretch = (500.0, 520.0)                         # the section pans
        fake_dock.section_view_changed.emit()
        assert [p.s for p in v.columns] == [500.0 + 2 * i for i in range(11)]
        assert ("Showing the 11 soundings in view of the section (500 on this profile)."
                in v.status.text())
    finally:
        fake_dock.stretch = None
        v.close()
        v.deleteLater()


def test_a_few_soundings_are_all_shown_whatever_the_section_shows(fake_dock, qgis_app):
    pid = _with_soundings(fake_dock, n=60)
    fake_dock.stretch = (0.0, 5.0)
    v = _fresh(fake_dock, qgis_app, pid=pid)
    try:
        assert len(v.columns) == 60 and "Showing the" not in v.status.text()
    finally:
        fake_dock.stretch = None
        v.close()
        v.deleteLater()


def test_a_framed_sounding_outside_the_sections_view_is_shown(fake_dock, qgis_app):
    pid = _with_soundings(fake_dock, n=500, step=2.0)
    fake_dock.stretch = (100.0, 120.0)
    v = _fresh(fake_dock, qgis_app, pid=pid)
    try:
        v.show_profile(pid, (0, "T400"), "sounding")
        assert any(p.label == "T400" for p in v.columns)
        assert all(780.0 <= p.s <= 820.0 for p in v.columns)
    finally:
        fake_dock.stretch = None
        v.close()
        v.deleteLater()


def test_a_borehole_click_and_a_sounding_click_frame_their_own_column(fake_dock, qgis_app):
    """Both entry lists count from 0: borehole entry 0 and sounding entry 0 are not one."""
    from groundwork_geophysics.section.borehole_draw import HIGHLIGHT_RGB
    pid = _with_soundings(fake_dock)
    for p in fake_dock.provider.items[pid].points:
        p.label = "X" if p.label in ("RK16", "S2") else p.label
    v = _fresh(fake_dock, qgis_app, pid=pid, options={"mode": "even", "axis": "depth"})
    try:
        def framed():
            img = v.canvas.render_image()
            out = []
            for p, rect in v.canvas.column_rects:
                y = int(rect.center().y())
                edge = [img.pixel(int(rect.left()) - 1 + dx, y) for dx in range(3)]
                if any(_close(px, HIGHLIGHT_RGB, tol=40) for px in edge):
                    out.append(p.kind)
            return out
        v.show_profile(pid, (0, "X"), "sounding")
        assert framed() == ["sounding"]
        v.show_profile(pid, (0, "X"))                              # a borehole's entry 0
        assert framed() == ["borehole"]
    finally:
        v.close()
        v.deleteLater()


def test_hide_on_a_selected_sounding_reaches_the_section(fake_dock, qgis_app):
    from groundwork_geophysics.section.dock import HIDE_IN_SECTION
    v = _fresh(fake_dock, qgis_app, pid=_with_soundings(fake_dock))
    fake_dock.profile = _Profile("mix", "Line M")
    try:
        rects = _rects(v)
        v.canvas.click_at(rects["S1"].center(), False)
        v.canvas.click_at(rects["RK16"].center(), True)
        menu = v.canvas.column_menu(rects["S1"].center())
        [hide] = [a for a in menu.actions() if a.text() == HIDE_IN_SECTION]
        hide.trigger()
        assert fake_dock.provider.hidden_keys("mix") == {("S1", "S1"), ("L1", "RK16")}
        assert v.show_check["hidden"].text() == "Hidden boreholes and soundings"
    finally:
        fake_dock.profile = _Profile("p1", "Transect 3")
        v.close()
        v.deleteLater()


def test_ticking_the_sounding_curve_draws_it_on_the_section(fake_dock, qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.ui.context_dialog import read_settings, write_settings
    prj = QgsProject.instance()
    write_settings(prj, ContextSettings(soundings=[SoundingSetting(
        "S1", log_layer_id="tab", value_field="rho", method="tem")]))
    sent = []
    fake_dock.provider.set_sounding_views = lambda views, redraw=True: sent.append(views)
    v = _fresh(fake_dock, qgis_app, pid=_with_soundings(fake_dock))
    try:
        v.curve_check(SOUNDING_KEY).setChecked(True)
        assert read_settings(prj).soundings[0].curve
        assert sent and sent[-1][0].curve
    finally:
        write_settings(prj, ContextSettings())
        del fake_dock.provider.set_sounding_views
        v.close()
        v.deleteLater()


# -- review round 1 ----------------------------------------------------------------------------
def test_after_opening_on_a_framed_sounding_the_viewer_follows_the_section(fake_dock,
                                                                          qgis_app):
    pid = _with_soundings(fake_dock, n=500, step=2.0)
    fake_dock.stretch = (100.0, 120.0)
    v = _fresh(fake_dock, qgis_app, pid=pid)
    try:
        v.show_profile(pid, (0, "T400"), "sounding")             # a click: opens on it
        assert all(780.0 <= p.s <= 820.0 for p in v.columns)
        fake_dock.stretch = (300.0, 330.0)                         # then the section pans
        fake_dock.section_view_changed.emit()
        assert [p.s for p in v.columns] == [300.0 + 2 * i for i in range(16)]
        v.refresh()                                                # a data change: still
        assert [p.s for p in v.columns][0] == 300.0
    finally:
        fake_dock.stretch = None
        v.close()
        v.deleteLater()


def test_a_towed_line_without_a_section_view_shows_the_limit_with_a_note(fake_dock,
                                                                         qgis_app):
    from groundwork_geophysics.section.borehole_viewer import SOUNDING_LIMIT
    pid = _with_soundings(fake_dock, n=500, step=2.0)
    v = _fresh(fake_dock, qgis_app, pid=pid)
    try:
        assert len(v.columns) == SOUNDING_LIMIT and v.columns[0].s == 0.0
        v.canvas.render_image()
        assert "Showing 60 of the 500 soundings on this profile." in v.status.text()
        v.show_profile(pid, (0, "T300"), "sounding")
        assert any(p.label == "T300" for p in v.columns) and len(v.columns) == 60
    finally:
        v.close()
        v.deleteLater()


def test_many_labels_left_out_are_counted(fake_dock, qgis_app):
    pid = _with_soundings(fake_dock, n=500, step=2.0)
    fake_dock.stretch = (0.0, 118.0)                               # 60 columns, little room
    v = _fresh(fake_dock, qgis_app, pid=pid, options={"mode": "true", "axis": "elevation",
                                                       "labels": {"name": True,
                                                                  "elevation": True}})
    try:
        v.resize(700, 500)
        v.canvas.render_image((600, 400))
        dropped = v.canvas.dropped_labels
        assert len(dropped) > 10
        assert f"{len(dropped)} labels left out for want of room (hover a column)" \
            in v.status.text()
        assert "Labels left out:" not in v.status.text()
    finally:
        fake_dock.stretch = None
        v.close()
        v.deleteLater()


def test_the_status_line_never_resizes_the_canvas(viewer):
    from qgis.PyQt.QtWidgets import QSizePolicy
    assert viewer.status.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored
    height = viewer.status.height()
    viewer.show_readout(["a very long readout " * 30])
    assert viewer.status.height() == height and "a very long" in viewer.status.toolTip()


def _soundings_only(prj, **kw):
    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.ui.context_dialog import write_settings
    write_settings(prj, ContextSettings(soundings=[SoundingSetting(
        "S1", log_layer_id="tab", value_field="rho", method="tem", **kw)]))


def test_column_opacity_and_layer_text_reach_the_soundings_entries(fake_dock, qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.ui.context_dialog import read_settings, write_settings
    from groundwork_geophysics.core.context_settings import ContextSettings
    prj = QgsProject.instance()
    _soundings_only(prj)
    sent = []
    fake_dock.provider.set_sounding_views = lambda views, redraw=True: sent.append(views)
    pid = _with_soundings(fake_dock, n=5)
    v = _fresh(fake_dock, qgis_app, pid=pid)
    try:
        v.show_check["text"].setChecked(True)
        v.column_spin.setValue(22)
        v.opacity_spin.setValue(0.7)
        s = read_settings(prj).soundings[0]
        assert (s.layer_text, s.column_px, s.opacity) == (True, 22, pytest.approx(0.7))
        assert sent[-1][0].layer_text and sent[-1][0].column_px == 22   # the section's look
        v.refresh()                                                # kept across a refresh
        assert v.show_check["text"].isChecked() and v.column_spin.value() == 22
    finally:
        write_settings(prj, ContextSettings())
        del fake_dock.provider.set_sounding_views
        v.close()
        v.deleteLater()


def test_a_ticked_layer_text_shows_on_the_sections_sounding_columns(qgis_app):
    """The patched look reaches the cached context the section draws from."""
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.context_settings import SoundingSetting
    from groundwork_geophysics.section.context_cache import GatheredContext
    from groundwork_geophysics.section.context_render_points import section_options
    cache = GatheredContext()
    cache.source = lambda profile: ContextItems(points=[_snd(5.0, "S0")],
                                                sounding_views={0: SoundingSetting("S1")})
    profile = _Profile("p", "P")
    items = cache.items(profile)
    cache.set_sounding_views({0: SoundingSetting("S1", layer_text=True, column_px=22)})
    opts = section_options(None, cache.items(profile), items.points[0])
    assert opts.layer_text and opts.width_px == 22


# -- final fix wave B --------------------------------------------------------------------------
def test_a_borehole_and_a_sounding_close_together_are_both_named_in_two_rows(fake_dock,
                                                                            qgis_app):
    # closer together than their names are wide (the Erfurt EN-RK 42 / VES 3 case): both
    # named, one row above the other, each centred on its own column
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.context_settings import SoundingSetting
    points = [_bh(10.0, "EN-RK 42", 25.0, [(0, 2, "sand", None)], bid="B", layer_id="L1"),
              _snd(10.6, "VES 3")]
    fake_dock.provider.items["near"] = ContextItems(
        points=points, sounding_views={0: SoundingSetting("S1", method="ves")})
    v = _fresh(fake_dock, qgis_app, pid="near", options={"mode": "true", "axis": "elevation"})
    try:
        v.canvas.render_image((800, 500))
        rects = dict((p.label, r) for p, r in v.canvas.column_rects)
        spans = dict((p.label, s) for p, s in v.canvas.label_spans)
        assert set(spans) == {"EN-RK 42", "VES 3"} and v.canvas.dropped_labels == []
        a, b = spans["EN-RK 42"], spans["VES 3"]
        assert a[1] > b[0]                                    # they would overlap in a row
        for name, (x0, x1) in spans.items():
            assert (x0 + x1) / 2 == pytest.approx(rects[name].center().x(), abs=1.0)
    finally:
        v.close()
        v.deleteLater()


def test_a_label_starts_right_of_the_axis_title_and_is_kept_otherwise():
    from groundwork_geophysics.section.borehole_viewer import clear_of_title
    assert clear_of_title((10.0, 60.0), 70.0) == (70.0, 120.0)
    assert clear_of_title((80.0, 120.0), 70.0) == (80.0, 120.0)


def test_boreholes_alone_are_labelled_as_before_soundings_came(fake_dock, qgis_app,
                                                               monkeypatch):
    """Three boreholes closer than their names, as placed at 768845d (recorded there):
    with names only all three named, in rows; with names and elevations one row, the first
    left out and named."""
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.section import borehole_viewer as bv
    fake_dock.provider.items["trio"] = ContextItems(points=[
        _bh(10.0 + 0.5 * i, f"RK 10{i}", 20.0, [(0, 2, "sand", None)]) for i in range(3)])
    seen = []
    real = bv.choose_viewer_labels
    monkeypatch.setattr(bv, "choose_viewer_labels", lambda spans, h=None, rows=1: seen.append(
        ([tuple(round(v, 1) for v in s) for s in spans], rows, real(spans, h, rows)))
        or seen[-1][2])
    recorded = {
        ("true", False): ([(307.0, 337.0), (332.0, 359.0), (354.0, 384.0)], 3, [0, 1, 0], []),
        ("even", False): ([(258.5, 288.5), (328.0, 355.0), (394.5, 424.5)], 3, [0, 0, 0], []),
        ("true", True): ([(306.0, 338.0), (329.5, 361.5), (353.0, 385.0)], 1, [0, None, 0],
                         ["RK 101"]),
        ("even", True): ([(257.5, 289.5), (325.5, 357.5), (393.5, 425.5)], 1, [0, 0, 0], [])}
    for (mode, elevation), (spans, rows, placed, dropped) in recorded.items():
        v = _fresh(fake_dock, qgis_app, pid="trio", options={
            "mode": mode, "axis": "elevation",
            "labels": {"name": True, "elevation": elevation, "distance": False}})
        try:
            seen.clear()
            v.canvas.render_image((800, 500))
            assert seen[-1] == (spans, rows, placed), (mode, elevation)
            assert v.canvas.dropped_labels == dropped
        finally:
            v.close()
            v.deleteLater()


def test_columns_overlapping_at_true_distance_name_the_way_out(fake_dock, qgis_app):
    from groundwork_geophysics.section.borehole_viewer import OVERLAP_NOTE
    pid = _with_soundings(fake_dock)
    v = _fresh(fake_dock, qgis_app, pid=pid, options={"mode": "true", "axis": "elevation"})
    try:
        v.resize(500, 400)
        v.canvas.render_image((300, 300))
        assert OVERLAP_NOTE not in v.status.text()
        v.curve_check(SOUNDING_KEY).setChecked(True)              # curve tracks on
        v.canvas.render_image((300, 300))
        assert OVERLAP_NOTE in v.status.text() and v.mode == "true"   # not switched
        v.set_mode("even")
        v.canvas.render_image((300, 300))
        assert OVERLAP_NOTE not in v.status.text()
    finally:
        v.close()
        v.deleteLater()


def test_the_viewer_first_opens_at_two_thirds_of_the_screen(fake_dock, qgis_app):
    from qgis.core import QgsProject, QgsSettings
    from qgis.PyQt.QtWidgets import QApplication

    from groundwork_geophysics.section.borehole_viewer import GEOMETRY_KEY, BoreholeViewer
    from groundwork_geophysics.ui.dialog_size import window_size
    from qgis.PyQt.QtCore import QRect, QSize
    saved = QgsSettings().value(GEOMETRY_KEY)
    QgsSettings().remove(GEOMETRY_KEY)
    try:
        v = BoreholeViewer(fake_dock, QgsProject.instance())
        screen = QApplication.primaryScreen().availableGeometry()
        assert v.size() == window_size(screen)
        v.deleteLater()
    finally:
        if saved is not None:
            QgsSettings().setValue(GEOMETRY_KEY, saved)
    assert window_size(QRect(0, 0, 1366, 728)) == QSize(910, 560)
    assert window_size(QRect(0, 0, 1920, 1040)) == QSize(1280, 693)
    assert window_size(QRect(0, 0, 800, 500)) == QSize(800, 500)


def test_title_and_style_button_name_what_the_profile_shows(fake_dock, qgis_app):
    pid = _with_soundings(fake_dock, n=3)
    v = _fresh(fake_dock, qgis_app, pid=pid)
    try:
        assert v.windowTitle().startswith("Soundings – ")
        assert v.style_btn.text() == "Soundings Style…"
        v.show_profile(_with_soundings(fake_dock, pid="both"))
        assert v.windowTitle().startswith("Boreholes and soundings – ")
        assert v.style_btn.text() == "Borehole Style…"
        v.show_profile("p1")
        assert v.windowTitle().startswith("Boreholes – ")
    finally:
        v.close()
        v.deleteLater()


def test_soundings_on_a_profile_without_heights_are_drawn_in_depth(fake_dock, qgis_app):
    pid = _with_soundings(fake_dock, n=3)
    fake_dock.provider.is_local = lambda _pid: True
    v = _fresh(fake_dock, qgis_app, pid=pid, options={"mode": "true", "axis": "elevation"})
    try:
        assert v.axis == "depth" and v.axis_combo.currentData() == "depth"
        assert v.canvas._axis_title() == "Depth (m)"
        assert all("m" not in line for p in v.columns
                   for line in v.canvas._label_lines(p, 0.0)[1:])        # no "0.0 m"
        assert v.options()["axis"] == "elevation"                      # the choice is kept
        v.axis_combo.setCurrentIndex(v.axis_combo.findData("elevation"))  # asked for
        assert v.axis == "elevation"
        v.refresh()
        assert v.axis == "elevation"
    finally:
        del fake_dock.provider.is_local
        v.close()
        v.deleteLater()


def test_a_framed_sounding_stays_in_view_over_a_refresh(fake_dock, qgis_app):
    pid = _with_soundings(fake_dock, n=500, step=2.0)
    fake_dock.stretch = (100.0, 120.0)
    v = _fresh(fake_dock, qgis_app, pid=pid)
    try:
        v.show_profile(pid, (0, "T400"), "sounding")
        v.refresh()                                     # e.g. a restyle: the section is still
        assert any(p.label == "T400" for p in v.columns)
        fake_dock.stretch = (300.0, 330.0)              # the section's view really changes
        fake_dock.section_view_changed.emit()
        assert not any(p.label == "T400" for p in v.columns)
    finally:
        fake_dock.stretch = None
        v.close()
        v.deleteLater()


def test_the_style_button_on_soundings_alone_speaks_of_soundings(fake_dock, qgis_app):
    pid = _with_soundings(fake_dock, n=3)
    v = _fresh(fake_dock, qgis_app, pid=pid)
    try:
        v._style_entries = lambda: []
        v._style_menu()
        assert v.status.text().startswith("No soundings entry has a layer table")
    finally:
        v.close()
        v.deleteLater()


def test_with_name_elevation_and_distance_ticked_both_rows_still_fit(fake_dock, qgis_app,
                                                                     monkeypatch):
    """The room above the columns is measured as the labels are drawn: with all three label
    parts ticked a borehole and a sounding close together are still both named."""
    from qgis.PyQt.QtGui import QFont

    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.context_settings import SoundingSetting
    from groundwork_geophysics.section import borehole_viewer as bv
    rows_seen = []
    real = bv.choose_viewer_labels
    monkeypatch.setattr(bv, "choose_viewer_labels", lambda spans, h=None, rows=1: (
        rows_seen.append(rows), real(spans, h, rows))[1])
    points = [_bh(10.0, "EN-RK 42", 25.0, [(0, 2, "sand", None)], bid="B", layer_id="L1"),
              _snd(10.6, "VES 3")]
    fake_dock.provider.items["near3"] = ContextItems(
        points=points, sounding_views={0: SoundingSetting("S1", method="ves")})
    for size in (8.0, 9.0, 10.0, 11.0, 13.0):
        v = _fresh(fake_dock, qgis_app, pid="near3", options={
            "mode": "true", "axis": "elevation",
            "labels": {"name": True, "elevation": True, "distance": True}})
        try:
            fmt = v.font_button.textFormat()
            font = QFont("Segoe UI")
            font.setPointSizeF(size)
            fmt.setFont(font)
            fmt.setSize(size)
            v.font_button.setTextFormat(fmt)
            v.canvas.render_image((800, 500))
            spans = dict((p.label, s) for p, s in v.canvas.label_spans)
            assert set(spans) == {"EN-RK 42", "VES 3"}, size
            assert v.canvas.dropped_labels == [], size
            assert rows_seen[-1] == 2, size                 # the room holds two rows, exactly
        finally:
            v.close()
            v.deleteLater()


def test_a_repeat_pair_in_the_viewer_is_split_by_a_divider(fake_dock, qgis_app):
    """Two soundings with the same model 2 cm apart: two half columns, the pixel column
    where they meet in the outline colour (as on the section)."""
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.context_settings import SoundingSetting
    points = [_snd(20.0, "A"), _snd(20.02, "B")]
    setting = SoundingSetting("S1", log_layer_id="tab", value_field="rho", method="tem")
    fake_dock.provider.items["pair"] = ContextItems(points=points, sounding_views={0: setting})
    v = _fresh(fake_dock, qgis_app, pid="pair", options={"mode": "true", "axis": "depth"})
    try:
        img = v.canvas.render_image()
        rects = dict((p.label, r) for p, r in v.canvas.column_rects)
        boundary = int(round(rects["A"].right()))
        assert boundary == int(round(rects["B"].left()))
        assert rects["A"].width() >= 4 and rects["B"].width() >= 4
        for depth in (2.0, 8.0, 20.0):
            y = int(v.canvas.transform.to_px(0.0, -depth)[1])
            assert _close(img.pixel(boundary, y), (0, 0, 0), tol=60), depth
            assert not _close(img.pixel(boundary - 3, y), (0, 0, 0), tol=60), depth
    finally:
        v.close()
        v.deleteLater()


# -- polish 2 ---------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["even"])
def test_ticking_a_curve_refits_unless_the_view_was_moved_by_hand(fake_dock, qgis_app, mode):
    """The curve track widens every column: the view is fitted again as Fit does, unless the
    user zoomed or panned since the last fit (then their view stays). Even spacing only: at
    true distance the fit does not depend on the columns' widths."""
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.ui.context_dialog import write_settings
    prj = QgsProject.instance()
    write_settings(prj, ContextSettings(soundings=[SoundingSetting(
        "S1", log_layer_id="tab", value_field="rho", method="tem")]))
    fake_dock.provider.set_sounding_views = lambda views, redraw=True: None
    v = _fresh(fake_dock, qgis_app, pid=_with_soundings(fake_dock),
               options={"mode": mode, "axis": "elevation"})
    try:
        v.resize(1300, 600)                        # room for every column with its curve
        qgis_app.processEvents()
        v.canvas.fit_view()
        v.canvas.render_image()
        v.curve_check(SOUNDING_KEY).setChecked(True)
        ticked = v.canvas.transform
        v.canvas.fit_view()
        assert v.canvas.transform == ticked                       # as Fit would show it
        v.canvas.render_image()
        assert not any("to the right" in n for n in v.notes())    # nothing spills off
        _ctrl_wheel(v.canvas)                                     # the user zooms
        zoomed = v.canvas.transform
        v.curve_check(SOUNDING_KEY).setChecked(False)
        assert v.canvas.transform == zoomed                       # their view stays
    finally:
        write_settings(prj, ContextSettings())
        del fake_dock.provider.set_sounding_views
        v.close()
        v.deleteLater()



def _drag(canvas, dx):
    from qgis.PyQt.QtCore import QEvent, QPointF, Qt
    from qgis.PyQt.QtGui import QMouseEvent
    start = QPointF(canvas.width() / 2, canvas.height() / 2)
    end = QPointF(start.x() + dx, start.y())
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    canvas.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, start, start, left, left,
                                       none))
    canvas.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, end, end, left, left, none))
    canvas.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, end, end, left,
                                         Qt.MouseButton.NoButton, none))


def test_after_a_drag_pan_ticking_a_curve_keeps_the_view(fake_dock, qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context_settings import ContextSettings, SoundingSetting
    from groundwork_geophysics.ui.context_dialog import write_settings
    prj = QgsProject.instance()
    write_settings(prj, ContextSettings(soundings=[SoundingSetting(
        "S1", log_layer_id="tab", value_field="rho", method="tem")]))
    fake_dock.provider.set_sounding_views = lambda views, redraw=True: None
    v = _fresh(fake_dock, qgis_app, pid=_with_soundings(fake_dock),
               options={"mode": "even", "axis": "elevation"})
    try:
        v.resize(1300, 600)
        qgis_app.processEvents()
        v.canvas.fit_view()
        _drag(v.canvas, 80)                                       # the user pans
        panned = v.canvas.transform
        v.curve_check(SOUNDING_KEY).setChecked(True)
        assert v.canvas.transform == panned
        v._redraw()                                               # Fit
        v.curve_check(SOUNDING_KEY).setChecked(False)
        fitted = v.canvas.transform
        v.canvas.fit_view()
        assert v.canvas.transform == fitted                       # after Fit: refits again
    finally:
        write_settings(prj, ContextSettings())
        del fake_dock.provider.set_sounding_views
        v.close()
        v.deleteLater()


def test_a_borehole_only_viewer_refits_on_a_look_change_unless_panned(fake_dock, qgis_app):
    """Boreholes only, even spacing: layer text widens the columns (the viewer's own column
    width does not change with the section's Column setting), so the view is fitted again;
    after a pan by hand it stays."""
    v = _fresh(fake_dock, qgis_app, options={"mode": "even", "axis": "elevation"})
    try:
        v.resize(1300, 600)
        qgis_app.processEvents()
        v.canvas.fit_view()
        v.show_check["text"].setChecked(True)
        texted = v.canvas.transform
        v.canvas.fit_view()
        assert v.canvas.transform == texted
        v.column_spin.setValue(v.column_spin.value() + 4)         # refits: the same view
        assert v.canvas.transform == texted
        _drag(v.canvas, -60)
        panned = v.canvas.transform
        v.show_check["text"].setChecked(False)
        v.column_spin.setValue(v.column_spin.value() - 4)
        assert v.canvas.transform == panned
    finally:
        v.show_check["text"].setChecked(False)
        v.close()
        v.deleteLater()


# -- labels and curve track follow onto the section -------------------------------------------
def test_viewer_labels_and_curve_track_reach_the_entries_and_the_section(fake_dock, qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context_settings import SoundingSetting
    from groundwork_geophysics.section.borehole_viewer import TRACK_FACTOR, BoreholeViewer
    from groundwork_geophysics.ui.context_dialog import read_settings, write_settings
    prj = QgsProject.instance()
    _two_entries(prj)
    s = read_settings(prj)
    s.soundings = [SoundingSetting("S1", log_layer_id="tab", value_field="rho")]
    write_settings(prj, s)
    _curve_bh(qgis_app, fake_dock)
    v = BoreholeViewer(fake_dock, prj)
    v.show_profile("p1")
    assert v.label_parts() == ("name",)                      # as the entries say
    before = fake_dock.provider.changed
    v.label_check["name"].setChecked(False)
    v.label_check["distance"].setChecked(True)
    v.track_spin.setValue(80)
    back = read_settings(prj)
    assert [b.labels for b in back.boreholes] == [["distance"], ["distance"]]
    assert back.soundings[0].labels == ["distance"]
    assert {e.track_px for e in back.boreholes + back.soundings} == {80}
    assert v.track_px() == 80 * TRACK_FACTOR
    assert fake_dock.provider.views[0].labels == ("distance",)
    assert fake_dock.provider.views[0].track_px == 80
    assert fake_dock.provider.changed == before              # redrawn, not gathered again
    v.deleteLater()
    again = BoreholeViewer(fake_dock, prj)                   # reopened: from the entries
    assert again.label_parts() == ("distance",) and again.track_spin.value() == 80
    again.deleteLater()
    _two_entries(prj)                                        # as the other tests leave it


def test_the_axis_font_follows_the_application_font(qgis_app):
    """It was 10 px whatever QGIS's font size; now 10 px at QGIS's default (12 px) and
    larger with a larger font."""
    from qgis.PyQt.QtGui import QFontInfo, QImage, QPainter
    from qgis.PyQt.QtWidgets import QApplication

    from groundwork_geophysics.section.borehole_viewer import AXIS_FONT_RATIO, _axis_font
    image = QImage(10, 10, QImage.Format.Format_ARGB32)
    before = QApplication.font()
    painter = QPainter(image)
    try:
        app_px = QFontInfo(before).pixelSize()
        assert _axis_font(painter).pixelSize() == round(app_px * AXIS_FONT_RATIO)
        big = before.__class__(before)
        big.setPixelSize(18)
        QApplication.setFont(big)
        assert _axis_font(painter).pixelSize() == 15
        default = before.__class__(before)
        default.setPixelSize(12)
        QApplication.setFont(default)
        assert _axis_font(painter).pixelSize() == 10              # the look at the default
    finally:
        painter.end()
        QApplication.setFont(before)
