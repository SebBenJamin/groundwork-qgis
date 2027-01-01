# Array radar

An array radar records a **swath** at a time: several antennas side by side, recorded in one
go along one line. Each antenna's radargram is a **channel**, in a file of its own. Groundwork
keeps **one profile per swath** and **one radargram per channel** on it, each with how far its
antenna ran beside the line. You step through the channels in the section, mark what you see
on each one, and make time slices of the whole survey for the map.

![Profile NA0007 of the Pompeii survey in the section panel: channel 4 of 7 of an IDS GeoRadar array, hyperbolas in the top metre, and in the Layers list one row for the swath with the arrows and "Channel 4 of 7 · on the line"](../../images/howto/array-section.jpg)

*One swath of a 7-channel array, channel 4 on screen. Data: Santoro et al. 2026, Archaeological
Prospection, <https://doi.org/10.1002/arp.70066>; Zenodo record 20817026, CC BY 4.0.*

Nothing is merged: every file stays a radargram of its own, and the files are never changed.
The single radargram, its velocity, time zero and display steps are described in
[Ground-penetrating radar](gpr.md); this page adds what is different for an array.

## Which instruments

Groundwork reads the channel files itself, without an extra library, and SEG-Y exports with
the library segyio:

| Instrument | Files | Tested with |
|---|---|---|
| IDS GeoRadar Stream-X | `.dt` as recorded, `.d00` processed copies; coordinate files `<file>.gps.sav` | 931 channel files of a 7-channel array |
| ImpulseRadar | `.iprb` with `.iprh` | files of a Raptor-45 |
| Sensors & Software pulseEKKO array | `.DT1` with `.HD`, a GPS fix in every trace | files of a multi-channel array |
| Any array exported as SEG-Y (with segyio) | one `.sgy` per channel, or one `.sgy` with every channel of a pass; positions in the trace headers | MultichannelGPR exports of a 16-channel MALÅ MIRA; Kontur Examiner exports of a 20-channel 3D-Radar array |

Other arrays have not been tried. A file that does not fit is refused with a message that names
it and says why; Groundwork never guesses a layout. See [What is covered](gpr.md#what-is-covered)
for the formats in detail.

## Add the channel files

**Groundwork → Add Data…**, **Browse…**, and choose all channel files of the swaths together,
also hundreds at once. The **Files** table lists them swath by swath and channel by channel,
and the line above it says what **Add** will do, such as *2 swaths, 14 radargrams: 2 new
profiles from the coordinate files*.

![Add Data with the 14 IDS GeoRadar files of two swaths: each row proposes New profile: LA0001 or LA0002, with Beside the line (m, + left) from 0.36 m right to 0.36 m left, its own Time Zero and the Status Ready; below, the velocity 0.112 m/ns, A coordinate file with the rule .gps.sav, and the columns proposed from the file's content](../../images/howto/array-add-data.png)

*Data: Santoro et al. 2026, Archaeological Prospection, <https://doi.org/10.1002/arp.70066>;
Zenodo record 20817026, CC BY 4.0.*

In the picture, channel 3 of each swath has a time zero of 12.83 ns, the others 3.69 to
4.04 ns. This is no fault: that antenna records about 9 ns later, the direct wave and the
reflections alike, and the survey software shifts it by the same amount. This is why each
channel gets its own time zero.

1. Type the **Velocity** once: it is used for every file. Groundwork assumes none.
2. Under **Traces are placed by**, choose **A coordinate file** or **Positions in the file
   (GPS)** when the files have positions ([below](#with-coordinate-files)).
3. Check the **Profile** and **Beside the line (m, + left)** columns, and the **Status** of each
   row.
4. Press **Add**. With five files or more a progress window counts them (*Adding file 37 of
   98…*). All files are saved together at the end: **Cancel** adds none of them, and the
   dialog stays open with your choices, so you can press **Add** again.

With many SEG-Y files, already looking at them after **Browse…** counts them in a progress
window (*Looking at file 12 of 320…*); **Cancel** there keeps the files chosen before.

What the columns say:

- **File**: which swath and channel. ImpulseRadar names them in the file name (`…_001_A03` is
  channel 3 of swath `…_001`). IDS GeoRadar files carry the channel in their header and the
  swath in the name (`LA040034.dt` is channel 4 of swath `LA0034`). The files of a pulseEKKO
  swath are those with the same number of traces and the same time of the first trace; the
  note above the table says how they were grouped. A file that fits no swath is an ordinary
  line and sits below the swaths.
- **Profile**: every channel of a swath proposes the same profile, an existing one named like
  the swath, else **New profile: *swath***. Change any row.
- **Beside the line (m, + left)**: how far that antenna ran beside the profile's line,
  **positive to the left** of the direction of travel. It comes from the file's header where the header
  states it. IDS GeoRadar states the side; ImpulseRadar gives the position (`CH_X_OFFSET`)
  but not which side is positive, so Groundwork takes it as left and says so above the table:
  check it against a known feature. An empty cell means the file does not say; the radargram
  is then taken to lie on the line.
- **Time Zero**: each file's own, from its header or measured in its traces, marked
  *(from the file)* or *(first arrival)* as in the **Source** list. The field above the table
  shows the first file's value. See [Time zero](#time-zero).
- **Status**: *Ready*, or why not. A file that is already a dataset of the chosen profile (the
  same file, or a copy with the same content) reads *Already on this profile* and is left out,
  so choosing a folder again adds only what is new.

A pulseEKKO array records every pair of transmitter and receiver, and two pairs can lie at the
same place across the swath. They are different records: each stays a radargram of its own,
and the table adds the antennas' separation to the names (*antennas 1.8 m apart*), so you can
leave out the ones you do not want: set their **Profile** to *Choose a profile…*.

### With coordinate files

Many arrays save a table with the position of each trace beside every channel file, such as
`LA040034.dt.gps.sav`. Choose **A coordinate file** under **Traces are placed by**:

- **Each file's coordinate file** is the rule for its name: what is added to the radar file's
  name (`.gps.sav`), or with `{stem}` what replaces its suffix (`{stem}.csv`). Groundwork fills
  in the rule that finds a table of numbers beside most of the files; a log of NMEA sentences
  beside one file does not count. The line below shows what the rule gives for the first file.
- The layout and the columns (trace number, easting, northing) are chosen once, on the first
  file, and apply to every file. When the content makes them clear, Groundwork proposes them
  and says so: check them in the **Preview** at the bottom.
- A file whose coordinate file is missing says so in its **Status** and is left out; the others
  are added. The line above the table counts both.

Each swath then gets a **new profile along the track of its middle channel**. Every channel is
placed by its **own** coordinates, and its distance **Beside the line** is measured from them,
to the centimetre, and shown in words, such as *0.36 m right*; it cannot be typed over. When
the header states another distance by more than 5 cm, the row's tooltip says so and the
measured one is used.

On 98 channel files of 14 swaths, a time slice made this way matched a slice made at every
trace's own GPS position closely (correlation 0.99, positions within 2 cm).

### With the positions in the file (GPS)

pulseEKKO array files hold a GPS fix in every trace, shifted to that file's antenna, and need
no coordinate file. Choose **Positions in the file (GPS)**; it is offered only when the files
have them. The positions are WGS84 and are turned into the project's coordinate system.
Everything else is as with coordinate files. Traces without a fix are placed between the
fixes, and Dataset info says how many.

### SEG-Y from array radars

Survey software often exports an array as SEG-Y with each trace's position in its header.
Groundwork reads it with the library segyio ([install it when asked](reflection-sections.md#segyio))
and needs no coordinate file. Two layouts come in:

- **One file per channel**, such as `Line_009_C1.sgy` … `Line_009_C16.sgy`
  (MultichannelGPR). Choose all channel files; the files of one swath are those with the same
  number of traces and samples and the same sample interval, and the end of their names
  (`_C1`) gives the channel.
- **One file with every channel of a pass**, such as `2025-01-17-004.sgy` (Kontur Examiner:
  in-line = channel). Choose the file: the table lists one row per channel
  (*2025-01-17-004.sgy, channel 3*). Each channel becomes a radargram of its own that reads
  its traces from that one file; the file is not split or copied, and Package Project takes it
  once.

**Method** is GPR when the file says it holds radar; **Traces are placed by** is **Positions in
the file**. Check two things above the table:

- **Sample interval**: the reading of the file's interval field and why it was taken, such as
  *0.0967 ns (967 read as tenths of a picosecond)* because a text file of the same name beside
  it says so. Choose another reading when the time window looks wrong.
- **CRS**: the one the file's text header names, else the project's, proposed for you to
  check.

Every swath gets a new profile along its middle channel, and each channel's distance **Beside
the line** is measured from its positions, as with coordinate files. Time zero is each
channel's first arrival. The elevations in the headers are not used ([Heights](#heights)).

### Without coordinates

Without positions there is no line to make a profile from, and Groundwork invents none: the
**Status** says *No profile yet*. Make the profiles with **Groundwork → New Profile…** while
Add Data stays open. Each new profile is offered in the rows at once, and the channels of each
swath go to the profile their name points to, with the header's distances in **Beside the
line (m)**.

### A swath that turns back

A swath need not be straight. When it bends, circles at the start or comes back beside itself,
the traces are placed in the order they were recorded, so the way back is placed on the way
back. The line of a new profile follows the track as walked. Time slices put each trace of a
channel placed by coordinates at its own position, so the bends are where they were.

### Heights

The swaths come in as local sections, in depth below the ground, like the picture at the top.
The height column of a coordinate file is not read. To stand the swaths on real ground:

- choose an elevation model in **Groundwork → Context Layers…**: it serves every profile at
  once, or
- give a profile a [reference height](reference-height.md); the dialog offers, unticked, to
  give the same height to the other profiles without heights.

## Step through the channels

A swath shows **one channel at a time**. In **Layers** its channels share one row: the name of
the channel shown, and under it which one it is and where it ran, such as *Channel 4 of 7 ·
on the line* or *Channel 6 of 7 · 0.24 m left*. The channels are counted as their files number
them, whichever side of the line they ran on. Where the files state no numbers (pulseEKKO
arrays), the row reads *4 of 7* and counts from the left of the line to the right.

To step to the next or the previous channel:

- the arrows **◀ ▶** in the row (hold one down to run on);
- the **Left** and **Right** arrow keys while the section panel has the keyboard: click the
  section or one of the arrows first;
- **Shift+Page Up** and **Shift+Page Down** (Page Up and Page Down alone step through the
  profiles);
- the mouse wheel over the row.

The view stays while the radargram changes: zoom, depth range and vertical exaggeration are
kept, so a reflection can be followed from channel to channel. Stepping stops at the first and
the last channel. The channel shown is kept with the project for each profile. The readout
names the channel first: *Channel 6 (LA060001): -1027 · trace 12 · 10.0 ns · 0.50 m below the
ground*.

The channels of a swath have **one look**: what you set in **Display…** on the channel shown
holds for all of them. With **Clip at** in percent, one clip is worked out for the whole
swath, so the same amplitude has the same colour on every channel, and a weak channel looks
weak. Time zero and velocity stay each channel's own.

To lay two channels over each other, right-click the row and tick **Show Channels as Separate
Layers**: each channel has a row of its own again, with its own tick, opacity, look and clip.
Untick it on any of them to get the one row back.

Another radargram on a swath's profile, such as a single line recorded with another antenna,
keeps a row of its own.

## Section and map

While a swath is open in the section panel, the map shows where the channel on screen ran: a
line in QGIS's selection colour along the channel's own positions. The marker that follows the
mouse over the section lies on that line. Both follow each step to another channel. They are
only drawn on the map: they are not a layer and are not saved.

![Above, the map turned along swath LA0030: a time slice in grey over the orthophoto, the track of channel 4 as a yellow line and a red marker where it crosses a long dark line. Below, the section panel with the radargram of channel 4: a red guide line at 39.5 m through a hyperbola, and the readout of that point](../../images/howto/array-linked.jpg)

*The radargram of channel 4 below, its track on the map above (turned along the swath), and
the marker where the guide line stands. Data: Santoro et al. 2026, Archaeological Prospection,
<https://doi.org/10.1002/arp.70066>; Zenodo record 20817026, CC BY 4.0.*

The other way round: switch on **Pick Profile on Map** (the button next to the **Profile**
list) and click an anomaly on the map. The swath opens with the channel that ran nearest to
the click; on the swath already open only the channel changes and the view stays. The click
must be within ten pixels of a channel's way, so zoom in where swaths lie close. **Esc** ends
picking.

![A time slice in grey over the orthophoto of the Palestra Grande, the track of the channel shown as a yellow line across it and the red marker of the mouse position on it](../../images/howto/array-map.jpg)

*Time slice 10–16 ns over the orthophoto, the shown channel's track and the marker.
Data: Santoro et al. 2026, Archaeological Prospection, <https://doi.org/10.1002/arp.70066>;
Zenodo record 20817026, CC BY 4.0.*

When you move a profile's line, channels placed by their own coordinates stay where they were
recorded, and their distance beside the new line is measured again.

## Interpret on a channel

Many objects show in one or two channels only. So a piece you draw with the
[interpretation tools](interpretation.md) while a channel is shown **belongs to that channel**.

![The same stretch of NA0007 twice: on channel 4 an orange point marks the apex of a hyperbola at full strength; on channel 6 the same point is drawn paler, because it was drawn on channel 4](../../images/howto/array-channels.jpg)

*Data: Santoro et al. 2026, Archaeological Prospection, <https://doi.org/10.1002/arp.70066>;
Zenodo record 20817026, CC BY 4.0.*

- **In the section** a piece is at full strength on its own channel and paler on the others,
  in the same style. Stepping through, you see which marks belong to the channel in front of
  you.
- **On the map, in 3D and in the exports** it lies where its channel ran, not on the line. Mark
  the apex of a hyperbola in every channel and the map shows a row of points across the swath.
- The form that comes up when you draw names the channel (*Drawn on channel 6 of LA0001*), and
  a click on a piece with **Pan** says *Drawn on: Channel 4*.

With **Show Channels as Separate Layers**, a new piece belongs to the channel that is ticked
when it is the only one ticked. Pieces drawn on profiles without channels, or before
Groundwork kept the channel, belong to no channel and lie on the line. A piece whose channel
is removed stays and goes back to the line. Nothing is linked from channel to channel: each
piece is its own.

## Time zero

Each channel has its own time zero, because the channels of an array do not all start at the
same time. **Source** beside the field says where it comes from: **From the file** (the
instrument's or the survey software's value), **First arrival** (measured in the traces) or
**Set by you**. Where the two differ by more than 1 ns, one line gives both and what the
difference means in depth.

![Dataset info of an IDS GeoRadar processed copy: time zero 6.5 ns with Source From the file, and the line "The file states 6.50 ns; the first arrival is at 3.87 ns. The difference is 15 cm at 0.112 m/ns."](../../images/howto/array-dataset-info.png)

*Data: Santoro et al. 2026, Archaeological Prospection, <https://doi.org/10.1002/arp.70066>;
Zenodo record 20817026, CC BY 4.0.*

In **Dataset info…** of a channel, tick **For all … channels of this swath** to take the same
source for every channel: each gets its own value, its own file's or its own first arrival.
What the two mean for depth is in [From the file, or the first
arrival](gpr.md#from-the-file-or-the-first-arrival). Use one of them for the whole survey.

## The same setting for many profiles

A survey of many swaths is not set one by one. Set the option on one swath, then right-click
its row → **Apply to Other Profiles** and choose **Display…** (the look), **Velocity…**,
**Time Zero Source…** or **Shown Channel…**.

![Apply to Other Profiles for the display of NA040007: the profiles in a list, all ticked, Select All and Deselect All, and the line "This display will be given to 924 radargrams of 132 profiles"](../../images/howto/array-apply.png)

*Data: Santoro et al. 2026, Archaeological Prospection, <https://doi.org/10.1002/arp.70066>;
Zenodo record 20817026, CC BY 4.0.*

The list shows only the profiles the setting can go to, all ticked; untick the ones to leave
out. The dialog says what **OK** will change, and one line in the message bar says what was
done. Only that setting is copied:

- a time zero source is never copied as a number: each radargram gets its own file's value or
  its own first arrival;
- **Shown Channel…** goes by the channel number; a swath without that number keeps its channel.

**Ctrl+Z** in the section panel takes the whole step back. For heights, see
[Heights](#heights); the choice of **Stations** or **DEM** goes to other profiles with
**Apply to Other Profiles…**, the last entry of the **Topography** list.

## Time slices

**Groundwork → Time Slices…** makes maps of reflection strength in chosen time windows
from the radargrams of the ticked profiles, all channels of all swaths at once: tick
**Select All** for the whole survey. Each slice is a GeoTIFF beside the project and a
raster layer in the group **Time slices**. The window counts from each channel's own
time zero, and channels placed by coordinates go into the slice at their own positions.
The dialog and how to read a slice are described in
[Time slices](gpr.md#time-slices).

## In 3D, on plates, in exports and packages

- **[Show in 3D…](3d-view.md)** lists a swath as one row and stands the picture of the channel
  the section shows where that channel ran. All section pictures of a 3D view share one amount
  of memory: up to 8 are drawn in full detail, more are drawn coarser. Neighbouring swaths lie
  about a swath's width apart, so many of them hide each other anyway: choose a few to look
  at.
- **[Report plates](plates.md)** take the channel the section shows, and the line under the
  frame says which (*Channel 4 of 7 · 0.12 m left of the line*).
- **[Export for Other Programs…](export.md)** writes the interpretation with a column
  **channel**. Radargrams and time slices are not part of that export; the slices are GeoTIFFs
  beside the project already.
- **[Package Project…](projects-and-profiles.md#pass-a-project-on)** takes every channel file
  and the time slices along.

## Remove a channel, files not found

Right-click the row → **Remove Channel 1 from Profile…** takes that one radargram off; the
file stays where it is. To remove a whole swath, delete its profile: the question counts its
channels (*7 channels (one swath)*).

When files of a swath are not found, the row shows a warning sign, and a line under the section
names them (*2 of 7 channel files of LA0003 are not found (…)*). Right-click the row →
**Locate File…** and choose one of them where it is now: the others are looked for in the same
folder.

## What is not there

- **No migration and no processing that changes data.** Dewow, band-pass, background removal,
  gain and AGC change the picture only; the traces in the files stay as recorded.
- **Heights do not come from the coordinate files.** Use an elevation model or a reference
  height ([Heights](#heights)).
- **Tested instruments only**: IDS GeoRadar, ImpulseRadar and pulseEKKO arrays and the SEG-Y
  exports as listed [above](#which-instruments). Files of other arrays have not been tried.
- **SEG-Y**: 3D volumes (binned grids) are refused; the vendors' raw files (such as `.3dra`)
  and navigation files (`.3drnav`) are not read.
- One velocity per radargram.

The pictures on this page show the IDS GeoRadar survey of the Palestra Grande in Pompeii:
Santoro, V. et al. (2026): Investigating Pompeii Subsoil Using Geomatics and Geophysics Merged
Analyses. Archaeological Prospection, <https://doi.org/10.1002/arp.70066>. Data: Zenodo,
<https://doi.org/10.5281/zenodo.20817026>, CC BY 4.0. The slices were made with Groundwork
from the authors' raw files; they are not the authors' results.
