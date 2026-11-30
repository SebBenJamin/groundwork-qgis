"""A profile's line moved to a shorter one: the current interpretation is cut at the new
ends (a piece wholly beyond is deleted, one reaching over is cut there), in the move's own
transaction; frozen versions keep their pieces as they were; nothing of zero length is ever
written."""
import numpy as np
import pytest

from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id

CRS = "EPSG:25832"


@pytest.fixture
def line(tmp_path):
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "c.gpkg", CRS)
    p = profile_from_polyline("L", CRS, np.array([[0.0, 0.0], [100.0, 0.0]]))
    st.save_profile(p)
    st.ensure_interpretation()
    return st, p


def _piece(st, p, vertices, kind="line", name="A"):
    v = st.current_version().id
    f = InterpFeature(new_id(), v, type="clay", name=name)
    st.save_feature(f)
    piece = InterpPiece(new_id(), v, f.id, p.id, kind, list(vertices))
    st.save_piece(piece)
    return st.pieces(v, p.id)[-1] if kind == "polygon" else piece


def _now(st, p):
    """Feature name -> the sorted vertex lists of its pieces on ``p``."""
    v = st.current_version().id
    names = {f.id: f.name for f in st.features(v)}
    out = {}
    for q in st.pieces(v, p.id):
        out.setdefault(names[q.feature_id], []).append(q.vertices)
    return {n: sorted(vs) for n, vs in out.items()}


def _move(st, p, xy):
    return st.move_profile_line(p.id, np.array(xy, dtype=float))


def test_a_piece_wholly_beyond_the_new_end_is_deleted_with_its_feature(line):
    st, p = line
    _piece(st, p, [(10.0, 200.0), (20.0, 200.0)], name="kept")
    _piece(st, p, [(85.0, 200.0), (95.0, 200.0)], name="beyond")
    assert st.line_cut_counts(p.id, np.array([[0.0, 0.0], [80.0, 0.0]])) == {
        "removed": 1, "cut": 0}
    counts = _move(st, p, [[0.0, 0.0], [80.0, 0.0]])
    assert counts["removed"] == 1 and counts.get("cut", 0) == 0
    assert _now(st, p) == {"kept": [[(10.0, 200.0), (20.0, 200.0)]]}
    assert [f.name for f in st.features(st.current_version().id)] == ["kept"]


def test_a_piece_reaching_over_the_new_end_is_cut_there(line):
    st, p = line
    _piece(st, p, [(60.0, 200.0), (90.0, 203.0)])
    counts = _move(st, p, [[0.0, 0.0], [80.0, 0.0]])
    assert counts["cut"] == 1 and counts.get("removed", 0) == 0
    [[(s0, z0), (s1, z1)]] = _now(st, p)["A"]
    assert (s0, z0) == (60.0, 200.0)
    assert s1 == pytest.approx(80.0) and z1 == pytest.approx(202.0)


def test_both_ends_cut_lines_points_and_polygons(line):
    st, p = line
    _piece(st, p, [(0.0, 200.0), (20.0, 202.0)], name="start")
    _piece(st, p, [(95.0, 200.0), (98.0, 200.0)], name="gone")
    _piece(st, p, [(5.0, 199.0)], kind="point", name="point")
    _piece(st, p, [(5.0, 190.0), (15.0, 190.0), (15.0, 195.0), (5.0, 195.0)],
           kind="polygon", name="poly")
    assert st.line_cut_counts(p.id, np.array([[10.0, 0.0], [90.0, 0.0]])) == {
        "removed": 2, "cut": 2}
    _move(st, p, [[10.0, 0.0], [90.0, 0.0]])
    now = _now(st, p)
    assert set(now) == {"start", "poly"}
    [[(s0, z0), (s1, z1)]] = now["start"]
    assert (s0, z0) == (pytest.approx(0.0), pytest.approx(201.0))
    assert (s1, z1) == (pytest.approx(10.0), 202.0)
    [ring] = now["poly"]
    assert min(s for s, _z in ring) == pytest.approx(0.0)
    assert max(s for s, _z in ring) == pytest.approx(5.0)
    assert ring[0] == ring[-1] and len(ring) == 5


def test_a_shorter_reversed_line(line):
    st, p = line
    _piece(st, p, [(60.0, 200.0), (70.0, 200.0)], name="inside")
    _piece(st, p, [(92.0, 200.0), (98.0, 200.0)], name="gone")
    _piece(st, p, [(5.0, 200.0), (15.0, 201.0)], name="cut")
    _move(st, p, [[90.0, 0.0], [10.0, 0.0]])
    now = _now(st, p)
    assert set(now) == {"inside", "cut"}
    assert [s for s, _z in now["inside"][0]] == pytest.approx([30.0, 20.0])
    [[(s0, z0), (s1, z1)]] = now["cut"]
    assert s0 == pytest.approx(80.0) and z0 == pytest.approx(200.5)
    assert (s1, z1) == (pytest.approx(75.0), 201.0)


def test_nothing_affected_on_a_longer_line(line):
    st, p = line
    _piece(st, p, [(-5.0, 200.0), (10.0, 200.0)], name="past-the-start")   # drawn past it
    assert st.line_cut_counts(p.id, np.array([[-10.0, 0.0], [100.0, 0.0]])) == {
        "removed": 0, "cut": 0}
    counts = _move(st, p, [[-10.0, 0.0], [100.0, 0.0]])
    assert "removed" not in counts and "cut" not in counts
    assert _now(st, p) == {"past-the-start": [[(5.0, 200.0), (20.0, 200.0)]]}


def test_no_piece_of_zero_length_is_ever_written(line):
    st, p = line
    _piece(st, p, [(70.0, 200.0), (80.0, 200.0), (85.0, 201.0)], name="touches")
    _piece(st, p, [(80.0, 200.0), (90.0, 200.0)], name="from-the-end")
    _move(st, p, [[0.0, 0.0], [80.0, 0.0]])
    now = _now(st, p)
    assert set(now) == {"touches"}
    for vertices in now["touches"]:
        assert len({tuple(v) for v in vertices}) >= 2


def test_the_remembered_state_follows_the_cut(line):
    st, p = line
    gone = _piece(st, p, [(85.0, -3.0), (95.0, -3.0)], name="gone")
    zigzag = _piece(st, p, [(70.0, -3.0), (90.0, -4.0), (75.0, -5.0)], name="zigzag")
    kept = _piece(st, p, [(10.0, -3.0), (20.0, -3.0)], name="kept")
    profile = st.profile(p.id)
    profile.metadata["local_piece_ids"] = [gone.id, zigzag.id, kept.id]
    profile.metadata["interp_ground"] = {"s": [0.0, 100.0], "z": [200.0, 210.0]}
    st.save_profile(profile)
    _move(st, p, [[0.0, 0.0], [80.0, 0.0]])
    v = st.current_version().id
    pieces = st.pieces(v, p.id)
    meta = st.profile(p.id).metadata
    assert sorted(meta["local_piece_ids"]) == sorted(q.id for q in pieces)
    assert len(pieces) == 3                             # the zigzag in two parts
    assert zigzag.id in meta["local_piece_ids"] and gone.id not in meta["local_piece_ids"]
    assert meta["interp_ground"] == {"s": [0.0, 80.0], "z": [200.0, 208.0]}


def test_frozen_versions_are_not_cut(line):
    st, p = line
    _piece(st, p, [(60.0, 200.0), (90.0, 203.0)], name="over")
    _piece(st, p, [(85.0, 200.0), (95.0, 200.0)], name="beyond")
    frozen = st.freeze_current("delivered")
    before = sorted(q.vertices for q in st.pieces(frozen.id, p.id))
    _move(st, p, [[0.0, 0.0], [80.0, 0.0]])
    assert sorted(q.vertices for q in st.pieces(frozen.id, p.id)) == before


def test_the_move_with_its_cuts_is_all_or_nothing(line, monkeypatch):
    st, p = line
    _piece(st, p, [(60.0, 200.0), (90.0, 203.0)], name="over")
    _piece(st, p, [(85.0, 200.0), (95.0, 200.0)], name="beyond")
    before = _now(st, p)

    def boom(*_a, **_k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(st, "_write_station_set", boom)
    from groundwork_geophysics.core.model import attach_station_set
    made = attach_station_set(st.profile(p.id), "S", "ert",
                              np.array([[0.0, 0.0, 1.0], [80.0, 0.0, 1.0]]))
    with pytest.raises(RuntimeError):
        st.move_profile_line(p.id, np.array([[0.0, 0.0], [80.0, 0.0]]), made)
    assert _now(st, p) == before and np.allclose(st.profile(p.id).xy, p.xy)
