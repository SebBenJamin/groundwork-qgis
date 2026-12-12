"""An edit writes the map and 3D shapes of only the pieces it touched (``update_derived``):
the rows come out as a whole rebuild writes them, and no other row is touched."""
import shutil

import numpy as np
from osgeo import ogr

from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
from groundwork_geophysics.core.model import Profile
from groundwork_geophysics.store.gpkg_store import ProjectStore
from groundwork_geophysics.store.interp_store import DERIVED

CRS = "EPSG:25832"


def _rows(path) -> list:
    """Every derived row as (table, piece, feature, name, type, geometry), sorted."""
    ds = ogr.Open(str(path))
    try:
        out = []
        for name in DERIVED:
            for f in ds.GetLayerByName(name):
                out.append((name, f["piece_id"], f["feature_id"], f["name"], f["type"],
                            f.GetGeometryRef().ExportToIsoWkt()))
        return sorted(out)
    finally:
        ds = None


def _setup(tmp_path):
    store = ProjectStore.create(tmp_path / "p.gpkg", CRS)
    a = Profile("pa", "A", np.array([[100.0, 200.0], [110.0, 200.0]]), CRS)
    b = Profile("pb", "B", np.array([[100.0, 300.0], [100.0, 320.0]]), CRS)
    for p in (a, b):
        store.save_profile(p)
    store.ensure_interpretation()
    v = store.current_version().id
    fa = InterpFeature(new_id(), v, type="clay", name="Clay")
    fb = InterpFeature(new_id(), v, type="fault", name="F1")
    p1 = InterpPiece(new_id(), v, fa.id, "pa", "polygon",
                     [(1.0, 50.0), (4.0, 50.0), (4.0, 47.0), (1.0, 47.0)])
    p2 = InterpPiece(new_id(), v, fa.id, "pb", "line", [(2.0, 49.0), (9.0, 48.0)])
    p3 = InterpPiece(new_id(), v, fb.id, "pa", "line", [(5.0, 49.0), (8.0, 46.0)])
    store.write_interp(features=[fa, fb], pieces=[p1, p2, p3])
    chain = {p.id: p.chainage for p in (a, b)}
    store.rebuild_derived(v, chain)
    return store, v, chain, (fa, fb), (p1, p2, p3)


def _rebuilt(store, tmp_path, v, chain) -> list:
    """The rows a whole rebuild of a copy of ``store`` writes."""
    copy = tmp_path / f"copy{len(list(tmp_path.iterdir()))}.gpkg"
    shutil.copy(store.path, copy)
    other = ProjectStore.open(copy)
    other.rebuild_derived(v, chain)
    return _rows(copy)


def test_one_edited_piece_is_written_as_a_rebuild_would(tmp_path):
    store, v, chain, _feats, (p1, p2, p3) = _setup(tmp_path)
    p1.vertices = [(1.0, 50.0), (6.0, 50.0), (6.0, 45.0), (1.0, 45.0)]
    store.write_interp(pieces=[p1])
    before = [r for r in _rows(store.path) if r[1] != p1.id]
    store.update_derived(v, {p1.id}, (), {"pa": chain["pa"]})     # its profile only
    assert _rows(store.path) == _rebuilt(store, tmp_path, v, chain)
    assert [r for r in _rows(store.path) if r[1] != p1.id] == before   # nothing else


def test_renamed_feature_rewrites_all_its_pieces(tmp_path):
    store, v, chain, (fa, _fb), (_p1, p2, _p3) = _setup(tmp_path)
    fa.name = "Sandy clay"
    store.write_interp(features=[fa])
    store.update_derived(v, (), {fa.id}, chain)
    rows = _rows(store.path)
    assert rows == _rebuilt(store, tmp_path, v, chain)
    assert {r[3] for r in rows if r[1] == p2.id} == {"Sandy clay"}     # on the other profile


def test_deleted_piece_loses_its_rows(tmp_path):
    store, v, chain, _feats, (_p1, _p2, p3) = _setup(tmp_path)
    store.write_interp(deleted=[p3.id])                 # its feature goes with its last piece
    store.update_derived(v, {p3.id}, {p3.feature_id}, {})
    rows = _rows(store.path)
    assert rows == _rebuilt(store, tmp_path, v, chain)
    assert not [r for r in rows if r[1] == p3.id]


def test_nothing_named_changes_nothing(tmp_path):
    store, v, chain, _feats, _pieces = _setup(tmp_path)
    before = _rows(store.path)
    store.update_derived(v, (), (), chain)
    assert _rows(store.path) == before
