"""When the ground line under a profile's interpretation changes (a corrected sounding
elevation, a removed elevation model, …) nothing moves by itself: the line under the section
says so, and the user decides with Follow the New Ground Line / Keep Elevations (one undo step
each), or is asked before drawing or editing. Pieces drawn without heights settle once."""
from dataclasses import replace

import numpy as np
import pytest

from groundwork_geophysics.core.context import ContextItems, ProjectedPoint
from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id

CRS = "EPSG:25832"
NOTE = "The ground line changed since this interpretation was drawn (by up to {x} m)."


def _sounding(s, z, label=None):
    label = label or f"V{s:g}"
    return ProjectedPoint(s, 1.0, label, "sounding", z, entry=0, bid=label, layer_id="pts",
                          z_source="field", tops=np.array([0.0, 3.0]),
                          values=np.array([40.0, 400.0]), bottom=12.0, total_depth=12.0,
                          method="ves")


class _Source:
    def __init__(self, points=(), dem=None):
        self.points, self.dem = list(points), dem

    def __call__(self, profile):
        from groundwork_geophysics.core.context_settings import SoundingSetting
        return ContextItems(points=list(self.points), dem=self.dem,
                            sounding_views={0: SoundingSetting("pts", method="ves",
                                                               log_layer_id="tbl")})


@pytest.fixture
def drawn(tmp_path, make_dock):
    """A hand-drawn 100 m profile (no stations), soundings at 20 and 60 m, both 213 m, and
    the section panel on it."""
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "g.gpkg", CRS)
    p = profile_from_polyline("G", CRS, np.array([[0.0, 0.0], [100.0, 0.0]]))
    st.save_profile(p)
    dock = make_dock(st)
    source = _Source([_sounding(20.0, 213.0), _sounding(60.0, 213.0)])
    dock.provider.context_source = source
    dock.open_profile(p.id)
    ctl = dock.interp
    ctl.form_factory = lambda f, s, names: f
    ctl.notify = lambda text: told.append(text)
    told = []
    return st, p, dock, source, told


def _draw(ctl, points):
    ctl._finished("line", list(points))


def _pieces(st, pid):
    return sorted(st.pieces(st.current_version().id, pid),
                  key=lambda q: q.vertices[0][0] * 1000 + q.vertices[0][1])


def _changed(dock, source, index, z):
    source.points[index] = replace(source.points[index], z_top=z)
    dock.provider.notify_changed()
    dock._refresh_now()


def test_the_worked_example(drawn):
    st, p, dock, source, told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])            # a pick at the clay top
    assert st.profile(p.id).metadata["interp_ground"]["z"][0] == 213.0
    assert not ctl.buttons["follow_ground"].isEnabled()
    _changed(dock, source, 0, 215.0)                      # the elevation corrected
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == [205.0, 205.0]   # nothing moved
    assert NOTE.format(x="2") in dock.info_text()
    assert ctl.buttons["follow_ground"].isEnabled()
    assert ctl.buttons["keep_elevations"].isEnabled()
    assert ctl.follow_ground() == 1
    assert told[-1] == "1 interpretation piece moved with the ground line (by up to 2 m)."
    z = [v[1] for v in _pieces(st, p.id)[0].vertices]
    assert z == pytest.approx([207.0, 205.0 + 2.0 * 35.0 / 40.0])
    assert NOTE.format(x="2") not in dock.info_text()
    ctl.undo.stack.undo()                                 # the pieces and the ground back
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == pytest.approx([205.0, 205.0])
    assert NOTE.format(x="2") in dock.info_text()
    ctl.keep_elevations()
    assert told[-1] == "The interpretation keeps its elevations."
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == pytest.approx([205.0, 205.0])
    assert NOTE.format(x="2") not in dock.info_text()
    assert not ctl.buttons["follow_ground"].isEnabled()
    ctl.undo.stack.undo()
    assert NOTE.format(x="2") in dock.info_text()


def test_follow_moves_each_vertex_by_the_change_at_its_own_distance(drawn):
    st, p, dock, source, _told = drawn
    _draw(dock.interp, [(20.0, 205.0), (40.0, 205.0), (60.0, 205.0)])
    source.points[0] = replace(source.points[0], z_top=215.0)
    source.points[1] = replace(source.points[1], z_top=212.5)
    dock.provider.notify_changed()
    dock._refresh_now()
    assert NOTE.format(x="2") in dock.info_text()
    dock.interp.follow_ground()
    z = [v[1] for v in _pieces(st, p.id)[0].vertices]
    assert z == pytest.approx([207.0, 205.75, 204.5])


@pytest.mark.parametrize("index, z", [(0, 213.05), (1, 220.0)])
def test_a_change_of_5_cm_or_beyond_the_pieces_says_nothing(drawn, index, z):
    st, p, dock, source, _told = drawn
    source.points.append(_sounding(95.0, 213.0))
    dock.provider.notify_changed()
    _draw(dock.interp, [(5.0, 205.0), (20.0, 205.0)])     # covers 5 .. 20 m only
    if index == 1:
        index = 2                                         # the sounding at 95 m
    _changed(dock, source, index, z)
    assert dock.provider.ground_change(p.id) is None
    assert "ground line changed" not in dock.info_text()


def test_the_question_before_drawing_and_cancel(drawn):
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    _changed(dock, source, 0, 215.0)
    asked = []
    ctl.ask_ground = lambda change: asked.append(change) or None
    ctl.start("line")
    assert asked == [pytest.approx(2.0)] and ctl.tool is None           # no drawing starts
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == [205.0, 205.0]
    assert ctl.undo.stack.count() == 1                                  # only the drawing
    ctl.ask_ground = lambda change: "follow"
    ctl.start("line")
    assert ctl.tool is not None and ctl.buttons["line"].isChecked()
    assert _pieces(st, p.id)[0].vertices[0][1] == pytest.approx(207.0)
    ctl.stop()
    ctl.start("line")                                     # nothing to decide any more
    assert ctl.tool is not None


def test_an_edit_asks_first_and_a_cancel_saves_nothing(drawn):
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    _changed(dock, source, 0, 215.0)
    piece = _pieces(st, p.id)[0]
    moved = replace(piece, vertices=[(20.0, 204.0), (25.0, 204.0)])
    ctl.ask_ground = lambda change: None
    back = ctl.replace_piece(piece, moved)
    assert [v[1] for v in back.vertices] == [205.0, 205.0]
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == [205.0, 205.0]
    ctl.ask_ground = lambda change: "keep"
    ctl.replace_piece(piece, moved)                       # kept: the edit is saved
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == [204.0, 204.0]
    assert dock.provider.ground_change(p.id) is None


def test_the_menu_entries_are_off_with_a_reason_when_nothing_changed(drawn):
    from groundwork_geophysics.section.interp_controller import (FOLLOW_TEXT, KEEP_TEXT,
                                                                 NO_GROUND_CHANGE_TIP)
    _st, _p, dock, _source, _told = drawn
    ctl = dock.interp
    texts = [a.text() for a in ctl.menu.actions()]
    assert FOLLOW_TEXT in texts and KEEP_TEXT in texts
    ctl.refresh_ground()
    for key in ("follow_ground", "keep_elevations"):
        assert not ctl.buttons[key].isEnabled()
        assert ctl.buttons[key].toolTip() == NO_GROUND_CHANGE_TIP


def test_frozen_versions_are_untouched_by_follow(drawn):
    st, p, dock, source, _told = drawn
    _draw(dock.interp, [(20.0, 205.0), (25.0, 205.0)])
    frozen = st.freeze_current("F")
    _changed(dock, source, 0, 215.0)
    dock.interp.follow_ground()
    assert [v[1] for v in st.pieces(frozen.id, p.id)[0].vertices] == [205.0, 205.0]
    assert _pieces(st, p.id)[0].vertices[0][1] == pytest.approx(207.0)


def _sequence(dock, st, p, give, take, noted=True):
    """The reviewer's sequence: two pieces on a local profile, heights arrive (settle),
    heights go (note, nothing moves), Keep before a third piece, heights return corrected
    (note), Follow. Returns the elevations of the three pieces' first vertices at the end and
    the ground then at their distances."""
    ctl = dock.interp
    take()
    _draw(ctl, [(10.0, -3.0), (12.0, -3.0)])
    _draw(ctl, [(30.0, -5.0), (32.0, -5.0)])
    meta = st.profile(p.id).metadata                   # each listed (no profile-wide flag)
    assert "local_pieces" not in meta and len(meta["local_piece_ids"]) == 2
    give(0.0)
    ground = dock.provider.surface(p.id).line
    settled = [q.vertices[0][1] for q in _pieces(st, p.id)]
    assert settled == pytest.approx([np.interp(10.0, *ground) - 3.0,
                                     np.interp(30.0, *ground) - 5.0])         # once
    assert "interp_ground" in st.profile(p.id).metadata
    take()
    assert [q.vertices[0][1] for q in _pieces(st, p.id)] == pytest.approx(settled)
    assert "ground line changed" in dock.info_text()                  # lost its heights
    ctl.ask_ground = lambda change: "keep"
    ctl.start("line")
    ctl.stop()
    assert "ground line changed" not in dock.info_text()
    _draw(ctl, [(50.0, -2.0), (52.0, -2.0)])                          # in depth
    give(1.0)                                     # heights back, one place 1 m higher
    after = {round(q.vertices[0][0]): q.vertices[0][1] for q in _pieces(st, p.id)}
    assert after[10] == pytest.approx(settled[0]) and after[30] == pytest.approx(settled[1])
    old = dock.provider.interp_ground(p.id)
    assert after[50] == pytest.approx(np.interp(50.0, *old) - 2.0)    # settled onto it, once
    # round 4, M-1: the piece drawn in depth settles onto the ground the profile has now
    # beyond the pieces at elevations; the note is about those only (``noted``: the change
    # reaches their stretch)
    assert ("ground line changed" in dock.info_text()) is noted
    ctl.follow_ground()
    now = dock.provider.surface(p.id).line
    end = {round(q.vertices[0][0]): q.vertices[0][1] for q in _pieces(st, p.id)}
    assert end[10] == pytest.approx(np.interp(10.0, *now) - 3.0)
    assert end[30] == pytest.approx(np.interp(30.0, *now) - 5.0)
    assert end[50] == pytest.approx(np.interp(50.0, *now) - 2.0)
    assert max(abs(z) for z in end.values()) < 300.0                  # never shifted twice


def test_soundings_that_come_and_go_never_shift_a_piece_twice(drawn):
    st, p, dock, source, _told = drawn
    full = [_sounding(20.0, 213.0), _sounding(60.0, 214.0)]

    def give(dz):
        source.points = [full[0], replace(full[1], z_top=214.0 + dz)]
        dock.provider.notify_changed()
        dock._refresh_now()

    def take():
        source.points = []
        dock.provider.notify_changed()
        dock._refresh_now()
    _sequence(dock, st, p, give, take)


def test_an_elevation_model_that_comes_and_goes_never_shifts_a_piece_twice(drawn):
    st, p, dock, source, _told = drawn
    s = np.linspace(0.0, 100.0, 11)

    def give(dz):
        source.points = []
        source.dem = (s, 300.0 + 0.01 * s + np.where(s >= 50.0, dz, 0.0))
        dock.provider.notify_changed()
        dock._refresh_now()

    def take():
        source.points, source.dem = [], None
        dock.provider.notify_changed()
        dock._refresh_now()
    _sequence(dock, st, p, give, take, noted=False)     # the change is beyond 32 m


def test_an_older_project_remembers_its_ground_silently(tmp_path, make_dock,
                                                         store_with_model):
    st, p, _ = store_with_model
    st.ensure_interpretation()
    v = st.current_version().id
    f = InterpFeature(new_id(), v, type="clay", name="A")
    st.save_feature(f)
    st.save_piece(InterpPiece(new_id(), v, f.id, p.id, "line", [(10.0, 98.0), (20.0, 98.0)]))
    assert "interp_ground" not in st.profile(p.id).metadata
    dock = make_dock(st)
    dock.provider.context_source = lambda profile: ContextItems()
    dock.open_profile(p.id)
    assert st.profile(p.id).metadata["interp_ground"]["z"][0] == pytest.approx(100.0)
    assert "ground line changed" not in dock.info_text()
    assert dock.provider.ground_change(p.id) is None


def _take(dock, source):
    kept = list(source.points)
    source.points = []
    dock.provider.notify_changed()
    dock._refresh_now()
    return kept


def _give(dock, source, points):
    source.points = list(points)
    dock.provider.notify_changed()
    dock._refresh_now()


def test_undo_of_a_delete_restores_a_piece_at_its_elevations(drawn):
    # round 2, finding 1: the restored piece was taken for one drawn without heights and
    # lifted by the whole height once heights returned
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    kept = _take(dock, source)
    ctl.delete_piece(_pieces(st, p.id)[0])
    assert _pieces(st, p.id) == []
    ctl.undo.stack.undo()
    _give(dock, source, kept)
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == pytest.approx([205.0, 205.0])
    assert dock.provider.ground_change(p.id) is None


def test_redo_of_a_draw_made_on_heights_keeps_its_elevations(drawn):
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    ctl.undo.stack.undo()
    kept = _take(dock, source)
    ctl.undo.stack.redo()
    _give(dock, source, kept)
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == pytest.approx([205.0, 205.0])


def test_reference_height_on_a_profile_that_lost_its_heights_moves_no_stored_piece(drawn):
    # round 2, finding 2: a pick at 205 m went to 418 m and the remembered ground was dropped
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    _take(dock, source)
    ctl.ask_ground = lambda change: "keep"
    ctl.start("line")
    ctl.stop()
    _draw(ctl, [(40.0, -2.0), (42.0, -2.0)])              # drawn in depth meanwhile
    before = {k: st.profile(p.id).metadata.get(k)
              for k in ("interp_ground", "local_pieces", "local_piece_ids", "kept_local")}
    dock.set_reference_height(20.0, 100.0)
    z = {round(q.vertices[0][0]): q.vertices[0][1] for q in _pieces(st, p.id)}
    assert z[20] == pytest.approx(205.0)                  # stored at elevations: stays
    assert z[40] == pytest.approx(98.0)                   # drawn in depth: moves along
    assert st.profile(p.id).metadata.get("interp_ground") == before["interp_ground"]
    ctl.undo.stack.undo()
    meta = st.profile(p.id).metadata
    assert "reference_height" not in meta
    assert {k: meta.get(k) for k in before} == before
    z = {round(q.vertices[0][0]): q.vertices[0][1] for q in _pieces(st, p.id)}
    assert z[20] == pytest.approx(205.0) and z[40] == pytest.approx(-2.0)
    ctl.undo.stack.redo()
    assert {round(q.vertices[0][0]): q.vertices[0][1]
            for q in _pieces(st, p.id)}[40] == pytest.approx(98.0)


def test_reference_height_on_a_profile_that_never_had_heights_is_as_before(drawn):
    st, p, dock, source, _told = drawn
    _take(dock, source)
    _draw(dock.interp, [(20.0, -3.0), (25.0, -3.0)])
    listed = [_pieces(st, p.id)[0].id]
    assert st.profile(p.id).metadata.get("local_piece_ids") == listed
    dock.set_reference_height(20.0, 50.0)
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == pytest.approx([47.0, 47.0])
    dock.interp.undo.stack.undo()
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == [-3.0, -3.0]
    assert st.profile(p.id).metadata.get("local_piece_ids") == listed


def test_a_change_made_before_a_piece_was_drawn_never_moves_it(drawn):
    # round 2, finding 3: pieces at 0-50 m, the sounding at 80 m corrected (no note there),
    # a piece drawn at 70-90 m on the corrected ground must not be moved by that change
    st, p, dock, source, _told = drawn
    source.points.append(_sounding(80.0, 213.0))
    dock.provider.notify_changed()
    ctl = dock.interp
    _draw(ctl, [(5.0, 205.0), (50.0, 205.0)])
    _changed(dock, source, 2, 216.0)
    assert dock.provider.ground_change(p.id) is None      # outside their stretch
    _draw(ctl, [(70.0, 210.0), (90.0, 210.0)])
    assert dock.provider.ground_change(p.id) is None
    assert "ground line changed" not in dock.info_text()


def test_after_every_piece_was_deleted_a_new_one_starts_from_the_ground_it_sees(drawn):
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    ctl.delete_piece(_pieces(st, p.id)[0])
    _changed(dock, source, 0, 215.0)
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    assert dock.provider.ground_change(p.id) is None
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == [205.0, 205.0]


TOOL_STOPPED = ("The ground line changed: choose Follow the New Ground Line or Keep Elevations "
                "in the Interpretation menu before drawing on.")


def test_an_active_tool_is_stopped_when_the_ground_changes(drawn):
    st, p, dock, source, told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    ctl.start("line")
    assert ctl.tool is not None
    _changed(dock, source, 0, 215.0)                      # edited in QGIS meanwhile
    assert ctl.tool is None and ctl.buttons["pan"].isChecked()
    assert told[-1] == TOOL_STOPPED


def test_a_save_while_the_ground_changed_asks_and_cancel_saves_nothing(drawn):
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    _changed(dock, source, 0, 215.0)
    asked = []
    ctl.ask_ground = lambda change: asked.append(change) or None
    _draw(ctl, [(30.0, 200.0), (35.0, 200.0)])
    assert asked and len(_pieces(st, p.id)) == 1
    ctl.ask_ground = lambda change: "keep"
    _draw(ctl, [(30.0, 200.0), (35.0, 200.0)])
    assert len(_pieces(st, p.id)) == 2


# -- round 2, Minor items -------------------------------------------------------------------
def test_the_settle_message_counts_only_the_pieces_that_moved(drawn):
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    kept = _take(dock, source)
    ctl.ask_ground = lambda change: "keep"
    ctl.start("line")
    ctl.stop()
    _draw(ctl, [(40.0, -2.0), (42.0, -2.0)])
    _give(dock, source, kept)
    assert dock.readout.text() == "Interpretation on G moved onto the real surface: 1 piece"


def test_a_ground_command_that_cannot_be_written_changes_nothing(drawn, monkeypatch):
    st, p, dock, source, _told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    _changed(dock, source, 0, 215.0)
    before = st.profile(p.id).metadata.get("interp_ground")

    def broken(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(st, "_write_profile", broken)
    ctl.follow_ground()
    monkeypatch.undo()
    assert ctl.undo.stack.count() == 1                    # the step was dropped
    assert _told[-1].startswith("The interpretation could not be saved: disk full.")
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == [205.0, 205.0]
    assert st.profile(p.id).metadata.get("interp_ground") == before


def test_a_piece_at_elevations_cannot_be_edited_while_the_profile_has_no_heights(drawn):
    from groundwork_geophysics.section.interp_controller import KEEPS_ELEVATIONS
    st, p, dock, source, told = drawn
    ctl = dock.interp
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    _take(dock, source)
    ctl.ask_ground = lambda change: "keep"
    piece = _pieces(st, p.id)[0]
    back = ctl.replace_piece(piece, replace(piece, vertices=[(20.0, -1.0), (25.0, -1.0)]))
    assert [v[1] for v in back.vertices] == [205.0, 205.0] and told[-1] == KEEPS_ELEVATIONS
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == [205.0, 205.0]
    assert KEEPS_ELEVATIONS == ("This piece keeps the elevations it was drawn at. It can be "
                                "edited again when the profile has heights.")


def test_start_from_a_frozen_version_brings_back_its_ground(drawn):
    st, p, dock, source, _told = drawn
    ctl, vb = dock.interp, dock.interp.versions
    _draw(ctl, [(20.0, 205.0), (25.0, 205.0)])
    frozen_ground = st.profile(p.id).metadata["interp_ground"]
    vb.ask_name = lambda title: "R1"
    vb.freeze()
    assert ctl.undo.stack.count() == 0
    _changed(dock, source, 0, 215.0)
    ctl.follow_ground()                                   # the current one moves on
    assert st.profile(p.id).metadata["interp_ground"] != frozen_ground
    vb.combo.setCurrentIndex(1)                           # view the frozen version
    dock._update_info()
    assert "ground line changed" not in dock.info_text()  # not for a frozen version
    vb.ask_restore = lambda: "replace"
    vb.start_from()
    assert st.profile(p.id).metadata["interp_ground"] == frozen_ground
    assert ctl.undo.stack.count() == 0
    assert [v[1] for v in _pieces(st, p.id)[0].vertices] == [205.0, 205.0]
    assert dock.provider.ground_change(p.id) == pytest.approx(2.0)   # said, not moved


def test_the_topography_box_shows_a_model_top_over_soundings(tmp_path, make_dock):
    from test_topo_switch import _line_with_elevation_model
    st, p = _line_with_elevation_model(tmp_path)
    dock = make_dock(st)
    dock.provider.context_source = _Source([_sounding(20.0, 213.0)])
    dock.open_profile(p.id)
    assert dock.topo_combo.currentData() == "model"
    assert dock.topo_combo.view().isRowHidden(dock.topo_combo.findData("soundings"))
