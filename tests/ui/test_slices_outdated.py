"""Time slices are never made anew or deleted by themselves: where the plugin reports a change
that leaves them showing an old state (a moved line, another distance beside the line, a
removed radargram, a deleted profile), it says so in one sentence, when the profile has
radargrams and slice layers exist."""
import numpy as np
import pytest

from groundwork_geophysics.section import display_render
from groundwork_geophysics.section.data import SectionDataProvider
from groundwork_geophysics.ui.time_slice_layers import SLICES_OLD, slices_outdated
from swath_store import add_profile, make_swath


@pytest.fixture
def project(qgis_app):
    from qgis.core import QgsProject
    prj = QgsProject.instance()
    prj.clear()
    yield prj
    prj.removeAllMapLayers()
    prj.clear()


def _slice_layer(project, tmp_path):
    """A layer marked as a time slice, as ``show_slice`` adds it."""
    from osgeo import gdal
    path = tmp_path / "slice.tif"
    ds = gdal.GetDriverByName("GTiff").Create(str(path), 4, 4, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((0, 1, 0, 4, 0, -1))
    ds.GetRasterBand(1).WriteArray(np.ones((4, 4), dtype=np.float32))
    ds = None
    return path


@pytest.fixture
def swath(tmp_path):
    display_render.clear_cache()
    store, p = make_swath(tmp_path)
    plain, _s = add_profile(store, "No radar", xy=((0.0, 3.0), (0.8, 3.0)))
    return store, p, plain


def _with_slice(store, project, tmp_path):
    from groundwork_geophysics.ui.time_slice_layers import show_slice, slice_folder
    slice_folder(store).mkdir(parents=True, exist_ok=True)
    show_slice(store, project, _slice_layer(project, tmp_path), 5.0, 10.0, None)


def test_outdated_only_with_radargrams_and_slice_layers(swath, project, tmp_path):
    store, p, plain = swath
    assert not slices_outdated(store, project, p.id)        # no slice layers
    _with_slice(store, project, tmp_path)
    assert slices_outdated(store, project, p.id)
    assert not slices_outdated(store, project, plain.id)    # no radargrams on it


def test_the_move_question_and_report_say_it(swath):
    from groundwork_geophysics.ui.profile_actions import move_message, moved_message
    counts = {"pieces": 3, "notes": 1, "stations": 2}
    assert SLICES_OLD not in move_message("P1", counts)
    asked = move_message("P1", {**counts, "slices": True})
    assert asked.count(SLICES_OLD) == 1
    assert asked.endswith("Delivered interpretation versions keep their old positions.")
    done = moved_message("P1", {**counts, "slices": True, "channels": 7})
    assert done.endswith(SLICES_OLD)
    assert "7 radar channels stay where they were recorded; their distance beside the new " \
           "line was measured again." in done
    assert "1 radar channel stays where it was recorded; its distance" in \
        moved_message("P1", {**counts, "channels": 1})


def test_a_move_report_names_no_stations_where_there_are_none():
    from groundwork_geophysics.ui.profile_actions import moved_message
    text = moved_message("P1", {"stations": 0, "pieces": 3, "notes": 1})
    assert "0 stations" not in text and "station" not in text
    assert "Moved with it: 3 interpretation pieces, 1 field note." in text
    nothing = moved_message("P1", {"stations": 0, "pieces": 0, "notes": 0})
    assert nothing == "The line of profile “P1” was moved to the surveyed points."


def test_the_delete_question_uses_the_plugins_words_and_says_it():
    from groundwork_geophysics.ui.profile_actions import delete_message
    text = delete_message("P1", {"stations": 0, "datasets": 7, "pieces": 1, "notes": 0,
                                 "slices": True})
    assert "model link" not in text and "(s)" not in text and "0 " not in text
    assert "7 datasets, 1 interpretation piece." in text
    assert SLICES_OLD in text and "data files and layers are not touched" in text
    bare = delete_message("P1", {"stations": 0, "datasets": 0, "pieces": 0, "notes": 0})
    assert bare == ("Delete profile “P1”? Nothing else in the Groundwork project belongs to "
                    "it. Your data files and layers are not touched.")


def test_removing_a_radargram_says_it_in_the_question(qgis_app, swath, project, tmp_path,
                                                      monkeypatch):
    from qgis.PyQt.QtWidgets import QMessageBox
    from groundwork_geophysics.section import layer_list
    from groundwork_geophysics.section.layer_list import LayerList
    store, p, _plain = swath
    prov = SectionDataProvider(store)
    ll = LayerList()
    ll.set_layers(prov, prov.layers(p.id))
    asked = []
    monkeypatch.setattr(layer_list.QMessageBox, "question", staticmethod(
        lambda parent, title, text, *a: asked.append(text) or QMessageBox.StandardButton.No))
    ll.remove_dataset("c3")
    assert SLICES_OLD not in asked[-1]
    _with_slice(store, project, tmp_path)
    ll.remove_dataset("c3")
    assert asked[-1].count(SLICES_OLD) == 1
    ll.deleteLater()


def test_another_distance_beside_the_line_says_it(qgis_app, swath, project, tmp_path,
                                                  monkeypatch):
    from groundwork_geophysics.section.layer_list import LayerList
    from groundwork_geophysics.ui import dataset_info_dialog
    store, p, _plain = swath
    _with_slice(store, project, tmp_path)
    prov = SectionDataProvider(store)
    ll = LayerList()
    ll.set_layers(prov, prov.layers(p.id))
    said = []
    ll.say = said.append

    class Changed:
        moved, beside_changed, time_zero_changed, swath_report = False, True, False, ""

        def __init__(self, *a, **k):
            pass

        def exec(self):
            return 1

        def result(self):
            return 1

        def deleteLater(self):
            pass
    monkeypatch.setattr(dataset_info_dialog, "DatasetInfoDialog", Changed)
    ll.edit_info("c3")
    assert len(said) == 1 and said[0].endswith(SLICES_OLD)
    ll.deleteLater()


def test_a_deleted_swaths_profile_leaves_no_channel_entry(swath):
    store, p, _plain = swath
    prov = SectionDataProvider(store)
    prov.layers(p.id)
    prov.step_channel(p.id, 1)
    prov.set_channels_separate(p.id, True)
    assert p.id in prov.channel_settings()
    told = []
    prov.on_style.append(lambda: told.append(1))
    prov.forget_profile(p.id)
    assert prov.channel_settings() == {} and told


@pytest.mark.parametrize("report", ["", "Time zero of 5 channels of this swath is now each "
                                        "channel's own first arrival."])
def test_another_time_zero_says_that_the_slices_are_old(qgis_app, swath, project, tmp_path,
                                                        monkeypatch, report):
    """Time slices count their windows from each radargram's time zero: after a change in
    Dataset info… the slices made before are old, said with what was done to a swath."""
    from groundwork_geophysics.section.layer_list import LayerList
    from groundwork_geophysics.ui import dataset_info_dialog
    store, p, _plain = swath
    _with_slice(store, project, tmp_path)
    prov = SectionDataProvider(store)
    ll = LayerList()
    ll.set_layers(prov, prov.layers(p.id))
    said = []
    ll.say = said.append

    class Changed:
        moved, beside_changed, time_zero_changed, swath_report = True, False, True, report
        dataset = next(d for d in store.datasets(p.id) if d.id == "c3")

        def __init__(self, *a, **k):
            pass

        def exec(self):
            return 1

        def result(self):
            return 1

        def deleteLater(self):
            pass
    monkeypatch.setattr(dataset_info_dialog, "DatasetInfoDialog", Changed)
    ll.edit_info("c3")
    assert len(said) == 1 and said[0].endswith(SLICES_OLD)
    assert said[0].startswith(report or "“") and "time zero" in said[0].lower()
    ll.deleteLater()
