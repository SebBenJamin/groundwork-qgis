"""What a profile's placement is worked out from is read from the store once per change: the
section asks for it dozens of times while it is drawn, a profile tied to many others hundreds."""
from dataclasses import replace

from groundwork_geophysics.section.data import SectionDataProvider
from test_channel_row import _store


def _counting(store, monkeypatch):
    asked = []
    real = type(store).datasets

    def datasets(self, profile_id):
        asked.append(profile_id)
        return real(self, profile_id)
    monkeypatch.setattr(type(store), "datasets", datasets)
    return asked


def test_the_store_is_read_once_until_something_changes(tmp_path, monkeypatch):
    store, p = _store(tmp_path)
    prov = SectionDataProvider(store)
    asked = _counting(store, monkeypatch)
    first = prov._build(p.id)
    for _ in range(5):
        assert prov._build(p.id) is first               # the same placement, kept
    assert asked == [p.id]
    # written to the store (here or by another program): read again
    d = store.datasets(p.id)[0]
    store.save_dataset(replace(d, name="renamed"))
    asked.clear()
    built = prov._build(p.id)
    assert asked == [p.id] and any(x.name == "renamed" for x in built.datasets)
    # a change notice: read again
    asked.clear()
    prov.notify_changed()
    prov._build(p.id)
    assert asked == [p.id]


def test_inside_a_pass_the_key_is_worked_out_once(tmp_path, monkeypatch):
    store, p = _store(tmp_path)
    prov = SectionDataProvider(store)
    keys = []
    real = SectionDataProvider._inputs_key
    monkeypatch.setattr(SectionDataProvider, "_inputs_key",
                        lambda self, *a: (keys.append(1), real(self, *a))[1])
    with store.reading():
        for _ in range(4):
            prov._build(p.id)
    assert len(keys) == 1
    prov._build(p.id)                                   # outside a pass: the files looked at
    assert len(keys) == 2


def test_a_profile_changed_by_its_caller_is_not_what_the_next_one_gets(tmp_path):
    store, p = _store(tmp_path)
    prov = SectionDataProvider(store)
    built = prov._build(p.id)
    built.profile.metadata["reference_height"] = {"s": 0.1, "z": 3.0}
    again = prov._build(p.id)
    assert "reference_height" not in again.profile.metadata
    assert "reference_height" not in store.profile(p.id).metadata
