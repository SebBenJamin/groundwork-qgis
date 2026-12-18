"""Time Slices…: the dialog's defaults and memory, the slices written as GeoTIFF and shown as
the plugin's own raster layers (a slice made again replaces its file and keeps its layer), the
menu entry, and the sideways offset in Dataset Info."""
import time

import numpy as np
import pytest

from groundwork_geophysics.core.time_slice import SliceGrid
from slice_store import NS, cell, make_store


@pytest.fixture
def world(qgis_app, tmp_path):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.project_actions import use_store
    store, a, b = make_store(tmp_path)
    project = QgsProject.instance()
    project.clear()
    use_store(store, project)
    yield store, SectionDataProvider(store), project, a, b
    project.removeAllMapLayers()
    project.clear()


def _grid(value: float, rows: int = 4, cols: int = 6) -> SliceGrid:
    values = np.full((rows, cols), value, np.float32)
    values[0, 0] = np.nan
    values[1, :] = np.linspace(value, 2 * value, cols)
    return SliceGrid(values, 100.0, 220.0, 0.5)


def _wait(app, done, seconds: float = 30.0) -> None:
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert done(), "the task did not finish"


# -- the file and its layer ------------------------------------------------------------------------
def test_a_slice_is_written_as_float_geotiff_in_the_stores_crs(world, tmp_path):
    from osgeo import gdal

    from groundwork_geophysics.ui import time_slice_layers as tl
    store, _prov, _project, _a, _b = world
    path = tmp_path / "out" / "one.tif"
    tl.write_geotiff(path, _grid(3.0), tl.crs_wkt(store.crs_authid))
    ds = gdal.Open(str(path))
    band = ds.GetRasterBand(1)
    assert (ds.RasterXSize, ds.RasterYSize, band.DataType) == (6, 4, gdal.GDT_Float32)
    assert ds.GetGeoTransform() == (100.0, 0.5, 0.0, 220.0, 0.0, -0.5)
    assert np.isnan(band.GetNoDataValue())
    values = band.ReadAsArray()
    assert np.isnan(values[0, 0]) and values[2, 3] == 3.0
    assert "25832" in ds.GetProjection()
    ds = None


def test_the_files_lie_beside_the_store_and_say_their_window(world):
    from groundwork_geophysics.ui import time_slice_layers as tl
    store = world[0]
    assert tl.slice_folder(store).name == "p_slices"
    assert tl.slice_folder(store).parent == store.path.parent
    assert tl.slice_path(store, 20, 32).name == "slice_20-32ns.tif"
    assert tl.slice_path(store, 7.5, 12).name == "slice_7.5-12ns.tif"
    assert tl.window_text(20, 32) == "20–32 ns"


def test_a_new_slice_is_the_plugins_own_grey_layer_in_its_group(world):
    from qgis.core import QgsSingleBandGrayRenderer

    from groundwork_geophysics.section.crossing_lines import own_layer_ids
    from groundwork_geophysics.ui import time_slice_layers as tl
    store, _prov, project, _a, _b = world
    grid = _grid(3.0)
    new = tl.slice_folder(store) / "slice_20-32ns.tif.new"
    tl.write_geotiff(new, grid, tl.crs_wkt(store.crs_authid))
    layer, was_there = tl.show_slice(store, project, new, 20, 32, tl.limits(grid))
    assert not was_there and layer.isValid() and layer.name() == "Time slice 20–32 ns"
    assert not new.exists() and tl.slice_path(store, 20, 32).is_file()
    assert layer.crs().authid() == "EPSG:25832"
    extent = layer.extent()
    assert (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()) == \
        (100.0, 218.0, 103.0, 220.0)
    node = project.layerTreeRoot().findLayer(layer.id())
    assert node.parent().name() == "Time slices"
    assert node.parent().parent().name() == "Groundwork"
    assert tl.slice_layers(project) == {"20-32": layer}
    assert layer.id() in own_layer_ids(store, project)
    renderer = layer.renderer()
    assert isinstance(renderer, QgsSingleBandGrayRenderer)
    assert renderer.gradient() == QgsSingleBandGrayRenderer.Gradient.WhiteToBlack   # strong: dark
    lo, hi = np.percentile(grid.values[np.isfinite(grid.values)], [2, 98])
    assert renderer.contrastEnhancement().minimumValue() == pytest.approx(lo)
    assert renderer.contrastEnhancement().maximumValue() == pytest.approx(hi)


def test_the_same_window_again_replaces_the_file_and_keeps_the_layer_and_its_style(world):
    from groundwork_geophysics.ui import time_slice_layers as tl
    store, _prov, project, _a, _b = world
    wkt = tl.crs_wkt(store.crs_authid)
    new = tl.slice_folder(store) / "slice_20-32ns.tif.new"
    tl.write_geotiff(new, _grid(3.0), wkt)
    layer, _ = tl.show_slice(store, project, new, 20, 32, (3.0, 6.0))
    layer.dataProvider().block(1, layer.extent(), 6, 4)         # QGIS holds the file open
    layer.renderer().contrastEnhancement().setMaximumValue(99.0)    # the user's style
    bigger = _grid(7.0, rows=8, cols=10)
    tl.write_geotiff(new, bigger, wkt)
    again, was_there = tl.show_slice(store, project, new, 20, 32, tl.limits(bigger))
    assert was_there and again.id() == layer.id() and again.isValid()
    assert (again.width(), again.height()) == (10, 8)
    assert again.dataProvider().block(1, again.extent(), 10, 8).value(3, 3) == 7.0
    assert again.renderer().contrastEnhancement().maximumValue() == 99.0
    assert sorted(p.name for p in tl.slice_folder(store).iterdir()) == ["slice_20-32ns.tif"]
    assert len(tl.slice_layers(project)) == 1
    tl.write_geotiff(new, _grid(1.0), wkt)                       # another window: its own layer
    other, was_there = tl.show_slice(store, project, new, 32, 44, None)
    assert not was_there and set(tl.slice_layers(project)) == {"20-32", "32-44"}


def test_context_layers_never_offers_a_slice_as_terrain(world, fake_iface):
    from groundwork_geophysics.section.crossing_lines import own_layer_ids
    from groundwork_geophysics.ui import time_slice_layers as tl
    from groundwork_geophysics.ui.context_dialog import ContextDialog
    from qgis.core import QgsRasterLayer
    store, _prov, project, _a, _b = world
    wkt = tl.crs_wkt(store.crs_authid)
    new = tl.slice_folder(store) / "slice_20-32ns.tif.new"
    tl.write_geotiff(new, _grid(3.0), wkt)
    layer, _ = tl.show_slice(store, project, new, 20, 32, None)
    tl.write_geotiff(store.path.parent / "terrain.tif", _grid(500.0), wkt)
    terrain = QgsRasterLayer(str(store.path.parent / "terrain.tif"), "terrain", "gdal")
    project.addMapLayer(terrain)
    dialog = ContextDialog(fake_iface, project, exclude=own_layer_ids(store, project))
    offered = [dialog.dem_combo.itemData(i) for i in range(dialog.dem_combo.count())]
    assert terrain.id() in offered and layer.id() not in offered
    dialog.reject()
    dialog.deleteLater()


def test_the_task_makes_the_slices_and_says_what_it_made(world, qgis_app, tmp_path):
    from groundwork_geophysics.section.time_slices import SliceOptions
    from groundwork_geophysics.ui import time_slice_layers as tl
    from slice_store import add_radargram
    store, provider, project, a, b = world
    add_radargram(store, tmp_path, b, "b2", 70, offset=1.0)
    (tmp_path / "b2.dt").unlink()
    options = SliceOptions(cell=1.0, fill=0, dewow=False, background=False, level=False)
    outcomes = []
    tl.start(store, provider, project, [a.id, b.id], [(20, 26), (26, 32), (200, 210)], options,
             outcomes.append)
    _wait(qgis_app, lambda: bool(outcomes))
    out = outcomes[0]
    assert out.added == ["20–26 ns", "26–32 ns"] and out.updated == [] and not out.cancelled
    assert out.message() == ("2 time slices added (20–26 ns, 26–32 ns), in the layer group "
                             "“Time slices”.")
    assert out.empty == ["200–210 ns"]
    assert "No radargram has samples in 200–210 ns" in out.warning()
    assert "1 radargram is not in the time slices: B: b2 (" in out.warning()
    layers = tl.slice_layers(project)
    assert set(layers) == {"20-26", "26-32"}
    assert sorted(p.name for p in tl.slice_folder(store).iterdir()) == \
        ["slice_20-26ns.tif", "slice_26-32ns.tif"]
    from osgeo import gdal
    ds = gdal.Open(layers["20-26"].source())
    gt = ds.GetGeoTransform()
    grid = SliceGrid(ds.GetRasterBand(1).ReadAsArray(), gt[0], gt[3], gt[1])
    ds = None
    assert cell(grid, 4.5, 0.5) == 100.0 and cell(grid, 4.5, 2.5) == 300.0
    assert cell(grid, 20.5, 5.5) == 50.0
    outcomes.clear()
    tl.start(store, provider, project, [a.id], [(20, 26)], options, outcomes.append)
    _wait(qgis_app, lambda: bool(outcomes))
    assert outcomes[0].message() == ("1 time slice updated (20–26 ns), in the layer group "
                                     "“Time slices”.")
    assert set(tl.slice_layers(project)) == {"20-26", "26-32"}


def test_a_cancelled_task_leaves_no_file_and_no_layer(world, qgis_app):
    from groundwork_geophysics.section.time_slices import SliceOptions, prepare
    from groundwork_geophysics.ui import time_slice_layers as tl
    store, provider, project, a, b = world
    task = tl.TimeSlicesTask(prepare(store, provider, [a.id, b.id]), [(20, 26)],
                             SliceOptions(cell=1.0), tl.slice_folder(store),
                             tl.crs_wkt(store.crs_authid))
    task.cancel()
    assert task.run() is False and task.written == []
    assert not tl.slice_folder(store).exists() and tl.slice_layers(project) == {}


# -- the dialog ------------------------------------------------------------------------------------
def test_the_dialog_starts_with_everything_ticked_and_sensible_numbers(world):
    from groundwork_geophysics.core.numbers import fmt_trim
    from groundwork_geophysics.ui.time_slices_dialog import TimeSlicesDialog
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    assert dialog.windowTitle() == "Time Slices"
    assert dialog.profile_list.count() == 2 and dialog.profile_ids() == [a.id, b.id]
    assert dialog.profile_list.item(0).text() == "A (2 radargrams)"
    assert dialog.count_label.text() == "2 profiles, 3 radargrams"
    # a record of 90 ns: a tenth of it, from a tenth after time zero
    assert (dialog.from_spin.value(), dialog.to_spin.value()) == (9.0, 18.0)
    assert dialog.from_spin.suffix() == " ns" and dialog.count_spin.value() == 1
    assert dialog.windows() == [(9.0, 18.0)]
    assert dialog.window_note.text() == (f"About {fmt_trim(0.45, 1)}–{fmt_trim(0.9, 1)} m at "
                                         f"{fmt_trim(0.1, 3)} m/ns")
    assert dialog.cell_spin.value() == 0.05 and dialog.cell_spin.minimum() == 0.01
    assert dialog.fill_spin.value() == 2 and dialog.fill_spin.suffix() == " cells"
    for check in (dialog.dewow_check, dialog.background_check, dialog.level_check):
        assert check.isChecked()
    assert not dialog.picture_group.isCollapsed()
    assert dialog.not_changed.text() == "The radargrams are not changed."
    assert "flat layer" in dialog.background_check.toolTip()
    options = dialog.options()
    assert (options.cell, options.fill, options.dewow, options.background, options.level) == \
        (0.05, 2, True, True, True)
    assert dialog.ok_button.isEnabled() and dialog.height() <= 580
    dialog.deleteLater()


def test_the_dewow_window_offered_comes_from_the_antenna_or_is_automatic(world, tmp_path,
                                                                       qgis_app):
    from dataclasses import replace

    from groundwork_geophysics.ui.time_slices_dialog import TimeSlicesDialog
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    # worded as in the Display dialog: the filter, then its window
    assert dialog.dewow_check.text() == "Remove drift (dewow)"
    assert dialog.dewow_label.text() == "Window" and dialog.dewow_label.buddy() is dialog.dewow_spin
    # these files state no antenna and their made-up traces have no dominant frequency:
    # a fifteenth of the recorded 90 ns, measured on one file once the dialog shows
    assert dialog.dewow_spin.value() == 0.0             # not measured yet: no file read
    dialog.show()
    _wait(qgis_app, lambda: dialog.dewow_spin.value() == 6.0)
    assert dialog.options().dewow_window == pytest.approx(6 * NS)
    dialog.dewow_spin.setValue(0.0)
    assert dialog.dewow_spin.text() == "Automatic" and dialog.options().dewow_window is None
    dialog.dewow_check.setChecked(False)
    assert not dialog.dewow_spin.isEnabled() and not dialog.options().dewow
    assert not dialog.dewow_label.isEnabled()
    dialog.deleteLater()
    for p in (a, b):
        for d in store.datasets(p.id):
            store.save_dataset(replace(d, provenance={**d.provenance, "frequency_mhz": 200.0}))
    dialog = TimeSlicesDialog(store, provider, project)
    assert dialog.dewow_spin.value() == 5.5             # 1.1 periods of 200 MHz
    dialog.deleteLater()


def test_ok_before_the_window_was_measured_takes_the_window_offered(world):
    from groundwork_geophysics.ui.time_slices_dialog import TimeSlicesDialog
    store, provider, project, _a, _b = world
    dialog = TimeSlicesDialog(store, provider, project)
    assert dialog.options().dewow_window == pytest.approx(6 * NS)
    assert dialog.settings().dewow_ns is None
    dialog.deleteLater()


def test_a_large_slice_carries_overviews_and_its_cells_as_they_are(world, tmp_path):
    from osgeo import gdal

    from groundwork_geophysics.ui import time_slice_layers as tl
    store = world[0]
    values = np.random.default_rng(3).random((300, 1100)).astype(np.float32)
    values[:40, :70] = np.nan
    path = tmp_path / "big.tif"
    tl.write_geotiff(path, SliceGrid(values, 0.0, 15.0, 0.05), tl.crs_wkt(store.crs_authid))
    ds = gdal.Open(str(path))
    band = ds.GetRasterBand(1)
    assert band.GetOverviewCount() == 2                 # 1/2, 1/4: down to 275 cells across
    np.testing.assert_array_equal(band.ReadAsArray(), values)
    ds = None
    assert tl._overview_factors(4, 6) == []


def test_the_overviews_average_the_cells_and_keep_the_gaps_empty(world, tmp_path):
    """Zoomed out, a pixel shows the mean of the cells it covers (calmer than one picked cell);
    an empty cell (NaN, the slice's no-data) is left out of the mean and never becomes a
    value, and an overview cell over empty cells only stays empty."""
    from osgeo import gdal

    from groundwork_geophysics.ui import time_slice_layers as tl
    store = world[0]
    rng = np.random.default_rng(5)
    values = (rng.random((304, 1104)) + 1.0).astype(np.float32)
    values[:41, :71] = np.nan                           # a gap not on the overview's blocks
    values[100:132, 200:264] = np.nan                   # one on whole 8 x 8 blocks
    values[rng.random(values.shape) < 0.3] = np.nan     # scattered empty cells
    path = tmp_path / "gaps.tif"
    tl.write_geotiff(path, SliceGrid(values, 0.0, 15.0, 0.05), tl.crs_wkt(store.crs_authid))
    ds = gdal.Open(str(path))
    band = ds.GetRasterBand(1)
    assert band.GetOverviewCount() == 2
    for k in range(2):
        f = 2 ** (k + 1)
        got = band.GetOverview(k).ReadAsArray()
        blocks = values.reshape(304 // f, f, 1104 // f, f).transpose(0, 2, 1, 3)
        blocks = blocks.reshape(304 // f, 1104 // f, f * f)
        empty = ~np.isfinite(blocks).any(axis=2)
        assert empty.any() and (~empty).any()
        np.testing.assert_array_equal(np.isnan(got), empty)
        lo, hi = np.nanmin(blocks[~empty], axis=1), np.nanmax(blocks[~empty], axis=1)
        assert ((got[~empty] >= lo - 1e-6) & (got[~empty] <= hi + 1e-6)).all()
        if k == 0:                                      # 2 x 2: the mean of the cells' values
            np.testing.assert_allclose(got[~empty], np.nanmean(blocks[~empty], axis=1),
                                       rtol=1e-6)
    ds = None


def test_several_slices_share_the_window_and_the_note_says_which(world):
    """From and To hold all the slices: the number cuts that time into equal parts."""
    from groundwork_geophysics.ui.time_slices_dialog import TOO_THIN, TimeSlicesDialog
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    dialog.from_spin.setValue(10.0)
    dialog.to_spin.setValue(28.0)
    dialog.count_spin.setValue(3)
    assert dialog.windows() == [(10.0, 16.0), (16.0, 22.0), (22.0, 28.0)]
    assert dialog.window_note.text().startswith("3 slices of 6 ns, from 10–16 ns to 22–28 ns; "
                                                "about ")
    dialog.to_spin.setValue(20.0)                       # not a whole tenth each: no gap, no lap
    assert dialog.windows() == [(10.0, 13.3), (13.3, 16.7), (16.7, 20.0)]
    dialog.to_spin.setValue(10.2)                       # thinner than a tenth of a ns
    assert dialog.problems() == [TOO_THIN] and not dialog.ok_button.isEnabled()
    assert dialog.window_note.text() == ""
    dialog.deleteLater()


def test_a_choice_kept_by_an_earlier_version_gives_the_slices_it_gave():
    """Then From-To was the first slice and the others followed it."""
    import json

    from groundwork_geophysics.ui.time_slices_dialog import SliceSettings
    old = SliceSettings.from_json(json.dumps({"t_from": 20.0, "t_to": 32.0, "count": 2}))
    assert (old.t_from, old.t_to, old.count) == (20.0, 44.0, 2)
    assert SliceSettings.from_json(old.to_json()) == old            # and is kept as read
    one = SliceSettings.from_json(json.dumps({"t_from": 20.0, "t_to": 32.0, "count": 1}))
    assert (one.t_from, one.t_to) == (20.0, 32.0)


def test_ok_waits_for_a_profile_and_a_window(world):
    from qgis.PyQt.QtCore import Qt

    from groundwork_geophysics.ui.time_slices_dialog import TimeSlicesDialog
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    dialog.to_spin.setValue(dialog.from_spin.value())
    assert not dialog.ok_button.isEnabled()
    assert dialog.problem.text() == "To must be later than From."
    assert dialog.ok_button.toolTip() == dialog.problem.text()
    dialog.to_spin.setValue(dialog.from_spin.value() + 5)
    assert dialog.ok_button.isEnabled() and dialog.problem.text() == ""
    for i in range(2):
        dialog.profile_list.item(i).setCheckState(Qt.CheckState.Unchecked)
    assert not dialog.ok_button.isEnabled() and dialog.problem.text() == "Tick at least one profile."
    assert dialog.count_label.text() == "0 profiles, 0 radargrams"
    dialog.profile_list.item(1).setCheckState(Qt.CheckState.Checked)
    assert dialog.profile_ids() == [b.id] and dialog.count_label.text() == "1 profile, 1 radargram"
    dialog.deleteLater()


def test_select_all_and_deselect_all_tick_every_profile_at_once(world, monkeypatch):
    from qgis.PyQt.QtCore import Qt

    from groundwork_geophysics.ui.time_slices_dialog import NO_PROFILE, TimeSlicesDialog
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    assert (dialog.select_all.text(), dialog.deselect_all.text()) == ("Select All",
                                                                      "Deselect All")
    assert dialog.select_all.toolTip() and dialog.deselect_all.toolTip()
    synced = []
    real = dialog._sync
    monkeypatch.setattr(dialog, "_sync", lambda *args: synced.append(1) or real(*args))
    dialog.deselect_all.click()
    assert dialog.profile_ids() == [] and synced == [1]     # once, not once per profile
    assert dialog.count_label.text() == "0 profiles, 0 radargrams"
    assert not dialog.ok_button.isEnabled() and dialog.ok_button.toolTip() == NO_PROFILE
    assert dialog.problem.text() == NO_PROFILE
    dialog.profile_list.item(1).setCheckState(Qt.CheckState.Checked)
    assert dialog.profile_ids() == [b.id] and dialog.ok_button.isEnabled()
    dialog.select_all.click()
    assert dialog.profile_ids() == [a.id, b.id] and dialog.ok_button.isEnabled()
    assert dialog.count_label.text() == "2 profiles, 3 radargrams"
    assert dialog.settings().unticked == []
    dialog.deleteLater()


def test_a_long_list_of_profiles_scrolls_and_keeps_the_dialog_small(world, monkeypatch):
    import time as clock

    from groundwork_geophysics.section.time_slices import RadarProfile
    from groundwork_geophysics.ui import time_slices_dialog as tsd
    store, provider, project, a, b = world
    one = tsd.radar_profiles(store)[0]
    many = [RadarProfile(**{**one.__dict__, "id": f"p{i}", "name": f"LA{i:04d}"})
            for i in range(133)]
    monkeypatch.setattr(tsd, "radar_profiles", lambda _store: many)
    dialog = tsd.TimeSlicesDialog(store, provider, project)
    dialog.show()
    assert dialog.height() <= 580 and dialog.profile_list.count() == 133
    assert dialog.profile_list.verticalScrollBar().maximum() > 0       # it scrolls
    start = clock.perf_counter()
    dialog.deselect_all.click()
    dialog.select_all.click()
    assert clock.perf_counter() - start < 0.5
    assert len(dialog.profile_ids()) == 133
    dialog.close()
    dialog.deleteLater()


def test_the_dialog_remembers_its_last_choice_in_the_project(world):
    from qgis.PyQt.QtCore import Qt

    from groundwork_geophysics.ui.time_slices_dialog import (SliceSettings, TimeSlicesDialog,
                                                             read_settings)
    store, provider, project, a, b = world
    assert read_settings(project) == SliceSettings()
    dialog = TimeSlicesDialog(store, provider, project)
    dialog.profile_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    dialog.from_spin.setValue(20.0)
    dialog.to_spin.setValue(44.0)
    dialog.count_spin.setValue(2)
    dialog.cell_spin.setValue(0.1)
    dialog.fill_spin.setValue(0)
    dialog.background_check.setChecked(False)
    dialog.reject()                                     # Cancel keeps nothing
    assert read_settings(project) == SliceSettings()
    dialog.accept()
    dialog.deleteLater()
    saved = read_settings(project)
    assert saved == SliceSettings(t_from=20.0, t_to=44.0, count=2, cell=0.1, fill=0,
                                  background=False, unticked=[a.id])
    assert saved.dewow_ns is None                       # the window offered is not a choice
    again = TimeSlicesDialog(store, provider, project)
    assert again.profile_ids() == [b.id]
    assert again.windows() == [(20.0, 32.0), (32.0, 44.0)]
    assert again.cell_spin.value() == 0.1 and again.fill_spin.text() == "Off"
    assert not again.background_check.isChecked() and again.level_check.isChecked()
    again.dewow_spin.setValue(4.5)
    again.accept()
    assert read_settings(project).dewow_ns == 4.5
    again.deleteLater()
    assert SliceSettings.from_json("not json") == SliceSettings()
    assert SliceSettings.from_json('{"cell": 0.001, "count": "x", "fill": -3}') == SliceSettings()


def test_the_weighted_gridding_is_offered_kept_and_handed_on(world):
    """Grid: the cells' way with Fill gaps (as always) or the weighted mean within a radius,
    its radius automatic or typed; kept with the dialog's choice; settings kept by an earlier
    version open with the cells' way."""
    from groundwork_geophysics.ui.time_slices_dialog import (SliceSettings, TimeSlicesDialog,
                                                             read_settings)
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    dialog.show()
    assert dialog.gridding_combo.currentData() == "cells"
    assert dialog.fill_spin.isVisible() and not dialog.radius_spin.isVisible()
    assert dialog.options().gridding == "cells" and dialog.options().radius is None
    dialog.gridding_combo.setCurrentIndex(dialog.gridding_combo.findData("weighted"))
    assert dialog.radius_spin.isVisible() and not dialog.fill_spin.isVisible()
    assert dialog.radius_spin.text() == "Automatic" and dialog.options().radius is None
    dialog.radius_spin.setValue(0.3)
    assert (dialog.options().gridding, dialog.options().radius) == ("weighted", 0.3)
    dialog.accept()
    dialog.deleteLater()
    saved = read_settings(project)
    assert (saved.gridding, saved.radius) == ("weighted", 0.3)
    assert SliceSettings.from_json(saved.to_json()) == saved
    again = TimeSlicesDialog(store, provider, project)
    assert again.gridding_combo.currentData() == "weighted" and again.radius_spin.value() == 0.3
    again.deleteLater()
    old = SliceSettings.from_json('{"t_from": 20.0, "t_to": 32.0, "spans": true}')
    assert (old.gridding, old.radius) == ("cells", None)
    odd = SliceSettings.from_json('{"gridding": "kriging", "radius": -1}')
    assert (odd.gridding, odd.radius) == ("cells", None)


def test_the_value_per_trace_is_offered_kept_and_handed_on(world):
    from qgis.PyQt.QtCore import Qt

    from groundwork_geophysics.ui import time_slice_layers as tl
    from groundwork_geophysics.ui.time_slices_dialog import (SliceSettings, TimeSlicesDialog,
                                                             read_settings)
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    combo = dialog.measure_combo
    assert [combo.itemData(i) for i in range(combo.count())] == ["mean", "envelope", "rms",
                                                                 "max"]
    assert combo.currentData() == "mean" and dialog.options().measure == "mean"
    assert all(combo.itemData(i, Qt.ItemDataRole.ToolTipRole) for i in range(combo.count()))
    combo.setCurrentIndex(combo.findData("envelope"))
    assert dialog.options().measure == "envelope"
    dialog.accept()
    dialog.deleteLater()
    assert read_settings(project).measure == "envelope"
    again = TimeSlicesDialog(store, provider, project)
    assert again.measure_combo.currentData() == "envelope"
    again.deleteLater()
    assert SliceSettings.from_json('{"measure": "median"}').measure == "mean"
    assert SliceSettings.from_json('{"count": 2}').measure == "mean"
    about = tl.made_with(20, 26, again.options(), 2)
    assert "Each trace: the mean of the envelope in the window" in about


def test_the_levelling_along_each_line_is_off_at_first_and_kept_when_ticked(world):
    from groundwork_geophysics.ui import time_slice_layers as tl
    from groundwork_geophysics.ui.time_slices_dialog import (RUNNING_TIP, SliceSettings,
                                                             TimeSlicesDialog, read_settings)
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    assert not dialog.running_check.isChecked() and not dialog.running_spin.isEnabled()
    assert dialog.running_spin.value() == 10.0 and not dialog.options().running
    assert "weakened" in RUNNING_TIP and dialog.running_check.toolTip() == RUNNING_TIP
    dialog.running_check.setChecked(True)
    dialog.running_spin.setValue(6.5)
    assert dialog.running_spin.isEnabled()
    assert (dialog.options().running, dialog.options().running_length) == (True, 6.5)
    dialog.accept()
    dialog.deleteLater()
    saved = read_settings(project)
    assert (saved.running, saved.running_m) == (True, 6.5)
    assert SliceSettings.from_json(saved.to_json()) == saved
    old = SliceSettings.from_json('{"level": false}')
    assert (old.running, old.running_m) == (False, 10.0)
    assert "levelled along each line over 6.5 m" in tl.made_with(1, 2, dialog.options())


def _keep_frequencies(store, hz_by_dataset):
    import json

    from groundwork_geophysics.section import time_slices as sl
    from groundwork_geophysics.section.data import cache_folder
    folder = cache_folder(store)
    folder.mkdir(parents=True, exist_ok=True)
    kept = {f"{i}-0123456789ab|1e-09|0": hz for i, hz in hz_by_dataset.items()}
    (folder / sl.FREQUENCIES_FILE).write_text(
        json.dumps({"format": sl.FREQUENCY_FORMAT, "frequencies": kept}), encoding="utf-8")
    sl._frequencies.clear()


def test_a_slice_thinner_than_a_period_gets_a_hint_only_when_the_frequency_is_known(world):
    """Only a hint under the time window: when the ticked radargrams' dominant frequency was
    measured and agrees, and a slice is thinner than one period; never a block."""
    from groundwork_geophysics.ui.time_slices_dialog import TimeSlicesDialog
    store, provider, project, a, b = world
    ids = [d.id for p in (a, b) for d in store.datasets(p.id)]
    dialog = TimeSlicesDialog(store, provider, project)
    dialog.from_spin.setValue(20.0)
    dialog.to_spin.setValue(22.0)
    assert "period" not in dialog.window_note.text()             # nothing known: nothing said
    _keep_frequencies(store, {i: 200e6 for i in ids})            # 5 ns
    dialog._sync()
    note = dialog.window_note.text()
    assert "The slice is thinner than one period of these radargrams' dominant frequency " \
           "(about 5.0 ns)" in note
    assert dialog.ok_button.isEnabled()                          # only a hint
    dialog.count_spin.setValue(2)
    assert "Each slice is thinner" in dialog.window_note.text()
    dialog.count_spin.setValue(1)
    dialog.to_spin.setValue(26.0)                                # 6 ns: thick enough
    assert "period" not in dialog.window_note.text()
    dialog.to_spin.setValue(22.0)
    assert len(ids) >= 3
    spread = {i: (60e6, 200e6, 600e6)[k % 3] for k, i in enumerate(ids)}
    _keep_frequencies(store, spread)                             # they disagree
    dialog._sync()
    assert "period" not in dialog.window_note.text()
    _keep_frequencies(store, {i: None for i in ids})             # no peak (stepped frequency)
    dialog._sync()
    assert "period" not in dialog.window_note.text()
    dialog.deleteLater()


def test_a_slice_layer_says_how_it_was_made(world, qgis_app):
    from groundwork_geophysics.section.time_slices import SliceOptions
    from groundwork_geophysics.ui import time_slice_layers as tl
    store, provider, project, a, b = world
    outcomes = []
    options = SliceOptions(cell=1.0, dewow=True, dewow_window=4e-9, gridding="weighted",
                           radius=2.5)
    tl.start(store, provider, project, [a.id, b.id], [(20, 26)], options, outcomes.append)
    _wait(qgis_app, lambda: bool(outcomes))
    about = tl.slice_layers(project)["20-26"].metadata().abstract()
    assert about.startswith("Time slice 20–26 ns after each radargram's time zero, from ")
    assert "drift removed (dewow over 4.0 ns)" in about and "background removed" in about
    assert "weighted mean of the traces within 2.50 m" in about
    assert about.endswith("the radargrams are not changed.")
    plain = tl.made_with(20, 26, SliceOptions(), 3)
    assert "a window fitted to each radargram" in plain
    assert "each the mean of its traces, gaps filled up to 2 cells" in plain


def test_the_dialog_follows_the_interface_rules(world):
    from groundwork_geophysics.ui.time_slices_dialog import TimeSlicesDialog
    from tests.ui.test_hig_strings import collect, problems
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    assert problems(collect(dialog), "Time slices") == []
    dialog.deleteLater()


# -- the menu entry --------------------------------------------------------------------------------
@pytest.fixture
def plugin(qgis_app, fake_iface):
    from qgis.core import QgsProject
    from qgis.PyQt.QtCore import QCoreApplication, QEvent

    from groundwork_geophysics import classFactory
    QgsProject.instance().clear()
    plug = classFactory(fake_iface)
    plug.initGui()
    yield plug
    plug.unload()
    QgsProject.instance().removeAllMapLayers()
    QgsProject.instance().clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    qgis_app.processEvents()


def test_time_slices_is_offered_only_with_radargrams_and_says_why_not(plugin, store_with_model,
                                                                      tmp_path):
    from slice_store import add_radargram
    action = plugin.slices_action
    texts = [a.text() for a in plugin.actions]
    assert action.text() == "Time Slices…"
    assert texts.index("Time Slices…") == texts.index("Profile Ties…") + 1
    assert not action.isEnabled() and "Open or create a Groundwork project" in action.toolTip()
    store, profile, _src = store_with_model
    plugin.set_store(store)
    assert not action.isEnabled()
    assert action.toolTip() == ("This project has no radargrams yet: add radar files with "
                                "Add Data… first")
    add_radargram(store, tmp_path, profile, "r1", 100)
    plugin.provider.notify_changed()
    assert action.isEnabled() and "time window" in action.toolTip()
    plugin.set_store(None)
    assert not action.isEnabled()


def test_ok_in_the_dialog_adds_the_slice_and_says_so(plugin, qgis_app, tmp_path, fake_iface):
    from groundwork_geophysics.ui import time_slice_layers as tl
    store, a, b = make_store(tmp_path)
    plugin.set_store(store)
    plugin.time_slices()
    dialog = plugin._slices_dialog
    assert dialog is not None and dialog.isVisible() and not dialog.isModal()
    plugin.time_slices()                                # asked again: the same dialog
    assert plugin._slices_dialog is dialog
    assert tl.slice_layers(plugin_project()) == {}      # nothing is made before OK
    dialog.from_spin.setValue(20.0)
    dialog.to_spin.setValue(30.0)
    dialog.accept()
    assert plugin._slices_dialog is None
    _wait(qgis_app, lambda: not plugin._slice_tasks)
    assert set(tl.slice_layers(plugin_project())) == {"20-30"}
    said = [item.text() for item in fake_iface.messageBar().items()]
    assert said == ["1 time slice added (20–30 ns), in the layer group “Time slices”."]


def plugin_project():
    from qgis.core import QgsProject
    return QgsProject.instance()


# -- Dataset Info ----------------------------------------------------------------------------------
def test_dataset_info_stores_the_offset_without_asking_about_drawings(world, monkeypatch):
    from groundwork_geophysics.ui.dataset_info_dialog import DatasetInfoDialog
    store, provider, _project, a, _b = world
    monkeypatch.setattr(DatasetInfoDialog, "_drawings_here", lambda self: True)
    before = next(d for d in store.datasets(a.id) if d.id == "a1").reader_options
    dialog = DatasetInfoDialog(store, "a1", provider=provider)
    assert dialog.radar_box.offset_spin.value() == 0.0
    dialog.radar_box.offset_spin.setValue(-0.24)
    dialog.accept()                                     # no question: the section stays put
    assert not dialog.moved
    after = next(d for d in store.datasets(a.id) if d.id == "a1").reader_options
    assert after == {**before, "lateral_offset": -0.24}
    dialog = DatasetInfoDialog(store, "a2", provider=provider)
    assert dialog.radar_box.offset_spin.value() == 2.0
    dialog.radar_box.offset_spin.setValue(0.0)
    dialog.accept()
    assert "lateral_offset" not in next(d for d in store.datasets(a.id)
                                        if d.id == "a2").reader_options


def test_the_offset_travels_with_a_packaged_project(world):
    from pathlib import Path

    from groundwork_geophysics.ui.package_project import Item, _Names, _data_parts
    store, _provider, _project, a, _b = world
    d = next(d for d in store.datasets(a.id) if d.id == "a2")
    path = Path(d.source_path)
    item = Item("data", "a2", path, f"data/A/{path.name}")
    _parts, options, _gone = _data_parts(path, item, d.reader_options, _Names(), [])
    assert options["lateral_offset"] == 2.0


def test_tab_starts_in_the_first_field(world, reading_order):
    from groundwork_geophysics.ui.time_slices_dialog import TimeSlicesDialog
    store, provider, project, a, b = world
    dialog = TimeSlicesDialog(store, provider, project)
    reading_order(dialog)
    dialog.close()
