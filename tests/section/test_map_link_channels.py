"""Section and map linked for the channels of an array radar: the map's cursor marker and a
line along the shown channel's way follow the channel, and a click on the map near a swath
opens its profile with the nearest channel shown."""
import numpy as np
import pytest

from groundwork_geophysics.core.model import profile_from_stations
from tests.section.test_channel_row import _drawn, _store, array  # noqa: F401
from tests.section.test_interp_channel import _with_coordinates

Z = 499.5


@pytest.fixture
def linked(qgis_app, array, make_dock_and_link):  # noqa: F811
    """(dock, link, profile): the array's store with a second profile without channels 2 m
    north of it; the map shows both at about 3 mm a pixel, no profile open."""
    from qgis.core import QgsProject, QgsRectangle
    store, p = array
    other, stations = profile_from_stations(
        "P2", "EPSG:25832", np.array([[0, 2.0, 500.0], [0.8, 2.0, 500.0]]))
    store.save_profile(other)
    store.save_station_set(stations)
    dock, link = make_dock_and_link(store)
    dock._warm_channels = lambda: None
    link.map_canvas.setExtent(QgsRectangle(-1.4, -0.4, 2.2, 2.4))
    link.map_canvas.refresh()
    qgis_app.processEvents()
    assert link.map_canvas.mapUnitsPerPixel() < 0.005     # 10 pixels: less than 5 cm
    yield dock, link, p
    QgsProject.instance().removeAllMapLayers()


def _open(qgis_app, dock, p):
    dock.open_profile(p.id)
    assert _drawn(qgis_app, dock, None)
    qgis_app.processEvents()


def _click(link, x, y):
    from qgis.gui import QgsMapMouseEvent
    from qgis.core import QgsPointXY
    from qgis.PyQt.QtCore import QEvent, QPoint, Qt
    px = link.map_canvas.getCoordinateTransform().transform(QgsPointXY(x, y))
    link.tool.canvasReleaseEvent(QgsMapMouseEvent(
        link.map_canvas, QEvent.Type.MouseButtonRelease, QPoint(round(px.x()), round(px.y())),
        Qt.MouseButton.LeftButton))


def _track(link):
    """The vertices of the line along the shown channel, or None while there is none."""
    if not link.track.isVisible():
        return None
    return [(round(q.x(), 2), round(q.y(), 2)) for q in link.track.asGeometry().asPolyline()]


def _marker(link):
    c = link.marker.center()
    return (round(c.x(), 2), round(c.y(), 2)) if link.marker.isVisible() else None


# -- 1: the cursor on the map --------------------------------------------------------------
def test_the_map_marker_lies_on_the_channel_shown(qgis_app, linked):
    dock, link, p = linked
    _open(qgis_app, dock, p)
    dock.cursor_moved.emit(0.4, Z)
    assert _marker(link) == (0.4, 0.0)                  # c3 ran on the line
    assert dock.step_channel(1)                         # c2: 12 cm to the right
    dock.cursor_moved.emit(0.4, Z)
    assert _marker(link) == (0.4, -0.12)
    dock.cursor_left.emit()
    assert _marker(link) is None
    dock.cursor_moved.emit(0.4, Z)
    dock.hide()                                         # the panel is closed
    qgis_app.processEvents()
    assert _marker(link) is None


def test_the_marker_of_a_profile_without_channels_stays_on_its_line(qgis_app, linked):
    dock, link, p = linked
    other = next(q for q in dock.provider.store.profiles() if q.id != p.id)
    dock.open_profile(other.id)
    qgis_app.processEvents()
    dock.cursor_moved.emit(0.4, Z)
    assert _marker(link) == (0.4, 2.0) and _track(link) is None
    # channels shown as separate layers: no channel is "the" shown one, the line counts
    _open(qgis_app, dock, p)
    dock.provider.set_channels_separate(p.id, True)
    qgis_app.processEvents()
    dock.cursor_moved.emit(0.4, Z)
    assert _marker(link) == (0.4, 0.0) and _track(link) is None


def _xy_read(dock, s):
    """The X and Y the readout gives with the cursor at ``s``, as text."""
    dock.show_cursor(s)
    return next(part for part in dock.readout.text().split(" · ") if part.startswith("X "))


def test_the_readout_gives_the_place_of_the_marker(qgis_app, linked, tmp_path):
    """X and Y under the section are the shown channel's, to the centimetre, where the map's
    marker lies; on the line, as before, without channels or with them as separate layers."""
    dock, link, p = linked
    _open(qgis_app, dock, p)
    assert _xy_read(dock, 0.4) == "X 0.40 Y 0.00"       # c3 ran on the line
    assert dock.step_channel(1)                         # c2: 12 cm to the right
    assert _xy_read(dock, 0.4) == "X 0.40 Y -0.12"
    dock.cursor_moved.emit(0.4, Z)
    assert _marker(link) == (0.4, -0.12)
    _with_coordinates(dock.provider.store, tmp_path)    # c4: 0.30 m left, bending at 0.4 m
    dock.provider.notify_changed()
    dock.provider.set_shown_channel(p.id, "c4")
    qgis_app.processEvents()
    assert _xy_read(dock, 0.6) == "X 0.60 Y 0.35"
    dock.cursor_moved.emit(0.6, Z)
    assert _marker(link) == (0.6, 0.35)
    width = dock.minimumSizeHint().width()
    dock.provider.set_channels_separate(p.id, True)     # the line counts
    qgis_app.processEvents()
    assert _xy_read(dock, 0.4) == "X 0.4 Y 0.0"
    assert dock.minimumSizeHint().width() == width      # the text never sizes the panel
    other = next(q for q in dock.provider.store.profiles() if q.id != p.id)
    dock.open_profile(other.id)
    qgis_app.processEvents()
    assert _xy_read(dock, 0.4) == "X 0.4 Y 2.0"


# -- 2: the shown channel's way on the map -------------------------------------------------
def test_the_way_of_the_channel_shown_is_drawn_and_follows_a_step(qgis_app, linked):
    from qgis.core import QgsProject
    dock, link, p = linked
    layers = set(QgsProject.instance().mapLayers())
    assert _track(link) is None                         # no profile open
    _open(qgis_app, dock, p)
    assert _track(link) == [(0.0, 0.0), (0.8, 0.0)]
    assert link.track.strokeColor() == link.map_canvas.selectionColor()
    assert dock.step_channel(-1)                        # c4: 12 cm to the left
    qgis_app.processEvents()
    assert _track(link) == [(0.0, 0.12), (0.8, 0.12)]
    assert set(QgsProject.instance().mapLayers()) == layers     # a canvas item, no layer
    dock.hide()
    qgis_app.processEvents()
    assert _track(link) is None
    dock.show()
    qgis_app.processEvents()
    assert _track(link) == [(0.0, 0.12), (0.8, 0.12)]
    dock._close_profile()
    qgis_app.processEvents()
    assert _track(link) is None


def test_a_channel_with_positions_of_its_own_is_shown_along_them(qgis_app, linked, tmp_path):
    dock, link, p = linked
    _with_coordinates(dock.provider.store, tmp_path)    # c4: 0.30 m left, bending at 0.4 m
    dock.provider.notify_changed()
    dock.provider.set_shown_channel(p.id, "c4")
    _open(qgis_app, dock, p)
    track = _track(link)
    assert track[0] == (0.0, 0.3) and track[-1] == (0.78, 0.4) and (0.4, 0.3) in track
    dock.cursor_moved.emit(0.6, Z)
    assert _marker(link) == (0.6, 0.35)


def test_unload_takes_the_line_off_the_map(qgis_app, linked):
    from qgis.gui import QgsRubberBand
    dock, link, p = linked
    _open(qgis_app, dock, p)
    bands = [i for i in link.map_canvas.scene().items() if isinstance(i, QgsRubberBand)]
    assert len(bands) == 1
    link.unload()
    assert not [i for i in link.map_canvas.scene().items() if isinstance(i, QgsRubberBand)]
    assert not dock.provider.on_change or link._track_later not in dock.provider.on_change
    dock.step_channel(1)                                # nothing left that follows
    qgis_app.processEvents()


# -- 3: a click on the map -----------------------------------------------------------------
def test_a_click_near_a_swath_opens_its_profile_with_the_nearest_channel(qgis_app, linked):
    dock, link, p = linked
    store = dock.provider.store
    before = store.datasets(p.id)
    _click(link, 0.4, 0.6)                              # 36 cm beyond the outermost channel
    assert dock.current_profile_id() is None
    _click(link, 0.4, 0.23)                             # c5 ran 24 cm to the left
    assert dock.current_profile_id() == p.id
    assert dock.provider.shown_channel(p.id).dataset_id == "c5"
    assert _drawn(qgis_app, dock, None)
    qgis_app.processEvents()
    assert _track(link) == [(0.0, 0.24), (0.8, 0.24)]
    # on the open swath only the channel changes: the profile is not opened anew
    opened = []
    dock.profile_changed.connect(opened.append)
    _click(link, 0.5, -0.11)                            # c2
    assert dock.provider.shown_channel(p.id).dataset_id == "c2" and not opened
    assert dock.layer_list.channel_group().current.dataset_id == "c2"
    _click(link, 0.5, -0.13)                            # the channel shown already
    assert dock.provider.shown_channel(p.id).dataset_id == "c2" and not opened
    # only the shown channel is kept; the datasets are as they were
    assert dock.provider.channel_settings() == {p.id: {"shown": "c2"}}
    assert store.datasets(p.id) == before


def test_a_click_on_a_profile_without_channels_is_as_before(qgis_app, linked):
    dock, link, p = linked
    other = next(q for q in dock.provider.store.profiles() if q.id != p.id)
    _click(link, 0.4, 2.02)
    assert dock.current_profile_id() == other.id
    assert dock.provider.shown_channel(p.id).dataset_id == "c3"     # untouched
    assert dock.provider.channel_settings() == {}
    assert link.tool.target_at(_point(0.4, 2.02)) == (other.id, None)
    assert link.tool.profile_at(_point(0.4, 2.02)).id == other.id
    assert link.tool.profile_at(_point(0.4, 1.0)) is None


def test_a_click_on_a_swath_with_separate_layers_opens_the_profile_only(qgis_app, linked):
    dock, link, p = linked
    dock.provider.set_channels_separate(p.id, True)
    assert link.tool.target_at(_point(0.4, 0.01)) == (p.id, None)
    assert link.tool.target_at(_point(0.4, 0.23)) is None      # no line there, as before
    _click(link, 0.4, 0.01)
    assert dock.current_profile_id() == p.id


def test_the_nearest_channel_is_found_by_its_own_positions(qgis_app, linked, tmp_path):
    dock, link, p = linked
    _with_coordinates(dock.provider.store, tmp_path)    # c4: 0.30 m left, 0.40 m at its end
    dock.provider.notify_changed()
    assert link.tool.target_at(_point(0.2, 0.29)) == (p.id, "c4")
    assert link.tool.target_at(_point(0.7, 0.38)) == (p.id, "c4")
    assert link.tool.target_at(_point(0.2, 0.25)) == (p.id, "c5")   # 24 cm: c5, not c4
    assert link.tool.target_at(_point(0.2, 0.13)) is None      # where c4 would run by its offset
    hit = dock.provider.channel_at(np.array([0.2, 0.29]), 0.05)
    assert hit[:2] == (p.id, "c4") and hit[2] == pytest.approx(0.01)
    assert dock.provider.channel_at(np.array([0.2, 1.0]), 0.05) is None


def test_finding_the_nearest_channel_reads_no_radargram(qgis_app, linked, tmp_path,
                                                        monkeypatch):
    from groundwork_geophysics.store import gpkg_store
    dock, link, p = linked
    provider = dock.provider
    _with_coordinates(provider.store, tmp_path)         # c4 by its own positions
    provider.notify_changed()
    reads, opens = [], []
    read, real_open = provider._read, gpkg_store.ogr.Open
    provider._read = lambda d, profile=None: reads.append(d.id) or read(d, profile)
    monkeypatch.setattr(gpkg_store.ogr, "Open",
                        lambda *a, **k: opens.append(a) or real_open(*a, **k))
    for _ in range(2):                                  # the first click and the next
        opens.clear()
        assert provider.channel_at(np.array([0.2, 0.29]), 0.05)[:2] == (p.id, "c4")
        assert len(opens) == 1                          # the project file opened once
        opens.clear()
        assert link.tool.target_at(_point(0.2, 0.25)) == (p.id, "c5")
    # only positions are read: no radargram of the swath, neither for c4 nor for the others
    assert reads == []


def test_esc_ends_the_pick_tool(qgis_app, linked):
    from qgis.PyQt.QtCore import QEvent, Qt
    from qgis.PyQt.QtGui import QKeyEvent
    dock, link, p = linked
    canvas = link.map_canvas
    canvas.setMapTool(link.tool)
    link.tool.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                      Qt.KeyboardModifier.NoModifier))
    assert canvas.mapTool() is not link.tool


def _point(x, y):
    from qgis.core import QgsPointXY
    return QgsPointXY(x, y)
