"""Render the pictures of IP data, Package Project… and Export for Other Programs….

    python-qgis.bat scripts/render_ip_pictures.py [out_dir]

Builds a temporary project offscreen from the synthetic IP line in scripts/data/synthetic_ip
(made by scripts/invert_synthetic_ip.py: a modelled line, not field data) and writes to
``out_dir`` (default docs/images/howto):

- ``ip-add-data.png``: Add Data… with the data file and Method ERT + IP;
- ``ip-section.jpg``: the resistivity model and the IP model of the line, one above the other;
- ``ip-misfit.jpg``: the misfit of the IP values as a pseudosection;
- ``package-project.png``: Package Project… for that project;
- ``export-programs.png``: Export for Other Programs….

The dialogs show their paths, so the project is built in ``C:\\Surveys\\ip_line`` and not in the
user's temporary folder; that folder is removed at the end (delete it by hand when a file
in it was still open). When it is there already it is left alone and ``C:\\Fieldwork\\ip_line`` is
used.
"""
import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

import numpy as np  # noqa: E402
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QLocale  # noqa: E402
from qgis.PyQt.QtGui import QFont  # noqa: E402

import render_readme_images as rr  # noqa: E402
from render_demo_section import UI_FONT, FakeIface, wait_idle  # noqa: E402
from render_howto_pictures import captioned  # noqa: E402

CRS = "EPSG:25832"
ORIGIN = (640000.0, 5650000.0, 120.0)        # a made-up place for a made-up line
NAME = "Line 1"
SECTION = (1150, 300)
ROOTS = ("Surveys", "Fieldwork")             # neutral folder names: they show in the pictures
DATA = REPO / "scripts" / "data" / "synthetic_ip"


def _only(app, dock, wanted: str):
    """Show the one layer whose name is ``wanted``; returns the canvas picture."""
    for row in dock.layer_list._rows.values():
        row.check.setChecked(row.check.full_text() == wanted)
    wait_idle(app, dock)
    return dock.canvas.grab().toImage()


def render(tmp: Path, out_dir: Path) -> None:
    from groundwork_geophysics.core.placement import Placement, Positions
    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui.add_data_dialog import AddDataDialog
    from groundwork_geophysics.ui.export_dialog import ExportDialog, default_folder
    from groundwork_geophysics.ui.package_dialog import PackageDialog
    from groundwork_geophysics.ui.package_project import make_plan
    from groundwork_geophysics.ui.project_actions import add_data, add_ip_beside, new_store

    app = QgsApplication.instance()
    data = tmp / "data"
    shutil.copytree(DATA, data)
    iface = FakeIface()
    plugin = WorkbenchPlugin(iface)
    plugin.initGui()
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem(CRS))
    project.setFileName(str(tmp / "ip_line.qgz"))
    store = new_store(tmp / "ip_line_groundwork.gpkg", CRS, project)
    plugin.set_store(store)
    try:
        x = np.linspace(0.0, 94.0, 48)
        xyz = np.column_stack([ORIGIN[0] + x, np.full(48, ORIGIN[1]), np.full(48, ORIGIN[2])])
        placement = Placement(positions=Positions(xyz, np.arange(1, 49)))
        vtk = data / "synthetic_model.vtk"
        profile, model = add_data(store, placement, vtk, "vtk_legacy", {"z_kind": "local"},
                                  NAME, "ert", project, plugin.provider)
        add_ip_beside(store, model, vtk, f"{NAME} IP", plugin.provider)
        project.write()

        iface.mainWindow().resize(*rr.WINDOW)
        dialog = AddDataDialog(iface, store, profile.id, provider=plugin.provider)
        dialog.set_file(str(data / "synthetic.data"))
        dialog.method_combo.setCurrentIndex(dialog.method_combo.findData("ert+ip"))
        dialog.name_edit.setText(f"{NAME} data")
        dialog._refresh()
        dialog.show()
        rr.spin(app, 0.5)
        rr.save(dialog, out_dir / "ip-add-data.png")
        dialog.accept()

        dock = plugin.dock
        plugin.show_section_panel()
        dock.open_profile(profile.id)
        wait_idle(app, dock)
        dock.setFloating(True)
        dock.resize(*rr.SECTION_ALONE)
        app.processEvents()
        dock.canvas.setFixedSize(*SECTION)
        wait_idle(app, dock)
        names = [row.check.full_text() for row in dock.layer_list._rows.values()]
        print("layers:", names)
        rho = _only(app, dock, NAME)
        ip = _only(app, dock, f"{NAME} IP")
        rr.save(captioned([("Resistivity model", rho), ("IP model (chargeability)", ip)]),
                out_dir / "ip-section.jpg", quality=90)
        measured = _only(app, dock, f"{NAME} data IP")
        rr.save(captioned([("IP misfit: calculated − measured, one dot per reading", measured)]),
                out_dir / "ip-misfit.jpg", quality=90)

        package = PackageDialog(make_plan(project, store, plugin.provider), iface.mainWindow())
        package.show()
        rr.spin(app, 0.5)
        rr.save(package, out_dir / "package-project.png")
        package.reject()
        export = ExportDialog(default_folder(project, store), iface.mainWindow())
        export.show()
        export.resize(export.width(), export.sizeHint().height() + 40)   # the wrapped lead
        rr.spin(app, 0.5)
        rr.save(export, out_dir / "export-programs.png")
        export.reject()
    finally:
        project.setDirty(False)


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "images" / "howto"
    out_dir.mkdir(parents=True, exist_ok=True)
    app = QgsApplication([], True)
    app.initQgis()
    app.setFont(QFont(UI_FONT, 9))
    QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedKingdom))
    # a neutral folder: the dialogs show their paths in the pictures
    drive = Path(os.environ.get("SystemDrive", "C:") + "/")
    root = next((drive / name for name in ROOTS if not (drive / name / "ip_line").exists()), None)
    if root is None:
        raise RuntimeError(f"{drive / ROOTS[0] / 'ip_line'} exists already: move it away first")
    made = not root.exists()
    tmp = root / "ip_line"
    tmp.mkdir(parents=True)
    try:
        render(tmp, out_dir)
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        import gc
        gc.collect()                            # lets go of the project file's handles
        shutil.rmtree(tmp, ignore_errors=True)
        if made:
            shutil.rmtree(root, ignore_errors=True)
        left = root if made and root.exists() else tmp if tmp.exists() else None
        if left is not None:                    # a file in it was still open
            print(f"warning: {left} could not be removed: delete it by hand", file=sys.stderr)


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
