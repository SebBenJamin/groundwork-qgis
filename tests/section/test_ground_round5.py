"""Round 5 of the interpretation on a changing ground (``task-11-review-5.md``)."""
import numpy as np
import pytest
from test_ground_changed import _draw, _pieces
from test_ground_changed import drawn  # noqa: F401  (the fixture)


def _z(st, pid):
    return {round(q.vertices[0][0]): q.vertices[0][1] for q in _pieces(st, pid)}


def _dem(source, start, end):
    """A DEM sloping 0.1 m/m along the first line (200 m at its x = 0), sampled over the
    line from map x ``start`` to ``end``."""
    s = np.linspace(0.0, end - start, 41)
    source.points, source.dem = [], (s, 200.0 + 0.1 * (s + start))


def _refresh(dock):
    dock.provider.notify_changed()
    dock._refresh_now()


# -- 1: a shortened line keeps the remembered ground right at its new ends ------------------
@pytest.mark.parametrize("start, end", [(0.0, 80.0), (20.0, 100.0)],
                         ids=["cut-at-the-end", "cut-at-the-start"])
def test_a_shortened_line_takes_the_ground_along_right(drawn, start, end):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _dem(source, 0.0, 100.0)
    _refresh(dock)
    _draw(ctl, [(60.0, 200.0), (70.0, 200.0)])
    st.move_profile_line(p.id, np.array([[start, 0.0], [end, 0.0]]))
    ctl.undo.clear()                                    # as the properties dialog does
    _dem(source, start, end)
    _refresh(dock)
    assert dock.provider.ground_change(p.id) is None
    ctl.refresh_ground()
    assert not ctl.buttons["follow_ground"].isEnabled()
    assert ctl.follow_ground() == 0
    assert _z(st, p.id) == {round(60.0 - start): 200.0}
    ground = dock.provider.interp_ground(p.id)
    s = np.linspace(0.0, end - start, 9)
    assert np.interp(s, *ground) == pytest.approx(200.0 + 0.1 * (s + start), abs=0.01)


def test_a_depth_pick_settling_after_a_shortening_keeps_its_depth(drawn):  # noqa: F811
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _dem(source, 0.0, 100.0)
    _refresh(dock)
    _draw(ctl, [(50.0, 200.0), (58.0, 200.0)])          # at elevations, around the
    _draw(ctl, [(72.0, 200.0), (78.0, 200.0)])          # depth pick to come
    source.dem = None
    _refresh(dock)                                      # heights lost
    ctl.ask_ground = lambda change: "keep"
    _draw(ctl, [(62.0, -3.0), (68.0, -3.0)])            # in depth
    st.move_profile_line(p.id, np.array([[0.0, 0.0], [80.0, 0.0]]))
    ctl.undo.clear()
    _dem(source, 0.0, 80.0)
    _refresh(dock)                                      # heights back: the settle
    z = {round(q.vertices[0][0]): [v[1] for v in q.vertices] for q in _pieces(st, p.id)}
    assert z[62] == pytest.approx([200.0 + 6.2 - 3.0, 200.0 + 6.8 - 3.0], abs=0.01)
    assert z[50] == [200.0, 200.0] and z[72] == [200.0, 200.0]
