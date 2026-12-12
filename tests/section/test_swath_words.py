"""The words of an array radar's swath where the user reads them: the channel first and where
it ran ("0.24 m left" of the direction of travel), in the readout, the rows shown as separate
layers, the Delete Profile question and Dataset info; the hint how to step, said once."""
import pytest
from swath_store import make_ids_swath


def test_beside_the_line_in_running_text():
    from groundwork_geophysics.section.layer_list import beside_text
    assert beside_text(0.24).replace(",", ".") == "0.24 m left"
    assert beside_text(-0.36).replace(",", ".") == "0.36 m right"
    assert beside_text(0.004) == "on the line"


def test_the_readout_says_the_depth_once_for_a_radargram_on_the_ground():
    from groundwork_geophysics.section.readout import format_readout
    hit = {"name": "Channel 6 (LA060001)", "value": -1027.0, "unit": "",
           "trace": {"radar": True, "ground": True, "number": 12, "time": 10e-9,
                     "time_zero": 0.0, "depth": 0.5}}
    text = format_readout(3.0, 99.5, 0.5, None, [hit]).replace(",", ".")
    assert "depth =" not in text
    assert "Channel 6 (LA060001): -1027" in text and "0.50 m below the ground" in text
    # a radargram at a fixed height says its depth below time zero: the depth stays
    hit["trace"]["ground"] = False
    assert "depth = 0.5 m" in format_readout(3.0, 99.5, 0.5, None, [hit]).replace(",", ".")


def test_the_delete_question_names_the_channels_of_a_swath():
    from groundwork_geophysics.ui.profile_actions import delete_message
    text = delete_message("LA0001", {"datasets": 8, "channels": 7, "pieces": 2})
    assert "7 channels (one swath), 1 other dataset, 2 interpretation pieces" in text
    assert "7 datasets" not in delete_message("LA0001", {"datasets": 7, "channels": 7})
    assert "3 datasets" in delete_message("P1", {"datasets": 3})


@pytest.fixture
def swath(qgis_app, tmp_path):
    from groundwork_geophysics.section.data import SectionDataProvider
    store, p = make_ids_swath(tmp_path)
    prov = SectionDataProvider(store)
    prov.active_profile_id = p.id
    return store, p, prov


def test_rows_of_separate_channels_say_which_channel_and_where(qgis_app, swath):
    from groundwork_geophysics.section.layer_list import LayerList
    store, p, prov = swath
    prov.set_channels_separate(p.id, True)
    ll = LayerList()
    try:
        ll.set_layers(prov, prov.layers(p.id))
        texts = [row.check.full_text() for row in ll._rows.values()]
        assert len(texts) == 5
        assert all(" · Channel " in t for t in texts), texts
        assert sum(t.endswith("on the line") for t in texts) == 1
        assert any(t.endswith("m left") for t in texts) and \
            any(t.endswith("m right") for t in texts)
    finally:
        ll.deleteLater()


def test_the_readout_names_the_channel_first(qgis_app, make_dock, tmp_path):
    store, p = make_ids_swath(tmp_path)
    dock = make_dock(store)
    dock.open_profile(p.id)
    qgis_app.processEvents()
    group = dock.layer_list.channel_group()
    layer = next(la for la in dock._current_layers() if la.dataset.id == group.current.dataset_id)
    s = float(layer.traces.s[len(layer.traces.s) // 2]) if hasattr(layer.traces, "s") else 1.0
    import numpy as np
    from groundwork_geophysics.section.data import identify_layers
    z = None
    for zz in np.linspace(500.0, 480.0, 400):
        if identify_layers([layer], s, zz):
            z = zz
            break
    assert z is not None
    dock._show_readout(s, z)
    name = group.current.name
    assert f"Channel {group.current.number} ({name}): " in dock.readout.text()


def test_the_interpretation_form_names_the_channel_a_piece_belongs_to(qgis_app, make_dock,
                                                                       tmp_path):
    from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
    from groundwork_geophysics.ui.interp_form import InterpForm
    store, p = make_ids_swath(tmp_path)
    dock = make_dock(store)
    dock.open_profile(p.id)
    group = dock.layer_list.channel_group()
    piece = InterpPiece(new_id(), "v", "", p.id, "point", [(1.0, 499.0)],
                        channel_dataset=group.current.dataset_id)
    text = dock.interp._drawn_on_text(piece)
    assert text == f"Drawn on channel {group.current.number} of {p.name}"
    on_none = InterpPiece(new_id(), "v", "", p.id, "point", [(1.0, 499.0)])
    assert dock.interp._drawn_on_text(on_none) == ""
    form = InterpForm(None, InterpFeature(new_id(), "v"), [], set(), text)
    assert form.drawn_on.text() == text and not form.drawn_on.isHidden()
    form.deleteLater()


def test_the_hint_how_to_step_is_said_once_a_session(qgis_app, make_dock, tmp_path,
                                                     monkeypatch):
    from groundwork_geophysics.section import dock as dock_module
    monkeypatch.setattr(dock_module, "_CHANNELS_HINT_SHOWN", False)
    store, p = make_ids_swath(tmp_path)
    dock = make_dock(store)
    dock.open_profile(p.id)
    qgis_app.processEvents()
    assert dock.readout.text() == dock_module.CHANNELS_HINT
    dock.readout.setText("")
    dock.step_channel(1)
    assert dock.readout.text() != dock_module.CHANNELS_HINT
