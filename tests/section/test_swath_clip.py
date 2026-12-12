"""The clip of an array radar's channels: one amplitude for the swath, worked out once from the
values shown of all its channels, so that stepping through the channels shows their true
differences. Radargrams outside a group and channels shown as separate layers keep their own."""
from dataclasses import replace

import numpy as np
import pytest

from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations
from groundwork_geophysics.core.trace_section import DisplayGain, color_limits, pooled_sample
from groundwork_geophysics.section import display_render
from groundwork_geophysics.section.data import SectionDataProvider
from groundwork_geophysics.store.gpkg_store import ProjectStore
from gpr_files import write_dzt

NS = 1e-9
#: how strong each channel's reflector is: the weak channel's own clip would hide that
STRENGTH = {"c1": 300, "c2": 1200, "c3": 4800}
OFFSETS = {"c1": -0.12, "c2": None, "c3": 0.12}


def _samples(k: int, strength: int, n=60, ns=64):
    """Noise that grows with the channel's strength and one reflector."""
    rng = np.random.default_rng(k)
    a = (rng.standard_normal((n, ns)) * strength / 10).astype(np.int16)
    a[:, 20:22] = [strength, -strength]
    return a


def _store(tmp_path, offsets=OFFSETS, missing=()):
    from groundwork_geophysics import readers
    store = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    p, s = profile_from_stations("P1", "EPSG:25832", np.array([[0, 0, 500.0], [1.2, 0, 500.0]]))
    store.save_profile(p)
    store.save_station_set(s)
    for k, (did, offset) in enumerate(offsets.items()):
        path = write_dzt(tmp_path / f"CH{k + 1:02d}.DZT", _samples(k, STRENGTH[did]), 64.0)
        options = {"velocity": 1.0e8, "time_zero": 4 * NS}
        if offset is not None:
            options["lateral_offset"] = offset
        mt, sha = file_fingerprint(path)
        store.save_dataset(Dataset(did, p.id, s.id, "gpr_section", str(path), mt, sha, "gssi_dzt",
                                   options, readers.read(path, reader="gssi_dzt").provenance,
                                   name=f"Channel {k + 1}"))
        if did in missing:
            path.unlink()
    return store, p


@pytest.fixture
def swath(tmp_path):
    """(provider, profile) with three channels of very different strength in one group,
    shown without AGC (which would make them look alike)."""
    display_render.clear_cache()
    store, p = _store(tmp_path)
    prov = SectionDataProvider(store)
    prov.active_profile_id = p.id                       # open: every channel is read
    prov.layers(p.id)                                   # the first look is set
    shown = prov.channel_group(p.id).current.dataset_id
    prov.set_group_style(p.id, replace(prov.style(shown), gain=DisplayGain(dewow_window=8 * NS)))
    return prov, p


def _drawn_limits(layer) -> tuple:
    """The colour limits ``layer`` is drawn with when it is the one shown."""
    shown = replace(layer, style=replace(layer.style, visible=True))
    assert display_render.preload(shown)
    look = display_render._trace_entry(shown).look
    return look[1], look[2]


def _own_limits(layer) -> tuple:
    from groundwork_geophysics.section.data import trace_limits
    return trace_limits(layer, layer.style)


def test_the_channels_of_a_group_are_clipped_at_one_amplitude(swath):
    prov, p = swath
    layers = prov.layers(p.id)
    limits = {la.dataset.id: _drawn_limits(la) for la in layers}
    assert len(set(limits.values())) == 1
    lo, hi = limits["c1"]
    assert lo == -hi and hi > 0
    own = {la.dataset.id: _own_limits(la)[1] for la in layers}
    assert own["c1"] < hi < own["c3"]                   # neither the weakest's nor the strongest's
    # worked out from all three channels as they are shown
    shared = layers[0].swath
    assert shared is not None and all(la.swath is shared for la in layers)
    assert [c.dataset_id for c in shared.channels] == prov.channels(p.id).ids
    pooled = pooled_sample((c.traces.section, c.gain, c.traces.time_zero, c.traces.data_start)
                           for c in shared.channels)
    assert (lo, hi) == color_limits(pooled, layers[0].style.clip_percent)


def test_the_shared_clip_does_not_depend_on_the_channel_shown(swath):
    prov, p = swath
    before = _drawn_limits(prov.layers(p.id)[0])
    assert prov.step_channel(p.id, 1) or prov.step_channel(p.id, -1)
    assert {_drawn_limits(la) for la in prov.layers(p.id)} == {before}


def test_stepping_and_the_clip_percent_work_nothing_out_again(swath, monkeypatch):
    prov, p = swath
    pooled = []
    real = display_render.pooled_sample
    monkeypatch.setattr(display_render, "pooled_sample",
                        lambda parts: pooled.append(1) or real(parts))
    for la in prov.layers(p.id):
        _drawn_limits(la)
    assert len(pooled) == 1                             # once for the swath, not per channel
    for step in (1, 1, -1, -1, -1, 1):
        prov.step_channel(p.id, step)
        for la in prov.layers(p.id):
            _drawn_limits(la)
    assert len(pooled) == 1
    shown = prov.channel_group(p.id).current.dataset_id
    prov.set_group_style(p.id, replace(prov.style(shown), clip_percent=90.0))
    limits = {_drawn_limits(la) for la in prov.layers(p.id)}
    assert len(limits) == 1 and len(pooled) == 1        # another percentile of the same values
    prov.set_group_style(p.id, replace(prov.style(shown), gain=DisplayGain(background="all")))
    assert len({_drawn_limits(la) for la in prov.layers(p.id)}) == 1
    assert len(pooled) == 2                             # other values are shown: once more


def test_a_tighter_clip_gives_tighter_limits_on_every_channel(swath):
    prov, p = swath
    wide = _drawn_limits(prov.layers(p.id)[0])
    shown = prov.channel_group(p.id).current.dataset_id
    prov.set_group_style(p.id, replace(prov.style(shown), clip_percent=80.0))
    tight = {_drawn_limits(la) for la in prov.layers(p.id)}
    assert len(tight) == 1 and tight.pop()[1] < wide[1]


def test_channels_shown_as_separate_layers_keep_their_own_clip(swath):
    prov, p = swath
    prov.set_channels_separate(p.id, True)
    layers = prov.layers(p.id)
    assert all(la.swath is None for la in layers)
    for la in layers:
        assert _drawn_limits(la) == pytest.approx(_own_limits(la))
    assert len({_drawn_limits(la) for la in layers}) == 3
    prov.set_channels_separate(p.id, False)             # one group again: one clip again
    assert len({_drawn_limits(la) for la in prov.layers(p.id)}) == 1


def test_radargrams_that_form_no_group_keep_their_own_clip(tmp_path):
    display_render.clear_cache()
    store, p = _store(tmp_path, {"c1": None, "c3": None})       # two antennas on one line
    prov = SectionDataProvider(store)
    layers = prov.layers(p.id)
    assert prov.channel_group(p.id) is None and all(la.swath is None for la in layers)
    assert len({_drawn_limits(la) for la in layers}) == 2


def test_a_channel_that_cannot_be_read_is_left_out_of_the_swath(tmp_path):
    display_render.clear_cache()
    store, p = _store(tmp_path, missing=("c3",))
    prov = SectionDataProvider(store)
    prov.active_profile_id = p.id
    layers = {la.dataset.id: la for la in prov.layers(p.id)}
    assert layers["c3"].error is not None and layers["c3"].swath is None
    shared = layers["c1"].swath
    assert [c.dataset_id for c in shared.channels] == [
        i for i in prov.channels(p.id).ids if i != "c3"]
    assert _drawn_limits(layers["c1"]) == _drawn_limits(layers["c2"])


def test_a_channel_drawn_with_another_look_is_clipped_by_its_own_values(swath):
    """A plate frame may give a channel display options of its own: then the swath's clip,
    worked out for the group's look, does not apply to it."""
    prov, p = swath
    layer = prov.layers(p.id)[0]
    assert display_render.swath_of(layer) is layer.swath
    other = replace(layer, style=replace(layer.style, gain=DisplayGain(reverse_polarity=True)))
    assert display_render.swath_of(other) is None
    assert _drawn_limits(other) == pytest.approx(_own_limits(other))


def test_a_mirrored_section_shares_the_same_clip(swath):
    """A profile drawn end to start shows the same colours."""
    prov, p = swath
    forward = _drawn_limits(prov.layers(p.id)[0])
    snap = prov.snapshot(p.id, reverse=True)
    assert {_drawn_limits(la) for la in snap.layers} == {forward}


def test_the_display_dialog_shows_the_limits_the_swath_is_drawn_with(qgis_app, swath):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    prov, p = swath
    layers = prov.layers(p.id)
    layer = next(la for la in layers if la.style.visible)
    drawn = _drawn_limits(layer)
    dlg = DisplayDialog(None, layer)
    try:
        dlg._recompute()
        assert dlg._limits == pytest.approx(drawn)
        # another display option tried in the dialog: again from all channels
        dlg.background_check.setChecked(not dlg.background_check.isChecked())
        tried = dlg._limits
        prov.set_group_style(p.id, dlg.style())
        after = prov.layers(p.id)
        assert tried != pytest.approx(drawn)
        for la in after:
            assert _drawn_limits(la) == pytest.approx(tried)
    finally:
        dlg.deleteLater()
