"""What one interpretation edit sets going (counted, not timed): it writes the edited piece
and its own map and 3D shapes in one go, draws the section again and nothing else at once,
and lets the map's layers follow once, a moment later. Editing used to rebuild the shapes of
every piece of the project (reading the radargram of every channel drawn on), redraw the
whole panel twice (the second time set off by its own layer reload), refill the 3D layers
and open the project file some forty times per edit."""
import time

import pytest

from tests.section.test_interp_edit import ctl  # noqa: F401  (fixture)


def _wait(qgis_app, ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        qgis_app.processEvents()
        time.sleep(0.01)


@pytest.fixture
def opens(monkeypatch):
    """Counts the times the project file is opened."""
    from osgeo import ogr
    calls = []
    real = ogr.Open
    monkeypatch.setattr(ogr, "Open", lambda *a, **k: calls.append(a[0]) or real(*a, **k))
    return calls


def _moved(p, dz=-1.0):
    from groundwork_geophysics.section.interp_edit import move_vertex
    s, z = p.vertices[1]
    return move_vertex(p, 1, s, z + dz)


def _line_rows(store, piece_id):
    from osgeo import ogr
    ds = ogr.Open(str(store.path))
    try:
        lyr = ds.GetLayerByName("interp_lines_3d")
        lyr.SetAttributeFilter(f"piece_id = '{piece_id}'")
        return [f.GetGeometryRef().ExportToIsoWkt() for f in lyr]
    finally:
        ds = None


def test_an_edit_writes_only_its_own_shapes(ctl, monkeypatch):
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    c, store, p = ctl
    c.changed()                                 # the layers as after earlier edits
    whole = []
    monkeypatch.setattr(ProjectStore, "rebuild_derived",
                        lambda *a, **k: whole.append(1))
    monkeypatch.setattr(type(c.dock.provider), "rebuild_interpretation",
                        lambda *a, **k: whole.append(2))
    before = _line_rows(store, p.id)
    c.replace_piece(p, _moved(p))
    assert whole == []                          # no piece but the edited one is written
    after = _line_rows(store, p.id)
    assert len(after) == 1 and after != before  # its own shape follows at once, in the file


def test_an_edit_draws_only_the_section_again(ctl, qgis_app):
    from groundwork_geophysics.section.style_watch import StyleWatch
    from groundwork_geophysics.ui.interp_layers import interp_layers
    from qgis.core import QgsProject
    c, store, p = ctl
    c.changed()                                 # the map layers exist, as in a project
    _wait(qgis_app, 50)
    told, drawn, restyled = [], [], []
    prov = c.dock.provider
    prov.on_change.append(lambda: told.append(1))       # ties, boreholes, 3D models, â€¦
    prov.on_interp_change.append(lambda: drawn.append(1))
    project = QgsProject.instance()
    watch = StyleWatch(project, lambda: list(interp_layers(store, project).values()),
                       lambda: restyled.append(1))
    try:
        c.replace_piece(p, _moved(p))
        _wait(qgis_app, 600)                    # past the style watch's and reload's delays
    finally:
        watch.unload()
    assert drawn == [1]
    assert told == []                           # nothing else is told
    assert restyled == []                       # the layers' own reload is no restyle


def test_the_map_layers_follow_once_after_a_burst(ctl, qgis_app, monkeypatch):
    from groundwork_geophysics.section import interp_controller
    from groundwork_geophysics.ui import interp_layers
    c, store, p = ctl
    c.changed()
    reloads = []
    real = interp_layers.reload_interp_layers
    monkeypatch.setattr(interp_layers, "reload_interp_layers",
                        lambda *a, **k: reloads.append(1) or real(*a, **k))
    piece = p
    for _ in range(3):                          # three quick edits
        piece = c.replace_piece(piece, _moved(piece, -0.5))
    assert reloads == []                        # not while the user edits
    _wait(qgis_app, interp_controller.LAYERS_RELOAD_MS + 300)
    assert reloads == [1]                       # once, for all three
    layer = interp_layers.interp_layers(store, interp_layers.QgsProject.instance())[
        "interp_lines_3d"]
    [f] = [f for f in layer.getFeatures() if f["piece_id"] == p.id]
    zs = [v.z() for v in f.geometry().vertices()]
    assert min(zs) == pytest.approx(piece.vertices[1][1], abs=0.01)   # the last edit


def test_an_edit_opens_the_project_file_a_few_times(ctl, opens):
    c, store, p = ctl
    c.changed()
    opens.clear()
    c.replace_piece(p, _moved(p))
    assert 0 < len(opens) <= 8                  # was 30
    opens.clear()
    c.undo.stack.undo()
    assert 0 < len(opens) <= 6


def test_returning_to_a_profile_opens_the_file_a_few_times(ctl, opens, qgis_app):
    c, store, p = ctl
    dock = c.dock
    pid = dock.current_profile_id()
    _wait(qgis_app, 200)
    opens.clear()
    dock.open_profile(pid)
    assert 0 < len(opens) <= 30                 # was 51


def test_the_open_profile_is_matched_without_reading_every_profile(ctl, monkeypatch):
    import numpy as np
    c, store, p = ctl
    prov = c.dock.provider
    profile = store.profile(c.dock.current_profile_id())
    read = []
    real = type(store).profiles
    monkeypatch.setattr(type(store), "profiles", lambda self: read.append(1) or real(self))
    assert prov.match_curve(np.asarray(profile.xy))[0].id == profile.id
    assert read == []
    prov.active_profile_id = None               # nothing open: all are compared, as before
    assert prov.match_curve(np.asarray(profile.xy))[0].id == profile.id
    assert read == [1]


def test_a_failing_shape_never_costs_the_edit(ctl, monkeypatch):
    """The shapes are written with the edit; when they cannot be, the edit is saved alone
    and the shapes follow as before."""
    c, store, p = ctl
    c.changed()

    def broken(*_a, **_k):
        raise RuntimeError("no place")
    monkeypatch.setattr(type(c.dock.provider), "derived_inputs", broken)
    c.replace_piece(p, _moved(p, -2.0))
    [stored] = store.pieces(p.version_id)
    assert stored.vertices[1][1] == pytest.approx(p.vertices[1][1] - 2.0)
    assert c.undo.stack.canUndo()
