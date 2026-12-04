"""Round 3 of the interpretation on a changing ground: nothing the user drew moves as a side
effect, and every correction is one undoable step that puts back exactly what was there.

Each test names the finding of ``task-11-review-3.md`` it closes."""
from dataclasses import replace

import numpy as np
import pytest
from test_ground_changed import NOTE, _changed, _draw, _give, _pieces, _sounding, _take
from test_ground_changed import drawn  # noqa: F401  (the fixture)

from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id


def _z(st, pid):
    return {round(q.vertices[0][0]): q.vertices[0][1] for q in _pieces(st, pid)}


def _meta(st, pid, *keys):
    meta = st.profile(pid).metadata
    return {k: meta.get(k) for k in keys}


def _old_frozen(st, name="old"):
    """A version frozen as a build before this one did: no record of its ground."""
    return st.freeze_current(name)


# -- R1: the profile-wide flag is legacy only ------------------------------------------------
def test_c1_a_version_frozen_before_this_build_keeps_depth_picks_waiting(drawn):  # noqa: F811
    # C1 (i): a profile that never had heights; Start from This Version used to drop the
    # flag, and the depth picks (-3 m) were then taken as elevations when heights arrived
    st, p, dock, source, _told = drawn
    ctl, vb = dock.interp, dock.interp.versions
    kept = _take(dock, source)
    _draw(ctl, [(20.0, -3.0), (25.0, -3.0)])
    frozen = _old_frozen(st)
    vb.refresh()
    vb.combo.setCurrentIndex(vb.combo.findData(frozen.id))
    vb.ask_restore = lambda: "replace"
    vb.start_from()
    [piece] = _pieces(st, p.id)
    assert st.profile(p.id).metadata.get("local_piece_ids") == [piece.id]
    _give(dock, source, kept)
    assert _z(st, p.id)[20] == pytest.approx(213.0 - 3.0)        # settled, once
    assert dock.provider.ground_change(p.id) is None


def test_c1_a_lost_ground_and_an_old_version_never_lift_stored_picks(drawn):  # noqa: F811
    # C1 (ii): the restored profile lost its remembered ground; the next draw marked the whole
    # profile and every pick stored at elevations was lifted by the whole height (205 -> 418)
    st, p, dock, source, _told = drawn
    ctl, vb = dock.interp, dock.interp.versions
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    frozen = _old_frozen(st)
    kept = _take(dock, source)
    vb.refresh()
    vb.combo.setCurrentIndex(vb.combo.findData(frozen.id))
    vb.ask_restore = lambda: "replace"
    vb.start_from()
    assert "interp_ground" in st.profile(p.id).metadata          # the present one stays
    ctl.ask_ground = lambda change: "keep"
    _draw(ctl, [(40.0, -2.0), (42.0, -2.0)])                     # in depth
    _give(dock, source, kept)
    z = _z(st, p.id)
    assert z[20] == pytest.approx(205.0)
    assert z[40] == pytest.approx(213.0 - 2.0)


def test_an_older_project_that_lost_its_heights_lifts_no_stored_pick(drawn):  # noqa: F811
    # the older-project case: picks at elevations, no remembered ground, heights lost before
    # the project was opened in this build; the first draw marked the whole profile
    st, p, dock, source, _told = drawn
    st.ensure_interpretation()
    v = st.current_version().id
    f = InterpFeature(new_id(), v, type="clay", name="A")
    st.save_feature(f)
    st.save_piece(InterpPiece(new_id(), v, f.id, p.id, "line", [(20.0, 205.0), (25.0, 205.0)]))
    kept = _take(dock, source)
    assert "interp_ground" not in st.profile(p.id).metadata
    _draw(dock.interp, [(40.0, -2.0), (42.0, -2.0)])
    assert "local_pieces" not in st.profile(p.id).metadata
    _give(dock, source, kept)
    z = _z(st, p.id)
    assert z[20] == pytest.approx(205.0) and z[40] == pytest.approx(211.0)


def test_an_older_store_flag_becomes_the_list_of_its_pieces(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    _take(dock, source)
    st.ensure_interpretation()
    v = st.current_version().id
    f = InterpFeature(new_id(), v, type="clay", name="A")
    st.save_feature(f)
    piece = InterpPiece(new_id(), v, f.id, p.id, "line", [(20.0, -3.0), (25.0, -3.0)])
    st.save_piece(piece)
    profile = st.profile(p.id)
    profile.metadata["local_pieces"] = True                       # as 0.16 wrote it
    st.save_profile(profile)
    dock.open_profile(p.id)
    assert _meta(st, p.id, "local_pieces", "local_piece_ids") == {
        "local_pieces": None, "local_piece_ids": [piece.id]}


# -- R1 / found on the way: a referenced local section has no real heights -------------------
def test_a_piece_drawn_on_a_referenced_local_section_settles_without_a_question(drawn):  # noqa: F811,E501
    # the referenced flat line was taken for a real ground: remembered, the piece then kept
    # its referenced height and the note asked about a change of 42 m
    st, p, dock, source, _told = drawn
    kept = _take(dock, source)
    dock.set_reference_height(20.0, 57.5)
    _draw(dock.interp, [(20.0, 54.5), (25.0, 54.5)])             # 3 m below the surface
    assert "interp_ground" not in st.profile(p.id).metadata
    _give(dock, source, kept)
    assert _z(st, p.id)[20] == pytest.approx(213.0 - 3.0)
    assert dock.provider.ground_change(p.id) is None


# -- R2: marks travel with copies ------------------------------------------------------------
def test_i1_freeze_and_start_carry_the_marks_and_the_ground(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl, vb = dock.interp, dock.interp.versions
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    ground = st.profile(p.id).metadata["interp_ground"]
    kept = _take(dock, source)
    ctl.ask_ground = lambda change: "keep"
    _draw(ctl, [(40.0, -2.0), (42.0, -2.0)])                     # in depth: listed
    vb.ask_name = lambda title: "R1"
    vb.freeze()
    frozen = next(v for v in st.versions() if v.frozen)
    [rec] = st.frozen_grounds(frozen.id).values()
    depth_copy = next(q for q in st.pieces(frozen.id, p.id) if q.vertices[0][0] == 40.0)
    assert rec == {"ground": ground, "marked": [depth_copy.id], "kept": True, "shift": 0.0}
    assert "interp_ground_versions" not in st.profile(p.id).metadata      # R6
    ctl.delete_piece(_pieces(st, p.id)[1])
    vb.refresh()
    vb.combo.setCurrentIndex(vb.combo.findData(frozen.id))
    vb.ask_restore = lambda: "replace"
    vb.start_from()
    restored = next(q for q in _pieces(st, p.id) if q.vertices[0][0] == 40.0)
    meta = _meta(st, p.id, "interp_ground", "local_piece_ids", "kept_local")
    assert meta == {"interp_ground": ground, "local_piece_ids": [restored.id],
                    "kept_local": True}
    _give(dock, source, kept)
    z = _z(st, p.id)
    assert z[20] == pytest.approx(205.0) and z[40] == pytest.approx(211.0)


def test_a_restored_depth_pick_keeps_its_depth_below_a_moved_reference(drawn):  # noqa: F811
    # found by the model-based test: a pick drawn in depth, frozen, the reference height set
    # since; Start from This Version brought it back at its old local height, 20 m too deep
    st, p, dock, source, _told = drawn
    ctl, vb = dock.interp, dock.interp.versions
    kept = _take(dock, source)
    _draw(ctl, [(20.0, -6.0), (25.0, -6.0)])
    vb.ask_name = lambda title: "R1"
    vb.freeze()
    frozen = next(v for v in st.versions() if v.frozen)
    dock.set_reference_height(21.0, 20.0)
    assert _z(st, p.id)[20] == pytest.approx(14.0)
    vb.combo.setCurrentIndex(vb.combo.findData(frozen.id))
    vb.ask_restore = lambda: "replace"
    vb.start_from()
    assert _z(st, p.id)[20] == pytest.approx(14.0)              # 6 m below it, as frozen
    assert _z(st, p.id) and [v[1] for v in st.pieces(frozen.id, p.id)[0].vertices] == [-6.0,
                                                                                      -6.0]
    _give(dock, source, kept)
    assert _z(st, p.id)[20] == pytest.approx(213.0 - 6.0)


def test_r2_an_old_version_on_a_profile_with_heights_restores_unmarked(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl, vb = dock.interp, dock.interp.versions
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    ground = st.profile(p.id).metadata["interp_ground"]
    frozen = _old_frozen(st)
    _changed(dock, source, 0, 215.0)
    ctl.follow_ground()
    vb.refresh()
    vb.combo.setCurrentIndex(vb.combo.findData(frozen.id))
    vb.ask_restore = lambda: "replace"
    vb.start_from()
    meta = _meta(st, p.id, "interp_ground", "local_piece_ids")
    assert meta["local_piece_ids"] is None
    assert meta["interp_ground"] != ground                       # the present one kept
    assert _z(st, p.id)[20] == 205.0


def test_r6_frozen_grounds_only_for_profiles_with_pieces(drawn):  # noqa: F811
    from groundwork_geophysics.core.model import profile_from_polyline
    st, p, dock, _source, _told = drawn
    other = profile_from_polyline("H", "EPSG:25832", np.array([[0.0, 50.0], [80.0, 50.0]]))
    other.metadata["interp_ground"] = {"s": [0.0, 80.0], "z": [1.0, 1.0]}
    st.save_profile(other)
    _draw(dock.interp, [(20.0, 205.0), (25.0, 205.0)])
    frozen = dock.provider.freeze_interpretation("R1")
    assert set(st.frozen_grounds(frozen.id)) == {p.id}


# -- R3: what is remembered is part of every step --------------------------------------------
def test_i2_undo_and_redo_put_back_the_ground_each_piece_was_drawn_on(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    source.points.append(_sounding(80.0, 213.0))
    dock.provider.notify_changed()
    _draw(ctl, [(10.0, 205.0), (50.0, 205.0)])                   # A on G0
    _changed(dock, source, 0, 214.0)                             # G1, inside A's stretch
    ctl.keep_elevations()
    _changed(dock, source, 2, 213.5)                             # G2 at 80 m: no note
    assert dock.provider.ground_change(p.id) is None
    _draw(ctl, [(70.0, 200.0), (90.0, 200.0)])                   # P on G2
    stack = ctl.undo.stack
    stack.undo()                                                 # P
    stack.undo()                                                 # Keep
    stack.redo()                                                 # Keep
    stack.redo()                                                 # P
    assert dock.provider.ground_change(p.id) is None             # P hangs on G2
    assert "ground line changed" not in dock.info_text()


def test_r3_every_step_puts_back_pieces_and_what_is_remembered_exactly(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    keys = ("interp_ground", "local_pieces", "local_piece_ids", "kept_local")
    seen = []

    def state():
        return ([(q.id, q.vertices) for q in _pieces(st, p.id)], _meta(st, p.id, *keys))
    st.ensure_interpretation()
    seen.append(state())
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    seen.append(state())
    kept = _take(dock, source)
    ctl.ask_ground = lambda change: "keep"
    _draw(ctl, [(40.0, -2.0), (42.0, -2.0)])                     # Keep, then the draw
    seen += [None, state()]
    dock.set_reference_height(30.0, 20.0)
    seen.append(state())
    ctl.delete_piece(_pieces(st, p.id)[0])
    seen.append(state())
    stack = ctl.undo.stack
    assert stack.count() == 5
    for i in range(5, 0, -1):
        stack.undo()
        if seen[i - 1] is not None:
            assert state() == seen[i - 1], i
    for i in range(1, 6):
        stack.redo()
        if seen[i] is not None:
            assert state() == seen[i], i
    _give(dock, source, kept)


# -- R4: no silent drift ---------------------------------------------------------------------
def test_small_changes_add_up_until_the_note_says_so(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    _changed(dock, source, 0, 213.04)
    assert dock.provider.ground_change(p.id) is None
    _draw(ctl, [(30.0, 200.0), (31.0, 200.0)])                   # nothing to decide
    _changed(dock, source, 0, 213.08)                            # 4 cm again
    assert dock.provider.ground_change(p.id) == pytest.approx(0.08)
    assert NOTE.format(x="0.08") in dock.info_text()


def test_a_save_takes_the_current_ground_outside_the_pieces(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    source.points.append(_sounding(90.0, 213.0))
    dock.provider.notify_changed()
    _draw(ctl, [(10.0, 205.0), (30.0, 205.0)])
    _changed(dock, source, 2, 220.0)                             # far beyond the piece
    _draw(ctl, [(85.0, 200.0), (95.0, 200.0)])
    ground = dock.provider.interp_ground(p.id)
    assert np.interp(90.0, *ground) == pytest.approx(220.0)
    assert np.interp(20.0, *ground) == pytest.approx(213.0)


# -- R5: failures leave everything as it was -------------------------------------------------
def test_a_failed_answer_saves_no_piece(drawn, monkeypatch):  # noqa: F811
    st, p, dock, source, told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    _changed(dock, source, 0, 215.0)
    ctl.ask_ground = lambda change: "keep"

    def broken(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(st, "_write_profile", broken)
    assert ctl.decide_ground() is None
    _draw(ctl, [(30.0, 200.0), (35.0, 200.0)])
    monkeypatch.undo()
    assert len(_pieces(st, p.id)) == 1
    assert told[-1].startswith("The interpretation could not be saved: disk full.")
    assert dock.provider.ground_change(p.id) == pytest.approx(2.0)


def test_the_ground_is_asked_again_after_the_attribute_form(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    asked = []
    ctl.ask_ground = lambda change: asked.append(change) or None

    def form(f, s, names):                  # the ground changes while the form is open
        _changed(dock, source, 0, 215.0)
        return f
    ctl.form_factory = form
    _draw(ctl, [(30.0, 200.0), (35.0, 200.0)])
    assert asked and len(_pieces(st, p.id)) == 1


def test_a_failed_draw_raises_nothing_and_leaves_no_step(drawn, monkeypatch):  # noqa: F811
    st, p, dock, _source, told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])

    def broken(*_a, **_k):
        raise RuntimeError("attempt to write a readonly database")
    monkeypatch.setattr(st, "_tx", broken)
    _draw(ctl, [(30.0, 200.0), (35.0, 200.0)])
    monkeypatch.undo()
    assert len(_pieces(st, p.id)) == 1 and ctl.undo.stack.count() == 1
    assert "readonly" in told[-1]


def test_a_failed_undo_clears_the_steps_that_assumed_it(drawn, monkeypatch):  # noqa: F811
    st, p, dock, _source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    _draw(ctl, [(30.0, 200.0), (35.0, 200.0)])

    def broken(*_a, **_k):
        raise RuntimeError("attempt to write a readonly database")
    monkeypatch.setattr(st, "_tx", broken)
    ctl.undo.stack.undo()
    monkeypatch.undo()
    assert len(_pieces(st, p.id)) == 2
    assert ctl.undo.stack.count() == 0


def test_a_failed_start_from_this_version_changes_nothing(drawn, monkeypatch):  # noqa: F811
    st, p, dock, source, told = drawn
    ctl, vb = dock.interp, dock.interp.versions
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    vb.ask_name = lambda title: "R1"
    vb.freeze()
    frozen = next(v for v in st.versions() if v.frozen)
    _draw(ctl, [(30.0, 200.0), (35.0, 200.0)])
    before = ([(q.id, q.vertices) for q in _pieces(st, p.id)], st.profile(p.id).metadata)
    real = st._write_profile

    def broken(ds, profile):
        raise OSError("disk full")
    monkeypatch.setattr(st, "_write_profile", broken)
    vb.combo.setCurrentIndex(vb.combo.findData(frozen.id))
    vb.ask_restore = lambda: "replace"
    vb.start_from()                                              # raises nothing
    monkeypatch.setattr(st, "_write_profile", real)
    assert ([(q.id, q.vertices) for q in _pieces(st, p.id)],
            st.profile(p.id).metadata) == before
    assert told[-1].startswith("The version could not be restored: disk full.")


# -- the pure helpers ------------------------------------------------------------------------
def test_agreed_ground_keeps_the_remembered_line_inside_the_stretch():
    from groundwork_geophysics.section.topography import agreed_ground
    old = {"s": [0.0, 50.0, 100.0], "z": [10.0, 12.0, 10.0]}
    line = (np.array([0.0, 100.0]), np.array([11.0, 11.0]))
    rec = agreed_ground(old, line, (20.0, 60.0))
    s, z = np.array(rec["s"]), np.array(rec["z"])
    assert list(s) == sorted(s)
    assert np.interp([20.0, 50.0, 60.0], s, z) == pytest.approx([10.8, 12.0, 11.6])
    assert np.interp([0.0, 100.0], s, z) == pytest.approx([11.0, 11.0])
    assert np.interp([19.99, 60.01], s, z) == pytest.approx([11.0, 11.0])   # meet at once
    assert agreed_ground(old, line, None) == {"s": [0.0, 100.0], "z": [11.0, 11.0]}
    assert agreed_ground(None, line, (20.0, 60.0)) == {"s": [0.0, 100.0], "z": [11.0, 11.0]}
    one = agreed_ground(old, line, (50.0, 50.0))
    assert one["s"] == [0.0, 49.99, 50.0, 50.01, 100.0]
    assert one["z"] == [11.0, 11.0, 12.0, 11.0, 11.0]


def test_ground_state_reads_an_older_flag_as_the_list_of_pieces():
    from groundwork_geophysics.section.topography import ground_state, put_ground_state
    meta = {"local_pieces": True, "local_piece_ids": ["b"], "kept_local": False, "x": 1}
    state = ground_state(meta, ["a", "b", "c"])
    assert state == {"interp_ground": None, "local_pieces": None,
                     "local_piece_ids": ["a", "b", "c"], "kept_local": None}
    put_ground_state(meta, state)
    assert meta == {"local_piece_ids": ["a", "b", "c"], "x": 1}
