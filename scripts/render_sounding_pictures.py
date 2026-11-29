"""Render the pictures of the soundings how-to (docs/user/howto/soundings.md) from the
Edwards AFRL TEM soundings.

    python-qgis.bat scripts/render_sounding_pictures.py [out_dir] [--keep DIR]

The data are not in the repository and must be downloaded first: the U.S. Geological Survey
data release of the Edwards Air Force Research Laboratory site,
https://doi.org/10.5066/P9ZGZTA4 (public domain), its TEM output. Unpack its
model files to ``.cache/soundings/edwards/`` (git-ignored) so that the folders
``output/TEM_output/Line2``, ``Line4`` and ``Line5`` hold the ``*_SMOOTH_inv.xyz`` files and
their ``.csv`` twins.

The script does what the how-to says, in a new Groundwork project in a temporary folder (the
downloaded files are only read): Context Layers… › Soundings › Import Soundings… with every
``.xyz`` file (one of them is not read: its data row is one value short) and the ``.csv`` twin
of that one, each line's files in their order along the line, positions from the files and a
profile for each line; then Fill Between Soundings on every line. ``--keep DIR`` also saves
that project to DIR (a new folder) to look at later; ``--no-pictures`` writes no picture.

Writes to ``out_dir`` (default docs/images/howto):

- ``soundings-import.png``: Import Soundings with the Edwards files, just before Import;
- ``context-layers-soundings.png``: the Soundings tab with the imported entry, its fields
  numbered (``ENTRY_PARTS``);
- ``soundings-section.jpg``: four TEM columns of one line with their names, coloured by the
  layer table's style (no fill yet);
- ``soundings-fill.jpg``: the whole line with Fill Between Soundings, the depth of
  investigation marked;
- ``soundings-viewer.png``: the borehole viewer on that line in even spacing, with the
  resistivity curves.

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
SHORT_ROW = "L2-40-3_Project59_SMOOTH_inv"      # its .xyz row is one value short: the .csv reads
CRS = "EPSG:32611"
STORE = "edwards_groundwork.gpkg"
PROJECT = "edwards_project.qgz"
SHOWN_LINE = "TEM line 4"
PANEL = (1500, 600)
LIST_WIDTH = 300            # px: the panel's Layers list (empty but for the fill)
FILL_LIST_WIDTH = 430       # the fill's name and colour scale in full
JPEG_QUALITY = 84
#: views of SHOWN_LINE: from s, to s, top of the view (m above sea level), depth shown; the
#: columns closer up, so that their names find room above them
COLUMNS_VIEW = (-60.0, 245.0, 785.0, 230.0)
FILL_VIEW = (-30.0, 740.0, 790.0, 250.0)
TAB_WIDTH = 820
#: the Soundings tab's entry fields in marker order (attribute names of the entry)
ENTRY_PARTS = ("layer_combo", "elevation_combo", "doi_combo", "log_combo", "method_combo",
               "distance_spin", "colour_combo", "draw_combo")
VIEWER = (1250, 640)


def along_the_line(paths: list[Path]) -> list[Path]:
    """``paths`` (one sounding each) in their order along the line, west to east: a profile
    made for the line goes through its soundings in the order of the files."""
    import numpy as np

    from groundwork_geophysics.ui.soundings_import import read_all
    xy = []
    for path in paths:
        (s,) = read_all([path]).soundings
        xy.append((s.x, s.y))
    xy = np.asarray(xy, dtype=float)
    centred = xy - xy.mean(axis=0)
    axis = np.linalg.svd(centred, full_matrices=False)[2][0]
    if axis[0] < 0:
        axis = -axis
    return [paths[i] for i in np.argsort(centred @ axis, kind="stable")]


def files() -> list[Path]:
    """Every model file of the three lines, each line's in its order along the line: the
    .xyz files, and for the one .xyz that cannot be read its .csv twin."""
    out = []
    for line in LINES:
        found = [p if p.stem != SHORT_ROW else p.with_suffix(".csv")
                 for p in sorted((DATA / line).glob("*_SMOOTH_inv.xyz"))]
        out += along_the_line(found)
    return out


def picked() -> list[Path]:
    """The files as they are picked: every .xyz, the unreadable one too, then its .csv twin
    added at its place (Add… in the dialog)."""
    out = []
    for path in files():
        if path.stem == SHORT_ROW:
            out.append(path.with_suffix(".xyz"))
        out.append(path)
    return out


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
    settle(app, 20)
    rd.check_no_private_path(viewer, private)
    save(viewer, out)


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
        layer_id = result.setting.layer_id
        for name in sorted(profiles):
            dock.open_profile(profiles[name])
            wait_idle(app, dock, timeout_s=300)
            dock.add_fill(layer_id)
            wait_idle(app, dock, timeout_s=300)
        dock.open_profile(profiles[SHOWN_LINE])
        wait_idle(app, dock, timeout_s=300)
        if out_dir is not None:
            save_section(app, dock, out_dir / "soundings-fill.jpg", FILL_VIEW, FILL_LIST_WIDTH)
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
