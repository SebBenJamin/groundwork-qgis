"""Render the picture of the Cache window (docs/user/howto/projects-and-profiles.md).

    python-qgis.bat scripts/render_cache_picture.py [out_dir]

Writes ``cache.png`` to ``out_dir`` (default docs/images/howto). The project is made up for the
picture: 84 radargrams in name only, and beside it files of the plugin's own names with nothing
in them but their size, such as a radar survey of that many files leaves. The window counts
them as it counts any project's. It shows its folder, so the project is made in a neutral
folder (``C:\\Surveys\\meadow``) and removed again; the limit set on this computer is neither
shown nor changed.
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

NAME = "meadow"
RADARGRAMS = 84
MB = 1_000_000


def sized(path: Path, size: int) -> Path:
    """An empty file of ``size`` bytes (nothing is written into it)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(int(size))
    return path


def make_project(folder: Path):
    """The made-up project with the files of every kind beside it; returns its store."""
    import numpy as np

    from groundwork_geophysics.core.model import Dataset, profile_from_stations
    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    store = ProjectStore.create(folder / f"{NAME}_groundwork.gpkg", "EPSG:25832")
    profile, stations = profile_from_stations(
        "Line 1", "EPSG:25832", np.array([[640000, 5650000, 100], [640050, 5650000, 101.0]]))
    store.save_profile(profile)
    store.save_station_set(stations)
    folders = cf.folders_of(store)
    for i in range(RADARGRAMS):
        did = f"r{i:02d}"
        store.save_dataset(Dataset(did, profile.id, stations.id, "gpr_section",
                                   str(folder / f"LINE{i:03d}.DZT"), 0.0, "", "gssi_dzt", {}, {},
                                   name=f"LINE{i:03d}", quantity="amplitude", unit=""))
        sized(folders.cache / f"{did}-{i:012x}.npz", (5 + i % 4) * MB)
        sized(folders.cache / f"{did}.{i:016x}.levels.npz", (3 + i % 3) * MB)
    for i in range(3):
        sized(folders.cache / f"strip-{i:012x}.json", 0.02 * MB)
    sized(folders.cache / "track_extents.json", 0.1 * MB)
    for i in range(38):                         # of radargrams that are gone
        sized(folders.cache / f"old{i:02d}-{i:012x}.npz", 5 * MB)
    kept = {}
    for i in range(4):
        cloud = sized(folders.view3d / f"r{i:02d}-{i:010x}.las", 9 * MB)
        kept[cloud.name] = {"look": "cloud", "owner": f"r{i:02d}", "parts": {f"r{i:02d}": "x"},
                            "kept": 1.0}
        sized(folders.view3d / f"r{i:02d}-{i:010x}.contours.npz", 0.3 * MB)
    cf.write_looks(folders.view3d, kept)
    for i in range(6):                          # no name of a kept look: counted as shown
        sized(folders.view3d / f"shown{i}.glb", 2 * MB)
    for i in range(3):
        sized(folders.slices / f"slice_{4 + 4 * i}-{8 + 4 * i}ns.tif", 4 * MB)
    return store


def render(folder: Path, out_dir: Path) -> None:
    import render_doc_images as rd
    from render_readme_images import save, spin

    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.ui.cache_dialog import CacheDialog
    from qgis.core import QgsApplication

    cf._read_limit = lambda: 0                  # as on a computer without a limit
    cf._write_limit = lambda _value: None
    dialog = CacheDialog(make_project(folder))
    try:
        dialog.show()
        dialog.wait()
        spin(QgsApplication.instance(), 0.5)
        rd.check_no_private_path(dialog, [str(Path.home()), str(REPO),
                                          os.environ.get("TEMP", "")])
        save(dialog, out_dir / "cache.png")
    finally:
        dialog.reject()


def main() -> int:
    from qgis.core import QgsApplication
    from qgis.PyQt.QtCore import QLocale
    from qgis.PyQt.QtGui import QFont
    from render_demo_section import UI_FONT
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "images" / "howto"
    out_dir.mkdir(parents=True, exist_ok=True)
    app = QgsApplication([], True)
    app.initQgis()
    app.setFont(QFont(UI_FONT, 9))
    QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedKingdom))
    root = Path(os.environ.get("SystemDrive", "C:") + "/") / "Surveys"
    made = not root.exists()
    folder = root / NAME
    if folder.exists():
        raise RuntimeError(f"{folder} exists already: move it away first")
    folder.mkdir(parents=True)
    try:
        render(folder, out_dir)
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        if made:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
