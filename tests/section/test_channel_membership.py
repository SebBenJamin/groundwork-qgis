"""Which radargrams of a swath's profile are its channels: the array's own files, the middle
one on the line included; another radargram on the same profile stays a row of its own."""
from groundwork_geophysics.section import display_render
from groundwork_geophysics.section.data import SectionDataProvider
from groundwork_geophysics.section.layer_list import CHANNELS_ROW, LayerList
from swath_store import add_dzt, add_ids, make_ids_swath, make_swath


def test_the_middle_channel_of_an_array_has_no_distance_and_is_still_a_channel(tmp_path):
    store, p = make_ids_swath(tmp_path)
    middle = next(d for d in store.datasets(p.id) if d.id == "c3")
    assert "lateral_offset" not in middle.reader_options
    group = SectionDataProvider(store).channels(p.id)
    assert group.ids == ["c1", "c2", "c3", "c4", "c5"] and group.complete


def test_a_radargram_of_another_instrument_on_the_swaths_profile_is_no_channel(qgis_app,
                                                                             tmp_path):
    display_render.clear_cache()
    store, p = make_ids_swath(tmp_path)
    s = store.station_sets(p.id)[0]
    add_dzt(store, tmp_path, p, s, "single", 9, name="400 MHz line")
    prov = SectionDataProvider(store)
    group = prov.channels(p.id)
    assert group.ids == ["c1", "c2", "c3", "c4", "c5"] and group.complete
    ll = LayerList()
    ll.resize(280, 300)
    ll.set_layers(prov, prov.layers(p.id))
    assert set(ll._rows) == {CHANNELS_ROW, "single"}        # a row of its own
    assert ll._rows[CHANNELS_ROW].position.text() == "Channel 3 of 5 · on the line"
    ll.deleteLater()
    # stepping never lands on it, and it keeps its own tick
    for _ in range(6):
        prov.step_channel(p.id, 1)
    assert prov.shown_channel(p.id).dataset_id == "c5"
    assert next(la for la in prov.layers(p.id) if la.dataset.id == "single").style.visible


def test_a_channel_file_of_another_pass_on_the_line_is_no_channel(tmp_path):
    store, p = make_ids_swath(tmp_path)
    s = store.station_sets(p.id)[0]
    add_ids(store, tmp_path, p, s, "other", 3, 0.0, swath="0031")
    assert SectionDataProvider(store).channels(p.id).ids == ["c1", "c2", "c3", "c4", "c5"]


def test_the_stranger_stays_out_when_its_file_is_gone_later(tmp_path):
    """What the file said is kept: the answer does not change with the file's presence."""
    from pathlib import Path
    store, p = make_ids_swath(tmp_path)
    s = store.station_sets(p.id)[0]
    other = add_ids(store, tmp_path, p, s, "other", 3, 0.0, swath="0031")
    SectionDataProvider(store).channels(p.id)
    Path(other.source_path).unlink()
    assert SectionDataProvider(store).channels(p.id).ids == ["c1", "c2", "c3", "c4", "c5"]


def test_typed_in_distances_group_radargrams_recorded_alike(tmp_path):
    from gpr_files import write_dzt
    from groundwork_geophysics import readers
    from groundwork_geophysics.core.model import Dataset, file_fingerprint
    from swath_store import samples
    store, p = make_swath(tmp_path)                     # GSSI files, c3 on the line
    s = store.station_sets(p.id)[0]
    path = write_dzt(tmp_path / "long.DZT", samples(1, ns=128), 128.0)
    mt, sha = file_fingerprint(path)
    store.save_dataset(Dataset("long", p.id, s.id, "gpr_section", str(path), mt, sha,
                               "gssi_dzt", {"velocity": 1.0e8},
                               readers.read(path, reader="gssi_dzt").provenance, name="Long"))
    group = SectionDataProvider(store).channels(p.id)
    assert group.ids == ["c5", "c4", "c3", "c2", "c1"]  # the middle one stays, "long" does not
