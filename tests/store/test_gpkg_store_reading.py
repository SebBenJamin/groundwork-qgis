"""Reads in one pass share one open GeoPackage (opening it is slow on a USB stick)."""
import numpy as np


def _store(tmp_path):
    from groundwork_geophysics.core.model import profile_from_stations
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    p, s = profile_from_stations("P1", "EPSG:25832", np.array([[0, 0, 100], [50, 0, 102.0]]))
    st.save_profile(p)
    st.save_station_set(s)
    return st, p


def test_reads_in_a_pass_open_the_file_once(qgis_app, tmp_path, monkeypatch):
    from osgeo import ogr

    from groundwork_geophysics.store import gpkg_store
    st, p = _store(tmp_path)
    opened = []
    real = ogr.Open
    monkeypatch.setattr(gpkg_store.ogr, "Open", lambda *a: opened.append(a) or real(*a))
    with st.reading():
        for _ in range(5):
            assert st.profile(p.id).name == "P1"
            assert len(st.station_sets(p.id)) == 1
            assert st.datasets(p.id) == []
    assert len(opened) == 1
    opened.clear()
    st.profiles()                                      # outside a pass: as before
    st.profiles()
    assert len(opened) == 2


def test_a_write_during_a_pass_is_seen_by_the_next_read(qgis_app, tmp_path):
    from dataclasses import replace
    st, p = _store(tmp_path)
    with st.reading():
        assert [q.name for q in st.profiles()] == ["P1"]
        st.save_profile(replace(p, id="p2", name="P2"))
        assert [q.name for q in st.profiles()] == ["P1", "P2"]
        with st.reading():                             # nested: still the one pass
            assert st.profile("p2").name == "P2"


def test_a_question_asked_again_in_a_pass_is_answered_from_what_was_read(qgis_app, tmp_path,
                                                                          monkeypatch):
    """Drawing a section asks for the same profile, station sets and datasets many times:
    in one pass each is read once."""
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st, p = _store(tmp_path)
    reads = []
    for name in ("_read_profile", "_read_profiles", "_read_station_sets", "_read_datasets"):
        real = getattr(ProjectStore, name)
        monkeypatch.setattr(ProjectStore, name, lambda self, *a, _n=name, _r=real:
                            reads.append(_n) or _r(self, *a))
    with st.reading():
        for _ in range(4):
            st.profile(p.id), st.profiles(), st.station_sets(p.id), st.datasets(p.id)
    assert sorted(reads) == ["_read_datasets", "_read_profile", "_read_profiles",
                             "_read_station_sets"]
    reads.clear()
    st.profile(p.id), st.profile(p.id)                 # outside a pass: read each time
    assert reads == ["_read_profile"] * 2


def test_every_answer_in_a_pass_is_the_callers_own(qgis_app, tmp_path):
    """A caller may change what it got (as it may outside a pass): the next one still gets
    what the file says."""
    st, p = _store(tmp_path)
    with st.reading():
        first = st.profile(p.id)
        first.metadata["topography"] = "dem"
        first.xy[0, 0] = 99.0
        sets = st.station_sets(p.id)
        sets[0].xyz[0, 2] = -1.0
        again = st.profile(p.id)
        assert "topography" not in again.metadata and again.xy[0, 0] == 0.0
        assert st.station_sets(p.id)[0].xyz[0, 2] == 100.0
        assert st.profiles()[0] is not st.profiles()[0]


def test_nothing_read_in_a_pass_outlives_a_write_or_the_pass(qgis_app, tmp_path):
    from dataclasses import replace
    st, p = _store(tmp_path)
    with st.reading():
        assert st.profile(p.id).name == "P1"
        assert not st.has_interpretation() and not st.has_field_notes()
        st.save_profile(replace(st.profile(p.id), name="Renamed"))
        st.ensure_interpretation()
        assert st.profile(p.id).name == "Renamed"
        assert st.has_interpretation() and st.versions()
    other = type(st).open(st.path)                     # as another program would write it
    other.save_profile(replace(other.profile(p.id), name="Elsewhere"))
    with st.reading():
        assert st.profile(p.id).name == "Elsewhere"


def test_a_missing_profile_is_missing_each_time_in_a_pass(qgis_app, tmp_path):
    import pytest
    st, _p = _store(tmp_path)
    with st.reading():
        for _ in range(2):
            with pytest.raises(KeyError):
                st.profile("nope")


def test_a_pass_leaves_no_handle_on_the_file(qgis_app, tmp_path):
    """After a pass the file can be renamed (Windows refuses that while a handle is open),
    also when the pass ended with an error."""
    st, p = _store(tmp_path)
    try:
        with st.reading():
            st.profiles()
            raise RuntimeError("stopped")
    except RuntimeError:
        pass
    moved = st.path.with_name("moved.gpkg")
    st.path.rename(moved)
    moved.rename(st.path)
    assert st.profile(p.id).name == "P1"


def test_a_change_made_by_qgis_during_a_pass_is_not_blocked(qgis_app, tmp_path):
    """While a pass holds the file open for reading, QGIS can still commit an edit of a
    layer of the same file, and the next pass reads it."""
    from qgis.core import QgsVectorLayer
    st, p = _store(tmp_path)
    layer = QgsVectorLayer(st.layer_uri("profiles"), "profiles", "ogr")
    assert layer.isValid()
    with st.reading():
        assert st.profile(p.id).name == "P1"
        assert layer.startEditing()
        feature = next(layer.getFeatures())
        assert layer.changeAttributeValue(feature.id(), layer.fields().indexOf("name"), "Q")
        assert layer.commitChanges()
    with st.reading():
        assert st.profile(p.id).name == "Q"
    del layer
