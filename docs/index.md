# Groundwork

*Geophysical profiles in QGIS.*

Groundwork shows your geophysical profiles where they are: on the map, next to the boreholes
and the geology. Sections open as a panel under the map, with your boreholes, geology and
crossing lines on them; your interpretation is kept as ordinary QGIS layers, and report plates
come from the QGIS layout; all of it can stand in QGIS's 3D view. Today it works with
resistivity and induced polarization (ERT, IP), seismic refraction (P-wave velocity models), processed seismic reflection
sections, ground-penetrating radar (GPR, array radars with time slices included) and TEM and
VES soundings.

![The Gülpe demo in Groundwork: aerial image with the profile and its cores above, the resistivity section with cores and two geology strips below](images/overview.jpg)

## Get started

1. **Install** QGIS 4.2 or newer (QGIS 3 is not supported).
2. **Download** `groundwork_geophysics-<version>.zip` from the
   [latest release](https://github.com/SebBenJamin/groundwork-qgis/releases/latest), under
   **Assets** (not “Source code (zip)”).
3. In QGIS choose **Plugins → Manage and Install Plugins… → Install from ZIP**, pick the zip
   and click **Install Plugin**. A **Groundwork** menu appears.
   (German QGIS: **Erweiterungen → Erweiterungen verwalten und installieren… → Aus ZIP
   installieren**.)
4. **Try a demo:** download a demo zip from the same release, unzip it into a folder of its
   own and open its project. Then choose **Groundwork → Show Section Panel** and pick a
   profile. [First steps](user/first-steps.md) walks you through the Gülpe demo.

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

Your work is kept in one GeoPackage next to the QGIS project (`<project>_groundwork.gpkg`).
**Groundwork → About Groundwork…** shows which version you have.

## Where to go next

- **[First steps with the Gülpe demo](user/first-steps.md)**: the main things in fifteen
  minutes, on real data.
- **How-tos**: one task each, from [starting a project](user/howto/projects-and-profiles.md)
  and [adding data](user/howto/add-data.md) to the [section panel](user/howto/section-panel.md),
  [interpretation](user/howto/interpretation.md), [report plates](user/howto/plates.md),
  [the 3D view](user/howto/3d-view.md) and
  [export for other programs](user/howto/export.md).
- **By method**: [resistivity and IP](user/howto/ert-ip.md),
  [seismic refraction](user/howto/seismic-refraction.md),
  [reflection sections](user/howto/reflection-sections.md),
  [ground-penetrating radar](user/howto/gpr.md), [array radar](user/howto/array-radar.md),
  [time slices](user/howto/gpr.md#time-slices),
  [soundings (TEM and VES)](user/howto/soundings.md) and
  [boreholes and logs](user/howto/boreholes.md).
- **Data formats**: [which methods and files](user/formats/overview.md) the plugin reads and
  writes, what [borehole tables](user/formats/borehole-tables.md) and
  [plate templates](user/formats/plate-templates.md) must look like.
- **[Troubleshooting](user/troubleshooting.md)**: when something doesn't show.
- **[What's new](releases/index.md)**: the changes in each release.

Problems and wishes are welcome as
[GitHub issues](https://github.com/SebBenJamin/groundwork-qgis/issues).
