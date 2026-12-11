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
  `.iprh` and IDS GeoRadar `.dt` / `.d00`. A file of the last two is one channel of an array
  and comes in as a radargram of its own; the channels of a swath are listed together in Add
  Data ([Array radar: swaths](#array-radar-swaths)). See [What is covered](#what-is-covered).
- Radar exported as SEG-Y also loads, as a [reflection section](reflection-sections.md).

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
then has a **Time zero** column: each file gets its own, from its header or estimated from its
own traces. The velocity is the same for all, and so is the **Source** of time zero: with
**First arrival** chosen every file gets its own first arrival. See
[Several files at once](add-data.md#c-several-files-at-once).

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
depth from v = 0.15 m/ns (ε 4.0)*. You can change the velocity later in
[Dataset info](dataset-info.md): the picture moves, nothing is read again. Drawings stay at
their heights; Groundwork asks before it moves a radargram on a profile with drawings.

## Time zero

The pulse does not leave the antenna at the first sample: each trace starts with some
nanoseconds of air before the direct wave arrives. **Time zero (ns)** is the time that lies on
the ground. Samples before it are above the ground and are not drawn, unless **Paint muted
zones** is ticked (see below).

- A pulseEKKO header states it (*TIMEZERO AT POINT*); it is marked *from the file*.
- A GSSI file does not. Groundwork proposes the first arrival of the average trace, marked
  *estimated from the first arrival (first break of the direct wave)*. Look at it and change
  it when you know better.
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
at 0.10 m/ns." A source that is not there cannot be chosen, and its tooltip says why: the
file states no time zero, or its traces are not quiet before the direct wave, so that no clear
first arrival is found.

The choice is kept with the radargram. **Dataset info…** shows it, changes it, and names it in
its display line ("time zero 6.5 ns (from the file)"). For a channel of an array swath, tick
**For all … channels of this swath** to take the same source for every channel: each channel
gets its own value, its own file's or its own first arrival, because the channels of an array
do not all start at the same time. A radargram added before Groundwork kept the choice stays
as it is; its source is named when its time zero is the file's value or the first arrival.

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
nothing for the radargram; the data are not cut. **Apply Style to All Sections** in the same
menu gives the other radargrams the same look. A radargram of another antenna gets it
fitted to its frequency: a band-pass of 50 to 200 MHz on a 100 MHz line becomes 135 to 540 MHz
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

## Array radar: swaths

An array radar records one **swath** at a time: several antennas side by side, recorded in
one go along one line, each **channel** (one antenna's radargram) in a file of its own. Groundwork keeps **one profile per swath and one radargram per channel on
it**, each with how far its antenna sits beside the profile's line. Nothing is merged: every
file stays a radargram of its own, and the files are never changed.

Choose all the channel files of the swaths together in **Add Data…** (**Browse…**). When they
are channels of an array, the **Files** table lists them swath by swath and channel by
channel, and a line above it says what Add will do: *14 swaths, 98 radargrams: 14 new profiles
from the coordinate files*.

- **Which swath, which channel.** ImpulseRadar names them in the file name (`…_001_A03` is
  channel 3 of swath `…_001`); IDS GeoRadar files carry the channel in their header and the
  number of the swath in the name (`LA040034.dt` is channel 4 of swath `LA0034`). The traces
  of a pulseEKKO array file say where its receiver and transmitter sit across the array; the
  files of one swath are the ones with the same number of traces and the same time of day of the
  first trace (without a time of day, the names alone, minus their `ch1`/`sq2` parts, and the
  note above the table says which was used). A file that does not fit is an ordinary line and
  sits below the swaths.
- **Several files at one offset.** A pulseEKKO array records every combination of transmitter
  and receiver, and two combinations can lie at the same sideways position. They are different
  records: each stays a radargram of its own, nothing is merged or left out, and the table adds
  the antennas' separation to the names (*antennas 1.8 m apart*) so you can untick the ones you
  do not want.
- **Profile.** Every channel of a swath proposes the same profile: an existing one whose name
  matches the swath, else a new one named after the swath. You can change any row.
- **Beside the line (m)** is how far that antenna sits beside the profile's line, in m,
  **positive to the left of the direction of travel**. It starts from the file's header. IDS
  GeoRadar states the side; ImpulseRadar's header gives the position (`CH_X_OFFSET`) but not
  which side is positive, so Groundwork takes it as left, says so above the table, and you
  check it against a known feature and change the sign if needed. Type over it as you like;
  an empty cell means the file does not say, and the radargram is taken to lie on the line.
  The offset changes only the [time slices](#time-slices); the radargram is drawn the same.
- **Time zero.** The **Time zero (ns)** field above shows the first file's value; the line
  under it says so. Every file gets its own, shown in the table's **Time Zero** column.
- **Adding.** With five files or more, **Add** shows *Adding file 37 of 98…* with **Cancel**.
  Cancel stops before the next file: the files added so far stay (each one whole), and the
  message bar says how many were added and how many not.

### With coordinate files

Many array radars save, beside every channel file, a text table with the position of each
trace (for IDS GeoRadar files `LA040034.dt.gps.sav`). Under **Traces are placed by**, choose
**A coordinate file**:

1. **Each file's coordinate file** shows how the file's name is made: what is added to the end
   of the radar file's name (`.gps.sav`), or, with `{stem}`, what replaces its suffix
   (`{stem}.csv`). Groundwork fills in the rule that finds a table of numbers beside the most
   of the files chosen; a file that is no such table, such as a log of NMEA sentences
   (`$GPGGA,…`) beside one file, does not count. Change it if it is wrong. The line below
   shows what it gives for the first file.
2. Layout, trace number, easting and northing are chosen **once, on the first file**, and apply
   to every file. A comma list without column names is read as data, not as names. The
   **Preview** at the bottom of the dialog shows the first rows of that file, the columns
   numbered and each chosen column named in its header. When the content makes the columns
   clear (one column counts the traces 1, 2, 3 … up to the file's number of traces, and the
   one pair of columns before it holds map coordinates in metres), Groundwork proposes them
   and says so under the choices: check them in the preview. Otherwise they stay on
   **Choose…**.
3. A file whose coordinate file is missing says so in its **Status** and is left out when you
   press **Add**; the others are added. The line above the table counts them, such as *14
   swaths, 98 radargrams: 95 with a coordinate file, 3 without*, and the question before
   adding groups the files left out by reason (*3 files: no coordinate file named
   &lt;file&gt;.gps beside them*).

With coordinates the Profile cell proposes **New profile: *swath***. The new profile runs
along the track of the swath's **middle channel** (the one whose offset lies in the middle of
the swath's; with no offsets, the middle channel number), thinned to within 5 mm. Every channel
is placed by its **own** coordinates, projected onto that line, and its **Beside the line (m)** is
measured from them: the distance of its positions from the line (the usual one over the
channel's traces), to the centimetre. A measured offset is shown and cannot be typed over; if the file's header states another one by
more than 5 cm, the row's tooltip says so and the measured one is used.

Tried on 98 channel files of 14 swaths, a time slice made this way matched the slice made at
every trace's own GPS position closely (correlation 0.99, positions within 2 cm).

### With the positions in the file (GPS)

pulseEKKO array files hold a GPS fix in every trace header, shifted to the antenna of that
file, and no coordinate file is needed. Under **Traces are placed by**, choose **Positions in
the file (GPS)**; it is offered only when the files have them (a note under the choices says
so). The positions are WGS84 and are turned into the project's CRS. Everything else is as with
coordinate files: **New profile: *swath*** along the track of the middle combination, each file
placed by its own positions, **Beside the line (m)** measured from them. A file without GPS says so
in its **Status**. Traces without a fix are placed between the fixes by trace number, and the
file's notes in Dataset Info say how many. The positions stay in the file: a packaged project
reads them again without the dialog.

### A swath that turns back

A swath need not be a straight line. When it circles at the start, bends or comes back beside
its outward path, the nearest point of the profile's line is often on the wrong stretch. The
traces are therefore placed in the order they were recorded: each lies next to the one before,
so the return strand is placed on the return strand. The line of a new profile is the track as
walked (it runs the way the swath was walked, whatever its direction on the map), and an
antenna's offset is the distance that most of its traces keep from it; where the antenna turned
on the spot or ran round a loop, its place beside the line is not its offset and those traces
do not count.

A line with a bend or loop cannot give every trace's exact map position, because an antenna
beside the line runs an inner or outer curve. Time slices therefore put each trace of a
radargram **placed by coordinates** (a coordinate file or the GPS in the file) at its own
position, and use the profile's line and the offset only for radargrams without positions.
On a real swath that returned beside itself, the offset model was wrong by decimetres to
metres at the turns; with each trace's own position the slice matched the one made at the true
GPS positions (correlation 0.9998).

### Without coordinates

Without coordinate files there is no line to make a profile from, and Groundwork invents no
positions: **New profile** is not offered and the **Status** says *No profile yet*. When the
project has no profile at all, the line above the table says so at once. Make the profiles
(**Groundwork → New Profile…**) while Add Data stays open: the files you chose stay, and each
new profile is offered in the rows at once; the channels of each swath go to the profile
their name points to, with the header's offsets in **Beside the line (m)**.

### Stepping through the channels

A profile with the channels of a swath shows **one channel at a time**. In **Layers** the
channels share one row: the tick and the name of the channel shown, the opacity and the look
as on any row, and under them which channel it is, such as *Channel 4 of 7 · 0.24 m left*.
The channels are counted as their files number them (IDS GeoRadar and ImpulseRadar), so
*Channel 1* is the file's channel 1, whichever side of the line it ran on; the distance is
how far the channel ran beside the line, left or right of the direction of travel, or *on
the line*. Where the files state no channel numbers
(pulseEKKO arrays), the text reads *4 of 7* and counts from the left of the line to the right.

Step to the next or the previous channel with

- the arrows **◀ ▶** beside the position (hold one down to run on),
- the **Right** and **Left arrow keys** while the section panel has the keyboard: click the
  section or one of the row's arrows first. While you type in a field of the panel, or a
  slider or list there has the keyboard, the arrow keys stay that field's own; they also do
  not step while you are in the middle of drawing or dragging,
- **Shift+Page Down** and **Shift+Page Up** while the section panel has the keyboard (Page
  Down and Page Up alone step through the profiles),
- the mouse wheel over the row (over the section the wheel zooms, as ever).

The first time a swath is opened in a session, the line under the section says so once.
The readout names the channel first: *Channel 6 (LA060001): -1027 · trace 12 · 10.0 ns ·
0.50 m below the ground*.

The radargram changes under a view that stays: zoom, depth range and vertical exaggeration
are kept, so a reflection or a hyperbola can be followed from channel to channel. Stepping
stops at the first and the last channel of the swath; the next swath is another profile. The
channel shown is remembered with the project, for each profile.

The channels of a swath have **one look**: what you set in **Display…** on the channel shown
(clip, filters, gain, **Show down to**, colours) holds for all of them, and so do the tick
and the opacity of the row. With **Clip at** in percent the clip amplitude is worked out once
for the swath, from all its channels as they are shown (after the filters and the gain): the
same amplitude has the same colour on every channel, so a channel that is weaker or stronger
than its neighbours looks weaker or stronger while you step. The **Minimum** and **Maximum**
in **Display…** show these shared limits. A channel whose file cannot be read is left out of
them. Time zero, velocity and the other settings of **Dataset info…** stay each channel's
own. The row's right-click menu is that of the channel shown.

To lay two channels over each other, right-click the row and tick **Show Channels as
Separate Layers**: every channel is a row of its own again, with its own tick, opacity and
look, and each is clipped at its own amplitudes, as any other radargram is; each row says
which channel it is and where it ran (*LA010001 · Channel 1 · 0.36 m right*). Untick it
(on any channel's row) to get the one row back. The switch is kept per
profile.

Radargrams that all lie on the line (see
[Two antennas on one line](#two-antennas-on-one-line)) are never put in one row. Another
radargram on a swath's profile, a single line recorded with another antenna for example,
keeps a row of its own: a radargram on the line counts as the array's middle channel only
when its file names the same swath as the channels beside it, or, where the files name no
swath, when it was recorded like them (same instrument format, sample count and time window).

The order of the channels does not depend on whether their files are found just now: what a
file says about its swath and channel number is kept with its radargram the first time it is
read. A channel whose number is not known stands among the numbered ones by its distance
beside the line, and its row then counts its place (*4 of 7*) without claiming a number.

### Section and map

While a swath is open in the section panel, the map shows where the channel on screen ran:
a thin line in QGIS's selection colour (the one selected features are drawn in) along the
channel's own positions, or beside the profile line by the channel's
distance where its file brings none. The line follows each step to another channel, and the
marker that follows the mouse over the section lies on it. Line and marker are only drawn on
the map: they are no layer, and nothing of them is kept in the project. They go when the
panel is closed.

The other way round, switch on **Pick Profile on Map** (the button next to the **Profile**
list) and click on the swath on the map, for example on an anomaly in a
[time slice](#time-slices): the profile of that swath opens with the channel that ran
nearest to the click. A click on the swath that is open already only changes the channel
and leaves the view as it is. The click has to be within ten pixels of a channel's way, so
zoom in where swaths lie close together; a click that finds nothing says so in the message
bar. With **Show Channels as Separate Layers** ticked
there is no channel line, and a click opens the profile by its line as for any profile.

When you move or redraw a profile's line, channels placed by their own coordinates stay
where they were recorded; their distance beside the new line is measured again (to the
centimetre), so the row and **Dataset info…** say the true distance, and a click on the map
still finds each channel where it ran.

### Interpreting on a channel

Many objects show in one or two channels only. So what you draw with the
[interpretation tools](interpretation.md) while a channel is shown **belongs to that
channel**:

- **In the section** a piece has its full strength on its own channel and is paler on the
  other channels of the swath, in the same style. Stepping through the channels, you see at
  once which hyperbolas are marked on the channel in front of you and which on its
  neighbours.
- **On the map, in 3D and in the exports** the piece lies beside the profile line, where its
  channel ran: at the positions of that channel's own traces when the radargram has
  coordinates, else beside the line by the channel's distance. Mark the apex of a hyperbola
  in every channel and the map shows a row of points across the swath.
- The form that comes up when a piece is drawn names its channel, such as *Drawn on channel
  6 of LA0001*. Click a piece with **Pan**: its details say **Drawn on: Channel 4**, as the
  row names the channel.

With **Show Channels as Separate Layers** a piece has its full strength while its channel's
row is ticked, and a new piece belongs to the channel that is ticked when it is the only one
(with several ticked it belongs to none).

Pieces drawn on a profile without channels, and pieces drawn before Groundwork kept the
channel, belong to no channel: they are drawn at full strength on every channel and lie on
the line. When a channel's radargram is removed from the profile, its pieces stay and are
shown like that too. Nothing is linked from channel to channel or from profile to profile:
each piece is its own.

### The same setting for many profiles

A survey of many swaths does not have to be set one by one. Set the option on one radargram,
then right-click its row → **Apply to Other Profiles** and choose what to give: **Display…**
(the look), **Velocity…**, **Time Zero Source…** or **Shown Channel…**. A list shows the
profiles the setting can go to, all ticked; untick the ones to leave out. The dialog says what
OK will change, with counts, and one line in the message bar says what was done. Only that
setting is copied. A time zero is never copied as a number: with **First arrival** every
radargram gets the arrival measured in its own file, with **From the file** what its own file
states. **Shown Channel…** goes by the channel number; a swath without that number keeps its
channel. **Ctrl+Z** in the section panel takes the whole application back in one step: the
**Undo** and **Redo** buttons name the step in their tooltips (*Undo: Show Channel on Other
Profiles*), and taking it back or doing it again says so in one line of the message bar.
The row's menu of a radargram has no **Apply Style to All Sections**: **Apply to Other
Profiles › Display…** does it, for the profiles you tick.

For heights, **Reference Height…** offers, unticked, *Also give it to the N other profiles
without heights*: ticked, they get the same height at the same distance in one step that
Ctrl+Z takes back. The choice of **Stations** or **DEM** goes to other profiles by **Apply to
Other Profiles…**, the last entry of the **Topography** list. An elevation model chosen in
**Context Layers…** serves every profile at once and needs no copying.

### Removing a channel, files not found

Right-click the row of a swath → **Remove Channel 1 from Profile…** takes that one radargram
off the profile; the other channels stay, and the file stays where it is. To take the whole
swath away, delete its profile: the question counts its channels (*7 channels (one
swath)*).

When files of a swath's channels are not found, the row shows a warning sign (its tooltip
says how many) and one line under the section names them, such as *2 of 7 channel files of
LA0003 are not found (LA020003.DT, LA050003.DT)*; the full paths are in its tooltip. When
the channel on screen is one of them, the section says so in its middle. Right-click the
row → **Locate File…**: choose one of the files where it is now, the others are looked for
in the same folder.

## Time slices

A time slice is a map of how strong the reflections are in one time window, made from many
radargrams at once: dense parallel lines, or the channels of an array. Walls, pits, pipes and
fills that are hard to follow from one radargram to the next show as shapes on the map. The
slice is a raster layer (a GeoTIFF beside the Groundwork project) in the group **Time slices**,
and you style it in QGIS like any raster.

A slice is a picture made from the radargrams, not data. The radargrams are not changed.
A slice is not made again by itself: after you move a profile's line, change a channel's
distance beside the line or a radargram's time zero, remove a radargram or delete a profile,
the slices made before
show the old state. Groundwork says so where it asks or reports the change; run
**Time Slices…** again with the same window to write over them.

1. Add the radargrams to their profiles, each with its **time zero**. The time window is
   counted from each radargram's own time zero, so a wrong one puts that radargram at another
   depth than its neighbours.
2. For the channels of an array: put the channels of one swath on one profile with their
   offsets beside the line ([Array radar: swaths](#array-radar-swaths) does this for many files
   at once), or type for each how far its antenna ran beside the line, under **Beside the
   line (m)** in Add Data or in [Dataset info](dataset-info.md) (a channel placed by its
   own coordinates shows the distance measured from them, which is not typed). Positive is to the left of
   the direction of travel: with
   the profile along the middle antenna and antennas 12 cm apart, the neighbours are 0.12 m
   and −0.12 m, the next ones 0.24 m and −0.24 m. The radargram is drawn the same in its
   section; only the slice uses the number.
3. **Groundwork → Time Slices…**. Tick the profiles, type the window **From** and **To** in ns
   after time zero, and press **OK**. The slices are made in the background (QGIS's task
   button at the bottom shows the progress and can cancel) and a message says what was added.

| Part | What you choose |
|---|---|
| Profiles | Whose radargrams go into the slice. **Select All** and **Deselect All** tick or untick every profile at once; the count beside them says how many are ticked |
| Time Window | **From** and **To** in ns after time zero. When all radargrams have the same velocity, the line below gives the window as depth. **Number of slices** above 1 makes that many slices of the same thickness one after the other, each a layer of its own |
| Grid | **Cell size**: all traces that fall into a cell are averaged; not below 1 cm. **Fill gaps up to**: empty cells this close to a cell with traces take the mean of their neighbours, so the strips between lines or channels close; 0 leaves them empty |
| Picture | Three steps that only change the picture, all on at the start (below) |

The steps under **Picture**:

- **Remove drift (dewow)** takes the slow drift off each trace, as a running mean over the
  window beside it. The window offered fits the antenna: 1.1 periods of its frequency, measured
  from the traces when the file does not state it. **Automatic** fits it to each radargram.
- **Remove background (mean trace of each line)** takes away what all traces of a radargram
  share: the antenna's ringing, which would otherwise fill the slice. A flat layer that runs
  along a whole line is the same in every trace too and vanishes from the slice. Read such a
  layer in the profile.
- **Level lines and channels** scales each radargram, then each profile, to the same median.
  The antennas of an array and the swaths of a survey differ in strength as a whole, and
  without this step they show as stripes.

What to keep in mind when reading a slice:

- It is levelled, so it shows where reflections are stronger or weaker than around them. It
  is not a measure of amplitude: do not compare its numbers between two surveys, or with the
  amplitudes in a radargram.
- A slice is as good as the positions of its traces. A line recorded with a distance wheel
  rarely has exactly the length of its profile line; over tens of metres the traces then
  drift by decimetres against a line measured with GPS, and small objects smear between
  neighbouring lines. [Fit the file between two points](#fitting-a-file-between-two-points)
  of its profile when you know where it started and ended.
- The same window made again replaces its file and layer, with the style you gave it. Slices
  of other windows stay. The files are named after their window, such as `slice_20-32ns.tif`,
  in the folder `<project>_slices` beside the Groundwork project.
- A radargram that cannot be read is left out, and the message names it.

## In Dataset info, on plates and in 3D

- **[Dataset info](dataset-info.md)** shows the antenna, the number of traces and samples and
  the time window, and edits the velocity (or dielectric constant), time zero and
  [where it comes from](#from-the-file-or-the-first-arrival), where time zero lies, the smoothing of the ground and how far the antenna ran beside the line (for
  [time slices](#time-slices)). One line names the display steps the picture is shown with and
  their settings, e.g. "Display: time zero 3.7 ns, dewow 7.4 ns, background (whole line),
  AGC 18.5 ns; clip 98 %". They change the picture only; the traces in the file are unchanged.
  For a channel of an array radar the line says that the swath shares the look and one clip.
- **[Report plates](plates.md)** draw the radargram in its frame with a small *Amplitude* key,
  and the line under the section states the velocity.
- **[The 3D view](3d-view.md)** shows a radargram as a section picture under its profile.
- **Interpretation**: draw reflectors and objects with the
  [interpretation tools](interpretation.md), as on any section. On the channels of an array
  radar a piece [belongs to its channel](#interpreting-on-a-channel).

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

Good to know:

- GSSI stores 8- and 16-bit samples as unsigned numbers. Groundwork subtracts the middle value
  (128 or 32,768), so the amplitudes swing around zero. Nothing else is done to them.
- The first two samples of each GSSI scan are a scan counter and marks, not radar data. They
  lie before time zero.
- Not read: GPS files beside GSSI files (`.DZG`), the GPS fields of pulseEKKO traces, marks,
  and other makers' formats (MALÅ `.rd3`/`.rd7`, IDS, ImpulseRadar, 3D-Radar). Export these as
  SEG-Y to load them as a reflection section.
- No processing: no migration, no velocity analysis. The display options, the band-pass
  among them, change only the picture.
- One velocity per radargram.

The readers were checked against 150 real GSSI files (16-bit, 100, 270 and 400 MHz) and four
pulseEKKO lines (250 MHz) of the dataset the pictures come from: Grützner, C. et al. (2020):
Geophysical survey (GPR, ERT, magnetic) on active faults in Slovenia and Italy. PANGAEA,
<https://doi.org/10.1594/PANGAEA.922902>, CC BY 4.0. The resistivity models in the pictures
were inverted with pyGIMLi from the authors' readings for these pictures; they are not the
authors' results.
