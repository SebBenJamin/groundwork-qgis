# Troubleshooting

What to do when something doesn't look right.

## When the plugin does not load

| What you see | Usual cause | Fix |
|---|---|---|
| "Couldn't load plugin 'groundwork-qgis-…'" with "No module named 'groundwork-qgis-0'" | The release's “Source code (zip)” was installed, not the plugin zip; or QGIS is older than 4.2 | Uninstall that entry (or delete the `groundwork-qgis-…` folder in your QGIS profile's `python/plugins`), then install `groundwork_geophysics-<version>.zip` from the release's **Assets**. Groundwork needs QGIS 4.2 or newer |

## When the section panel is empty

| What you see | Usual cause | Fix |
|---|---|---|
| "No Groundwork project is open" | No Groundwork project is open in this QGIS project | **Groundwork → New Groundwork Project…** or **Open Groundwork Project…** ([Projects and profiles](howto/projects-and-profiles.md)) |
| "This project has no profiles yet", the **Profile** list empty | The Groundwork project has no profiles yet | **New Profile…** or **Add Data…** |
| "Profile not found in the Groundwork project" | The profile was deleted, or another Groundwork file is open | Choose another profile; check which Groundwork project the QGIS project opens |
| A profile without a model | The model's file could not be read | The line under the section says why; a moved file: right-click its layer → **Locate File…** |

## When a model sits in the wrong place

| What you see | Usual cause | Fix |
|---|---|---|
| A profile line far away from the survey, or thousands of kilometres long | Wrong coordinate system for the easting and northing | Choose the file's own CRS under ② in **Add Data…**; degrees get EPSG:4326 |
| "The model's map coordinates do not follow a line" | The file holds an area or a 3D model | Draw the profile line, then add the file to it |
| "N rows have no map position (-9999)" | The export writes -9999 for cells past the line | Nothing to do: those rows are left out (since 0.14.2). A profile made from such a file with an older version: delete it and add the file again |
| The model sits too high or too low | Depth read as elevation, or the other way round | **Vertical** in **Add Data…**: **Depth below surface** or **Elevation** |
| The model is shifted along the line | Distance 0 of the file is not the start of the line | Set where distance 0 lies under ③ in **Add Data…**, or add the surveyed positions ([Placement](howto/placement.md)) |
| The model is drawn in depth with no terrain | The profile has no heights: a local section | See below |

## Reflection sections

### Reading SEG-Y needs the library segyio

Groundwork reads SEG-Y with segyio, a small free library that QGIS does not include. In
**Add Data…**, choose the SEG-Y file and press **Install segyio**: it is installed into a
Groundwork folder in your QGIS profile, and nothing else is changed. When the install fails,
the message shows two commands to run by hand. With internet, run the first. Without
internet: download the segyio file for your system from
<https://pypi.org/project/segyio/#files> on another computer, then run the second, with the
path of the downloaded file in place of `<path to the downloaded file>`. Then restart QGIS.
See [segyio](howto/reflection-sections.md#segyio). Everything else in Groundwork works
without it.

### The section sits at the wrong depth

| What you see | Usual cause | Fix |
|---|---|---|
| Reflectors too shallow or too deep against boreholes | The velocity does not fit. One velocity for a deep section is increasingly wrong with depth | Type the velocity, or a velocity function, from the processing report in [Dataset info](howto/dataset-info.md) |
| The whole section too high or too low | Time zero is at the wrong height | **Time zero is** and **Height of time zero** in Dataset info: the datum from the processing report. With velocities from the processing sheet, choose **At a fixed height**, not **corrected to the ground** |
| The depths are far off, by a factor | The sample step is wrong (files in depth) | Correct **Sample step** in Dataset info. Radar exported as SEG-Y: add it with **Method: GPR** ([SEG-Y radargrams](howto/gpr.md#seg-y-radargrams)) |
| "Enter the velocity in m/s." | A time section has no velocity, and Groundwork assumes none | Type it in Add Data or Dataset info |

Drawings stay at their heights when the section moves; Groundwork asks first.

### The section has a flat top and does not follow the ground

This is how processed land sections are delivered: every trace was moved to a flat datum, and
the ground shows only as the blank zone above the first data. When your velocities come from
the processing sheet, they count from that datum: keep **At a fixed height**, the flat top is
right. When your velocity is the velocity of the ground below the surface (typically one
velocity for a shallow line), choose **At a fixed height, corrected to the ground** in Dataset
info and type the replacement velocity from the processing sheet; the profile needs heights
(stations with heights, or a DEM). The first data
of a stack still lie some tens of metres below the ground line, because processing muted the
first arrivals. On a line several kilometres deep, zoom in to see the ground at all
([A flat top, and where the ground is](howto/reflection-sections.md#a-flat-top-and-where-the-ground-is)).

### Nothing is drawn above the ground

Samples that are exactly zero at the top of a trace (the muted zone) are left transparent, and
so is everything above the ground line in a section corrected to the ground. To see them, tick
**Paint muted zones** in the section's **Display…**.

## Radargrams

| What you see | Usual cause | Fix |
|---|---|---|
| "Type a velocity or a dielectric constant." | The file states no velocity, and Groundwork assumes none | Type one in Add Data; see [where a value comes from](howto/gpr.md#velocity-and-dielectric-constant) |
| Reflectors far too shallow or too deep against a borehole | The velocity does not fit. A GSSI header's dielectric constant is an instrument setting, not a measurement | Change the velocity in [Dataset info](howto/dataset-info.md): every depth moves by the same factor |
| The whole radargram a little too high or too low | Time zero is off | **Time zero (ns)** in Dataset info: later lifts the picture, earlier lowers it |
| Flat bands or a checkerboard down the radargram | Noise far below the antenna's band, lifted by AGC; a radargram that keeps a look from before the band-pass shows it | Tick **Band-pass** in **Display…**: ticking it proposes half to twice the antenna's frequency ([why](howto/gpr.md#why-the-look-filters-around-the-antennas-frequency)) |
| Flat bands parallel to the ground all along the line | The antenna's ringing | Tick **Remove background** in **Display…**, **Whole line** |
| Deep flat bands that start and stop along the line | Ringing that changes along the line | **Remove background** → **Moving window**, for example 10 m; long flat layers fade with it |
| A long flat layer fades | The background is removed over a moving window that is shorter than the layer | **Remove background** → **Whole line** ([why](howto/gpr.md#why-the-look-filters-around-the-antennas-frequency)) |
| The radargram is a thin strip, or shows noise far below the reflections | The whole record is drawn, often much deeper than the radar reached | **Show down to (m)** in **Display…**, for example 8 m; empty again shows the whole record |
| The radargram is longer or shorter than the line | The wheel measures along the ground; the line is straight between its ends | Usually right as it is. Fit it with **From** and **To** only when both points are better than the wheel ([fitting](howto/gpr.md#fitting-a-file-between-two-points)) |
| Vertical seams in the radargram | Steps of the elevation model under it | **Smooth the ground over (m)** in Dataset info, for example 2 m |
| "…holds 2 channels; Groundwork reads single-channel files." | A GSSI file of a multi-channel system | Not read yet. Export it as SEG-Y from the radar software: it loads as a radargram ([SEG-Y radargrams](howto/gpr.md#seg-y-radargrams)) |
| "…the header file … is missing beside it." | A pulseEKKO `.DT1` without its `.HD` or an ImpulseRadar `.iprb` without its `.iprh`; the other way round the message names the trace file or the data file | Put both files with the same name in one folder |

## Local sections (no heights)

A profile without any heights (no station heights, no DEM, a depth model, no soundings with
elevations near it) is drawn as a local section, in depth below its surface. Until it has a [reference height](howto/reference-height.md),
it has no DEM line, no boreholes (soundings do show: they hang from the flat line), no ties with other profiles, no interpretation export and no
3D view. **Reference Height…** next to **Topography** lifts it to real heights with one height
at one place.

## When boreholes don't show

| What you see | Usual cause | Fix |
|---|---|---|
| No boreholes on the section | Points are farther from the line than the **Search distance from the line** | Raise it in **Context Layers…** |
| No boreholes on the section | Wrong coordinate system when you made the points | Make the points again with the right CRS ([step 3](howto/boreholes.md#into-qgis-step-by-step)) |
| No boreholes on the section | Hidden in this section | Right-click the section → **Show Hidden Boreholes** |
| A column but no layers in it | The layer table's IDs don't match the collars (spelling, `BH 1` vs `BH1`) | Compare the ID columns in both attribute tables |
| Some layers are missing | Empty top or bottom, or a decimal comma in a CSV | Fill in the cells; use the decimal-comma option ([step 3](howto/boreholes.md#into-qgis-step-by-step)) |
| Boreholes far too high or low | Layer table holds elevations, not depths; or the elevation column uses another height system | Convert to depths; check the heights against the DEM (the red triangle shows large differences) |
| Red triangle at the top | Elevation column and DEM disagree by more than the tolerance | Check which one is right; hover the top to see both numbers |
| "No height" in the viewer | No elevation, no DEM, no surface line at that point | Fill in the elevation, or choose a DEM in **Context Layers…** |
| No curves in the viewer | No curve table set up, or its IDs don't match | **Context Layers… → Add Curve Table**; compare IDs |

## When soundings don't show

| What you see | Usual cause | Fix |
|---|---|---|
| No sounding column on any section | The project has no profile near the soundings (the import's result says so) | Make one with **New Profile…**, or tick **Make a profile for each line in the files** at import |
| No sounding columns on the section | The soundings lie farther from the line than the entry's **Search distance for these soundings** | Raise it in **Context Layers… → Soundings** |
| No sounding columns on the section | The positions were read in the wrong coordinate system (the chooser under **Positions** shows only when the files name none): the points lie far away on the map | Remove the entry (**Remove**) and its two layers, then import again and choose the right coordinate system. Importing again without removing makes a second set |
| Fewer soundings than files | Soundings without a position, with a problem in their layers, without a matching point or with more than one, or left out as repeats, were left out | Read the import's result in the message bar; give them a point in your point layer, check the file, or untick the repeats box and import them |
| *No point: left out* in Import Soundings | The point layer has no point with that name | Correct the name in the point layer, or choose the point in the **Point** column |
| *Several points fit: choose one* in Import Soundings | Two points of the layer have that name | Choose the right one in the **Point** column; each is listed with its coordinates |
| A sounding on the map, but no column | Its layer table has no rows for its id, or the entry's layer fields point at the wrong fields | Check the fields under **Layer table** in the entry |
| One sounding missing on one profile | Hidden in this section | Right-click the section → **Show Hidden Soundings (n)** |
| Columns as thin as lines, or a band without outlines | Many soundings close together: each column reaches at most half-way to its neighbours | Zoom in; the mouse names each sounding. The line under the section counts the soundings that have no pixel of their own |
| Two narrow columns in one frame | Two soundings a few centimetres apart (a repeat, or two soundings at one place): each is its own half column | As intended; zoom in to see each, or hide one with **Hide in Section** |
| No **Fill Between Soundings** button, and the column menu entry greyed | Fewer than two soundings of the set are shown on this profile | Raise the search distance, or show hidden soundings |
| **Fill Between Soundings** is ticked in the column menu | The fill is shown; the entry hides and shows it | Untick it to hide the fill; remove it with **Remove from Profile…** in the **Layers** list |
| The fill says it is empty | Fewer than two soundings of the set are on this profile, or its soundings could not be read (a renamed field, a layer that will not open: see the message log) | Raise the search distance, show hidden soundings, or check the entry's fields |
| Columns look like the fill around them | With **Scale of the section** a column takes the fill's colours, and the fill is made from it | Choose **QGIS style** under **Colours** in the entry |
| Columns pale and all alike | No resistivity model or fill shown, so the layer table's style is used, and its classes do not suit the values | **Soundings Style…**: set the classes over the range you want; or add a model or **Fill Between Soundings**, whose colour scale the columns then take |
| Real heights without a DEM | The soundings near the profile carry elevations; the line under the section says how many give the ground line | Add stations with heights or a DEM, or empty the entry's **Ground elevation field** |
| The section went back to depth below a flat line | The soundings with elevations were removed, moved out of the search distance, or their elevation field emptied | Put them back, or give the profile a [reference height](howto/reference-height.md) |
| *The ground line changed since this interpretation was drawn* | The ground under the interpretation changed (a corrected elevation, a new import, another DEM) | Choose **Follow the New Ground Line** or **Keep Elevations** in the **Interpretation** menu ([how](howto/interpretation.md#when-the-ground-line-changes)) |

## In the 3D view

| What you see | Usual cause | Fix |
|---|---|---|
| Nothing of Groundwork in 3D | Nothing is shown until you ask | **Groundwork → Show in 3D…**, tick, **Apply** |
| A profile is greyed out in **Show in 3D…** | A local section | Give it a [reference height](howto/reference-height.md) |
| A curtain hides under the terrain | The terrain is on and the model lies below it | Switch the terrain off, or **Cut 3D View Along Profile** with the section panel's **3D** button |
| The 3D view turns white or hangs | A large web layer (WFS) loads for the 3D view | Switch such layers off while you use the 3D view, or save a local copy (right-click → **Export → Save Features As…**) |
| "The models shown as cells make … cells in 3D. They need about … GB of memory, and … GB is free now" | Many or very fine models are to be shown as cells, and that would take much of the memory free at this moment | **Choose Another Look** builds nothing and goes back to **Show in 3D…**: set **Show All As** to **Point Cloud** or **Section Picture**, which need far less memory, or tick fewer models. **Show as Cells Anyway** builds the cells; QGIS may become very slow or close ([why](howto/3d-view.md#working-with-the-layers)) |
| Point-cloud curtains look black from a distance | The cloud shows only some of its points; eye-dome lighting darkens each lone point | Layer properties → **3D View** → **Maximum screen space error** 0.1 px (the plugin sets this for its own clouds) |

## Large models

| What you see | Usual cause | Fix |
|---|---|---|
| "Reading Line 7 (2 of 4)…" for a while when a profile first opens | The models are read for the first time; large files on a slow drive (a USB stick) take longest | Wait, or cancel in QGIS's status bar; next time they come from the `_cache` folder at once. Read over-fine exports as [coarser cells](howto/add-data.md#very-fine-models) when adding them |
| The project folder has grown very large | The files Groundwork keeps beside the project so that it opens fast: radargrams as read, their pictures, looks of the 3D view | **Groundwork → Cache…** shows them by kind. **Delete Leftovers** is always safe: nothing uses those files. **Delete Selected…** and **Delete All…** are safe too, but what is needed is made again, which takes time once. **Keep the cache under** sets a limit in GB if you want one ([The cache](howto/projects-and-profiles.md#the-cache)) |
| The geology strip comes a moment after the section | It comes from a web layer and is fetched in the background the first time | Nothing to do: it is remembered per profile afterwards |
| A change on a web service does not show in the strip | The strip is remembered per profile | Right-click the **Profile** list → **Refresh Web Layers** |
| The smooth field looks linear though another interpolation is chosen | The method could not be used for this model (for example, not enough memory) | **View → Panels → Log Messages**, tab **Groundwork**, says why; try **Inverse distance**, or a coarser grid cell |

## Demos

| What you see | Usual cause | Fix |
|---|---|---|
| No aerial image or background map | No internet connection | The demos load them from the web; the sections work without |
| Gülpe: no geology map and no geology strips on the section | The state's geology web services (WFS) are down or slow | Try later; the model, cores and state boreholes still show |
| A demo looks different from the pictures | It was changed while you tried it | Unzip the demo again into a new folder |

## Known limits of Add Data

- GPS tracks and other lines are used as drawn, with no smoothing.
- Readings (a, b, m, n with apparent resistivity) from free text files are not supported yet.
- A 3D model only two cells wide is not refused as "an area" and may give a zig-zag line; the map preview shows it before you save.
- **Add Data…** has no **Reverse the line**; **New Profile…** has.
