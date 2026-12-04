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


# -- Minor 1: only what this profile takes its heights from counts as missing ---------------
def _older_depth_pick_frozen(st, p):
    from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
    st.ensure_interpretation()
    v = st.current_version().id
    f = InterpFeature(new_id(), v, type="clay", name="A")
    st.save_feature(f)
    st.save_piece(InterpPiece(new_id(), v, f.id, p.id, "line", [(20.0, -3.0), (25.0, -3.0)]))
    return st.freeze_current("old")


def _start(dock, vid):
    vb = dock.interp.versions
    vb.refresh()
    vb.combo.setCurrentIndex(vb.combo.findData(vid))
    vb.ask_restore = lambda: "replace"
    vb.start_from()


@pytest.mark.parametrize("missing", [False, True], ids=["powerlines-skipped", "dem-gone"])
def test_only_a_missing_height_layer_keeps_an_old_depth_pick_at_elevations(
        drawn, missing):  # noqa: F811
    st, p, dock, source, told = drawn
    source.points = []
    _refresh(dock)                                      # no heights now
    frozen = _older_depth_pick_frozen(st, p)
    prov = dock.provider
    prov.height_layers = lambda: ["dem_layer", "pts", "tbl"]
    prov.skipped_layers = lambda: {"osm_powerlines"}    # gives no heights
    prov.layer_exists = lambda layer_id: not (missing and layer_id == "dem_layer")
    _start(dock, frozen.id)
    [piece] = _pieces(st, p.id)
    listed = st.profile(p.id).metadata.get("local_piece_ids")
    assert listed == (None if missing else [piece.id])


# -- Minor 3 and 4: what the message bar says -----------------------------------------------
def test_a_failed_remembering_goes_to_the_message_bar(tmp_path, make_dock, store_with_model,
                                                      monkeypatch):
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
    told = []
    dock.interp.notify = told.append

    def broken(*_a, **_k):
        raise RuntimeError("attempt to write a readonly database")
    monkeypatch.setattr(st, "_tx", broken)
    dock.open_profile(p.id)
    assert told and told[-1].startswith("Could not remember") and "readonly" in told[-1]


def test_a_save_whose_map_layers_lag_says_it_was_saved(drawn, monkeypatch):  # noqa: F811
    from groundwork_geophysics.section import interp_controller
    st, p, dock, _source, told = drawn
    ctl = dock.interp

    def lagging(*_a, **_k):
        raise OSError("layer locked")
    monkeypatch.setattr(ctl, "changed", lagging)
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    assert len(_pieces(st, p.id)) == 1
    assert told[-1] == ("The interpretation was saved, but the interpretation layers on the map "
                        "could not be refreshed: layer locked.")
    assert told[-1].startswith(interp_controller.WARNING_STARTS)
