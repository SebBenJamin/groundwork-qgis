# Soundings (TEM and VES)

TEM and VES results come in as soundings: points on the map, each with its layers and their
resistivity. Every profile that passes near a sounding shows it as a column, next to
resistivity models, boreholes and geology. Between the soundings of a profile you can add a
fill, drawn like a resistivity model.

![Profile TEM line 4 at Edwards: the TEM soundings as columns on their ground line, and the fill between them coloured by resistivity, paler below the depth of investigation](../../images/howto/soundings-fill.jpg)

*The TEM soundings of one line, with Fill Between Soundings. Data: U.S. Geological Survey,
TEM soundings at Edwards Air Force Research Laboratory, California,
https://doi.org/10.5066/P9ZGZTA4, public domain.*

## What a sounding is in Groundwork

A sounding is the result of a 1D inversion: one place, and under it a stack of layers, each
with a resistivity in Ω·m. The last layer has no bottom. Many programs also give a depth of
investigation (DOI): below it the data say little about the ground.

- Groundwork reads the inverted layer models, not the measured data. It does no inversion.
- The soundings are kept in the Groundwork project as two layers: the points
  ("TEM soundings") and their layers ("TEM sounding layers"). You can open, filter and style
  them like any QGIS layer.
- They work like boreholes: a profile shows the soundings within a search distance of its
  line, in the section, the borehole viewer, the 3D view and on plates.
- One set of soundings serves every profile. You import them once, not per profile.

## Import soundings

**Groundwork → Context Layers… → Soundings → Import Soundings…**, then choose the files. Pick
all the files of a survey at once; **Add…** in the dialog adds files from another folder.

![Import Soundings with 25 Edwards files: their format beside each name, the method TEM, ground elevation from the files, a profile for each line, one file not read; positions from the files in WGS 84 / UTM zone 11N](../../images/howto/soundings-import.png)

*Data: U.S. Geological Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.*

1. **Files**: each file is listed with its format, found from its content. A table that is
   not recognised says *Table: assign the columns*: press **Assign Columns…** (see
   [Tables of soundings](../formats/overview.md#table-of-sounding-layers)).
2. **Method**: TEM or VES. It is set from the file where the file says it; otherwise choose
   it.
3. **Positions**: **From the files** when the files hold coordinates. The line under it names
   their coordinate system; when the files name none, choose it there. Files without
   coordinates (VES results usually) need **From a layer**: see
   [Positions from a point layer](#positions-from-a-point-layer).
4. **Ground elevation**: **From the files**, from the point layer's field, or
   **None (from the elevation model)**: then the DEM of **Context Layers…** gives the
   height, else the profile's ground line, as for boreholes.
5. **Add to**: **New set**, or a set imported before with the same method. Adding to a set
   keeps its style and settings.
6. **Make a profile for each line in the files** (only shown when the files have line
   numbers): one new profile per line, through its soundings in the order of the files. The
   soundings' elevations become the profile's heights, so the section has a ground line
   without a DEM. Check the new lines on the map: when the files are not in order along the
   line, the profile zigzags. Then pick the files in their order along the line, or draw the
   profile yourself with **New Profile…**.
7. The box under it lists what will be left out, and why. The line at the bottom counts the
   soundings that will come in. Press **Import**.

The result shows in QGIS's message bar, e.g. *24 soundings on 3 lines imported. 1 file not
read: L2-40-3_Project59_SMOOTH_inv.xyz. 3 profiles made.* The import is kept at once; the
other fields of Context Layers… still wait for **OK** or **Apply**.

**Names.** A file with one sounding gives the sounding the file's name (`SEV1.res` → SEV1).
A file with several soundings keeps the names inside the file. Two soundings with the same
name are kept apart.

### Positions from a point layer

VES result files rarely hold coordinates. Make a point layer first, with one point per
sounding and its name in a field: the field book's table through **Create points layer from
table**, as for [borehole collars](boreholes.md#into-qgis-step-by-step), or points you digitise.

1. In Import Soundings, choose **From a layer**.
2. **Point layer**: your layer. **Name field**: the field with the names. **Elevation
   field** (optional): the ground elevation of each point.
3. The table lists each sounding with the point it matched by name. Case, blanks and dashes
   do not count: `SEV-5` and `sev 5` both match SEV5.
4. Change a wrong match in the **Point** column. *Several points fit: choose one* means two
   points have that name. A sounding left at *No point: left out* is not imported, and the
   result names it.

## The soundings entry

After the import the **Soundings** tab shows the new entry. You can also set one up by hand
with **Add**, for soundings you already have as a point layer and a table of layers.

![The Soundings tab of Context Layers with the imported Edwards entry; its fields are numbered 1 to 8](../../images/howto/context-layers-soundings.png)

| | Field in the dialog | What it is |
|---|---|---|
| ① | Soundings layer, Sounding id field, Sounding name field | the points and their id and name |
| ② | Ground elevation field | the height of each sounding's top (or None: the DEM or the ground line gives it) |
| ③ | Depth of investigation (DOI) field | optional; used for the fade, the tick and how deep the columns go |
| ④ | Layer table, and its id, top, bottom and resistivity fields | one row per layer, depths in metres below the sounding's top |
| ⑤ | Method | TEM, VES, or a word of your own; shown in tooltips and legends |
| ⑥ | Search distance for these soundings | see [The search distance](#the-search-distance) |
| ⑦ | Colours, **Soundings Style…** | see [Colours](#colours) |
| ⑧ | Draw the last layer down to | see [The last layer and the DOI](#the-last-layer-and-the-doi) |

*Data: U.S. Geological Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.*

**Remove** under the list removes the entry only; the layers stay in the project.

## The search distance

Each soundings entry has its own **Search distance for these soundings**. A profile shows the
soundings of the entry that lie this close to its line, measured square to the line. It is
set from the dialog's **Search distance from the line** (for points and boreholes) when the
entry is made, and is independent from then on: a VES 80 m beside a line can be worth showing
where a borehole is not.

## Columns on the section

Each sounding stands as a column at its place along the line, its top at its ground
elevation, one box per layer. Move the mouse over a column to read the sounding, the method,
the layer under the mouse and its resistivity, e.g. *L4-40-3 (TEM), 5–12.35 m: 120 Ω·m, DOI
30.5 m*.

![TEM line 4: four soundings as columns under their names, coloured by the layer table's style, on the ground line from their elevations](../../images/howto/soundings-section.jpg)

*Data: U.S. Geological Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.*

**On the Section** in the entry sets **Column width**, **Opacity**, **Layer text** (each
layer's resistivity written in its column) and **Resistivity curve** (a step curve beside
each column).

On a long line with many soundings the columns get narrower so that they never overlap, down
to a line each; a towed line then reads as a band. Names that find no room above their
columns are left out; the mouse still names each one.

### Colours

**Colours** chooses where a column's colours come from:

- **Scale of the section** (the default): the colour scale of the resistivity model shown
  topmost on that profile, or of the soundings' fill. A column over an ERT model can then be
  compared by eye. When the profile shows no resistivity model, the QGIS style is used.
- **QGIS style**: the style of the layer table. **Soundings Style…** opens QGIS's own style
  editor on it. The import gives the table a graduated style on resistivity, with classes on
  a logarithmic scale over the range of the values.

### The last layer and the DOI

The last layer has no bottom; **Draw the last layer down to** says how deep it is drawn:

- **Depth of investigation**: down to the sounding's DOI. A sounding without one is drawn as
  with Auto.
- **Auto**: a quarter deeper than the top of the last layer.
- **A depth**: the depth you type, in metres below the sounding's top.

Below the DOI a column is drawn paler, and a short tick marks the DOI.

Aarhus Workbench and SPIA files have two DOI values, a standard and a conservative one.
Groundwork uses the **standard** one everywhere. The conservative one is kept in the soundings
layer (field `doi_conservative`) but not used.

### Hide in Section

Right-click a column → **Hide in Section** leaves that sounding out of this profile's
section, its fill and its plates. The map, other profiles and your layers are not changed.
Right-click the section → **Show Hidden Soundings** brings them back.

## Fill Between Soundings

Right-click a sounding column → **Fill Between Soundings**. A new layer, e.g. *TEM soundings,
filled*, is added to this profile's **Layers** list. It is drawn like a resistivity model:
colour scale, log scale, contours, opacity, smooth field, plates and 3D all work as for a
model.

The fill invents the ground between the soundings. It is never added unless you ask for it,
and only on the profile where you ask:

- Each sounding fills the stretch half-way to its neighbours, its layers hung from its own
  top, so the fill and the columns agree.
- **Fill gaps up to** (right-click the layer → **Display…**) limits how far apart two
  soundings may be and still be joined. **Auto** is three times the usual distance between
  the soundings of the profile. Farther apart, each keeps a short stretch and the gap stays
  empty.
- Below the DOI the fill fades (**Fade below the depth of investigation** in **Display…**).
- It follows the soundings: a new import, another search distance or a sounding hidden in
  the section changes it at once.
- **Dataset info…** on the layer names the set, the method, how many soundings feed it and
  the gap limit in use.
- **Remove from profile…** removes the fill only. The soundings stay.

With fewer than two soundings on the profile the layer stays in the list and says why it is
empty.

## In the borehole viewer

**Groundwork → Show Borehole Viewer**, or click a sounding column in the section: the
viewer opens with the profile's soundings beside its boreholes, with the ground line.

![The borehole viewer on TEM line 4 in even spacing: each sounding's column and, beside it, its resistivity as a step curve on a logarithmic scale](../../images/howto/soundings-viewer.png)

*Data: U.S. Geological Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.*

- **Show › Soundings** switches them on and off.
- Tick **Resistivity Ω·m** under **Curves** for each sounding's resistivity as a step curve,
  logarithmic by default. **Curve Style…** styles it like any curve.
- With more than 60 soundings on the profile (a towed line), the viewer shows those in view of
  the section and says so under the view, e.g. *Showing the 25 soundings in view of the
  section (312 on this profile).* Pan or zoom the section to see others.
- Hidden soundings are drawn faded, as hidden boreholes are.

## In the 3D view and on plates

- **Show in 3D…** offers the soundings of each profile beside its boreholes (**Soundings**, or
  **Boreholes and Soundings**). They stand as columns at their map position, in the same
  colours as on the section. A fill is offered among the profile's models.
- Plates draw the columns and the fill as the section does. The legend names the method, e.g.
  *TEM soundings · Resistivity (Ω·m)*.

## A profile without heights

A profile without an elevation model and without station heights is a
[local section](../troubleshooting.md#local-sections-no-heights). Boreholes are not shown on
it, but soundings are: they hang from the flat line by their depths, so a handful of VES
without a DEM still makes a section. A sounding with an elevation is also drawn from the flat
line there. Such a profile has no place in 3D until it has a
[reference height](reference-height.md).

## What is covered

Groundwork reads these files itself. Anything else is refused with a message that names the
file and says why; it never guesses a layout. The details are in
[Methods and formats](../formats/overview.md#files-you-import-as-soundings).

| Format | Covered |
|---|---|
| Aarhus Workbench / SPIA model, `.xyz` | The whole survey in one file, or one sounding per file; the comma-separated twin of the export too |
| IPI2Win result, `.res` | One VES per file. Written and checked against one real set of files |
| IX1D model, `.MDL` | One sounding per file. Written from the program's manual; no real file was at hand to check it |
| A table | Your columns assigned: one row per sounding, or one row per layer |

Not handled yet: airborne surveys (flight lines, flight height); measured data such as
apparent resistivity curves or decay curves; induced polarisation. Groundwork does no
inversion: it shows the models your software made.

If soundings do not show, see [Troubleshooting](../troubleshooting.md#when-soundings-dont-show).
