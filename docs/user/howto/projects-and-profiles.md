# Projects and profiles

How to start a Groundwork project, make profiles, change them and delete them.

## The Groundwork project

Groundwork keeps your profiles, stations, links to your model files, interpretation and field
notes in one GeoPackage, usually next to the QGIS project: `<project>_groundwork.gpkg`.
The QGIS project remembers it: open the QGIS project and its Groundwork project opens with it.

- **Groundwork → New Groundwork Project…**: choose the file name, then the coordinate system
  of the project. Choose a projected one in metres, for example a UTM zone. An existing file is
  never overwritten.
- **Groundwork → Open Groundwork Project…**: open an existing one in the current QGIS project.

Save the QGIS project afterwards so it remembers the Groundwork project.

Your model files are not copied into the GeoPackage: each model is a link to its file, read
again when the file changes. Keep the files where they are. When a file was moved or renamed
after all, right-click its layer in the section panel's Layers list → **Locate File…** and
choose it where it is now: the layer keeps its display and its placement. A file with other
content than the one the layer was made from is named, and you are asked first.

When a whole folder was moved, locate one file: the other files of the project that are not
found are then looked for in the same folder by their names and linked again when they are
the same files. A line in QGIS's message bar says how many were linked again, how many files
of the same name there have other content (these are left; locate them one by one if you want
them) and how many are still not found. The row of an array radar says under its name when
files of its channels are not found, such as *4 of 7 files not found*, and its right-click
menu offers **Locate File…** also while the channel shown is there.

A model read once is remembered in a folder next to the Groundwork file, named after it with
`_cache` (for `site_groundwork.gpkg`: `site_groundwork_cache`), so opening the project again
does not read every file again. Strips from web layers (a survey's live geology) are
remembered there too. The folder is never needed: deleting it only means the files are read
again, and you need not pass it on with the project.

## The cache

Radar projects keep a lot in that folder: the radargrams as read and their pictures can take
more room than the data files themselves. **Groundwork → Cache…** shows how much, by kind:

![The Cache window of a radar project: its folder and size, the kinds of files with their number, size and what deleting them costs, the buttons Delete Leftovers, Delete Selected and Delete All, and the limit, which is off](../../images/howto/cache.png)

- **Radargram and model reads**: read again from the data files when a profile is next opened.
- **Radargram pictures**: drawn again when a radargram is next shown.
- **Web layer strips**, **Radar tracks and frequencies**, **3D contour lines**: made or
  fetched again when needed.
- **3D looks not shown**: the point clouds and section pictures of a look you switched away
  from in **Show in 3D…**, kept so that switching back is quick; made again when that look is
  next chosen.
- **Left over from earlier versions**: reads of data files that have changed or were
  removed, files of earlier versions of Groundwork, 3D files of models that changed or were
  removed and unfinished writes. Nothing uses them.
- **3D view layers** and **Time slices** are listed for their size only. Layers of the
  project show them, so they are kept.

**Open Folder** shows the folder in the file manager. **Delete Leftovers** deletes only what
nothing uses. **Delete Selected…** deletes the kinds ticked in the table, **Delete All…** the
whole cache; both ask first and say how much room is freed. A profile open in the section
panel stays as it is and is read again the next time it is needed. While the 3D view is being
prepared, the window asks you to wait.

**Keep the cache under** sets a limit for this computer, for every project. It is **Off**
unless you set it: then nothing is ever deleted by itself. With a limit, when the cache grows
over it (checked after a project opens and after work in the background), left-overs go
first, then the files used longest ago; the profile open in the section is spared.

## Pass a project on

**Groundwork → Package Project…** writes a copy of the whole project into one folder that
opens on another computer:

![Package Project: the project's files listed with their place in the package and their size](../../images/howto/package-project.png)

- the QGIS project and the Groundwork file;
- every model and data file the profiles link to, with the files read along with it (a
  model's response, a coordinate file, a radar header file, ResIPy's `electrodes.dat` and
  `R2.out` beside a misfit), under `data/`, by profile;
- every layer of the QGIS project that is a file on your computer, under `layers/`. A
  layer's whole file is copied: a GeoPackage with ten layers travels complete.
- the [time slices](gpr.md#time-slices), in their folder beside the Groundwork file (named
  after it with `_slices`), so **Time Slices…** run again in the package writes over them.
  A virtual raster or vector (`.vrt`) travels with the files it points to, also through a
  `.vrt` inside a `.vrt`; its size in the list is the real total.

Before anything is written, the dialog lists what goes in, where, and how big it is. Untick a
layer to leave its file out, a large orthophoto for example: the packaged project keeps the
place for it. **Not packed** names what cannot go in: web and database layers stay links,
temporary layers are in no file, and a file that is missing now is missing there too. The
channel files of an array radar are one row with their count, and more than three data
files of one profile that are not found are counted in one row.

Writing runs in the background; QGIS's status bar shows the progress with a cancel button,
and a box says what was written when it is done. **Also write a zip file** adds one file to
send.

In the copy every link points inside the folder, and no folder name of your computer is left
in the project file or the Groundwork file. A file the project file names that is not packed
(a picture in a layout kept in another folder, say) is named without its folder, and the
box at the end names it: put it beside the project file. Your own project and files are not changed. The
remembered models (the `_cache` folder) and the 3D tiles are not packed: they are made again
where the package is opened.

A file that was left out or was missing can be added on the other side: put it at the place
the package names, or use **Locate File…** on its layer.

The person who opens it needs QGIS with Groundwork, and the same optional library (segyio)
when the project holds reflection sections.

## A new profile

A profile is a line on the map with a name. Models, stations, boreholes and interpretation
belong to it.

**Groundwork → New Profile…**:

![The New Profile dialog; its parts are numbered 1 to 3](../../images/howto/new-profile.png)

| | Part | What you choose |
|---|---|---|
| ① | **Name** | for example *ERT 3* or *Line 6* |
| ② | **Where the Line Runs** | how the line is given (below) |
| ③ | **Reverse the line** | when distance 0 is at the other end |

**Where the Line Runs**:

- **Selected line feature**: make a line layer active and select one line first;
- **Start and end points**: **Pick on Map**, then click the start and the end;
- **Positions file** or **Point layer**: the surveyed electrode or geophone positions; the line
  runs through them, and a **Method** row asks for ERT or seismic refraction (see
  [Placement on the electrodes](placement.md)).

Press **OK**: the profile shows on the map.

A profile is also made by **Add Data…** when you add a file with map coordinates, or a model on
a line you choose there (see [Add data](add-data.md)).

## Profile properties

**Groundwork → Profile Properties…**, or right-click the **Profile** list in the section panel:

- **Name**;
- **Station spacing (m)**, the stated distance between neighbouring stations;
- **Height**: **Reference Height…** for a profile without heights (see
  [Reference height](reference-height.md));
- **Surveyed Positions**: **Set surveyed positions** from a file or a point layer, with **Keep
  the line** or **Move the line to the points** (see [Placement on the
  electrodes](placement.md#adding-surveyed-positions-later)).

Everything in the dialog is saved together, or not at all.

## Deleting a profile

**Groundwork → Delete Profile…**, or right-click the **Profile** list. The question lists what
goes with it: its stations, model links, interpretation pieces and field notes. Your data files
and QGIS layers are not touched, and frozen interpretation versions keep their pieces.
