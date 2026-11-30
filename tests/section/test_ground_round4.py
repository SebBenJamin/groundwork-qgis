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
