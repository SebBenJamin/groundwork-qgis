"""What the section data keeps of an array radar's channels: a profile not open in the section
reads and keeps only the channel it shows (the clip the channels share is worked out from all of
them once, then remembered as a number), the open profile keeps every channel, and the reads of
other profiles stay within a budget, those used longest ago let go first."""
from dataclasses import replace

import numpy as np
import pytest

from groundwork_geophysics.core.context import ContextItems
from groundwork_geophysics.core.trace_section import DisplayGain
from groundwork_geophysics.section import data as data_module
from groundwork_geophysics.section import display_render
from groundwork_geophysics.section.data import SectionDataProvider
from swath_store import make_swath

ALL = ["c1", "c2", "c3", "c4", "c5"]


@pytest.fixture
def counted(monkeypatch):
    """dataset id -> how often its file (or remembered read) was read."""
    reads: dict = {}
    real = data_module.run_job

    def run(job):
        reads[job.dataset_id] = reads.get(job.dataset_id, 0) + 1
        return real(job)
    monkeypatch.setattr(data_module, "run_job", run)
    return reads


def _provider(store):
    prov = SectionDataProvider(store)
    prov.context_source = lambda profile: ContextItems()
    return prov


def _kept(prov) -> set:
    return set(prov._cache)


def _drawn_limits(layer) -> tuple:
    shown = replace(layer, style=replace(layer.style, visible=True))
    assert display_render.preload(shown)
    look = display_render._trace_entry(shown).look
    return look[1], look[2]


def _with_gain(prov, p):
    """The group drawn with a dewow (its first look is set first)."""
    prov.layers(p.id)
    shown = prov.channel_group(p.id).current.dataset_id
    prov.set_group_style(p.id, replace(prov.style(shown),
                                       gain=DisplayGain(dewow_window=8e-9)))


def test_a_profile_not_open_reads_and_keeps_only_its_shown_channel(tmp_path, counted):
    display_render.clear_cache()
    store, p = make_swath(tmp_path)
    prov = _provider(store)
    assert [j.dataset_id for j in prov.unread([p.id])] == ["c3"]
    assert sorted(j.dataset_id for j in prov.unread([p.id], every_channel=True)) == ALL
    layers = {la.dataset.id: la for la in prov.layers(p.id)}
    assert layers["c3"].traces is not None and layers["c3"].swath is not None
    assert all(layers[i].traces is None and layers[i].error is None
               for i in ALL if i != "c3")
    # the shared clip needed every channel once; only the shown one is kept
    assert set(counted) == set(ALL)
    assert _kept(prov) == {"c3"}
    assert all(len(built.placed) == 1 for built in prov._builds.values())
    assert layers["c3"].swath.channels == ()             # no samples held for the clip
    # asked again (the 3D view asks a profile several times): nothing is read again
    before = dict(counted)
    for _ in range(3):
        prov.layers(p.id)
        prov.snapshot(p.id)
    assert counted == before


def test_the_clip_of_a_profile_not_open_is_that_of_all_its_channels(tmp_path):
    display_render.clear_cache()
    store, p = make_swath(tmp_path)
    opened = _provider(store)
    opened.active_profile_id = p.id
    _with_gain(opened, p)
    full = [la for la in opened.layers(p.id) if la.dataset.id == "c3"][0]
    assert len(full.swath.channels) == 5
    want = _drawn_limits(full)
    display_render.clear_cache()
    closed = _provider(store)
    closed._styles = opened.styles()
    shown = [la for la in closed.layers(p.id) if la.dataset.id == "c3"][0]
    assert shown.swath.limits is not None and _kept(closed) == {"c3"}
    assert _drawn_limits(shown) == want
    # another clip percent: worked out again from all channels, the same as the full swath's
    closed.set_group_style(p.id, replace(closed.style("c3"), clip_percent=90.0))
    opened.set_group_style(p.id, replace(opened.style("c3"), clip_percent=90.0))
    display_render.clear_cache()
    a = _drawn_limits([la for la in closed.layers(p.id) if la.dataset.id == "c3"][0])
    b = _drawn_limits([la for la in opened.layers(p.id) if la.dataset.id == "c3"][0])
    assert a == b


def test_opening_the_profile_reads_every_channel_for_stepping(tmp_path, counted):
    display_render.clear_cache()
    store, p = make_swath(tmp_path)
    prov = _provider(store)
    prov.layers(p.id)                                   # as the 3D view asks it
    prov.active_profile_id = p.id                       # then the section opens it
    layers = prov.layers(p.id)
    assert all(la.traces is not None for la in layers)
    assert _kept(prov) == set(ALL)
    swath = layers[0].swath
    assert swath is not None and len(swath.channels) == 5
    before = dict(counted)
    for step in (1, 1, -1):
        prov.step_channel(p.id, step)
        prov.layers(p.id)
    assert counted == before                            # stepping reads nothing


def test_preparing_3d_for_a_swath_reads_only_the_shown_channels_traces(qgis_app, tmp_path,
                                                                          counted):
    from qgis.core import QgsProject
    from groundwork_geophysics.ui import view3d_prepare
    from groundwork_geophysics.ui.view3d_layers import Choice, write_choice
    display_render.clear_cache()
    store, p = make_swath(tmp_path)
    prov = _provider(store)
    prj = QgsProject()
    write_choice(prj, Choice(frozenset(ALL), frozenset(), {}))
    jobs = [j for j in view3d_prepare._pending(store, prov, prj) if j.kind == "picture"]
    assert len(jobs) == 1
    [la] = jobs[0].layers
    assert la.dataset.id == "c3" and la.swath is not None and la.swath.channels == ()
    assert _kept(prov) == {"c3"}
    held = [built.placed for built in prov._builds.values()]
    assert [sorted(placed) for placed in held] == [["c3"]]
    view3d_prepare.run_job3d(jobs[0])
    assert jobs[0].path.exists()


def _swaths(tmp_path, n):
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    store = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    profiles = []
    for i in range(n):
        folder = tmp_path / f"s{i}"
        folder.mkdir()
        store, p = make_swath(folder, {f"d{i}": None}, name=f"P{i}", store=store)
        profiles.append(p)
    return store, profiles


def test_the_reads_of_profiles_not_open_stay_within_the_budget(tmp_path, monkeypatch):
    store, profiles = _swaths(tmp_path, 5)
    prov = _provider(store)
    prov.active_profile_id = profiles[0].id
    prov.layers(profiles[0].id)
    one = data_module._result_bytes(next(iter(prov._cache.values()))[1])
    monkeypatch.setattr(data_module, "READS_BUDGET", int(2.5 * one))   # two of them
    for p in profiles:
        assert prov.layers(p.id)[0].traces is not None
    ids = {p.id: store.datasets(p.id)[0].id for p in profiles}
    # the open profile's read stays; of the others only the two used last
    assert _kept(prov) == {ids[profiles[0].id], ids[profiles[3].id], ids[profiles[4].id]}
    # what was let go is placed again when asked, from its remembered read
    assert prov.layers(profiles[1].id)[0].traces is not None
    assert ids[profiles[0].id] in _kept(prov) and ids[profiles[1].id] in _kept(prov)
    assert len(_kept(prov)) == 3
    # nothing of a profile let go stays placed
    gone = [p.id for p in profiles if ids[p.id] not in _kept(prov)]
    assert all(ids[pid] not in prov._builds[pid].placed for pid in gone)


def test_the_open_profile_is_never_let_go(tmp_path, monkeypatch):
    store, profiles = _swaths(tmp_path, 3)
    prov = _provider(store)
    monkeypatch.setattr(data_module, "READS_BUDGET", 0)
    prov.active_profile_id = profiles[1].id
    open_read = store.datasets(profiles[1].id)[0].id
    for p in profiles:
        prov.layers(p.id)
    for _ in range(2):
        for p in profiles:
            prov.layers(p.id)
            assert open_read in _kept(prov)
    assert prov.layers(profiles[1].id)[0].traces is not None
    assert np.isfinite(prov.layers(profiles[1].id)[0].traces.section.amplitudes).all()
