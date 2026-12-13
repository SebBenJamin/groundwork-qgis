"""The Plates… dialog: frames with their own look, plate details, create/update."""
import pytest


@pytest.fixture
def env(qgis_app, store_with_model):
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.plates.items import register_items, set_context_provider
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.project_actions import use_store
    st, p, _ = store_with_model
    prj = QgsProject.instance()
    prj.clear()
    use_store(st, prj)
    prov = SectionDataProvider(st)
    prov.context_source = lambda profile: ContextItems()
    register_items()
    set_context_provider(prov)
    yield st, p, prov, prj
    from groundwork_geophysics.plates.sources import detach_frame_items, unregister_frame_sources
    detach_frame_items(prj)
    unregister_frame_sources()
    set_context_provider(None)
    prj.removeAllMapLayers()
    prj.clear()


def _dialog(st, prov, prj, panel_profile=None):
    from groundwork_geophysics.ui.plates_dialog import PlatesDialog
    return PlatesDialog(prj, st, prov, panel_profile=lambda: panel_profile)


def test_take_from_panel_copies_current_look(env):
    from dataclasses import replace

    from groundwork_geophysics.core.colors import ColorScale
    st, p, prov, prj = env
    ds = st.datasets(p.id)[0]
    prov.set_style(ds.id, replace(prov.style(ds.id), opacity=0.6, mode="smooth",
                                  scale=ColorScale("viridis", 5.0, 500.0, True)))
    prov.show_field_notes = False
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    dlg.add_plate()
    dlg.add_frame()
    dlg.take_from_panel(0)
    frame = dlg.current_plate().frames[0]
    assert frame.profile_id == p.id
    model = frame.look.models[0]
    assert (model.dataset_id, model.opacity, model.mode) == (ds.id, 0.6, "smooth")
    assert model.scale == {"cmap": "viridis", "vmin": 5.0, "vmax": 500.0, "log": True,
                           "ramp": "", "lut": None}
    assert frame.look.field_notes is False
    # restyling the panel afterwards leaves the plate's look alone
    prov.set_style(ds.id, replace(prov.style(ds.id), opacity=1.0))
    assert dlg.current_plate().frames[0].look.models[0].opacity == 0.6
    assert "smooth" in dlg.frames.item(0, 1).text()


def test_create_writes_specs_and_layouts(env):
    from groundwork_geophysics.plates.sources import read_plates
    st, p, prov, prj = env
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    dlg.add_plate()
    dlg.number.setText("7")
    dlg.title.setText("Line A")
    dlg.number.editingFinished.emit()
    dlg.title.editingFinished.emit()
    dlg.template.setCurrentIndex(dlg.template.findData("A4_portrait"))
    dlg.add_frame()
    dlg.take_from_panel(0)
    dlg.create_plates()
    plates = read_plates(prj)
    assert [(pl.number, pl.title, pl.template) for pl in plates] == [("7", "Line A",
                                                                      "A4_portrait")]
    layout = prj.layoutManager().layoutByName("Plate 7 – Line A")
    assert layout is not None and layout.itemById("wb_frame_1") is not None
    dlg.create_plates()                                       # again: updated, not duplicated
    assert len(prj.layoutManager().printLayouts()) == 1
    again = _dialog(st, prov, prj)                            # reopened: the plates are there
    assert again.plate_list.count() == 1 and again.current_plate().title == "Line A"


def _page_mm(layout):
    size = layout.pageCollection().page(0).pageSize()
    return round(size.width()), round(size.height())


def test_new_template_for_an_existing_plate_remakes_its_layout(env):
    """The template used to apply only when the layout was first made: a plate switched to
    portrait stayed landscape without a word. Now the dialog asks and makes it again."""
    st, p, prov, prj = env
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    dlg.add_plate()
    dlg.template.setCurrentIndex(dlg.template.findData("A3_landscape"))
    dlg.add_frame()
    dlg.create_plates()
    [layout] = prj.layoutManager().printLayouts()
    assert _page_mm(layout) == (420, 297)
    asked = []
    dlg.confirm_remake = lambda plate: asked.append(plate.title) or True
    dlg.template.setCurrentIndex(dlg.template.findData("A3_portrait"))
    assert len(asked) == 1
    [layout] = prj.layoutManager().printLayouts()
    assert _page_mm(layout) == (297, 420)
    assert layout.itemById("wb_frame_1") is not None
    assert dlg.current_plate().template == "A3_portrait"


def test_declined_template_change_keeps_layout_and_setting(env):
    st, p, prov, prj = env
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    dlg.add_plate()
    dlg.template.setCurrentIndex(dlg.template.findData("A3_landscape"))
    dlg.add_frame()
    dlg.create_plates()
    dlg.confirm_remake = lambda plate: False
    dlg.template.setCurrentIndex(dlg.template.findData("A3_portrait"))
    [layout] = prj.layoutManager().printLayouts()
    assert _page_mm(layout) == (420, 297)
    assert dlg.current_plate().template == "A3_landscape"
    assert dlg.template.currentData() == "A3_landscape"


def test_plate_details_checked_and_logo(env, tmp_path):
    from qgis.core import QgsExpressionContextUtils

    from groundwork_geophysics.plates.build import plate_logo
    from groundwork_geophysics.ui.plates_dialog import PlateDetailsDialog
    st, p, prov, prj = env
    prj.setFileName(str(tmp_path / "p.qgz"))
    dlg = PlateDetailsDialog(prj)
    assert "checked" in dlg.fields
    dlg.fields["checked"].setText("KM")
    assert dlg.logo.isReadOnly()
    dlg.logo.setText(str(tmp_path / "logo.png"))
    dlg.accept()
    assert QgsExpressionContextUtils.projectScope(prj).variable("wb_checked") == "KM"
    assert plate_logo(prj) == "logo.png"
    again = PlateDetailsDialog(prj)
    assert again.logo.text() == "logo.png"
    again.logo_clear.click()
    again.accept()
    assert plate_logo(prj) == ""


def test_plate_details_set_project_variables(env):
    import datetime

    from qgis.core import QgsExpressionContextUtils

    from groundwork_geophysics.ui.plates_dialog import PlateDetailsDialog
    st, p, prov, prj = env
    dlg = PlateDetailsDialog(prj)
    assert dlg.fields["date"].text() == datetime.date.today().isoformat()
    dlg.fields["client"].setText("LfU Brandenburg")
    dlg.fields["job"].setText("2026-041")
    dlg.accept()
    scope = QgsExpressionContextUtils.projectScope(prj)
    assert scope.variable("wb_client") == "LfU Brandenburg"
    assert scope.variable("wb_job") == "2026-041"
    reopened = PlateDetailsDialog(prj)
    assert reopened.fields["client"].text() == "LfU Brandenburg"


def test_the_look_of_a_section_is_named_like_its_layer_row(qgis_app):
    from groundwork_geophysics.core.plates import FrameLook, ModelLook
    from groundwork_geophysics.ui.plates_dialog import look_summary
    look = FrameLook([ModelLook("s1", gain={"agc_window": 0.2}), ModelLook("m1", mode="smooth"),
                      ModelLook("s2", clip_percent=95.0)], boreholes=False, field_notes=False,
                     context=False)
    text = look_summary(look, {"s1": "VD-P760057", "m1": "ERT", "s2": "VD-P760068"},
                        traces={"s1", "s2"})
    assert text.startswith("VD-P760057 (clip 98 % · AGC) · ERT (smooth) · VD-P760068 (clip 95 %)")
    assert "(cells)" not in text


def test_frame_cells_read_like_a_user_types_them():
    """Usability review 2: "1.000" (German) became scale 1:1; "1:250" was refused."""
    from groundwork_geophysics.ui.plates_dialog import parse_cell
    assert parse_cell("scale", "1.000") == 1000
    assert parse_cell("scale", "1:2500") == 2500 and parse_cell("scale", "1:1.000") == 1000
    assert parse_cell("ve", "1,5") == 1.5 and parse_cell("s_from", "12,5") == 12.5
    assert parse_cell("scale", "") is None
    for attr, text in (("ve", "inf"), ("ve", "nan"), ("ve", "0"), ("scale", "1:0"),
                       ("scale", "abc"), ("s_to", "x")):
        with pytest.raises(ValueError):
            parse_cell(attr, text)


def test_valid_cell_clears_the_message(env):
    st, p, prov, prj = env
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    dlg.add_plate()
    dlg.frames.item(0, 4).setText("abc")
    assert "not a usable number" in dlg.message.text()
    dlg.frames.item(0, 4).setText("1:2500")
    assert dlg.current_plate().frames[0].scale == 2500 and dlg.message.text() == ""


def test_the_frame_summary_names_soundings_when_the_frame_shows_them(qgis_app):
    from groundwork_geophysics.core.plates import FrameLook
    from groundwork_geophysics.ui.plates_dialog import look_summary
    look = FrameLook([], field_notes=False, context=False)
    assert look_summary(look, {}).endswith("boreholes")
    assert look_summary(look, {}, columns="soundings").endswith("soundings")


# -- usability review of 0.19.0 ------------------------------------------------------------
def test_enter_in_number_or_title_adds_no_plate(env, qgis_app):
    """"Add" was the default button: Enter in Number or Title added a new plate."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QPushButton
    st, p, prov, prj = env
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    dlg.add_plate()
    dlg.show()
    qgis_app.processEvents()
    assert not any(b.isDefault() or b.autoDefault() for b in dlg.findChildren(QPushButton))
    for edit, text in ((dlg.number, "7"), (dlg.title, "Line A")):
        edit.setFocus()
        edit.setText(text)
        QTest.keyClick(edit, Qt.Key.Key_Return)
        QTest.keyClick(edit, Qt.Key.Key_Enter)
        qgis_app.processEvents()
    assert len(dlg.plates) == 1 and dlg.isVisible()
    assert (dlg.plates[0].number, dlg.plates[0].title) == ("7", "Line A")    # taken over
    dlg.close()


def _answer_with(monkeypatch, asked, choose):
    """Questions are answered without showing them: ``asked`` gets (title, text, button
    texts, default's text, Esc's text) and ``choose[0]`` names the button clicked (None:
    Esc)."""
    from qgis.PyQt.QtWidgets import QMessageBox

    def exec_(box):
        buttons = {b.text(): b for b in box.buttons()}
        asked.append((box.windowTitle(), box.text(), sorted(buttons),
                      box.defaultButton().text(), box.escapeButton().text()))
        (buttons[choose[0]] if choose[0] else box.escapeButton()).click()
        return 0
    monkeypatch.setattr(QMessageBox, "exec", exec_)


def test_delete_asks_first_naming_the_plate(env, monkeypatch):
    from groundwork_geophysics.plates.build import plate_name
    st, p, prov, prj = env
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    plate = dlg.add_plate()
    asked, choose = [], [None]
    _answer_with(monkeypatch, asked, choose)
    dlg.delete_plate()
    assert len(dlg.plates) == 1                                  # Esc: nothing deleted
    title, text, buttons, default, escape = asked[0]
    assert title == "Delete Plate" and plate_name(plate) in text and "its frame" in text
    assert buttons == ["Delete Plate", "Keep"]                   # named after the answers
    assert default == escape == "Keep"                           # the safe one
    choose[0] = "Keep"
    dlg.delete_plate()
    assert len(dlg.plates) == 1
    choose[0] = "Delete Plate"
    dlg.delete_plate()
    assert dlg.plates == []


def test_remove_frame_asks_first(env, monkeypatch):
    """A frame's look, range, scale and VE go with it: asked first, Keep by default."""
    st, p, prov, prj = env
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    dlg.add_plate()
    asked, choose = [], ["Keep"]
    _answer_with(monkeypatch, asked, choose)
    dlg.remove_frame(0)
    assert len(dlg.current_plate().frames) == 1
    title, text, buttons, default, escape = asked[0]
    assert title == "Remove Frame" and p.name in text
    assert buttons == ["Keep", "Remove Frame"] and default == escape == "Keep"
    choose[0] = "Remove Frame"
    dlg.remove_frame(0)
    assert dlg.current_plate().frames == []


def test_the_look_cell_has_its_full_text_as_tooltip(env):
    st, p, prov, prj = env
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    dlg.add_plate()
    cell = dlg.frames.item(0, 1)
    assert cell.toolTip() == cell.text() and "interpretation" in cell.toolTip()


def test_tab_reaches_the_frame_combo_where_it_stands(env, reading_order):
    """The frame's profile combo came after Close."""
    st, p, prov, prj = env
    dlg = _dialog(st, prov, prj, panel_profile=p.id)
    dlg.add_plate()
    dlg.add_frame()
    chain = reading_order(dlg)
    combo = dlg.frames.cellWidget(1, 0)
    close = next(w for w in chain if getattr(w, "text", lambda: "")() == "Close")
    assert chain.index(dlg.frames) < chain.index(combo) < chain.index(close)
    dlg.close()
