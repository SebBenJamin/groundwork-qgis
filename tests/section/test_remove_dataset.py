"""Removing a dataset from a profile via the layer list's context menu."""
import pytest


@pytest.fixture
def answer(monkeypatch):
    """Answer QMessageBox.question with the button in ``answer["button"]``; records texts."""
    from qgis.PyQt.QtWidgets import QMessageBox

    state = {"button": QMessageBox.StandardButton.Yes, "asked": []}

    def question(parent, title, text, *args, **kwargs):
        state["asked"].append(text)
        return state["button"]

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    return state


def test_remove_from_profile_updates_store_list_and_provider(qgis_app, store_with_model,
                                                             make_dock, answer):
    from qgis.PyQt.QtWidgets import QMessageBox

    st, p, _ = store_with_model
    dock = make_dock(st)
    dock.open_profile(p.id)
    [ds_id] = dock.layer_list.dataset_ids()
    menu = dock.layer_list.row_menu(ds_id)
    action = next(a for a in menu.actions() if a.text() == "Remove from Profile…")
    assert action.text() == "Remove from Profile…"

    answer["button"] = QMessageBox.StandardButton.No           # cancelled: nothing changes
    action.trigger()
    qgis_app.processEvents()
    assert "P1 model" in answer["asked"][-1]
    assert "The model file stays where it is" in answer["asked"][-1]
    assert len(st.datasets(p.id)) == 1 and dock.layer_list.dataset_ids() == [ds_id]

    answer["button"] = QMessageBox.StandardButton.Yes
    action.trigger()
    qgis_app.processEvents()
    assert st.datasets(p.id) == []
    assert dock.provider.layers(p.id) == [] and ds_id not in dock.provider._styles
    assert dock.layer_list.dataset_ids() == []
    assert dock.current_profile_id() == p.id                 # the profile stays open
    menu.deleteLater()


def test_a_channel_of_a_swath_is_removed_by_its_name(qgis_app, make_dock, tmp_path, answer):
    from qgis.PyQt.QtWidgets import QMessageBox
    from swath_store import make_swath

    st, p = make_swath(tmp_path)
    dock = make_dock(st)
    dock.open_profile(p.id)
    ll = dock.layer_list
    shown = ll.channel_group().current
    channel = ll._channel_of(shown.dataset_id)
    menu = ll.row_menu(shown.dataset_id)
    texts = [a.text() for a in menu.actions() if a.text()]
    assert f"Remove {channel} from Profile…" in texts
    # a radargram's look goes over by Apply to Other Profiles › Display…, not by the old entry
    assert "Apply Style to All Sections" not in texts or ll.apply_others is None
    answer["button"] = QMessageBox.StandardButton.No
    next(a for a in menu.actions() if a.text().startswith("Remove ")).trigger()
    asked = answer["asked"][-1]
    assert asked.startswith(f"Remove {channel[:1].lower()}{channel[1:]} ({shown.name}) from "
                            f"{p.name}? The other 4 channels stay. The file stays where it is")
    assert "model file" not in asked
    menu.deleteLater()
