"""The channel of an array radar an interpretation piece was drawn on, in the store: kept
with the piece, absent in stores made earlier, and used for the piece's place on the map."""
import sqlite3

import numpy as np
from osgeo import ogr

from groundwork_geophysics.core.channel_place import ChannelLine
from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
from groundwork_geophysics.core.model import Profile
from groundwork_geophysics.store.gpkg_store import ProjectStore

CRS = "EPSG:25832"


def _store(tmp_path):
    store = ProjectStore.create(tmp_path / "p.gpkg", CRS)
    profile = Profile("pa", "A", np.array([[100.0, 200.0], [110.0, 200.0]]), CRS)
    store.save_profile(profile)
    store.ensure_interpretation()
    return store, profile


def _add(store, profile, kind, vertices, channel=""):
    version = store.current_version()
    feature = InterpFeature(new_id(), version.id, type="pick", name="A")
    store.save_feature(feature)
    return store.save_piece(InterpPiece(new_id(), version.id, feature.id, profile.id, kind,
                                        vertices, channel_dataset=channel))


def _rows(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT id, version_id, feature_id, profile_id, kind, axis, vertices,"
                          " based_on_dataset, based_on_version, created, modified"
                          " FROM interp_pieces ORDER BY id").fetchall()


def _without_the_column(store):
    """The store as one made before pieces were kept with their channel."""
    with sqlite3.connect(store.path) as db:
        db.execute("ALTER TABLE interp_pieces DROP COLUMN channel_dataset")
    with sqlite3.connect(store.path) as db:
        return [r[1] for r in db.execute("PRAGMA table_info(interp_pieces)")]


def test_a_piece_keeps_its_channel(tmp_path):
    store, profile = _store(tmp_path)
    on = _add(store, profile, "point", [(2.0, 50.0)], "c4")
    off = _add(store, profile, "point", [(3.0, 50.0)])
    found = {p.id: p.channel_dataset for p in store.pieces(store.current_version().id)}
    assert found == {on.id: "c4", off.id: ""}
    # a frozen copy and a version started from it keep it too
    frozen = store.freeze_current("delivered")
    assert sorted(p.channel_dataset for p in store.pieces(frozen.id)) == ["", "c4"]
    store.restore_from(frozen.id)
    assert sorted(p.channel_dataset
                  for p in store.pieces(store.current_version().id)) == ["", "c4"]


def test_a_store_made_earlier_reads_and_writes_without_the_column(tmp_path):
    store, profile = _store(tmp_path)
    old = _add(store, profile, "line", [(1.0, 50.0), (4.0, 48.0)])
    assert "channel_dataset" not in _without_the_column(store)
    store = ProjectStore.open(store.path)
    version = store.current_version().id
    assert [p.channel_dataset for p in store.pieces(version)] == [""]
    # an edit of the old piece is saved as before, without the column
    moved = store.pieces(version)[0]
    moved.vertices = [(1.0, 50.0), (4.0, 47.0)]
    store.save_piece(moved)
    with sqlite3.connect(store.path) as db:
        assert "channel_dataset" not in [r[1] for r in db.execute(
            "PRAGMA table_info(interp_pieces)")]
    # a piece that names a channel is never saved without it: the column comes with it,
    # whichever way the piece is saved, and the old piece's row is as it was
    before = _rows(store.path)
    store.write_interp(pieces=[InterpPiece(new_id(), version, old.feature_id, profile.id,
                                           "point", [(2.0, 49.0)], channel_dataset="c4")])
    assert sorted(p.channel_dataset for p in store.pieces(version)) == ["", "c4"]
    assert [r for r in _rows(store.path) if r[0] == moved.id] == before
    store.rebuild_derived(version, {profile.id: profile.chainage})


def test_save_piece_keeps_the_channel_in_a_store_made_earlier(tmp_path):
    store, profile = _store(tmp_path)
    _without_the_column(store)
    store = ProjectStore.open(store.path)       # no ensure_interpretation() before it
    added = _add(store, profile, "point", [(5.0, 49.0)], "c2")
    version = store.current_version().id
    assert {p.id: p.channel_dataset for p in store.pieces(version)} == {added.id: "c2"}


def test_the_map_layers_name_the_channel_once_a_piece_has_one(tmp_path):
    def columns(table):
        with sqlite3.connect(store.path) as db:
            return [r[1] for r in db.execute(f"PRAGMA table_info({table})")]

    def values(table):
        with sqlite3.connect(store.path) as db:
            return dict(db.execute(f"SELECT piece_id, channel FROM {table}").fetchall())
    store, profile = _store(tmp_path)
    off = _add(store, profile, "point", [(3.0, 50.0)])
    version = store.current_version().id
    chainages = {profile.id: profile.chainage}
    store.rebuild_derived(version, chainages)
    assert "channel" not in columns("interp_points_3d")     # no array radar: no new column
    on = _add(store, profile, "point", [(2.0, 50.0)], "c4")
    line = _add(store, profile, "line", [(1.0, 50.0), (4.0, 48.0)], "c4")
    place = ChannelLine(profile.chainage, 0.36)
    place.label = "Channel 4, LA040034"
    store.rebuild_derived(version, chainages, {"c4": place})
    for table in ("interp_points_3d", "interp_lines_3d", "interp_polygons_3d",
                  "interp_footprints"):
        assert "channel" in columns(table)
    assert values("interp_points_3d") == {on.id: "Channel 4, LA040034", off.id: ""}
    assert values("interp_lines_3d") == {line.id: "Channel 4, LA040034"}
    assert values("interp_footprints") == {line.id: "Channel 4, LA040034"}
    # the channel is gone: the pieces are back on the line and name none
    store.rebuild_derived(version, chainages)
    assert set(values("interp_points_3d").values()) == {""}


def test_the_column_is_added_without_touching_a_row(tmp_path):
    store, profile = _store(tmp_path)
    _add(store, profile, "line", [(1.0, 50.0), (4.0, 48.0)])
    _add(store, profile, "point", [(2.0, 49.0)])
    _without_the_column(store)
    before = _rows(store.path)
    store = ProjectStore.open(store.path)
    store.ensure_interpretation()               # as before the next piece is drawn
    assert _rows(store.path) == before
    version = store.current_version().id
    assert [p.channel_dataset for p in store.pieces(version)] == ["", ""]
    added = _add(store, profile, "point", [(5.0, 49.0)], "c2")
    assert {p.id: p.channel_dataset for p in store.pieces(version)}[added.id] == "c2"
    store.ensure_interpretation()               # and nothing more the second time
    assert len(_rows(store.path)) == 3


def _points(store, table):
    ds = ogr.Open(str(store.path))
    try:
        return {f["piece_id"]: f.GetGeometryRef().GetPoints() for f in ds.GetLayerByName(table)}
    finally:
        ds = None


def test_the_map_shapes_of_a_channels_pieces_lie_where_the_channel_ran(tmp_path):
    store, profile = _store(tmp_path)
    on = _add(store, profile, "point", [(2.0, 50.0)], "c4")
    off = _add(store, profile, "point", [(2.0, 50.0)])
    gone = _add(store, profile, "point", [(2.0, 50.0)], "removed")
    line = _add(store, profile, "line", [(1.0, 50.0), (4.0, 48.0)], "c4")
    version = store.current_version().id
    chainages = {profile.id: profile.chainage}
    store.rebuild_derived(version, chainages, {"c4": ChannelLine(profile.chainage, 0.24)})
    points = _points(store, "interp_points_3d")
    assert np.allclose(points[on.id], [(102.0, 200.24, 50.0)])
    assert np.allclose(points[off.id], [(102.0, 200.0, 50.0)])
    assert np.allclose(points[gone.id], [(102.0, 200.0, 50.0)])
    assert np.allclose(_points(store, "interp_lines_3d")[line.id],
                       [(101.0, 200.24, 50.0), (104.0, 200.24, 48.0)])
    assert np.allclose(_points(store, "interp_footprints")[line.id],
                       [(101.0, 200.24), (104.0, 200.24)])
    # without the places everything lies on the line, as before
    store.rebuild_derived(version, chainages)
    assert np.allclose(_points(store, "interp_points_3d")[on.id], [(102.0, 200.0, 50.0)])
