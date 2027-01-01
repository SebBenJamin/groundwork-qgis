"""The channels of an array radar in the section panel: one row that shows one channel at a
time and steps through them (arrows, keys, the mouse wheel over the row), one look, opacity
and tick for the group, the shown channel and the separate-layers switch kept in the project,
and the pictures of the neighbours made ahead."""
import time
from dataclasses import replace

import numpy as np
import pytest

from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations
from groundwork_geophysics.core.trace_section import DisplayGain
from groundwork_geophysics.section import display_render
from groundwork_geophysics.section.data import SectionDataProvider
from groundwork_geophysics.section.layer_list import (CHANNELS_ROW, FIRST_CHANNEL_TIP,
                                                      LAST_CHANNEL_TIP, NEXT_CHANNEL_TIP,
                                                      PREVIOUS_CHANNEL_TIP, SEPARATE_TEXT,
                                                      LayerList, _ChannelRow, _LayerRow)
from groundwork_geophysics.store.gpkg_store import ProjectStore
from gpr_files import write_dzt, write_ids_dt, write_impulseradar, write_pulseekko

NS = 1e-9
#: dataset id -> how far the channel ran beside the line (m, + to the left); c3 on the line
OFFSETS = {"c1": -0.24, "c2": -0.12, "c3": None, "c4": 0.12, "c5": 0.24}
LEFT_TO_RIGHT = ["c5", "c4", "c3", "c2", "c1"]


def _samples(k: int, n=40, ns=64):
    """Quiet traces with a direct wave at 4 ns and a reflector whose time differs from channel
    to channel."""
    a = np.random.default_rng(k).integers(-3, 4, (n, ns)).astype(np.int16)
    a[:, 4:7] = [400, -600, 300]
    a[:, 15 + 5 * k:17 + 5 * k] = [300, -300]
    return a


def _store(tmp_path, offsets=OFFSETS, extra=()):
    """A profile of 0.8 m with one radargram (40 traces, 64 ns) per entry of ``offsets`` and
    the datasets of ``extra`` after them."""
    store = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    p, s = profile_from_stations("P1", "EPSG:25832", np.array([[0, 0, 500.0], [0.8, 0, 500.0]]))
    store.save_profile(p)
    store.save_station_set(s)
    from groundwork_geophysics import readers
    for k, (did, offset) in enumerate(offsets.items()):
        path = write_dzt(tmp_path / f"CH{k + 1:02d}.DZT", _samples(k), 64.0)
        options = {"velocity": 1.0e8, "time_zero": 4 * NS}
        if offset is not None:
            options["lateral_offset"] = offset
        mt, sha = file_fingerprint(path)
        store.save_dataset(Dataset(did, p.id, s.id, "gpr_section", str(path), mt, sha, "gssi_dzt",
                                   options, readers.read(path, reader="gssi_dzt").provenance,
                                   name=f"Channel {k + 1}"))
    for d in extra:
        store.save_dataset(replace(d, profile_id=p.id, station_set_id=s.id))
    return store, p


@pytest.fixture
def array(tmp_path):
    """(store, profile) with five channels, c5 leftmost ... c1 rightmost, c3 on the line."""
    display_render.clear_cache()
    return _store(tmp_path)


@pytest.fixture
def listed(qgis_app, array):
    """(LayerList, provider, profile) showing the array's profile."""
    store, p = array
    prov = SectionDataProvider(store)
    prov.active_profile_id = p.id                   # open in the section: every channel read
    ll = LayerList()
    ll.resize(280, 300)
    ll.set_layers(prov, prov.layers(p.id))
    ll.show()
    qgis_app.processEvents()
    yield ll, prov, p
    ll.close()
    ll.deleteLater()
    qgis_app.processEvents()


def _visible(prov, p):
    return [la.dataset.id for la in prov.layers(p.id) if la.style.visible]


def _wait(app, cond, timeout_s=20.0):
    end = time.perf_counter() + timeout_s
    while time.perf_counter() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.002)
    return False


def _action(menu, text):
    return next((a for a in menu.actions() if a.text() == text), None)


# -- the provider ----------------------------------------------------------------------------
def test_exactly_one_channel_of_a_group_is_drawn(array):
    store, p = array
    prov = SectionDataProvider(store)
    told = []
    prov.on_style.append(lambda: told.append(1))
    group = prov.channel_group(p.id)
    assert group.ids == LEFT_TO_RIGHT and group.current.dataset_id == "c3"
    assert len(prov.layers(p.id)) == 5                  # every channel is still a layer
    assert _visible(prov, p) == ["c3"]
    shown = prov.shown_channel(p.id)
    assert (shown.dataset_id, shown.offset, shown.name) == ("c3", 0.0, "Channel 3")
    # nothing is rewritten by looking: the styles kept are each channel's own, and the
    # project is not told
    assert all(prov.styles()[i].visible for i in prov.styles()) and not told


def test_stepping_changes_styles_only_and_stops_at_the_ends(array):
    store, p = array
    before = {d.id: d for d in store.datasets(p.id)}
    prov = SectionDataProvider(store)
    prov.layers(p.id)
    redrawn, channel = [], []
    prov.on_change.append(lambda: redrawn.append(1))
    prov.on_channel.append(lambda pid, did: channel.append((pid, did)))
    assert prov.step_channel(p.id, 1) and _visible(prov, p) == ["c2"]
    assert prov.step_channel(p.id, 1) and _visible(prov, p) == ["c1"]
    assert not prov.step_channel(p.id, 1)               # the last channel of the swath
    assert _visible(prov, p) == ["c1"] and prov.shown_channel(p.id).offset == -0.24
    assert channel == [(p.id, "c2"), (p.id, "c1")]
    assert not redrawn                                  # the panel draws it from its last drawing
    for _ in range(4):
        prov.step_channel(p.id, -1)
    assert not prov.step_channel(p.id, -1) and _visible(prov, p) == ["c5"]
    assert not prov.set_shown_channel(p.id, "c5")       # shown already
    assert not prov.set_shown_channel(p.id, "nothing")
    # the datasets are as they were: nothing renamed, reordered or rewritten
    after = store.datasets(p.id)
    assert [d.id for d in after] == list(before) and all(d == before[d.id] for d in after)
    assert prov.channel_settings() == {p.id: {"shown": "c5"}}


def test_a_group_of_different_looks_takes_the_look_of_the_channel_shown_first(array):
    store, p = array
    own = {"c3": 90.0, "c1": 50.0}
    prov = SectionDataProvider(store, styles={
        i: replace(SectionDataProvider(store).style(i), clip_percent=c) for i, c in own.items()})
    layers = {la.dataset.id: la for la in prov.layers(p.id)}
    assert {la.style.clip_percent for la in layers.values()} == {90.0}
    assert prov.style("c1").clip_percent == 50.0        # kept until the user changes something
    assert prov.drawn_style(store.dataset("c1") if hasattr(store, "dataset") else
                            next(d for d in store.datasets(p.id) if d.id == "c1")
                            ).clip_percent == 90.0
    prov.set_shown_channel(p.id, "c1")
    assert prov.style("c1").clip_percent == 90.0 and prov.style("c1").visible
    assert not prov.style("c3").visible
    assert {la.style.clip_percent for la in prov.layers(p.id)} == {90.0}


def test_a_group_shares_one_look_and_each_channel_keeps_its_own_time_zero(array):
    store, p = array
    d2 = next(d for d in store.datasets(p.id) if d.id == "c2")
    store.save_dataset(replace(d2, reader_options={**d2.reader_options, "time_zero": 9 * NS}))
    prov = SectionDataProvider(store)
    prov.layers(p.id)
    gain = DisplayGain(agc_window=20e-9)
    prov.set_group_style(p.id, replace(prov.style("c3"), gain=gain, clip_percent=75.0,
                                       max_depth=1.5, opacity=0.4))
    for did in LEFT_TO_RIGHT:
        st = prov.style(did)
        assert (st.gain, st.clip_percent, st.max_depth, st.opacity) == (gain, 75.0, 1.5, 0.4)
        assert st.visible == (did == "c3")
    prov.step_channel(p.id, 1)
    layers = {la.dataset.id: la for la in prov.layers(p.id)}
    assert layers["c2"].style.visible and layers["c2"].style.gain == gain
    assert layers["c2"].traces.time_zero == pytest.approx(9 * NS)
    assert layers["c3"].traces.time_zero == pytest.approx(4 * NS)


def test_a_hidden_group_stays_hidden_while_stepping(array):
    store, p = array
    prov = SectionDataProvider(store)
    prov.layers(p.id)
    prov.set_group_style(p.id, replace(prov.style("c3"), visible=False, opacity=0.5))
    assert _visible(prov, p) == []
    prov.step_channel(p.id, -1)
    assert _visible(prov, p) == [] and prov.shown_channel(p.id).dataset_id == "c4"
    prov.set_group_style(p.id, replace(prov.style("c4"), visible=True))
    assert _visible(prov, p) == ["c4"] and prov.style("c4").opacity == 0.5


def test_removing_the_shown_channel_shows_the_middle_one_again(array):
    store, p = array
    prov = SectionDataProvider(store, channels={p.id: {"shown": "c1"}})
    assert prov.shown_channel(p.id).dataset_id == "c1"
    prov.remove_dataset("c1")
    assert prov.channel_settings() == {}
    assert prov.channel_group(p.id).ids == ["c5", "c4", "c3", "c2"]
    assert prov.shown_channel(p.id).dataset_id == "c3"


def test_a_step_is_drawn_from_the_last_snapshot_without_reading_the_store(array, monkeypatch):
    store, p = array
    prov = SectionDataProvider(store)
    xy = np.asarray(p.xy, float)
    first = prov.snapshot_for(xy)
    assert [la.dataset.id for la in first.layers if la.style.visible] == ["c3"]
    prov.step_channel(p.id, 1)

    def refuse(*_a, **_k):
        raise AssertionError("the store was read for a step")
    with monkeypatch.context() as m:
        for name in ("datasets", "profiles", "profile", "station_sets"):
            m.setattr(store, name, refuse)
        stepped = prov.snapshot_for(xy)
    assert [la.dataset.id for la in stepped.layers if la.style.visible] == ["c2"]
    assert stepped.topo is first.topo                   # the rest is the last snapshot's
    # the next drawing (a pan, a zoom) reads as ever, and any other change ends the short cut
    assert prov.snapshot_for(xy) is not stepped
    prov.step_channel(p.id, 1)
    prov.notify_redraw()
    with monkeypatch.context() as m:
        m.setattr(store, "datasets", refuse)
        with pytest.raises(AssertionError):
            prov.snapshot_for(xy)


# -- kept in the project ---------------------------------------------------------------------
def test_the_shown_channel_and_the_switch_survive_saving_and_reopening(qgis_app, array, tmp_path):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.style_store import (load_channels, load_styles,
                                                           save_channels, save_styles)
    store, p = array
    prj = QgsProject()
    assert load_channels(prj) == {}                     # an old project: no entry
    prov = SectionDataProvider(store)
    prov.on_style.append(lambda: save_styles(prj, prov.styles()))
    prov.on_style.append(lambda: save_channels(prj, prov.channel_settings()))
    prov.layers(p.id)
    prov.set_group_style(p.id, replace(prov.style("c3"), clip_percent=80.0))
    prov.step_channel(p.id, -1)
    prov.step_channel(p.id, -1)
    path = str(tmp_path / "kept.qgz")
    assert prj.write(path)
    again = QgsProject()
    assert again.read(path)
    assert load_channels(again) == {p.id: {"shown": "c5"}}
    reopened = SectionDataProvider(store, styles=load_styles(again),
                                   channels=load_channels(again))
    assert reopened.shown_channel(p.id).dataset_id == "c5"
    assert _visible(reopened, p) == ["c5"]
    assert {la.style.clip_percent for la in reopened.layers(p.id)} == {80.0}
    # the switch
    reopened.on_style.append(lambda: save_channels(again, reopened.channel_settings()))
    reopened.set_channels_separate(p.id, True)
    assert again.write(path)
    third = QgsProject()
    assert third.read(path)
    assert load_channels(third) == {p.id: {"shown": "c5", "separate": True}}
    separate = SectionDataProvider(store, styles=load_styles(third),
                                   channels=load_channels(third))
    assert separate.channels_separate(p.id) and separate.channel_group(p.id) is None
    assert separate.shown_channel(p.id) is None
    assert separate.channels(p.id).ids == LEFT_TO_RIGHT
    third.setDirty(False)
    save_channels(third, separate.channel_settings())   # unchanged: the project stays clean
    assert not third.isDirty()


def test_an_unusable_channels_entry_is_left_out(qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.style_store import (CHANNELS_KEY, SCOPE, load_channels)
    prj = QgsProject()
    for text in ("not json", "[]", '{"p1": "c1"}', '{"p1": {"shown": 3}}', '{"p1": {}}'):
        prj.writeEntry(SCOPE, CHANNELS_KEY, text)
        assert load_channels(prj) == {}
    prj.writeEntry(SCOPE, CHANNELS_KEY, '{"p1": {"shown": "c1", "separate": 1, "x": 2}}')
    assert load_channels(prj) == {"p1": {"shown": "c1"}}


# -- the row ---------------------------------------------------------------------------------
def test_the_channels_share_one_row_that_says_where_the_shown_one_stands(listed):
    ll, prov, p = listed
    assert list(ll._rows) == [CHANNELS_ROW] and ll.dataset_ids() == ["c3"]
    row = ll._rows[CHANNELS_ROW]
    assert isinstance(row, _ChannelRow)
    assert row.check.full_text() == "Channel 3" and row.check.isChecked()
    assert row.position.text() == "3 of 5 · on the line"
    assert "on the line" in row.position.toolTip()
    assert row.previous_button.isEnabled() and row.next_button.isEnabled()
    assert row.previous_button.toolTip() == PREVIOUS_CHANNEL_TIP
    assert row.next_button.toolTip() == NEXT_CHANNEL_TIP
    assert "Shift+Page Up" in PREVIOUS_CHANNEL_TIP and "Shift+Page Down" in NEXT_CHANNEL_TIP
    assert "Left arrow key" in PREVIOUS_CHANNEL_TIP and "Right arrow key" in NEXT_CHANNEL_TIP
    # the usual controls of a row
    assert row.opacity.isEnabled() and row.scale_button.full_text().startswith("clip 98 %")


def test_the_arrows_step_and_are_off_at_the_ends_with_the_reason(listed):
    ll, prov, p = listed
    row = ll._rows[CHANNELS_ROW]
    row.previous_button.click()
    assert ll.dataset_ids() == ["c4"] and row.check.full_text() == "Channel 4"
    assert row.position.text() == "2 of 5 · 0.12 m left"
    assert "0.12 m to the left of the line" in row.position.toolTip()
    row.previous_button.click()
    assert row.position.text() == "1 of 5 · 0.24 m left"
    assert not row.previous_button.isEnabled()
    assert row.previous_button.toolTip() == FIRST_CHANNEL_TIP
    assert row.next_button.isEnabled()
    assert not ll.step_channel(-1) and prov.shown_channel(p.id).dataset_id == "c5"
    for _ in range(4):
        row.next_button.click()
    assert row.position.text() == "5 of 5 · 0.24 m right" and row.check.full_text() == "Channel 1"
    assert "0.24 m to the right of the line" in row.position.toolTip()
    assert not row.next_button.isEnabled() and row.next_button.toolTip() == LAST_CHANNEL_TIP
    assert row.previous_button.isEnabled()
    assert ll._rows[CHANNELS_ROW] is row                # the same row all along
    assert _visible(prov, p) == ["c1"]


def _wheel(widget, delta):
    from qgis.PyQt.QtCore import QPoint, QPointF, Qt
    from qgis.PyQt.QtGui import QWheelEvent
    from qgis.PyQt.QtWidgets import QApplication
    pos = QPointF(widget.width() / 2, widget.height() / 2)
    event = QWheelEvent(pos, widget.mapToGlobal(pos), QPoint(0, 0), QPoint(0, delta),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)
    return event


def test_the_wheel_over_the_row_steps_and_stops_at_the_last_channel(listed):
    ll, prov, p = listed
    row = ll._rows[CHANNELS_ROW]
    # (over the name, the position and the arrows Qt passes a real wheel event on to the
    # row; an event made here is not passed on, so it is sent to the row itself)
    _wheel(row, -120)                                   # towards the user: the next channel
    assert ll.dataset_ids() == ["c2"]
    _wheel(row, 120)
    assert ll.dataset_ids() == ["c3"]
    opacity = row.opacity.value()
    _wheel(row.opacity, -120)                           # over the slider too: a step, no fading
    assert ll.dataset_ids() == ["c2"] and row.opacity.value() == opacity
    _wheel(row, -60)                                    # half a notch of a fine wheel: not yet
    assert ll.dataset_ids() == ["c2"]
    _wheel(row, -60)
    assert ll.dataset_ids() == ["c1"]
    event = _wheel(row, -360)                           # at the end: taken, nothing scrolls on
    assert ll.dataset_ids() == ["c1"] and event.isAccepted()


def test_stepping_never_changes_the_width_of_the_list(listed):
    ll, prov, p = listed
    row = ll._rows[CHANNELS_ROW]
    widths, places = set(), set()
    for step in (-1, -1, 1, 1, 1, 1):
        ll.step_channel(step)
        widths.add((ll.minimumWidth(), ll.sizeHint().width(), row.widths(), row.name_width()))
        places.add((row.position.width(), row.next_button.x(), row.previous_button.x()))
    assert len(widths) == 1 and len(places) == 1
    # no wider than an ordinary row of the same name and look would make the list
    plain = _LayerRow(ll._layers["c1"], ll)
    plain.handle.setVisible(False)                      # one row: no handle, as the group's
    try:
        assert row.widths()[0] == plain.widths()[0]
        assert row.minimumSizeHint().width() == plain.minimumSizeHint().width()
    finally:
        plain.deleteLater()


def test_the_tick_and_the_opacity_belong_to_the_group(listed):
    ll, prov, p = listed
    row = ll._rows[CHANNELS_ROW]
    row.check.setChecked(False)
    assert _visible(prov, p) == []
    ll.step_channel(1)
    assert not row.check.isChecked() and _visible(prov, p) == []
    row.check.setChecked(True)
    assert _visible(prov, p) == ["c2"]
    ll.set_opacity("c2", 0.3)
    ll.step_channel(1)
    assert row.opacity.value() == 30
    assert [la.style.opacity for la in prov.layers(p.id)] == [0.3] * 5
    assert _visible(prov, p) == ["c1"]


def test_display_on_the_shown_channel_applies_to_all_channels(listed):
    ll, prov, p = listed
    gain = DisplayGain(agc_window=15e-9, reverse_polarity=True)
    ll.set_display("c3", gain=gain, clip_percent=60.0)
    assert all(prov.style(i).gain == gain and prov.style(i).clip_percent == 60.0
               for i in LEFT_TO_RIGHT)
    row = ll._rows[CHANNELS_ROW]
    assert row.scale_button.full_text().startswith("clip 60 %")
    ll.step_channel(-1)
    assert row.scale_button.full_text().startswith("clip 60 %")
    assert ll._layers["c4"].style.gain == gain and ll._layers["c4"].style.visible


def test_the_menu_is_the_shown_channels_with_the_separate_layers_switch(listed):
    from groundwork_geophysics.section.layer_list import (DISPLAY_TEXT, INFO_TEXT,
                                                          MOVE_UP_TEXT)
    ll, prov, p = listed
    menu = ll.row_menu(ll.dataset_ids()[0])
    shown = ll._group.current
    remove = f"Remove {ll._channel_of(shown.dataset_id)} from Profile…"
    assert remove.startswith("Remove Channel ") or remove.startswith("Remove 3 of 5")
    for text in (DISPLAY_TEXT, INFO_TEXT, remove):      # the channel shown is removed
        assert _action(menu, text) is not None
    assert _action(menu, MOVE_UP_TEXT) is None          # one row: no order to change
    switch = _action(menu, SEPARATE_TEXT)
    assert switch.isCheckable() and not switch.isChecked() and switch.toolTip()
    switch.trigger()                                    # the five ordinary rows, as before
    assert list(ll._rows) == ["c5", "c4", "c3", "c2", "c1"]
    assert all(type(r) is _LayerRow for r in ll._rows.values())
    assert [r.check.isChecked() for r in ll._rows.values()] == [True] * 5
    assert prov.channels_separate(p.id) and prov.channel_settings() == {p.id: {"separate": True}}
    assert len(_visible(prov, p)) == 5
    assert not ll.step_channel(1)
    back = _action(ll.row_menu("c2"), SEPARATE_TEXT)
    assert back.isChecked()
    back.trigger()
    assert list(ll._rows) == [CHANNELS_ROW] and _visible(prov, p) == ["c3"]
    assert prov.channel_settings() == {}


def test_the_row_of_channels_moves_as_one_among_other_layers(qgis_app, tmp_path):
    display_render.clear_cache()
    import shutil
    from pathlib import Path
    src = tmp_path / "f001_res.dat"
    shutil.copy(Path(__file__).resolve().parents[1] / "fixtures" / "ert" / "f001_res.dat", src)
    mt, sha = file_fingerprint(src)
    model = Dataset("m1", "", "", "ert_model", str(src), mt, sha, "r2_res_dat",
                    {"z_kind": "depth"}, {}, name="Model")
    store, p = _store(tmp_path, extra=[model])
    prov = SectionDataProvider(store)
    ll = LayerList()
    try:
        ll.set_layers(prov, prov.layers(p.id))
        assert list(ll._rows) == ["m1", CHANNELS_ROW]   # the model was added last: on top
        assert type(ll._rows["m1"]) is _LayerRow
        assert _action(ll.row_menu("m1"), SEPARATE_TEXT) is None
        ll.move_layer("c3", "top")
        assert list(ll._rows) == [CHANNELS_ROW, "m1"]
        order = prov.layer_orders()[p.id]               # bottom first
        assert order[0] == "m1" and sorted(order[1:]) == sorted(LEFT_TO_RIGHT)
        assert [la.dataset.id for la in prov.layers(p.id)] == order
        ll.move_to_row("m1", 0)
        assert list(ll._rows) == ["m1", CHANNELS_ROW]
    finally:
        ll.close()
        ll.deleteLater()
        qgis_app.processEvents()


# -- profiles without a group look as before -------------------------------------------------
@pytest.mark.parametrize("offsets", [{"g1": None}, {"g1": 0.3}, {"g1": None, "g2": None},
                                     {"g1": 0.0, "g2": 0.0}])
def test_radargrams_that_form_no_group_keep_their_ordinary_rows(qgis_app, tmp_path, offsets):
    display_render.clear_cache()
    store, p = _store(tmp_path, offsets)
    prov = SectionDataProvider(store)
    assert prov.channel_group(p.id) is None and prov.shown_channel(p.id) is None
    assert prov.channels(p.id) is None
    ll = LayerList()
    try:
        ll.set_layers(prov, prov.layers(p.id))
        assert list(ll._rows) == list(offsets)[::-1] and ll.dataset_ids() == list(ll._rows)
        assert all(type(r) is _LayerRow for r in ll._rows.values())
        assert all(r.layout().count() == 1 for r in ll._rows.values())     # one line of controls
        assert _visible(prov, p) == list(offsets)       # all drawn, over each other
        for did in offsets:
            assert _action(ll.row_menu(did), SEPARATE_TEXT) is None
        assert not ll.step_channel(1) and not prov.step_channel(p.id, 1)
    finally:
        ll.close()
        ll.deleteLater()
        qgis_app.processEvents()


# -- the section panel -----------------------------------------------------------------------
@pytest.fixture
def panel(qgis_app, array, make_dock):
    """(dock, provider, profile) with the array's profile open and drawn."""
    store, p = array
    dock = make_dock(store)
    dock._warm_channels = lambda: None                  # the tests about it switch it on
    dock.open_profile(p.id)
    assert _drawn(qgis_app, dock, None)
    return dock, dock.provider, p


def _drawn(app, dock, old):
    """Wait until the panel has handed over results newer than ``old`` and is idle."""
    source = dock._source
    return _wait(app, lambda: source.last_results is not None
                 and source.last_results is not old and not dock.is_busy())


def _shown_in(results):
    return [la.dataset.id for la in results.snapshot.layers if la.style.visible]


def test_the_keys_step_while_the_panel_has_the_keyboard(qgis_app, panel):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QKeySequence
    dock, prov, p = panel
    changed = []
    dock.channel_changed.connect(lambda pid, did: changed.append((pid, did)))
    for shortcut in (dock.previous_channel_shortcut, dock.next_channel_shortcut):
        assert shortcut.context() == Qt.ShortcutContext.WidgetWithChildrenShortcut
    assert dock.next_channel_shortcut.key() == QKeySequence("Shift+PgDown")
    assert dock.previous_channel_shortcut.key() == QKeySequence("Shift+PgUp")
    # Page Up and Page Down alone still step through the profiles
    assert dock.next_shortcut.key() == QKeySequence("PgDown")
    old = dock._source.last_results
    dock.next_channel_shortcut.activated.emit()
    assert dock.shown_channel().dataset_id == "c2" and dock.shown_channel().offset == -0.12
    assert changed == [(p.id, "c2")]
    assert dock.layer_list._rows[CHANNELS_ROW].position.text() == "4 of 5 · 0.12 m right"
    assert _drawn(qgis_app, dock, old) and _shown_in(dock._source.last_results) == ["c2"]
    dock.previous_channel_shortcut.activated.emit()
    assert dock.shown_channel().dataset_id == "c3"
    assert dock.current_profile_id() == p.id


def _key(app, widget, key):
    from qgis.PyQt.QtTest import QTest
    QTest.keyClick(widget, key)
    app.processEvents()


def test_the_arrow_keys_step_while_the_section_has_the_keyboard(qgis_app, panel):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    dock, prov, p = panel
    QTest.mouseClick(dock.canvas.viewport(), Qt.MouseButton.LeftButton)   # a click: focus
    qgis_app.processEvents()
    assert qgis_app.focusWidget() is dock.canvas
    assert dock.shown_channel().dataset_id == "c3"
    _key(qgis_app, dock.canvas, Qt.Key.Key_Right)
    assert dock.shown_channel().dataset_id == "c2"          # as the row's arrow to the right
    _key(qgis_app, dock.canvas, Qt.Key.Key_Left)
    _key(qgis_app, dock.canvas, Qt.Key.Key_Left)
    assert dock.shown_channel().dataset_id == "c4"
    for _ in range(5):                                      # stops at the end of the swath
        _key(qgis_app, dock.canvas, Qt.Key.Key_Left)
    assert dock.shown_channel().dataset_id == "c5"
    # Shift+Page Down is still there
    _key(qgis_app, dock.canvas, Qt.Key.Key_Right)
    assert dock.shown_channel().dataset_id == "c4"
    row = dock.layer_list._rows[CHANNELS_ROW]
    assert "Left arrow key" in row.previous_button.toolTip() or \
        "Left arrow key" in PREVIOUS_CHANNEL_TIP
    assert "Right arrow key" in NEXT_CHANNEL_TIP


def test_a_click_on_the_rows_arrow_gives_the_keyboard_to_the_row(qgis_app, panel):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    dock, prov, p = panel
    row = dock.layer_list._rows[CHANNELS_ROW]
    QTest.mouseClick(row.next_button, Qt.MouseButton.LeftButton)
    qgis_app.processEvents()
    assert dock.shown_channel().dataset_id == "c2"
    assert qgis_app.focusWidget() is row
    _key(qgis_app, row, Qt.Key.Key_Right)
    assert dock.shown_channel().dataset_id == "c1"


def test_the_arrow_keys_stay_a_fields_own_while_it_is_typed_in(qgis_app, panel):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QAbstractSpinBox, QComboBox, QLineEdit
    dock, prov, p = panel
    row = dock.layer_list._rows[CHANNELS_ROW]
    fields = [w for kind in (QLineEdit, QAbstractSpinBox, QComboBox)
              for w in dock.findChildren(kind) if w.isVisible() and w.isEnabled()]
    assert fields
    tried = set()
    for field in fields + [row.opacity]:
        field.setFocus()
        qgis_app.processEvents()
        if qgis_app.focusWidget() is not field:
            continue
        tried.add(type(field).__name__)
        assert not dock.next_arrow_shortcut.isEnabled(), type(field).__name__
        _key(qgis_app, field, Qt.Key.Key_Right)
        _key(qgis_app, field, Qt.Key.Key_Left)
        _key(qgis_app, field, Qt.Key.Key_Left)
        assert dock.shown_channel().dataset_id == "c3", type(field).__name__
    assert len(tried) >= 3 and "QSlider" in tried, tried
    dock.canvas.setFocus()
    qgis_app.processEvents()
    assert dock.next_arrow_shortcut.isEnabled()


def test_the_arrow_keys_do_not_step_while_a_tool_is_in_the_middle_of_an_action(qgis_app, panel):
    from qgis.PyQt.QtCore import Qt
    dock, prov, p = panel
    dock.canvas.setFocus()
    qgis_app.processEvents()

    class Drawing:                                          # a tool with points set
        points = [(0.1, 499.0)]

    dock.canvas.tool = lambda: Drawing()
    try:
        _key(qgis_app, dock.canvas, Qt.Key.Key_Right)
        assert dock.shown_channel().dataset_id == "c3"
    finally:
        del dock.canvas.tool
    _key(qgis_app, dock.canvas, Qt.Key.Key_Right)
    assert dock.shown_channel().dataset_id == "c2"


def test_the_arrow_keys_are_left_alone_without_a_row_of_channels(qgis_app, panel, tmp_path):
    from qgis.PyQt.QtCore import Qt
    dock, prov, p = panel
    dock.canvas.setFocus()
    dock.layer_list.set_channels_separate(p.id, True)       # separate layers: no such row
    dock._refresh_now()
    qgis_app.processEvents()
    assert not dock.layer_list.has_channel_row()
    assert not dock.next_arrow_shortcut.isEnabled()
    assert not dock.previous_arrow_shortcut.isEnabled()
    _key(qgis_app, dock.canvas, Qt.Key.Key_Right)
    assert prov.channels(p.id).current.dataset_id == "c3"
    dock.layer_list.set_channels_separate(p.id, False)
    dock._refresh_now()
    qgis_app.processEvents()
    assert dock.next_arrow_shortcut.isEnabled()
    from swath_store import add_dzt, add_profile            # a profile without an array
    plain, s = add_profile(prov.store, "Plain")
    add_dzt(prov.store, tmp_path, plain, s, "one", 1)
    prov.notify_changed()
    dock.open_profile(plain.id)
    dock._refresh_now()
    qgis_app.processEvents()
    assert not dock.layer_list.has_channel_row() and not dock.next_arrow_shortcut.isEnabled()
    before = dock.canvas.visibleDistanceRange()
    _key(qgis_app, dock.canvas, Qt.Key.Key_Right)
    after = dock.canvas.visibleDistanceRange()
    assert (after.lower(), after.upper()) == (before.lower(), before.upper())
    assert dock.current_profile_id() == plain.id


def test_stepping_keeps_the_view(qgis_app, panel):
    dock, prov, p = panel
    dock.fit.user_navigated()
    dock.canvas.setVisiblePlotRange(0.2, 0.6, 498.5, 500.2)
    assert _wait(qgis_app, lambda: not dock.is_busy())
    qgis_app.processEvents()

    def view():
        d, e = dock.canvas.visibleDistanceRange(), dock.canvas.visibleElevationRange()
        return tuple(round(v, 6) for v in (d.lower(), d.upper(), e.lower(), e.upper()))
    before = view()
    for step in (1, 1, -1):
        old = dock._source.last_results
        assert dock.step_channel(step)
        assert _drawn(qgis_app, dock, old)
        qgis_app.processEvents()
        assert view() == before
    # and an untouched, fitted view is not fitted anew either
    dock.zoom_full()
    assert _wait(qgis_app, lambda: not dock.is_busy())
    qgis_app.processEvents()
    fitted = view()
    old = dock._source.last_results
    dock.step_channel(1)
    assert _drawn(qgis_app, dock, old)
    qgis_app.processEvents()
    assert view() == fitted


def test_only_the_last_of_a_burst_of_steps_is_drawn(qgis_app, panel, monkeypatch):
    dock, prov, p = panel
    source = dock._source
    made = []
    real = type(source).createProfileGenerator

    def counted(self, request):
        generator = real(self, request)
        made.append(_shown_in_snapshot(generator))
        return generator

    def _shown_in_snapshot(generator):
        return [la.dataset.id for la in generator._snapshot.layers if la.style.visible]
    monkeypatch.setattr(type(source), "createProfileGenerator", counted)
    old = source.last_results
    for step in (-1, -1, 1, 1, 1):                      # faster than any drawing
        assert dock.step_channel(step)
    assert made == []                                   # nothing drawn per step
    assert _drawn(qgis_app, dock, old)
    assert made == [["c2"]]                             # one drawing, of the last channel
    assert _shown_in(source.last_results) == ["c2"]
    assert dock.layer_list._rows[CHANNELS_ROW].check.full_text() == "Channel 2"


def test_a_step_tells_nobody_but_the_channel_listeners(qgis_app, panel):
    dock, prov, p = panel
    others = []
    prov.on_change.append(lambda: others.append(1))
    old = dock._source.last_results
    dock.step_channel(1)
    assert _drawn(qgis_app, dock, old)
    assert not others


def test_the_neighbours_of_the_shown_channel_are_made_ready(qgis_app, panel):
    dock, prov, p = panel
    del dock._warm_channels                             # as the panel does it
    layers = {la.dataset.id: la for la in dock._current_layers()}

    def ready(did):
        la = layers[did]
        return display_render.has_picture(replace(la, style=replace(la.style, visible=True)))
    assert ready("c3") and not ready("c2") and not ready("c4")
    dock._warm_channels()
    assert _wait(qgis_app, lambda: ready("c2") and ready("c4"))
    assert _wait(qgis_app, lambda: not dock._warmer.busy)
    assert not ready("c1") and not ready("c5")          # only the two next to it
    # a step onto a ready channel makes nothing; afterwards its other neighbour gets ready
    made = []
    real = display_render._make_grids
    display_render._make_grids = lambda *a, **k: (made.append(1), real(*a, **k))[1]
    try:
        old = dock._source.last_results
        dock.step_channel(1)
        assert _drawn(qgis_app, dock, old) and _shown_in(dock._source.last_results) == ["c2"]
        assert made == [] or ready("c1")                # nothing made for c2 itself
        assert _wait(qgis_app, lambda: ready("c1"))
        assert _wait(qgis_app, lambda: not dock._warmer.busy)
    finally:
        display_render._make_grids = real
    assert len(display_render._traces) >= 4             # the stepped-past ones are kept too


def test_a_big_neighbour_is_not_made_ahead(qgis_app, panel, monkeypatch):
    dock, prov, p = panel
    del dock._warm_channels
    monkeypatch.setattr(display_render, "PRELOAD_MAX_BYTES", 100)
    asked = []
    monkeypatch.setattr(dock._warmer, "request", lambda layers: asked.append(list(layers)))
    dock._warm_channels()
    assert asked == [[]]
    monkeypatch.setattr(display_render, "PRELOAD_MAX_BYTES", 10 ** 9)
    dock._warm_channels()
    assert [la.dataset.id for la in asked[-1]] == ["c4", "c2"]
    assert all(la.style.visible for la in asked[-1])


def _slow_grids(monkeypatch, made, seconds=0.4):
    """``_make_grids`` that takes at least ``seconds`` and counts its calls in ``made``."""
    real = display_render._make_grids

    def slow(*a, **k):
        made.append(1)
        time.sleep(seconds)
        return real(*a, **k)
    monkeypatch.setattr(display_render, "_make_grids", slow)


def test_a_picture_asked_for_twice_at_once_is_made_once(make_trace_layer, monkeypatch):
    import threading
    display_render.clear_cache()
    made = []
    _slow_grids(monkeypatch, made)
    layer = make_trace_layer(did="twice")
    got = []
    threads = [threading.Thread(target=lambda: got.append(display_render._entry(layer)))
               for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert len(got) == 3 and len(made) == 1             # made by one, the others waited
    assert got[0] is got[1] is got[2]
    assert not display_render._making
    display_render.clear_cache()


def test_a_picture_whose_making_failed_is_made_by_the_one_waiting(make_trace_layer, monkeypatch):
    import threading
    display_render.clear_cache()
    real = display_render._make_grids
    calls = []

    def first_fails(*a, **k):
        calls.append(1)
        time.sleep(0.3)
        if len(calls) == 1:
            raise MemoryError("first")
        return real(*a, **k)
    monkeypatch.setattr(display_render, "_make_grids", first_fails)
    layer = make_trace_layer(did="retry")
    outcome = []

    def ask():
        try:
            outcome.append(display_render._entry(layer))
        except MemoryError:
            outcome.append(None)
    threads = [threading.Thread(target=ask) for _ in range(2)]
    for t in threads:
        t.start()
        time.sleep(0.05)
    for t in threads:
        t.join(20)
    assert sorted(o is None for o in outcome) == [False, True] and len(calls) == 2
    display_render.clear_cache()


def test_a_new_gain_keeps_the_old_drawing_until_its_picture_is_ready(qgis_app, panel,
                                                                    monkeypatch):
    dock, prov, p = panel
    dock._prepares = lambda: True                       # as in QGIS, where the panel reads
    source = dock._source
    old = source.last_results
    made, generated = [], []
    _slow_grids(monkeypatch, made, 0.6)
    real = type(source).createProfileGenerator
    monkeypatch.setattr(type(source), "createProfileGenerator",
                        lambda self, request: (generated.append(1), real(self, request))[1])
    look = prov.style(prov.shown_channel(p.id).dataset_id)
    prov.set_group_style(p.id, replace(look, gain=replace(look.gain, reverse_polarity=True)))
    assert _wait(qgis_app, lambda: dock._preparer.busy)
    # the picture is made in the background: the section still shows the last drawing, no
    # new drawing (which would show nothing until it is done) has started
    assert dock.is_busy() and source.last_results is old and not generated
    assert _drawn(qgis_app, dock, old)
    new = source.last_results
    assert _shown_in(new) == ["c3"] and made == [1]     # made once, before it was drawn
    assert generated
    shown = next(la for la in new.snapshot.layers if la.style.visible)
    assert shown.style.gain.reverse_polarity and display_render.has_picture(shown)


def test_a_step_to_a_picture_not_made_keeps_the_old_drawing_until_it_is(qgis_app, panel,
                                                                       monkeypatch):
    dock, prov, p = panel
    dock._prepares = lambda: True
    source = dock._source
    old = source.last_results
    made = []
    _slow_grids(monkeypatch, made, 0.6)
    assert dock.step_channel(1)
    assert _wait(qgis_app, lambda: dock._preparer.busy)
    assert source.last_results is old and dock.is_busy()
    assert _drawn(qgis_app, dock, old) and _shown_in(source.last_results) == ["c2"]
    assert made == [1]
    # a step onto a picture that is ready is drawn at once, nothing made in the background
    assert dock.step_channel(-1)
    qgis_app.processEvents()
    assert not dock._preparer.busy


def test_the_next_channel_is_made_first_when_stepping_on(qgis_app, panel, monkeypatch):
    dock, prov, p = panel
    del dock._warm_channels
    monkeypatch.setattr(display_render, "PRELOAD_MAX_BYTES", 10 ** 9)
    monkeypatch.setattr(display_render, "has_picture", lambda layer: False)
    asked = []
    monkeypatch.setattr(dock._warmer, "request", lambda layers: asked.append(
        [la.dataset.id for la in layers]))
    dock._warm_channels()                               # at c3: the previous one first
    assert asked[-1] == ["c4", "c2"]
    prov.set_shown_channel(p.id, "c2")                  # one step on (to the right)
    dock._warm_channels()
    assert asked[-1] == ["c1", "c3"]
    prov.set_shown_channel(p.id, "c3")                  # and back
    dock._warm_channels()
    assert asked[-1] == ["c4", "c2"]


def test_the_separate_layers_switch_in_the_panel_and_back(qgis_app, panel):
    dock, prov, p = panel
    ll = dock.layer_list
    changed = []
    dock.channel_changed.connect(lambda pid, did: changed.append(did))
    old = dock._source.last_results
    _action(ll.row_menu("c3"), SEPARATE_TEXT).trigger()
    assert _drawn(qgis_app, dock, old)
    assert list(ll._rows) == ["c5", "c4", "c3", "c2", "c1"]
    assert sorted(_shown_in(dock._source.last_results)) == sorted(LEFT_TO_RIGHT)
    assert dock.shown_channel() is None and changed == [None]
    assert not dock.step_channel(1)
    old = dock._source.last_results
    _action(ll.row_menu("c1"), SEPARATE_TEXT).trigger()
    assert _drawn(qgis_app, dock, old)
    assert list(ll._rows) == [CHANNELS_ROW] and _shown_in(dock._source.last_results) == ["c3"]


def test_a_new_plate_takes_the_channel_the_panel_shows(array):
    from groundwork_geophysics.ui.plates_dialog import panel_look
    store, p = array
    prov = SectionDataProvider(store)
    prov.layers(p.id)
    prov.step_channel(p.id, 1)
    look = panel_look(prov, p.id)
    assert [m.dataset_id for m in look.models if m.visible] == ["c2"]
    # before any step too, without anything rewritten
    fresh = SectionDataProvider(store)
    assert [m.dataset_id for m in panel_look(fresh, p.id).models if m.visible] == ["c3"]


# -- the pictures kept in memory -------------------------------------------------------------
def test_small_pictures_are_kept_beyond_four_and_big_ones_are_not(make_trace_layer, monkeypatch):
    display_render.clear_cache()
    for k in range(7):
        display_render.preload(make_trace_layer(did=f"small{k}"))
    assert len(display_render._traces) == 7             # an array's channels all stay
    one = display_render._entry_bytes(next(iter(display_render._traces.values())))
    monkeypatch.setattr(display_render, "_TRACE_CACHE_BYTES", 3 * one)
    display_render.preload(make_trace_layer(did="one more"))
    assert len(display_render._traces) == display_render._TRACE_CACHE_SIZE == 4
    assert list(display_render._traces)[-1][0] == "one more"
    monkeypatch.setattr(display_render, "_TRACE_CACHE_BYTES", 10 ** 12)
    for k in range(30):
        display_render.preload(make_trace_layer(did=f"many{k}"))
    assert len(display_render._traces) == display_render._TRACE_CACHE_MOST
    display_render.clear_cache()


# -- the channel numbers the files state ------------------------------------------------------
def _numbered_store(tmp_path, write, reader, missing=()):
    """A profile with five channels of an array whose files state their channel number:
    channel 1 ran on the right (-0.24 m), channel 5 on the left, as the arrays seen do."""
    from groundwork_geophysics import readers
    store = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    p, s = profile_from_stations("P1", "EPSG:25832", np.array([[0, 0, 500.0], [2.0, 0, 500.0]]))
    store.save_profile(p)
    store.save_station_set(s)
    for k in range(1, 6):
        offset = round(0.12 * (k - 3), 2)
        path = write(tmp_path, k, offset)
        mt, sha = file_fingerprint(path)
        options = {"velocity": 1.0e8, "lateral_offset": offset}
        store.save_dataset(Dataset(f"c{k}", p.id, s.id, "gpr_section", str(path), mt, sha,
                                   reader, options, readers.read(path, reader=reader).provenance,
                                   name=f"file {6 - k}"))       # the names say otherwise
        if k in missing:
            path.unlink()
    return store, p


def _ids(tmp_path, k, offset):
    a = np.random.default_rng(k).integers(-300, 300, (40, 512)).astype(np.int16)
    return write_ids_dt(tmp_path / f"LA0{k}0030.DT", a, channel=k, offset=offset)


def _impulse(tmp_path, k, offset):
    a = np.random.default_rng(k).integers(-300, 300, (40, 64)).astype(np.int16)
    return write_impulseradar(tmp_path / f"Line_001_A0{k}.iprb", a, 64.0, channels=5,
                              ch_x_offset=offset)


@pytest.mark.parametrize("write, reader", [(_ids, "ids_dt"), (_impulse, "impulseradar")])
def test_the_channels_follow_the_numbers_their_files_state(qgis_app, tmp_path, write, reader):
    display_render.clear_cache()
    store, p = _numbered_store(tmp_path, write, reader)
    prov = SectionDataProvider(store)
    group = prov.channel_group(p.id)
    assert group.ids == ["c1", "c2", "c3", "c4", "c5"]  # not from the left: c5 is leftmost
    assert [c.number for c in group.channels] == [1, 2, 3, 4, 5]
    assert group.current.dataset_id == "c3"
    assert prov.step_channel(p.id, 1) and prov.shown_channel(p.id).dataset_id == "c4"
    assert prov.shown_channel(p.id).offset == 0.12
    ll = LayerList()
    ll.resize(280, 300)
    ll.set_layers(prov, prov.layers(p.id))
    row = ll._rows[CHANNELS_ROW]
    assert row.position.text() == "Channel 4 of 5 · 0.12 m left"
    assert "Channel 4 as its file numbers it" in row.position.toolTip()
    assert "0.12 m to the left of the line" in row.position.toolTip()
    row.next_button.click()
    assert row.position.text() == "Channel 5 of 5 · 0.24 m left" and not row.next_button.isEnabled()
    ll.deleteLater()


def test_a_files_channel_number_is_asked_once(tmp_path, monkeypatch):
    from groundwork_geophysics.section import data
    store, p = _numbered_store(tmp_path, _ids, "ids_dt")
    asked = []
    real = data.array_place
    monkeypatch.setattr(data, "array_place",
                        lambda r, f, **k: asked.append(f) or real(r, f, **k))
    prov = SectionDataProvider(store)
    assert prov.channel_group(p.id).numbered and len(asked) == 5
    prov.layers(p.id)
    prov.step_channel(p.id, 1)
    prov.notify_changed()
    prov.layers(p.id)
    assert prov.channel_group(p.id).numbered and len(asked) == 5


def test_a_missing_file_does_not_change_the_order(qgis_app, tmp_path):
    """A project from before channel numbers were kept, one file missing ever since: the
    channel stands among the numbered ones by its distance, and its row does not claim a
    number."""
    display_render.clear_cache()
    store, p = _numbered_store(tmp_path, _ids, "ids_dt", missing=(2,))
    prov = SectionDataProvider(store)
    group = prov.channels(p.id)
    assert group.ids == ["c1", "c2", "c3", "c4", "c5"] and not group.numbered
    assert [c.number for c in group.channels] == [1, 0, 3, 4, 5]
    ll = LayerList()
    ll.resize(280, 300)
    ll.set_layers(prov, prov.layers(p.id))
    row = ll._rows[CHANNELS_ROW]
    assert row.position.text() == "Channel 3 of 5 · on the line"
    row.previous_button.click()
    assert row.position.text() == "2 of 5 · 0.12 m right"         # no number is made up
    assert "its own number is not known" in row.position.toolTip()
    from groundwork_geophysics.section.layer_list import channel_name
    assert channel_name(prov.channels(p.id), "c2") == "file 4"
    assert channel_name(prov.channels(p.id), "c4") == "Channel 4"
    ll.deleteLater()
    _ids(tmp_path, 2, -0.12)                                # the file is back
    prov.notify_changed()
    group = prov.channels(p.id)
    assert group.ids == ["c1", "c2", "c3", "c4", "c5"] and group.numbered


def test_the_numbers_are_kept_with_the_datasets_and_outlast_their_files(tmp_path):
    from pathlib import Path
    store, p = _numbered_store(tmp_path, _ids, "ids_dt")
    before = {d.id: d for d in store.datasets(p.id)}
    assert SectionDataProvider(store).channels(p.id).numbered
    after = {d.id: d for d in store.datasets(p.id)}
    for did, d in after.items():
        kept = d.provenance["array_place"]
        assert kept == {"swath": "LA0030", "channel": int(did[1])}
        rest = {k: v for k, v in d.provenance.items() if k != "array_place"}
        assert rest == before[did].provenance           # nothing else of the record changed
        assert replace(d, provenance=before[did].provenance) == before[did]
    assert [d.id for d in store.datasets(p.id)] == list(before)     # nor their order
    # another session, two files gone: the same order, the same numbers, no file asked
    for did in ("c2", "c5"):
        Path(after[did].source_path).unlink()
    group = SectionDataProvider(store).channels(p.id)
    assert group.ids == ["c1", "c2", "c3", "c4", "c5"] and group.numbered and group.complete


def test_a_kept_number_is_not_asked_of_the_file_again(tmp_path, monkeypatch):
    from groundwork_geophysics.section import data
    store, p = _numbered_store(tmp_path, _ids, "ids_dt")
    SectionDataProvider(store).channels(p.id)
    asked = []
    monkeypatch.setattr(data, "array_place", lambda r, f, **k: asked.append(f))
    assert SectionDataProvider(store).channels(p.id).numbered and not asked


def test_a_store_that_cannot_be_written_still_orders_the_channels(tmp_path, monkeypatch):
    store, p = _numbered_store(tmp_path, _ids, "ids_dt")

    def refused(facts):
        raise RuntimeError("read-only")
    monkeypatch.setattr(store, "remember_facts", refused)
    prov = SectionDataProvider(store)
    assert prov.channels(p.id).numbered
    prov.notify_changed()
    assert prov.channels(p.id).numbered


def test_files_of_a_reader_that_fails_are_no_reason_to_fail(tmp_path, monkeypatch):
    from groundwork_geophysics.section import data
    store, p = _numbered_store(tmp_path, _ids, "ids_dt")

    def broken(reader, path, **_k):
        raise RuntimeError("no")
    monkeypatch.setattr(data, "array_place", broken)
    assert SectionDataProvider(store).channels(p.id).ids == ["c5", "c4", "c3", "c2", "c1"]


def test_combinations_without_channel_numbers_keep_the_count_from_the_left(qgis_app, tmp_path):
    """A pulseEKKO array states no channel numbers and has combinations at the same place:
    each stays a channel of its own, from the left to the right, by name where they share a
    place."""
    from groundwork_geophysics import readers
    display_render.clear_cache()
    store = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    p, s = profile_from_stations("P1", "EPSG:25832", np.array([[0, 0, 500.0], [2.0, 0, 500.0]]))
    store.save_profile(p)
    store.save_station_set(s)
    places = {"a": (0.2, 0.4), "b": (0.4, 0.2), "c": (-0.2, -0.4), "d": (-0.4, -0.2)}
    for k, (did, (rx, tx)) in enumerate(places.items()):
        a = np.random.default_rng(k).normal(0, 100, (20, 64)).astype(np.float32)
        path = write_pulseekko(tmp_path / f"line{k}.dt1", a, 64.0, bytes_per_point=4,
                               rx_x=rx, tx_x=tx, time_of_day=3600.0)
        mt, sha = file_fingerprint(path)
        offset = -(rx + tx) / 2
        store.save_dataset(Dataset(did, p.id, s.id, "gpr_section", str(path), mt, sha,
                                   "pulseekko", {"lateral_offset": offset},
                                   readers.read(path, reader="pulseekko").provenance,
                                   name=f"line{k}"))
    prov = SectionDataProvider(store)
    group = prov.channel_group(p.id)
    assert group.ids == ["c", "d", "a", "b"] and not group.numbered
    ll = LayerList()
    ll.resize(280, 300)
    ll.set_layers(prov, prov.layers(p.id))
    row = ll._rows[CHANNELS_ROW]
    assert row.position.text() == "1 of 4 · 0.30 m left"
    assert "the files state no channel numbers" in row.position.toolTip()
    ll.deleteLater()
