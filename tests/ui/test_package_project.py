"""Package Project…: the project, the Groundwork file, the linked files and the local layers
in one folder that opens elsewhere; no path of this computer in what was rewritten."""
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import FIXTURES


@pytest.fixture
def spread(qgis_app, tmp_path):
    """A project whose files are spread out: the QGIS project and the Groundwork file in
    ``work``, the model in ``inversions``, a GeoPackage layer and a shapefile in ``gis``.
    Returns (project, store, provider, folders)."""
    from osgeo import ogr, osr
    from qgis.core import QgsProject, QgsVectorLayer

    from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.project_actions import use_store
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    work, inv, gis = tmp_path / "work", tmp_path / "inversions", tmp_path / "gis data"
    for folder in (work, inv, gis):
        folder.mkdir()
    src = inv / "f001_res.dat"
    shutil.copy(FIXTURES / "ert" / "f001_res.dat", src)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(25832)
    for name, driver in (("geology.gpkg", "GPKG"), ("roads.shp", "ESRI Shapefile")):
        ds = ogr.GetDriverByName(driver).CreateDataSource(str(gis / name))
        lyr = ds.CreateLayer(Path(name).stem, srs, ogr.wkbPoint)
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt("POINT (1 2)"))
        lyr.CreateFeature(f)
        ds = lyr = None
    project = QgsProject()
    project.setFileName(str(work / "site.qgz"))
    st = ProjectStore.create(work / "site_groundwork.gpkg", "EPSG:25832")
    p, s = profile_from_stations("Line 1/a", "EPSG:25832",
                                 np.array([[0, 0, 100], [50, 0, 102.0]]))
    st.save_profile(p)
    st.save_station_set(s)
    mt, sha = file_fingerprint(src)
    st.save_dataset(Dataset("d1", p.id, s.id, "ert_model", str(src), mt, sha, "r2_res_dat",
                            {"z_kind": "elevation", "response": str(src)}, {},
                            name="P1 model"))
    use_store(st, project)
    layers = [QgsVectorLayer(f"{gis / 'geology.gpkg'}|layername=geology", "Geology", "ogr"),
              QgsVectorLayer(str(gis / "roads.shp"), "Roads", "ogr"),
              QgsVectorLayer("Point?crs=EPSG:25832", "Scratch", "memory")]
    assert all(layer.isValid() for layer in layers)
    project.addMapLayers(layers)
    assert project.write()
    yield project, st, SectionDataProvider(st), (work, inv, gis)
    project.clear()


def _xml(folder: Path) -> str:
    with zipfile.ZipFile(folder / "site.qgz") as z:
        return z.read(next(n for n in z.namelist() if n.endswith(".qgs"))).decode("utf-8")


def test_the_plan_lists_what_goes_in_and_what_cannot(spread):
    from groundwork_geophysics.ui.package_project import ONLINE, TEMPORARY, make_plan
    project, st, provider, _folders = spread
    plan = make_plan(project, st, provider)
    by_kind = {}
    for item in plan.items:
        by_kind.setdefault(item.kind, []).append(item)
    assert [i.target for i in by_kind["project"]] == ["site.qgz"]
    assert [i.target for i in by_kind["store"]] == ["site_groundwork.gpkg"]
    assert len(by_kind["store"][0].layer_ids) >= 2          # its profiles and stations layers
    assert [i.target for i in by_kind["data"]] == ["data/Line_1_a/f001_res.dat"]
    assert sorted(i.target for i in by_kind["layer"]) == ["layers/geology.gpkg",
                                                         "layers/roads.shp"]
    roads = next(i for i in by_kind["layer"] if i.target.endswith(".shp"))
    assert {t for _p, t in roads.parts} >= {"layers/roads.shx", "layers/roads.dbf",
                                            "layers/roads.prj"}
    assert all(i.optional for i in by_kind["layer"]) and not by_kind["data"][0].optional
    assert plan.skipped == [("Scratch", TEMPORARY)] and ONLINE != TEMPORARY
    assert plan.total() == sum(i.size for i in plan.items) > 0


def test_an_unsaved_project_cannot_be_packaged(qgis_app, store_with_model):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.package_project import make_plan
    st, _p, _src = store_with_model
    with pytest.raises(ValueError, match="Save the QGIS project first"):
        make_plan(QgsProject(), st, SectionDataProvider(st))


def test_the_package_opens_from_its_own_folder(spread, tmp_path):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    from groundwork_geophysics.ui.package_project import (layer_sources, make_plan,
                                                          write_package)
    from groundwork_geophysics.ui.project_actions import SCOPE, STORE_KEY
    project, st, provider, (work, inv, gis) = spread
    before = {f: f.read_bytes() for f in (inv / "f001_res.dat", work / "site.qgz")}
    plan = make_plan(project, st, provider)
    out = tmp_path / "out" / "site_package"
    steps = []
    result = write_package(plan, out, layer_sources(plan, out), progress=steps.append)
    assert steps[-1] == 100.0 and steps == sorted(steps)
    assert result.folder == out and result.zip_path is None
    assert (out / "data" / "Line_1_a" / "f001_res.dat").is_file()
    assert (out / "layers" / "roads.dbf").is_file() and (out / "layers" / "geology.gpkg").is_file()
    # nothing of the user's was changed
    assert all(f.read_bytes() == data for f, data in before.items())
    assert st.datasets(st.profiles()[0].id)[0].source_path == str(inv / "f001_res.dat")
    # moved away from where it was made, it still opens: the links are relative
    moved = tmp_path / "elsewhere" / "p"
    moved.parent.mkdir()
    shutil.move(str(out), str(moved))
    packed = ProjectStore.open(moved / "site_groundwork.gpkg")
    [d] = packed.datasets(packed.profiles()[0].id)
    assert d.source_path == "data/Line_1_a/f001_res.dat"
    assert d.reader_options["response"] == "f001_res.dat"
    assert Path(SectionDataProvider(packed).source_path(d)).is_file()
    opened = QgsProject()
    assert opened.read(str(moved / "site.qgz"))
    try:
        assert opened.readEntry(SCOPE, STORE_KEY, "")[0] == "site_groundwork.gpkg"
        valid = {layer.name(): layer.isValid() for layer in opened.mapLayers().values()}
        assert valid["Geology"] and valid["Roads"] and len(valid) == len(project.mapLayers())
        sources = " ".join(layer.source() for layer in opened.mapLayers().values()
                           if layer.providerType() == "ogr")
        assert str(moved.as_posix()) in sources.replace("\\", "/")
        assert "gis data" not in sources and "/work/" not in sources.replace("\\", "/")
    finally:
        opened.clear()


def test_no_path_of_this_computer_travels(spread, tmp_path):
    from groundwork_geophysics.ui.package_project import layer_sources, make_plan, write_package
    project, st, provider, (work, _inv, _gis) = spread
    plan = make_plan(project, st, provider)
    out = tmp_path / "pkg"
    result = write_package(plan, out, layer_sources(plan, out))
    here = [str(tmp_path), tmp_path.as_posix(), "inversions", "gis data"]
    xml = _xml(out)
    assert not [w for w in here if w in xml]
    assert "saveUser" not in xml
    raw = (out / "site_groundwork.gpkg").read_bytes()
    assert not [w for w in here if w.encode() in raw]
    assert not any("stay as they are" in note for note in result.notes)


#: a path of some computer anywhere in a text: a drive, a network share, a home folder
ANY_ABSOLUTE = r'(?<![\w.:/\\])(?:[A-Za-z]:[\\/]|\\\\\w|/(?:home|Users)/)'


def test_no_path_of_this_computer_is_left_anywhere_in_the_project_file(spread, tmp_path):
    """Not only the layers' sources: the GPS tools' layer (by its source), a picture in a
    layout. A file in the package is named by its place there; one that is not is named
    without its folder, and the result names it."""
    import re

    from qgis.core import QgsLayoutItemPicture, QgsPrintLayout

    from groundwork_geophysics.ui.package_project import layer_sources, make_plan, write_package
    project, st, provider, (work, _inv, gis) = spread
    store_layer = next(layer for layer in project.mapLayers().values()
                       if str(st.path) in layer.source())
    project.gpsSettings().setDestinationLayer(store_layer)
    (gis / "north.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName("Plate")
    picture = QgsLayoutItemPicture(layout)
    picture.setPicturePath(str(gis / "north.svg"))
    layout.addLayoutItem(picture)
    project.layoutManager().addLayout(layout)
    assert project.write()
    before = _xml(work)
    assert str(st.path.as_posix()) in before.replace("\\", "/")          # the GPS layer
    plan = make_plan(project, st, provider)
    out = tmp_path / "pkg"
    result = write_package(plan, out, layer_sources(plan, out))
    xml = _xml(out)
    assert not re.findall(ANY_ABSOLUTE, xml)
    assert not [w for w in ("gis data", "inversions", "/work/", str(tmp_path)) if w in xml], \
        [xml[max(0, xml.find(w) - 80):xml.find(w) + 40] for w in ("gis data", "/work/") if w in xml]
    assert 'destinationLayerSource="./site_groundwork.gpkg|layername=' in xml
    assert "./north.svg" in xml
    [note] = [n for n in result.notes if "north.svg" in n]
    assert note == ("1 file the project file names is not in the package: north.svg. It is "
                    "named without its folder now: put it beside the project file to use it.")


def test_a_layer_left_out_keeps_its_place_and_a_zip_is_written(spread, tmp_path):
    from groundwork_geophysics.ui.package_project import layer_sources, make_plan, write_package
    project, st, provider, _folders = spread
    plan = make_plan(project, st, provider)
    roads = next(i for i in plan.items if i.target == "layers/roads.shp")
    out = tmp_path / "pkg"
    result = write_package(plan, out, layer_sources(plan, out), left_out={roads.key},
                           as_zip=True)
    assert not (out / "layers" / "roads.shp").exists()
    assert "./layers/roads.shp" in _xml(out)                # where its file can be put
    assert any("Roads" in note and "left out" in note for note in result.notes)
    assert any("Scratch" in note for note in result.notes)
    assert result.zip_path == tmp_path / "pkg.zip"
    with zipfile.ZipFile(result.zip_path) as z:
        assert "pkg/site.qgz" in z.namelist() and "pkg/layers/geology.gpkg" in z.namelist()


def test_a_cancelled_or_failed_package_leaves_nothing(spread, tmp_path):
    from groundwork_geophysics.ui.package_project import (Cancelled, layer_sources, make_plan,
                                                          write_package)
    project, st, provider, _folders = spread
    plan = make_plan(project, st, provider)
    out = tmp_path / "pkg"
    asked = []
    with pytest.raises(Cancelled):
        write_package(plan, out, layer_sources(plan, out),
                      cancelled=lambda: asked.append(1) or len(asked) > 2)
    assert not out.exists()
    full = tmp_path / "full"
    full.mkdir()
    (full / "mine.txt").write_text("keep")
    with pytest.raises(ValueError, match="not empty"):
        write_package(plan, full, layer_sources(plan, full))
    assert (full / "mine.txt").read_text() == "keep"


def test_absolute_paths_in_the_groundwork_file_are_cut_to_names(tmp_path):
    import sqlite3

    from groundwork_geophysics.ui.package_project import _key, scrub_store
    db = tmp_path / "x.gpkg"
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE things (id INTEGER PRIMARY KEY, a TEXT, b TEXT, n REAL)")
    con.execute("INSERT INTO things (a, b, n) VALUES (?, ?, 1.5)",
                (r"C:\Users\someone\data\m.dat",
                 '{"file": "C:/Users/someone/gps/points.csv", "k": [1, "/home/x/y.txt"], '
                 '"note": "a / b"}'))
    con.execute("INSERT INTO things (a, b) VALUES ('plain text', 'relative/path.dat')")
    con.commit()
    con.close()
    assert scrub_store(db, {_key(r"C:\Users\someone\data\m.dat"): "data/P1/m.dat"}) == 2
    con = sqlite3.connect(str(db))
    rows = con.execute("SELECT a, b FROM things ORDER BY id").fetchall()
    con.close()
    assert rows[0][0] == "data/P1/m.dat"
    assert rows[0][1] == '{"file": "points.csv", "k": [1, "y.txt"], "note": "a / b"}'
    assert rows[1] == ("plain text", "relative/path.dat")


# -- the dialog, the task and the menu entry ---------------------------------------------------
def test_the_dialog_lists_the_plan_and_follows_the_ticks(spread, tmp_path):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QDialogButtonBox

    from groundwork_geophysics.ui.package_dialog import (INSIDE, NOT_EMPTY, NOT_PACKED,
                                                         PackageDialog, default_folder)
    from groundwork_geophysics.ui.package_project import make_plan
    project, st, provider, (work, _inv, _gis) = spread
    plan = make_plan(project, st, provider)
    dialog = PackageDialog(plan)
    assert dialog.target() == default_folder(plan) == work.parent / "site_package"
    tops = [dialog.tree.topLevelItem(i).text(0) for i in range(dialog.tree.topLevelItemCount())]
    assert tops == ["Project", "Model and data files", "Layers", NOT_PACKED]
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert ok.isEnabled() and ok.text() == "Package" and dialog.left_out() == frozenset()
    all_in = dialog.total.text()
    roads = next(i for i in plan.items if i.target == "layers/roads.shp")
    dialog._rows[roads.key].setCheckState(0, Qt.CheckState.Unchecked)
    assert dialog.left_out() == {roads.key} and dialog.total.text() != all_in
    dialog.folder.setFilePath(str(work))                    # holds what is packed
    assert not ok.isEnabled() and dialog.message.text() == INSIDE
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.txt").write_text("x")
    dialog.folder.setFilePath(str(other))
    assert not ok.isEnabled() and dialog.message.text() == NOT_EMPTY
    dialog.folder.setFilePath(str(tmp_path / "new"))
    assert ok.isEnabled() and dialog.message.text() == ""
    dialog.zip_check.setChecked(True)
    assert dialog.as_zip()


def test_sizes_read_well():
    from groundwork_geophysics.ui.package_dialog import fmt_size
    assert fmt_size(300) == "1 kB" and fmt_size(812_000) == "812 kB"
    assert fmt_size(3_400_000).endswith(" MB") and fmt_size(1_200_000_000).endswith(" GB")


def test_the_task_writes_the_package_and_tells_the_result(qgis_app, spread, tmp_path):
    import time

    from groundwork_geophysics.ui.package_dialog import start_package
    from groundwork_geophysics.ui.package_project import make_plan
    project, st, provider, _folders = spread
    plan = make_plan(project, st, provider)
    told = []
    task = start_package(plan, tmp_path / "pkg", frozenset(), False)
    task.done.connect(lambda result, message: told.append((result, message)))
    end = time.monotonic() + 60
    while not told and time.monotonic() < end:
        qgis_app.processEvents()
        time.sleep(0.02)
    [(result, message)] = told
    assert result is not None and (tmp_path / "pkg" / "site.qgz").is_file()
    assert message.startswith("The package is written:") and "Scratch" in message


def test_the_menu_entry_packages_the_open_project(qgis_app, fake_iface, spread, tmp_path,
                                                  monkeypatch):
    from qgis.core import QgsProject
    from qgis.PyQt.QtWidgets import QDialog, QMessageBox

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui import package_dialog
    _project, _st, _provider, (work, _inv, _gis) = spread
    prj = QgsProject.instance()
    prj.clear()
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    try:
        assert not plugin.package_action.isEnabled()
        assert "project first" in plugin.package_action.toolTip()
        assert prj.read(str(work / "site.qgz"))
        assert plugin.package_action.isEnabled()
        shown, started = [], []
        monkeypatch.setattr(package_dialog.PackageDialog, "exec",
                            lambda self: QDialog.DialogCode.Accepted)
        monkeypatch.setattr(package_dialog.PackageDialog, "target",
                            lambda self: tmp_path / "from_menu")

        class Done:
            def connect(self, slot):
                started.append(slot)

        class Task:
            done = Done()

        monkeypatch.setattr(package_dialog, "start_package",
                            lambda plan, folder, left_out, as_zip: started.append(folder) or Task())
        monkeypatch.setattr(QMessageBox, "information", staticmethod(
            lambda parent, title, text: shown.append(text)))
        plugin.package_action.trigger()
        assert started[0] == tmp_path / "from_menu" and started[1] == plugin._packaged
        plugin._packaged(object(), "The package is written:\nsomewhere")
        assert shown == ["The package is written:\nsomewhere"]
    finally:
        plugin.unload()
        prj.clear()


def test_a_virtual_raster_travels_with_the_rasters_it_points_to(spread, tmp_path):
    from osgeo import gdal
    from qgis.core import QgsRasterLayer

    from groundwork_geophysics.ui.package_project import layer_sources, make_plan, write_package
    project, st, provider, (_work, _inv, gis) = spread
    tiles = gis / "tiles"
    tiles.mkdir()
    for i in range(2):
        ds = gdal.GetDriverByName("GTiff").Create(str(tiles / f"t{i}.tif"), 4, 4, 1,
                                                  gdal.GDT_Float32)
        ds.SetGeoTransform((i * 4.0, 1, 0, 4.0, 0, -1))
        ds.GetRasterBand(1).Fill(10.0 + i)
        ds = None
    inner = gis / "dem.vrt"
    gdal.BuildVRT(str(inner), [str(tiles / "t0.tif"), str(tiles / "t1.tif")]).FlushCache()
    outer = tmp_path / "work" / "terrain.vrt"               # a .vrt over a .vrt, by full path
    gdal.BuildVRT(str(outer), [str(inner)]).FlushCache()
    assert str(gis.as_posix()) in outer.read_text().replace("\\", "/")
    layer = QgsRasterLayer(str(outer), "Terrain", "gdal")
    assert layer.isValid()
    project.addMapLayer(layer)
    assert project.write()
    plan = make_plan(project, st, provider)
    item = next(i for i in plan.items if i.target == "layers/terrain.vrt")
    targets = sorted(t for _p, t in item.parts)
    assert targets == ["layers/terrain_files/dem.vrt", "layers/terrain_files/dem_files/t0.tif",
                       "layers/terrain_files/dem_files/t1.tif"]
    assert item.size > sum((tiles / f"t{i}.tif").stat().st_size for i in range(2))
    out = tmp_path / "pkg"
    write_package(plan, out, layer_sources(plan, out))
    for name in ("layers/terrain.vrt", "layers/terrain_files/dem.vrt"):
        text = (out / name).read_text()
        assert "gis data" not in text and str(tmp_path.as_posix()) not in text
        assert 'relativeToVRT="1"' in text
    moved = tmp_path / "elsewhere"                          # only relative links inside
    shutil.copytree(out, moved)
    shutil.rmtree(out)
    ds = gdal.Open(str(moved / "layers" / "terrain.vrt"))
    values = ds.GetRasterBand(1).ReadAsArray()
    ds = None
    assert values.shape == (4, 8) and values[0, 0] == 10.0 and values[0, 7] == 11.0


def _moved_package(project, st, provider, tmp_path):
    """Package ``project``, move the package away and open its Groundwork file:
    (packed store, the plan, the result)."""
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    from groundwork_geophysics.ui.package_project import (layer_sources, make_plan,
                                                          write_package)
    plan = make_plan(project, st, provider)
    out = tmp_path / "out" / "site_package"
    result = write_package(plan, out, layer_sources(plan, out))
    moved = tmp_path / "elsewhere" / "p"
    moved.parent.mkdir()
    shutil.move(str(out), str(moved))
    return ProjectStore.open(moved / "site_groundwork.gpkg"), plan, result


def _read_packed(packed, dataset_id):
    """The packed dataset read from the package, as the section reads it."""
    from groundwork_geophysics import readers
    from groundwork_geophysics.section.data import SectionDataProvider
    d = next(d for p in packed.profiles() for d in packed.datasets(p.id) if d.id == dataset_id)
    prov = SectionDataProvider(packed)
    job = prov._job(d, packed.profile(d.profile_id))
    return Path(job.path), readers.read(job.path, reader=job.reader, **job.options)


def test_a_misfit_travels_with_the_files_its_reader_finds_beside_it(spread, tmp_path):
    """ResIPy's f001_err.dat is read with electrodes.dat (and R2.out) beside it: both go
    into the package beside it. Two runs with files of the same names on one profile each
    keep their own."""
    from groundwork_geophysics.core.model import Dataset, file_fingerprint
    project, st, provider, (_work, inv, _gis) = spread
    p = st.profiles()[0]
    for run, factor in (("run1", 1.0), ("run2", 2.0)):
        folder = inv / run
        shutil.copytree(FIXTURES / "ert" / "r2_guelpe_t3", folder)
        x = np.loadtxt(folder / "electrodes.dat", ndmin=2)
        x[:, 0] *= factor
        np.savetxt(folder / "electrodes.dat", x, fmt="%.3f")
        mt, sha = file_fingerprint(folder / "f001_err.dat")
        st.save_dataset(Dataset(f"m_{run}", p.id, "", "ert_misfit", str(folder / "f001_err.dat"),
                                mt, sha, "r2_err", {}, {}, name=f"misfit {run}"))
    packed, plan, result = _moved_package(project, st, provider, tmp_path)
    assert not any("electrodes" in note or "R2.out" in note for note in result.notes)
    spans = []
    for run in ("run1", "run2"):
        path, read = _read_packed(packed, f"m_{run}")
        assert {"electrodes.dat", "R2.out"} <= {f.name for f in path.parent.iterdir()}
        assert (path.parent / "electrodes.dat").read_bytes() == \
            (inv / run / "electrodes.dat").read_bytes()
        rd = read.mesh.readings
        spans.append(np.nanmax(np.r_[rd.a, rd.b, rd.m, rd.n]))
    assert spans[1] == pytest.approx(2 * spans[0])        # each its own electrodes


def test_a_radar_line_added_by_its_header_file_takes_its_trace_file_along(spread, tmp_path):
    from gpr_files import write_pulseekko
    from groundwork_geophysics.core.model import Dataset, file_fingerprint
    project, st, provider, (_work, inv, _gis) = spread
    write_pulseekko(inv / "LINE07.DT1", np.ones((6, 8), np.float32), 8.0, bytes_per_point=4)
    hd = inv / "LINE07.HD"
    mt, sha = file_fingerprint(hd)
    p = st.profiles()[0]
    st.save_dataset(Dataset("g7", p.id, "", "gpr_section", str(hd), mt, sha, "pulseekko",
                            {"position": "spacing", "spacing": 0.1}, {}, name="LINE07"))
    packed, _plan, _result = _moved_package(project, st, provider, tmp_path)
    path, read = _read_packed(packed, "g7")
    assert path.name == "LINE07.HD" and (path.parent / "LINE07.DT1").is_file()
    assert read.traces.n_traces == 6


def test_a_file_the_options_name_that_is_not_found_is_said(spread, tmp_path):
    from groundwork_geophysics.core.model import Dataset, file_fingerprint
    from groundwork_geophysics.ui.package_project import make_plan
    project, st, provider, (_work, inv, _gis) = spread
    p = st.profiles()[0]
    src = inv / "f001_res.dat"
    mt, sha = file_fingerprint(src)
    st.save_dataset(Dataset("d2", p.id, "", "ert_misfit", str(src), mt, sha, "bert_data",
                            {"response": "gone_response.dat"}, {}, name="P1 data"))
    plan = make_plan(project, st, provider)
    assert ("Line 1/a: P1 data: gone_response.dat", "its file is not found") in plan.skipped


def test_a_radargram_placed_by_its_gps_is_packaged_and_read_again_without_the_dialog(
        spread, tmp_path):
    from gpr_files import write_pulseekko
    from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_polyline
    from groundwork_geophysics.section.data import SectionDataProvider, run_job
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    from groundwork_geophysics.ui.package_project import (layer_sources, make_plan,
                                                          write_package)
    project, st, provider, (work, inv, gis) = spread
    n = 20
    lonlat = np.c_[9.0 + 0.00002 * np.arange(n), np.full(n, 50.0)]      # east, 1.4 m apart
    path = write_pulseekko(inv / "Site-ch1-sq1.dt1", np.zeros((n, 16), np.float32), 8.0,
                           bytes_per_point=4, gps=lonlat, hd_data_type="I*2")
    line = profile_from_polyline("GPR", st.crs_authid,
                                 np.array([[500000.0, 5538630.7], [500026.0, 5538630.7]]))
    st.save_profile(line)
    mt, sha = file_fingerprint(path)
    st.save_dataset(Dataset("g1", line.id, "", "gpr_section", str(path), mt, sha, "pulseekko",
                            {"position": "gps", "velocity": 1e8, "time_zero": 0.0,
                             "zero": "ground", "header_file": "Site-ch1-sq1.hd"}, {},
                            name="g1"))
    plan = make_plan(project, st, provider)
    out = tmp_path / "out" / "site_package"
    write_package(plan, out, layer_sources(plan, out))
    data = out / "data" / "GPR"
    assert (data / "Site-ch1-sq1.dt1").is_file() and (data / "Site-ch1-sq1.hd").is_file()
    moved = tmp_path / "elsewhere" / "p"
    moved.parent.mkdir()
    shutil.move(str(out), str(moved))
    packed = ProjectStore.open(moved / "site_groundwork.gpkg")
    (profile,) = [p for p in packed.profiles() if p.name == "GPR"]
    reads = SectionDataProvider(packed).radar_reads(profile.id)[1]
    (read,) = reads
    assert read.error == "" and read.positions is not None
    result = run_job(read.job)
    assert result.traces.amplitudes.dtype == np.float32 and result.traces.n_traces == n
    xy = read.positions(n)                       # the file's own GPS, in the packed store's CRS
    assert xy[0] == pytest.approx([500000.0, 5538630.7], abs=0.02)
    assert np.hypot(*np.diff(xy, axis=0).T) == pytest.approx(1.43, abs=0.02)
