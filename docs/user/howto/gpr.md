# Ground-penetrating radar

A radargram comes in from the radar's own file and hangs from the profile's ground line, in
depth, next to resistivity models, seismic sections, boreholes and geology. You read it and
draw on it with the same tools as on any other section.

![Profile SreKan4 at Srednja Kanomlja: a 270 MHz radargram at half opacity over the resistivity model of the same line, the top 8 m below the ground line with the electrodes](../../images/howto/gpr-section.jpg)

*A 270 MHz radargram over the resistivity model of the same line, the top 8 m.
Data: Grützner et al. 2020, PANGAEA, CC BY 4.0. Terrain: ARSO (Slovenian Environment Agency).*

## What a radargram is in Groundwork

A radar file holds one trace per position along the line: the echo of the radar pulse, sample
by sample, over a few hundred nanoseconds. Groundwork turns the time into depth with a radar
velocity you choose, puts time zero on the ground and places the traces along the profile by
the distances in the file. The section shows the file's amplitudes in grey. What you see under
the mouse is the file's own number, with the trace, the time after time zero in ns and the
depth below the ground.

- The data are never changed. The display options below change only the picture.
- Groundwork reads these formats itself, without an extra library: GSSI `.DZT`, GSSI Flex
  NX `.nx`, Sensors & Software pulseEKKO `.DT1` with its `.HD`, ImpulseRadar `.iprb` with its
  `.iprh` and IDS GeoRadar `.dt` / `.d00`. See [What is covered](#what-is-covered).
- The channel files of an array radar each come in as a radargram of their own, one profile
  per swath: see [Array radar](array-radar.md).
- Radar exported as SEG-Y loads as a radargram too, with the library segyio: see
  [SEG-Y radargrams](#seg-y-radargrams).

## Add a radargram

**Groundwork → Add Data…** and choose the `.DZT`, `.nx`, `.dt` or `.d00` file, or the `.DT1` or
`.HD` file of a pulseEKKO line, or the `.iprb` or `.iprh` file of an ImpulseRadar channel. The dialog reads the header and shows the **Radargram** part; **Method** is
**GPR**. The line at the top of the part says what the file holds: traces, samples, the time
window, the antenna, and the length the file's trace positions give (a distance wheel's, or
the steps a header states).

![The Add Data dialog with a 270 MHz GSSI file chosen for the profile SreKan4; its parts are numbered 1 to 8](../../images/howto/gpr-add-data.png)

| | Part | What you check |
|---|---|---|
| ① | [Velocity](#velocity-and-dielectric-constant) | The radar velocity in m/ns, or the dielectric constant: either fills the other |
| ② | [Time zero](#time-zero) | Where in the trace the pulse leaves the ground surface, in ns |
| ③ | [Time zero is](#time-zero) | On the ground line (the usual case), or at a fixed height |
| ④ | [Smooth the ground over](#smoothing-the-ground) | The length the ground under the radargram is averaged over |
| ⑤ | [Traces are placed by](#distance-from-the-wheel) | The distances in the file, a trace spacing, or a coordinate file |
| ⑥ | [From and To](#fitting-a-file-between-two-points) | Where the first and the last trace lie along the profile |
| ⑦ | [Where the Line Runs](add-data.md#where-the-line-runs) | The profile, where distance 0 is, and an offset |
| ⑧ | [The check result](add-data.md#the-check-result) | Traces, samples, time window and the depth reached |

*Data: Grützner et al. 2020, PANGAEA, CC BY 4.0.*

1. Type the velocity under ①, or the dielectric constant. Groundwork assumes none.
2. Check time zero under ②. Leave ③ on **On the ground line**.
3. Under ⑦ choose the profile and where distance 0 of the file is: the start or the end of the
   line, and an offset.
4. Read ⑧, then press **Add**.

To add several radar files at once, choose them together in **Browse…**. The **Files** table
then has a **Time Zero** column: each file gets its own, from its header or measured in its
own traces. The velocity is the same for all, and so is the **Source** of time zero: with
**First arrival** chosen every file gets its own first arrival. See
[Several files at once](add-data.md#c-several-files-at-once).

### SEG-Y radargrams

Radar exported as SEG-Y (`.sgy`, `.segy`) is read with the library segyio, which Groundwork
installs when you ask ([segyio](reflection-sections.md#segyio)). A file whose text header
names radar, or gives its sample interval in picoseconds, or that has a text file of the same
name beside it stating the interval in ns, gets **Format** *SEG-Y radargram* and **Method**
GPR. Any other SEG-Y file comes in as a [reflection section](reflection-sections.md); choose
**Method: GPR** to read it as a radargram, or **Seismic reflection** to read a radar file as a
section.

The **Radargram** part then has two more rows:

- **Sample interval**: SEG-Y keeps the interval in microseconds, which no radar interval fits,
  so exporters write picoseconds, tenths of a picosecond or nanoseconds. The row shows the
  reading taken, such as *0.097 ns (97 read as picoseconds)*, and the line below says why: the
  file's text header, the text file beside it, or, when nothing states it, the reading that
  gives a radar time window (check that one). Choose another reading in the list when the
  time window or the depth reached looks wrong.
- **Traces are placed by** offers **Positions in the file** when the trace headers hold
  positions, and takes it: no coordinate file is needed. The **CRS** below is the one the
  file's text header names, else the project's, for you to check.

The file states no time zero: it is measured as the first arrival. Files that hold the channels
of an array are described in [Array radar](array-radar.md#seg-y-from-array-radars).

## Velocity and dielectric constant

Depth is velocity × (time − time zero) ÷ 2. The velocity is the speed of the radar wave in the
ground. Type it in m/ns, or type the relative dielectric constant ε: the velocity is
0.2998 m/ns ÷ √ε. The other field follows.

Groundwork never assumes a velocity:

- A pulseEKKO file states none: the field is empty and must be filled.
- A GSSI header holds a dielectric constant. Groundwork shows it, marked *from the file's
  header (an instrument setting; check it)*. It is what the instrument was set to in the
  field, not a measurement.
- For a file that states none, Add Data offers the velocity you gave the last radargram you
  added, marked *the velocity you gave the last radargram added; check it*.

Where a good value comes from, best first:

- a reflector at a known depth: a borehole, a pipe, a trench, the water table;
- the processing report of the survey, or the velocity the authors used for their depth
  axis;
- a velocity analysis in radar software: hyperbolas from small objects, or a CMP survey;
- a table, as a first guess: about 0.15 m/ns in dry sand, 0.06 m/ns in wet sand or clay,
  0.10–0.12 m/ns in many rocks.

What a wrong value does: every depth is off by the same factor. A velocity 10 % too high puts
every reflector 10 % too deep. On the pictures of this page the authors' 0.15 m/ns is used;
the files' headers say ε 18, which is 0.071 m/ns. With the header's value every reflector would
be drawn at less than half its depth.

The plate's line under the section states the velocity used, for example *GPR · radargram ·
depth from v = 0.15 m/ns (ε 3.99)*. You can change the velocity later in
[Dataset info](dataset-info.md): the picture moves, nothing is read again. Drawings stay at
their heights; Groundwork asks before it moves a radargram on a profile with drawings.

## Time zero

The pulse does not leave the antenna at the first sample: each trace starts with some
nanoseconds of air before the direct wave arrives. **Time zero (ns)** is the time that lies on
the ground. Samples before it are above the ground and are not drawn, unless **Paint muted
zones** is ticked (see below).

- A pulseEKKO header states it (*TIMEZERO AT POINT*), and so do a GSSI Flex NX file, an
  ImpulseRadar header and an IDS GeoRadar processed copy (`.d00`); it is marked *from the
  file*.
- A GSSI `.DZT` file and an IDS GeoRadar file as recorded (`.dt`) usually do not. Groundwork
  then proposes the first arrival of the average trace, marked *estimated from the first
  arrival (first break of the direct wave)*. Look at it and change it when you know better.
- A time zero too late lifts every reflector by the difference times half the velocity:
  2 ns too late at 0.1 m/ns puts everything 10 cm too high.

### From the file, or the first arrival

**Source**, beside the field, says where the number comes from and switches it:

| Source | Time zero is |
|---|---|
| **From the file** | The value the file states: the instrument's or the survey software's. Chosen whenever a file states one |
| **First arrival** | The first break of the direct wave, measured in the file's traces. Chosen for a file that states none |
| **Set by you** | The number you typed in the field |

The two are different conventions. A vendor's time zero usually lies a little after the first
break, near the first zero crossing of the direct wave, so depths counted from it are smaller
than depths counted from the first arrival: by the difference times half the velocity. Use one
convention for all radargrams of a survey, and the one your depths are to be compared with.

When a file states a time zero and its first arrival lies more than 1 ns away, one line says
so, e.g. "The file states 6.50 ns; the first arrival is at 3.69 ns. The difference is 14 cm
at 0.1 m/ns." The velocity is said as the Velocity field shows it. A source that is not there
cannot be chosen, and its tooltip says why: the file states no time zero, or the first arrival
cannot be made out clearly in its traces.

The choice is kept with the radargram. **Dataset info…** shows it, changes it, and names it in
its display line ("time zero 6.5 ns (from the file)"). To give the same source to the
radargrams of other profiles, right-click the radargram → **Apply to Other Profiles** →
**Time Zero Source…**: each radargram gets the value of its own file, never a copied number.
For the channels of an array swath see [Array radar](array-radar.md#time-zero). A radargram
added before Groundwork kept the choice stays as it is; its source is named when its time
zero is the file's value or the first arrival.

### Where time zero hangs

**Time zero is** says where it hangs: **On the ground line** (the usual case, the radargram
follows the terrain) or **At a fixed height** that you type. On a profile without heights the
radargram is a local section in depth below its top; Add Data says so.

### Smoothing the ground

The ground line comes from the profile's stations or its elevation model. The steps of an
elevation model would show in a radargram hung on it as vertical seams, every metre or so.
**Smooth the ground over (m)** averages the ground under the radargram over this length along
the profile before hanging it: 2 m for a new radargram. 0 hangs it on the ground as sampled.
The ground line itself is drawn as it is.

## Distance from the wheel

A survey wheel measures the distance along the ground, and the file stores it: GSSI as scans
per metre, pulseEKKO as a position per trace. **Distance in the file** uses it. Files recorded
by time, without a wheel, say so; choose **Trace spacing** and type the distance between two
traces. **A coordinate file** (trace number, easting, northing) works as for
[SEG-Y](reflection-sections.md#where-the-traces-lie).

Under ⑦, **Distance 0 is at** the start or the end of the line, with an **Offset**. A file
walked against the profile's direction starts at the end: its traces then run back along the
profile.

### Fitting a file between two points

**From (m)** and **To (m)** show where the placement puts the file's first and last trace
along the profile. The line below compares the lengths, for example *The file is 125.78 m
long, the stretch from From to To 111.30 m (11.5 % shorter).*

- Type other values to move the file: From is where its first trace lies. To smaller than From
  runs it against the profile's direction.
- Tick **Fit the file between these two points** to stretch the file's distances evenly so
  that its first trace lies at From and its last at To.

Fit only when both points are better than the wheel. A wheel measures along the ground, so a
file is a little longer than the straight line on a slope, by a few per cent. The ends of a
line taken with a handheld GPS can be several metres off, which is often worse than the
wheel's error. Fitting to such ends stretches every trace by that error. When in doubt, place
the file by its start and leave the tick off.

## Display options

Right-click the radargram in the panel's **Layers** list → **Display…**. A new radargram
starts with a look chosen on real lines, so that reflections show without opening this dialog.

![The Display dialog of a 270 MHz radargram: Show down to (m) empty for the whole record, and the Amplitudes group with Remove drift (dewow) off, Band-pass from 135 to 540 MHz, Remove background over the whole line, and Balance along the trace (AGC); the five are numbered 1 to 5](../../images/howto/gpr-display.png)

| | Option | What it does | At the start |
|---|---|---|---|
| ① | Show down to (m) | Draws the radargram only down to this depth below the ground. Empty: the whole record. Zoom Full, plates and the 3D view fit the part shown | Empty: the whole record |
| ② | Remove drift (dewow) | Takes away the slow drift of each trace, a running mean over the window | Off when the antenna is known (the band-pass does it), else on |
| ③ | Band-pass | Keeps the frequencies from **From** to **To** (MHz) and takes away the noise far below or above the antenna's band | On, from half to twice the antenna's frequency |
| ④ | Remove background | Takes away what is the same in every trace: the antenna's ringing, the direct wave. **Whole line** subtracts the mean trace of the line, **Moving window** the mean of the traces around each one, typed in metres | On, the whole line |
| ⑤ | Balance along the trace (AGC) | Evens out the amplitudes down each trace, so weak deep reflections show | On, over five periods of the antenna's frequency |

*Data: Grützner et al. 2020, PANGAEA, CC BY 4.0.*

The colour ramp, **Clip at**, **Gain with time**, **Balance traces against each other**,
**Swap polarity** and **Paint muted zones** work as for a
[reflection section](reflection-sections.md#display-options). The options change the picture
only; the readout keeps showing the file's amplitudes. Below the depth in ① the readout shows
nothing for the radargram; the data are not cut.

To give the same look to the radargrams of other profiles, right-click the radargram →
**Apply to Other Profiles** → **Display…** and tick the profiles; **Ctrl+Z** in the section
panel takes it back in one step. A radargram of another antenna gets the look fitted to its
frequency: a band-pass of 50 to 200 MHz on a 100 MHz line becomes 135 to 540 MHz
on a 270 MHz line, and the dewow and AGC windows shrink to match. When an antenna is not known,
the look goes over as it is.

### Why the look filters around the antenna's frequency

A radar antenna sends a pulse around its centre frequency: about 100 MHz for a 100 MHz
antenna. The files often hold more than that. Slow swings far below the antenna's band,
from the instrument and from cables, can be stronger than the reflections. AGC lifts
whatever is in the trace, so these swings turn into broad flat bands, or a checkerboard where
they switch on and off along the line. They look like layers and are not.

![GPR9 at 100 MHz with AGC only: broad dark and light bands parallel to the ground hide the reflections](../../images/howto/gpr-look-before.jpg)

![The same view with the look a new radargram starts with: band-pass, background over the whole line and AGC; reflectors and their dips show](../../images/howto/gpr-look-after.jpg)

*Line GPR9, 100 MHz, 15 to 85 m along the line, the top 4 to 5 m: above as recorded with
AGC only, below with the look a new radargram starts with. Data: Grützner et al. 2020, PANGAEA, CC BY 4.0.*

- **The band-pass** keeps half to twice the antenna's frequency and takes everything else
  away: the slow swings, and the drift dewow was there for. The reflections lie inside that
  band and stay. A running-mean dewow alone leaves a quarter or so of the swings in a 100 MHz
  file. Cost: an antenna with a far wider band loses some of it; type other corners then.
- **The background over the whole line** takes away the ringing that is the same along the
  line, and keeps flat reflectors, however long they run. Cost: ringing that changes along
  the line stays, mostly deep down below the last reflections.
- **A moving window** (**Remove background** → **Moving window**, typed in metres) follows
  ringing that changes along the line, in stretches of some metres, and removes it. Cost:
  anything flat that runs much longer than the window fades too, such as a layer or a water
  table tens of metres long. Try 10 m when deep flat bands start and stop along the line.

On the lines of this page the band-pass and the whole line's background gave clean reflectors
at 100 and 270 MHz, at 400 MHz and on a 250 MHz pulseEKKO line; the moving window of 10 m broke
long flat reflectors into dashes. Below the last reflection the record holds only noise, which
AGC lifts to full strength; **Show down to** (①) leaves it out of the picture.

## Two antennas on one line

Many surveys run a line twice, with a low and a high frequency antenna. Add each file to the
same profile: they are two layers, named after the file and its antenna, such as
*270_AAA_____034 (270MHz)*. A clearer **Name** in Add Data, such as *GPR12 270 MHz*, helps
later. Tick one at a time in **Layers**, or lay one over
the other with the opacity slider.

![GPR12 at 100 MHz, 40 to 140 m along SreKan4, 12 m deep: coarse reflections down to about 10 m](../../images/howto/gpr-antenna-100.jpg)

![The same stretch at 270 MHz: finer layering in the top 4 m, weaker below](../../images/howto/gpr-antenna-270.jpg)

*Line GPR12 along SreKan4, 40 to 140 m, the top 12 m: above at 100 MHz, below at 270 MHz.
Data: Grützner et al. 2020, PANGAEA, CC BY 4.0.*

The low frequency reaches deeper with coarser detail; the high frequency shows finer detail
near the surface and fades sooner. The same velocity and the same placement for both keep them
comparable.

## Array radar

The channel files of an array radar (IDS GeoRadar, ImpulseRadar, pulseEKKO arrays) come in
swath by swath, one profile per swath and one radargram per channel. Stepping through the
channels, interpreting on a channel, the link between section and map and giving one
setting to many profiles are described in [Array radar](array-radar.md).

## Time slices

A time slice is a map of how strong the reflections are in one time window, made from many
radargrams at once. Walls, pits, pipes and fills that are hard to follow from one radargram to
the next show as shapes on the map. **Groundwork → Time Slices…**:

![The Time Slices dialog: 133 profiles with 931 radargrams ticked, From 4 to 16 ns cut into 3 slices of 4 ns, cell size 0.05 m with the cell value weighted within an automatic radius, the mean absolute amplitude per trace, dewow, background and levelling ticked, levelling along each line off](../../images/howto/array-time-slices.png)

*Data: Santoro et al. 2026, Archaeological Prospection, <https://doi.org/10.1002/arp.70066>;
Zenodo record 20817026, CC BY 4.0.*

1. Tick the profiles (**Select All** for the whole survey).
2. Type the window **From** and **To** in ns after time zero. **Number of slices** above 1 cuts
   that window into as many slices of the same thickness. With one velocity for all, the
   line below gives the window as depth.
3. Choose the **Cell size** and the **Cell value**: **Traces in the Cell** averages the traces
   that fall into each cell, and **Fill gaps up to** lets empty cells this close take their
   neighbours' mean (**Off** leaves them empty). **Weighted within a Radius** gives each cell
   the mean of all traces within the **Radius**, nearer ones counting more: calmer, without the
   speckle of single traces, but what is smaller than the radius is blurred. **Automatic**
   takes three times the larger of the trace spacing and the distance between lines.
4. Press **OK**. The slices are made in the background; QGIS's task bar shows the progress and
   can cancel.

Each slice is a GeoTIFF in the folder `<project>_groundwork_slices` beside the Groundwork file, named
after its window (`slice_20-32ns.tif`), and a layer in the group **Time slices**, in grey. Style
it in QGIS like any raster. The same window made again replaces its file and keeps the layer
and its style.

When the radargrams' dominant frequency is known (measured when a slice was made with the
automatic dewow window) and a slice is thinner than about one period, the line under the window
says so: such thin slices cut through single wavelets and look speckled.

The steps under **Picture** change only the slice, never the radargrams:

- **Value per trace**: **Mean Absolute Amplitude** of the samples in the window, the
  **Envelope** (a little calmer), the **RMS** or the **Maximum** (single strong reflections
  stand out, and so does noise).
- **Remove drift (dewow)**, with a **Window** fitted to the antenna; **Automatic** fits it to
  each radargram.
- **Remove background (mean trace of each line)** takes away the antenna's ringing. A flat layer
  along a whole line goes too: read such a layer in the profile.
- **Level lines and channels** brings every radargram and every profile to the same median, so
  that channels and swaths of different strength do not show as stripes.
- **Level along each line over** a length (off at first) does the same place by place, with
  the median over that length along the line: stripes that come and go along a line fade. It
  costs this: anything that runs along a line for longer than the length is weakened too.

The layer's metadata (**Layer Properties → Metadata**) says how the slice was made.

Reading a slice:

- It is levelled, so it shows where reflections are stronger or weaker than around them. Do
  not compare its numbers between surveys or with the radargrams.
- The window counts from each radargram's own time zero: a wrong time zero puts that
  radargram at another depth than its neighbours.
- A slice is as good as the positions of its traces. A line recorded with a distance wheel
  rarely has exactly the length of its profile line, and small objects then smear between
  neighbouring lines: [fit the file between two points](#fitting-a-file-between-two-points)
  when you know where it started and ended.
- A slice is not made again by itself. After you move a line, change a distance beside the
  line or a time zero, or remove a radargram, Groundwork says that the slices show the old
  state; run **Time Slices…** again with the same window.

Slices are made from any radargrams: the channels of an [array radar](array-radar.md), or
dense parallel lines of a single radar, each line on its own profile. A channel placed by
coordinates goes in at its own positions; one placed along its profile's line goes in beside
the line by its distance **Beside the line**, typed in Add Data or in
[Dataset info](dataset-info.md), positive to the left of the direction of travel.

## In Dataset info, on plates and in 3D

- **[Dataset info](dataset-info.md)** shows the antenna, the number of traces and samples and
  the time window, and edits the velocity (or dielectric constant), time zero and
  [where it comes from](#from-the-file-or-the-first-arrival), where time zero lies, the
  smoothing of the ground and how far the antenna ran beside the line (for
  [time slices](#time-slices)). One line names the display steps the picture is
  shown with and their settings, e.g. "Display: time zero 3.7 ns (first arrival), dewow
  7.4 ns, background (whole line), AGC 18.5 ns; clip 98 %". They change the picture only; the
  traces in the file are unchanged.
- **[Report plates](plates.md)** draw the radargram in its frame with a small *Amplitude* key,
  and the line under the section states the velocity.
- **[The 3D view](3d-view.md)** shows a radargram as a section picture under its profile.
- **Interpretation**: draw reflectors and objects with the
  [interpretation tools](interpretation.md), as on any section. On the channels of an array
  radar a piece [belongs to its channel](array-radar.md#interpret-on-a-channel).

## What is covered

Groundwork reads these files itself. Anything else is refused with a message that names the
file and says why; it never guesses a layout.

| Format | Covered | Refused |
|---|---|---|
| GSSI `.DZT` | One channel, 8-, 16- or 32-bit samples; distance from the file's scans per metre, or a trace spacing for files recorded by time | Files with several channels, other sample sizes, a header without samples or time range, fewer than two whole scans |
| GSSI Flex NX `.nx` | One channel, 32-bit samples; distance from the file's scans per metre; time zero and dielectric constant from the file | Files with several channels, other sample sizes, a file without time range or with a scan count that does not match its scans |
| pulseEKKO `.DT1` + `.HD` | The pair of files with the same name (choose either); 2-byte integer or 4-byte floating-point samples (the trace headers and the file's size decide); positions in metres, or the GPS fixes in the trace headers; time zero from the header; the combinations of an array as radargrams of their own | A missing partner file, a header without traces, points or time window, other sample sizes or a size the file does not fit, positions in other units |
| ImpulseRadar `.iprb` + `.iprh` | The pair of files with the same name (choose either); one channel of an array as a radargram of its own; 16-bit samples; distance, antenna and time zero from the header | A missing partner file, a header without samples or time window, a data file whose size does not fit whole traces, other sample sizes |
| IDS GeoRadar `.dt`, `.d00` | One channel of an array as a radargram of its own; 512 16-bit samples per trace; time window and distance from the file; a processed copy's start time as time zero | Files that are not in this layout, without a time window, with blocks among the traces that are not traces, fewer than two traces |
| SEG-Y `.sgy`, `.segy` (with segyio) | A file that says it holds radar, or any SEG-Y file with **Method: GPR**; the sample interval read as the file states (picoseconds, tenths of a picosecond, nanoseconds); positions from the trace headers; one file per channel or every channel of a pass in one file | 3D volumes, a file without a sample interval, fewer than two traces |

Good to know:

- GSSI stores 8- and 16-bit samples as unsigned numbers. Groundwork subtracts the middle value
  (128 or 32,768), so the amplitudes swing around zero. Nothing else is done to them.
- The first two samples of each GSSI scan are a scan counter and marks, not radar data. They
  lie before time zero.
- Not read: GPS files beside GSSI files (`.DZG`), marks, GSSI files with several channels,
  and other makers' formats (MALÅ `.rd3`/`.rd7`, 3D-Radar `.3dra`). Export these as SEG-Y to
  load them as [radargrams](#seg-y-radargrams).
- No migration, no velocity analysis and no processing that changes data. The display
  options, the band-pass among them, change only the picture; the traces in the file stay as
  recorded.
- One velocity per radargram.

Tested: GSSI `.DZT` and Flex NX `.nx` (NX15 scans) for single radargrams; IDS GeoRadar
Stream-X, ImpulseRadar and pulseEKKO arrays and SEG-Y exports of a MALÅ MIRA and a 3D-Radar
array for [array radar](array-radar.md#which-instruments).
Files of other instruments have not been tried.

The readers were checked against 150 real GSSI files (16-bit, 100, 270 and 400 MHz) and four
pulseEKKO lines (250 MHz) of the dataset the pictures come from: Grützner, C. et al. (2020):
Geophysical survey (GPR, ERT, magnetic) on active faults in Slovenia and Italy. PANGAEA,
<https://doi.org/10.1594/PANGAEA.922902>, CC BY 4.0. The resistivity models in the pictures
were inverted with pyGIMLi from the authors' readings for these pictures; they are not the
authors' results.
