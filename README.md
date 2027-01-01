# Groundwork

*Geophysical profiles in QGIS.* Formerly “Geophysics Workbench”.

**See your geophysical profiles where they are: on the map, next to the boreholes and the
geology.** Groundwork is a plugin for profile-based geophysics in QGIS: sections as a
panel under the map, with your boreholes, geology and crossing lines on them, your
interpretation as ordinary QGIS layers, report plates in the QGIS layout, and all of it
standing in QGIS's 3D view.

Today it works with **resistivity (ERT)**, **seismic refraction** (P-wave velocity
models), processed **seismic reflection sections** from SEG-Y, **ground-penetrating radar
(GPR)** from GSSI, pulseEKKO, ImpulseRadar and IDS GeoRadar files, array radars with time
slices included, and **TEM and VES soundings** as resistivity columns,
on the same profiles, next to the same context.

[![Version 0.20.0](https://img.shields.io/badge/version-0.20.0-2b7bb9)](https://github.com/SebBenJamin/groundwork-qgis/releases/latest)
[![QGIS 4.2+](https://img.shields.io/badge/QGIS-4.2%2B-589632?logo=qgis&logoColor=white)](https://qgis.org)
[![Licence GPL-2.0-or-later](https://img.shields.io/badge/licence-GPL--2.0--or--later-lightgrey)](LICENSE)

![The Gülpe demo in Groundwork: aerial image with the profile and its cores above, the resistivity section with cores and two geology strips below](docs/images/overview.jpg)

*Lake Gülpe, Brandenburg: a resistivity profile on the map (top) and as a section under it,
with sediment cores and two geology maps drawn as strips above the ground. Real open data,
included as a demo.*

## What it does

| | |
|---|---|
| 🗺️ **Map and section, linked** | A section panel under the map. Move the mouse over the section and a cursor follows on the map, and the other way round. |
| 📥 **Your files as they are** | ERT models from R2/ResIPy, RES2DINV, ZondRes2D, pyGIMLi/BERT and VTK, plus measured data and misfit; IP values (chargeability, phase) from the same files; seismic refraction velocity models from Refrapy and pyGIMLi, faded where no ray reached; processed seismic reflection sections from SEG-Y, in depth; radargrams from GSSI, pulseEKKO, ImpulseRadar and IDS GeoRadar files, hung from the ground line, and the channels of array radars one swath at a time, with time slices for the map. Any other text table works too: say which column is what, as in QGIS's own text import. Files are read where they lie and never changed. |
| 📍 **On the real electrodes** | Models are placed on the surveyed electrode positions, even when only some were measured, with a report of how well they fit. Sections in local heights get a reference height. |
| 📶 **TEM and VES soundings** | Imported once from Aarhus Workbench / SPIA, IPI2Win, IX1D or any table, then shown as resistivity columns on every profile nearby, in the borehole viewer and in 3D. Their elevations give a profile its ground line when nothing else does. Fill between them on a profile when you ask. |
| 🪨 **Context on the section** | Boreholes as lithology columns with log curves, one or more geology (or soil, land use) maps as strips above the ground, a terrain line from a DEM, crossing lines and ties to crossing profiles. All styled through QGIS. |
| ✏️ **Interpretation as QGIS layers** | Draw lines, polygons and points on the section per profile, with type, name, confidence and note. Undo, frozen versions, 2D and 3D layers, DXF and CSV export. |
| 📄 **Report plates** | A4 and A3 layouts with stacked sections, colour bars, legends, a mini-map and a title block, exported as vector PDF. Your text edits survive updates. |
| 🧊 **3D view** | Models as curtains under their profiles (cells, point clouds or the section as a picture), boreholes as columns with their names, stations and the interpretation at its depth, in QGIS's own 3D view. Point at a curtain and the section shows the place; cut the view open along a profile. Shown when you ask, kept out of your Groundwork file. |

![A resistivity section with sediment cores, station numbers and geology strips](docs/images/section.png)

![The Erfurt demo in QGIS's 3D view: seven resistivity curtains under their profiles, with the cores as columns and their names, over an aerial image](docs/images/howto/3d-overview.jpg)

*Erfurt in QGIS's 3D view: seven resistivity profiles as curtains, with the cores as
columns. Aerial image: © GDI-Th, dl-de/by-2-0.*

## Get started

1. **Install** QGIS 4.2 or newer (QGIS 3 is not supported).
2. **Download** `groundwork_geophysics-0.20.0.zip` from the
   [latest release](https://github.com/SebBenJamin/groundwork-qgis/releases/latest), under
   **Assets** (not “Source code (zip)”).
3. In QGIS choose **Plugins → Manage and Install Plugins… → Install from ZIP**, pick the zip
   and click **Install Plugin**. A **Groundwork** menu appears.
   (German QGIS: **Erweiterungen → Erweiterungen verwalten und installieren… → Aus ZIP
   installieren**.)
4. **Try a demo:** download a demo zip from the same release, unzip it into a folder of its
   own and open its project. Then choose **Groundwork → Show Section Panel** and
   pick a profile.

| Demo | Data | Open |
|---|---|---|
| Gülpe | Real: ERT, sediment cores and state survey data from Lake Gülpe (Havel, Brandenburg) | `guelpe_project.qgz` |
| Erfurt | Real: seven ERT lines and 56 cores from Erfurt (Thuringia) | `erfurt_project.qgz` |
| Calhoun | Real: four crossing seismic refraction lines (Vp) from the Calhoun Critical Zone Observatory (South Carolina, USA) | `calhoun_project.qgz` |
| Vaud | Real: two crossing seismic reflection lines (stacks) from swisstopo, canton of Vaud (Switzerland) | `vaud_project.qgz` |
| Edwards | Real: 23 TEM soundings and four ERT lines of the U.S. Geological Survey at Edwards Air Force Research Laboratory (California, USA) | `edwards_project.qgz` |
| Synthetic | Made up: three ERT formats, boreholes and geology | `demo_project.qgz` |

The background maps and the Gülpe geology maps load from the internet. Opening a demo writes
to its Groundwork file; keep a copy of the folder if you want to start over.

<p align="center">
  <img src="docs/images/plate.jpg" width="720"
       alt="A report plate: the Transect 3 section with colour bar, borehole legend, mini-map and title block">
</p>
<p align="center"><em>A report plate made from the Gülpe demo, straight from the QGIS layout.</em></p>

## Where it is going

Groundwork is built around the profile, not around one method. A profile is a line on the
map with its surveyed positions; any data measured along it can be placed on it and shown
with the same boreholes, geology and interpretation. Planned:

- 🔀 **Several methods on one profile**: ERT, GPR and seismics side by side, interpreted
  together.

Ideas and wishes are welcome as [GitHub issues](https://github.com/SebBenJamin/groundwork-qgis/issues).

## Documentation

The documentation is on its own site, with search:
**https://sebbenjamin.github.io/groundwork-qgis/**

The same pages, in the repository:
- [First steps with the Gülpe demo](docs/user/first-steps.md)
- How-tos: [Projects and profiles](docs/user/howto/projects-and-profiles.md) ·
  [Add data](docs/user/howto/add-data.md) ·
  [The section panel](docs/user/howto/section-panel.md) ·
  [Resistivity and IP](docs/user/howto/ert-ip.md) ·
  [Seismic refraction](docs/user/howto/seismic-refraction.md) ·
  [Reflection sections](docs/user/howto/reflection-sections.md) ·
  [Ground-penetrating radar](docs/user/howto/gpr.md) ·
  [Array radar](docs/user/howto/array-radar.md) ·
  [Placement on the electrodes](docs/user/howto/placement.md) ·
  [Reference height](docs/user/howto/reference-height.md) ·
  [Boreholes and logs](docs/user/howto/boreholes.md) ·
  [Soundings (TEM and VES)](docs/user/howto/soundings.md) ·
  [Geology, crossing lines and ties](docs/user/howto/context.md) ·
  [Interpretation](docs/user/howto/interpretation.md) ·
  [Field notes](docs/user/howto/field-notes.md) · [Dataset info](docs/user/howto/dataset-info.md) ·
  [Report plates](docs/user/howto/plates.md) · [The 3D view](docs/user/howto/3d-view.md) ·
  [Export for other programs](docs/user/howto/export.md)
- Data formats: [Methods and formats](docs/user/formats/overview.md) ·
  [Borehole tables](docs/user/formats/borehole-tables.md) ·
  [Plate templates](docs/user/formats/plate-templates.md)
- [Troubleshooting](docs/user/troubleshooting.md)
- [What changed in each release](docs/releases/), latest: [0.20.0](docs/releases/0.20.0.md)

Your work is kept in one GeoPackage next to the QGIS project (`<project>_groundwork.gpkg`).

## Status and feedback

The plugin works on the demos and on real projects, but it is young
and things still change between versions. Please report problems and wishes as
[GitHub issues](https://github.com/SebBenJamin/groundwork-qgis/issues): what you did,
what you expected, what happened, and a screenshot if it helps.

If Groundwork saves you time, you can buy me a coffee:

<a href="https://www.buymeacoffee.com/Ben.jamin"><img src="https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20coffee&emoji=&slug=Ben.jamin&button_colour=40DCA5&font_colour=ffffff&font_family=Cookie&outline_colour=000000&coffee_colour=FFDD00" alt="Buy me a coffee" height="42"></a>

## For developers

- **Tests** run in QGIS's own Python, offscreen: `scripts/test.ps1` (whole suite) or
  `scripts/test.ps1 tests/test_package.py -q`. pytest is not bundled with QGIS; install it
  once into `.testlibs`:
  `$env:PYTHONNOUSERSITE=1; & "<QGIS folder>\bin\python-qgis.bat" -m pip install --target .testlibs pytest`.
- **Release zips** (`dist/`): `& "<QGIS folder>\bin\python-qgis.bat" scripts/package.py`.
- **Pictures of the README and the docs** (`docs/images/`), each script run with
  `python-qgis.bat`; its first lines say what it needs:

  | Script | Pictures | Made from |
  |---|---|---|
  | `scripts/render_readme_images.py` | README | Gülpe demo (needs the internet for the live layers) |
  | `scripts/render_doc_images.py` | the numbered dialogs, such as Add Data and Plates | synthetic demo |
  | `scripts/render_howto_pictures.py` | section, Display, interpretation, borehole viewer, Import LAS | Gülpe demo (needs the internet) |
  | `scripts/render_ip_pictures.py` | resistivity and IP, Package Project, Export for Other Programs | a modelled line in `scripts/data/synthetic_ip` |
  | `scripts/render_cache_picture.py` | the Cache window | a made-up project |
  | `scripts/render_reflection_pictures.py` | reflection sections | Vaud demo (needs segyio in `.testlibs`) |
  | `scripts/render_gpr_pictures.py` | radargrams | the open radar data below, downloaded first |
  | `scripts/render_array_pictures.py` | array radar and time slices | an open survey, downloaded first (source in the script) |
  | `scripts/render_sounding_pictures.py` | soundings | the USGS Edwards TEM files below, downloaded first |
  | `scripts/render_demo_section.py` | the demo's sections, to check a release | synthetic demo |
- **Working copy in QGIS**: `scripts/dev_install.ps1` links `groundwork_geophysics/` into the
  plugin folder of your QGIS 4 default profile.
- The scripts expect QGIS 4.2.3 in its default install folder (`C:\Program Files\QGIS 4.2.3`).

## Data sources and licences

The plugin's code is licensed under **GPL-2.0-or-later** (see `LICENSE`). The demo data is
open data from the sources below; each demo folder also has an `ATTRIBUTION.md` with the
details.

**Gülpe demo** (`demo_guelpe/`)
- ERT: Pohle, M.; Birnstengel, S.; Werban, U. (2025): 2D-ERT data measured in June 2023 and
  June 2024 in the Lower Havel Inner Delta near Lake Gülpe, Brandenburg (Germany). PANGAEA,
  https://doi.org/10.1594/PANGAEA.983478. CC BY 4.0.
- Cores: Köhler, A.; Kaniecki, M.; Schneider, B.; Zielhofer, C. (2025): Field based and
  laboratory data of sediment cores from the Lower Havel Inner Delta near Lake Gülpe. PANGAEA,
  https://doi.org/10.1594/PANGAEA.983887. CC BY 4.0.
- Both belong to: Köhler, A. et al. (2025): Geophysical, Sedimentological and Geochemical Data
  from the Lower Havel Inner Delta (Gülpe Island), Brandenburg (Germany). PANGAEA,
  https://doi.org/10.1594/PANGAEA.983208; data paper: Data in Brief 112372,
  https://doi.org/10.1016/j.dib.2025.112372.
- Boreholes (Bohrpunktkarte, a local copy) and geology (Geologische Karte 1 : 25 000, and the
  GÜK300 switched off on the map; both drawn as strips on the section, live WFS): © LBGR,
  dl-de/by-2-0.
- DGM1 terrain model (tiles merged and cropped) and DOP20 aerial images (live WMS):
  © GeoBasis-DE/LGB, dl-de/by-2-0.
- Waterways: © OpenStreetMap contributors, ODbL.

**Erfurt demo** (`demo_erfurt/`)
- ERT: Silbermann, M.; Pohle, M.; Jung, P.; Werban, U. (2025): 2D-ERT data for localizing a
  Black Death mass grave in Erfurt, Thuringia (Germany). PANGAEA,
  https://doi.org/10.1594/PANGAEA.974818. CC BY 4.0.
- Cores: Hein, M. et al. (2026): What the landscape can tell: An integrative stratigraphic
  prospection approach to localize a Black Death mass grave in Erfurt/Central Germany.
  PLoS ONE 21(1): e0337410, https://doi.org/10.1371/journal.pone.0337410, Supporting
  Information S1 File, Suppl. Table 3. CC BY 4.0.

**Calhoun demo** (`demo_calhoun/`)
- Seismic refraction picks and line positions: Flinchum, B. A.: Supporting Data Repository:
  Landscape Curvature and Deep Critical Zone Structure. HydroShare,
  http://www.hydroshare.org/resource/340773feb3b341d884f6742b55966609. CC BY 4.0. The Vp
  models are re-inverted from these picks with pyGIMLi (as Refrapy's Refrainv runs it),
  not the authors' published models.
- Terrain: USGS 3D Elevation Program 1 m DEM (cut to the lines), public domain.

**Vaud demo** (`demo_vaud/`)
- Seismic reflection: lines VD-P760057 and VD-P760068 from "2D and 3D reflection seismic in
  Switzerland", https://opendata.swiss/en/dataset/2d-und-3d-reflexionsseismik-in-der-schweiz.
  Source: Federal Office of Topography swisstopo; free use with the source named. The stacks
  are unchanged and renamed. The datum of 500 m and the average velocities come from the
  original section sheet of VD-P760057 shipped by swisstopo; the demo applies them to
  VD-P760068 as an assumption, and uses one velocity function for the whole line.
- Terrain: swissALTI3D (resampled to 10 m and cut to 500 m each side of the lines). Source:
  Federal Office of Topography swisstopo.

**Edwards demo** (`demo_edwards/`)
- TEM soundings and ERT: Groover, K.D., Ely, C.P., Pappas, K.L., Johnson, C.D., White, E.A.,
  Fenton, N.C., and Teague, N.F., 2020, Surface geophysics investigations at Edwards Air
  Force Research Laboratory, Antelope Valley, California, 2018: U.S. Geological Survey data
  release, https://doi.org/10.5066/P9ZGZTA4. Public domain. The TEM models and the
  preliminary ERT models are unchanged. Lines 2 and 5 also carry an ERT model re-inverted
  from the release's raw readings with pyGIMLi; these are not U.S. Geological Survey models.
- Terrain: USGS 3D Elevation Program 1 m DEM (resampled to 5 m, cut to the survey area),
  public domain.

**Synthetic demo** (`demo/`)
- Power line and pylons: © OpenStreetMap contributors, ODbL. Everything else (boreholes,
  geology, terrain, ERT models) is made up for the demo and does not describe the real ground.

**All demos:** background map © OpenStreetMap contributors, ODbL,
https://www.openstreetmap.org/copyright.

**README pictures** (`docs/images/`): made from the Gülpe demo with the sources above;
aerial images © GeoBasis-DE/LGB, dl-de/by-2-0.

**GPR pictures of the documentation** (`docs/images/howto/gpr-*`): radar and ERT readings
from Grützner, C. et al. (2020): Geophysical survey (GPR, ERT, magnetic) on active faults in
Slovenia and Italy. PANGAEA, https://doi.org/10.1594/PANGAEA.922902. CC BY 4.0. The
resistivity models were inverted with pyGIMLi from the authors' readings for these pictures.
Terrain: lidar DMR1, ARSO (Slovenian Environment Agency).

**Soundings pictures of the documentation** (`docs/images/howto/soundings-*`,
`context-layers-soundings.png`): TEM soundings at Edwards Air Force Research Laboratory,
California, U.S. Geological Survey data release, https://doi.org/10.5066/P9ZGZTA4. Public
domain.

Licences: CC BY 4.0, https://creativecommons.org/licenses/by/4.0/ ·
Datenlizenz Deutschland Namensnennung 2.0 (dl-de/by-2-0), https://www.govdata.de/dl-de/by-2-0 ·
ODbL, https://opendatacommons.org/licenses/odbl/
