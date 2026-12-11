"""Apply to Other Profiles…: one setting of a radargram, of a swath or of the open profile is
given to the profiles ticked in a list. Only profiles the setting applies to are listed, only
that setting is copied, a value that belongs to a file is taken from each file, the dialog
says what will change, one message says what was done, and Ctrl+Z takes all of it back."""
import numpy as np
import pytest

from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_polyline
from groundwork_geophysics.section import apply_others as ao
from groundwork_geophysics.store.gpkg_store import ProjectStore
from gpr_files import write_ids_dt
from swath_store import CRS, add_profile

STEP = 90e-9 / 512
#: per swath: channel -> the sample its direct wave arrives at (the files state sample 37)
ARRIVALS = {"A": {1: 21, 2: 30, 3: 72}, "B": {1: 25, 2: 40, 3: 60}, "C": {1: 22, 2: 33}}
STATED = 37


class _NoStations:
    id = ""


def _traces(arrival: int) -> np.ndarray:
    a = np.zeros((40, 512), np.int16)
    a[:, arrival:arrival + 3] = (8000, -12000, 6000)
    a[:, 200:202] = (900, -900)
    return a


def _survey(folder, arrivals=ARRIVALS, heights=True):
    """(store, {name: profile}): one swath per entry of ``arrivals``, its channel files in a
    folder of its own, the middle channel on the line; ``heights``: the profiles have
    stations with heights, else they are drawn lines without any (local sections)."""
    from groundwork_geophysics import readers
    store = ProjectStore.create(folder / "p.gpkg", CRS)
    profiles = {}
    for name, channels in arrivals.items():
        if heights:
            p, s = add_profile(store, name, xy=((0.0, 0.0), (2.0, 0.0)))
        else:
            p = profile_from_polyline(name, CRS, np.array([[0.0, 0.0], [2.0, 0.0]]))
            store.save_profile(p)
            s = _NoStations()
        sub = folder / name
        sub.mkdir()
        for k, arrival in channels.items():
            offset = round(0.12 * (k - 2), 2)
            path = write_ids_dt(sub / f"LA{k:02d}0030.D00", _traces(arrival), channel=k,
                                offset=offset, processed=True, start_time_s=STATED * STEP)
            mt, sha = file_fingerprint(path)
            options = {"velocity": 1.0e8}
            if offset:
                options["lateral_offset"] = offset
            store.save_dataset(Dataset(f"{name}{k}", p.id, s.id, "gpr_section", str(path), mt,
                                       sha, "ids_dt", options,
                                       readers.read(path, reader="ids_dt").provenance,
                                       name=path.stem))
        profiles[name] = p
    return store, profiles


class _Bar:
    def __init__(self):
        self.said = []

    def pushInfo(self, _title, text):
        self.said.append(text)


@pytest.fixture
def panel(qgis_app, fake_iface, tmp_path, make_dock):
    """Factory: ``panel(**survey) -> (dock, store, profiles, bar)`` with swath A open, every
    listed profile ticked by the stand-in for the dialog, whose plans are kept in
    ``dock.asked``."""
    def factory(**kw):
        store, profiles = _survey(tmp_path, **kw)
        dock = make_dock(store, fake_iface.mainWindow())
        dock.open_profile(profiles["A"].id)
        qgis_app.processEvents()
        bar = _Bar()
        dock.layer_list.message_bar = bar
        dock.asked = []

        def ask(_parent, plan):
            dock.asked.append(plan)
            return [t.profile_id for t in plan.targets if t.ticked]
        dock.apply_others.ask = ask
        return dock, store, profiles, bar
    return factory


def _options(store) -> dict:
    return {d.id: d.reader_options for d in store.datasets()}


def _undo(dock):
    return dock.interp.undo.stack


def test_velocity_goes_to_the_radargrams_that_have_another_one(panel):
    dock, store, profiles, bar = panel()
    dock.provider.set_options({"A2": {"velocity": 1.12e8}, "C1": {"velocity": 1.12e8}})
    before = _options(store)
    assert dock.apply_others.start("velocity", "A2")
    [plan] = dock.asked
    assert plan.header.startswith("Velocity 0.112 m/ns of ")
    assert [t.text for t in plan.targets] == \
        ["A (this profile, 2 other radargrams)", "B (3 radargrams)", "C (1 radargram)"]
    every = [t.profile_id for t in plan.targets]
    assert plan.will_text(every) == \
        "Velocity 0.112 m/ns will be set on 6 radargrams of 3 profiles."
    assert plan.count_text(every) == "3 profiles, 6 radargrams"
    assert plan.notes == ["1 other radargram has this velocity already."]
    after = _options(store)
    assert {o["velocity"] for o in after.values()} == {1.12e8}
    # only the velocity: everything else each radargram has is its own
    for i, o in after.items():
        assert {k: v for k, v in o.items() if k != "velocity"} == \
            {k: v for k, v in before[i].items() if k != "velocity"}
    assert bar.said == ["Velocity 0.112 m/ns set on 6 radargrams of 3 profiles. " + ao.UNDO_HINT]
    assert _undo(dock).count() == 1                     # one step for all of it
    _undo(dock).undo()
    assert _options(store) == before
    _undo(dock).redo()
    assert _options(store) == after


def test_only_the_ticked_profiles_get_it(panel):
    dock, store, profiles, bar = panel()
    dock.provider.set_options({"A2": {"velocity": 0.9e8}})
    dock.apply_others.ask = lambda _parent, plan: [profiles["C"].id]
    assert dock.apply_others.start("velocity", "A2")
    got = {i: o["velocity"] for i, o in _options(store).items()}
    assert got == {"A1": 1.0e8, "A2": 0.9e8, "A3": 1.0e8, "B1": 1.0e8, "B2": 1.0e8,
                   "B3": 1.0e8, "C1": 0.9e8, "C2": 0.9e8}
    assert bar.said[-1].startswith("Velocity 0.09 m/ns set on 2 radargrams of 1 profile.")


def test_cancelling_changes_nothing(panel):
    dock, store, profiles, bar = panel()
    dock.provider.set_options({"A2": {"velocity": 0.9e8}})
    before = _options(store)
    dock.apply_others.ask = lambda _parent, plan: None
    assert not dock.apply_others.start("velocity", "A2")
    assert _options(store) == before and not bar.said and _undo(dock).count() == 0


def test_nothing_to_do_is_said_instead_of_an_empty_list(panel):
    dock, store, profiles, bar = panel()
    assert not dock.apply_others.start("velocity", "A2")      # all have 0.1 m/ns
    assert not dock.asked
    assert bar.said == [ao.NONE_LEFT["velocity"]]


def test_the_display_goes_to_the_other_swaths_without_reading_their_files(panel, monkeypatch):
    from dataclasses import replace
    dock, store, profiles, bar = panel()
    prov = dock.provider
    shown = prov.channel_group(profiles["A"].id).current.dataset_id
    look = replace(prov.style(shown), clip_percent=97.0, opacity=0.6)
    prov.set_styles({shown: look})
    shown_b = prov.channel_group(profiles["B"].id).current.number
    from groundwork_geophysics import readers

    def no_read(*_a, **_k):
        raise AssertionError("a file was read to apply a display")
    monkeypatch.setattr(readers, "read", no_read)
    assert dock.apply_others.start("look", shown)
    [plan] = dock.asked
    assert [t.text for t in plan.targets] == ["B (3 radargrams)", "C (2 radargrams)"]
    assert "opacity 60 %" in plan.header
    monkeypatch.undo()
    for i in ("B1", "B2", "B3", "C1", "C2"):
        assert prov.style(i).clip_percent == 97.0 and prov.style(i).opacity == 0.6
    assert prov.channel_group(profiles["B"].id).current.number == shown_b   # the channel stays
    assert bar.said == ["Display given to 5 radargrams of 2 profiles. " + ao.UNDO_HINT]
    _undo(dock).undo()
    assert prov.style("B1").clip_percent != 97.0 and prov.style("C2").opacity == 1.0


def test_first_arrival_gives_every_radargram_its_own_value(panel):
    dock, store, profiles, bar = panel()
    dock.provider.set_options({"A1": {"time_zero": 21 * STEP, "time_zero_from": "first_arrival"}})
    steps = []

    class Progress:
        def step(self, i):
            steps.append(i)
            return True

        def close(self):
            steps.append("closed")
    dock.apply_others.progress = lambda _parent, count: Progress()
    before = _options(store)
    assert dock.apply_others.start("time_zero", "A1")
    [plan] = dock.asked
    assert plan.will_text([t.profile_id for t in plan.targets]) == \
        ("Time zero of 7 radargrams of 3 profiles will be measured in each file: every "
         "radargram gets its own first arrival.")
    got = _options(store)
    zeros = {i: round(o["time_zero"] / STEP) for i, o in got.items()}
    assert zeros == {"A1": 21, "A2": 30, "A3": 72, "B1": 25, "B2": 40, "B3": 60, "C1": 22,
                     "C2": 33}                          # never one number for all
    assert {o["time_zero_from"] for o in got.values()} == {"first_arrival"}
    assert steps == [0, 1, 2, 3, 4, 5, 6, "closed"]
    assert bar.said == ["Time zero of 7 radargrams of 3 profiles is now each radargram's own "
                        "first arrival. " + ao.UNDO_HINT]
    assert _undo(dock).count() == 1
    _undo(dock).undo()
    assert _options(store) == before


def test_from_the_file_and_what_is_left_and_why(panel, tmp_path):
    dock, store, profiles, bar = panel()
    dock.provider.set_options({"A1": {"time_zero": 21 * STEP, "time_zero_from": "first_arrival"}})
    (tmp_path / "B" / "LA020030.D00").unlink()          # its file is gone
    kept = _options(store)["B2"]
    assert dock.apply_others.start("time_zero", "A1")
    assert _options(store)["B2"] == kept                # its file is gone: left as it was
    assert bar.said[-1] == ("Time zero of 6 radargrams of 3 profiles is now each radargram's "
                            "own first arrival. 1 left as it was: file not found. "
                            + ao.UNDO_HINT)
    # and back to what each file states, from another radargram
    dock.provider.set_options({"C1": {"time_zero": STATED * STEP, "time_zero_from": "file"}})
    assert dock.apply_others.start("time_zero", "C1")
    got = _options(store)
    assert {round(o["time_zero"] / STEP) for o in got.values()} == {STATED}
    assert {o["time_zero_from"] for o in got.values()} == {"file"}


def test_cancelling_the_measuring_changes_nothing(panel):
    dock, store, profiles, bar = panel()
    dock.provider.set_options({"A1": {"time_zero": 21 * STEP, "time_zero_from": "first_arrival"}})

    class Progress:
        def step(self, i):
            return i < 3

        def close(self):
            pass
    dock.apply_others.progress = lambda _parent, count: Progress()
    before = _options(store)
    assert not dock.apply_others.start("time_zero", "A1")
    assert _options(store) == before and _undo(dock).count() == 0
    assert bar.said == [ao.CANCELLED]


def test_the_time_zero_source_of_an_older_radargram_is_told_from_its_value(panel):
    dock, store, profiles, bar = panel()
    assert dock.apply_others._zero_source("A1") == "file"     # hung at what the file states
    dock.provider.set_options({"A1": {"time_zero": 21 * STEP}})
    assert dock.apply_others._zero_source("A1") == "first_arrival"
    dock.provider.set_options({"A1": {"time_zero": 5e-9}})
    assert not dock.apply_others.start("time_zero", "A1")
    assert bar.said[-1].startswith("It cannot be told where the time zero of ")
    assert not dock.asked


def test_the_shown_channel_by_its_number_and_swaths_without_it_keep_theirs(panel):
    dock, store, profiles, bar = panel()
    prov = dock.provider
    a, b, c = (profiles[n].id for n in "ABC")
    prov.set_shown_channels({a: "A3", b: "B1", c: "C1"})
    assert dock.apply_others.start("channel", "A3")
    [plan] = dock.asked
    assert plan.header == "Channel 3, as shown on A"
    assert [t.text for t in plan.targets] == ["B"]
    assert plan.will_text([b]) == "Channel 3 will be shown on 1 profile."
    assert plan.notes == ["1 swath has no channel 3 and keeps its channel."]
    assert prov.channel_group(b).current.dataset_id == "B3"
    assert prov.channel_group(c).current.dataset_id == "C1"
    assert bar.said == ["Channel 3 is shown on 1 profile. " + ao.UNDO_HINT]
    # the buttons name the step; undoing and doing it again each say so in one line, and the
    # readout's sentence about the step goes
    buttons = dock.interp.buttons
    assert buttons["undo"].toolTip() == "Undo: Show Channel on Other Profiles"
    assert dock.readout.text().startswith("Channel 3 is shown on 1 profile.")
    _undo(dock).undo()
    assert prov.channel_group(b).current.dataset_id == "B1"
    assert bar.said[-1] == "Undone: Show Channel on Other Profiles (1 profile)."
    assert not dock.readout.text().startswith("Channel 3 is shown")
    assert buttons["redo"].toolTip() == "Redo: Show Channel on Other Profiles"
    _undo(dock).redo()
    assert prov.channel_group(b).current.dataset_id == "B3"
    assert bar.said[-1] == "Done again: Show Channel on Other Profiles (1 profile)."
    # all show it now, or have none
    assert not dock.apply_others.start("channel", "A3")
    assert bar.said[-1] == ("No other swath can show channel 3: they show it already or have "
                            "no channel with this number.")


def test_the_rows_menu_has_the_entries_and_a_disabled_one_says_why(panel):
    dock, store, profiles, bar = panel()
    dock.provider.set_options({"A1": {"velocity": None, "time_zero": 5e-9,
                                      "time_zero_from": "user"}})
    menu = dock.layer_list.row_menu("A1")
    [sub] = [a.menu() for a in menu.actions() if a.menu() and a.text() == ao.MENU_TEXT]
    got = {a.text(): (a.isEnabled(), a.toolTip()) for a in sub.actions()}
    assert list(got) == ["Display…", "Velocity…", "Time Zero Source…", "Shown Channel…"]
    assert got["Display…"] == (True, ao.TIPS["look"])
    assert got["Velocity…"] == (False, ao.NO_VELOCITY_TIP)
    assert got["Time Zero Source…"] == (False, ao.TYPED_ZERO_TIP)
    assert got["Shown Channel…"][0]
    assert sub.toolTipsVisible()
    called = []
    dock.apply_others.start = lambda what, dataset_id=None: called.append((what, dataset_id))
    sub.actions()[0].trigger()
    assert called == [("look", "A1")]


def test_a_reference_height_goes_to_the_other_profiles_without_heights(panel):
    dock, store, profiles, bar = panel(heights=False)
    a, b, c = (profiles[n].id for n in "ABC")
    dock.provider.set_reference_height(c, 0.0, 3.0)     # C has one of its own
    asked = []

    def ask(parent, electrodes, length, current):         # the dialog, its tick ticked
        asked.append(dock.topo._others)
        return (1.0, 12.5, True)
    dock.topo.ask_reference = ask
    planned = []
    real_plan = ao.reference_plan
    ao_plan = lambda provider, pid: planned.append(real_plan(provider, pid)) or planned[-1]
    import groundwork_geophysics.section.apply_others as module
    module.reference_plan, saved = ao_plan, module.reference_plan
    try:
        dock.topo.reference_button.click()
    finally:
        module.reference_plan = saved
    assert asked == [1]                                 # offered for B alone
    assert store.profile(a).metadata["reference_height"] == {"s": 1.0, "z": 12.5}
    [plan] = planned
    assert plan.header == "Reference height 12.5 m at 1 m along the profile, as on A"
    assert [(t.text, t.ticked) for t in plan.targets] == \
        [("B", True), ("C (has 3 m at 0 m)", False)]
    assert plan.will_text([b]) == ("Reference height 12.5 m at 1 m along the profile will be "
                                   "set on 1 profile. What was drawn on them without heights "
                                   "moves with the section.")
    assert store.profile(b).metadata["reference_height"] == {"s": 1.0, "z": 12.5}
    assert store.profile(c).metadata["reference_height"] == {"s": 0.0, "z": 3.0}   # not ticked
    assert not dock.provider.is_local(b)
    assert bar.said[-1] == "Reference height 12.5 m set on 1 profile. " + ao.UNDO_HINT
    _undo(dock).undo()
    assert "reference_height" not in store.profile(b).metadata
    assert store.profile(a).metadata["reference_height"] == {"s": 1.0, "z": 12.5}


def test_what_was_drawn_without_heights_moves_with_its_profile_and_back(panel):
    from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
    dock, store, profiles, bar = panel(heights=False)
    b = store.profile(profiles["B"].id)
    store.ensure_interpretation()
    v = store.current_version().id
    f = InterpFeature(new_id(), v, type="clay", name="X")
    store.save_feature(f)
    piece = InterpPiece(new_id(), v, f.id, b.id, "line", [(0.5, -1.0), (1.5, -1.0)])
    store.save_piece(piece)
    b.metadata["local_piece_ids"] = [piece.id]
    store.save_profile(b)

    def zs():
        return [round(z, 6) for _s, z in store.pieces(v, b.id)[0].vertices]
    dock.set_reference_height(0.0, 20.0)
    assert dock.apply_others.start("reference")
    assert zs() == [19.0, 19.0]
    assert store.profile(b.id).metadata["reference_height"] == {"s": 0.0, "z": 20.0}
    _undo(dock).undo()
    assert zs() == [-1.0, -1.0] and "reference_height" not in store.profile(b.id).metadata
    _undo(dock).redo()
    assert zs() == [19.0, 19.0]


def test_a_profile_with_heights_offers_no_reference_to_give(panel):
    dock, store, profiles, bar = panel()                # stations with heights, no model
    topo = dock.topo
    item = topo.combo.model().item(topo.apply_index)
    assert item.text() == ao.BUTTON_TEXT                # the last entry of the list
    assert not item.isEnabled() and item.toolTip() == ao.TOPO_NO_CHOICE_TIP


def test_the_reference_dialog_offers_the_others_unticked(qgis_app):
    from groundwork_geophysics.ui.reference_height_dialog import ReferenceHeightDialog
    dlg = ReferenceHeightDialog(None, 10.0, None, None, others=13)
    assert not dlg.also.isHidden() and not dlg.also.isChecked()
    assert dlg.also.text() == "Also give it to the 13 other profiles without heights"
    dlg.deleteLater()
    dlg = ReferenceHeightDialog(None, 10.0, None, None)
    assert dlg.also.isHidden()
    dlg.deleteLater()


def test_the_choice_of_stations_or_dem_goes_to_the_profiles_that_have_both(panel, monkeypatch):
    dock, store, profiles, bar = panel()
    a, b, c = (profiles[n].id for n in "ABC")
    monkeypatch.setattr(ao, "has_choice", lambda provider, pid: pid in (a, b))
    dock.provider.set_profile_metadata({a: {"topography": "dem"}})
    assert dock.apply_others.start("topography")
    # the same from the last entry of the Topography list, which goes back to the choice
    topo = dock.topo
    if topo.apply_what == "topography":
        dock.provider.set_profile_metadata({b: {"topography": "stations"}})
        topo.combo.setCurrentIndex(topo.apply_index)
        assert topo.combo.currentData() != "apply" and len(dock.asked) == 2
        dock.asked.pop()
    [plan] = dock.asked
    assert plan.header == "Topography “DEM”, as on A"
    assert [t.text for t in plan.targets] == ["B"]      # C has no choice: not listed
    assert store.profile(b).metadata["topography"] == "dem"
    assert "topography" not in store.profile(c).metadata
    assert bar.said == ["Topography “DEM” set on 1 profile. " + ao.UNDO_HINT]
    _undo(dock).undo()
    assert "topography" not in store.profile(b).metadata


def test_many_changes_are_told_once(tmp_path):
    from groundwork_geophysics.section.data import SectionDataProvider
    store, profiles = _survey(tmp_path)
    prov = SectionDataProvider(store)
    told = []
    prov.on_data_change.append(lambda: told.append("changed"))
    with prov.held():
        prov.set_options({"A1": {"velocity": 0.9e8}})
        prov.set_profile_metadata({profiles["B"].id: {"topography": "dem"}})
        with prov.held():                               # a block inside is the same block
            prov.set_options({"B1": {"velocity": 0.9e8}})
        assert told == []
        assert _options(store)["B1"]["velocity"] == 0.9e8     # written and read fresh inside
    assert told == ["changed"]
    shown = []
    prov.on_channel.append(lambda pid, did: shown.append((pid, did)))
    a, c = profiles["A"].id, profiles["C"].id
    assert prov.set_shown_channels({a: "A1", c: "C1", "nope": "x"}) == [a, c]
    assert shown == [(a, "A1"), (c, "C1")]
    assert prov.set_shown_channels({a: "A1"}) == []     # shown already


def test_left_text_counts_by_reason():
    assert ao.left_text({}) == ""
    assert ao.left_text({"unclear": 1}) == "1 left as it was: no clear first arrival."
    assert ao.left_text({"not_found": 4, "unclear": 2}) == \
        "6 left as they were: file not found (4), no clear first arrival (2)."
