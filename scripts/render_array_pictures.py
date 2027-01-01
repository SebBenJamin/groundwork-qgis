"""Render the pictures of the array radar how-to (docs/user/howto/array-radar.md), of the
time slices in docs/user/howto/gpr.md and of the 0.19.0 release notes from the Pompeii array
radar survey.

    python-qgis.bat scripts/render_array_pictures.py survey <project.qgz> [out_dir]
    python-qgis.bat scripts/render_array_pictures.py slices <project.qgz> [out_dir]
    python-qgis.bat scripts/render_array_pictures.py add <raw folder> <empty folder> [out_dir]

The data are not in the repository. They are the supplementary material of Santoro, V. et
al. (2026): Investigating Pompeii Subsoil Using Geomatics and Geophysics Merged Analyses.
Archaeological Prospection, https://doi.org/10.1002/arp.70066; data: Zenodo,
https://doi.org/10.5281/zenodo.20817026 (record 20817026), CC BY 4.0. An IDS GeoRadar array
of 7 channels, recorded in 133 swaths in the Palestra Grande, with an orthophoto.

``survey``: a Groundwork project built from that record with Add Data and Time Slices… (one
profile per swath, the orthophoto in the layer group "Geomatics", time slices made). Use a
copy: interpretation pieces are drawn into its Groundwork file. Writes

- ``array-section.jpg``: a swath in the section with its row of channels;
- ``array-channels.jpg``: a point drawn on channel 4, seen on channel 4 and on channel 6;
- ``array-map.jpg``: a time slice over the orthophoto, the shown channel's track and the marker;
- ``array-linked.jpg`` (the lead picture of the 0.19.0 notes): the map above the section
  panel as in a QGIS window, swath LA0030 with channel 4 shown, the cursor where the channel
  crosses the long dark line of the time slice 10–16 ns (a hyperbola in the radargram): the
  guide line and readout in the section, the marker on the channel's track on the map. The
  map is turned along the swath and drawn at the section's scale, so the marker stands
  straight above the guide line; the tie distance is 0 (Context Layers), so the many
  neighbouring swaths draw no tie lines;
- ``array-time-slices.png``: the Time Slices… dialog;
- ``array-apply.png``: Apply to Other Profiles › Display….

``slices``: the same project; writes only ``array-time-slices.png``.

``add``: the raw files of the record (folder ``GPR_SLICE_FULL/raw`` of GPR.zip); a new
project is made in ``<empty folder>``. Writes

- ``array-add-data.png``: Add Data with the channel files of two swaths, ready;
- ``array-dataset-info.png``: Dataset info of a processed copy (``.D00``) whose stated time
  zero and first arrival differ.

The dialogs show their paths: keep the project and the raw files in a neutral folder (such as
``C:\\Surveys\\...``). Every dialog is checked for the home folder before it is saved.
"""
import faulthandler
import os
import sys
from pathlib import Path

faulthandler.enable()

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["GDAL_PAM_ENABLED"] = "NO"           # no .aux.xml written beside the rasters

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

PANEL = (1260, 470)
LIST_WIDTH = 330
JPEG_QUALITY = 84
SWATH = "NA0007"
#: from s, to s, top of the view, depth shown (m): the profiles have no heights (local depth)
VIEW = (0.0, 66.0, 0.05, 2.3)
PIECE_CHANNEL, OTHER_CHANNEL = 4, 6
PIECE_TYPE, PIECE_NAME = "Object", "Apex"
PIECE = [(7.8, -0.42)]                          # the apex of a hyperbola on channel 4
POINT_LAYER = "Interpretation points (3D)"
POINT_STYLE = {"name": "circle", "color": "230,85,13", "outline_color": "white",
               "size": "3.2", "outline_width": "0.4"}
CROP_VIEW = (2.0, 30.0, 0.05, 1.6)
MAP_SIZE = (1000, 620)
MAP_WIDTH_M = 20.0
MAP_SLICE = "Time slice 10–16 ns"
MAP_LAYERS = ("Orthophoto RGB", MAP_SLICE, POINT_LAYER)
MARKER_S = 11.0
#: the lead picture: a swath whose channel 4 crosses the long dark line of the time slice
#: with a clear hyperbola there; the map turned so that the swath runs left to right at the
#: section's scale, the marker straight above the guide line
LINK_SWATH, LINK_CHANNEL = "LA0030", 4
#: distance (m) and height (m) of the cursor: 0.76 m below the ground (13.5 ns), inside the
#: slice's window; the heights come from the elevation model chosen in the project
LINK_AT = (39.5, 65.0)
LINK_DEPTH = 2.6                                # metres shown below the highest ground
LINK_WIDTH, LINK_MAP_H, LINK_PANEL_H = 1600, 360, 440
LINK_QUALITY = 88
LINK_TIE_DISTANCE = 0.0                         # Context Layers' tie distance: crossings only
#: the add mode: two swaths' channel files, and processed copies for Dataset info
ADD_GLOB = ("LA0[1-7]0001.DT", "LA0[1-7]0002.DT")
INFO_FILES = ("LA010028.D00", "LA010029.D00")
VELOCITY = "0.112"                              # the paper's velocity from hyperbola fitting
#: the Time Slices dialog: From, To (ns), number of slices, cell value
SLICES = (4.0, 16.0, 3, "weighted")


def setup():
    from qgis.core import QgsApplication
    from qgis.PyQt.QtCore import QCoreApplication, QLocale
    from qgis.PyQt.QtGui import QFont
    QCoreApplication.setOrganizationName("GroundworkPictures")     # no developer settings
    QCoreApplication.setApplicationName("render_array_pictures")
    app = QgsApplication([], True)
    app.initQgis()
    from qgis.core import QgsSettings
    QgsSettings().clear()       # this script's own settings: no velocity from the last run
    from render_demo_section import UI_FONT
    app.setFont(QFont(UI_FONT, 9))
    QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedKingdom))
    # Add answers its questions with Yes, as the user would to add the files offscreen
    from qgis.PyQt.QtWidgets import QMessageBox
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    return app


def private_check(widget) -> None:
    import render_doc_images as rd
    rd.check_no_private_path(widget, [str(Path.home()), os.environ.get("TEMP", "")])


def channel_id(provider, profile_id, number):
    group = provider.channels(profile_id)
    return next(c.dataset_id for c in group.channels if c.number == number)


def show_channel(app, dock, provider, profile_id, number):
    from render_demo_section import wait_idle
    provider.set_shown_channel(profile_id, channel_id(provider, profile_id, number))
    wait_idle(app, dock, timeout_s=300)


def zoom(app, dock, view):
    from render_demo_section import wait_idle, zoom_to
    s0, s1, top, depth = view
    width = dock.splitter.width()
    dock.splitter.setSizes([width - LIST_WIDTH, LIST_WIDTH])
    app.processEvents()
    area = dock.canvas.plotArea()
    ve = round((s1 - s0) / area.width() / (depth / area.height()), 2)
    dock.fit.user_navigated()
    dock.ve_spin.setValue(ve)
    wait_idle(app, dock, timeout_s=300)
    zoom_to(dock, ve, s0, s1, top)
    wait_idle(app, dock, timeout_s=300)
    if dock.errors.text():
        raise RuntimeError(f"layer errors: {dock.errors.text()}")


def draw_piece(project, store, provider, profile_id, channel):
    """A point on ``channel``, as drawn with Point while that channel is shown, styled in
    the point layer as a user would style it."""
    from qgis.core import QgsMarkerSymbol, QgsSingleSymbolRenderer

    from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
    store.ensure_interpretation()
    version = store.current_version()
    feature = InterpFeature(new_id(), version.id, type=PIECE_TYPE, name=PIECE_NAME)
    store.save_feature(feature)
    store.save_piece(InterpPiece(new_id(), version.id, feature.id, profile_id, "point",
                                 list(PIECE), channel_dataset=channel))
    for layer in project.mapLayersByName(POINT_LAYER):
        layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(POINT_STYLE)))
        layer.triggerRepaint()
    provider.notify_changed()


def section_band(dock):
    """The section and the Layers list beside it, without the tool rows and the lines under
    the section."""
    from qgis.PyQt.QtCore import QPoint, QRect
    top = dock.canvas.mapTo(dock, QPoint(0, 0)).y() - 4
    return dock.grab(QRect(0, top, dock.width(), dock.canvas.height() + 8)).toImage()


def linked(app, project, iface, dock, store, provider):
    """The map above the section panel, as in a QGIS window with the panel docked below:
    ``LINK_SWATH`` with channel ``LINK_CHANNEL`` shown, the cursor at ``LINK_AT`` (guide line
    and readout in the section, the marker on the channel's track on the map). The map is
    turned so that the swath runs left to right and drawn at the section's scale, the swath's
    start above the section's distance 0."""
    import math

    from qgis.core import QgsPointXY
    from qgis.PyQt.QtCore import QPoint
    from qgis.PyQt.QtGui import QColor, QImage, QPainter
    from render_demo_section import wait_idle
    from render_readme_images import spin

    provider.near_miss = LINK_TIE_DISTANCE      # as set in Context Layers: crossings only
    pid = next(p.id for p in store.profiles() if p.name == LINK_SWATH)
    dock.resize(LINK_WIDTH, LINK_PANEL_H)
    app.processEvents()
    dock.open_profile(pid)
    wait_idle(app, dock, timeout_s=300)
    show_channel(app, dock, provider, pid, LINK_CHANNEL)
    profile = store.profile(pid)
    length = profile.chainage.length
    top = math.ceil((float(max(dock._topo[1])) + 0.1) * 10) / 10
    zoom(app, dock, (0.0, length, top, LINK_DEPTH))
    s, z = LINK_AT
    dock.show_cursor(s, z)                      # the guide, as the map's mouse moves it
    wait_idle(app, dock, timeout_s=300)

    # the map at the section's scale: the plot area's pixels in map metres
    canvas = iface.mapCanvas()
    area = dock.canvas.plotArea()
    d = dock.canvas.visibleDistanceRange()
    s0, s1 = float(d.lower()), float(d.upper())
    mupp = (s1 - s0) / area.width()
    left = dock.canvas.mapTo(dock, QPoint(int(round(area.left())), 0)).x()
    iface.mainWindow().resize(LINK_WIDTH, LINK_MAP_H)
    app.processEvents()
    if canvas.width() != LINK_WIDTH:
        raise RuntimeError(f"map canvas is {canvas.width()} px wide, not {LINK_WIDTH}")
    xy = profile.chainage.xy
    (x0, y0), (x1, y1) = (float(v) for v in xy[0]), (float(v) for v in xy[-1])
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    angle = math.degrees(math.atan2(uy, ux))
    sc = s0 + (canvas.width() / 2 - left) * mupp    # the distance under the map's middle
    centre = QgsPointXY(x0 + ux * sc, y0 + uy * sc)
    for rotation in (angle, -angle):            # the one that puts the start on the left
        canvas.setRotation(rotation)
        canvas.setCenter(centre)
        canvas.zoomByFactor(mupp / canvas.mapUnitsPerPixel())
        canvas.setCenter(centre)
        to_px = canvas.getCoordinateTransform()
        a, b = to_px.transform(x0, y0), to_px.transform(x1, y1)
        if b.x() > a.x() and abs(b.y() - a.y()) < 2:
            break
    else:
        raise RuntimeError("could not turn the map along the swath")
    for layer in project.mapLayersByName(POINT_LAYER):  # the map: time slice and orthophoto
        node = project.layerTreeRoot().findLayer(layer.id())
        if node is not None:
            node.setItemVisibilityChecked(False)
    dock.cursor_moved.emit(s, z)                # the marker, as the section's mouse moves it
    canvas.refreshAllLayers()
    spin(app, 3.0)
    while canvas.isDrawing():
        spin(app, 0.5)
    wait_idle(app, dock, timeout_s=300)
    print(f"map: rotation {canvas.rotation():.1f}, {mupp * 100:.2f} cm per pixel, start at x "
          f"{a.x():.0f}, section's 0 at x {left + (0 - s0) / mupp:.0f}")

    top_img = canvas.grab().toImage()
    panel = dock.grab().toImage()
    out = QImage(LINK_WIDTH, top_img.height() + 1 + panel.height(), QImage.Format.Format_RGB32)
    out.fill(QColor(160, 160, 160))
    painter = QPainter(out)
    painter.drawImage(0, 0, top_img)
    painter.drawImage(0, top_img.height() + 1, panel)
    painter.end()
    private_check(dock)
    return out


def save_small(image, out: Path) -> None:
    """``image`` as a JPEG of quality ``LINK_QUALITY`` with optimised coding: the same
    picture in fewer bytes."""
    from qgis.PyQt.QtGui import QImageWriter
    writer = QImageWriter(str(out), b"jpg")
    writer.setQuality(LINK_QUALITY)
    writer.setOptimizedWrite(True)
    if not writer.write(image):
        raise RuntimeError(f"could not write {out}: {writer.errorString()}")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")


def slices_dialog(app, store, provider, project, iface, out_dir: Path) -> None:
    """``array-time-slices.png``: the Time Slices… dialog with ``SLICES`` set, the rest as
    it opens (whatever an earlier run kept in the project is set back to the defaults), the
    dewow window measured as the dialog does once it shows."""
    from qgis.PyQt.QtWidgets import QComboBox
    from render_readme_images import save, spin

    import render_doc_images as rd
    from groundwork_geophysics.ui.time_slices_dialog import TimeSlicesDialog
    dialog = TimeSlicesDialog(store, provider, project, iface.mainWindow())
    dialog.show()
    dialog.suggest()
    start, end, count, gridding = SLICES
    dialog.from_spin.setValue(start)
    dialog.to_spin.setValue(end)
    dialog.count_spin.setValue(count)
    dialog.cell_spin.setValue(dialog.cell_spin.clearValue())
    dialog.fill_spin.setValue(dialog.fill_spin.clearValue())
    combo: QComboBox = dialog.gridding_combo
    combo.setCurrentIndex(combo.findData(gridding))
    dialog.radius_spin.setValue(dialog.radius_spin.clearValue())
    dialog.measure_combo.setCurrentIndex(0)
    for check, on in ((dialog.dewow_check, True), (dialog.background_check, True),
                      (dialog.level_check, True), (dialog.running_check, False)):
        check.setChecked(on)
    dialog.dewow_spin.setValue(dialog.dewow_spin.clearValue())
    spin(app, 0.5)
    rd.full_height(dialog, app, dialog.width())
    private_check(dialog)
    save(dialog, out_dir / "array-time-slices.png")
    dialog.reject()


def survey(project_file: Path, out_dir: Path) -> None:
    from qgis.core import QgsProject, QgsRectangle
    from qgis.gui import QgsLayerTreeMapCanvasBridge
    from render_demo_section import FakeIface, wait_idle
    from render_howto_pictures import captioned
    from render_readme_images import save, spin

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.section.apply_others import look_plan
    from groundwork_geophysics.ui.apply_dialog import ApplyDialog
    from groundwork_geophysics.ui.time_slices_dialog import TimeSlicesDialog

    app = QgsApplication_instance()
    project = QgsProject.instance()
    if not project.read(str(project_file)):
        raise RuntimeError("could not read the project")
    iface = FakeIface()
    plugin = WorkbenchPlugin(iface)
    plugin.initGui()
    store, provider = plugin.store, plugin.provider
    try:
        dock = plugin.dock
        plugin.show_section_panel()
        dock.setFloating(True)
        dock.resize(*PANEL)
        app.processEvents()
        pid = next(p.id for p in store.profiles() if p.name == SWATH)
        dock.open_profile(pid)
        wait_idle(app, dock, timeout_s=300)
        show_channel(app, dock, provider, pid, PIECE_CHANNEL)
        zoom(app, dock, VIEW)
        save(dock, out_dir / "array-section.jpg", JPEG_QUALITY)

        draw_piece(project, store, provider, pid, channel_id(provider, pid, PIECE_CHANNEL))
        dock.open_profile(pid)
        wait_idle(app, dock, timeout_s=300)
        zoom(app, dock, CROP_VIEW)
        on = section_band(dock)
        show_channel(app, dock, provider, pid, OTHER_CHANNEL)
        zoom(app, dock, CROP_VIEW)
        off = section_band(dock)
        save(captioned([(f"Channel {PIECE_CHANNEL}: the apex marked on this channel, at full "
                         "strength", on),
                        (f"Channel {OTHER_CHANNEL}: the same point, paler: it was drawn on "
                         f"channel {PIECE_CHANNEL}", off)]),
             out_dir / "array-channels.jpg", JPEG_QUALITY)
        show_channel(app, dock, provider, pid, PIECE_CHANNEL)

        # the map: orthophoto, one time slice, the shown channel's track and the marker
        canvas = iface.mapCanvas()
        bridge = QgsLayerTreeMapCanvasBridge(project.layerTreeRoot(), canvas)  # noqa: F841
        canvas.setDestinationCrs(project.crs())
        root = project.layerTreeRoot()
        for layer in project.mapLayers().values():
            node = root.findLayer(layer.id())
            if node is None:
                continue
            visible = layer.name() in MAP_LAYERS
            node.setItemVisibilityChecked(visible)
            if visible:
                parent = node.parent()
                while parent is not None:
                    parent.setItemVisibilityChecked(True)
                    parent = parent.parent()
        iface.mainWindow().resize(MAP_SIZE[0], MAP_SIZE[1] + 40)
        app.processEvents()
        profile = store.profile(pid)
        x, y = (float(v) for v in profile.chainage.to_xy(MARKER_S + 2.0).reshape(-1)[:2])
        half_w = MAP_WIDTH_M / 2
        half_h = half_w * canvas.height() / canvas.width()
        canvas.setExtent(QgsRectangle(x - half_w, y - half_h, x + half_w, y + half_h))
        dock.cursor_moved.emit(MARKER_S, -0.5)
        canvas.refreshAllLayers()
        spin(app, 3.0)
        while canvas.isDrawing():
            spin(app, 0.5)
        save(canvas, out_dir / "array-map.jpg", JPEG_QUALITY)
        save_small(linked(app, project, iface, dock, store, provider),
                   out_dir / "array-linked.jpg")

        slices_dialog(app, store, provider, project, iface, out_dir)

        plan = look_plan(provider, channel_id(provider, pid, PIECE_CHANNEL))
        apply = ApplyDialog(plan, iface.mainWindow())
        apply.show()
        spin(app, 0.5)
        private_check(apply)
        save(apply, out_dir / "array-apply.png")
        apply.reject()
    finally:
        project.setDirty(False)


def add(raw: Path, folder: Path, out_dir: Path) -> None:
    from qgis.core import QgsCoordinateReferenceSystem, QgsProject
    from render_demo_section import FakeIface
    from render_readme_images import save, spin

    import render_doc_images as rd
    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui.add_data_dialog import AddDataDialog
    from groundwork_geophysics.ui.dataset_info_dialog import DatasetInfoDialog
    from groundwork_geophysics.ui.project_actions import new_store

    app = QgsApplication_instance()
    iface = FakeIface()
    plugin = WorkbenchPlugin(iface)
    plugin.initGui()
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:32633"))
    project.setFileName(str(folder / "palestra.qgz"))
    store = new_store(folder / "palestra_groundwork.gpkg", "EPSG:32633", project)
    plugin.set_store(store)
    def prepared(paths):
        """Add Data with ``paths``, the velocity typed and the traces placed by their
        coordinate files, as a user would set them."""
        from qgis.PyQt.QtWidgets import QTableWidget
        dialog = AddDataDialog(iface, store, None, provider=plugin.provider)
        dialog.show()
        dialog.set_files([str(p) for p in paths])
        box = dialog.radar_box
        box.velocity_edit.setText(VELOCITY)
        box.velocity_edit.editingFinished.emit()
        box.by_table.click()
        dialog._refresh()
        spin(app, 0.5)
        for table in dialog.findChildren(QTableWidget):
            heads = [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())
                     if table.horizontalHeaderItem(i) is not None]
            if any(h.startswith("Beside the line") for h in heads):     # every file in sight
                rows = sum(table.rowHeight(r) for r in range(table.rowCount()))
                table.setFixedHeight(rows + table.horizontalHeader().height() + 6)
        spin(app, 0.3)
        return dialog

    try:
        files = sorted({p for pattern in ADD_GLOB for p in raw.glob(pattern)})
        dialog = prepared(files)
        rd.full_height(dialog, app, 1000)
        private_check(dialog)
        save(dialog, out_dir / "array-add-data.png")
        dialog.reject()

        info = prepared([raw / name for name in INFO_FILES])
        info.accept()
        spin(app, 0.5)
        datasets = [d for p in store.profiles() for d in store.datasets(p.id)]
        print("added:", [(d.name, d.profile_id) for d in datasets])
        target = datasets[0]
        box = DatasetInfoDialog(store, target.id, iface.mainWindow(), plugin.provider, project)
        box.show()
        spin(app, 0.5)
        rd.full_height(box, app, 700)
        private_check(box)
        save(box, out_dir / "array-dataset-info.png")
        box.reject()
    finally:
        project.setDirty(False)


def slices_only(project_file: Path, out_dir: Path) -> None:
    """Only ``array-time-slices.png``, from the ``survey`` project; nothing is drawn into
    it, and the dominant frequencies measured go to a file of this script's own."""
    from qgis.core import QgsProject
    from render_demo_section import FakeIface

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.section import time_slices
    time_slices.FREQUENCIES_FILE = "dewow_frequencies_pictures.json"
    app = QgsApplication_instance()
    project = QgsProject.instance()
    if not project.read(str(project_file)):
        raise RuntimeError("could not read the project")
    iface = FakeIface()
    plugin = WorkbenchPlugin(iface)
    plugin.initGui()
    try:
        slices_dialog(app, plugin.store, plugin.provider, project, iface, out_dir)
    finally:
        project.setDirty(False)


def QgsApplication_instance():
    from qgis.core import QgsApplication
    return QgsApplication.instance()


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[1] not in ("survey", "slices", "add"):
        print(__doc__, file=sys.stderr)
        return 2
    app = setup()                               # kept: the application must outlive the work
    try:
        if sys.argv[1] == "slices":
            out_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else \
                REPO / "docs" / "images" / "howto"
            out_dir.mkdir(parents=True, exist_ok=True)
            slices_only(Path(sys.argv[2]), out_dir)
        elif sys.argv[1] == "survey":
            out_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else \
                REPO / "docs" / "images" / "howto"
            out_dir.mkdir(parents=True, exist_ok=True)
            survey(Path(sys.argv[2]), out_dir)
        else:
            out_dir = Path(sys.argv[4]) if len(sys.argv) > 4 else \
                REPO / "docs" / "images" / "howto"
            out_dir.mkdir(parents=True, exist_ok=True)
            folder = Path(sys.argv[3])
            if any(folder.iterdir()):
                raise RuntimeError(f"{folder} is not empty")
            add(Path(sys.argv[2]), folder, out_dir)
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        del app


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
