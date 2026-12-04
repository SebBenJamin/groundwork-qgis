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
        "removed": 1, "cut": 0, "notes_beyond": 0}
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
        "removed": 2, "cut": 2, "notes_beyond": 0}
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
        "removed": 0, "cut": 0, "notes_beyond": 0}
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


# -- fix round 1 -----------------------------------------------------------------------------
def test_a_turned_shorter_line_cuts_where_the_pieces_leave_it(line):
    st, p = line
    _piece(st, p, [(60.0, 200.0), (100.0, 204.0)], name="over")
    _piece(st, p, [(81.0, 200.0), (84.0, 200.0)], name="inside")
    xy = [[0.0, 0.0], [80.0, 20.0]]                     # 82.46 m, turned
    assert st.line_cut_counts(p.id, np.array(xy))["removed"] == 0
    _move(st, p, xy)
    now = _now(st, p)
    length = st.profile(p.id).chainage.length
    [[(s0, _z0), (s1, z1)]] = now["over"]
    assert s1 == pytest.approx(length, abs=1e-3)       # at the new end, not 77.61 m
    assert z1 == pytest.approx(200.0 + 4.0 * (length / 0.9701425 - 60.0) / 40.0, abs=1e-3)
    [[(a, _za), (b, _zb)]] = now["inside"]
    assert (a, b) == (pytest.approx(81.0 * 0.9701425, abs=1e-3),
                      pytest.approx(84.0 * 0.9701425, abs=1e-3))


def test_a_turned_longer_line_cuts_nothing(line):
    st, p = line
    _piece(st, p, [(60.0, 200.0), (100.0, 204.0)], name="over")
    xy = np.array([[0.0, 0.0], [90.0, 50.0]])
    assert st.line_cut_counts(p.id, xy) == {"removed": 0, "cut": 0, "notes_beyond": 0}
    counts = st.move_profile_line(p.id, xy)
    assert "removed" not in counts and "cut" not in counts


@pytest.mark.parametrize("xy", [[[0.0, 0.0], [100.0, 0.0]], [[100.0, 0.0], [0.0, 0.0]],
                                [[0.0, 3.0], [100.0, 3.0]]],
                         ids=["the-same", "reversed", "moved-sideways"])
def test_a_line_moved_along_itself_cuts_nothing(line, xy):
    st, p = line
    _piece(st, p, [(-5.0, 200.0), (105.0, 204.0)], name="past-both-ends")
    _piece(st, p, [(0.0, 200.0), (100.0, 200.0)], name="end-to-end")
    counts = st.move_profile_line(p.id, np.array(xy))
    assert "removed" not in counts and "cut" not in counts
    assert len(_now(st, p)) == 2


def test_a_polygon_with_two_arms_past_the_end_gives_two_parts(line):
    st, p = line
    c_shape = [(70.0, 190.0), (95.0, 190.0), (95.0, 192.0), (75.0, 192.0), (75.0, 196.0),
               (95.0, 196.0), (95.0, 198.0), (70.0, 198.0)]
    _piece(st, p, c_shape, kind="polygon", name="c")
    _move(st, p, [[0.0, 0.0], [80.0, 0.0]])
    rings = _now(st, p)["c"]
    assert len(rings) == 1                              # the C's back stays in one piece
    st2_rings = rings[0]
    assert st2_rings[0] == st2_rings[-1] and max(s for s, _z in st2_rings) <= 80.0 + 1e-6
    # the arms only: cut at 72 m the back goes, two separate arms are left
    from groundwork_geophysics.store.gpkg_store import clip_polygon
    parts = clip_polygon(c_shape + [c_shape[0]], 76.0, 100.0)
    assert len(parts) == 2
    for ring in parts:
        assert ring[0] == ring[-1] and len(ring) == 5 and min(s for s, _z in ring) >= 76.0


def test_a_polygon_cut_into_two_parts_is_stored_as_two_pieces(line):
    st, p = line
    c_shape = [(90.0, 190.0), (70.0, 190.0), (70.0, 192.0), (85.0, 192.0), (85.0, 196.0),
               (70.0, 196.0), (70.0, 198.0), (90.0, 198.0)]  # back past the end, arms inside
    _piece(st, p, c_shape, kind="polygon", name="c")
    profile = st.profile(p.id)
    [piece] = st.pieces(st.current_version().id, p.id)
    profile.metadata["local_piece_ids"] = [piece.id]
    st.save_profile(profile)
    _move(st, p, [[0.0, 0.0], [80.0, 0.0]])
    rings = _now(st, p)["c"]
    assert len(rings) == 2
    pieces = st.pieces(st.current_version().id, p.id)
    assert sorted(st.profile(p.id).metadata["local_piece_ids"]) == sorted(q.id for q in pieces)


def test_a_reference_height_past_the_end_keeps_the_local_shift(line):
    st, p = line
    profile = st.profile(p.id)
    profile.metadata["reference_height"] = {"s": 90.0, "z": 50.0}
    st.save_profile(profile)

    def local_line(prof, _sets, _datasets):             # a model top sloping 0.1 m/m
        s = np.linspace(0.0, prof.chainage.length, 11)
        return s, -0.1 * s

    st.move_profile_line(p.id, np.array([[0.0, 0.0], [80.0, 0.0]]), local_line=local_line)
    ref = st.profile(p.id).metadata["reference_height"]
    assert ref["s"] == pytest.approx(80.0)
    # shift before: 50 - (-9) = 59; after: z - (-8) must still be 59
    assert ref["z"] == pytest.approx(51.0)


def test_a_reference_height_inside_keeps_its_height(line):
    st, p = line
    profile = st.profile(p.id)
    profile.metadata["reference_height"] = {"s": 30.0, "z": 50.0}
    st.save_profile(profile)
    st.move_profile_line(p.id, np.array([[0.0, 0.0], [80.0, 0.0]]),
                         local_line=lambda *a: pytest.fail("not needed"))
    assert st.profile(p.id).metadata["reference_height"] == {"s": 30.0, "z": 50.0}


def test_on_a_model_top_surface_the_shift_and_the_depth_picks_stay(line, monkeypatch):
    """A profile without heights whose surface is a local-height model's top (here sloping,
    10 m to 0 m over the line): a reference height beyond the new end keeps the shift, so no
    piece drawn in depth moves."""
    from groundwork_geophysics.section import data
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p = line
    monkeypatch.setattr(data, "_first_top", lambda datasets, placed, kind: (
        (np.array([0.0, 100.0]), np.array([10.0, 0.0])) if kind == "local" else None))
    provider = SectionDataProvider(st)
    assert provider.surface(p.id).kind == "local_model"
    profile = st.profile(p.id)
    profile.metadata["reference_height"] = {"s": 95.0, "z": 50.0}
    st.save_profile(profile)
    provider.notify_changed()
    shift = provider._local_shift(p.id)
    piece = _piece(st, p, [(5.0, shift - 3.0), (10.0, shift - 3.0)], name="depth")
    st.move_profile_line(p.id, np.array([[0.0, 0.0], [80.0, 0.0]]),
                         local_line=provider.unshifted_local_line)
    provider.notify_changed()
    ref = st.profile(p.id).metadata["reference_height"]
    assert ref["s"] == pytest.approx(80.0) and ref["z"] != 50.0
    assert provider._local_shift(p.id) == pytest.approx(shift, abs=1e-9)
    [moved] = st.pieces(st.current_version().id, p.id)
    assert moved.vertices == piece.vertices


# -- fix round 2: what the mapping really does, for any shape of line -------------------------
U_LINE = np.array([[0.0, 0.0], [50.0, 0.0], [50.0, 20.0], [0.0, 20.0]])    # 120 m, bends back


@pytest.fixture
def u_line(tmp_path):
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "u.gpkg", CRS)
    p = profile_from_polyline("U", CRS, U_LINE)
    st.save_profile(p)
    st.ensure_interpretation()
    return st, p


def _lengths_ok(st, p):
    """No stored piece of the current version is collapsed (a line shorter than 1 cm along
    the line, a polygon of no area)."""
    for q in st.pieces(st.current_version().id, p.id):
        ss = [s for s, _z in q.vertices]
        if q.kind == "line":
            assert max(ss) - min(ss) >= 0.01, q.vertices
        elif q.kind == "polygon":
            ring = q.vertices
            area = 0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:]))
            assert abs(area) > 1e-4, q.vertices


def test_a_u_shaped_old_line_cut_back_to_its_first_leg(u_line):
    st, p = u_line
    _piece(st, p, [(10.0, 200.0), (20.0, 200.0)], name="first-leg")
    _piece(st, p, [(55.0, 200.0), (65.0, 205.0)], name="second-leg")     # off the new line
    _piece(st, p, [(40.0, 200.0), (60.0, 204.0)], name="round-the-bend")
    _piece(st, p, [(58.0, 199.0)], kind="point", name="point")
    _piece(st, p, [(52.0, 190.0), (58.0, 190.0), (58.0, 195.0), (52.0, 195.0)],
           kind="polygon", name="polygon")
    _piece(st, p, [(80.0, 200.0), (90.0, 200.0)], name="third-leg")      # back over the first
    xy = np.array([[0.0, 0.0], [50.0, 0.0]])
    counts = st.line_cut_counts(p.id, xy)
    assert (counts["removed"], counts["cut"]) == (3, 1)
    done = st.move_profile_line(p.id, xy)
    assert (done["removed"], done["cut"]) == (3, 1)
    now = _now(st, p)
    assert set(now) == {"first-leg", "round-the-bend", "third-leg"}
    [[(a, _za), (b, zb)]] = now["round-the-bend"]
    assert (a, b) == (40.0, pytest.approx(50.0)) and zb == pytest.approx(202.0)
    assert [s for s, _z in now["third-leg"][0]] == pytest.approx([40.0, 30.0])
    _lengths_ok(st, p)


def test_a_reference_height_on_a_u_shaped_line_keeps_the_shift(u_line):
    st, p = u_line
    profile = st.profile(p.id)
    profile.metadata["reference_height"] = {"s": 60.0, "z": 50.0}
    st.save_profile(profile)

    def local_line(prof, _sets, _datasets):             # sloping 0.1 m/m along the line
        s = np.linspace(0.0, prof.chainage.length, 13)
        return s, -0.1 * s

    st.move_profile_line(p.id, np.array([[0.0, 0.0], [50.0, 0.0]]), local_line=local_line)
    ref = st.profile(p.id).metadata["reference_height"]
    assert ref["s"] == pytest.approx(50.0)
    assert ref["z"] - (-0.1 * ref["s"]) == pytest.approx(50.0 - (-6.0))   # shift 56 kept


def test_moving_a_reference_height_needs_the_surface_without_heights(u_line):
    st, p = u_line
    profile = st.profile(p.id)
    profile.metadata["reference_height"] = {"s": 60.0, "z": 50.0}
    st.save_profile(profile)
    with pytest.raises(ValueError, match="reference height"):
        st.move_profile_line(p.id, np.array([[0.0, 0.0], [50.0, 0.0]]))
    assert np.allclose(st.profile(p.id).xy, U_LINE)        # nothing written


def test_an_s_shaped_old_line_leaves_no_collapsed_piece(tmp_path):
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "s.gpkg", CRS)
    p = profile_from_polyline("S", CRS, np.array([[0.0, 0.0], [40.0, 0.0], [40.0, 10.0],
                                                  [80.0, 10.0]]))
    st.save_profile(p)
    st.ensure_interpretation()
    _piece(st, p, [(10.0, 200.0), (20.0, 200.0)], name="first")
    _piece(st, p, [(42.0, 200.0), (48.0, 203.0)], name="across")         # on the step
    _piece(st, p, [(60.0, 200.0), (70.0, 200.0)], name="last")
    xy = np.array([[0.0, 0.0], [80.0, 0.0]])
    assert st.line_cut_counts(p.id, xy)["removed"] == 1
    st.move_profile_line(p.id, xy)
    now = _now(st, p)
    assert set(now) == {"first", "last"}
    assert [s for s, _z in now["last"][0]] == pytest.approx([50.0, 60.0])
    _lengths_ok(st, p)


def test_a_cut_that_would_leave_under_a_centimetre_removes_the_piece(line):
    st, p = line
    _piece(st, p, [(79.996, 200.0), (85.0, 200.0)], name="4mm")
    xy = np.array([[0.0, 0.0], [80.0, 0.0]])
    assert st.line_cut_counts(p.id, xy)["removed"] == 1
    st.move_profile_line(p.id, xy)
    assert _now(st, p) == {}


# -- fix round 3: millimetres are the same end; a step the line does not run along ------------
@pytest.mark.parametrize("xy", [[[0.0, 0.0], [99.997, 0.0]], [[0.0, 0.0], [99.991, 0.0]],
                                [[0.004, 0.0], [100.0, 0.0]], [[0.009, 0.0], [100.0, 0.0]]],
                         ids=["3mm-end", "9mm-end", "4mm-start", "9mm-start"])
def test_a_line_a_few_millimetres_shorter_is_the_same_line(line, xy):
    from groundwork_geophysics.core.field_notes import FieldNote
    st, p = line
    _piece(st, p, [(100.0, 199.0)], kind="point", name="end-point")
    _piece(st, p, [(0.0, 199.0)], kind="point", name="start-point")
    _piece(st, p, [(90.0, 200.0), (100.0, 201.0)], name="to-the-end")
    _piece(st, p, [(0.0, 200.0), (10.0, 201.0)], name="from-the-start")
    _piece(st, p, [(95.0, 190.0), (100.0, 190.0), (100.0, 195.0), (95.0, 195.0)],
           kind="polygon", name="polygon")
    st.save_field_note(FieldNote("at-end", p.id, 100.0, None, "well"))
    st.save_field_note(FieldNote("stretch", p.id, 0.0, 100.0, "fence"))
    xy = np.array(xy)
    assert st.line_cut_counts(p.id, xy) == {"removed": 0, "cut": 0, "notes_beyond": 0}
    counts = st.move_profile_line(p.id, xy)
    assert "removed" not in counts and "cut" not in counts
    now = _now(st, p)
    assert set(now) == {"end-point", "start-point", "to-the-end", "from-the-start",
                        "polygon"}
    length = st.profile(p.id).chainage.length
    for vertices in [v for vs in now.values() for v in vs]:
        assert all(-1e-9 <= s <= length + 1e-9 for s, _z in vertices)
    assert len(now["to-the-end"][0]) == 2 and len(now["polygon"][0]) == 5
    for n in st.field_notes(p.id):
        assert -1e-9 <= n.s_from <= length + 1e-9
        assert n.s_to is None or n.s_to <= length + 1e-9


def test_two_centimetres_shorter_is_a_real_cut(line):
    st, p = line
    _piece(st, p, [(100.0, 199.0)], kind="point", name="end-point")
    _piece(st, p, [(90.0, 200.0), (100.0, 201.0)], name="to-the-end")
    xy = np.array([[0.0, 0.0], [99.98, 0.0]])
    counts = st.line_cut_counts(p.id, xy)
    assert (counts["removed"], counts["cut"]) == (1, 1)


def test_a_step_in_the_middle_is_mapped_as_before(tmp_path):
    """The limit, as ruled: a stretch of the old line in the middle that the new line does
    not run along (the step of an S) is not cut; a piece over it is squeezed onto one place,
    as before (here two of its points come to lie on 40 m). Only a piece that would collapse
    below 1 cm is deleted (``test_an_s_shaped_old_line_leaves_no_collapsed_piece``)."""
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "step.gpkg", CRS)
    p = profile_from_polyline("S", CRS, np.array([[0.0, 0.0], [40.0, 0.0], [40.0, 10.0],
                                                  [80.0, 10.0]]))
    st.save_profile(p)
    st.ensure_interpretation()
    _piece(st, p, [(35.0, 200.0), (42.0, 201.0), (48.0, 205.0), (55.0, 206.0)],
           name="over-the-step")
    xy = np.array([[0.0, 0.0], [80.0, 0.0]])
    assert st.line_cut_counts(p.id, xy) == {"removed": 0, "cut": 0, "notes_beyond": 0}
    st.move_profile_line(p.id, xy)
    [vertices] = _now(st, p)["over-the-step"]
    assert [s for s, _z in vertices] == pytest.approx([35.0, 40.0, 40.0, 45.0])


def _dense(points, step):
    """The polyline through ``points`` with a vertex every ``step`` metres."""
    out = [np.asarray(points[0], float)]
    for a, b in zip(points[:-1], points[1:]):
        a, b = np.asarray(a, float), np.asarray(b, float)
        n = max(1, int(np.ceil(np.hypot(*(b - a)) / step)))
        out += [a + (b - a) * k / n for k in range(1, n + 1)]
    return np.array(out)


def _moved(tmp_path, name, old_xy, new_xy, pieces):
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / f"{name}.gpkg", CRS)
    p = profile_from_polyline(name, CRS, old_xy)
    st.save_profile(p)
    st.ensure_interpretation()
    for kind, vertices, label in pieces:
        _piece(st, p, vertices, kind=kind, name=label)
    counts = st.line_cut_counts(p.id, np.asarray(new_xy, float))
    st.move_profile_line(p.id, np.asarray(new_xy, float))
    return counts, _now(st, p)


def test_a_densely_digitised_line_turned_keeps_everything(tmp_path):
    pieces = [("line", [(2.0, 200.0), (6.0, 201.0)], "line"),
              ("point", [(8.0, 199.0)], "point")]
    new = [[0.0, 0.0], [5.0, 5.0]]
    dense_counts, dense = _moved(tmp_path, "dense", _dense([[0, 0], [10, 0]], 0.012), new,
                                 pieces)
    plain_counts, plain = _moved(tmp_path, "plain", np.array([[0.0, 0.0], [10.0, 0.0]]),
                                 new, pieces)
    assert dense_counts == plain_counts == {"removed": 0, "cut": 0, "notes_beyond": 0}
    assert set(dense) == set(plain) == {"line", "point"}
    for name in plain:
        assert np.allclose(np.asarray(dense[name][0]), np.asarray(plain[name][0]), atol=0.01)


def test_a_dense_arc_moved_to_its_chord_keeps_a_long_piece_whole(tmp_path):
    t = np.linspace(0.0, np.pi, 400)
    arc = np.column_stack([50.0 - 50.0 * np.cos(t), 10.0 * np.sin(t)])
    length = float(np.sum(np.hypot(*np.diff(arc, axis=0).T)))
    counts, now = _moved(tmp_path, "arc", arc, [[0.0, 0.0], [100.0, 0.0]],
                         [("line", [(5.0, 200.0), (length - 5.0, 200.0)], "long")])
    assert (counts["removed"], counts["cut"]) == (0, 0)
    assert len(now["long"]) == 1


@pytest.mark.parametrize("new", [[[0.0, 0.0], [5.0, 5.0]], [[0.0, 0.0], [8.0, 0.0]],
                                 [[10.0, 0.0], [0.0, 0.0]], [[2.0, 1.0], [9.0, -1.0]]],
                         ids=["turned", "shorter", "reversed", "shifted"])
def test_the_result_does_not_depend_on_how_densely_the_line_was_digitised(tmp_path, new):
    pieces = [("line", [(1.0, 200.0), (9.5, 202.0)], "line"),
              ("point", [(9.0, 199.0)], "point"),
              ("polygon", [(3.0, 190.0), (6.0, 190.0), (6.0, 195.0), (3.0, 195.0)], "poly")]
    old = [[0.0, 0.0], [10.0, 0.0]]
    a_counts, a = _moved(tmp_path, "dense", _dense(old, 0.012), new, pieces)
    b_counts, b = _moved(tmp_path, "plain", np.array(old), new, pieces)
    assert a_counts == b_counts and set(a) == set(b)
    for name in b:
        assert len(a[name]) == len(b[name])
        for va, vb in zip(a[name], b[name]):
            assert len(va) == len(vb)
            assert np.allclose(np.asarray(va), np.asarray(vb), atol=0.01)


# -- fix round 5: field notes keep their real place --------------------------------------------
def _note(st, p, note_id, s_from, s_to=None):
    from groundwork_geophysics.core.field_notes import FieldNote
    st.save_field_note(FieldNote(note_id, p.id, s_from, s_to, note_id))


def _notes(st, p):
    return {n.id: (n.s_from, n.s_to) for n in st.field_notes(p.id)}


def test_a_note_beyond_the_new_end_keeps_its_distance_beyond_it(line):
    st, p = line
    _note(st, p, "one-place", 90.0)
    _note(st, p, "over-the-end", 70.0, 90.0)
    _note(st, p, "inside", 10.0, 20.0)
    xy = np.array([[0.0, 0.0], [80.0, 0.0]])
    assert st.line_cut_counts(p.id, xy)["notes_beyond"] == 1      # only the one wholly past
    st.move_profile_line(p.id, xy)
    notes = _notes(st, p)
    assert notes["one-place"][0] == pytest.approx(90.0)          # 10 m past the new end
    assert notes["over-the-end"] == (pytest.approx(70.0), pytest.approx(90.0))
    assert notes["inside"] == (10.0, 20.0)


def test_a_note_over_both_ends_keeps_both_ends(line):
    st, p = line
    _note(st, p, "both", 5.0, 95.0)
    xy = np.array([[10.0, 0.0], [90.0, 0.0]])
    assert st.line_cut_counts(p.id, xy)["notes_beyond"] == 0
    st.move_profile_line(p.id, xy)
    assert _notes(st, p)["both"] == (pytest.approx(-5.0), pytest.approx(85.0))


def test_a_note_past_the_old_end_stays_where_it_is(line):
    st, p = line
    _note(st, p, "past", 105.0)
    xy = np.array([[0.0, 0.0], [80.0, 0.0]])
    assert st.line_cut_counts(p.id, xy)["notes_beyond"] == 0      # it was not shown before
    st.move_profile_line(p.id, xy)
    assert _notes(st, p)["past"][0] == pytest.approx(105.0)


def test_a_note_is_where_it_was_after_a_move_there_and_back(line):
    st, p = line
    _note(st, p, "one-place", 90.0)
    _note(st, p, "stretch", 75.0, 95.0)
    _note(st, p, "start", 2.0)
    st.move_profile_line(p.id, np.array([[5.0, 0.0], [80.0, 0.0]]))
    st.move_profile_line(p.id, np.array([[0.0, 0.0], [100.0, 0.0]]))
    notes = _notes(st, p)
    assert notes["one-place"][0] == pytest.approx(90.0, abs=0.01)
    assert notes["stretch"] == (pytest.approx(75.0, abs=0.01), pytest.approx(95.0, abs=0.01))
    assert notes["start"][0] == pytest.approx(2.0, abs=0.01)


def test_notes_on_the_profile_are_the_shown_part_only():
    from groundwork_geophysics.core.field_notes import FieldNote, on_profile
    notes = [FieldNote("past", "p", 105.0, None, "a"),
             FieldNote("over", "p", 90.0, 110.0, "b"),
             FieldNote("before", "p", -20.0, -5.0, "c"),
             FieldNote("inside", "p", 10.0, None, "d")]
    shown = {n.id: (n.s_from, n.s_to) for n in on_profile(notes, 100.0)}
    assert shown == {"over": (90.0, 100.0), "inside": (10.0, None)}
    assert notes[1].s_to == 110.0                       # the stored note is untouched


# -- fix round 6: notes on any new line, always finite ------------------------------------------
def test_a_new_line_wholly_beyond_the_old_keeps_the_notes_finite(line):
    st, p = line
    _note(st, p, "one-place", 50.0)
    _note(st, p, "stretch", 20.0, 80.0)
    xy = np.array([[200.0, 0.0], [300.0, 0.0]])
    st.move_profile_line(p.id, xy)
    notes = _notes(st, p)
    assert notes["one-place"][0] == pytest.approx(-150.0)        # its real place
    assert notes["stretch"] == (pytest.approx(-180.0), pytest.approx(-120.0))
    st.move_profile_line(p.id, np.array([[0.0, 0.0], [100.0, 0.0]]))
    notes = _notes(st, p)
    assert notes["one-place"][0] == pytest.approx(50.0, abs=0.01)
    assert notes["stretch"] == (pytest.approx(20.0, abs=0.01), pytest.approx(80.0, abs=0.01))


def test_a_reversed_shorter_line_keeps_a_note_at_its_real_place(line):
    st, p = line
    _note(st, p, "past-the-old-start-side", 90.0)
    st.move_profile_line(p.id, np.array([[80.0, 0.0], [0.0, 0.0]]))
    assert _notes(st, p)["past-the-old-start-side"][0] == pytest.approx(-10.0)


def test_a_turned_line_keeps_a_note_beyond_finite_and_beyond(line):
    """The stated limit: on a turned line a note beyond the end is measured along the new end's
    direction, so it is not exactly where it was on a move back."""
    st, p = line
    _note(st, p, "beyond", 95.0)
    st.move_profile_line(p.id, np.array([[0.0, 0.0], [80.0, 20.0]]))
    length = st.profile(p.id).chainage.length
    [(s_from, _s_to)] = _notes(st, p).values()
    assert np.isfinite(s_from) and s_from > length
    assert s_from == pytest.approx(length + (15.0 * 80.0 - 20.0 * 20.0) / length, abs=1e-6)


def test_a_non_finite_note_place_is_never_written(line, monkeypatch):
    from groundwork_geophysics.store import gpkg_store
    st, p = line
    _note(st, p, "one-place", 50.0)
    monkeypatch.setattr(gpkg_store.LineMap, "carry", lambda self, s: float("-inf"))
    with pytest.raises(ValueError):
        st.move_profile_line(p.id, np.array([[0.0, 0.0], [80.0, 0.0]]))
    monkeypatch.undo()
    assert _notes(st, p)["one-place"] == (50.0, None)
    assert np.allclose(st.profile(p.id).xy, [[0.0, 0.0], [100.0, 0.0]])


def test_notes_switched_off_are_not_counted(line):
    from groundwork_geophysics.core.field_notes import FieldNote
    st, p = line
    st.save_field_note(FieldNote("off", p.id, 90.0, None, "x", shown=False))
    _note(st, p, "on", 92.0)
    counts = st.line_cut_counts(p.id, np.array([[0.0, 0.0], [80.0, 0.0]]))
    assert counts["notes_beyond"] == 1


def test_a_stretch_touching_an_end_only_is_not_on_the_profile():
    from groundwork_geophysics.core.field_notes import FieldNote, on_profile
    notes = [FieldNote("touch-start", "p", -20.0, 0.0, "a"),
             FieldNote("touch-end", "p", 100.0, 130.0, "b"),
             FieldNote("point-at-end", "p", 100.0, None, "c"),
             FieldNote("tiny-inside", "p", 50.0, 50.004, "d")]
    assert [n.id for n in on_profile(notes, 100.0)] == ["point-at-end", "tiny-inside"]


@pytest.mark.parametrize("place, away", [(-4.0, [[200.0, 0.0], [300.0, 0.0]]),
                                         (105.0, [[-300.0, 0.0], [-200.0, 0.0]])],
                         ids=["before-the-start", "past-the-end"])
def test_a_note_beyond_the_far_end_comes_back_to_its_place(line, place, away):
    """A note kept beyond one end, the line moved wholly beyond the OTHER side and back: its
    map point lies past the new line's far end and is measured there, never projected onto
    it."""
    st, p = line
    _note(st, p, "kept", place)
    st.move_profile_line(p.id, np.array(away))
    there = _notes(st, p)["kept"][0]
    length = st.profile(p.id).chainage.length
    assert there < 0.0 or there > length                     # beyond, finite
    st.move_profile_line(p.id, np.array([[0.0, 0.0], [100.0, 0.0]]))
    assert _notes(st, p)["kept"][0] == pytest.approx(place, abs=0.01)

