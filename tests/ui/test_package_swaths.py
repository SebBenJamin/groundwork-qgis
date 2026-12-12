"""Package Project… with array radar: the time slices keep their place beside the Groundwork
file (so Time Slices… run again in the package writes over them), a swath's channel files are
one row of the dialog, and many files that are not found are counted, not listed."""
import numpy as np
import pytest

from swath_store import OFFSETS, make_swath


@pytest.fixture
def packed(qgis_app, tmp_path):
    """(project, store, provider, profile): a saved project with a swath of five channels and
    one time slice."""
    from osgeo import gdal
    from qgis.core import QgsProject

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.project_actions import use_store
    from groundwork_geophysics.ui.time_slice_layers import show_slice, slice_folder
    work = tmp_path / "work"
    work.mkdir()
    store, p = make_swath(work)
    project = QgsProject()
    project.setFileName(str(work / "site.qgz"))
    use_store(store, project)
    new = tmp_path / "new.tif"
    ds = gdal.GetDriverByName("GTiff").Create(str(new), 4, 4, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((0, 1, 0, 4, 0, -1))
    ds.GetRasterBand(1).WriteArray(np.ones((4, 4), dtype=np.float32))
    ds = None
    slice_folder(store).mkdir(parents=True, exist_ok=True)
    show_slice(store, project, new, 5.0, 10.0, None)
    assert project.write()
    yield project, store, SectionDataProvider(store), p
    project.clear()


def _rows(dialog, title):
    for i in range(dialog.tree.topLevelItemCount()):
        top = dialog.tree.topLevelItem(i)
        if top.text(0) == title:
            return [[top.child(k).text(c) for c in range(3)] for k in range(top.childCount())]
    return []


def test_time_slices_keep_their_place_beside_the_groundwork_file(packed, tmp_path):
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    from groundwork_geophysics.ui.package_project import (layer_sources, make_plan,
                                                          write_package)
    from groundwork_geophysics.ui.time_slice_layers import slice_folder, slice_path
    project, store, provider, _p = packed
    plan = make_plan(project, store, provider)
    name = slice_path(store, 5.0, 10.0).name
    [item] = [i for i in plan.items if i.kind == "layer" and i.source.name == name]
    assert item.target == f"p_slices/{name}" and item.optional
    out = tmp_path / "package"
    write_package(plan, out, layer_sources(plan, out))
    copy = ProjectStore.open(out / "p.gpkg")
    assert slice_path(copy, 5.0, 10.0).is_file()            # where Time Slices… writes it
    assert slice_folder(copy) == out / "p_slices" and not (out / "layers").exists()


def test_a_swaths_channel_files_are_one_row_of_the_dialog(packed):
    from groundwork_geophysics.ui.package_dialog import PackageDialog
    from groundwork_geophysics.ui.package_project import make_plan
    project, store, provider, _p = packed
    plan = make_plan(project, store, provider)
    assert len([i for i in plan.items if i.kind == "data"]) == 5      # the plan: every file
    dialog = PackageDialog(plan)
    [row] = _rows(dialog, "Model and data files")
    assert row[0] == "P1: 5 channel files" and row[1] == "data/P1/"


def test_many_files_not_found_are_counted(packed, tmp_path):
    from pathlib import Path

    from groundwork_geophysics.ui.package_dialog import NOT_PACKED, PackageDialog, done_message
    from groundwork_geophysics.ui.package_project import (layer_sources, make_plan,
                                                          skipped_lines, write_package)
    project, store, provider, p = packed
    for d in store.datasets(p.id):
        if d.id != "c1":
            Path(d.source_path).unlink()
    plan = make_plan(project, store, provider)
    assert len(plan.skipped) == len(OFFSETS) - 1            # the plan itself: every file
    assert skipped_lines(plan) == [("P1: 4 data files", "their files are not found")]
    dialog = PackageDialog(plan)
    assert _rows(dialog, NOT_PACKED) == [["P1: 4 data files", "their files are not found", ""]]
    out = tmp_path / "package"
    result = write_package(plan, out, layer_sources(plan, out))
    assert "P1: 4 data files: their files are not found" in done_message(result)


def test_a_few_files_not_found_are_named(packed):
    from pathlib import Path

    from groundwork_geophysics.ui.package_project import MISSING, make_plan, skipped_lines
    project, store, provider, p = packed
    Path(next(d for d in store.datasets(p.id) if d.id == "c2").source_path).unlink()
    plan = make_plan(project, store, provider)
    assert skipped_lines(plan) == [("P1: Channel 2", MISSING)]
