"""A swath whose channels have positions of their own, after its profile's line was moved:
the tracks stay where they were recorded, the distances beside the line are measured again,
and a click on the map still finds the channels, without reading every file each time."""
import json

import numpy as np
import pytest

from groundwork_geophysics.core.channel_group import lateral_offset
from groundwork_geophysics.section import display_render
from groundwork_geophysics.section.data import SectionDataProvider, cache_folder
from swath_store import OFFSETS, make_swath
from tests.section.test_interp_channel import _with_coordinates

#: where each channel's coordinate file puts it (m left of the first line)
BESIDE = {"c1": -0.24, "c2": -0.12, "c3": 0.0, "c4": 0.12, "c5": 0.24}


@pytest.fixture
def tracked(tmp_path):
    """(store, profile): five channels, each with a coordinate file at its distance."""
    display_render.clear_cache()
    store, p = make_swath(tmp_path)
    for did, beside in BESIDE.items():
        _with_coordinates(store, tmp_path, did, beside)
    return store, p


def _offsets(store, p):
    return {d.id: lateral_offset(d.reader_options) for d in store.datasets(p.id)}


def _moved(store, p, north=5.0):
    store.move_profile_line(p.id, np.array([[0.0, north], [0.8, north]]))
    return store.profile(p.id)


def test_the_distances_are_measured_again_after_a_move(tracked):
    store, p = tracked
    assert _offsets(store, p) == {k: (v or 0.0) for k, v in OFFSETS.items()}
    before = {d.id: d for d in store.datasets(p.id)}
    track = SectionDataProvider(store).channel_place(p, "c5").path()
    moved = _moved(store, p, north=1.0)
    prov = SectionDataProvider(store)
    assert prov.remeasure_channels(p.id) == 5
    now = _offsets(store, p)
    # the tracks lie 1 m to the right of the new line (the files bend out by 10 cm at
    # their ends: the middle of the distances, as at import)
    for did, beside in BESIDE.items():
        assert now[did] == pytest.approx(beside - 1.0, abs=0.03), did
        assert round(now[did], 2) == now[did]               # to the centimetre
    for d in store.datasets(p.id):                          # nothing else of the records
        old = before[d.id]
        rest = {k: v for k, v in d.reader_options.items() if k != "lateral_offset"}
        assert rest == {k: v for k, v in old.reader_options.items() if k != "lateral_offset"}
        assert (d.name, d.source_path, d.source_sha1, d.provenance) == \
            (old.name, old.source_path, old.source_sha1, old.provenance)
    # the track itself did not move
    assert np.allclose(prov.channel_place(moved, "c5").path(), track)
    assert prov.remeasure_channels(p.id) == 0               # nothing left to do


def test_channels_without_positions_keep_their_distance(tmp_path):
    store, p = make_swath(tmp_path)
    before = _offsets(store, p)
    _moved(store, p)
    assert SectionDataProvider(store).remeasure_channels(p.id) == 0
    assert _offsets(store, p) == before


def test_a_click_finds_a_track_far_from_its_moved_line(tracked):
    """A project whose line was moved before distances were measured again: the stored
    distances are stale, the tracks are 5 m from the line."""
    store, p = tracked
    _moved(store, p)
    prov = SectionDataProvider(store)
    hit = prov.channel_at(np.array([0.2, 0.24]), 0.05)
    assert hit is not None and hit[:2] == (p.id, "c5") and hit[2] == pytest.approx(0.0, abs=0.011)
    assert prov.channel_at(np.array([0.2, 2.5]), 0.05) is None
    # beside the moved line, where the stale distances would put the channels: nothing ran
    assert prov.channel_at(np.array([0.2, 5.24]), 0.05) is None


def test_the_extents_are_kept_and_no_file_is_read_for_a_click_elsewhere(tracked, monkeypatch):
    from groundwork_geophysics.section import data
    store, p = tracked
    _moved(store, p)
    prov = SectionDataProvider(store)
    assert prov.channel_at(np.array([0.2, 0.24]), 0.05) is not None
    kept = json.loads((cache_folder(store) / "track_extents.json").read_text())
    assert set(kept) == set(BESIDE)
    assert kept["c5"][1] == pytest.approx([0.0, 0.24, 0.78, 0.335], abs=1e-6)
    asked = []
    real = data.own_positions
    monkeypatch.setattr(data, "own_positions", lambda *a: asked.append(a) or real(*a))
    again = SectionDataProvider(store)                      # another session
    assert again.channel_at(np.array([40.0, 40.0]), 0.05) is None and not asked
    assert again.channel_at(np.array([0.2, 2.5]), 0.05) is None and not asked
    assert again.channel_at(np.array([0.2, 0.24]), 0.05)[:2] == (p.id, "c5")
    # another coordinate file: its extent is found again
    _with_coordinates(store, None, "c5", 3.0)
    third = SectionDataProvider(store)
    assert third.channel_at(np.array([0.2, 0.24]), 0.05) is None
    assert third.channel_at(np.array([0.2, 3.0]), 0.05)[:2] == (p.id, "c5")


def test_a_click_beside_the_line_needs_no_extent(tmp_path, monkeypatch):
    """Channels placed by the line and their distance: found as before, nothing kept."""
    store, p = make_swath(tmp_path)
    prov = SectionDataProvider(store)
    assert prov.channel_at(np.array([0.4, 0.24]), 0.05)[:2] == (p.id, "c5")
    assert prov.channel_at(np.array([0.4, 1.0]), 0.05) is None
    assert not (cache_folder(store) / "track_extents.json").exists()


def test_profile_properties_measures_again_after_its_move(qgis_app, fake_iface, tracked):
    from qgis.core import QgsProject
    from groundwork_geophysics.ui.profile_properties_dialog import ProfilePropertiesDialog
    store, p = tracked
    prov = SectionDataProvider(store)
    dlg = ProfilePropertiesDialog(fake_iface, store, p.id, prov, QgsProject())
    _moved(store, p, north=1.0)
    dlg._after_move()
    assert dlg.remeasured == 5
    assert _offsets(store, p)["c3"] == pytest.approx(-1.0, abs=0.03)
    dlg.deleteLater()


def test_the_ways_and_positions_are_kept_so_a_later_click_reads_no_file(tracked, monkeypatch):
    """A click in another session finds the channels by their kept ways; without those, by
    the positions kept with the channels' reads; the same channel each time."""
    from groundwork_geophysics.section import data
    store, p = tracked
    _moved(store, p)
    click = np.array([0.2, 0.24])
    first = SectionDataProvider(store).channel_at(click, 0.05)
    assert first[:2] == (p.id, "c5")
    assert (cache_folder(store) / "track_ways.npz").is_file()
    asked = []
    real = data.file_positions
    monkeypatch.setattr(data, "file_positions", lambda *a: asked.append(a) or real(*a))
    assert SectionDataProvider(store).channel_at(click, 0.05) == first and not asked
    # the channels opened once: their reads keep the positions
    prov = SectionDataProvider(store)
    for d in store.datasets(p.id):
        assert prov._read(d, store.profile(p.id)).positions.shape == (d.provenance["n_traces"], 2)
    (cache_folder(store) / "track_ways.npz").unlink()
    asked.clear()
    assert SectionDataProvider(store).channel_at(click, 0.05) == first and not asked
