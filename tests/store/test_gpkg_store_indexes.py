"""The store's attribute indexes: made with a new file, added once to a file made before them
(which then reads the same), and nothing else of the file changed by them."""
import os
import stat

import numpy as np

from groundwork_geophysics.core.model import Dataset, Profile, attach_station_set


def _indexes(path) -> set[str]:
    import sqlite3
    con = sqlite3.connect(str(path))
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'index' "
                                          "AND name LIKE 'gw_%'")}
    finally:
        con.close()


def _rows(path) -> dict:
    """Every table's rows (and the schema of each table) as plain values."""
    import sqlite3
    con = sqlite3.connect(str(path))
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'rtree_%' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        out = {}
        for t in tables:
            sql = con.execute("SELECT sql FROM sqlite_master WHERE name = ?", (t,)).fetchone()
            out[t] = (sql[0], sorted(map(repr, con.execute(f'SELECT * FROM "{t}"'))))
        return out
    finally:
        con.close()


def _fill(st, n=3):
    for k in range(n):
        p = Profile(f"p{k}", f"Line {k}", np.array([[0.0, 10.0 * k], [100.0, 10.0 * k]]),
                    "EPSG:25832", {"k": k})
        st.save_profile(p)
        s = attach_station_set(p, "ERT", "ert", np.array([[0.0, 10.0 * k, 50.0],
                                                          [50.0, 10.0 * k, 51.0]]))
        s.id = f"s{k}"
        st.save_station_set(s)
        st.save_dataset(Dataset(f"d{k}", p.id, s.id, "ert_model", "m.vtk", 0.0, "", "vtk",
                                {}, {}))


def _old_file(path, monkeypatch):
    """A store as 0.19 wrote it: no indexes."""
    from groundwork_geophysics.store import gpkg_store
    with monkeypatch.context() as m:
        m.setattr(gpkg_store, "_add_indexes", lambda _path: False)
        st = gpkg_store.ProjectStore.create(path, "EPSG:25832")
        _fill(st)
    assert not _indexes(path)
    return st


def _answers(st):
    out = []
    for p in st.profiles():
        sets = st.station_sets(p.id)
        out.append((p.id, p.name, p.xy.tolist(), p.metadata,
                    [(s.id, s.name, s.xyz.tolist(), s.numbers.tolist(), s.chainage.tolist())
                     for s in sets],
                    [(d.id, d.kind, d.source_path) for d in st.datasets(p.id)]))
    return out


def test_a_new_store_has_the_indexes(tmp_path):
    from groundwork_geophysics.store.gpkg_store import INDEXES, ProjectStore
    ProjectStore.create(tmp_path / "wb.gpkg", "EPSG:25832")
    assert _indexes(tmp_path / "wb.gpkg") == {name for name, _t, _c in INDEXES}


def test_an_old_store_gets_the_indexes_and_reads_the_same(tmp_path, monkeypatch):
    from groundwork_geophysics.store.gpkg_store import INDEXES, ProjectStore
    path = tmp_path / "old.gpkg"
    old = _old_file(path, monkeypatch)
    before, rows = _answers(old), _rows(path)
    st = ProjectStore.open(path)
    assert _indexes(path) == {name for name, _t, _c in INDEXES}
    assert _rows(path) == rows                  # no table and no row changed
    assert _answers(st) == before
    # the lookups the indexes are made for use them
    import sqlite3
    con = sqlite3.connect(str(path))
    try:
        plan = " ".join(r[-1] for r in con.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM stations WHERE set_id = 's1'"))
    finally:
        con.close()
    assert "gw_stations_set_id" in plan


def test_a_read_only_old_store_opens_without_them(tmp_path, monkeypatch):
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    path = tmp_path / "old.gpkg"
    old = _old_file(path, monkeypatch)
    before = _answers(old)
    os.chmod(path, stat.S_IREAD)
    try:
        st = ProjectStore.open(path)
        assert _answers(st) == before
        assert not _indexes(path)
    finally:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


def test_datasets_keep_their_order_numbers(tmp_path):
    # the next number is the highest so far plus one (asked of the table, not read whole)
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "wb.gpkg", "EPSG:25832")
    _fill(st)
    st.save_dataset(Dataset("d1", "p1", "s1", "ert_model", "other.vtk", 0.0, "", "vtk", {}, {}))
    import sqlite3
    con = sqlite3.connect(str(tmp_path / "wb.gpkg"))
    try:
        seqs = dict(con.execute("SELECT id, seq FROM datasets"))
    finally:
        con.close()
    assert seqs == {"d0": 1, "d1": 2, "d2": 3}
    st.save_dataset(Dataset("d3", "p1", "s1", "ert_model", "x.vtk", 0.0, "", "vtk", {}, {}))
    assert [d.id for d in st.datasets("p1")] == ["d1", "d3"]
