"""Interpretations drawn in the section belong to the channel of the array radar they were
drawn on: kept with the piece, full strength on their own channel and paler on the others,
and beside the line at their channel's place on the map, in 3D and in the exports."""
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from osgeo import ogr

from groundwork_geophysics.core.channel_place import ChannelLine, ChannelTrack
from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
from groundwork_geophysics.section.data import SectionDataProvider
from tests.section.test_channel_row import (_drawn, _store, array, panel)  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent))
Z = 499.5           # below the ground of the array's profile (500 m)


@pytest.fixture
def drawing(qgis_app, panel):  # noqa: F811
    """(dock, provider, profile) of the array's profile with the attribute form answered."""
    from qgis.core import QgsProject
    dock, prov, p = panel

    def form(feature, _types, _names):
        feature.name, feature.type = f"A{len(dock.provider.store.features(feature.version_id))}", "pick"
        return feature
    dock.interp.form_factory = form
    yield dock, prov, p
    QgsProject.instance().removeAllMapLayers()


def _pieces(store, p):
    return store.pieces(store.current_version().id, p.id)


def _draw(qgis_app, dock, kind, vertices):
    """Draw a piece through the panel's own finishing step; returns it as stored."""
    store = dock.provider.store
    have = {q.id for q in _pieces(store, dock._profile)} if store.has_interpretation() else set()
    dock.interp._finished(kind, vertices)
    qgis_app.processEvents()
    new = [q for q in _pieces(store, dock._profile) if q.id not in have]
    assert len(new) == 1
    return new[0]


def _step(qgis_app, dock, step):
    old = dock._source.last_results
    assert dock.step_channel(step)
    assert _drawn(qgis_app, dock, old)


def _saved(store, p, kind, vertices, channel=""):
    """A piece put into the store directly (as one drawn earlier, or on a given channel)."""
    store.ensure_interpretation()
    version = store.current_version()
    feature = InterpFeature(new_id(), version.id, type="pick", name="A")
    store.save_feature(feature)
    return store.save_piece(InterpPiece(new_id(), version.id, feature.id, p.id, kind, vertices,
                                        channel_dataset=channel))


def _map_points(store, table="interp_points_3d"):
    ds = ogr.Open(str(store.path))
    try:
        return {f["piece_id"]: f.GetGeometryRef().GetPoints() for f in ds.GetLayerByName(table)}
    finally:
        ds = None


# -- 1: a piece belongs to the channel it was drawn on -----------------------------------------
def test_a_piece_belongs_to_the_channel_shown_when_it_was_drawn(qgis_app, drawing):
    dock, prov, p = drawing
    store = prov.store
    assert prov.drawing_channel(p.id) == "c3"
    first = _draw(qgis_app, dock, "point", [(0.4, Z)])
    assert first.channel_dataset == "c3"
    _step(qgis_app, dock, 1)
    second = _draw(qgis_app, dock, "line", [(0.2, Z), (0.5, Z - 0.2)])
    assert second.channel_dataset == "c2"
    # undo and redo put the piece back with its channel; an edit keeps it
    dock.interp.undo.stack.undo()
    assert [q.id for q in _pieces(store, p)] == [first.id]
    dock.interp.undo.stack.redo()
    assert {q.id: q.channel_dataset for q in _pieces(store, p)} == {first.id: "c3",
                                                                   second.id: "c2"}
    moved = replace(second, vertices=[(0.2, Z), (0.6, Z - 0.3)])
    dock.interp.replace_piece(second, moved)
    assert {q.id: q.channel_dataset for q in _pieces(store, p)}[second.id] == "c2"
    dock.interp.undo.stack.undo()
    assert {q.id: q.channel_dataset for q in _pieces(store, p)}[second.id] == "c2"


def test_a_profile_without_channels_gives_its_pieces_none(tmp_path, qgis_app):
    store, p = _store(tmp_path, {"only": None})
    prov = SectionDataProvider(store)
    assert prov.channels(p.id) is None and prov.drawing_channel(p.id) == ""
    piece = _saved(store, p, "point", [(0.4, Z)])
    assert prov.piece_channels(p.id, [piece]) == {}
    assert prov.snapshot(p.id).pale_pieces() == set()
    assert prov.channel_places() == {}


# -- 2: full strength on its own channel, paler on the others ----------------------------------
def test_a_piece_is_paler_on_the_other_channels(array):  # noqa: F811
    store, p = array
    prov = SectionDataProvider(store)
    on3 = _saved(store, p, "point", [(0.4, Z)], "c3")
    on2 = _saved(store, p, "point", [(0.5, Z)], "c2")
    none = _saved(store, p, "point", [(0.6, Z)])
    gone = _saved(store, p, "point", [(0.7, Z)], "not here any more")
    snap = prov.snapshot(p.id)
    assert snap.interp_channels == {on3.id: "c3", on2.id: "c2"}
    assert snap.channel_shown == "c3" and snap.pale_pieces() == {on2.id}
    prov.set_shown_channel(p.id, "c2")
    assert prov.snapshot(p.id).pale_pieces() == {on3.id}
    prov.set_shown_channel(p.id, "c5")
    assert prov.snapshot(p.id).pale_pieces() == {on3.id, on2.id}
    assert {none.id, gone.id}.isdisjoint(prov.snapshot(p.id).pale_pieces())
    # the group unticked: the channel it would show still counts
    prov.set_group_style(p.id, replace(prov.style("c5"), visible=False))
    prov.set_shown_channel(p.id, "c3")
    assert prov.snapshot(p.id).pale_pieces() == {on2.id}


def test_a_step_reads_no_pieces_again_and_changes_which_are_paler(qgis_app, drawing,
                                                                  monkeypatch):
    dock, prov, p = drawing
    store = prov.store
    on3 = _draw(qgis_app, dock, "point", [(0.4, Z)])
    assert _drawn(qgis_app, dock, None)
    assert dock._source.last_results.snapshot.pale_pieces() == set()
    reads = []
    real = store.pieces
    monkeypatch.setattr(store, "pieces", lambda *a, **k: (reads.append(a), real(*a, **k))[1])
    before = dock._source.last_results.snapshot
    _step(qgis_app, dock, 1)
    after = dock._source.last_results.snapshot
    assert reads == []                                  # the snapshot last drawn, restyled
    assert after.interpretation is before.interpretation
    assert after.channel_shown == "c2" and after.pale_pieces() == {on3.id}
    _step(qgis_app, dock, -1)
    assert dock._source.last_results.snapshot.pale_pieces() == set() and reads == []


def test_with_separate_layers_a_piece_is_full_while_its_channel_is_drawn(array):  # noqa: F811
    store, p = array
    prov = SectionDataProvider(store)
    on3 = _saved(store, p, "point", [(0.4, Z)], "c3")
    on2 = _saved(store, p, "point", [(0.5, Z)], "c2")
    prov.set_channels_separate(p.id, True)

    def show(*ids):
        prov.set_styles({did: replace(prov.style(did), visible=did in ids)
                         for did in ("c1", "c2", "c3", "c4", "c5")})
    show("c2")
    snap = prov.snapshot(p.id)
    assert snap.channel_shown is None and snap.pale_pieces() == {on3.id}
    assert prov.drawing_channel(p.id) == "c2"           # the only one drawn
    show("c2", "c3")
    assert prov.snapshot(p.id).pale_pieces() == set()
    assert prov.drawing_channel(p.id) == ""             # several drawn: no channel
    show()
    assert prov.snapshot(p.id).pale_pieces() == {on3.id, on2.id}
    assert prov.drawing_channel(p.id) == ""


def test_a_plate_frame_follows_the_channel_it_shows(array):  # noqa: F811
    from groundwork_geophysics.core.plates import FrameLook, ModelLook
    store, p = array
    prov = SectionDataProvider(store)
    on3 = _saved(store, p, "point", [(0.4, Z)], "c3")
    on2 = _saved(store, p, "point", [(0.5, Z)], "c2")
    # the frame shows c2 while the panel shows c3
    frame = prov.snapshot(p.id, look=FrameLook([ModelLook("c2")]))
    assert frame.pale_pieces() == {on3.id}
    frame = prov.snapshot(p.id, look=FrameLook([ModelLook("c5")]))
    assert frame.pale_pieces() == {on3.id, on2.id}
    # a frame without any radargram of the swath has nothing to compare with
    assert prov.snapshot(p.id, look=FrameLook([])).pale_pieces() == set()


def test_the_paler_piece_is_drawn_in_its_own_style_with_less_strength(qgis_app):
    from qgis.PyQt.QtGui import QColor
    from test_context_render import _img, _x, _y
    from test_interp_render import _poly_symbol, _snapshot_results

    from groundwork_geophysics.core.interpretation import normalise
    from groundwork_geophysics.section.interp_render import OTHER_CHANNEL_OPACITY

    def square(pid, s):
        return normalise(InterpPiece(pid, "v", "f1", "prof", "polygon",
                                     [(s, 0.5), (s + 8, 0.5), (s + 8, -2), (s, -2)]))
    own, other = square("own", 50), square("other", 62)
    symbols = {"own": _poly_symbol((0, 0, 200)), "other": _poly_symbol((0, 0, 200))}
    res = _snapshot_results([own, other], {"f1": InterpFeature("f1", "v", name="")}, symbols)
    plain = _img(res)
    # what the squares are drawn over
    under = QColor(_img(_snapshot_results([], {}, {})).pixel(_x(66), _y(-1)))
    res.snapshot.interp_channels = {"own": "c3", "other": "c2"}
    res.snapshot.channel_shown = "c3"
    img = _img(res)
    full, pale = QColor(img.pixel(_x(54), _y(-1))), QColor(img.pixel(_x(66), _y(-1)))
    assert (full.red(), full.green(), full.blue()) == (0, 0, 200)
    assert QColor(plain.pixel(_x(66), _y(-1))) == full   # without channels: as before
    for got, colour, ground in ((pale.red(), 0, under.red()), (pale.green(), 0, under.green()),
                                (pale.blue(), 200, under.blue())):
        wanted = ground + (colour - ground) * OTHER_CHANNEL_OPACITY
        assert abs(got - wanted) <= 3                   # the same colour, part of its strength


# -- 3: beside the line on the map, in 3D and in the exports ------------------------------------
def test_on_the_map_a_piece_lies_beside_the_line_where_its_channel_ran(qgis_app, drawing):
    dock, prov, p = drawing
    store = prov.store
    on3 = _draw(qgis_app, dock, "point", [(0.4, Z)])     # c3 runs on the line
    _step(qgis_app, dock, 1)
    on2 = _draw(qgis_app, dock, "point", [(0.4, Z)])     # c2: 0.12 m to the right
    _step(qgis_app, dock, -1)
    _step(qgis_app, dock, -1)
    on4 = _draw(qgis_app, dock, "point", [(0.4, Z)])     # c4: 0.12 m to the left
    line = _draw(qgis_app, dock, "line", [(0.2, Z), (0.6, Z - 0.2)])
    points = _map_points(store)
    assert np.allclose(points[on3.id], [(0.4, 0.0, Z)])
    assert np.allclose(points[on2.id], [(0.4, -0.12, Z)])
    assert np.allclose(points[on4.id], [(0.4, 0.12, Z)])
    assert np.allclose(_map_points(store, "interp_lines_3d")[line.id],
                       [(0.2, 0.12, Z), (0.6, 0.12, Z - 0.2)])
    assert np.allclose(_map_points(store, "interp_footprints")[line.id],
                       [(0.2, 0.12), (0.6, 0.12)])
    places = prov.channel_places()
    assert set(places) == {"c2", "c3", "c4"}
    assert all(isinstance(place, ChannelLine) for place in places.values())


def _with_coordinates(store, tmp_path, dataset_id="c4", beside=0.30):
    """Give ``dataset_id`` a coordinate file: its 40 traces 2 cm apart, ``beside`` metres
    left of the line up to 0.4 m and 10 cm further out at its end."""
    from groundwork_geophysics.readers.texttable import TableOptions
    d = next(d for d in store.datasets(store.profiles()[0].id) if d.id == dataset_id)
    rows = []
    for i in range(40):
        e = 0.02 * i
        rows.append(f"{e:.4f},{beside + max(0.0, e - 0.4) * 0.25:.4f},{i + 1}")
    table = Path(d.source_path).with_suffix(".xy.csv")
    table.write_text("\n".join(rows) + "\n", encoding="ascii")
    options = {**d.reader_options, "position": "table", "positions_file": table.name,
               "crs": "EPSG:25832",
               "positions_table": TableOptions(delimiter="comma", header=False).to_dict(),
               "positions_columns": {"number": 2, "easting": 0, "northing": 1}}
    store.save_dataset(replace(d, reader_options=options))


def test_a_channel_with_coordinates_puts_its_pieces_on_its_own_track(array, tmp_path):  # noqa: F811
    store, p = array
    _with_coordinates(store, tmp_path)
    prov = SectionDataProvider(store)
    point = _saved(store, p, "point", [(0.2, Z)], "c4")
    line = _saved(store, p, "line", [(0.2, Z), (0.6, Z)], "c4")
    places = prov.channel_places()
    track = places["c4"]
    assert isinstance(track, ChannelTrack)              # not the line and the 0.12 m beside
    assert np.allclose(track.to_xy(np.array([0.2, 0.6])), [[0.2, 0.30], [0.6, 0.35]])
    assert prov.channel_places()["c4"] is track         # kept until file, options or line change
    prov.rebuild_interpretation()
    assert np.allclose(_map_points(store)[point.id], [(0.2, 0.30, Z)])
    # the line follows the track's bend at 0.4 m
    assert np.allclose(_map_points(store, "interp_lines_3d")[line.id],
                       [(0.2, 0.30, Z), (0.4, 0.30, Z), (0.6, 0.35, Z)])
    # a coordinate file that is gone: the line and the channel's distance beside it
    Path(next(d for d in store.datasets(p.id) if d.id == "c4").source_path).with_suffix(
        ".xy.csv").unlink()
    again = SectionDataProvider(store).channel_places()["c4"]
    assert isinstance(again, ChannelLine)
    assert np.allclose(again.to_xy(np.array([0.2])), [[0.2, 0.12]])


def test_positions_on_the_map_are_no_finer_than_a_centimetre(array, tmp_path):  # noqa: F811
    store, p = array
    _with_coordinates(store, tmp_path, beside=0.3012345)
    prov = SectionDataProvider(store)
    on_track = _saved(store, p, "point", [(0.2134567, Z)], "c4")
    on_line = _saved(store, p, "point", [(0.2134567, Z)], "c2")
    prov.rebuild_interpretation()
    for piece in (on_track, on_line):
        x, y, _z = _map_points(store)[piece.id][0]
        assert (x, y) == (round(x, 2), round(y, 2))


def test_the_exports_place_a_piece_at_its_channel(array, tmp_path):  # noqa: F811
    from groundwork_geophysics.export.gather import POINTS, _interpretation
    from groundwork_geophysics.ui.interp_export import export_pieces
    store, p = array
    prov = SectionDataProvider(store)
    on2 = _saved(store, p, "point", [(0.4, Z)], "c2")
    on5 = _saved(store, p, "point", [(0.4, Z)], "c5")
    none = _saved(store, p, "point", [(0.4, Z)])
    version = store.current_version().id
    # Export for Other Programs
    elements = [e for e in _interpretation(store, prov, store.profiles()) if e.kind == POINTS]
    found = sorted(tuple(np.round(e.vertices[0], 3)) for e in elements)
    assert found == [(0.4, -0.12, Z), (0.4, 0.0, Z), (0.4, 0.24, Z)]
    # the Interpretation menu's Export…
    out = tmp_path / "out.gpkg"
    assert export_pieces(store, version, None, str(out),
                         places=prov.channel_places(version)) == 3
    ds = ogr.Open(str(out))
    ys = sorted(round(f.GetGeometryRef().GetY(), 3) for f in ds.GetLayerByName("points_3d"))
    ds = None
    assert ys == [-0.12, 0.0, 0.24]
    assert {on2.id, on5.id, none.id} == {q.id for q in store.pieces(version)}


def test_a_section_picture_in_3d_shows_the_other_channels_pieces_paler(array):  # noqa: F811
    from groundwork_geophysics.ui.view3d_layers import _interp_signature, _interpretation
    store, p = array
    prov = SectionDataProvider(store)
    on3 = _saved(store, p, "point", [(0.4, Z)], "c3")
    on2 = _saved(store, p, "point", [(0.5, Z)], "c2")
    shown = _interpretation(prov, p.id)
    assert len(shown) == 5 and shown[3] is None and shown[4] == {on2.id}
    prov.set_shown_channel(p.id, "c2")
    other = _interpretation(prov, p.id)
    assert other[4] == {on3.id}
    assert _interp_signature(shown) != _interp_signature(other)     # painted anew


# -- when the channel goes or moves --------------------------------------------------------------
def test_a_piece_whose_channel_is_removed_is_kept_as_one_without_a_channel(array):  # noqa: F811
    store, p = array
    prov = SectionDataProvider(store)
    on2 = _saved(store, p, "point", [(0.4, Z)], "c2")
    prov.rebuild_interpretation()
    assert np.allclose(_map_points(store)[on2.id], [(0.4, -0.12, Z)])
    told = []
    prov.on_interp_rebuilt.append(lambda: told.append(1))
    prov.set_shown_channel(p.id, "c5")
    assert prov.snapshot(p.id).pale_pieces() == {on2.id}
    prov.remove_dataset("c2")
    kept = _pieces(store, p)
    assert [q.id for q in kept] == [on2.id] and kept[0].vertices == on2.vertices
    assert kept[0].channel_dataset == "c2"              # the record says what it said
    assert told == [1]
    assert np.allclose(_map_points(store)[on2.id], [(0.4, 0.0, Z)])     # back on the line
    assert prov.snapshot(p.id).pale_pieces() == set()   # full strength everywhere
    assert prov.channel_places() == {}


def test_a_channel_moved_beside_the_line_takes_its_pieces_along(array):  # noqa: F811
    store, p = array
    prov = SectionDataProvider(store)
    on2 = _saved(store, p, "point", [(0.4, Z)], "c2")
    other = _saved(store, p, "point", [(0.4, Z)], "c4")
    prov.rebuild_interpretation()
    d = next(d for d in store.datasets(p.id) if d.id == "c2")
    store.save_dataset(replace(d, reader_options={**d.reader_options, "lateral_offset": -0.2}))
    told = []
    prov.on_interp_rebuilt.append(lambda: told.append(1))
    prov.channel_moved("c2")
    assert told == [1]
    assert np.allclose(_map_points(store)[on2.id], [(0.4, -0.2, Z)])
    assert np.allclose(_map_points(store)[other.id], [(0.4, 0.12, Z)])
    prov.channel_moved("c1")                            # nothing drawn on it: nothing to do
    assert told == [1]


# -- which channel a piece belongs to ---------------------------------------------------------------
def test_the_details_name_the_channel_as_its_row_does(qgis_app, drawing):
    from groundwork_geophysics.section.dock_context import click_details, drawn_on
    dock, prov, p = drawing
    _step(qgis_app, dock, 1)
    piece = _draw(qgis_app, dock, "point", [(0.4, Z)])
    # the files state no numbers: the place from the left, as the row counts ("4 of 5")
    assert drawn_on(prov, piece) == "Channel 4"
    lines = click_details(dock, 0.4, Z)
    assert "  Drawn on: Channel 4" in lines
    assert lines.index("  Drawn on: Channel 4") == 1    # right under the piece's title
    without = _saved(prov.store, p, "point", [(0.7, Z)])
    assert drawn_on(prov, without) == ""
    assert not any("Drawn on" in line for line in click_details(dock, 0.7, Z))


def test_the_details_use_the_number_the_file_states(array):  # noqa: F811
    from groundwork_geophysics.section.dock_context import drawn_on
    store, p = array
    prov = SectionDataProvider(store)
    prov._array_place = lambda d: ("S", int(d.id[1:]))  # c1 is channel 1 ... c5 channel 5
    piece = _saved(store, p, "point", [(0.4, Z)], "c2")
    assert drawn_on(prov, piece) == "Channel 2"
    assert drawn_on(prov, replace(piece, channel_dataset="removed")) == ""
