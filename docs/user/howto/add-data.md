# Add data

**Groundwork → Add Data…** is the one dialog for every file. Formats the plugin knows (R2/ResIPy, ZondRes2D, RES2DINV, VTK, BERT/pyGIMLi data, Refrapy models, SEG-Y, GSSI, pulseEKKO, ImpulseRadar, IDS) are recognised; for any other text table you say what the columns are. What each format must contain: [Methods and formats](../formats/overview.md). A Groundwork project must be open; a profile need not be.

![The Add Data dialog with a text table chosen; its parts are numbered 1 to 5](../../images/howto/add-data.png)

| | Part | What you check |
|---|---|---|
| ① | [File Format](#file-format-text-tables-only) | How the text table is laid out: delimiter, lines to skip, column names |
| ② | [What the Columns Are](#what-the-columns-are) | Which column is the position, which the height or depth, which the value |
| ③ | [Where the Line Runs](#where-the-line-runs) | Which profile the file belongs to, or where a new one is, and where distance 0 lies |
| ④ | [Preview](#preview) | The first rows, with the role of each column |
| ⑤ | [The check result](#the-check-result) | What will be added, and any warnings, right above **Add** |

Choose the file first: the dialog fills in what it can guess. ① and ② appear only for a text table.

## Step by step

### (a) A text table in distance and depth, on a drawn line

1. Draw or select the line in QGIS, or have the profile already (**New Profile…**).
2. **Add Data…** and choose the file. Check ① **File Format**.
3. Under ② **What the Columns Are** choose Position: **Distance along the line**, Vertical: **Depth below surface**, Value: **Resistivity**, and check the columns the dialog guessed.
4. Under ③ **Where the Line Runs** choose the profile (or the selected line, or start and end points). Say where distance 0 is.
5. Look at ④ **Preview**, read ⑤ the check result, then press **Add**.

With no surveyed positions the model sits rigidly on the line: file distance 0 at the point you chose, one metre per metre. Without any heights the section is a local section (see [Reference height](reference-height.md)).

### (b) A file with map coordinates

1. **Add Data…** and choose the file. Under ② set Position to **Map coordinates**, and pick the easting and northing columns and their coordinate system.
2. Vertical is usually **Elevation**.
3. Under ③ choose **The file's own coordinates**, or an existing profile.
4. Read ⑤, then press **Add**.

What happens to the points:

- Each point is projected onto the line.
- Points past the ends of the line (a model's padding) are placed along the line's first or last segment extended: before the start they get a negative distance, after the end a distance beyond the line's length. The check result says how many lie beyond the ends.
- A profile made from the file's own coordinates follows the cells' map positions: the positions are ordered along the line and simplified to its bends.
- A model that covers an area instead of following a line is refused.
- Lines you draw or import are used as drawn; GPS tracks are not smoothed.
- The map shows the line before you save.

To add surveyed positions afterwards, see [Placement on the electrodes](placement.md#adding-surveyed-positions-later).

### (c) Several files at once

Choose several files in **Browse…** (Ctrl or Shift while clicking). The dialog then shows a
**Files** table, one row per file:

- **Format, columns and method** are read from the first file and used for every file.
  Set them as for one file.
- **Profile**: where the file goes. It is guessed from the file's name: `JWD_L8_DD.csv` goes
  to **Line 8**, `ERT02_model.dat` to **ERT02**, `T3_result.txt` to **Transect 3**. Change any
  of them. A file with map coordinates and no matching profile gets **New profile from its
  coordinates**, named after the file.
- **Read as cells of**: for a very fine file, the coarser cells proposed for it (see
  [Very fine models](#very-fine-models)); untick to keep every point.
- **Time Zero** (radar files only): each file's own, from its header *(from the file)* or
  measured in its traces *(first arrival)*. The velocity in the dialog is used for all, and so
  is the [source of time zero](gpr.md#from-the-file-or-the-first-arrival).
- **Beside the line (m, + left)** (the channels of array radars only): how far each antenna sits
  beside the line, positive to the left of the direction of travel. See
  [Array radar](array-radar.md#add-the-channel-files), which also covers one coordinate file
  beside each radar file.
- **Status** says whether the file is ready: a file with other columns than the first one, or
  without a profile, is not. A file that is already a dataset of the profile chosen for it
  (the same file, or a copy with the same content) reads **Already on this profile** and is
  left out, so choosing a folder a second time adds only what is new. To have a file on a
  profile twice, add it on its own.

**Add** adds the ready files, each named after its file. When some are not ready, it asks
first and leaves them out; the message bar says which. With five files or more a progress
window counts them (*Adding file 12 of 40…*). All files are saved together at the end:
**Cancel** adds none of them.

Readings and models of a resistivity line, with or without IP values, are walked through in
[Resistivity and IP](ert-ip.md).

### (d) A seismic reflection section (SEG-Y)

Choose the `.sgy` or `.segy` file. Instead of ① and ②, a **SEG-Y Section** part asks whether
the samples are time or depth, the velocity that turns time into depth, where time zero lies,
and how the traces are placed: by the positions in the file, a coordinate file or a trace
spacing. Reading SEG-Y needs the free library segyio, which the dialog offers to install. See
[Reflection sections](reflection-sections.md).

### (e) A radargram (GPR)

Choose the GSSI `.DZT` or `.nx` file, the `.DT1` or `.HD` file of a pulseEKKO line, the `.iprb` or
`.iprh` file of an ImpulseRadar channel, or an IDS GeoRadar `.dt` or `.d00` file. Instead of ①
and ②, a **Radargram** part asks for the radar velocity (or the dielectric constant), time
zero, where time zero lies, and how the traces are placed: by the distances in the file, a
trace spacing or a coordinate file. **From (m)** and **To (m)** show where the file's first and
last trace lie along the profile, and can fit the file between two points. No extra library is
needed. See [Ground-penetrating radar](gpr.md). The channel files of an array radar, chosen
together, are listed swath by swath: see [Array radar](array-radar.md).

## The parts in detail

### File Format (text tables only)

① says how the table is laid out.

- **Delimiter**: Detect, Comma, Semicolon, Tab or Space.
- **Skip lines**: the lines before the table.
- **First row holds column names**.
- **Decimal comma**: off while Detect is chosen (Detect decides).

### What the Columns Are

② says what each column means.

- **Position**: a **distance along the line**, or **map coordinates** (easting and northing, with their coordinate system; a file that looks like degrees preselects EPSG:4326).
- **Vertical** has three meanings:
  - **Elevation**: heights above sea level;
  - **Depth below surface**: the depths must be all positive or all negative (the size is used); a column with both signs is refused with a message;
  - **Local height**: heights against an arbitrary zero. The section is drawn as a *local section*, see [Reference height](reference-height.md).
- **Value**: **Resistivity** (Ω·m), **P-wave velocity** (m/s) or **Other** (type a name and a unit). Tick **Values are log10** when the column holds log10 of the values.
- **Coverage** (optional): the inversion's coverage or sensitivity per cell, used to fade the parts of the section it does not resolve.

How the first guess is made:

- from the column names; a unit in brackets is ignored, so `Rho [ohm.m]` is found;
- from the numbers; a constant column is never a position;
- text columns, such as remarks, are shown and marked "not used".

The dialog remembers the last table settings and column roles and offers them again for a file with the same columns.

### Where the Line Runs

③ says which profile the file belongs to, or where a new one is:

- **Existing profile**: preselected when a profile is open; the group is then one line, and **Other…** opens it;
- **Selected line feature** on the map;
- **Start and end points**: type them or use **Pick on Map**;
- **Positions file** or **Point layer**;
- **The file's own coordinates** (map coordinates only).

**Distance 0 is at** the start of the line, the end of the line, or station 1 (when the profile has stations), plus an **Offset** you can type.

Two rows at the top of the dialog belong here:

- **Method**: ERT, IP, ERT + IP, Seismic refraction, Seismic reflection or GPR. It is preselected from the file (a velocity file proposes Seismic refraction, a SEG-Y file Seismic reflection, a radar file GPR) and gives the dataset its type, for example *Seismic refraction Vp model*, which the plate's title block, colour bar and layer tooltip show. Stations made by the import are electrodes or geophones. Measured ERT data are always ERT, unless the file also holds IP values: then **IP** reads those in place of the resistivity, and **ERT + IP** adds both as two datasets (see [Resistivity and IP](ert-ip.md)).
- **Station set** appears when the profile has several sets.

The new line and its points are drawn on the map while the dialog is open.

### Preview

④ shows the first rows, with each column's role under its name.

### The check result

⑤ is a fixed block right above **Add**; it stays in view while the parts above scroll. It shows:

- a summary line of what will be added;
- the fit report (see [Placement](placement.md#known-points-and-the-fit-report));
- a note about electrodes (see [Placement](placement.md#electrodes-you-did-not-import));
- warnings.

Good to know:

- For a long file the summary is made from the first 1000 rows, and says so. It also lists skipped rows, with the first line number.
- The whole file is read when you press **Add**.
- If something fails, nothing is saved.
- Once the data are saved, a problem refreshing the view only shows a warning on the message bar ("Saved, but the view could not be refreshed: …"). The data are in the project, so do not add the file again.

### Very fine models

Some programs export a model interpolated onto a grid much finer than the inversion resolves,
for example points every 0.25 m along the line and every 0.1 m in depth: hundreds of
thousands of cells. Sections, plates and the 3D view then get slow, without showing more.

When a text table has more than 100 000 points on such a regular grid, ⑤ says so and offers
coarser cells, ticked:

```
623 241 cells of 0.25 × 0.1 m: far finer than an inversion resolves.
[✓] Read as cells of [1.00 m] × [0.5 m]  (about 31 162 cells, averaged)
```

- The proposed size is a whole multiple of the file's own spacing, for about 50 000 cells or
  fewer. Type another size: it snaps to the nearest multiple.
- Each coarse cell is the average of the points in it: resistivity on the log scale (as its
  colour bar), other values as the plain mean. A cell keeps a value when at least half of its
  points have one, so the model's outline stays where it was.
- The section, the readout, plates and the 3D view all use the coarser model.
- The file itself is not changed. Untick to keep every point. To change the size later, add
  the file again.
- [Dataset info](dataset-info.md) and the plate's provenance line say what the cells were
  averaged from and to.
