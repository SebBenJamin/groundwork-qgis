"""Render the pictures of the soundings how-to (docs/user/howto/soundings.md) from the
Edwards AFRL TEM soundings.

    python-qgis.bat scripts/render_sounding_pictures.py [out_dir] [--keep DIR]

The data are not in the repository and must be downloaded first: the U.S. Geological Survey
data release of the Edwards Air Force Research Laboratory site,
https://doi.org/10.5066/P9ZGZTA4 (public domain), its TEM output. Unpack its
model files to ``.cache/soundings/edwards/`` (git-ignored) so that the folders
``output/TEM_output/Line2``, ``Line4`` and ``Line5`` hold the ``*_SMOOTH_inv.xyz`` files.

The script does what the how-to says, in a new Groundwork project in a temporary folder (the
downloaded files are only read): Context Layers… › Soundings › Import Soundings… with every
``.xyz`` file of the three lines picked in one go (one of them is not read: its data row is
one value short), positions from the files and a profile for each line; then a profile drawn
by hand along line 5 in place of the import's, and Fill Between Soundings on the import's
other lines. ``--keep DIR`` also saves that project to DIR (a new folder) to look at later;
``--no-pictures`` writes no picture.

Writes to ``out_dir`` (default docs/images/howto):

- ``soundings-import.png``: Import Soundings with the Edwards files, just before Import;
- ``context-layers-soundings.png``: the Soundings tab with the imported entry, its fields
  numbered (``ENTRY_PARTS``);
- ``soundings-section.jpg``: six TEM columns of one line with their names, coloured by the
  layer table's style (no fill yet);
- ``soundings-ground.jpg``: the profile drawn by hand, its ground line from the soundings'
  elevations ("Soundings" in the Topography box);
- ``soundings-fill.jpg``: the whole line with Fill Between Soundings, the depth of
  investigation marked;
- ``soundings-viewer.png``: the borehole viewer on that line in even spacing, with the
  resistivity curves;
- ``soundings-interpolated.jpg``: the same fill drawn as a smooth field, interpolated from the
  soundings by kriging.

Every dialog is checked for the temporary folder, the home folder and the export user's name
of the files' headers: none of them may reach a picture.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / ".testlibs"))

DATA = REPO / ".cache" / "soundings" / "edwards" / "output" / "TEM_output"
LINES = ("Line2", "Line4", "Line5")
CRS = "EPSG:32611"
STORE = "edwards_groundwork.gpkg"
PROJECT = "edwards_project.qgz"
SHOWN_LINE = "TEM line 4"
PANEL = (1500, 600)
LIST_WIDTH = 300            # px: the panel's Layers list (empty but for the fill)
FILL_LIST_WIDTH = 430       # the fill's name and colour scale in full
JPEG_QUALITY = 84
#: views of SHOWN_LINE: from s, to s, top of the view (m above sea level), depth shown; the
#: columns of the line's far half closer up, so that their names find room above them; the
#: fill with room for the outer names (beyond the outermost soundings, the profile's stations,
#: the fill is veiled as any model beyond the stations)
COLUMNS_VIEW = (290.0, 755.0, 775.0, 230.0)
FILL_VIEW = (-55.0, 765.0, 790.0, 250.0)
#: the import dialog widened to its largest first width, so more of the file names show
IMPORT_WIDTH = 1000
#: a profile drawn by hand along this line (its own profile from the import removed first):
#: no stations, so the soundings' elevations give its ground line
DRAWN_LINE, DRAWN_NAME, DRAWN_FROM = "TEM line 5", "Line 5 drawn", "Line5"
DRAWN_VIEW = (-20.0, 660.0, 770.0, 215.0)
TAB_WIDTH = 820
#: the Soundings tab's entry fields in marker order (attribute names of the entry)
ENTRY_PARTS = ("layer_combo", "elevation_combo", "doi_combo", "log_combo", "method_combo",
               "distance_spin", "column_spin", "curve_check", "colour_combo", "draw_combo")
VIEWER = (1480, 640)


def picked() -> list[Path]:
    """The files as a user picks them: every .xyz of the three lines in one go, in the file
    dialog's (alphabetical) order. The import orders each line's soundings along the line."""
    return sorted(p for line in LINES for p in (DATA / line).glob("*_SMOOTH_inv.xyz"))


def header_words(paths) -> list[str]:
    """The values of the headers' export user lines: never to be shown in a picture."""
    words = set()
    for path in paths:
        if path.suffix.lower() != ".xyz":
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for i, line in enumerate(lines[:-1]):
            if line.strip().upper() == "/EXPORT USER":
                value = lines[i + 1].lstrip("/").strip()
                if value:
                    words.add(value)
    return sorted(words)


def tops(dialog, widgets) -> list[int]:
    """The top of each widget in the dialog's coordinates; a hidden one stops the script."""
    from qgis.PyQt.QtCore import QPoint
    out = []
    for name, widget in widgets:
        if not widget.isVisibleTo(dialog):
            raise RuntimeError(f"the part {name!r} is hidden: it cannot be marked")
        out.append(widget.mapTo(dialog, QPoint(0, 0)).y())
    return out


def settle(app, rounds: int = 8) -> None:
    for _ in range(rounds):
        app.processEvents()


def soundings_tab(dialog):
    tabs = dialog.tabs
    index = next((i for i in range(tabs.count()) if tabs.tabText(i) == "Soundings"), -1)
    if index < 0:
        raise RuntimeError("Context Layers has no Soundings tab")
    tabs.setCurrentIndex(index)
    return dialog.soundings


def import_edwards(app, plugin, out_dir: Path | None, private: list[str]):
    """Context Layers… › Soundings › Import Soundings… as a user does it; the import dialog's
    picture is taken just before Import is pressed. Returns the import's result."""
    import render_doc_images as rd
    from render_readme_images import save
    from qgis.PyQt.QtWidgets import QDialog, QFileDialog

    from groundwork_geophysics.ui import soundings_import_dialog as sid
    chosen = [str(p) for p in picked()]
    taken = {}

    def exec_(dialog):
        dialog.show()
        settle(app)
        if dialog.method_combo.currentData() != "tem":
            raise RuntimeError("the method was not set from the files")
        dialog.lines_check.setChecked(True)
        settle(app)
        if not dialog.ok_button.isEnabled():
            raise RuntimeError(f"Import is not possible: {dialog.ok_button.toolTip()}")
        taken["summary"] = dialog.summary.text()
        taken["notes"] = dialog.notes.toPlainText()
        if out_dir is not None:
            dialog.resize(IMPORT_WIDTH, dialog.height())
            settle(app)
            rd.check_no_private_path(dialog, private)
            if dialog.scroll.verticalScrollBar().maximum() > 0:
                raise RuntimeError("the import dialog scrolls: parts would be cut off")
            save(dialog, out_dir / "soundings-import.png")
        return QDialog.DialogCode.Accepted

    old_exec, old_pick = sid.SoundingsImportDialog.exec, QFileDialog.getOpenFileNames
    sid.SoundingsImportDialog.exec = exec_
    QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: (chosen, ""))
    try:
        plugin.edit_context()
        dialog = plugin._context_dialog
        if dialog is None:
            raise RuntimeError("Context Layers did not open")
        tab = soundings_tab(dialog)
        result = tab.import_soundings()
        if result is None:
            raise RuntimeError("nothing was imported")
    finally:
        sid.SoundingsImportDialog.exec = old_exec
        QFileDialog.getOpenFileNames = old_pick
    print("import dialog:", taken.get("summary"))
    print("notes:", taken.get("notes"))
    print("result:", result.message)
    return dialog, result


def entry_picture(app, dialog, out: Path, private: list[str]) -> None:
    import render_doc_images as rd
    from render_readme_images import save
    tab = soundings_tab(dialog)
    group = tab.groups[0]
    rd.full_height(dialog, app, TAB_WIDTH)
    marks = tops(dialog, [(n, getattr(group, n)) for n in ENTRY_PARTS])
    rd.check_no_private_path(dialog, private)
    save(rd.annotate(dialog.grab().toImage(), marks), out)


def save_section(app, dock, out: Path, view, list_width: int = LIST_WIDTH) -> None:
    from render_demo_section import wait_idle, zoom_to
    from render_readme_images import save
    s0, s1, top, depth = view
    width = dock.splitter.width()
    dock.splitter.setSizes([width - list_width, list_width])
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
    save(dock, out, JPEG_QUALITY)


def viewer_picture(app, plugin, out: Path, private: list[str]) -> None:
    import render_doc_images as rd
    from render_demo_section import wait_idle
    from render_readme_images import save
    plugin.open_borehole_viewer()
    viewer = plugin.borehole_viewer
    viewer.resize(*VIEWER)
    wait_idle(app, plugin.dock)
    settle(app, 20)
    viewer.mode_combo.setCurrentIndex(viewer.mode_combo.findData("even"))
    (curve,) = viewer._curve_checks.values()     # the soundings' resistivity curve
    curve.setChecked(True)
    # name and elevation for this picture; the labels also set the section's, so the
    # elevation is unticked again for the section pictures that follow
    viewer.label_check["elevation"].setChecked(True)
    settle(app, 20)
    rd.check_no_private_path(viewer, private)
    save(viewer, out)
    viewer.label_check["elevation"].setChecked(False)
    settle(app, 20)


def drawn_profile(app, plugin, out: Path | None) -> None:
    """The import's profile of ``DRAWN_LINE`` removed, and a profile drawn by hand from two
    points along that line, a little beyond its outermost soundings: without stations or an
    elevation model, its ground line comes from the soundings' elevations."""
    import uuid

    import numpy as np
    from qgis.core import QgsProject
    from render_demo_section import wait_idle

    from groundwork_geophysics.core.model import Profile
    from groundwork_geophysics.ui import profile_actions
    from groundwork_geophysics.ui.project_actions import refresh_layers
    from groundwork_geophysics.ui.soundings_import import read_all
    store, dock = plugin.store, plugin.dock
    old = next(p for p in store.profiles() if p.name == DRAWN_LINE)
    confirm, profile_actions.confirm_delete = profile_actions.confirm_delete, lambda *a: True
    try:
        plugin.delete_profile(old.id)
    finally:
        profile_actions.confirm_delete = confirm
    got = read_all(sorted((DATA / DRAWN_FROM).glob("*_SMOOTH_inv.xyz"))).soundings
    xy = np.array([(s.x, s.y) for s in got], dtype=float)
    centre = xy.mean(axis=0)
    axis = np.linalg.svd(xy - centre, full_matrices=False)[2][0]
    along = (xy - centre) @ axis
    ends = centre + np.outer([along.min() - 15.0, along.max() + 15.0], axis)
    profile = Profile(uuid.uuid4().hex, DRAWN_NAME, ends, CRS)
    store.save_profile(profile)
    refresh_layers(store, QgsProject.instance())
    plugin.provider.notify_changed()
    dock._fill_combo()
    dock.open_profile(profile.id)
    wait_idle(app, dock, timeout_s=300)
    print("drawn profile:", dock.topo_combo.currentText(), "|", " · ".join(dock._info_parts))
    if out is not None:
        save_section(app, dock, out, DRAWN_VIEW)


def interpolated_picture(app, plugin, layer_id: str, profile_id: str, out: Path) -> None:
    """The fill of the shown line drawn as a smooth field interpolated by kriging from the
    soundings (Display… › Draw as, Interpolation); its look is put back afterwards."""
    from dataclasses import replace

    from render_demo_section import wait_idle

    from groundwork_geophysics.core.interpolators import Interpolation
    provider, dock = plugin.provider, plugin.dock
    fill = provider.fill_of(profile_id, layer_id)
    before = provider.style(fill.id)
    provider.set_style(fill.id, replace(before, mode="smooth",
                                        interpolation=Interpolation("kriging")))
    wait_idle(app, dock, timeout_s=300)
    save_section(app, dock, out, FILL_VIEW, FILL_LIST_WIDTH)
    provider.set_style(fill.id, before)
    wait_idle(app, dock, timeout_s=300)


def render(folder: Path, out_dir: Path | None, keep: Path | None) -> None:
    from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject
    from render_demo_section import FakeIface, wait_idle

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui.project_actions import new_store

    app = QgsApplication.instance()
    project = QgsProject.instance()
    private = [str(folder), str(Path.home()), str(REPO)] + header_words(picked())
    project.setCrs(QgsCoordinateReferenceSystem(CRS))
    plugin = WorkbenchPlugin(FakeIface())
    plugin.initGui()
    store = new_store(folder / STORE, CRS, project)
    plugin.set_store(store)
    try:
        dialog, result = import_edwards(app, plugin, out_dir, private)
        if out_dir is not None:
            entry_picture(app, dialog, out_dir / "context-layers-soundings.png", private)
        dialog.accept()
        settle(app)
        dock = plugin.dock
        plugin.show_section_panel()
        dock.setFloating(True)
        dock.resize(*PANEL)
        app.processEvents()
        profiles = {p.name: p.id for p in plugin.store.profiles()}
        print("profiles:", sorted(profiles))
        dock.open_profile(profiles[SHOWN_LINE])
        wait_idle(app, dock, timeout_s=300)
        if out_dir is not None:
            save_section(app, dock, out_dir / "soundings-section.jpg", COLUMNS_VIEW)
        drawn_profile(app, plugin, None if out_dir is None else out_dir / "soundings-ground.jpg")
        layer_id = result.setting.layer_id
        for name in sorted(set(profiles) - {DRAWN_LINE}):
            dock.open_profile(profiles[name])
            wait_idle(app, dock, timeout_s=300)
            dock.add_fill(layer_id)
            wait_idle(app, dock, timeout_s=300)
        dock.open_profile(profiles[SHOWN_LINE])
        wait_idle(app, dock, timeout_s=300)
        if out_dir is not None:
            save_section(app, dock, out_dir / "soundings-fill.jpg", FILL_VIEW, FILL_LIST_WIDTH)
            interpolated_picture(app, plugin, layer_id, profiles[SHOWN_LINE],
                                 out_dir / "soundings-interpolated.jpg")
            viewer_picture(app, plugin, out_dir / "soundings-viewer.png", private)
        if keep is not None:
            project.write(str(folder / PROJECT))
            shutil.copytree(folder, keep)
            print(f"kept the project in {keep}")
    finally:
        project.setDirty(False)


def main() -> int:
    from qgis.core import QgsApplication
    from qgis.PyQt.QtCore import QLocale
    from qgis.PyQt.QtGui import QFont
    from render_demo_section import UI_FONT

    args = sys.argv[1:]
    keep = None
    if "--keep" in args:
        i = args.index("--keep")
        keep = Path(args[i + 1]).resolve()
        del args[i:i + 2]
        if keep.exists():
            print(f"error: {keep} exists already", file=sys.stderr)
            return 1
    out_dir = None if args == ["--no-pictures"] else (
        Path(args[0]) if args else REPO / "docs" / "images" / "howto").resolve()
    missing = [line for line in LINES if not (DATA / line).is_dir()]
    if missing:
        print(f"error: the Edwards files are missing in {DATA.relative_to(REPO)} (see the "
              "docstring: the data must be downloaded first)", file=sys.stderr)
        return 1
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    app = QgsApplication([], True)
    app.initQgis()
    app.setFont(QFont(UI_FONT, 9))
    QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedKingdom))
    tmp = Path(tempfile.mkdtemp(prefix="wb_soundings_"))
    try:
        folder = tmp / "project"
        folder.mkdir()
        render(folder, out_dir, keep)
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
