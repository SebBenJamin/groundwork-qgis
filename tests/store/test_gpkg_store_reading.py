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
    st.profiles()                                      # outside a pass: read once, then kept
    st.profiles()
    assert len(opened) == 1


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
    st.profile(p.id), st.profile(p.id)                 # the file is unchanged: kept
    with st.reading():
        st.station_sets(p.id)
    assert reads == []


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


# -- answers kept across passes ----------------------------------------------------------------
def _dataset(p, s, did="d1", name="Model"):
    from groundwork_geophysics.core.model import Dataset
    return Dataset(did, p.id, s.id, "ert_model", "m.dat", 0.0, "", "bert", {}, {}, name=name)


def _counted(monkeypatch):
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    reads = []
    for name in ("_read_profile", "_read_profiles", "_read_station_sets", "_read_datasets"):
        real = getattr(ProjectStore, name)
        monkeypatch.setattr(ProjectStore, name, lambda self, *a, _n=name, _r=real:
                            reads.append(_n) or _r(self, *a))
    return reads


def _ask(st, pid):
    return ([q.name for q in st.profiles()], st.profile(pid).name,
            [(x.name, x.xyz.tolist()) for x in st.station_sets(pid)],
            [(d.id, d.name, d.reader_options) for d in st.datasets(pid)])


def test_answers_are_kept_across_passes_while_the_file_is_unchanged(qgis_app, tmp_path,
                                                                     monkeypatch):
    st, p = _store(tmp_path)
    first = _ask(st, p.id)
    reads = _counted(monkeypatch)
    for _ in range(3):
        with st.reading():
            assert _ask(st, p.id) == first
        assert _ask(st, p.id) == first
    assert reads == []
    st.station_sets(p.id)[0].xyz[0, 2] = -5.0          # a caller's own copy
    assert st.station_sets(p.id)[0].xyz[0, 2] == 100.0


def _writes(p, s):
    """(label, write, what the next read must show) for every kind of write."""
    from dataclasses import replace
    moved = np.array([[0.0, 0.0], [60.0, 0.0]])
    return [
        ("save_profile", lambda st: st.save_profile(replace(p, name="P9")),
         lambda st: st.profile(p.id).name == "P9" and st.profiles()[0].name == "P9"),
        ("rename_profile", lambda st: st.rename_profile(p.id, "Renamed"),
         lambda st: st.profile(p.id).name == "Renamed"),
        ("set_profile_metadata", lambda st: st.set_profile_metadata({p.id: {"k": 1}}),
         lambda st: st.profile(p.id).metadata.get("k") == 1),
        ("save_station_set", lambda st: st.save_station_set(replace(
            s, xyz=s.xyz + np.array([0.0, 0.0, 1.0]))),
         lambda st: st.station_sets(p.id)[0].xyz[0, 2] == 101.0),
        ("save_dataset", lambda st: st.save_dataset(_dataset(p, s)),
         lambda st: [d.id for d in st.datasets(p.id)] == ["d1"]),
        ("save_import", lambda st: st.save_import(replace(p, name="Imp"), None,
                                                  _dataset(p, s, "d2")),
         lambda st: st.profile(p.id).name == "Imp" and
         [d.id for d in st.datasets(p.id)] == ["d2"]),
        ("set_options", lambda st: (st.save_dataset(_dataset(p, s)),
                                    st.datasets(p.id),
                                    st.set_options({"d1": {"o": 2}})),
         lambda st: st.datasets(p.id)[0].reader_options == {"o": 2}),
        ("remember_facts", lambda st: (st.save_dataset(_dataset(p, s)), st.datasets(p.id),
                                       st.remember_facts({"d1": {"f": 3}})),
         lambda st: st.datasets(p.id)[0].provenance == {"f": 3}),
        ("delete_dataset", lambda st: (st.save_dataset(_dataset(p, s)), st.datasets(p.id),
                                       st.delete_dataset("d1")),
         lambda st: st.datasets(p.id) == []),
        ("move_profile_line", lambda st: st.move_profile_line(p.id, moved),
         lambda st: st.profile(p.id).xy[-1, 0] == 60.0),
        ("delete_profile", lambda st: st.delete_profile(p.id),
         lambda st: st.profiles() == [] and st.station_sets(p.id) == []),
        ("set_boreholes_hidden", lambda st: st.set_boreholes_hidden(p.id, [("L", "B1")], True),
         lambda st: st.hidden_boreholes(p.id) == {("L", "B1")}),
        ("ensure_interpretation", lambda st: st.ensure_interpretation(),
         lambda st: st.has_interpretation() and bool(st.versions())),
        ("ensure_field_notes", lambda st: st.ensure_field_notes(),
         lambda st: st.has_field_notes()),
    ]


def test_every_write_through_the_store_is_read_afresh(qgis_app, tmp_path):
    from groundwork_geophysics.core.model import profile_from_stations
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    labels = [w[0] for w in _writes(*profile_from_stations(
        "P1", "EPSG:25832", np.array([[0, 0, 100], [50, 0, 102.0]])))]
    failed = []
    for i, label in enumerate(labels):
        folder = tmp_path / f"w{i}"
        folder.mkdir()
        st, p = _store(folder)
        s = st.station_sets(p.id)[0]
        write, check = {w[0]: (w[1], w[2]) for w in _writes(p, s)}[label]
        with st.reading():                             # asked in a pass and outside it
            _ask(st, p.id), st.hidden_boreholes(p.id), st.has_interpretation()
            st.has_field_notes()
        _ask(st, p.id)
        write(st)
        if not check(st):
            failed.append(label)
        with st.reading():
            if not check(st):
                failed.append(label + " (pass)")
        if not check(ProjectStore.open(st.path)):      # another store object of the file
            failed.append(label + " (other)")
    assert failed == []


def test_a_write_by_another_store_object_is_read_afresh(qgis_app, tmp_path):
    from dataclasses import replace

    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st, p = _store(tmp_path)
    assert st.profile(p.id).name == "P1"
    other = ProjectStore(st.path, st.crs_authid)
    other.save_profile(replace(p, name="Other"))
    assert st.profile(p.id).name == "Other"


def _sqlite_rename(path, name, wal=False):
    """A change made without the plugin (as QGIS's own editing or another program would),
    in a table without geometry (SQLite here lacks the GeoPackage's spatial functions)."""
    import sqlite3
    con = sqlite3.connect(str(path))
    try:
        if wal:
            con.execute("PRAGMA journal_mode=WAL")
        con.execute("UPDATE station_sets SET name = ?", (name,))
        con.commit()
    finally:
        con.close()


def _set_name(st, pid):
    return st.station_sets(pid)[0].name


def _times(path):
    """The modification times of the file and its SQLite side files."""
    import os
    return {str(path) + x: os.stat(str(path) + x).st_mtime_ns for x in ("", "-wal", "-shm")
            if os.path.exists(str(path) + x)}


def _put_back(times):
    """Times as they were: a file system that is slow to update them is no excuse."""
    import os
    for name, ns in times.items():
        if os.path.exists(name):
            os.utime(name, ns=(ns, ns))


def test_a_change_from_outside_is_read_afresh_at_once(qgis_app, tmp_path, monkeypatch):
    """Same length, same second: the file's size and time may not change, its SQLite header
    does."""
    from groundwork_geophysics.store import gpkg_store
    st, p = _store(tmp_path)
    _set_name(st, p.id)
    writes = dict(gpkg_store._WRITES)
    for name in ("S2", "S3", "S4"):
        times = _times(st.path)
        _sqlite_rename(st.path, name)
        _put_back(times)
        assert _set_name(st, p.id) == name
        with st.reading():
            assert _set_name(st, p.id) == name
    assert gpkg_store._WRITES == writes                # seen by the file, not by a note


def test_a_change_from_outside_in_wal_mode_is_read_afresh(qgis_app, tmp_path):
    """A GeoPackage QGIS switched to WAL: commits go to the -wal file, the main file stays
    as it was; a connection held open keeps the -wal and -shm files in place."""
    import sqlite3
    st, p = _store(tmp_path)
    holder = sqlite3.connect(str(st.path))
    try:
        holder.execute("PRAGMA journal_mode=WAL")
        holder.execute("SELECT count(*) FROM station_sets").fetchall()
        _set_name(st, p.id)
        for name in ("W1", "W2", "W3", "W4"):           # same length, many commits
            times = _times(st.path)
            holder.execute("UPDATE station_sets SET name = ?", (name,))
            holder.commit()
            _put_back(times)
            assert _set_name(st, p.id) == name
        holder.execute("PRAGMA wal_checkpoint(RESTART)")
        for name in ("R1", "R2"):                      # the WAL written again from its start
            times = _times(st.path)
            holder.execute("UPDATE station_sets SET name = ?", (name,))
            holder.commit()
            _put_back(times)
            assert _set_name(st, p.id) == name
    finally:
        holder.close()
    _sqlite_rename(st.path, "Z9")
    assert _set_name(st, p.id) == "Z9"


def test_the_soundings_and_las_writers_drop_what_the_store_kept(qgis_app, tmp_path):
    from groundwork_geophysics.core.las_log import read_las_log
    from groundwork_geophysics.core.soundings import Sounding
    from groundwork_geophysics.store import gpkg_store
    from groundwork_geophysics.store.las_table import write_las_table
    from groundwork_geophysics.store.soundings_table import write_soundings
    from pathlib import Path
    st, p = _store(tmp_path)
    key = gpkg_store._file_key(st.path)
    for write in (
            lambda: write_soundings(st.path, [Sounding("A", np.array([0.0]), np.array([5.0]))],
                                    [(1.0, 2.0)], [None], "TEM", "EPSG:25832"),
            lambda: write_las_table(st.path, [("B", read_las_log(
                Path(__file__).resolve().parent.parent / "fixtures" / "las" /
                "wrapped_metres.las"), 0.0)])):
        st.profile(p.id)
        assert key in gpkg_store._SHARED
        before = gpkg_store._WRITES.get(key, 0)
        write()
        assert key not in gpkg_store._SHARED and gpkg_store._WRITES[key] > before
        assert st.profile(p.id).name == "P1"


def test_a_read_racing_a_write_is_not_kept(qgis_app, tmp_path, monkeypatch):
    """What was read while the plugin wrote is handed out once, never kept."""
    from groundwork_geophysics.store import gpkg_store
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st, p = _store(tmp_path)
    real = ProjectStore._read_profile

    def read_then_write(self, pid):
        out = real(self, pid)
        gpkg_store.note_written(self.path)             # a write noted meanwhile
        return out
    monkeypatch.setattr(ProjectStore, "_read_profile", read_then_write)
    assert st.profile(p.id).name == "P1"
    kept = gpkg_store._SHARED.get(gpkg_store._file_key(st.path))
    assert kept is None or ("profile", p.id) not in kept[1]


def test_profile_lines_are_the_profiles_lines_and_cannot_be_changed(tmp_path):
    import numpy as np
    import pytest

    from groundwork_geophysics.core.model import Profile
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "wb.gpkg", "EPSG:25832")
    for k, name in enumerate(("B", "A")):
        st.save_profile(Profile(f"p{k}", name, np.array([[0.0, k], [10.0, k]]), "EPSG:25832"))
    lines = st.profile_lines()
    assert [(q.id, q.name, q.xy.tolist()) for q in lines] == \
        [(p.id, p.name, p.xy.tolist()) for p in st.profiles()]
    with pytest.raises(ValueError):
        lines[0].xy[0, 0] = 5.0
    st.save_profile(Profile("p0", "B", np.array([[1.0, 0.0], [10.0, 0.0]]), "EPSG:25832"))
    assert st.profile_lines()[1].xy[0].tolist() == [1.0, 0.0]     # read afresh after a write
