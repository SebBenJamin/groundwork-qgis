"""Round 4 of the interpretation on a changing ground (``task-11-review-4.md``): each test
names the item it closes."""
from dataclasses import replace

import numpy as np
import pytest
from test_ground_changed import _changed, _draw, _give, _pieces, _sounding, _take
from test_ground_changed import drawn  # noqa: F401  (the fixture)


def _z(st, pid):
    return {round(q.vertices[0][0]): q.vertices[0][1] for q in _pieces(st, pid)}


# -- I-1: a moved line takes the remembered ground along ------------------------------------
def test_i1_a_line_move_takes_the_remembered_ground_along(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    source.points = [_sounding(20.0, 213.0), _sounding(60.0, 217.0)]
    dock.provider.notify_changed()
    dock._refresh_now()
    _draw(ctl, [(30.0, 210.0), (40.0, 210.0)])
    st.move_profile_line(p.id, np.array([[-10.0, 0.0], [100.0, 0.0]]))   # 10 m longer
    ctl.undo.clear()                                    # as the properties dialog does
    source.points = [replace(q, s=q.s + 10.0) for q in source.points]     # map points
    dock.provider.notify_changed()
    dock._refresh_now()
    assert _z(st, p.id) == {40: 210.0}
    assert dock.provider.ground_change(p.id) is None
    assert "ground line changed" not in dock.info_text()
    ctl.refresh_ground()
    assert not ctl.buttons["follow_ground"].isEnabled()
    assert ctl.follow_ground() == 0 and _z(st, p.id) == {40: 210.0}
    ground = dock.provider.interp_ground(p.id)
    assert np.interp(70.0, *ground) == pytest.approx(217.0)


def test_i1_a_reversed_line_keeps_the_remembered_ground_in_order():
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.store.gpkg_store import _remapped_ground
    old = profile_from_polyline("A", "EPSG:25832", np.array([[0.0, 0.0], [100.0, 0.0]]))
    new = profile_from_polyline("A", "EPSG:25832", np.array([[100.0, 0.0], [0.0, 0.0]]))
    rec = _remapped_ground({"s": [0.0, 20.0, 100.0], "z": [1.0, 2.0, 3.0]},
                           old.chainage, new.chainage)
    assert rec == {"s": [0.0, 80.0, 100.0], "z": [3.0, 2.0, 1.0]}


# -- I-2: an undo or redo that cannot be written clears the whole stack ----------------------
def test_i2_a_failed_redo_applies_nothing_after_it(drawn, monkeypatch, qgis_app):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    source.points = [replace(q, z_top=215.0) for q in source.points]
    dock.provider.notify_changed()
    dock._refresh_now()
    ctl.follow_ground()
    _draw(ctl, [(40.0, 200.0), (45.0, 200.0)])
    stack = ctl.undo.stack
    stack.undo()
    stack.undo()                                          # Follow undone: 205 m, 213 m
    ground = st.profile(p.id).metadata["interp_ground"]
    assert _z(st, p.id) == {20: 205.0}

    def broken(*_a, **_k):
        raise RuntimeError("attempt to write a readonly database")
    monkeypatch.setattr(st, "_tx", broken)
    stack.redo()                                          # cannot be written
    monkeypatch.undo()
    stack.redo()                                          # writable again: applies nothing
    qgis_app.processEvents()
    assert _z(st, p.id) == {20: 205.0}
    assert st.profile(p.id).metadata["interp_ground"] == ground
    assert dock.provider.ground_change(p.id) == pytest.approx(2.0)
    assert not stack.canRedo() and not stack.canUndo() and stack.count() == 0


# -- M-1: a pick drawn in depth settles onto the ground the profile has now ------------------
def test_m1_a_depth_pick_never_inherits_a_difference_it_was_not_drawn_on(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    ctl.delete_piece(_pieces(st, p.id)[0])               # the remembered ground stays
    kept = _take(dock, source)
    _draw(ctl, [(30.0, -3.0), (35.0, -3.0)])             # 3 m below the flat line
    _give(dock, source, [replace(q, z_top=215.0) for q in kept])
    assert _z(st, p.id) == {30: pytest.approx(212.0)}    # 3 m below, not 5
    assert dock.provider.ground_change(p.id) is None


def test_m1_the_note_is_about_the_picks_at_elevations_only(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    source.points.append(_sounding(90.0, 213.0))
    dock.provider.notify_changed()
    _draw(ctl, [(10.0, 205.0), (20.0, 205.0)])           # at elevations, 10-20 m
    kept = _take(dock, source)
    ctl.ask_ground = lambda change: "keep"
    _draw(ctl, [(80.0, -3.0), (85.0, -3.0)])             # in depth, far from it
    _give(dock, source, [replace(q, z_top=215.0) for q in kept])
    z = _z(st, p.id)
    assert z[10] == 205.0 and z[80] == pytest.approx(212.0)
    assert dock.provider.ground_change(p.id) == pytest.approx(2.0)   # about the 10-20 m one
    ctl.follow_ground()
    z = _z(st, p.id)
    assert z[10] == pytest.approx(207.0) and z[80] == pytest.approx(212.0)


# -- M-2: guards for a version frozen before this build --------------------------------------
def _start(dock, vid):
    vb = dock.interp.versions
    vb.refresh()
    vb.combo.setCurrentIndex(vb.combo.findData(vid))
    vb.ask_restore = lambda: "replace"
    vb.start_from()


def _older_project_frozen(st, p, z):
    """An older project's piece at ``z`` (no remembered ground), frozen as it froze then."""
    from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
    st.ensure_interpretation()
    v = st.current_version().id
    f = InterpFeature(new_id(), v, type="clay", name="A")
    st.save_feature(f)
    st.save_piece(InterpPiece(new_id(), v, f.id, p.id, "line", [(20.0, z), (25.0, z)]))
    return st.freeze_current("old")


def test_m2_an_old_piece_above_the_local_line_is_restored_at_elevations(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    kept = _take(dock, source)
    frozen = _older_project_frozen(st, p, 205.0)             # cannot be in depth
    _start(dock, frozen.id)
    assert st.profile(p.id).metadata.get("local_piece_ids") is None
    _give(dock, source, kept)
    assert _z(st, p.id) == {20: 205.0}


def test_m2_an_old_piece_below_the_local_line_is_restored_in_depth(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    kept = _take(dock, source)
    frozen = _older_project_frozen(st, p, -3.0)
    _start(dock, frozen.id)
    _give(dock, source, kept)
    assert _z(st, p.id) == {20: pytest.approx(210.0)}


def test_m2_a_missing_layer_is_not_no_heights(drawn):  # noqa: F811
    st, p, dock, source, told = drawn
    _take(dock, source)
    frozen = _older_project_frozen(st, p, -3.0)
    dock.provider.height_layers = lambda: ["pts", "tbl"]       # the soundings give heights
    dock.provider.skipped_layers = lambda: {"pts"}             # the soundings layer is gone
    _start(dock, frozen.id)
    assert st.profile(p.id).metadata.get("local_piece_ids") is None
    assert told[-1] == ("The interpretation on G is kept at its elevations: a layer or file "
                        "that may give heights is missing just now.")


# -- M-4: R5 leftovers -----------------------------------------------------------------------
class _Bar:
    def __init__(self):
        self.pushed = []

    def pushWarning(self, title, text):
        self.pushed.append(("warning", text))

    def pushSuccess(self, title, text):
        self.pushed.append(("success", text))


def test_m4_a_failure_shows_as_a_warning(drawn, monkeypatch):  # noqa: F811
    import qgis.utils
    from groundwork_geophysics.section.interp_controller import GROUND_FAILED, KEPT
    _st, _p, dock, _source, _told = drawn
    bar = _Bar()
    monkeypatch.setattr(qgis.utils, "iface", type("I", (), {"messageBar": lambda self: bar})())
    ctl = dock.interp
    ctl._notify(GROUND_FAILED.format(error="disk full"))
    ctl._notify(KEPT)
    assert [k for k, _t in bar.pushed] == ["warning", "success"]


def test_m4_a_delete_that_cannot_read_the_store_raises_nothing(drawn, monkeypatch):  # noqa: F811
    st, p, dock, _source, told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    piece = _pieces(st, p.id)[0]

    def broken(*_a, **_k):
        raise OSError("disk gone")
    monkeypatch.setattr(st, "features", broken)
    ctl.delete_piece(piece)
    monkeypatch.undo()
    assert len(_pieces(st, p.id)) == 1 and "disk gone" in told[-1]


def test_m4_a_failed_remembering_says_so(tmp_path, make_dock, store_with_model, monkeypatch):
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
    st, p, _ = store_with_model
    st.ensure_interpretation()
    v = st.current_version().id
    f = InterpFeature(new_id(), v, type="clay", name="A")
    st.save_feature(f)
    st.save_piece(InterpPiece(new_id(), v, f.id, p.id, "line", [(10.0, 98.0), (20.0, 98.0)]))
    dock = make_dock(st)
    dock.provider.context_source = lambda profile: ContextItems()

    def broken(*_a, **_k):
        raise RuntimeError("attempt to write a readonly database")
    monkeypatch.setattr(st, "_tx", broken)
    dock.open_profile(p.id)
    assert "readonly" in dock.readout.text() and "Nothing was changed" in dock.readout.text()


def test_m4_a_reference_height_redo_puts_back_its_snapshot(drawn, monkeypatch):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _take(dock, source)
    _draw(ctl, [(20.0, -3.0), (25.0, -3.0)])
    dock.set_reference_height(20.0, 50.0)
    assert _z(st, p.id) == {20: pytest.approx(47.0)}
    stack = ctl.undo.stack
    stack.undo()
    monkeypatch.setattr(dock.provider, "set_reference_height",
                        lambda *a: pytest.fail("worked out again"))
    stack.redo()
    assert _z(st, p.id) == {20: pytest.approx(47.0)}
    assert st.profile(p.id).metadata["reference_height"] == {"s": 20.0, "z": 50.0}


def test_m4_freeze_then_a_failed_restore_says_what_happened(drawn, monkeypatch):  # noqa: F811
    st, p, dock, _source, told = drawn
    ctl, vb = dock.interp, dock.interp.versions
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    vb.ask_name = lambda title: "R1"
    vb.freeze()
    frozen = next(v for v in st.versions() if v.frozen)
    vb.combo.setCurrentIndex(vb.combo.findData(frozen.id))
    vb.ask_restore = lambda: "freeze"
    vb.ask_name = lambda title: "Before"
    real = st.restore_from

    def failing(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(st, "restore_from", failing)
    vb.start_from()                                            # raises nothing
    monkeypatch.setattr(st, "restore_from", real)
    assert told[-1].startswith("The current interpretation was frozen as “Before”")
    assert len([v for v in st.versions() if v.frozen]) == 2
