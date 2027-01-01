# Soundings (TEM and VES)

TEM and VES results come in as soundings: points on the map, each with its layers and their
resistivity. Every profile that passes near a sounding shows it as a column, next to
resistivity models, boreholes and geology. Between the soundings of a profile you can add a
fill, drawn like a resistivity model.

![Profile TEM line 4 at Edwards: the TEM soundings as columns on their ground line, and the fill between them coloured by resistivity, paler below the depth of investigation](../../images/howto/soundings-fill.jpg)

*The TEM soundings of one line, with Fill Between Soundings. Beyond the first and the last
sounding the fill is veiled white, as any model beyond a profile's stations. Data: U.S.
Geological Survey, TEM soundings at Edwards Air Force Research Laboratory, California,
https://doi.org/10.5066/P9ZGZTA4, public domain.*

## What a sounding is in Groundwork

A sounding is the result of a 1D inversion: one place, and under it a stack of layers, each
with a resistivity in Ω·m. The last layer has no bottom. Many programs also give a depth of
investigation (DOI): below it the data say little about the ground.

- Groundwork reads the inverted layer models, not the measured data. It does no inversion.
- Each import makes a *set* of soundings: two layers in the project, the points
  ("TEM soundings") and their layers ("TEM sounding layers"), kept in the Groundwork project.
  You can open, filter and style them like any QGIS layer. The set's *entry* in the
  **Soundings** tab of Context Layers… says how the set is shown on the sections.
- They work like boreholes: a profile shows the soundings within a search distance of its
  line, in the section, the borehole viewer, the 3D view and on plates.
- One set of soundings serves every profile. You import it once, not per profile.
- Groundwork never merges, averages, moves or renames your soundings. Two soundings a few
  centimetres apart stay two soundings, each with its own column; the name written in the
  file is always kept (see **Names** below), and a sounding is left out as a repeat only while
  you leave its box ticked at import.

## Import soundings

**Groundwork → Context Layers… → Soundings → Import Soundings…**, then choose the files. Pick
all the files of a survey at once; **Add…** in the dialog adds files from another folder.

![Import Soundings with the 24 Edwards files: their format beside each name, one file not read and why, the method TEM, ground elevation from the files, a profile for each line; positions from the files in WGS 84 / UTM zone 11N](../../images/howto/soundings-import.png)

*Data: U.S. Geological Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.*

1. **Files**: each file is listed with its format, found from its content. A file that cannot
   be read is greyed and says why, e.g. *not a text file*, *not a table of soundings*, or what
   is wrong in it. A table whose layout is not recognised says *Table: assign the columns*:
   press **Assign Columns…**. It shows the first rows and proposes the columns from their
   names, in English or German (see
   [Tables of soundings](../formats/overview.md#table-of-sounding-layers)).
2. **Method**: TEM or VES. It is set from the file where the file says it; otherwise choose
   it, or type a word of your own.
3. **Positions**: **From the files** when the files hold coordinates. The line under it names
   their coordinate system, e.g. *Coordinates in EPSG:32611 - WGS 84 / UTM zone 11N*; when the
   files name none, choose it there. Positions that cannot be in that system (degrees under a
   system in metres, or the other way round) are refused here. When the soundings lie more
   than 50 km from every profile of the project, a warning line says how far. Files without
   coordinates (VES results usually) need **From a layer**: see
   [Positions from a point layer](#positions-from-a-point-layer).
4. **Ground elevation**: **From the files**, **From the layer's field**, or
   **None (elevation model, or the section's ground line)**: then the DEM of
   **Context Layers…** gives the height, else the profile's ground line, as for boreholes.
5. **Add to**: **New set**, or a set imported before with the same method. Adding to a set
   keeps its entry and settings, and your own style; the style the import made is renewed to
   cover the new values.
6. **Make a profile for each line in the files** (only shown when the files have line
   numbers): one new profile per line, along its soundings in their order along the line,
   following them to within 1 m. With **Ground elevation** from the files (or the layer's
   field), the soundings' elevations become the profile's station heights, so the section
   has a ground line without a DEM. Such a profile shows no station marks or
   numbers. A line with a single sounding gets no profile, and the result says so.
7. Soundings that are already in the project, or come twice in the files you chose (the same
   position within 1 cm and the same layers), get a tick box each: **Leave out N soundings
   that are already in the project** and **Leave out N soundings that come twice in these
   files**. Ticked, they are left out and counted; untick to import them as well. A box
   starts ticked only when every repeat it counts is exactly the same as the other sounding.
   When some are only nearly the same (layers within 1 %, as when a program rounds the
   values), the box reads **Leave out N soundings nearly the same as…** and starts unticked:
   every record is imported unless you tick it. Soundings are left out as repeats only while
   these boxes are ticked.
8. The box under it lists the files and soundings that will be left out, and why; the
   repeats are named in the tooltip of their tick box. The line at the bottom counts the
   soundings that will come in and the profiles that will be made. Press **Import**. A large
   survey shows the import's progress; **Cancel** stops it before anything is written.

The result shows in QGIS's message bar, e.g. *23 soundings on 3 lines imported. 1 file not
read: L2-40-3_Project59_SMOOTH_inv.xyz. 3 profiles made.* It also names the soundings left out
and why, says when not all of them lie within the search distance of a profile, and when
their elevations give profiles their ground line (see
[The ground line from soundings](#the-ground-line-from-soundings)). In a project without a
profile it ends with where the soundings are, e.g. *The soundings are on the map; they show on
any profile drawn within 25 m of them.* If the import fails, the dialog stays open with the
message. If it fails after the soundings were saved, the message says so and the dialog
closes: do not import the files again. The import is kept at once; the other fields of Context
Layers… still wait for **OK** or **Apply**.

**Import Soundings…** needs an open Groundwork project. Soundings show on a section only once
a profile passes near them: for VES without line numbers, draw one with
**Groundwork → New Profile…**.

**Names.** A file with one sounding gives the sounding the file's name (`SEV1.res` → SEV1).
Of several such files, the ending all their names share is dropped:
`L4-40-3_Project61_SMOOTH_inv.xyz` → L4-40-3_Project61. A file with several soundings keeps
the names inside the file. Two soundings with the same name are kept apart: both keep the
name, and the second gets the id "… (2)". The name the file itself gives is kept in the field
`name_in_file` of the soundings layer; use it as a label in QGIS if you need it.

### Positions from a point layer

VES result files rarely hold coordinates. Make a point layer first, with one point per
sounding and its name in a field: the field book's table through **Create points layer from
table**, as for [borehole collars](boreholes.md#into-qgis-step-by-step), or points you digitise.

1. In Import Soundings, choose **From a layer**.
2. **Point layer**: your layer. **Name field**: the field with the names. **Elevation
   field** (optional): the ground elevation of each point.
3. The table lists each sounding with the point it matched by name. Case, blanks and dashes
   do not count: `SEV-5` and `sev 5` both match SEV5. A sounding named after its file also
   matches the point its name starts with: L2-40-1_Project56 matches the point L2-40-1 (but
   SEV10 does not match SEV1).
4. Change a wrong match in the **Point** column. *Several points fit: choose one* means two
   points have that name; the list shows each with its coordinates. A sounding left at
   *No point: left out* is not imported; the result counts it and names up to three.

## The soundings entry

After the import the **Soundings** tab shows the new entry. You can also set one up by hand
with **Add**, for soundings you already have as a point layer and a table of layers.

![The Soundings tab of Context Layers with the imported Edwards entry; its fields are numbered 1 to 10](../../images/howto/context-layers-soundings.png)

*Data: U.S. Geological Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.*

| | Field in the dialog | What it is |
|---|---|---|
| ① | Soundings layer, Sounding id field, Sounding name field | the points and their id and name |
| ② | Ground elevation field | the height of each sounding's top (or None: the DEM or the ground line gives it) |
| ③ | Depth of investigation (DOI) field | optional; used for the fade, the tick and how deep the columns go |
| ④ | Layer table, and its sounding id, top depth and resistivity fields | one row per layer, depths in metres below the sounding's top |
| ⑤ | Method | TEM, VES, or a word you type; shown in tooltips and legends |
| ⑥ | Search distance for these soundings | see [The search distance](#the-search-distance) |
| ⑦ | Column width, Opacity, Layer text | how each column is drawn; see [Columns on the section](#columns-on-the-section) |
| ⑧ | Resistivity curve, **Curve Style…**, Curve track width | a step curve beside each column, its look and scale, and how wide its track is |
| ⑨ | Colours, **Soundings Style…** | see [Colours](#colours) |
| ⑩ | Draw the last layer down to | see [The last layer and the DOI](#the-last-layer-and-the-doi) |

**Remove** under the list removes the entry only; the layers stay in the project.

## The search distance

Each soundings entry has its own **Search distance for these soundings**. A profile shows the
soundings of the entry that lie this close to its line, measured square to the line. It is
set from the dialog's **Search distance from the line (m)** (for points and boreholes) when
the entry is made, and is independent from then on: a VES 80 m beside a line can be worth
showing where a borehole is not.

## Columns on the section

Each sounding stands as a column at its place along the line, its top at its ground
elevation, one box per layer. Move the mouse over a column to read the sounding, the method,
the layer under the mouse and its resistivity, e.g. *L4-40-3_Project61 (TEM), 7.22–11.54 m:
20.8 Ω·m, DOI 188.24 m, residual 0.12*.

![TEM line 4: six soundings as columns under their names, coloured by the layer table's style, on the ground line from their elevations](../../images/howto/soundings-section.jpg)

*The style's classes span the values of the whole survey; this line holds about one decade of
them, so its columns stay in the middle colours. Data: U.S. Geological Survey,
https://doi.org/10.5066/P9ZGZTA4, public domain.*

**On the Section** in the entry sets **Column width**, **Opacity**, **Layer text** (each
layer's resistivity written in its column) and **Resistivity curve** (a step curve beside
each column). **Curve track width** sets how wide the curve's track is (30 px unless you
change it): widen it to make the curve's swings larger. **Curve Style…** sets the curve's line and
fill and its scale: minimum, maximum, logarithmic or linear. Untick **Name above the
curve** there to leave out "Resistivity Ω·m" above each curve; the scale's two ends stay.

Every sounding is its own column, with its own name, readout and right-click menu. Columns
never overlap: each reaches at most half its width to either side, and at most half-way to
its neighbour.

- Two soundings a few centimetres apart (a repeat, or two soundings at one place) stand side
  by side as two half columns in one frame, with a line between them; each keeps its own
  layers and depth. In the picture at the top, the two soundings at 83 m.
- On a long line the columns get narrower. Touching columns get a line between them only
  while both are wide enough (a pair at the default width keeps it); zoomed out, a towed line
  reads as one band, framed along its outer edge.
- Zoomed out so far that a sounding has no pixel of its own, it is not drawn, and the line
  under the section counts them, e.g. *Zoomed out: 1 of 154 soundings share a pixel with a
  neighbour and are not drawn; zoom in to see each.*
- A name shows when half of it fits between its column and the next one, and only inside
  the frame: a name that would reach over a side of the section is left out, and under a low
  top it comes down just under the frame (on a section without a band or field-note lanes).
  Otherwise it is left out (two soundings at one
  place usually show none). The mouse still names each sounding.

### Colours

**Colours** chooses where a column's colours come from:

- **Scale of the section** (the default): the colour scale of this set's own fill when it is
  shown on the profile, else of the resistivity model shown topmost there. A column over an
  ERT model can then be compared by eye. When the profile shows neither, the QGIS style is
  used.
- **QGIS style**: the style of the layer table. **Soundings Style…** opens QGIS's own style
  editor on it. The import gives the table a graduated style on resistivity, with classes on
  a logarithmic scale over the range most values lie in; the first and the last class are
  open, so that a few extreme values take the end colours.

- **Own scale**: a colour scale of this entry's own, whatever the profile shows. The
  button beside it then reads **Colour Scale…**: choose a colour ramp, type the minimum and
  the maximum, logarithmic or linear; **Auto** takes the range most of the entry's
  resistivities lie in. Until you set one, the scale reaches over all of them.

A style set with **Soundings Style…** shows only where the QGIS style is used. Opened from
the viewer on a profile whose columns take the section's scale, the style window says so and
names the layer the colours come from.

Columns are always drawn over the models, the fill included. With **Scale of the section** a
column has the same colours as the fill around it (the fill is made from it), so it shows by
its outline; choose **QGIS style** to see the columns apart from their fill.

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
Right-click the section → **Show Hidden Soundings (n)** (or **Show Hidden Boreholes and
Soundings (n)** when boreholes are hidden too) brings them back.

The column's menu opens with the **Pan**, **Point** and **Note** tools.

## The ground line from soundings

A profile's ground line comes from the first of these it has:

1. station heights (a profile made for a line by the import, with elevations from the files
   or the layer's field, has them, copied from its soundings at import), or the elevation
   model of **Context Layers…** when **Topography** is set to **DEM**;
2. the elevation model, when the stations have no heights;
3. the top of a model with real elevations;
4. the elevations of the soundings near it (from the files or from the point layer's
   field): **Topography** then shows **Soundings**;
5. else the top of a local-height model, or a flat line: a
   [local section](#a-profile-without-heights).

On a profile made by the import with **Ground elevation** from the files or the layer's
field, the ground line is its station heights, copied from the soundings at import. There, and
wherever the ground does not come from the soundings (**Topography** does not show
**Soundings**), correcting a sounding's elevation later moves its column, not the ground
line.

![A profile drawn by hand along Edwards line 5, without stations or an elevation model: Topography shows Soundings, the ground line runs through the soundings' elevations, and the line under the section says it comes from 9 soundings](../../images/howto/soundings-ground.jpg)

*Data: U.S. Geological Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.*

The ground line from soundings runs through each sounding's elevation, straight between them
and level beyond the outermost. Where two soundings stand at the same distance along the line
(within 1 cm), the line takes their mean there; each column still starts at its own
elevation. Hidden soundings count too, so hiding one does not move the ground. The line under
the section says where the ground comes from, e.g. *Ground line from the elevations of 9
soundings (no elevation model or station heights).* Import Soundings… says so at the end of
its message: *Profiles without an elevation model or station heights take their ground line
from these soundings.*

Nothing of it is stored: remove the soundings, or empty their elevation field, and the
profile is local again. Add stations with heights or an elevation model for a surveyed
ground: they take over. Interpretation stored at elevations never moves by itself when the
ground line changes: see
[When the ground line changes](interpretation.md#when-the-ground-line-changes).

## Fill Between Soundings

Under the **Layers** list, press **Fill Between Soundings**. It shows while the profile shows
two or more soundings of a set and has no fill for them; when several sets qualify, it opens
a menu naming each, e.g. *TEM soundings* and *VES soundings*. A new layer, e.g.
*TEM soundings, filled*, is added to this profile's **Layers** list. It is drawn like a
resistivity model: colour scale, log scale, contours, opacity, smooth field, plates and 3D
all work as for a model.

You can also right-click a sounding column → **Fill Between Soundings**. In that menu the
entry is a tick: unticked without a fill (a click adds it), ticked while the fill is shown (a
click hides it; its layer stays in the list, unticked), unticked again while it is hidden (a
click shows it). With fewer than two soundings of the set on the profile no fill can be
added: the button does not show, and the menu entry is greyed with the reason in its
tooltip.

The fill invents the ground between the soundings. It is never added unless you ask for it,
and only on the profile where you ask:

- Each sounding fills the stretch half-way to its neighbours, its layers hung from its own
  top, so the fill and the columns agree. The outermost soundings reach a short way beyond
  themselves.
- **Fill gaps up to** (right-click the layer → **Display…**) limits how far apart two
  soundings may be and still be joined. **Auto** is three times the usual distance between
  the soundings of the profile. Farther apart, each keeps a short stretch and the gap stays
  empty.
- In **Display…** of a fill, **Draw as** offers plain **Cells** (a fill was never inverted)
  beside the smooth field and contours, **Interpolation** offers plain **Linear** beside the
  other methods (see [An interpolated field](#an-interpolated-field)), and the **Depth of
  Investigation** group, above **Contours**, holds **Fade below the depth of investigation**.
- It follows the soundings: a new import, another search distance or a sounding hidden in
  the section changes it at once.
- **Dataset info…** on the layer names the set, the method, how many soundings feed it and
  the gap limit in use.
- When **Apply Style to All Sections** gives a fill's look to other fills, each keeps its own
  **Fill gaps up to**. See [The same fill on every profile](#the-same-fill-on-every-profile).
- **Remove from Profile…** removes the fill only. The soundings stay.

A fill already on a profile stays in the list when it cannot be made, and says why: fewer than
two soundings of the set on the profile, the soundings no longer in the project, no usable
layers, or a layer that could not be read (see the message log).

### An interpolated field

The blocks of a fill show each sounding as it is. For a line of many soundings close
together (a towed survey), the fill can also be drawn as a field interpolated between the
soundings:

1. Right-click the fill in the **Layers** list → **Display…**.
2. Set **Draw as** to **Smooth colour field** (or one of the choices with contours).
3. Choose the **Interpolation**: **Nearest neighbour**, **Inverse distance**, **Spline** or
   **Ordinary kriging**, with the same settings as for a model (see
   [Interpolation](section-panel.md#interpolation)).

![TEM line 4 at Edwards: the fill drawn as a smooth field interpolated by kriging, the layers running from sounding to sounding below the ground line](../../images/howto/soundings-interpolated.jpg)

*The fill of the picture above as a field interpolated by kriging. Data: U.S. Geological
Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.*

- The methods work on the soundings themselves: every sounding is sampled down its layers at
  its own place on the line. The field passes through the soundings and is interpolated
  between them.
- It is interpolated along the depth below the ground, so layers follow the ground from one
  sounding to the next instead of being cut by a slope.
- **Anisotropy** on **Automatic** is the usual distance between the soundings over the usual
  step down a sounding, so that a neighbouring sounding counts as much as the layers above
  and below. Type a larger value to follow the layers farther along the line, a smaller one
  to keep each sounding more to itself.
- Where the field is drawn does not change: **Fill gaps up to** still keeps soundings far
  apart from being joined, and nothing is drawn below a sounding's last layer. The fade
  below the depth of investigation runs from sounding to sounding as well.
- **Linear** keeps the blocks, softened at the layer boundaries only. **Cells** draws the
  blocks as they are.

An interpolated field invents more of the ground than the blocks do. The columns of the
soundings stay drawn over it, so what was measured stays visible.

### The same fill on every profile

A survey of many lines needs the fill on each of them. Set one up the way you want it
(colours, **Draw as**, **Interpolation**, columns or not), then right-click it in the
**Layers** list → **Apply Style to All Sections**.

- The other fills of the project get this look.
- When other profiles show these soundings but have no fill yet, you are asked first: **Add
  Fills and Apply** adds the fill on each of them with this look, **Existing Fills Only**
  styles only the fills there are, **Cancel** does nothing.
- **Ctrl+Z** in the panel takes the look back. An added fill stays; **Remove from
  Profile…** on it takes it away.
- **Show in 3D…** lists a profile's fill once the profile has one, so after this every line
  can stand in 3D with its interpolated field.

### The fill alone, without the columns

On a line of many soundings the columns cover the field. In **Display…** of the fill, untick
**Draw as columns over the fill** beside **Soundings**. The profile then shows the fill alone, without
the columns, names and curves of these soundings.

- The fill is still made from the soundings; nothing is removed from the project.
- It applies to this profile and to plates made from it. On other profiles, such as an ERT
  line the soundings stand on, they stay columns.
- The borehole viewer still lists the soundings.
- Untick the fill in the **Layers** list and the columns are back.

## In the borehole viewer

**Groundwork → Show Borehole Viewer**, or click a sounding column in the section: the
viewer opens with the profile's soundings beside its boreholes, with the ground line. Its
title names what it shows, e.g. *Soundings – TEM line 4*. It first opens at two thirds of the
screen.

![The borehole viewer on TEM line 4 in even spacing: each sounding's column with its name and elevation, and beside it its resistivity as a step curve on a logarithmic scale](../../images/howto/soundings-viewer.png)

*Data: U.S. Geological Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.*

- **Show › Soundings** switches them on and off; **Show › Hidden soundings** (**Hidden
  boreholes and soundings** when the profile has both) the ones hidden in the section, which
  are drawn faded, as hidden boreholes are.
- Tick **Resistivity Ω·m** under **Curves** for each sounding's resistivity as a step curve,
  logarithmic by default. **Curve Style…** styles it like any curve. As for boreholes, what
  you tick here is drawn on the section too. After such a change the view fits again, unless
  you zoomed or panned it since the last **Fit**.
- On a profile with soundings only, the style button reads **Soundings Style…**. For an
  entry with Colours **Own scale** it opens that entry's colour scale.
- **Labels** chooses what a column's label says: its name, the elevation of its top, its
  distance along the line and offset from it. The section labels the same way, in one line
  (e.g. "L5-40-4 · 288 m, −9 m"); with nothing ticked, columns have no label.
- **Curve track** under "On the section" is the width of a curve's track there; in the
  viewer a track is twice as wide.
- Names that do not fit side by side stand in two rows; a name that still finds no room is
  named under the view. At true distance, columns that overlap are said under the view:
  *Columns overlap at true distance: choose Spacing › Even.*
- With more than 60 soundings on the profile (a towed line), the viewer shows those in view of
  the section and says so under the view, e.g. *Showing the 25 soundings in view of the
  section (312 on this profile).* Pan or zoom the section to see others.
- On a profile without heights the soundings are drawn on a depth axis (**Axis** shows
  **Depth**); choose **Elevation** there for that profile if you want it.

## In the 3D view and on plates

- **Show in 3D…** offers the soundings of each profile beside its boreholes (**Soundings**, or
  **Boreholes and Soundings**). They stand as columns at their map position, in the same
  colours as on the section. A fill is offered among the profile's models.
- Plates draw the columns and the fill as the section does. The legend names the method, e.g.
  *TEM soundings · Resistivity (Ω·m)*, with the open first and last classes as, e.g.,
  *below 0.562* and *above 178*. Columns coloured by a model on the plate get the row
  *TEM soundings · coloured as the model (Ω·m)*. The title block's method names TEM or VES.
  A plate without boreholes or soundings has no column legend.

## A profile without heights

A profile without station heights, an elevation model, a model with real elevations or
soundings with elevations near it is a
[local section](../troubleshooting.md#local-sections-no-heights). Boreholes are not shown on
it, but soundings are: they hang from the flat line by their depths, so a handful of VES
without a DEM still makes a section. Such a profile has no place in 3D until it has a
[reference height](reference-height.md).

## Try it: the Edwards demo

1. Unzip `groundwork_geophysics-demo-edwards-<version>.zip` into a folder of its own and open
   `edwards_project.qgz`: 23 TEM soundings on three lines and four ERT lines of the U.S.
   Geological Survey at Edwards Air Force Research Laboratory, California.
2. **Groundwork → Show Section Panel** opens **ERT line 2**: three soundings stand on the
   resistivity model in its colours, resistive at depth in the west, conductive in the east.
3. The **Layers** list holds two models of this line: the preliminary one of the data
   release, and one re-inverted from the release's raw readings with pyGIMLi (not a U.S.
   Geological Survey model). Untick one to see the other.
4. Open **TEM line 4**: the same soundings on their own profile, with **Fill Between
   Soundings** and the ground line from their elevations.
5. **ERT line 5** shows where two methods disagree. The preliminary model holds no value
   below 10 Ω·m, and the three 20 m loop soundings in the east show less than 1 Ω·m below
   about 40 m, which neither model of that line does. Groundwork shows the files as they are.
6. To try the import yourself, start a new project and pick the files in `data/tem/` in
   **Context Layers… → Soundings → Import Soundings…**. One of them is not read; the dialog
   says which and why.

Sources and licences are in `ATTRIBUTION.md` beside the project. Data: U.S. Geological
Survey, https://doi.org/10.5066/P9ZGZTA4, public domain.

## What is covered

Groundwork reads these files itself. Anything else is refused with a message that names the
file and says why; it never guesses a layout. The details are in
[Methods and formats](../formats/overview.md#files-you-import-as-soundings).

| Format | Covered |
|---|---|
| Aarhus Workbench / SPIA model, `.xyz` or `.inv` | The whole survey in one file, or one sounding per file; the comma-separated twin of the export too |
| IPI2Win result, `.res` | One VES per file. Written and checked against one real set of files |
| IX1D model, `.MDL` | One sounding per file. Written from the program's manual; no real file was at hand to check it |
| A table | Your columns assigned: one row per sounding, or one row per layer |

Not handled yet: airborne surveys (flight lines, flight height); measured data such as
apparent resistivity curves or decay curves; induced polarisation. Groundwork does no
inversion: it shows the models your software made.

Of two soundings at the same distance along a profile (within 1 cm), the fill uses the one
nearer to the line; both are still drawn as columns.

If soundings do not show, see [Troubleshooting](../troubleshooting.md#when-soundings-dont-show).
