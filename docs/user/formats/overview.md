# Methods and formats

Which methods Groundwork works with, which files it reads, and what it writes.

## Methods

| Method | What you can bring in | Shown as |
|---|---|---|
| **ERT** (resistivity) | inversion models; measured readings; the misfit of an inversion | resistivity section (Ω·m); readings and misfit as pseudosections |
| **IP** (induced polarization) | the IP values of the same files: chargeability, phase or polarizability models; measured IP readings; their misfit | section in the file's unit (mV/V, mrad, %); readings and misfit as pseudosections |
| **Seismic refraction** | velocity models, from any program that writes one of the formats below | Vp section (m/s), with its ray coverage if the file has one |
| **Seismic reflection** | processed sections (stack, migrated or depth section) as SEG-Y | the section in depth, in grey or any colour ramp |
| **GPR** (ground-penetrating radar) | radargrams in GSSI, pulseEKKO, ImpulseRadar and IDS GeoRadar files and as SEG-Y, also the channels of array radars | the radargram in depth, hung from the ground line |
| **TEM** (transient electromagnetics) | inverted sounding models | resistivity columns on every profile nearby; filled between on request |
| **VES** (vertical electrical soundings) | inverted sounding models | resistivity columns on every profile nearby; filled between on request |
| any other method | a model or grid as a text table | a section of the value you name, with its unit |

Radar in other makers' formats loads when exported as SEG-Y: as a radargram when the file says
it holds radar, or when you choose **Method: GPR** ([SEG-Y radargram](#seg-y-radargram)).

Everything is 2D: one section along one profile line. 3D models and 3D electrode layouts are refused with a message. Soundings are the exception: they are points on the map, imported once and shown on every profile near them ([Soundings](../howto/soundings.md)).

## Files you add with Add Data

**Groundwork → Add Data…** recognises these formats by their content (some also by their name). A file that fits none of them can still be read as a [text table](#any-text-table).

| Format | Typical file | Method | What it brings in |
|---|---|---|---|
| [R2 / ResIPy model](#r2-resipy-model) | `f001_res.dat` | ERT, IP | model; from a cR2 result also the phase |
| [VTK (legacy, ASCII)](#vtk-legacy-ascii) | `*.vtk` from ResIPy, pyGIMLi, BERT, Refrapy | ERT, IP or seismic refraction | model, with coverage or sensitivity |
| [ZondRes2D XYZ](#zondres2d-xyz) | model exported as XYZ text | ERT | model |
| [ZondRes2D data](#zondres2d-data) | `*.z2d` | ERT, IP | measured readings; the model saved in the file |
| [RES2DINV result](#res2dinv-result) | `*.INV` | ERT | model, with the block sensitivity |
| [Refrapy velocity model](#refrapy-velocity-model) | `<line>_xzv.txt` | seismic refraction | model, with ray coverage and geophone positions |
| [pyGIMLi / BERT data](#pygimli-bert-data) | `*.data`, `*.ohm`, `*.dat` | ERT, IP | measured readings; with a response file, the misfit |
| [R2 / ResIPy misfit](#r2-resipy-misfit) | `f001_err.dat` | ERT, IP | misfit, observed and calculated readings |
| [SEG-Y](#seg-y) | `*.sgy`, `*.segy` | seismic reflection | processed section, with the trace positions when the file has them |
| [SEG-Y radargram](#seg-y-radargram) | `*.sgy`, `*.segy` | GPR | radargram, or each channel of an array pass, with the trace positions from the headers |
| [GSSI radar](#gssi-radar) | `*.DZT` | GPR | radargram, with the distances from the survey wheel |
| [GSSI Flex NX radar](#gssi-flex-nx-radar) | `*.nx` | GPR | radargram, with the distances, the dielectric constant and time zero from the file |
| [pulseEKKO radar](#pulseekko-radar) | `*.DT1` with `*.HD` | GPR | radargram, with the positions and time zero from the header |
| [ImpulseRadar radar](#impulseradar-radar) | `*.iprb` with `*.iprh` | GPR | one channel as a radargram, with the distances and time zero from the header |
| [IDS GeoRadar array file](#ids-georadar-array-file) | `*.dt`, `*.d00` | GPR | one channel as a radargram, with the distances from the file |
| [Any text table](#any-text-table) | `*.csv`, `*.txt`, `*.xyz`, … | any | model, with the columns you assign |

The **Method** row in Add Data is preselected from the file (a velocity file proposes Seismic refraction, a SEG-Y file Seismic reflection or, when it says it holds radar, GPR, a radar file GPR). Choose **IP** to read a file's IP values in place of its resistivity ([IP values](#ip-values)). How the file is placed on its profile line is in [Add data](../howto/add-data.md#where-the-line-runs).

### IP values

A file with IP values gives two datasets on the same profile: its resistivity and its IP values. **Method: ERT + IP** adds both in one go; the second dataset gets the name with *IP* at its end. **Method: IP** adds the IP values alone, **ERT** the resistivity alone.

| File | What is read under IP | Unit |
|---|---|---|
| pyGIMLi / BERT data | the column `ip` (else `ma` or `phi`); with the IP response file, the misfit | the column's unit (`ip/mrad`, `ip/mV/V`); none when the file names none |
| VTK model | the array `ip`, or one named chargeability, phase or polarizability | the unit in the array's name, e.g. `Phase(mrad)`; none when it names none |
| ResIPy cR2 result `f001_res.dat` | the phase | mrad |
| ResIPy cR2 misfit `f001_err.dat` | observed and calculated phase | mrad |
| ZondRes2D data `*.z2d` | apparent polarizability `eta_a` | % |
| any text table | the value column, with the quantity set to Chargeability or Phase | as you set it |

![A resistivity model and the IP model of the same line, one above the other](../../images/howto/ip-section.jpg)

*A modelled line made for this picture with pyGIMLi, not field data.*

- IP values are drawn on a linear colour scale, since they can be zero or negative.
- An IP misfit is the difference calculated − measured in the file's unit, not a percentage.
- pyGIMLi writes `ip` without a unit: it is chargeability for time-domain data and phase for frequency-domain data. Groundwork shows such values as *IP* without a unit and does not guess.
- The IP response file is looked for by its name: one with `ip` in it, such as `line_ip_response.vector`. A resistivity response is never taken for it; without an IP response the measured IP values come in alone.
- A file without IP values is refused under IP, with the reason.

How resistivity and IP are added, compared and shown is in
[Resistivity and IP](../howto/ert-ip.md).

### R2 / ResIPy model

- One row per cell centre: `x  z  resistivity  log10(resistivity)`, no header, z as elevation.
- Recognised by the name `f001_res.dat` (any three digits) or, when renamed, by four columns where the fourth is the log10 of the third. The digits are kept as the iteration.
- The five-column 3D result (`x y z ρ log ρ`) is refused.
- A cR2 result (`x  z  magnitude  phase  …`) is read too: the magnitude as resistivity, the phase under IP.

### VTK (legacy, ASCII)

- `# vtk DataFile` header, `ASCII`, `DATASET UNSTRUCTURED_GRID`, with triangle and quad cells: the mesh is drawn as it is, cell by cell.
- The value: an array named *velocity* is a refraction model; otherwise the linear *resistivity* array (not its log10); otherwise the first array.
- Coverage: a *coverage* or *sensitivity* array (BERT, ResIPy) is used to fade the unresolved parts; for a velocity model, the ray coverage.
- Not read: binary VTK, the VTK 5.1 layout (OFFSETS / CONNECTIVITY), other cell types, VTU/XML files.

### ZondRes2D XYZ

- Header like `#X  Z  log_Rho  Rho  X,m  Y,m`: distance, Z, log10 resistivity, resistivity; further map columns are ignored.
- Recognised by content: the third column is the log10 of the fourth (R2 files have it the other way round).
- Z counts as depth when the header says *depth*. Otherwise choose its meaning under **Z means** in Add Data.

### ZondRes2D data

- The program's data file (`*.z2d`): a first line naming the columns (`C1 C2 P1 P2 ro_a res …`), then one reading per line with the electrode positions in metres along the line. A `*` stands for an electrode that is not there (pole arrays); decimal commas are read.
- The measured value is the apparent resistivity `ro_a`. A file with resistances only (`res`) gets the apparent resistivity of electrodes on flat ground; with topography, water or buried electrodes such a file is refused, because that geometric factor is not worked out here.
- Apparent polarizability (`eta_a`, in %) comes in under **Method: IP**.
- Every reading is kept: the weight column is not applied.
- **The model saved in the file**: when the file was saved with a model, choose *ZondRes2D data (.z2d): the model saved in the file* under **Format**. Each cell is drawn as the file gives it; depths are below the surface, so the model hangs from the profile's heights. A file saved before the inversion holds the starting model (one value everywhere).
- The file's own topography is not used: heights come from the profile, as for every other file.
- Not read yet: files with several IP time or frequency channels, time-lapse files (`res1 res2 …`), the polarizability model, and the program's binary project files. For those, export the model as [XYZ text](#zondres2d-xyz).

### RES2DINV result

- The result file RES2DINV saves after an inversion (`*.INV`), not the data file (`*.dat`) that goes into it.
- Every model block is drawn as the file gives it: its edges, its layer, its resistivity. The last iteration is read; its RMS error is kept with the dataset.
- Depths are below the surface: the model hangs from the profile's heights.
- The file gives the last layer no bottom. It is drawn as thick as the layers grow, as RES2DINV draws it.
- The block sensitivity table at the end of the file is used to fade the weakly resolved parts.
- Read so far: resistivity results without IP, as RES2DINV 3.54 and 3.58 write them, in the usual array formats and in the general array format, with or without topography. The file's own topography is not used: the model hangs from the profile's heights. A robust inversion's absolute error is shown as that, not as RMS. A result with IP values is refused. The readings and the calculated apparent resistivities in the file are not shown yet.

### Refrapy velocity model

- Refrainv's **Save results**: the header `x z velocity converage standardized coverage sc_v` (Refrapy's own spelling) and one row per cell centre.
- Velocity in m/s and the ray coverage come in; the lowest coverage Refrainv counts as resolved becomes the default fade threshold.
- `<line>_topography.txt` next to the file gives the shot and geophone positions. Without it the stations are unknown, and the check result says so.

### pyGIMLi / BERT data

- The unified data format: the electrode count and positions (`# x z`), then the readings (`# a b m n rhoa err …`), optionally topography.
- The measured value is `rhoa`, else `r` × `k`, else `u` / `i` × `k`. Units in the column names (`err/%`, `u/mV`, `i/mA`) are applied. Comment lines before the electrode count are passed over.
- A file with resistances (or voltage and current) and no geometric factor `k` gets the factor of electrodes on flat ground, said in Dataset Info. With topography, boreholes or any other layout such a file is refused: save it from pyGIMLi with `rhoa` or `k`.
- With a **Response file** (one calculated value per reading, e.g. `response.vector`), the misfit comes in too. Add Data looks for one next to the data file.
- Remote electrodes (far off the line) count as poles. A 3D electrode layout is refused.

### R2 / ResIPy misfit

- R2's error file: a header, then per reading the four electrode numbers, the normalised misfit, observed and calculated apparent resistivity, the weights and a flag.
- The electrodes are numbers only: put ResIPy's `electrodes.dat` next to the file.
- When `R2.out` lies next to it, its final RMS must agree with the misfit read.

### SEG-Y

- A processed 2D section: one trace per CDP (or shot) position, in two-way time or in depth.
  Read with the free library segyio, which Groundwork installs when you ask
  ([segyio](../howto/reflection-sections.md#segyio)).
- Byte order and sample format are found by segyio: standard big-endian files and
  little-endian files both open.
- Trace positions from the CDP, source or receiver fields of the trace headers (with their
  scalar and unit), from a coordinate file (trace or CDP number, easting, northing), or from a
  trace spacing you type.
- A velocity is taken from the text header only when a line names a sound velocity in m/s;
  otherwise you type it.
- Not read: 3D volumes, Seismic Unix `.su` files, navigation files in fixed formats (UKOOA,
  SPS). Unstacked gathers get a warning.

How a section is added, hung in depth and drawn is in
[Reflection sections](../howto/reflection-sections.md).

### SEG-Y radargram

- Radar exported as SEG-Y, read with segyio like a [SEG-Y](#seg-y) section. A file counts as
  radar when its text header names radar (GPR, georadar, radar) or gives its sample interval
  in picoseconds or nanoseconds, or when a text file of the same name beside it states the
  sample interval or time window in ns or ps. **Method** then proposes GPR; choose **Seismic
  reflection** to read it as a section, or **GPR** for a SEG-Y file that says nothing.
- **Sample interval**: SEG-Y keeps it in microseconds, which no radar interval fits, so
  exporters write picoseconds (Kontur), tenths of a picosecond (MultichannelGPR: 967 for
  0.0967 ns) or nanoseconds. Groundwork takes the reading the file states, in its text header
  or the text file beside it; when nothing states it, the reading that gives a radar time
  window. Add Data shows the reading and why, and you can choose another.
- Trace positions from the CDP, source or receiver X/Y of the trace headers, the first pair
  that changes along the traces, with the coordinate scalar applied (a scalar of 2 to 9, which
  the standard does not have, counts as a power of ten: −2 is centimetres). **Positions in the
  file** places the traces by them, no coordinate file needed; Dataset info says which pair
  was taken. Repeated positions are kept as they are. A pair whose Y is 0 throughout and whose
  X runs from 0 is a distance along the line (**Distance in the file**).
- CRS: the one the text header names (an EPSG code or a UTM zone); otherwise the **CRS** field
  proposes the project's for you to check.
- One file with every channel of a pass (Kontur Examiner: in-line = channel, cross-line = scan)
  comes in as one radargram per channel, each read from that file by its traces; nothing is
  split or copied. Channel files of a swath (`…_C1.sgy`, `…_C8.sgy`) are grouped by their
  trace and sample counts, their sample interval and their names. See
  [Array radar](../howto/array-radar.md#seg-y-from-array-radars).
- Time zero: the file states none; each channel gets its own first arrival. The elevations
  in the headers are shown in Dataset info, not used.
- Not read: 3D volumes (binned grids), Seismic Unix `.su` files, vendor raw files (`.3dra`)
  and their navigation (`.3drnav`). Tested with MultichannelGPR exports of a 16-channel MALÅ
  MIRA and Kontur Examiner exports of a 20-channel 3D-Radar array.

### GSSI radar

- Read by Groundwork itself, no library needed. One channel; 8-, 16- or 32-bit samples. The
  unsigned 8- and 16-bit samples are turned into numbers around zero by subtracting the middle
  value; nothing else is done to them.
- Trace distances from the header's scans per metre (the survey wheel). Files recorded by time
  need a trace spacing or a coordinate file.
- The header's dielectric constant is offered as the velocity, marked as an instrument
  setting. Time zero is estimated from the first arrival, for you to check.
- Not read: files with several channels, GPS files (`.DZG`), marks.

### GSSI Flex NX radar

- The `.nx` files of GSSI's Flex NX systems (tested with NX15 scans), read by Groundwork itself. One
  channel; the samples are kept as the file stores them.
- Trace distances from the file's scans per metre. A file that counts in another unit or was
  recorded without a wheel needs a trace spacing or a coordinate file.
- Time zero is the one the file states. The file's dielectric constant is offered as the
  velocity, marked as an instrument setting.
- Marks set on the unit are listed in Dataset Info with their scan and time; they are not
  drawn.
- Not read: files with several channels, map positions.

### pulseEKKO radar

- Sensors & Software's pair of files with the same name: the text header `.HD` and the traces
  `.DT1`. Choose either; the other must lie beside it. Positions in metres.
- Samples of 2 bytes (integers) or 4 bytes (floating-point numbers, tested with files of a
  multi-channel pulseEKKO array). The sample size is the one the trace headers state when the
  size of the file fits it. A header file that says another type (those array files say
  `I*2` for their floats) is wrong about it: the trace headers and the size of the file decide
  and a note in Dataset Info says so. A size the file does not fit (the traces say 4 bytes,
  the size says 2), any other sample size and 4-byte samples that are not numbers are refused
  with the reason.
- Time zero from the header (*TIMEZERO AT POINT*); positions from the traces, else from the
  starting position and step size. No velocity is in the file: you type it.
- GPS positions: array radars write a GPS fix (longitude and latitude, WGS84) into each trace
  header. When nearly every trace holds one, **Positions in the file (GPS)** is offered under
  **Traces are placed by**; the positions are turned into the project's CRS and the traces
  follow the track in the order they were recorded, so a swath that doubles back is placed
  along its whole path. A trace without a fix lies between the fixes before and after it by
  trace number, and a note says how many. Bytes that do not read as longitudes and latitudes
  (older layouts) are not offered, and a note says that.
- Array files: where the trace headers place a receiver and a transmitter across the array,
  the file is one combination of an array. Its offset beside the line is minus the middle of
  the two (positive to the left; the sign is taken from one array, and a new profile measures
  the offset from the coordinates instead). The files of one swath are found by their number
  of traces and the time of day of their first trace (else, and said so, by their names).
  Several combinations of a swath can lie at the same offset: each stays a record of its own,
  and the Files table adds the antennas' separation to the names where it differs. See
  [Array radar](../howto/array-radar.md#add-the-channel-files).
- Two header words differ from the description: the "time window" word holds the sampling
  interval in picoseconds (in every real file seen, of both kinds), which is consistent with
  the header file's time window; only another number is noted. The "time zero adjustment" word
  holds, in array files, one whole sample number in every trace: that is no adjustment and is
  not noted; other numbers are noted and not applied.
- Not read: positions in other units than metres, the NMEA lines in the `.GP2` files beside
  array files (the GPS in the trace headers is used instead).

### ImpulseRadar radar

- ImpulseRadar's pair of files with the same name: the text header `.iprh` and the samples
  `.iprb` (tested with Raptor-45 files). Choose either; the other must lie beside it.
  16-bit samples, kept as the file stores them.
- Each file is one channel of an array and comes in as its own radargram, never merged with
  the others. The time window, the number of samples and traces, the antenna frequency and the
  distance between traces are taken from the header, and time zero from its zero level. A file
  recorded by time instead of by the wheel needs a trace spacing or a coordinate file.
- Chosen together, the channels are listed swath by swath (the file's name without its
  channel, such as `_A03`) with each antenna's offset from the header's `CH_X_OFFSET` in
  **Beside the line (m, + left)**. The header does not say which side is positive: Groundwork
  takes it as left and says so in the dialog; check it against a known feature and change the
  sign if needed. See [Array radar](../howto/array-radar.md#add-the-channel-files).
- No velocity is in the file: you type it.
- Not read: map positions. Refused with the reason: a missing partner
  file, a header without samples or time window, a data file whose size does not fit whole
  traces, other sample sizes, fewer than two traces.

### IDS GeoRadar array file

- The `.dt` files an IDS GeoRadar array writes, and the processed copies the survey software
  makes of them (`.d00`), read by Groundwork itself (tested with files of a 7-channel array,
  raw and processed). The samples are kept as the file stores them.
- Each file is one channel of an array and comes in as its own radargram, never merged with
  the others. Chosen together, the channels are listed swath by swath (a file `LA040034.dt` is
  channel 4 of swath `LA0034`; the channel is the one the file's header states) with each
  antenna's offset beside the line, from the header's antenna positions: in the 98 files of 14
  swaths tested, the offsets agree with the median distance of the GPS positions from the
  middle channel's track, positive to the left of the direction the traces run. The GPS files
  beside the files are read only when you choose them as coordinate files in Add Data. See
  [Array radar](../howto/array-radar.md#add-the-channel-files). The time window and the distance
  between traces are taken from the file. A processed copy's start time ("Move start time")
  is taken as time zero and the filters the software applied are listed in Dataset Info; a
  raw file states no time zero. No velocity is in the file: you type it.
- Not read: map positions, the antenna frequency. Refused with the reason: files whose
  first block is not the header block of these files, files without a time window or with
  other trace layouts, blocks among the traces that are not traces, fewer than two traces.

How a radargram is added, hung and shown is in
[Ground-penetrating radar](../howto/gpr.md#what-is-covered).

### Any text table

Any table of numbers, read with the columns you assign in Add Data:

- **Position**: distance along the line, or map coordinates (easting and northing in any coordinate system);
- **Vertical**: elevation, depth below the surface, or local height;
- **Value**: resistivity, P-wave velocity, or any other quantity with its unit; optionally as log10;
- **Coverage** (optional).

Delimiter, header lines, column names and decimal comma are detected or set by you. The details are in [Add data](../howto/add-data.md#file-format-text-tables-only).

## Files you import as soundings

**Groundwork → Context Layers… → Soundings → Import Soundings…** reads the layer models of TEM
and VES soundings. The format is recognised by the content; a table that is not recognised
gets its columns from you. Add Data does not read these files: given one or several, it
names them and says where to import them. How the soundings are used is in [Soundings](../howto/soundings.md).

| Format | Typical file | Method | Positions |
|---|---|---|---|
| [Aarhus Workbench / SPIA model](#aarhus-workbench-spia-model) | `*_inv.xyz` or `*.inv`, or its `.csv` twin | TEM (from the file) | in the file, with its coordinate system |
| [IPI2Win result](#ipi2win-result) | `*.res`, one per sounding | VES | none: from a point layer |
| [IX1D model](#ix1d-model) | `*.MDL`, one per sounding | VES or TEM (you choose) | in the file, when not 0; coordinate system you choose |
| [Table of sounding layers](#table-of-sounding-layers) | `*.csv`, `*.txt` | you choose | columns you assign, or a point layer |

In every format a sounding is left out, with its reason in the import's list, when it has no
layers, a missing resistivity, a resistivity of zero or less, depths that do not increase, or
a first layer that does not start at the top.
A file whose layout does not fit is refused with a message naming it.

### Aarhus Workbench / SPIA model

- The `.xyz` export (also saved as `.inv`): a header of lines starting with `/`, then one row
  per sounding. Read from the header: the missing-value number (`DUMMY`, 9999 by default), the
  number of layers, the coordinate system (`COORDINATE SYSTEM` or `EPSG`) and the data type
  (TEM). A record or line numbered 9999 keeps its number.
- Columns are found by their names, in any case: the line number, the coordinates, the
  elevation, the data residual, and per layer the resistivity (`RHO_I_3`, `RHO_3`, `RHO[2]`)
  and the depths (`DEP_TOP_…`, else the thicknesses `THK_…`, else `DEP_BOT_…`). Layers may be
  numbered from 0 or from 1. A file with conductivity only (`SIGMA`, mS/m) is turned into
  resistivity.
- Of the two depths of investigation, `DOI_STANDARD` is the one used; `DOI_CONSERVATIVE` is
  kept but not used.
- The comma-separated twin (the column line first, no header block) is read the same way,
  also with conductivity only. It names no coordinate system and no method: choose them in
  the import.
- Uncertainty columns (`…STD…`) are not read. A row with fewer values than the column
  line names is left out, with its reason.

### IPI2Win result

- The `.res` file IPI2Win writes for one sounding: a title, the array, a count line (`1`),
  the point name, the number of layers with the fit error, a line of resistivities and a line
  of thicknesses.
- No position is in the file: the positions come from a point layer, matched by name.
- Written and checked against one real set of files; a variant it does not know is refused.

### IX1D model

- IX1D's flat ASCII model export: a header line with the name, northing, easting and
  elevation, a line of column names, then one row per layer (number, resistivity, thickness,
  depth, elevation); the last layer has its number and resistivity only. A conductivity
  column (mS/m) is turned into resistivity.
- Northing and easting both 0 count as no position. The file names no coordinate system.
- Written from the program's manual, without a real file to check it against.

### Table of sounding layers

Any table of numbers, with the columns you assign under **Assign Columns…**. It shows the
first rows and proposes the columns from their names, in English or German (`Widerstand`,
`Mächtigkeit`, `Tiefe bis`, `Rechtswert`):

- **One row per layer**: Sounding (a new sounding starts each time it changes), Resistivity,
  and Thickness, Top depth or Bottom depth; optionally Easting, Northing and Ground elevation.
  Without a sounding column the whole file is one sounding, named after the file.
- **One row per sounding**: Sounding, First resistivity, and First thickness or First top
  depth; the further layers are the columns with the same name and the next numbers
  (`Rho_1`, `Rho_2`, …). Optionally Easting, Northing, Ground elevation and Depth of
  investigation (DOI).

The last layer's thickness is not needed. Delimiter and decimal comma are found as for other
text tables.

## Data you bring in as QGIS layers

Everything around the sections comes from ordinary QGIS layers, in any format QGIS opens (GeoPackage, shapefile, CSV, Excel, WMS/WFS, GeoTIFF, …). You choose them in **Context Layers…**; they are only read, never changed.

| Data | Layer | Where it is described |
|---|---|---|
| Boreholes: collars, layers, curves | a point layer and two tables, linked by an ID | [Borehole tables](borehole-tables.md), [Boreholes and logs](../howto/boreholes.md) |
| Soundings you already have as layers | a point layer and a table of layers, linked by an ID | [Soundings](../howto/soundings.md#the-soundings-entry) |
| Geology and other map units | polygon layers, drawn as bands over the section | [Context Layers…](../howto/boreholes.md#context-layers-field-by-field), **Band and DEM** tab |
| Terrain | a raster layer (DEM) | [Reference height](../howto/reference-height.md) |
| Crossing lines | line layers, marked where they cross the profile | **Lines** tab |
| Points near the line | point layers | **Points** tab |
| Surveyed station positions | a text table or a point layer | [Placement on the electrodes](../howto/placement.md) |

Borehole curves come as a table of depth and values, or from LAS well-log files through [Import LAS…](../howto/boreholes.md#logs-from-las-files).

## What Groundwork writes

| What | Format | Where |
|---|---|---|
| Profiles, datasets, interpretation, field notes, imported soundings | GeoPackage | `<project>_groundwork.gpkg` next to the QGIS project |
| Report plates | vector PDF, one per plate or one combined | a folder you choose ([Report plates](../howto/plates.md)) |
| Interpretation in 3D | GeoPackage or DXF | **Interpretation → Export…** in the section panel |
| Profiles, models, soundings, boreholes and interpretation for other programs | OMF, DXF, VTK and CSV | a folder you choose ([Export for other programs](../howto/export.md)) |
| Time slices of radargrams | GeoTIFF | the folder `<project>_groundwork_slices` ([Time slices](../howto/gpr.md#time-slices)) |
| A copy of the whole project to pass on | a folder, also as a zip file | a folder you choose ([Pass a project on](../howto/projects-and-profiles.md#pass-a-project-on)) |
| Files kept so that the project opens fast | the plugin's own | the folder `<project>_groundwork_cache` ([The cache](../howto/projects-and-profiles.md#the-cache)) |
| Curtains for the 3D view | LAS point clouds and pictures | the folder `<project>_groundwork_3d` ([The 3D view](../howto/3d-view.md)) |
| Borehole styles | QGIS style file (`.qml`) | [Styling](../howto/boreholes.md#styling) |
| Plate templates | QGIS layout template (`.qpt`) | [Plate templates](plate-templates.md) |

Your own files and layers are never changed.
