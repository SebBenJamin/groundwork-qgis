# The section panel

How to open a profile's section under the map, move around in it, read values and choose
how each model is drawn.

**Groundwork → Show Section Panel** opens the panel under the map. It shows one profile at a
time: its models, the ground line, the boreholes and points near the line, the geology strips,
crossing lines and your interpretation.

![The section panel with the Gülpe demo's Transect 3: resistivity model, cores and two geology strips](../../images/section.png)

## Opening a profile

- Choose it in the **Profile** list, or
- click the button next to the list (**Pick Profile on Map**), then click the profile's line
  on the map. On the swath of an [array radar](array-radar.md#section-and-map) the click also shows
  the channel that ran nearest to it. **Esc** ends picking.

- The arrows on either side of the list, or **Page Up** / **Page Down** while the panel has
  the focus, step to the previous or next profile in the list.

Right-click the **Profile** list for **Profile Properties…** and **Delete Profile…** (see
[Projects and profiles](projects-and-profiles.md)).

The first time a profile's models are read, the panel says so ("Reading Line 7 (2 of 4)…")
and draws the profile when they are in; QGIS stays usable meanwhile, and its status bar shows
the progress with a cancel button. After that the models are remembered beside the project
and open at once. Crossing profiles show their tie at once and its column when they are read.

A smooth field with a slow interpolation (kriging on a long line of soundings) is made when
its profile is first drawn; the panel says "Interpolating <name>…" under the section until it
is there, and QGIS stays usable.

A strip from a web layer (a survey's live geology) is fetched in the background the first
time, and the section is drawn again with it; afterwards it is remembered per profile.
Right-click the **Profile** list → **Refresh Web Layers** to fetch the strips again, e.g. after
the service has changed.

## The section as a picture

The picture button at the right end of the panel's top row copies the section, as shown, to
the clipboard (**Copy Section Image**) or saves it as a PNG file (**Save Section Image…**):
for an e-mail or a quick report. For a printed, scaled section use a
[plate](plates.md).

## Moving around

- Drag to pan, turn the wheel to zoom; in the drawing tools, drag with the middle mouse button.
- **Zoom Full** shows the whole section.
- **Vertical exaggeration**: **Auto** fills the panel; type a number, for example 2 ×, to keep
  it.

## Section and map, linked

- **Zoom Map to Profile** (the magnifier next to the **Profile** list, also in its right-click
  menu) zooms the map to the open profile's line and flashes it.
- Moving the mouse over the section moves a marker along the profile on the map. On a profile
  with the channels of an [array radar](array-radar.md#section-and-map) the marker lies where the
  shown channel ran, and a line in QGIS's selection colour marks that channel's way.
- With **Pick Profile on Map** on, moving the mouse near the open profile on the map moves a red
  dashed guide line through the section.
- In the [3D view](3d-view.md#pointing-in-3d-shows-the-place-in-the-section), pointing at a
  curtain moves the section's cursor too.

## Reading values

The line under the section reads out where the mouse is, for example:

`s = 123.4 m · z = 61.2 m · depth = 3.8 m · X 432105.2 Y 5851234.9 · P1 model: 27.3 Ω·m`

- **s** is the distance along the profile, **z** the elevation, **depth** the depth below the
  ground line;
- every model under the mouse gives its value. It is the model's own cell value, however the
  model is drawn;
- "beyond stations" means the mouse is past the first or last electrode or geophone.

With **Pan**, click a borehole column to open it in the [borehole viewer](boreholes.md), or
click an interpretation piece for its attributes. Where both lie under the mouse, the details
show with an **Open in borehole viewer** link.

## The ground line: Topography

**Topography** chooses the surface the depth models hang from:

- **Stations**: the heights of the electrodes or geophones;
- **DEM**: the elevation model chosen in **Context Layers… → Band and DEM**;
- **Model top** shows (and cannot be chosen) when the ground is the top edge of the first model
  with real elevations;
- **Soundings** shows (and cannot be chosen) when the ground is the line through the
  elevations of the profile's soundings; see
  [Soundings](soundings.md#the-ground-line-from-soundings);
- **Local** shows (and cannot be chosen) when the profile has no heights at all: the section is
  drawn in depth below its surface. **Reference Height…** next to it lifts it to real heights;
  see [Reference height](reference-height.md).

## The layer list

On the right, **Layers** lists the models on the profile, the top one drawn on top. For each:

- the tick shows or hides it;
- the slider sets its opacity;
- the colour button opens **Display…**.

To change the drawing order, drag a row by the grip at its left end: a line shows where it will
land. Or right-click it for **Move to Top**, **Move Up**, **Move Down** or **Move to Bottom**.

With no model on the profile but boreholes or soundings shown, the list says *No datasets on
this profile yet: add one with Groundwork › Add Data… The soundings and boreholes shown here
come from Context Layers.* Under the list,
**Fill Between Soundings** shows while the profile shows two or more soundings of a set
without a fill (see [Soundings](soundings.md#fill-between-soundings)).

### The right-click menu

Right-click a layer. Entries that do not fit it are left out or greyed out.

| Entry | What it does | When it is there |
|---|---|---|
| **Install segyio…** | installs the library the file needs to be read | SEG-Y layers, while the library is missing |
| **Locate File…** | points the layer at its file where it lies now; display and placement stay (see [Projects and profiles](projects-and-profiles.md)) | the file is not found |
| **Display…** | colours and how the layer is drawn (see [below](#how-a-model-is-drawn)) | always |
| **Misfit summary…** | a histogram of the misfit per reading and its RMS | readings with calculated values (see [Resistivity and IP](ert-ip.md#readings-and-misfit)) |
| **Dataset info…** | where the data come from, and what the file says (see [Dataset info](dataset-info.md)) | always |
| **Show Channels as Separate Layers** | one row per channel instead of one for the swath | channels of an [array radar](array-radar.md#step-through-the-channels) |
| **Move to Top**, **Move Up**, **Move Down**, **Move to Bottom** | change the drawing order | two or more rows |
| **Apply to Other Profiles** | gives one setting to profiles you tick: **Display…**, **Velocity…**, **Time Zero Source…** or **Shown Channel…** (see [Array radar](array-radar.md#the-same-setting-for-many-profiles)) | radargrams |
| **Apply Style to All Sections** | gives this look to all other layers of the same method and unit | all but radargrams |
| **Remove from Profile…** | takes the layer off the profile after a question; the file stays where it is. For a channel of a swath it names the channel, such as **Remove Channel 4 from Profile…** | always |

A model's look (colours and their range, display, contours, interpolation, coverage fade,
opacity, shown or hidden) is saved with the QGIS project and is there again when you open it.

**Apply Style to All Sections** gives every other model of the same method, on every profile,
this model's look: an ERT model's style goes to the other ERT models only, never to a refraction
model, and only to models in the same unit. Whether each model is shown stays as it is. With
one colour range on every line, the same colour means the same value everywhere. **Ctrl+Z** in
the panel takes it back in one step. A soundings fill keeps its own **Fill gaps up to**.

## How a model is drawn

![Transect 3 of the Gülpe demo twice: drawn as cells, and as a smooth field with contour lines, faded where the coverage is low](../../images/howto/display-modes.png)

**Display…** holds everything about one model's look:

![The Display dialog of a Gülpe model: colour ramp and range, Draw as, contours and coverage fade; its parts are numbered 1 to 4](../../images/howto/display.png)

- ① **Colour scale**: **Colour ramp** (QGIS's ramps and your own), **Minimum** and **Maximum**,
  **Logarithmic**. **Auto** sets the 2nd to 98th percentile of the values.
- ② **Draw as**:
   - **Cells (as inverted)**;
   - **Smooth colour field**: blended over the cells, up to the ground line, never outside the
     model;
   - **Contours**, with labels on the lines;
   - **Smooth field + contours**.
- **Grid cell** of the smooth field: automatic, or your own size in metres. The grid has at
  most 250 000 points: on a long model a smaller cell is drawn coarser, and the line under
  Grid cell says at which size. Zoomed in, the colours run smoothly between the points.
- **Interpolation**: how the smooth field and the contours are made from the model's cells
  (see [Interpolation](#interpolation) below).
- ③ **Contours**: automatic steps (1-2-5 per decade on a logarithmic scale), your own
  **Spacing**, or your own **Major levels** and **Minor levels**.
- ④ **Coverage**: **Fade where coverage is low**, **Below** a threshold you set; **Fade** or
  **Blank**. It needs a model file that carries coverage or sensitivity (BERT/pyGIMLi
  coverage, ResIPy sensitivity, Refrapy ray coverage).
- **Show**, for measured data (BERT/pyGIMLi data files, R2/ResIPy misfit): **Measured apparent
  resistivity**, **Calculated apparent resistivity (model response)** or **Misfit**, drawn as
  **Points (one per reading)**.

### Interpolation

The smooth field and the contours are made on a fine grid over the model. **Interpolation**
chooses how each point of that grid gets its value from the model's cells:

| Method | What it does | Good for |
|---|---|---|
| **Linear (mesh)** (the default) | Blends the cells' values across the inversion's own mesh. | Showing the model as inverted, with nothing added. |
| **Nearest neighbour** | Each point takes the value of the nearest cell. | Seeing the cells' own values, without blending. |
| **Inverse distance** | Averages the nearby cells, nearer ones counting more (**Power**, 2 is usual; **Neighbours**, how many cells). | A quick, gentle smoothing. |
| **Spline** | A smooth surface through the cells' values (**Kernel**; **Smoothing** 0 passes exactly through them, more smooths). | Smooth fields from few or uneven cells. |
| **Ordinary kriging** | Weights the nearby cells by how values vary with distance in this model (its variogram). | Fields that respect the model's own structure, as geostatistics does it. |

For **Ordinary kriging**:

- **Variogram**: spherical, exponential or Gaussian.
- **Fit to the data** (on by default) fits **Range**, **Sill** and **Nugget** to the model; untick
  it to type your own. **Fit Now** shows the fit and puts it into the three fields.
- **Neighbours**: how many cells each point is computed from (16 by default).

**Anisotropy** (all but linear) is how much further values stay alike along the line than in
depth. Layered ground has values that change faster with depth, so a larger anisotropy
interpolates along the layers. **Automatic** uses the cells' own width over height; for
kriging it is read from the model's variogram along and across the line.

Whatever the method, the field stays inside the model: nothing past its outline, above the
ground or into cells without a value, and the coverage fade still applies. On a logarithmic
scale the methods work on the logarithm of the values, as the linear one does. When a method
cannot be used on a model (kriging on values that do not vary, for example), the field is drawn
linearly and the **Log Messages** panel (Groundwork tab) says why. Kriging and spline take a few
seconds on large models.

For a fill between soundings the methods work on the soundings instead of cells; see
[An interpolated field](soundings.md#an-interpolated-field).

The setting is part of the model's look: the 3D view's smooth clouds and section pictures and
the plates use it too.

## Boreholes on the section

Boreholes within the **Search distance from the line** (**Context Layers…**) stand as columns
at their place along the profile. Right-click a column for **Hide in Section**: it is left out of
this profile's section and its plates, and stays in the borehole viewer. Right-click elsewhere
for **Show Hidden Boreholes** to get them back.

How the columns, their layer text and curves look is set in the
[borehole viewer](boreholes.md#styling); the section follows.

## What else is on the section

- **Points near the line**, **crossing lines**, **geology strips** and **ties with other
  profiles**: see [Geology, crossing lines and ties](context.md).
- **Field notes** along the top: see [Field notes](field-notes.md).
- **Interpretation** and its tools in the row above: see [Interpretation](interpretation.md).
- The **3D** button: see [Looking at one profile](3d-view.md#looking-at-one-profile).
