"""Build the Edwards soundings demo (demo_edwards/): TEM soundings and ERT lines of the U.S.
Geological Survey's surveys at Edwards Air Force Research Laboratory, California. Needs
QGIS's Python.

Run: python-qgis.bat scripts/build_demo_edwards.py [--out <folder>]

The data are not fetched by a script: download them once by hand from the data release
https://doi.org/10.5066/P9ZGZTA4 (public domain) and unpack them to ``.cache/soundings/edwards/``
(git-ignored), so that it holds

  output/TEM_output/Line2, Line4, Line5      the TEM models (``*_SMOOTH_inv.xyz``)
  ert/Processeddata, ert/Rawdata,
  ert/Terrainfiles, ert/EdwardsAFRL_ERT_SURVEY   the ERT child item's four downloads
  dem/edwards_dem_1m.tif                     USGS 3DEP 1 m DEM cut to E 431900-440500,
                                             N 3867200-3871200 (EPSG:26911)

The two re-inverted ERT models come from scripts/data/edwards/ (scripts/invert_edwards.py).

Writes under demo_edwards/:
  data/tem/Line<n>/*.xyz               the TEM model files, unchanged (to import yourself too)
  data/ert/*_Preliminary_processed_ERT.dat   the release's preliminary ERT models, unchanged
  data/ert/*_pygimli_model.txt         lines 2 and 5 re-inverted from the raw readings
  data/stations/*_electrodes.csv       the surveyed electrodes (number,name,x,y,z)
  context/dem_3dep_5m.tif              the DEM at 5 m, shown as hillshade
  edwards_groundwork.gpkg              store: 3 TEM profiles with fills, 4 ERT profiles
  edwards_project.qgz                  QGIS project (EPSG:32611), every path relative
  ATTRIBUTION.md                       sources and licences

The store is built as a user would build it: Import Soundings… with a profile for each
line, Add Data… for each ERT model on a profile through its electrodes, Fill Between
Soundings on the TEM profiles.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / ".testlibs"))

import demo_extra  # noqa: E402

DEMO = ROOT / "demo_edwards"
CACHE = ROOT / ".cache" / "soundings" / "edwards"
RESULTS = ROOT / "scripts" / "data" / "edwards"
CRS = "EPSG:32611"
STORE_NAME, PROJECT_NAME = "edwards_groundwork.gpkg", "edwards_project.qgz"
TEM_LINES = ("Line2", "Line4", "Line5")
#: profile name, file stem, model distance (m) of the first surveyed electrode. On line 4 the
#: shapefile starts at the terrain file's second electrode (9.47 m), found by laying the two
#: elevation profiles on each other; on the other lines both start together.
ERT = (("ERT line 2", "L2NS0610", 0.0), ("ERT line 4", "L4NS0601", 9.47),
       ("ERT line 5", "L5NS0604", 0.0), ("ERT line 6A", "6ANS0606", 0.0))
REINVERTED = ("L2NS0610", "L5NS0604")
OPENS_WITH = "ERT line 2"
SEARCH_DISTANCE = 50.0          # m: the TEM sites lie up to about 50 m beside the ERT lines
DEM_NAME = "dem_3dep_5m.tif"
DEM_CELL = 5.0
OSM_URI = "type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png&zmax=19&zmin=0"
TITLE = "Groundwork real-data demo: Edwards AFRL (TEM soundings and ERT)"
DOI = "https://doi.org/10.5066/P9ZGZTA4"
ATTRIBUTION = f"""# Sources and licences

This demo uses only open data. Files marked *derived* were made from the source.

## TEM soundings and ERT (U.S. Geological Survey, public domain)
- Groover, K.D., Ely, C.P., Pappas, K.L., Johnson, C.D., White, E.A., Fenton, N.C., and
  Teague, N.F., 2020, Surface geophysics investigations at Edwards Air Force Research
  Laboratory, Antelope Valley, California, 2018: U.S. Geological Survey data release,
  {DOI}. Public domain.
- **TEM models** (`data/tem/`): the release's 24 inverted soundings of lines 2, 4 and 5
  (`*_SMOOTH_inv.xyz`, exported from SPIA), unchanged. One of them
  (`L2-40-3_Project59_SMOOTH_inv.xyz`) has a data row one value short and is not read.
- **Preliminary ERT models** (`data/ert/*_Preliminary_processed_ERT.dat`): the release's
  models of lines 2, 4, 5 and 6A (EarthImager 2D), unchanged. The release gives them "for
  informational purposes only". The model of line 5 holds no value below 10 ohm-m.
- **Electrodes** (`data/stations/`, *derived*): the surveyed electrode positions of the
  release's shapefile, moved from WGS 84 to UTM zone 11N, in the file's order, none left out.
  Line 4's shapefile starts at the second electrode of its terrain file and lists two points
  twice; the model is placed 9.47 m before the first surveyed electrode accordingly.
- **Re-inverted ERT models** (`data/ert/*_pygimli_model.txt`, *derived*): the release's raw
  readings of lines 2 and 5 inverted with pyGIMLi 1.6.1 (scripts/invert_edwards.py in the
  plugin's repository), only the cells within the reach of the longest spreads. They are
  not U.S. Geological Survey models and were checked by their fit only.
- On line 5 the three 20 m loop soundings in the east (L5-20-1, L5-20-2, L5-20-3) show less
  than 1 ohm-m below about 40 m; neither ERT model of that line does. The demo shows the
  files as they are.

## USGS 3DEP (public domain)
- `context/{DEM_NAME}` (*derived*: resampled to 5 m and cut to the survey area): U.S.
  Geological Survey, 3D Elevation Program 1 m DEM, project CA SoCal Wildfires B2 2018.

## OpenStreetMap (ODbL)
- The background map: © OpenStreetMap contributors, ODbL,
  https://www.openstreetmap.org/copyright
"""


# ---------------------------------------------------------------- data files
def electrodes() -> dict[str, tuple[list[str], np.ndarray]]:
    """{file stem: (names, xyz in the store CRS)} from the release's electrode shapefile
    (WGS 84, NAVD88 elevations), in the file's order, nothing left out."""
    from osgeo import ogr, osr
    ogr.UseExceptions()
    ds = ogr.Open(str(CACHE / "ert" / "EdwardsAFRL_ERT_SURVEY" / "EdwardsAFRL_ERT_SURVEY.shp"))
    layer = ds.GetLayer()
    src, dst = layer.GetSpatialRef(), osr.SpatialReference()
    dst.ImportFromEPSG(int(CRS.split(":")[1]))
    for ref in (src, dst):
        ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    to_utm = osr.CoordinateTransformation(src, dst)
    out: dict = {}
    for f in layer:
        g = f.GetGeometryRef()
        x, y, _ = to_utm.TransformPoint(g.GetX(), g.GetY())
        names, rows = out.setdefault(f["STG_File"].replace(".stg", ""), ([], []))
        names.append(f["Elec_no"])
        rows.append((x, y, float(f["Elevation"])))
    return {k: (names, np.array(rows)) for k, (names, rows) in out.items()}


def tem_files(folder: Path) -> list[Path]:
    return sorted(p for line in TEM_LINES for p in (folder / line).glob("*_SMOOTH_inv.xyz"))


def build_data(out: Path = DEMO) -> None:
    """The data files, the electrode tables and the 5 m DEM (no QGIS classes)."""
    from osgeo import gdal
    gdal.UseExceptions()
    for sub in ("data", "context"):
        shutil.rmtree(out / sub, ignore_errors=True)
    for line in TEM_LINES:
        target = out / "data" / "tem" / line
        target.mkdir(parents=True)
        for f in sorted((CACHE / "output" / "TEM_output" / line).glob("*_SMOOTH_inv.xyz")):
            shutil.copy(f, target / f.name)
    ert = out / "data" / "ert"
    ert.mkdir(parents=True)
    for _name, stem, _first in ERT:
        name = f"{stem}_Preliminary_processed_ERT.dat"
        shutil.copy(CACHE / "ert" / "Processeddata" / name, ert / name)
    for stem in REINVERTED:
        shutil.copy(RESULTS / f"{stem}_pygimli_model.txt", ert / f"{stem}_pygimli_model.txt")
    stations = out / "data" / "stations"
    stations.mkdir(parents=True)
    for stem, (names, xyz) in electrodes().items():
        lines = ["number,name,x,y,z"] + [f"{i},{n},{x:.2f},{y:.2f},{z:.2f}"
                                         for i, (n, (x, y, z)) in enumerate(zip(names, xyz), 1)]
        (stations / f"{stem}_electrodes.csv").write_text("\n".join(lines) + "\n",
                                                         encoding="utf-8", newline="\n")
    (out / "context").mkdir(parents=True)
    gdal.Warp(str(out / "context" / DEM_NAME), str(CACHE / "dem" / "edwards_dem_1m.tif"),
              xRes=DEM_CELL, yRes=DEM_CELL, resampleAlg="average", targetAlignedPixels=True,
              creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=3", "TILED=YES",
                               "DECIMAL_PRECISION=2"])


def read_electrodes(path: Path) -> tuple[list[str], np.ndarray]:
    rows = [line.split(",") for line in path.read_text(encoding="utf-8").splitlines()[1:]]
    return [r[1] for r in rows], np.array([[float(v) for v in r[2:5]] for r in rows])


# ---------------------------------------------------------------- store and project
def import_tem(store, project, out: Path):
    """Import Soundings… with a profile for each line; the entry then looks 50 m to each
    side and takes the colours of the model shown on the section."""
    from groundwork_geophysics.ui.context_dialog import read_settings, write_settings
    from groundwork_geophysics.ui.soundings_import import ImportPlan, run_import
    settings = read_settings(project)
    result = run_import(ImportPlan(files=tem_files(out / "data" / "tem"), method="TEM",
                                   elevation="file", profiles_per_line=True),
                        store, project, settings)
    print(result.message)
    settings.soundings[result.entry] = replace(settings.soundings[result.entry],
                                               distance=SEARCH_DISTANCE, colour="section")
    write_settings(project, settings)
    return settings.soundings[result.entry]


def add_ert(store, project, out: Path) -> list:
    """Each ERT model as Add Data… adds it: a text table with assigned columns on a new
    profile through the electrode positions; lines 2 and 5 get the re-inverted model as a
    second layer."""
    from groundwork_geophysics.core.dataset_info import with_info
    from groundwork_geophysics.core.placement import Placement, Positions
    from groundwork_geophysics.core.roles import ModelColumns
    from groundwork_geophysics.readers.texttable import TableOptions, guess_options
    from groundwork_geophysics.ui.project_actions import add_data, add_model
    columns = ModelColumns(position="distance", distance=0, vertical=1,
                           vertical_kind="elevation", value=2).to_dict()
    reference = f"Groover and others (2020), U.S. Geological Survey, {DOI}"
    made = []
    for name, stem, first in ERT:
        path = out / "data" / "ert" / f"{stem}_Preliminary_processed_ERT.dat"
        names, xyz = read_electrodes(out / "data" / "stations" / f"{stem}_electrodes.csv")
        placement = Placement(positions=Positions(xyz, np.arange(1, len(xyz) + 1), None, names),
                              zero="start", offset=-first)
        table = TableOptions.from_dict(guess_options(path).to_dict()).to_dict()   # plain bools
        profile, dataset = add_data(store, placement, path, "text_columns",
                                    {"table": table, "columns": columns}, name, "ert", project)
        # the model's distances are metres along the surveyed line (they fit the terrain
        # file's distances), not nominal 9 m electrode metres: placed by itself, so the
        # section does not pin it to the electrodes with a guessed spacing
        own = {**dataset.reader_options,
               "placement": {**dataset.reader_options["placement"], "own": True}}
        dataset = replace(dataset, reader_options=own, name=f"{name}: preliminary model (USGS)")
        store.save_dataset(with_info(dataset, {
            "method": "ERT", "software": "EarthImager 2D 2.4.4", "reference": reference,
            "note": "Preliminary model of the data release, read as it is."}))
        sset = store.station_sets(profile.id)[0]
        if stem in REINVERTED:
            run = json.loads((RESULTS / f"{stem}_pygimli.json").read_text())
            second = add_model(store, profile.id, sset.id,
                               out / "data" / "ert" / f"{stem}_pygimli_model.txt",
                               "text_columns", own, f"{name}: re-inverted (pyGIMLi, not USGS)",
                               kind=dataset.kind)
            store.save_dataset(with_info(
                replace(second, provenance=dict(second.provenance,
                                                rms_percent=run["relrms_percent"])), {
                    "method": "ERT", "software": f"pyGIMLi {run['pygimli']}",
                    "reference": f"raw readings: {reference}",
                    "note": f"Own inversion of the release's raw readings ({run['n_kept']} of "
                            f"{run['n_readings']}), only the cells within the reach of the "
                            "longest spreads. Not a U.S. Geological Survey model."}))
        print(f"{name}: {len(xyz)} electrodes, {profile.chainage.length:.1f} m, "
              f"{dataset.provenance.get('n_rows')} cells")
        made.append(profile)
    return made


def add_background(project, out: Path) -> None:
    from qgis.core import QgsHillshadeRenderer, QgsRasterLayer
    dem = QgsRasterLayer(str(out / "context" / DEM_NAME), "Hillshade 3DEP 5 m (USGS)", "gdal")
    osm = QgsRasterLayer(OSM_URI, "OpenStreetMap", "wms")
    for layer in (dem, osm):
        if not layer.isValid():
            raise RuntimeError(f"demo layer {layer.name()} is not valid")
    shade = QgsHillshadeRenderer(dem.dataProvider(), 1, 315.0, 35.0)
    shade.setMultiDirectional(True)
    shade.setZFactor(4.0)                       # flat desert: low relief needs exaggeration
    dem.setRenderer(shade)
    dem.setOpacity(0.7)
    root = project.layerTreeRoot()
    for layer in (dem, osm):
        project.addMapLayer(layer, False)
        root.addLayer(layer)


def build_project(out: Path = DEMO) -> Path:
    from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsProject,
                           QgsRectangle, QgsReferencedRectangle)
    from render_demo_section import FakeIface, wait_idle

    for name in (STORE_NAME, PROJECT_NAME):
        (out / name).unlink(missing_ok=True)
    app = QgsApplication.instance()
    if app is None:
        app = QgsApplication([], True)
        app.initQgis()
    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui.project_actions import new_store

    project = QgsProject.instance()
    project.clear()
    crs = QgsCoordinateReferenceSystem(CRS)
    project.setCrs(crs)
    project.setFileName(str(out / PROJECT_NAME))
    project.setTitle(TITLE)
    demo_extra.set_author(project)
    md = project.metadata()
    md.setAbstract("Real, openly published TEM soundings and ERT models of the U.S. "
                   "Geological Survey at Edwards Air Force Research Laboratory (California, "
                   "USA). Sources and licences: ATTRIBUTION.md next to this project.")
    project.setMetadata(md)
    project.writeEntryBool("Paths", "/Absolute", False)
    plugin = WorkbenchPlugin(FakeIface())
    plugin.initGui()
    store = new_store(out / STORE_NAME, CRS, project)
    plugin.set_store(store)
    setting = import_tem(store, project, out)
    tem = sorted(store.profiles(), key=lambda p: p.name)
    ert = add_ert(store, project, out)
    plugin.set_store(store)
    add_background(project, out)
    plugin.show_section_panel()
    dock = plugin.dock
    for p in tem:                               # Fill Between Soundings on each TEM line
        dock.open_profile(p.id)
        wait_idle(app, dock, timeout_s=300)
        dock.add_fill(setting.layer_id)
        wait_idle(app, dock, timeout_s=300)
        if dock.errors.text():
            raise RuntimeError(f"{p.name}: {dock.errors.text()}")
    for p in ert:                               # every section must draw without an error
        dock.open_profile(p.id)
        wait_idle(app, dock, timeout_s=300)
        if dock.errors.text():
            raise RuntimeError(f"{p.name}: {dock.errors.text()}")
    dock.open_profile(next(p.id for p in ert if p.name == OPENS_WITH))
    wait_idle(app, dock, timeout_s=300)
    xy = np.vstack([p.xy for p in store.profiles()])
    (x0, y0), (x1, y1) = xy.min(axis=0) - 300.0, xy.max(axis=0) + 300.0
    project.viewSettings().setDefaultViewExtent(
        QgsReferencedRectangle(QgsRectangle(x0, y0, x1, y1), crs))
    if not project.write():
        raise RuntimeError(f"cannot write {out / PROJECT_NAME}: {project.error()}")
    demo_extra.strip_save_user(out / PROJECT_NAME)
    project.setDirty(False)
    return out / PROJECT_NAME


def tidy(out: Path) -> None:
    """Remove what QGIS made beside the files while building (made again where needed)."""
    for extra in list(out.rglob("*.aux.xml")) + list(out.glob("*-wal")) + list(out.glob("*-shm")):
        extra.unlink(missing_ok=True)
    for folder in list(out.glob("*_groundwork_cache")) + list(out.glob("*_groundwork_3d")):
        shutil.rmtree(folder, ignore_errors=True)


def main() -> int:
    """``--out <folder>`` builds there instead of demo_edwards/ (e.g. for a release zip)."""
    out = DEMO
    if "--out" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--out") + 1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    build_data(out=out)
    build_project(out=out)
    (out / "ATTRIBUTION.md").write_text(ATTRIBUTION, encoding="utf-8", newline="\n")
    tidy(out)
    print(f"{out} built")
    return 0


if __name__ == "__main__":
    rc = 1
    try:
        rc = main()
    except Exception:
        import traceback
        traceback.print_exc()
    sys.stdout.flush()
    os._exit(rc)                # the plugin's panel keeps QGIS from a clean exit offscreen
