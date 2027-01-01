# Reflection sections

A processed seismic reflection section (a stack or a migrated section) comes in from its
SEG-Y file and stands on its profile in depth, next to the ground line, boreholes, resistivity
models and crossing lines. You pick horizons on it with the same tools as on any other section.

![Line VD-P760057 of the Vaud demo: a stack 8.5 km long, from its top at the 500 m datum down to almost 10 km below sea level, with the ground line just above its top and the crossing line VD-P760068](../../images/howto/reflection-section.jpg)

*The Vaud demo, line VD-P760057. Data: Federal Office of Topography swisstopo.*

## Add a SEG-Y section

**Groundwork → Add Data…** and choose the `.sgy` or `.segy` file. The dialog reads the file's
headers and shows the **SEG-Y Section** part; **Method** proposes **Seismic reflection**.

![The Add Data dialog with a SEG-Y stack chosen; its parts are numbered 1 to 6](../../images/howto/reflection-add-data.png)

| | Part | What you check |
|---|---|---|
| ① | [Samples are](#time-or-depth) | Time or depth, and the sample step read from the file |
| ② | [Velocity](#depth-needs-a-velocity) | The velocity, or a velocity function, that turns time into depth |
| ③ | [Time zero is](#where-time-zero-lies) | Where time zero lies: on the ground line, or at a fixed height |
| ④ | [Traces are placed by](#where-the-traces-lie) | The positions in the file, a trace spacing, or a coordinate file |
| ⑤ | [Where the Line Runs](add-data.md#where-the-line-runs) | Which profile the section belongs to, or where a new one is |
| ⑥ | [The check result](add-data.md#the-check-result) | Traces, samples, time range and depth reached, and any warnings |

*Data: Federal Office of Topography swisstopo.*

1. Check ① and ②: a time section needs a velocity. The field is empty unless the file's text
   header states one; Groundwork never assumes a velocity.
2. Under ③ say where time zero lies. The first time, it is **At a fixed height** with the
   height empty: type the datum from the processing report, the usual case for a processed
   land line.
3. Under ④ choose how the traces are placed. Files with positions in their headers propose
   them. Some files keep distances along the line in their coordinate fields instead of map
   coordinates: the dialog then proposes **Trace spacing** and says so.
4. Under ⑤ choose the profile, or **The file's own coordinates** for a new one along the
   traces. Read ⑥, then press **Add**.

**Text Header…** shows the 40 lines of text at the start of the file: the processing steps,
the datum and often the velocity are written there.

### Time or depth

- **Time** (the usual case): the samples are two-way time. The **Sample step** is in ms.
- **Depth**: a depth-migrated or depth-converted section. The sample step is in metres and no
  velocity is needed. Check the step: many files have no field for metres, so the number may
  need correcting. Radar exported as SEG-Y is added with **Method: GPR** instead
  ([SEG-Y radargrams](gpr.md#seg-y-radargrams)).

### Where the traces lie

- **Positions in the file**: the trace headers hold map coordinates. **Position fields**
  lists the header fields whose positions change along the line (CDP, source, receiver), with
  the first and last position, so you can see which one is right. Choose their **CRS**.
  A new profile follows the traces as a line with bends, the way the processed line runs.
- **Trace spacing**: no coordinates; type the distance between two traces. See
  [Files without positions](#files-without-positions).
- **A coordinate file**: a text table beside the SEG-Y with a trace or CDP number, easting and
  northing per row. Choose the file and the three columns. Traces between listed numbers are
  placed evenly between them.

A file that looks like unstacked records (shot or CDP gathers) gets a warning: Groundwork
shows processed sections. A 3D volume is named as such and not added.

## Depth needs a velocity

Groundwork draws the section in depth. A time section is turned into depth with **one
velocity** for the whole section, or with **one velocity function**: a short table of two-way
time against velocity (typed, or pasted with Ctrl+V). **Velocities are** says how the table
is read: **Average**, **Interval** or **RMS (stacking)**. Stacking velocities are RMS
velocities: choose **RMS (stacking)** for them. Choose **Average** only when the sheet says
average, as the demo's sheet does ("V. MOY."). The same velocity is used along the whole line.

What this means for accuracy:

- On a shallow line, one velocity is usually close enough.
- The error grows with depth. A velocity 10 % too low puts every reflector 10 % too shallow:
  5 m at 50 m depth, 300 m at 3 km.
- A plate always states the velocity used, in the line under the section, for example
  *depth from v = 2500 m/s below the ground* or *depth from a velocity function (3199–5387
  m/s, average) below 500 m*. A reader of the plate can judge the depth from it.

You can change the velocity, the sample step and where time zero lies later in
[Dataset info](dataset-info.md). The picture moves; nothing is read again. Drawings are stored
at their heights, so they stay where they are: when the profile has drawings, Groundwork asks
before it moves the section.

### Where to find the velocity and the datum

The processing report, or the title block of the original paper section, usually states the
datum plane, the replacement velocity and a table of two-way time against velocity. Type these
into the dialog; paste the table with Ctrl+V. For the Vaud demo they were read from the scanned
section that comes with the swisstopo download: a datum of 500 m and average velocities from
about 3200 m/s near the top to about 5400 m/s at 3.8 s. The sheet also names a replacement
velocity of 4000 m/s; processing used it to bring the data to the datum, and the demo does not
need it, because the sheet's velocities already count from the datum.

### Where time zero lies

**Time zero is** has three choices:

- **On the ground line**: the file's time zero is the ground. The section hangs below the
  profile's ground line. For radar, and for shallow lines processed without datum
  corrections.
- **At a fixed height**: the file's times, and your velocities, count from a datum plane.
  Time zero lies at the **Height of time zero** you type, in metres above sea level. This is the usual
  case when you take the datum and the velocities from a processing sheet, as in the Vaud
  demo, and for marine lines.
- **At a fixed height, corrected to the ground**: the file's times count from a datum plane,
  but your velocity is the velocity of the ground below the surface, typically one velocity
  for a shallow line. Groundwork then needs the **Replacement velocity** from the processing
  sheet to find where the ground is in the data, and heights on the profile. Each trace is
  moved so that the ground in the data lies on the profile's ground line.

### A flat top, and where the ground is

A processed land section has a flat top at its datum. Processing moved every trace to that
height with a replacement velocity, so the ground shows only as the blank zone above the first
data. When the datum lies below the ground, as in the Vaud demo, the section starts below the
ground line: the uppermost part of the ground is not in the data
([picture below](#picking-horizons)). Where the ground lies below the datum, the section
starts above the ground line; that strip is the processing's fill between ground and datum.

**At a fixed height, corrected to the ground** undoes this for the picture: the time the
ground has in the data, 2 × (datum − ground) ÷ replacement velocity, is put on the ground
line, and your velocity counts from there. Use it only when your velocity counts from the
ground. When it counts from the datum, as the velocities of a processing sheet do, choose
**At a fixed height**: otherwise the layer between ground and datum is counted twice.

- On a deep line the difference is small. On a Swiss exploration line with a datum of 700 m
  and ground between 560 and 730 m, using a velocity of 3000 m/s and a replacement velocity of
  3200 m/s moved the section by less than 9 m.
- On a shallow line with relief it matters, because the shift is about as large as the relief.

Things that look wrong but are not:

- The first data of a stack usually lie some tens of metres below the ground line, because
  processing removed (muted) the first arrivals.
- At the scale of a whole exploration line, several kilometres deep, 100 to 150 m of relief
  is hardly visible. Zoom in to see the ground.

## Files without positions

Some processed sections carry no map coordinates. The processed sections of the USGS
Puente Hills release are an example: the processing treated each line as straight, and only
the start and end points are published, in a text file. Such a section is placed like a model:

1. Under ④ choose **Trace spacing** and type the distance between two traces, from the
   processing report.
2. Under ⑤ choose **Start and end points** and type the published points (in the coordinate
   system of the Groundwork project; convert latitude and longitude first), or
   **Pick on Map**. An existing profile works too.
3. Set **Distance 0 is at**. When trace 1 lies at the end of the line, choose **End of the
   line**: the section then runs against the profile's direction.

## Display options

Right-click the section in the panel's **Layers** list → **Display…**.

![The Display dialog of a reflection section: colour ramp, clip, and the Amplitudes group; its parts are numbered 1 to 4](../../images/howto/reflection-display.png)

| | Part | What it does |
|---|---|---|
| ① | Colour ramp | Grey by default, as sections are usually printed. For signed data mid-grey is zero; for data that are never negative, white is zero. Any QGIS ramp works. |
| ② | Clip at | The colour limits follow this percentile of the absolute amplitudes (98 % by default). Typing a **Minimum** or **Maximum** turns it off. |
| ③ | Amplitudes | **Balance along the trace (AGC)** with its window, **Gain with time** with its power, **Balance traces against each other** and **Swap polarity**: for sections delivered with true amplitudes, which fade with time. |
| ④ | Paint muted zones | Samples that are exactly zero at the top or bottom of a trace are left transparent unless this is ticked, so they do not cover what lies behind. |

Also in the dialog:

- **Show down to (m)**: the section is drawn only down to this depth below time zero (or
  depth zero); empty shows the whole record. Zoom Full, plates and the 3D view fit the part
  shown.
- **Band-pass**: keeps the frequencies from **From** to **To** (Hz) of a time section and takes
  away the rest, such as a slow drift or high noise.

These options change the picture only. The data stay as they are, and the readout under the
mouse shows the file's amplitude with the trace number, the time and the depth below time
zero (*102.4 m below time zero*; *below depth zero* for a depth section).

- **Apply Style to All Sections** in the same menu gives the other reflection sections the
  same look.
- The opacity slider in the layer's row lets a section lie over a resistivity model.

## Picking horizons

Horizons are drawn with the [interpretation tools](interpretation.md): **Line** for a
reflector or a fault, **Polygon** for a body, **Point** for a pick. Give each a type and a
name; the drawings become QGIS layers on the map and in 3D, as for any other section.

![3 km of VD-P760057 zoomed in, in Edit: a reflector at about −410 m drawn as line R1; the ground line lies some 40 to 100 m above the section's flat top at 500 m](../../images/howto/reflection-horizon.jpg)

*Data: Federal Office of Topography swisstopo.*

Zoom in to pick: close up, the panel draws the picture smoothly, blending between neighbouring
samples; the readout gives each sample's own amplitude. Drawings are stored at their heights.
If you change the velocity later, the picture moves and the drawings do not (see
[Depth needs a velocity](#depth-needs-a-velocity)).

## In Dataset info, on plates and in 3D

- **[Dataset info](dataset-info.md)** shows the number of traces and samples and the sample
  step, holds the vertical settings (time or depth, velocity, time zero, height, replacement
  velocity) and the **Text Header…** button. One line names the display steps the picture is
  shown with (band-pass, AGC, clip and so on); the traces in the file are unchanged.
- **[Report plates](plates.md)** draw the section in its frame. Instead of a numbered colour
  bar, a small *Amplitude* key shows which colour is positive (+) and which negative (−).
  When AGC, gain with time or trace balance is on, the key says *(display gain)*.
- **[The 3D view](3d-view.md)** shows a section as a section picture under its profile.

## segyio

Groundwork reads SEG-Y through **segyio**, a small free library made for SEG-Y files
(licence LGPL). QGIS does not include it, and the plugin does not bring it along, because its
builds differ per system and Python version.

- The first time you choose a SEG-Y file in **Add Data…**, the dialog says that segyio is
  missing and shows **Install segyio**. Nothing is installed until you press it.
- It is downloaded with pip (about 0.4 MB) into a folder of its own in your QGIS profile,
  `python/groundwork_libs/py312` (the folder name follows QGIS's Python version), used only by
  Groundwork. The file is read right after.
- When the install fails, the message shows pip's own output and two ways to install by hand.
  With internet, run the first command it shows. Without internet: download the segyio file
  for your system from <https://pypi.org/project/segyio/#files> on another computer, then run
  the second command, with the path of the downloaded file in place of
  `<path to the downloaded file>`. Then restart QGIS.
- **Groundwork → About Groundwork…** shows the segyio version in use, or that it is not
  installed.
- Everything else in Groundwork works without segyio. A project with sections, opened where
  segyio is missing, shows the reason in the section's row in **Layers**: right-click the row
  and choose **Install segyio…**, and the section appears once it is installed.

To find your QGIS profile folder: **Settings → User Profiles → Open Active Profile Folder**.

## Limits of this version

- The section is drawn as a grey (or coloured) picture: no wiggle traces or variable area.
- No processing of the data: no migration, statics or muting. The display options above,
  the band-pass among them, change only the picture.
- No time view: the section is always shown in depth.
- One velocity or one velocity function per section: no velocity that changes along the line.
- 2D lines only: 3D volumes are not read.
- Navigation files in fixed formats (UKOOA P1/90, SPS) are not read. A plain table with trace
  or CDP number, easting and northing works (**A coordinate file**).
- Ground-penetrating radar has its own page: [Ground-penetrating radar](gpr.md). Radar
  exported as SEG-Y loads as a radargram there, with **Method: GPR**
  ([SEG-Y radargrams](gpr.md#seg-y-radargrams)).
- A file segyio cannot open is refused with segyio's reason. Re-export it as standard SEG-Y.

## Try it: the Vaud demo

1. Unzip `groundwork_geophysics-demo-vaud-<version>.zip` into a folder of its own and open
   `vaud_project.qgz`: two crossing stacks of about 8.5 km from swisstopo, lines VD-P760057
   and VD-P760068, on a 10 m elevation model of swissALTI3D.
2. **Groundwork → Show Section Panel** and open **VD-P760057**. The crossing line is marked
   where it crosses.
3. Zoom in near the top: the section's top lies at 500 m, the datum of the processing, and
   the ground line up to about 100 m above it. The uppermost part of the ground is not in the
   data.
4. Right-click the section → **Dataset info…** to see the velocity function and the datum.
   The datum of 500 m and the average velocities come from the original section sheet of
   VD-P760057, which swisstopo ships with the line. The sheet gives five velocity columns for
   different stretches of the line; the demo uses one function for the whole line, the median
   of the five. The columns differ by up to 12.5 % in the first 0.4 s and by less than 5 %
   below 1 s. VD-P760068 has no such sheet; it is from the same 1976 survey, and the demo uses
   the same values for it as an assumption.

The data are swisstopo's open reflection lines ("2D and 3D reflection seismic in
Switzerland", opendata.swiss) and swissALTI3D. Data: Federal Office of Topography swisstopo.
