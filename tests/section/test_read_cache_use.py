"""The section's model reads are remembered beside the project: a second opening takes them
from the cache folder, a changed file or line reads again, and no cache is ever needed."""
import os

import numpy as np
import pytest

from tests.section.test_placement_resolve import _map_points, _map_profile


@pytest.fixture
def counted(monkeypatch):
    """Counts the real file reads (``readers.read``)."""
    from groundwork_geophysics import readers
    calls = []
    real = readers.read

    def read(*a, **k):
        calls.append(a[0])
        return real(*a, **k)
    monkeypatch.setattr(readers, "read", read)
    return calls


def _values(provider, pid):
    return provider.layers(pid)[0].mesh.values.copy()


def test_a_second_provider_reads_from_the_cache(qgis_app, store_with_model, counted):
    from groundwork_geophysics.section.data import SectionDataProvider, cache_folder

    st, p, _src = store_with_model
    first = _values(SectionDataProvider(st), p.id)
    assert len(counted) == 1
    assert len(list(cache_folder(st).glob("d1-*.npz"))) == 1
    again = _values(SectionDataProvider(st), p.id)
    assert len(counted) == 1                      # no second file read
    np.testing.assert_array_equal(first, again)


def test_a_changed_file_is_read_again(qgis_app, store_with_model, counted):
    from groundwork_geophysics.section.data import SectionDataProvider, cache_folder

    st, p, src = store_with_model
    _values(SectionDataProvider(st), p.id)
    t = os.stat(src).st_mtime + 60
    os.utime(src, (t, t))
    _values(SectionDataProvider(st), p.id)
    assert len(counted) == 2
    assert len(list(cache_folder(st).glob("d1-*.npz"))) == 1     # the old one is gone


def test_a_new_line_reads_a_map_file_again(qgis_app, tmp_path, counted):
    from groundwork_geophysics.section.data import SectionDataProvider

    pts = _map_points()
    st, p, _d = _map_profile(tmp_path, pts[-1])
    _values(SectionDataProvider(st), p.id)
    p.xy = np.array([pts[len(pts) // 2], pts[-1]])
    st.save_profile(p)
    _values(SectionDataProvider(st), p.id)
    assert len(counted) == 2


def test_a_moved_project_folder_and_a_plugin_update_keep_the_reads(qgis_app, tmp_path,
                                                                   counted, monkeypatch):
    """A file named relative to the project: the folder moved as a whole (modification
    times kept) and a new plugin version still find the remembered read."""
    import shutil

    from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    from groundwork_geophysics.ui import help as help_module
    from tests.conftest import FIXTURES

    home = tmp_path / "before"
    home.mkdir()
    src = home / "f001_res.dat"
    shutil.copy2(FIXTURES / "ert" / "f001_res.dat", src)
    st = ProjectStore.create(home / "p.gpkg", "EPSG:25832")
    p, s = profile_from_stations("P1", "EPSG:25832", np.array([[0, 0, 100], [50, 0, 102.0]]))
    st.save_profile(p)
    st.save_station_set(s)
    mt, sha = file_fingerprint(src)
    st.save_dataset(Dataset("d1", p.id, s.id, "ert_model", "f001_res.dat", mt, sha,
                            "r2_res_dat", {"z_kind": "elevation"}, {}, name="P1 model"))
    first = _values(SectionDataProvider(st), p.id)
    assert len(counted) == 1
    del st
    moved = shutil.copytree(home, tmp_path / "after")       # copy2: times kept
    monkeypatch.setattr(help_module, "plugin_version", lambda: "99.0.0")
    again = _values(SectionDataProvider(ProjectStore.open(moved / "p.gpkg")), p.id)
    assert len(counted) == 1                                # no second file read
    np.testing.assert_array_equal(first, again)


def test_an_unwritable_cache_is_skipped(qgis_app, store_with_model, counted):
    from groundwork_geophysics.section.data import SectionDataProvider, cache_folder

    st, p, _src = store_with_model
    cache_folder(st).write_text("a file where the folder should be")
    assert _values(SectionDataProvider(st), p.id).size > 0
    assert _values(SectionDataProvider(st), p.id).size > 0
    assert len(counted) == 2                      # read from the file both times
