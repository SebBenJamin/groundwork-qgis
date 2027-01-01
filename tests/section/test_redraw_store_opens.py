"""A change of a layer's look opens the project file a few times, however many profiles the
project has and however often drawing the section asks the store the same question: on a
survey of many swaths every look change took more than a second, nearly all of it opening
the file (some 230 times)."""
import time

import numpy as np
import pytest

from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations
from groundwork_geophysics.section import display_render
from groundwork_geophysics.store import gpkg_store
from groundwork_geophysics.store.gpkg_store import ProjectStore
from gpr_files import write_dzt

NS = 1e-9
#: what one look change may open the project file: the change itself, the panel's refresh
#: (with the new snapshot), the view fits after the drawing, the line under the section
MOST_OPENS = 6
PROFILES = 12


def _samples(k: int, n=40, ns=64):
    a = np.random.default_rng(k).integers(-3, 4, (n, ns)).astype(np.int16)
    a[:, 4:7] = [400, -600, 300]
    a[:, 15 + 5 * (k % 5):17 + 5 * (k % 5)] = [300, -300]
    return a


def _swaths(tmp_path, profiles=PROFILES, channels=3):
    """``profiles`` parallel swaths of an array radar, each with ``channels`` radargrams
    beside its line; (store, the first profile)."""
    from groundwork_geophysics import readers
    store = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    first = None
    for j in range(profiles):
        y = 2.0 * j
        p, s = profile_from_stations(f"S{j + 1:02d}", "EPSG:25832",
                                     np.array([[0, y, 500.0], [0.8, y, 500.0]]))
        store.save_profile(p)
        store.save_station_set(s)
        first = first or p
        for k in range(channels):
            path = write_dzt(tmp_path / f"S{j + 1:02d}CH{k + 1:02d}.DZT", _samples(j + k), 64.0)
            mt, sha = file_fingerprint(path)
            options = {"velocity": 1.0e8, "time_zero": 4 * NS,
                       "lateral_offset": 0.12 * (k - channels // 2) or 0.01}
            store.save_dataset(Dataset(
                f"s{j}c{k}", p.id, s.id, "gpr_section", str(path), mt, sha, "gssi_dzt", options,
                readers.read(path, reader="gssi_dzt").provenance, name=f"Channel {k + 1}"))
    return store, first


def _wait(app, cond, timeout_s=20.0):
    end = time.perf_counter() + timeout_s
    while time.perf_counter() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.002)
    return False


def _idle(dock) -> bool:
    return not dock.is_busy() and not dock._refresh_timer.isActive() \
        and not dock._channel_timer.isActive()


def _settled(app, dock) -> bool:
    """Wait until the panel has drawn and nothing more is on its way."""
    ok = _wait(app, lambda: dock._source.last_results is not None and _idle(dock))
    for _ in range(5):                                  # timers of 0 ms started by the drawing
        app.processEvents()
    return ok and _wait(app, lambda: _idle(dock))


@pytest.fixture
def swaths(qgis_app, tmp_path, make_dock, monkeypatch):
    """(dock, provider, profile, opened): the first of the swaths open and drawn; ``opened``
    lists the opens of the project file from now on."""
    display_render.clear_cache()
    store, p = _swaths(tmp_path)
    dock = make_dock(store)
    dock._warm_channels = lambda: None
    dock.open_profile(p.id)
    assert _settled(qgis_app, dock)
    opened = []
    real = gpkg_store.ogr.Open

    def counted(path, *args):
        if str(path) == str(store.path):
            opened.append(args)
        return real(path, *args)
    monkeypatch.setattr(gpkg_store.ogr, "Open", counted)
    return dock, dock.provider, p, opened


def _change(app, dock, opened, act) -> int:
    del opened[:]
    dock._source.last_results = None
    act()
    assert _settled(app, dock)
    return len(opened)


def test_a_look_change_opens_the_project_file_a_few_times(qgis_app, swaths):
    dock, prov, p, opened = swaths
    did = prov.channel_group(p.id).current.dataset_id
    ll = dock.layer_list
    counts = {
        "clip": _change(qgis_app, dock, opened, lambda: ll.set_display(did, clip_percent=95.0)),
        "opacity": _change(qgis_app, dock, opened, lambda: ll.set_opacity(did, 0.5)),
        "untick": _change(qgis_app, dock, opened, lambda: ll.set_visible(did, False)),
        "tick": _change(qgis_app, dock, opened, lambda: ll.set_visible(did, True)),
    }
    # answers kept from an unchanged file may need no opening at all
    assert all(0 <= n <= MOST_OPENS for n in counts.values()), counts
    assert not any(args and args[0] for args in opened)     # nothing was written
    # the count is live: after a change made outside, the next look change reads the file
    # again, and still only a few times
    from dataclasses import replace
    other = ProjectStore.open(prov.store.path)          # as another program would write it
    other.save_profile(replace(other.profile(p.id), name="Elsewhere"))
    after = _change(qgis_app, dock, opened, lambda: ll.set_opacity(did, 0.7))
    assert 0 < after <= MOST_OPENS, after


def test_the_drawing_after_a_look_change_shows_the_change(qgis_app, swaths):
    dock, prov, p, opened = swaths
    did = prov.channel_group(p.id).current.dataset_id
    _change(qgis_app, dock, opened, lambda: dock.layer_list.set_display(did, clip_percent=91.0))
    shown = [la for la in dock._source.last_results.snapshot.layers if la.style.visible]
    assert [la.dataset.id for la in shown] == [did]
    assert shown[0].style.clip_percent == 91.0


def test_what_the_plugin_writes_between_two_drawings_is_drawn(qgis_app, swaths):
    """Nothing read for one drawing is kept for the next: a dataset renamed in the store
    (as Dataset Info does) is drawn with its new name."""
    from dataclasses import replace
    dock, prov, p, opened = swaths
    d = prov.store.datasets(p.id)[0]
    prov.store.save_dataset(replace(d, name="Renamed"))
    _change(qgis_app, dock, opened, prov.notify_changed)
    names = {la.dataset.id: la.dataset.name for la in dock._source.last_results.snapshot.layers}
    assert names[d.id] == "Renamed"


def test_no_handle_on_the_project_file_is_left_after_a_drawing(qgis_app, swaths, tmp_path):
    """The file can be renamed once the panel has drawn (on Windows an open handle would
    refuse it): closing the project leaves a folder the user can move or delete."""
    dock, prov, p, opened = swaths
    did = prov.channel_group(p.id).current.dataset_id
    _change(qgis_app, dock, opened, lambda: dock.layer_list.set_opacity(did, 0.7))
    path = prov.store.path
    moved = path.with_name("moved.gpkg")
    path.rename(moved)
    moved.rename(path)
    assert prov.store.profile(p.id).name == p.name
