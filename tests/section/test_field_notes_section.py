"""Field notes along the top of the section: markers, stretch bars, labels, hover text."""
import numpy as np

from test_context_render import _close, _img, _results, _x, _y


def _note(nid, s_from, s_to, text, shown=True, stations=""):
    from groundwork_geophysics.core.field_notes import FieldNote
    return FieldNote(nid, "p1", s_from, s_to, text, shown=shown, stations=stations)


def _items(notes, crossings=()):
    from groundwork_geophysics.core.context import ContextItems
    return ContextItems(crossings=list(crossings), field_notes=list(notes))


def _note_pixels(img, x0, x1, y0, y1):
    from groundwork_geophysics.section.field_notes_render import NOTE_RGB
    return sum(1 for x in range(x0, x1) for y in range(y0, y1)
               if _close(img.pixel(x, y), NOTE_RGB, tol=50))


def test_point_note_marker_and_stretch_bar_drawn_above_ground(qgis_app):
    img = _img(_results(_items([_note("a", 50.0, None, "fence"),
                                _note("b", 60.0, 70.0, "wet ground")])))
    above = (0, _y(0.0) - 1)                         # ground at z = 0
    assert _note_pixels(img, _x(50.0) - 3, _x(50.0) + 4, *above) > 0
    bar = _note_pixels(img, _x(61.0), _x(69.0), *above)
    assert bar > (_x(69.0) - _x(61.0))              # a bar spanning the stretch
    assert _note_pixels(img, _x(41.0), _x(48.0), *above) == 0


def test_hidden_notes_draw_nothing(qgis_app):
    img = _img(_results(_items([_note("a", 50.0, None, "fence", shown=False)])))
    assert _note_pixels(img, 0, 400, 0, _y(0.0)) == 0


def test_labels_do_not_overlap_crossing_labels(qgis_app):
    from qgis.core import QgsRenderContext
    from qgis.PyQt.QtGui import QImage, QPainter, QTransform

    from groundwork_geophysics.core.context import Crossing
    from groundwork_geophysics.section.context_render import plan_labels
    note = _note("a", 60.0, None, "fence")
    c = Crossing(60.0, "380 kV", "line", 90.0)
    img = QImage(400, 200, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    try:
        rc = QgsRenderContext.fromQPainter(painter)
        plan = plan_labels(painter, rc, QTransform(), _items([note], [c]),
                           (np.array([0.0, 100.0]), np.array([0.0, 0.0])))
    finally:
        painter.end()
    assert plan[id(note)].text == "fence" and plan[id(note)].y != plan[id(c)].y


def test_multiline_long_text_one_line_on_section_full_on_hover(qgis_app):
    """Review Focus 5."""
    from groundwork_geophysics.section.field_notes_render import field_note_lines, label_text
    long = "electrodes 23-28 disabled because the farmer drove over the cable twice\nsee log"
    assert label_text(long) == "electrodes 23-28 disabled because the f…"
    n = _note("a", 115.0, 140.0, long, stations="23–28")
    assert field_note_lines([n], 120.0, 0.5) == [
        f"Field note 115.0–140.0 m (electrodes 23–28): {long.replace(chr(10), ' / ')}"]
    assert field_note_lines([n], 150.0, 0.5) == []
    assert field_note_lines([_note("b", 30.0, None, "fence")], 30.3, 0.5) == [
        "Field note 30.0 m: fence"]


def test_mirrored_profile_mirrors_notes():
    items = _items([_note("a", 10.0, None, "x"), _note("b", 20.0, 30.0, "y")])
    m = items.mirrored(100.0)
    assert [(n.s_from, n.s_to) for n in m.field_notes] == [(70.0, 80.0), (90.0, None)]


def test_hover_readout_lists_the_note(qgis_app):
    from groundwork_geophysics.section.context_readout import context_hits
    hits = context_hits(_items([_note("b", 60.0, 70.0, "wet ground")]), 65.0, 0.5, 0.5, 0.5)
    assert "Field note 60.0–70.0 m: wet ground" in hits


def test_provider_context_carries_shown_notes_and_the_switch(store_with_model, qgis_app):
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, _ = store_with_model
    st.save_field_note(_note("a", 5.0, None, "fence").__class__(
        "a", p.id, 5.0, None, "fence"))
    st.save_field_note(_note("b", 9.0, None, "x").__class__("b", p.id, 9.0, None, "off",
                                                          shown=False))
    prov = SectionDataProvider(st)
    prov.context_source = lambda profile: ContextItems()
    assert [n.id for n in prov.context(p.id).field_notes] == ["a"]
    assert [n.id for n in prov.snapshot(p.id).context.field_notes] == ["a"]
    prov.show_field_notes = False
    assert prov.context(p.id).field_notes == []


def test_interpretation_menu_switches_field_notes(qgis_app, store_with_model, make_dock):
    st, p, _ = store_with_model
    dock = make_dock(st)
    act = dock.interp.buttons["show_notes"]
    assert act.isCheckable() and act.isChecked()
    act.setChecked(False)
    assert dock.provider.show_field_notes is False
    act.setChecked(True)
    assert dock.provider.show_field_notes is True


def test_stretches_get_their_own_lanes():
    """Long stretches clutter no labels: each lies in a lane along the ground, overlapping
    stretches in separate lanes."""
    from groundwork_geophysics.core.field_notes import FieldNote
    from groundwork_geophysics.section.field_notes_render import stretch_lanes
    a = FieldNote("a", "p", 0.0, 80.0, "wet ground")
    b = FieldNote("b", "p", 50.0, 120.0, "fence")
    c = FieldNote("c", "p", 100.0, 140.0, "cows")
    d = FieldNote("d", "p", 60.0, None, "single")
    lanes = stretch_lanes([a, b, c, d])
    assert lanes == {"a": 0, "b": 1, "c": 0}
    assert stretch_lanes([d]) == {}


def test_notes_kept_beyond_the_ends_are_not_drawn(store_with_model, qgis_app, make_dock):
    """After a line move a note may lie beyond the profile (it keeps its real place): the
    section and plates draw only the part on the profile, nothing raises, and the note is
    still listed in Field Notes… (and on the map), where it can be edited or deleted."""
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.field_notes import FieldNote
    st, p, _ = store_with_model                         # 50 m
    for note in (FieldNote("past", p.id, 80.0, None, "well"),
                 FieldNote("before", p.id, -20.0, -5.0, "track"),
                 FieldNote("over", p.id, 40.0, 70.0, "fence"),
                 FieldNote("inside", p.id, 10.0, None, "gate")):
        st.save_field_note(note)
    dock = make_dock(st)
    dock.provider.context_source = lambda profile: ContextItems()
    dock.open_profile(p.id)
    shown = {n.id: (n.s_from, n.s_to) for n in dock.provider.context(p.id).field_notes}
    assert shown == {"over": (40.0, 50.0), "inside": (10.0, None)}
    dock.canvas.refresh()
    qgis_app.processEvents()
    assert not dock.canvas.grab().isNull()             # drawn without raising
    stored = {n.id: (n.s_from, n.s_to) for n in st.field_notes(p.id)}
    assert stored["past"] == (80.0, None) and stored["over"] == (40.0, 70.0)
    assert len(stored) == 4                             # all listed in Field Notes…


def test_editing_a_note_beyond_the_profile_keeps_its_place(store_with_model, qgis_app):
    from dataclasses import replace

    from groundwork_geophysics.core.field_notes import FieldNote
    from groundwork_geophysics.ui.field_notes_dialog import save_note
    st, p, _ = store_with_model
    st.save_field_note(FieldNote("past", p.id, 80.0, None, "well"))
    [note] = st.field_notes(p.id)
    save_note(st, replace(note, text="well, filled"))
    [note] = st.field_notes(p.id)
    assert (note.s_from, note.text) == (80.0, "well, filled")


def test_the_plate_notes_leave_out_notes_beyond_the_profile(store_with_model):
    from types import SimpleNamespace

    from groundwork_geophysics.core.field_notes import FieldNote
    from groundwork_geophysics.plates.build import field_notes_text
    st, p, _ = store_with_model
    st.save_field_note(FieldNote("past", p.id, 80.0, None, "well"))
    st.save_field_note(FieldNote("over", p.id, 40.0, 70.0, "fence"))
    frame = SimpleNamespace(profile_id=p.id, look=SimpleNamespace(field_notes=True))
    text = field_notes_text(st, SimpleNamespace(frames=[frame]), {p.id: "P1"})
    assert "fence" in text and "well" not in text
    assert "40–50 m" in text                           # the part on the profile, as drawn


def test_the_note_list_says_which_notes_lie_beyond_the_line(store_with_model, qgis_app):
    from groundwork_geophysics.core.field_notes import FieldNote
    from groundwork_geophysics.ui.field_notes_dialog import BEYOND_TEXT, FieldNotesDialog
    st, p, _ = store_with_model                         # 50 m
    st.save_field_note(FieldNote("past", p.id, 80.0, None, "well"))
    st.save_field_note(FieldNote("over", p.id, 40.0, 70.0, "fence"))
    dlg = FieldNotesDialog(st, p.id, lambda: None)
    try:
        rows = {dlg.table.item(r, 4).text(): r for r in range(dlg.table.rowCount())}
        past = next(t for t in rows if t.startswith("well"))
        assert past == "well " + BEYOND_TEXT
        assert dlg.table.item(rows[past], 0).toolTip() == BEYOND_TEXT.strip("()")
        assert "fence" in rows and BEYOND_TEXT not in [t for t in rows if "fence" in t][0]
    finally:
        dlg.deleteLater()

