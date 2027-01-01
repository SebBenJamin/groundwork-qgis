# Export for other programs

How to take the profiles, models, soundings, boreholes and the interpretation of a project
into Leapfrog, a CAD program, ParaView, Python or a spreadsheet.

To pass the whole project to someone who works with QGIS and Groundwork, use
[Package Project…](projects-and-profiles.md#pass-a-project-on) instead.

![Export for Other Programs: a folder and four formats, Open Mining Format, DXF drawing, VTK files and CSV tables](../../images/howto/export-programs.png)

## In short

1. **Groundwork → Export for Other Programs…**
2. Choose the folder and tick the formats.
3. **Export**. A progress box follows the work; **Cancel** stops it and leaves no file of this
   export. At the end a box says what was written and what could not be.

Files of the same name in the folder are replaced once the whole export is written; after
**Cancel** or an error the earlier files are still there, unchanged. Choose another folder to
keep an earlier export beside the new one.

Everything is written in 3D, in the project's coordinates: a model stands under its profile
at its real elevation, a borehole at its map position.

## What is written

| Format | For | What it holds |
|---|---|---|
| **Open Mining Format** (`.omf`) | Leapfrog and other Seequent programs, mining and geological modelling | Everything in one file: profile lines, stations, models with their values and colour scales, soundings, boreholes, interpretation |
| **Drawing** (`.dxf`) | AutoCAD, Civil 3D, BricsCAD and other CAD programs | Profile lines, stations with their numbers, soundings and boreholes with their texts, the interpretation, and the contour lines of the models whose section shows contours; one drawing layer per thing |
| **VTK files** (`.vtp`, `.vtm`) | ParaView, PyVista and other Python tools | One file per profile, model, borehole and so on, and one `.vtm` file that opens them all |
| **Tables** (`.csv`) | Spreadsheets, Oasis montaj, any program that reads tables | One table per kind; each model as one table with a row per cell |

A `README.txt` beside the files names the coordinate reference system, says what each file
is and lists everything in the export. Send it along.

## Nothing is changed on the way

- **Every model cell is written**, with its value and, where the model has one, its
  coverage. Nothing is interpolated, smoothed, thinned or left out; cells the section fades
  for low coverage are written too, so the reader can decide.
- A four-sided cell is written as two triangles with the same value: the programs that read
  these formats know triangles.
- Positions are written to the centimetre.
- A model's **colour scale** travels with it in the OMF file, and as a colour per cell in the
  VTK files. A logarithmic scale comes as a second set of values, "log10 …", next to the
  plain ones, because the format knows only linear scales.
- An area drawn in the interpretation is written as its closed outline.
- A piece drawn on a channel of an array radar is written beside the profile line, where its
  channel ran ([Interpret on a channel](array-radar.md#interpret-on-a-channel)). The tables and
  the attributes of the interpretation have a column **channel** that names it as its row in
  the section does, with the radargram's name, such as *Channel 4, LA040034*; it is empty for
  a piece that belongs to no channel.

## Contour lines in the drawing

A drawing cannot show a coloured model, so it gets the model's contour lines: the same lines,
at the same levels, as the section draws them. Switch a model to **Contours** or
**Smooth field + contours** in the section panel first; each level becomes its own drawing layer,
named after the model and the level. Models shown as cells give no lines.

## What is not in the export

The box at the end and the README name them:

- a **profile without heights** (its section is drawn in depth) has no place in 3D. Choose
  an elevation model in **Context Layers…** or give it a
  [reference height](reference-height.md) first. The dialog says before exporting how many
  profiles have none. The note says how many interpretation
  pieces are left out with it;
- **reflection sections and radargrams** are pictures of traces, not cells; they are not in
  this export yet. The dialog says so before exporting, and the note after it counts them
  (*Radargrams and time slices are not part of this export (21 radargrams on 3
  profiles).*);
- **time slices** are GeoTIFF files beside the Groundwork project already: pass those on as
  they are;
- **measured data and misfit** (pseudosections);
- boreholes and soundings a profile's section does not show.

The coordinate reference system is named in the README and in the OMF file's description.
None of these formats stores it in a way other programs read by themselves: set it in the
program you open the files in.

## In Python

```python
import pyvista as pv

blocks = pv.read("vtk/my_project.vtm")
model = blocks["Models"][0]
model.plot(scalars="colour", rgb=True)        # as Groundwork shows it
print(model.cell_data["Resistivity (ohm.m)"])
```

The tables read with `pandas.read_csv`, the OMF file with the `omf` library.
