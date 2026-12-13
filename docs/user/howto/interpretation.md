# Interpretation

How to draw layer boundaries, bodies and picks on a section, name them, keep versions and
take them to the map, to 3D and to other programs.

Everything you draw is GIS data from the first click: each point gets its real easting,
northing and elevation along the profile, also where the profile bends. It is kept in your
Groundwork file and shows on the map, on plates and in the 3D view.

Interpretation belongs to one profile. A piece you draw on one profile never joins a feature
on another one.

![Transect 3 of the Gülpe demo in the section panel: the drawing tools in the row above the section, and a dashed polygon named A around a high-resistivity body](../../images/howto/interpretation.png)

## Drawing

The tools sit in a row above the section:

| Tool | What it draws |
|---|---|
| **Pan** | nothing: move and zoom the section, click for details |
| **Line** | a layer boundary, a fault, a water table |
| **Polygon** | a body, an anomaly, a zone you don't trust |
| **Point** | a pick, a depth |
| **Edit** | changes what is drawn (see [Editing](#editing)) |
| **Note** | a [field note](field-notes.md) |
| **Snap** | on or off (see [Snapping](#snapping)) |
| **Undo**, **Redo** | every drawing and editing step |

1. Choose **Line**, **Polygon** or **Point**.
2. Click to add points. **Backspace** takes the last one back.
3. **Right-click**, double-click or press **Enter** to finish. A point is finished with its
   one click.
4. The **Interpretation** form asks for:
   - **Type**: any text, for example *clay* or *conductive body*. The list suggests the types
     already used.
   - **Name**: any text, for example *Clay A*. It is drawn as the label on the section. You
     are told if another feature on the profile has the same name, but it is allowed.
   - **Confidence**: certain, probable or uncertain, or nothing.
   - **Note**.

   Every field may stay empty: draw first, decide later.

While you draw:

- drag with the **middle mouse button** to pan, also in the middle of a shape; the wheel zooms;
- **Esc** clears what you started; a second **Esc** goes back to **Pan**;
- a point above the ground line is put down on the ground.

The first piece you draw on a profile adds the interpretation layers to the project (see
[On the map and in 3D](#on-the-map-and-in-3d)). If they are missing when the project is opened
(removed, or saved without them), they are added again; untick them to hide them.

### Snapping

With **Snap** on (the default), a point you click or drag snaps to the first of these within
reach:

1. the points of anything already drawn on the profile;
2. the layer boundaries of the boreholes on the section;
3. the edge of the coverage fade, when the model's [display](section-panel.md#how-a-model-is-drawn)
   fades low coverage;
4. the ground line.

## Editing

Choose **Edit**:

- click a piece to select it: every point of it gets a square handle, in the colour and size
  of QGIS's digitizing settings (**Settings → Options → Digitizing**), and the point you last
  clicked is filled;
- drag one of its points to move it;
- click an edge of the selected piece to add a point there, and drag it;
- drag inside a polygon, or **Shift**-drag a line, to move the whole piece;
- **Delete** removes the selected point, or the whole piece after asking;
- double-click opens the form with its type, name, confidence and note;
- **Esc** deselects, a second **Esc** goes back to **Pan**.

Right-click a piece for more:

- **Attributes…**: the form.
- **Move piece to**: another feature of the profile, or **New feature**, which splits the
  piece off with the same type, confidence and note and no name.
- **Merge this feature into**: all pieces of this feature join another one.
- **Delete piece**.

A feature can have several pieces: a clay layer cut in two by a channel is one feature with
two polygons. **Undo** and **Redo** cover every step while the profile is open.

## Types

**Interpretation → Types…** lists the types in use with how many features have each.
**Rename…** changes a type in every feature of the version you work on. Giving it the name of
another type (in any spelling of upper and lower case) merges the two.

## Versions

Before a report, keep what you have, and carry on working:

- **Interpretation → Freeze…** keeps the current interpretation as a named version, for
  example *Report 1*. A frozen version cannot be changed, and the steps before it can no
  longer be undone.
- The **Version** list at the end of the row shows a frozen version. Its box is tinted and
  the drawing tools are off while you look at it (their tooltips say why). Choose
  **Current** to go back.
- **Interpretation → Start from This Version** makes the frozen version you are looking at
  the current one. It offers to freeze your present work first.
- **Interpretation → Compare With** draws a frozen version faintly behind the current one.

## When the ground line changes

The interpretation is stored at elevations. When the ground line under a profile changes
(station heights corrected, an elevation model replaced, or, where the ground comes from the
soundings (**Topography** shows **Soundings**), a sounding's elevation corrected or soundings
imported again or removed), nothing moves by itself. When the new ground line
differs by more than 5 cm from the one the interpretation was drawn on, anywhere along the
stretch it covers, the line under the section says so, e.g. *The ground line changed since
this interpretation was drawn (by up to 2 m).*

Example: on a profile whose ground comes from its soundings, a sounding's elevation is
corrected from 213 m to 215 m. Its column moves up 2 m
with the ground. A pick drawn at its clay top, at 205 m, stays at 205 m and now sits 2 m
inside the clay. Only you know whether the pick marked something in the sounding (it should
follow) or a surveyed level (it should stay):

- **Interpretation → Follow the New Ground Line** moves every piece of the profile so that it
  keeps its depth below the ground: the pick goes to 207 m. The message bar says, e.g.,
  *1 interpretation piece moved with the ground line (by up to 2 m).*
- **Interpretation → Keep Elevations** leaves every piece where it is and takes the new ground
  line as the one the interpretation hangs on: *The interpretation keeps its elevations.*

On a profile made by Import Soundings… with **Ground elevation** from the files or the
layer's field, the ground line is its station heights, copied from the soundings at import.
There, and wherever the ground does not come from the soundings (**Topography** does not show
**Soundings**), correcting a sounding's elevation later moves its column, not the ground
line: no note appears and nothing needs deciding.

Both are greyed while the ground line has not changed. Each is one step: **Ctrl+Z** undoes it.
Frozen versions never change.

If you start to draw or edit while the ground line has changed, the panel asks first:
**Follow the New Ground Line**, **Keep Elevations** or **Cancel** (nothing is drawn or
changed). A Line, Polygon, Point or Edit tool that is in use when the ground line changes
stops, and the message bar says: *The ground line changed: choose Follow the New Ground Line
or Keep Elevations in the Interpretation menu before drawing on.* Deleting a piece asks
nothing.

More rules:

- Interpretation drawn while a profile has no heights moves onto the ground by itself the
  first time the profile gets heights, each piece once, onto the ground the profile has then
  (*Interpretation on … moved onto the real surface: 1 piece*). Interpretation stored at
  elevations never moves by itself.
- On a profile that has lost its heights, a piece stored at elevations cannot be edited: it
  keeps the elevations it was drawn at until the profile has heights again.
- **Reference Height…** moves only what was drawn on the profile while it had no heights;
  interpretation stored at elevations keeps them. **Ctrl+Z** undoes it exactly.
- Moving a profile's line to surveyed points
  ([Profile Properties…](placement.md#adding-surveyed-positions-later)), also when the new
  line is longer, shorter or runs the other way, keeps the interpretation and the ground line
  it hangs on together. Pieces that do not lie along the new line are deleted, and pieces
  reaching past it are cut to it, only after the confirmation has said how many; frozen
  versions are not cut.
- **Freeze…** keeps the ground line a version's interpretation hangs on, and which of its
  pieces were drawn without heights; **Start from This Version** brings both back.
- When a step cannot be saved (a file that cannot be written), nothing changes and the
  message bar warns. If an undo or redo failed, the undo history starts afresh. If the
  interpretation was saved but its layers on the map could not be updated, the message bar
  says so; nothing is lost.

Limits:

- A version frozen with an earlier version of the plugin takes the profile's present ground
  line when you start from it. Restored on a profile that has no heights, its pieces are
  treated as drawn in depth, and settle onto the ground when the profile gets heights.
- After a profile's line was moved, a version frozen before the move comes back at the old
  line's distances.

## Details on a click

With **Pan**, click a piece for all its attributes, including [your own fields](#your-own-fields).
A piece drawn on a channel of an array radar also says which, such as *Drawn on: Channel 4*.
Where a borehole column lies under it too, the details offer **Open in borehole viewer**.

## On the map and in 3D

The project's Groundwork group gets a group **Interpretation** with:

| Layer | What it holds |
|---|---|
| **Interpretation features (attributes)** | one row per feature: type, name, confidence, note and your own fields |
| **Interpretation polygons (3D)**, **lines (3D)**, **points (3D)** | the pieces, in real coordinates with elevation |
| **Interpretation footprints** | where each piece lies along the profile on the map, labelled with its name |

The 3D and footprint layers are made from what you draw and are rebuilt after every change:
edit on the section, not in these layers.

A piece drawn on a channel of an array radar lies beside the profile line, where that channel
ran, and is paler in the section while another channel is shown; see
[Interpret on a channel](array-radar.md#interpret-on-a-channel).

### Style

Each feature has its own legend entry and colour. Confidence is the line style: solid for
certain, dashed for probable, dotted for uncertain. The section draws with the layers' QGIS
style, so restyle a layer in **Layer Properties → Symbology** and the section follows at once.
In the [3D view](3d-view.md#stations-and-the-interpretation-in-3d) the pieces take the same
colours and outlines.

To hide pieces without deleting them, untick their layer, the **Interpretation** group or a
single legend entry (one feature) in QGIS's **Layers** panel: the section leaves them out at
once, as the map does, and they can no longer be clicked, selected or snapped to. The line
under the section counts them, e.g. *3 interpretation pieces hidden by layer visibility*. Tick
them again to bring them back; nothing is deleted. A piece you draw while its layer or legend
entry is unticked is saved, and the panel says *Saved, but hidden: …* with what to tick. A
frozen version you look at or compare with is not affected.

### Your own fields

Open the attribute table of **Interpretation features (attributes)** and add a field, for
example *drill target*. Fill it in the attribute table or with the field calculator. The 3D
layers and the details on a click show it.

### Where profiles cross

Where another profile crosses, its interpretation shows at the crossing, with its name:
polygons as see-through bars, lines as ticks, points as diamonds.

## Export

**Interpretation → Export…** writes the pieces in 3D:

- in **Edit** with a piece selected, the pieces of that feature;
- otherwise every feature of the version shown.

**GeoPackage** (`.gpkg`) gets one layer each for lines, polygons and points, with the
attributes. **DXF** (`.dxf`) puts every piece on a layer named after its feature, for example
*A - resistive body*; DXF layer names are plain ASCII, so ä, ö, ü and ß become ae, oe, ue and
ss.

A piece drawn on a channel of an array radar has the channel in the column **channel**, as
its row in the section names it, with the radargram's name (*Channel 4, LA040034*). The
plugin's own layers **Interpretation polygons / lines / points (3D)** and the footprints get
this column too, once a piece of the project belongs to a channel.

A local section (a profile without heights) has no real elevations, so it is left out of the
export, and the note says how many pieces are left out with it. Give it a
[reference height](reference-height.md) first.

## Try it

In the Gülpe demo, open **Transect 3**:

1. Choose **Polygon** and draw around the high-resistivity body between about 117 and 142 m
   (red). Call the type *resistive body* and the name *A*.
2. Choose **Edit**, drag one corner, then press **Undo**.
3. **Interpretation → Freeze…** and call it *Test*. Move a corner again.
4. **Interpretation → Compare With → Test**: the old shape shows faintly behind.
5. Look at the map: the footprint along the transect is labelled *A*.
