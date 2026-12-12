"""The channels of an array radar in 3D: a swath shown in one row stands as the picture of the
channel the section shows, at that channel's place, follows a step, and has one row in Show in
3D…; channels shown as separate layers keep one choice each."""
import numpy as np
import pytest

from groundwork_geophysics.core.context import ContextItems
from groundwork_geophysics.section import display_render
from groundwork_geophysics.section.data import SectionDataProvider
from swath_store import make_swath

ALL = ["c1", "c2", "c3", "c4", "c5"]


@pytest.fixture
def setup(qgis_app, tmp_path):
    from qgis.core import QgsProject
    display_render.clear_cache()
    store, p = make_swath(tmp_path)
    provider = SectionDataProvider(store)
    provider.context_source = lambda profile: ContextItems()
    return store, p, provider, QgsProject()


def _choose(prj, models):
    from groundwork_geophysics.ui.view3d_layers import Choice, write_choice
    write_choice(prj, Choice(frozenset(models), frozenset(), {}))


def _painted(monkeypatch):
    """The calls of ``_write_picture`` (which still paints): (layer ids, place)."""
    from groundwork_geophysics.ui import view3d_layers
    calls, real = [], view3d_layers._write_picture

    def write(path, crs, context, profile, layers, topo, *args, **kwargs):
        calls.append(([la.dataset.id for la in layers], kwargs.get("place")))
        return real(path, crs, context, profile, layers, topo, *args, **kwargs)
    monkeypatch.setattr(view3d_layers, "_write_picture", write)
    return calls


def test_a_swath_stands_as_the_picture_of_the_channel_shown(setup, monkeypatch):
    from groundwork_geophysics.ui.view3d_layers import _picture_file, sync
    store, p, provider, prj = setup
    calls = _painted(monkeypatch)
    _choose(prj, ALL)
    out = sync(store, provider, prj, create=True)
    assert list(out["pictures"]) == [p.id]
    assert [ids for ids, _place in calls] == [["c3"]]       # not five over each other
    assert calls[0][1] is None                              # the middle channel: on the line
    first = _picture_file(out["pictures"][p.id])
    # a step: the picture is that of the new channel, in a file of its own
    assert provider.step_channel(p.id, 1)
    out = sync(store, provider, prj)
    assert [ids for ids, _place in calls] == [["c3"], ["c2"]]
    assert _picture_file(out["pictures"][p.id]) != first
    # back: the same picture as at first (the same file name)
    provider.step_channel(p.id, -1)
    out = sync(store, provider, prj)
    assert calls[-1][0] == ["c3"] and _picture_file(out["pictures"][p.id]) == first


def test_an_outer_channels_picture_stands_where_the_channel_ran(setup, monkeypatch):
    from groundwork_geophysics.ui.view3d_layers import sync
    store, p, provider, prj = setup
    calls = _painted(monkeypatch)
    _choose(prj, ALL)
    provider.set_shown_channel(p.id, "c5")                  # 0.24 m to the left
    sync(store, provider, prj, create=True)
    ids, place = calls[-1]
    assert ids == ["c5"] and place is not None
    xy = place.to_xy(np.array([0.0, 0.4, 0.8]))
    assert np.allclose(xy, [[0.0, 0.24], [0.4, 0.24], [0.8, 0.24]], atol=0.011)
    assert np.allclose(place.left(np.array([0.4])), [[0.0, 1.0]], atol=1e-6)
    # the same place its interpretation pieces stand at
    assert np.allclose(xy, provider.channel_place(p, "c5").to_xy(np.array([0.0, 0.4, 0.8])))


def test_one_chosen_channel_is_enough_for_the_swath(setup, monkeypatch):
    """A choice kept from before (some channels ticked) still shows the swath's channel."""
    from groundwork_geophysics.ui.view3d_layers import sync
    store, p, provider, prj = setup
    calls = _painted(monkeypatch)
    _choose(prj, ["c1"])
    sync(store, provider, prj, create=True)
    assert [ids for ids, _place in calls] == [["c3"]]


def test_channels_as_separate_layers_are_pictured_as_chosen(setup, monkeypatch):
    from groundwork_geophysics.ui.view3d_layers import sync
    store, p, provider, prj = setup
    provider.set_channels_separate(p.id, True)
    calls = _painted(monkeypatch)
    _choose(prj, ["c1", "c2"])
    sync(store, provider, prj, create=True)
    assert sorted(calls[-1][0]) == ["c1", "c2"] and calls[-1][1] is None


@pytest.mark.background_reads
def test_the_prepared_picture_is_the_one_the_fill_picks_up(setup, monkeypatch):
    from groundwork_geophysics.ui.view3d_layers import sync
    from groundwork_geophysics.ui.view3d_prepare import pending_3d, run_job3d
    store, p, provider, prj = setup
    provider.layers(p.id)
    provider.set_shown_channel(p.id, "c1")
    _choose(prj, ALL)
    jobs = pending_3d(store, provider, prj)
    assert [j.kind for j in jobs] == ["picture"]
    assert [la.dataset.id for la in jobs[0].layers] == ["c1"] and jobs[0].place is not None
    run_job3d(jobs[0])
    calls = _painted(monkeypatch)
    out = sync(store, provider, prj, create=True)
    assert not calls and list(out["pictures"]) == [p.id]
    assert not pending_3d(store, provider, prj)


# -- Show in 3D… ---------------------------------------------------------------------------
def _rows(dialog):
    top = dialog.tree.topLevelItem(0)
    return [top.child(k) for k in range(top.childCount())]


def test_the_dialog_lists_a_swath_as_one_row(setup):
    from qgis.PyQt.QtCore import Qt
    from groundwork_geophysics.ui.view3d_dialog import SWATH_TIP, View3dDialog
    from groundwork_geophysics.ui.view3d_layers import Choice
    store, p, provider, _prj = setup
    groups = {p.id: provider.channel_group(p.id)}
    dlg = View3dDialog(store, Choice(), channel_groups=groups, with_boreholes=set())
    rows = _rows(dlg)
    assert [r.text(0) for r in rows] == ["Channel 3 · 3 of 5 · on the line"]
    assert SWATH_TIP in rows[0].toolTip(0)
    assert dlg.choice().models == frozenset()
    rows[0].setCheckState(0, Qt.CheckState.Checked)
    choice = dlg.choice()
    assert choice.models == frozenset(ALL)
    assert all(choice.looks[i] == "picture" for i in ALL)
    # another channel is shown while the dialog is open: the row says so
    provider.step_channel(p.id, 1)
    dlg.sync_channels({p.id: provider.channel_group(p.id)})
    # the channel first, the radargram's name after it
    assert _rows(dlg)[0].text(0) == "Channel 4 (Channel 2) · 4 of 5 · 0.12 m right"
    assert dlg.choice().models == frozenset(ALL)
    dlg.deleteLater()


def test_a_swath_some_of_whose_channels_were_chosen_is_ticked(setup):
    from qgis.PyQt.QtCore import Qt
    from groundwork_geophysics.ui.view3d_dialog import View3dDialog
    from groundwork_geophysics.ui.view3d_layers import Choice
    store, p, provider, _prj = setup
    dlg = View3dDialog(store, Choice(frozenset({"c2"})), with_boreholes=set(),
                       channel_groups={p.id: provider.channel_group(p.id)})
    assert _rows(dlg)[0].checkState(0) == Qt.CheckState.Checked
    dlg.tick(set(), set())
    dlg._tick_all(False)
    dlg.tick({"c5"}, set())
    assert _rows(dlg)[0].checkState(0) == Qt.CheckState.Checked
    dlg.deleteLater()


def test_separate_channels_have_a_row_each(setup):
    from groundwork_geophysics.ui.view3d_dialog import View3dDialog
    from groundwork_geophysics.ui.view3d_layers import Choice
    store, p, provider, _prj = setup
    provider.set_channels_separate(p.id, True)
    dlg = View3dDialog(store, Choice(), with_boreholes=set(),
                       channel_groups={p.id: provider.channel_group(p.id)})
    assert len(_rows(dlg)) == 5
    dlg.deleteLater()


def test_profiles_without_heights_are_counted_in_a_line_under_the_list(setup):
    from groundwork_geophysics.ui.view3d_dialog import View3dDialog
    from groundwork_geophysics.ui.view3d_layers import Choice
    store, p, provider, _prj = setup
    dlg = View3dDialog(store, Choice(), with_boreholes=set())
    assert dlg.local_note.isHidden()
    dlg.deleteLater()
    dlg = View3dDialog(store, Choice(), local={p.id}, with_boreholes=set())
    assert not dlg.local_note.isHidden()
    assert dlg.local_note.text() == (
        "1 profile has no heights, so it cannot stand in 3D: choose an elevation model in "
        "Groundwork › Context Layers…, or set Reference Height… in the section panel.")
    dlg.deleteLater()


# -- the plugin ----------------------------------------------------------------------------
def test_a_step_asks_for_the_3d_layers_later_not_at_once(qgis_app, fake_iface, tmp_path,
                                                         monkeypatch):
    from qgis.core import QgsProject
    from groundwork_geophysics import classFactory
    display_render.clear_cache()
    store, p = make_swath(tmp_path)
    prj = QgsProject.instance()
    prj.clear()
    plug = classFactory(fake_iface)
    plug.initGui()
    try:
        plug.set_store(store)
        synced, asked = [], []
        monkeypatch.setattr(plug, "_sync_3d", lambda *a, **k: synced.append(1) or {})
        real = plug._schedule_3d
        monkeypatch.setattr(plug, "_schedule_3d", lambda *a, **k: asked.append(1) or real())
        assert plug.provider.step_channel(p.id, 1)
        assert asked and not synced             # deferred: the step itself does no 3D work
    finally:
        plug.unload()
        prj.removeAllMapLayers()
        prj.clear()
