"""Issue #23: interpretation switched off in QGIS's Layers panel (its layer, a group above it
or one legend entry) is left out of the section completely, at once and without a rebuild;
it is not hit, picked or snapped to; a piece drawn while switched off is saved and said to be
hidden; the line under the section counts the hidden pieces. Nothing stored changes."""
import time

import pytest

from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id

LINES = "Interpretation lines (3D)"
POLYGONS = "Interpretation polygons (3D)"


def _wait(app, ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def _until(app, cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


@pytest.fixture
def vis(qgis_app, store_with_model, make_dock):
    """A panel on P1 with polygon A and line B of the current version, the interpretation
    layers in the project and a style watch wired as the plugin wires it."""
    from qgis.core import QgsProject
    from qgis.PyQt.QtCore import QCoreApplication, QEvent

    from groundwork_geophysics.plugin import _drawn_interp_layers
    from groundwork_geophysics.section.style_watch import StyleWatch
    from groundwork_geophysics.ui.interp_layers import interp_layers
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    store = store_with_model[0]
    project = QgsProject.instance()
    dock = make_dock(store)
    prov = dock.provider
    prov.interp_layers = lambda: interp_layers(store, project)
    pid = store.profiles()[0].id
    dock.open_profile(pid)
    store.ensure_interpretation()
    v = store.current_version()
    fa = InterpFeature(new_id(), v.id, type="clay", name="A")
    fb = InterpFeature(new_id(), v.id, type="sand", name="B")
    store.save_feature(fa)
    store.save_feature(fb)
    poly = InterpPiece(new_id(), v.id, fa.id, pid, "polygon",
                       [(10.0, 99.0), (25.0, 99.0), (25.0, 94.0), (10.0, 94.0), (10.0, 99.0)])
    line = InterpPiece(new_id(), v.id, fb.id, pid, "line",
                       [(28.0, 98.0), (35.0, 95.0), (45.0, 97.0)])
    store.save_piece(poly)
    store.save_piece(line)
    dock.interp.changed()                       # adds and fills the layers, redraws
    watch = StyleWatch(project, lambda: list(interp_layers(store, project).values()),
                       prov.notify_redraw, on_shown=prov.notify_interp_shown,
                       shown_layers=lambda: _drawn_interp_layers(store, project))
    _drawn(qgis_app, dock)
    yield dock, store, poly, line, fa, fb
    watch.unload()
    project.removeAllMapLayers()
    project.layerTreeRoot().removeAllChildren()


def _drawn(app, dock):
    """Wait until the panel drew results newer than those it has now."""
    source = dock._source
    old = source.last_results
    _wait(app, 30)
    assert _until(app, lambda: source.last_results is not None
                  and source.last_results is not old and not dock.is_busy())


def _painted(dock, monkeypatch) -> list:
    """The ids of the pieces the section paints (each painted piece, compared and pale
    ones too, goes through ``_draw_pieces``)."""
    from groundwork_geophysics.section import interp_render
    seen = []
    real = interp_render._draw_pieces
    monkeypatch.setattr(interp_render, "_draw_pieces",
                        lambda painter, rc, wt, pieces, *a: seen.extend(p.id for p in pieces)
                        or real(painter, rc, wt, pieces, *a))
    dock.canvas.grab()
    monkeypatch.setattr(interp_render, "_draw_pieces", real)
    return seen


def _node(name):
    from qgis.core import QgsProject
    root = QgsProject.instance().layerTreeRoot()
    return next(n for n in root.findLayers() if n.layer().name() == name)


def _legend(layer_name, label, checked: bool) -> None:
    """Tick or untick the legend entry ``label`` as QGIS's Layers panel does."""
    from qgis.core import QgsLayerTreeModel, QgsProject
    from qgis.PyQt.QtCore import Qt
    model = QgsLayerTreeModel(QgsProject.instance().layerTreeRoot())
    model.setFlag(QgsLayerTreeModel.Flag.AllowLegendChangeState)
    nodes = model.layerLegendNodes(_node(layer_name))
    [node] = [n for n in nodes if n.data(Qt.ItemDataRole.DisplayRole) == label]
    state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
    assert node.setData(state, Qt.ItemDataRole.CheckStateRole)


def test_an_unticked_layer_leaves_its_pieces_out(vis, qgis_app, monkeypatch):
    dock, store, poly, line, _fa, _fb = vis
    assert set(_painted(dock, monkeypatch)) == {poly.id, line.id}
    assert not dock.hidden_note.isVisible()
    _node(LINES).setItemVisibilityChecked(False)
    _drawn(qgis_app, dock)
    assert dock._source.last_results.snapshot.interp_hidden.keys() == {line.id}
    assert _painted(dock, monkeypatch) == [poly.id]
    assert dock.hidden_note.isVisible()
    assert dock.hidden_note.text() == "1 interpretation piece hidden by layer visibility"
    # named as the Layers panel names it, without the "(3D)" of the layers with heights
    assert "The layer 'Interpretation lines' is switched off in the Layers panel." in \
        dock.hidden_note.toolTip()
    assert "(3D)" not in dock.hidden_note.toolTip()
    assert [p.id for p in store.pieces(line.version_id)].count(line.id) == 1   # kept


def test_an_unticked_group_leaves_all_out(vis, qgis_app, monkeypatch):
    from qgis.core import QgsProject
    dock, _store, poly, line, _fa, _fb = vis
    group = QgsProject.instance().layerTreeRoot().findGroup("Interpretation") or next(
        g for g in QgsProject.instance().layerTreeRoot().findGroups(True)
        if g.name() == "Interpretation")
    group.setItemVisibilityChecked(False)
    _drawn(qgis_app, dock)
    assert _painted(dock, monkeypatch) == []
    assert dock.hidden_note.text() == "2 interpretation pieces hidden by layer visibility"
    reasons = set(dock.provider.hidden_pieces(dock.current_profile_id()).values())
    assert reasons == {"the group 'Interpretation' is switched off in the Layers panel"}


def test_an_unticked_symbol_leaves_only_its_pieces_out_without_an_outline(
        vis, qgis_app, monkeypatch):
    dock, _store, poly, line, _fa, _fb = vis
    _legend(POLYGONS, "A · clay", False)
    _drawn(qgis_app, dock)
    painted = _painted(dock, monkeypatch)
    assert painted == [line.id]                 # no thin black fallback outline for A
    assert dock.provider.hidden_pieces(dock.current_profile_id()) == {
        poly.id: "the symbol 'A · clay' of the layer 'Interpretation polygons' is "
                 "switched off in the Layers panel"}


def test_ticking_again_brings_them_back_without_a_rebuild(vis, qgis_app, monkeypatch):
    from osgeo import ogr

    from groundwork_geophysics.store.gpkg_store import ProjectStore
    from groundwork_geophysics.ui import interp_layers
    dock, store, poly, line, _fa, _fb = vis
    prov = dock.provider
    whole, told, reloads, opens = [], [], [], []
    monkeypatch.setattr(ProjectStore, "rebuild_derived", lambda *a, **k: whole.append(1))
    monkeypatch.setattr(type(prov), "rebuild_interpretation",
                        lambda *a, **k: whole.append(2))
    real_reload, real_open = interp_layers.reload_interp_layers, ogr.Open
    monkeypatch.setattr(interp_layers, "reload_interp_layers",
                        lambda *a, **k: reloads.append(1) or real_reload(*a, **k))
    monkeypatch.setattr(ogr, "Open", lambda *a, **k: opens.append(a[0]) or real_open(*a, **k))
    prov.on_change.append(lambda: told.append(1))       # the whole panel, ties, 3D models
    changed_3d = []
    prov.on_interp_change.append(lambda: changed_3d.append(1))     # 3D pictures listen here
    for on in (False, True):
        _legend(POLYGONS, "A · clay", on)
        _drawn(qgis_app, dock)
        _node(LINES).setItemVisibilityChecked(on)
        _drawn(qgis_app, dock)
    assert set(_painted(dock, monkeypatch)) == {poly.id, line.id}
    assert not dock.hidden_note.isVisible()
    assert whole == [] and reloads == [] and told == [] and changed_3d == []
    assert len(opens) <= 4 * 4                  # four light redraws, a few reads each (12)


def test_hidden_pieces_are_not_hit_picked_or_snapped_to(vis, qgis_app):
    from groundwork_geophysics.section.dock_context import click_details
    dock, _store, poly, line, _fa, _fb = vis
    c = dock.interp
    assert any("Interpretation B" in t for t in click_details(dock, 35.0, 95.0))
    assert (35.0, 95.0) in [tuple(v) for v in c.snap_targets().vertices]
    c.start("edit")
    c.tool.select(line)
    _node(LINES).setItemVisibilityChecked(False)
    _drawn(qgis_app, dock)
    assert c.tool.selected is None              # no handles or outline of a hidden piece
    assert [p.id for p in c.shown_pieces()] == [poly.id]
    assert not any("Interpretation B" in t for t in click_details(dock, 35.0, 95.0))
    assert (35.0, 95.0) not in [tuple(v) for v in c.snap_targets().vertices]
    c.stop()


def test_a_piece_drawn_while_its_layer_is_off_is_saved_and_said(vis, qgis_app, monkeypatch):
    dock, store, _poly, _line, _fa, _fb = vis
    c = dock.interp
    _node(LINES).setItemVisibilityChecked(False)
    _drawn(qgis_app, dock)
    c.form_factory = lambda f, s, names: InterpFeature(f.id, f.version_id, type="gravel",
                                                       name="C", author=f.author)
    before = len(store.pieces(store.current_version().id))
    c._finished("line", [(5.0, 99.0), (15.0, 97.0)])
    assert len(store.pieces(store.current_version().id)) == before + 1
    assert dock.readout.text() == ("Saved, but hidden: the layer 'Interpretation lines' "
                                   "is switched off in the Layers panel.")
    assert not _node(LINES).itemVisibilityChecked()     # nothing switched on by itself
    _drawn(qgis_app, dock)
    assert dock.hidden_note.text() == "2 interpretation pieces hidden by layer visibility"


def test_a_piece_of_an_unticked_symbol_is_said_with_the_symbol(vis, qgis_app):
    from qgis.core import (QgsCategorizedSymbolRenderer, QgsLineSymbol, QgsRendererCategory)
    dock, store, _poly, _line, _fa, _fb = vis
    c = dock.interp
    layer = _node(LINES).layer()
    renderer = QgsCategorizedSymbolRenderer("type", [
        QgsRendererCategory("sand", QgsLineSymbol.createSimple({}), "Sand"),
        QgsRendererCategory("gravel", QgsLineSymbol.createSimple({}), "Gravel")])
    layer.setRenderer(renderer)
    _legend(LINES, "Gravel", False)
    c.form_factory = lambda f, s, names: InterpFeature(f.id, f.version_id, type="gravel",
                                                       name="C", author=f.author)
    c._finished("line", [(5.0, 99.0), (15.0, 97.0)])
    assert dock.readout.text() == ("Saved, but hidden: the symbol 'Gravel' of the layer "
                                   "'Interpretation lines' is switched off in the Layers "
                                   "panel.")


def test_a_shown_piece_says_nothing(vis, qgis_app):
    dock, store, _poly, _line, _fa, _fb = vis
    c = dock.interp
    c.form_factory = lambda f, s, names: InterpFeature(f.id, f.version_id, type="gravel",
                                                       name="C", author=f.author)
    c._finished("line", [(5.0, 99.0), (15.0, 97.0)])
    assert not dock.readout.text().startswith("Saved, but hidden")


def test_the_selected_piece_has_a_handle_on_every_vertex(vis, qgis_app):
    from groundwork_geophysics.section.interp_tools import digitizing_look
    dock, _store, poly, _line, _fa, _fb = vis
    c = dock.interp
    c.start("edit")
    c.tool.select(poly, 1)
    handles = c.tool.handles
    colour, _size = digitizing_look()
    # four corners boxed, the selected one filled in QGIS's digitizing colour
    assert handles.item.path().elementCount() == 5 * (len(poly.vertices) - 1)
    assert handles.current.isVisible()
    assert handles.current.brush().color() == colour
    assert handles.item.pen().color() == colour
    c.tool.select(None)
    assert handles.item.path().isEmpty() and not handles.current.isVisible()
    c.stop()
