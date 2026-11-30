"""The ``interp_grounds`` table (task 11, round 3, R6): per frozen interpretation version and
profile it has pieces on, the ground those pieces hang on. Made on first use, like the other
interpretation tables (no schema step): an older store opens and works without it."""
import numpy as np
import pytest

from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id


def _tables(path):
    from osgeo import ogr
    ds = ogr.Open(str(path))
    try:
        return {ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())}
    finally:
        ds = None


def _piece(st, p, z=-3.0):
    st.ensure_interpretation()
    v = st.current_version().id
    f = InterpFeature(new_id(), v, type="clay", name="A")
    st.save_feature(f)
    piece = InterpPiece(new_id(), v, f.id, p.id, "line", [(1.0, z), (5.0, z)])
    st.save_piece(piece)
    return piece


GROUND = {"s": [0.0, 50.0], "z": [100.0, 102.0]}


def test_an_older_store_has_no_table_and_opens(store_with_model):
    from groundwork_geophysics.store.gpkg_store import SCHEMA_VERSION, ProjectStore
    st, p, _ = store_with_model
    _piece(st, p)
    frozen = st.freeze_current("old")                  # as a build before this one froze
    assert "interp_grounds" not in _tables(st.path)
    again = ProjectStore.open(st.path)
    assert again.frozen_grounds(frozen.id) == {}
    assert SCHEMA_VERSION == 4                          # no schema step


def test_made_on_the_first_freeze_with_one_row_per_profile_with_pieces(store_with_model):
    from groundwork_geophysics.core.model import profile_from_polyline
    st, p, _ = store_with_model
    piece = _piece(st, p)
    other = profile_from_polyline("O", st.crs_authid, np.array([[0.0, 9.0], [9.0, 9.0]]))
    st.save_profile(other)
    frozen = st.freeze_current("R1", grounds={
        p.id: {"ground": GROUND, "marked": [piece.id], "kept": True, "shift": 2.5},
        other.id: {"ground": GROUND, "marked": [], "kept": False, "shift": None}})
    assert "interp_grounds" in _tables(st.path)
    [copy] = st.pieces(frozen.id, p.id)
    assert st.frozen_grounds(frozen.id) == {
        p.id: {"ground": GROUND, "marked": [copy.id], "kept": True, "shift": 2.5}}


def test_rows_go_with_their_profile(store_with_model):
    st, p, _ = store_with_model
    _piece(st, p)
    frozen = st.freeze_current("R1", grounds={
        p.id: {"ground": GROUND, "marked": [], "kept": False, "shift": None}})
    st.delete_profile(p.id)
    assert st.frozen_grounds(frozen.id) == {}
    assert st.pieces(frozen.id, p.id)                   # the frozen pieces stay, as before


def test_read_once_per_restore(store_with_model, monkeypatch):
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, _ = store_with_model
    _piece(st, p, 98.0)
    provider = SectionDataProvider(st)
    frozen = provider.freeze_interpretation("R1")
    reads = []
    real = st.frozen_grounds
    monkeypatch.setattr(st, "frozen_grounds", lambda vid: reads.append(vid) or real(vid))
    provider.restore_interpretation(frozen.id)
    assert reads == [frozen.id]
    assert [v for _s, v in st.pieces(st.current_version().id, p.id)[0].vertices] == \
        pytest.approx([98.0, 98.0])
