"""Time slices as raster layers: computed in a QGIS task (``section.time_slices``), written as
GeoTIFF beside the Groundwork project and added to the QGIS project, styled by QGIS.

The files lie in ``<store stem>_slices`` beside the store and are named after their time
window (``slice_20-32ns.tif``): a slice of the same window made again replaces the file, and
the layer that shows it keeps its place and the user's style. The layers sit in the group
"Time slices" of the plugin's group and are marked as the plugin's own (never offered as the
user's context or terrain). A new layer is drawn in QGIS's grey ramp from the 2nd to the 98th
percentile of its values, strong reflections dark; from then on its style is the user's.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from qgis.core import (Qgis, QgsApplication, QgsContrastEnhancement, QgsCoordinateReferenceSystem,
                       QgsProject, QgsRasterLayer, QgsSingleBandGrayRenderer, QgsTask)
from qgis.PyQt.QtCore import QLocale

from ..core.time_slice import SliceGrid
from ..ids import LEGACY_ID
from ..section.time_slices import SliceLine, SliceOptions, SliceResult, compute
from .project_actions import plugin_group

GROUP_NAME = "Time slices"
TASK_TITLE = "Making time slices"
NS = 1e-9
_FLAG = f"{LEGACY_ID}/time_slice"       # custom property: the slice's window ("20-32")
#: the 1 x 1 raster a layer shows for the moment its file is replaced (Windows lets no one
#: replace a file QGIS holds open)
_HOLD = "/vsimem/groundwork_slice_hold.tif"
IN_USE = "{name} could not be replaced: another program has the file open."


def slice_folder(store) -> Path:
    """Where the time slices are written: ``<store stem>_slices`` beside the store."""
    path = Path(store.path)
    return path.with_name(f"{path.stem}_slices")


def _plain(value: float) -> str:
    """A time in ns for a file name: at most one decimal, none when it is a whole number."""
    text = f"{round(float(value), 1):.1f}"
    return text[:-2] if text.endswith(".0") else text


def window_key(t_from: float, t_to: float) -> str:
    """The window (ns) as a slice's file and layer know it: ``20-32``."""
    return f"{_plain(t_from)}-{_plain(t_to)}"


def window_text(t_from: float, t_to: float) -> str:
    """The window (ns) as the user reads it, numbers in QGIS's locale: ``20–32 ns``."""
    def shown(v: float) -> str:
        v = round(float(v), 1)
        return QLocale().toString(v, "f", 0 if v == round(v) else 1)
    return f"{shown(t_from)}–{shown(t_to)} ns"


def slice_path(store, t_from: float, t_to: float) -> Path:
    return slice_folder(store) / f"slice_{window_key(t_from, t_to)}ns.tif"


def crs_wkt(crs_authid: str) -> str:
    """The store's CRS as GDAL takes it (main thread)."""
    return QgsCoordinateReferenceSystem(crs_authid).toWkt(Qgis.CrsWktVariant.PreferredGdal)


#: a slice's overviews go down to about this many cells along its longer side
OVERVIEW_SMALLEST = 256


def _overview_factors(rows: int, cols: int) -> list[int]:
    """2, 4, 8, … while the overview keeps at least ``OVERVIEW_SMALLEST`` cells along the
    grid's longer side."""
    factors, f = [], 2
    while max(rows, cols) / f >= OVERVIEW_SMALLEST:
        factors.append(f)
        f *= 2
    return factors


def write_geotiff(path: Path, grid: SliceGrid, wkt: str) -> None:
    """Write ``grid`` as a GeoTIFF of one float32 band, NaN where no trace fell (any
    thread). Raises OSError when the file cannot be written."""
    from osgeo import gdal
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    values = np.asarray(grid.values, dtype=np.float32)
    rows, cols = values.shape
    driver = gdal.GetDriverByName("GTiff")
    ds = driver.Create(str(path), cols, rows, 1, gdal.GDT_Float32,
                       ["COMPRESS=DEFLATE", "TILED=YES"])
    if ds is None:
        raise OSError(f"{path.name} could not be written.")
    try:
        ds.SetGeoTransform((grid.x0, grid.cell, 0.0, grid.y_top, 0.0, -grid.cell))
        if wkt:
            ds.SetProjection(wkt)
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(float("nan"))
        band.WriteArray(values)
        # coarser copies inside the file for the map zoomed out (picture only, the cells'
        # values stay as they are): the map does not read every cell to draw the whole
        # slice. Each overview cell is the mean of the cells it covers, as zoomed out a
        # screen pixel stands for all of them (one picked cell would show its noise);
        # GDAL leaves the no-data cells (NaN) out of the mean, and an overview cell over
        # no-data cells only stays no-data
        factors = _overview_factors(rows, cols)
        if factors:
            ds.BuildOverviews("AVERAGE", factors)
        ds.FlushCache()
    finally:
        ds = None                               # closes the file


def limits(grid: SliceGrid) -> tuple[float, float] | None:
    """The 2nd and 98th percentile of the slice's values, None without two different ones."""
    values = grid.values[np.isfinite(grid.values)]
    if not values.size:
        return None
    lo, hi = (float(v) for v in np.percentile(values, [2, 98]))
    return (lo, hi) if hi > lo else None


def slice_layers(project: QgsProject) -> dict[str, QgsRasterLayer]:
    """The time-slice layers in the project by their window (``window_key``)."""
    return {layer.customProperty(_FLAG): layer for layer in project.mapLayers().values()
            if isinstance(layer, QgsRasterLayer) and layer.customProperty(_FLAG)}


#: said where the plugin reports a change that the time slices made before do not show (a
#: moved line, another distance beside the line, a removed radargram, a deleted profile):
#: slices are never made anew or deleted by themselves
SLICES_OLD = "Time slices made before show the old state: run Time Slices… again."


def slices_outdated(store, project: QgsProject, profile_id: str) -> bool:
    """Whether a change to ``profile_id`` or its radargrams leaves time slices showing the
    old state: the profile has radargrams and the project has slice layers."""
    from ..core.dataset_types import is_radar_kind
    try:
        return bool(slice_layers(project)) and any(
            is_radar_kind(d.kind) for d in store.datasets(profile_id))
    except Exception:                           # noqa: BLE001 - a note, never an error
        return False


def _group(project: QgsProject):
    top = plugin_group(project.layerTreeRoot())
    return top.findGroup(GROUP_NAME) or top.addGroup(GROUP_NAME)


def _style(layer: QgsRasterLayer, shown: tuple[float, float] | None) -> None:
    """A new slice's look: QGIS's grey ramp, strong values dark, stretched over ``shown``."""
    provider = layer.dataProvider()
    renderer = QgsSingleBandGrayRenderer(provider, 1)
    renderer.setGradient(QgsSingleBandGrayRenderer.Gradient.WhiteToBlack)
    if shown is not None:
        enhancement = QgsContrastEnhancement(provider.dataType(1))
        enhancement.setContrastEnhancementAlgorithm(
            QgsContrastEnhancement.ContrastEnhancementAlgorithm.StretchToMinimumMaximum)
        enhancement.setMinimumValue(shown[0])
        enhancement.setMaximumValue(shown[1])
        renderer.setContrastEnhancement(enhancement)
    layer.setRenderer(renderer)


def _same_file(source: str, path: Path) -> bool:
    try:
        return os.path.normcase(os.path.abspath(source)) == \
            os.path.normcase(os.path.abspath(str(path)))
    except (TypeError, ValueError):
        return False


def _replace(project: QgsProject, new: Path, path: Path) -> None:
    """Put the file ``new`` in the place of ``path``. The layers that show ``path`` let go of
    it for that moment and show the new picture afterwards, each with its own style. Raises
    OSError when the file cannot be replaced (the layers then show the old one again)."""
    from osgeo import gdal
    users = [layer for layer in project.mapLayers().values()
             if isinstance(layer, QgsRasterLayer) and layer.providerType() == "gdal"
             and _same_file(layer.source(), path)]
    if users:
        hold = gdal.GetDriverByName("GTiff").Create(_HOLD, 1, 1, 1, gdal.GDT_Float32)
        hold.SetGeoTransform((0.0, 1.0, 0.0, 0.0, 0.0, -1.0))
        hold.FlushCache()
        hold = None
        for layer in users:
            layer.setDataSource(_HOLD, layer.name(), "gdal")
    try:
        os.replace(new, path)
        # what QGIS worked out for the old picture (its statistics) is not the new one's
        Path(str(path) + ".aux.xml").unlink(missing_ok=True)
    finally:
        for layer in users:
            layer.setDataSource(str(path), layer.name(), "gdal")
            layer.triggerRepaint()
        if users:
            gdal.Unlink(_HOLD)


def made_with(t_from: float, t_to: float, options: SliceOptions, used: int = 0,
              radius: float | None = None) -> str:
    """How a slice was made, in plain words (the layer's abstract): the window (ns), the
    options, the radargrams ``used`` and the ``radius`` the weighted gridding took."""
    def m(v: float) -> str:
        return f"{QLocale().toString(float(v), 'f', 2)} m"
    def ns(v: float) -> str:
        return f"{QLocale().toString(round(float(v) / NS, 1), 'f', 1)} ns"
    parts = [f"Time slice {window_text(t_from, t_to)} after each radargram's time zero"
             + (f", from {used} radargrams." if used else ".")]
    steps = []
    if options.dewow:
        steps.append("drift removed (dewow over " + (ns(options.dewow_window) if
                     options.dewow_window else "a window fitted to each radargram") + ")")
    if options.background:
        steps.append("background removed")
    if options.level:
        steps.append("radargrams and profiles levelled")
    if options.running:
        steps.append("levelled along each line over "
                     f"{QLocale().toString(float(options.running_length), 'f', 1)} m")
    measure = MEASURE_WORDS.get(options.measure, MEASURE_WORDS["mean"])
    parts.append(f"Each trace: {measure} in the window"
                 + (f"; {', '.join(steps)}." if steps else "."))
    if radius:
        parts.append(f"Grid: {m(options.cell)} cells, each the weighted mean of the traces "
                     f"within {m(radius)}.")
    else:
        fill = (f", gaps filled up to {options.fill} cells" if options.fill else "")
        parts.append(f"Grid: {m(options.cell)} cells, each the mean of its traces{fill}.")
    parts.append("A picture made from the traces; the radargrams are not changed.")
    return " ".join(parts)


#: what is taken of each trace in the window, in the words of a slice's abstract
MEASURE_WORDS = {"mean": "the mean absolute amplitude", "envelope": "the mean of the envelope",
                 "rms": "the root mean square", "max": "the largest absolute amplitude"}


def _describe(layer: QgsRasterLayer, about: str) -> None:
    """``about`` as the layer's abstract (Layer Properties → Metadata); nothing when empty."""
    if not about:
        return
    metadata = layer.metadata()
    metadata.setAbstract(about)
    layer.setMetadata(metadata)


def show_slice(store, project: QgsProject, new: Path, t_from: float, t_to: float,
               shown: tuple[float, float] | None, about: str = ""
               ) -> tuple[QgsRasterLayer, bool]:
    """Put the slice file ``new`` (written under another name) in the place of the window's
    file and show it: the layer of that window when the project has one (it keeps its style),
    else a new layer in the group "Time slices". ``about``: how the slice was made
    (``made_with``), the layer's abstract. Returns (the layer, True when it was there
    already). Raises OSError when the window's file cannot be replaced."""
    path = slice_path(store, t_from, t_to)
    key = window_key(t_from, t_to)
    _replace(project, Path(new), path)
    layer = slice_layers(project).get(key)
    if layer is not None and _same_file(layer.source(), path) and layer.isValid():
        _describe(layer, about)
        return layer, True
    if layer is not None:                       # its file was moved or lost: shown anew
        layer.setDataSource(str(path), layer.name(), "gdal")
        if layer.isValid():
            _describe(layer, about)
            return layer, True
        project.removeMapLayer(layer.id())
    layer = QgsRasterLayer(str(path), f"Time slice {window_text(t_from, t_to)}", "gdal")
    if not layer.isValid():
        raise OSError(f"{path.name} could not be opened as a layer.")
    layer.setCustomProperty(_FLAG, key)
    _style(layer, shown)
    _describe(layer, about)
    project.addMapLayer(layer, False)
    _group(project).insertLayer(0, layer)
    return layer, False


@dataclass
class Written:
    """One slice the task wrote: its window (ns), the file (under its temporary name) and the
    values a new layer is stretched over."""
    t_from: float
    t_to: float
    path: Path
    shown: tuple[float, float] | None
    about: str = ""


@dataclass
class Outcome:
    """What a run made: the layers ``added`` and ``updated`` as window texts, the windows
    without a slice (``empty``), the radargrams ``left_out`` as (name, why), and what could
    not be written or replaced (``errors``)."""
    added: list = field(default_factory=list)
    updated: list = field(default_factory=list)
    empty: list = field(default_factory=list)
    left_out: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    cancelled: bool = False

    def message(self) -> str:
        """What was made, in one line ("" when nothing was)."""
        parts = []
        for windows, word in ((self.added, "added"), (self.updated, "updated")):
            if windows:
                n = len(windows)
                parts.append(f"{n} time {'slice' if n == 1 else 'slices'} {word} "
                             f"({', '.join(windows)})")
        return (", ".join(parts) + f", in the layer group “{GROUP_NAME}”.") if parts else ""

    def warning(self) -> str:
        """What was not made or left out, in one line ("" when nothing was)."""
        parts = list(self.errors)
        if self.empty:
            parts.append(f"No radargram has samples in {', '.join(self.empty)}: no slice was "
                         "made for it.")
        if self.left_out:
            n = len(self.left_out)
            names = "; ".join(f"{name} ({why.rstrip('.')})" for name, why in self.left_out[:5])
            more = f"; and {n - 5} more (see the message log)" if n > 5 else ""
            parts.append(f"{n} {'radargram is' if n == 1 else 'radargrams are'} not in the "
                         f"time slices: {names}{more}.")
        return " ".join(parts)


class TimeSlicesTask(QgsTask):
    """Computes the slices of ``lines`` for ``windows`` ((from, to) in ns) and writes each
    under a temporary name beside its place; the main thread then puts them in place and
    shows them (``finish``)."""

    def __init__(self, lines: list[SliceLine], windows: list, options: SliceOptions,
                 folder: Path, wkt: str):
        super().__init__(TASK_TITLE, QgsTask.Flag.CanCancel)
        self.lines, self.windows, self.options = lines, list(windows), options
        self.folder, self.wkt = Path(folder), wkt
        self.result: SliceResult | None = None
        self.written: list[Written] = []
        self.empty: list[tuple] = []
        self.errors: list[str] = []

    def run(self) -> bool:
        try:
            self.result = compute(self.lines, [(a * NS, b * NS) for a, b in self.windows],
                                  self.options, lambda share: self.setProgress(95.0 * share),
                                  self.isCanceled)
            if self.result.cancelled:
                return False
            for (a, b), grid in zip(self.windows, self.result.grids):
                if self.isCanceled():
                    return False
                if grid is None:
                    self.empty.append((a, b))
                    continue
                path = self.folder / f"slice_{window_key(a, b)}ns.tif.new"
                try:
                    write_geotiff(path, grid, self.wkt)
                    self.written.append(Written(
                        a, b, path, limits(grid),
                        made_with(a, b, self.options, self.result.used, self.result.radius)))
                except (OSError, RuntimeError) as exc:
                    self.errors.append(f"The time slice {window_text(a, b)} could not be "
                                       f"written: {exc}")
            self.setProgress(100.0)
            return True
        except Exception as exc:                # noqa: BLE001 - said in the message bar
            self.errors.append(f"The time slices could not be made: {exc}")
            return False

    def discard(self) -> None:
        """Delete what was written under temporary names (a cancelled or failed run)."""
        for item in self.written:
            try:
                item.path.unlink(missing_ok=True)
            except OSError:
                pass
        self.written = []


def finish(store, project: QgsProject, task: TimeSlicesTask) -> Outcome:
    """Put the task's slices in place and show them (main thread)."""
    out = Outcome(errors=list(task.errors))
    if task.result is not None:
        out.left_out = list(task.result.left_out)
    out.empty = [window_text(a, b) for a, b in task.empty]
    for item in task.written:
        text = window_text(item.t_from, item.t_to)
        try:
            _layer, was_there = show_slice(store, project, item.path, item.t_from, item.t_to,
                                           item.shown, item.about)
        except OSError as exc:
            name = slice_path(store, item.t_from, item.t_to).name
            out.errors.append(IN_USE.format(name=name) if isinstance(exc, PermissionError)
                              else f"The time slice {text} could not be shown: {exc}")
            try:
                item.path.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        (out.updated if was_there else out.added).append(text)
    task.written = []
    return out


def start(store, provider, project: QgsProject, profile_ids, windows, options: SliceOptions,
          done) -> TimeSlicesTask:
    """Make the slices of the radargrams on ``profile_ids`` for ``windows`` ((from, to) in
    ns) in a QGIS task and show them; ``done(outcome)`` is then called on the main thread
    (also after a Cancel, with ``outcome.cancelled``)."""
    from ..section.time_slices import prepare
    lines = prepare(store, provider, profile_ids)
    task = TimeSlicesTask(lines, windows, options, slice_folder(store),
                          crs_wkt(store.crs_authid))

    def completed() -> None:
        done(finish(store, project, task))

    def terminated() -> None:
        task.discard()
        cancelled = task.isCanceled() or (task.result is not None and task.result.cancelled)
        done(Outcome(errors=[] if cancelled else list(task.errors), cancelled=cancelled))
    task.taskCompleted.connect(completed)
    task.taskTerminated.connect(terminated)
    QgsApplication.taskManager().addTask(task)
    return task
