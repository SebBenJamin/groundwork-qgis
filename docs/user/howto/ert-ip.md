# Resistivity and IP

How to bring resistivity (ERT) and induced polarization (IP) onto a profile: the inverted
model, the measured readings and the misfit, next to boreholes and geology.

![The resistivity model and the IP model of one line, one above the other: a conductive body in the middle shows as the one chargeable zone](../../images/howto/ip-section.jpg)

*A modelled line made for this picture with pyGIMLi, not field data.*

## Which files

Groundwork does not invert. It shows what your inversion program wrote.

| You have | Files | Shown as |
|---|---|---|
| A model | R2/ResIPy `f001_res.dat`, VTK from ResIPy, pyGIMLi or BERT, ZondRes2D XYZ or `.z2d`, RES2DINV `.INV`, any text table | section |
| Measured readings | pyGIMLi/BERT `.data`, `.ohm` or `.dat`, ZondRes2D `.z2d` | pseudosection |
| Readings and the model's response | pyGIMLi/BERT data with a response file, R2/ResIPy `f001_err.dat` | pseudosection of the misfit |

Several of these can hold IP values too; RES2DINV results with IP are refused. What each file must
contain is in [Methods and formats](../formats/overview.md), which IP values are read and in
which unit under [IP values](../formats/overview.md#ip-values).

## From a file to a section

1. Make the profile with **Groundwork → New Profile…**, best from the surveyed electrode
   positions (**Positions file** or **Point layer**). See
   [A new profile](projects-and-profiles.md#a-new-profile). You can also choose the line in
   step 4.
2. **Groundwork → Add Data…** and choose the model file.
3. Check **Method**:
    - **ERT** reads the resistivity;
    - **IP** reads the file's IP values in its place;
    - **ERT + IP** adds both, as two datasets on the same profile. The second has the same name
      with *IP* at its end.
4. Under **Where the Line Runs** choose the profile and where distance 0 is. If **Z means** says
   *Choose…*, say whether the file's Z is an elevation, a depth or a local height.
5. Read the check result above **Add**, then press **Add**. The section panel
   (**Groundwork → Show Section Panel**) shows the model.

![Add Data with a pyGIMLi data file and Method ERT + IP: the check result says the IP values are added as a second dataset with the misfit from the IP response file](../../images/howto/ip-add-data.png)

- A text table brings in one value column at a time: add it once as **ERT** and once as **IP**.
- Measured readings without IP values are always ERT.
- With several files at once, **Method** is the same for all. **Cancel** while they are added
  adds none of them, with **ERT + IP** too. See
  [Several files at once](add-data.md#c-several-files-at-once).

How the model is fitted to the electrodes, and what to do when the GPS file names them
(`ERT03_15`) instead of numbering them, is in
[Placement on the electrodes](placement.md#points-with-names-instead-of-numbers).

## Readings and misfit

Add the data file like a model. Each reading is a dot at the middle of its electrodes, at its
median depth of investigation. That is a pseudosection: it shows the data, not the ground.

![The IP misfit of the line as a pseudosection: one dot per reading, blue where the calculated value is below the measured one, red where it is above](../../images/howto/ip-misfit.jpg)

*The same modelled line.*

- For the misfit of pyGIMLi/BERT data, give the inversion's calculated values under **Response
  file**. Add Data fills in one that lies beside the data file. IP values need their own, with
  `ip` in its name.
- Measured readings start hidden when the profile has a model of the same method, so that the
  dots do not cover it. Tick them in the **Layers** list.
- **Display… → Show** switches between the measured values, the calculated values and the
  misfit.
- A resistivity misfit is in percent of the measured value. An IP misfit is the difference
  calculated − measured, in the file's unit.
- Right-click the layer → **Misfit summary…** for a histogram, the number of readings and the RMS
  misfit. The entry is there when the file has calculated values.

## Colours and look

Right-click the model → **Display…**, or press its colour button. Resistivity starts on a
logarithmic colour scale, IP on a linear one, because IP values can be zero or negative. The
ramps are those of QGIS, your own included. Cells, smooth field, contours and the fade where
coverage is low are in [How a model is drawn](section-panel.md#how-a-model-is-drawn).

**Apply Style to All Sections** gives the look to the other models of the same method and unit:
a resistivity style never goes to an IP model.

To compare the two models, untick the upper one in the **Layers** list or lower its opacity. On a
[plate](plates.md), add two section frames with the same profile, one with each model.

## In 3D

**Groundwork → Show in 3D…** lists the resistivity model and the IP model separately; each has
its own **Show As**. Both stand under the same line, one hiding the other, so tick one at a time. Readings and misfit
are not shown in 3D: a pseudosection has no real depth. See [The 3D view](3d-view.md).

## Try it: the Gülpe demo

Open **Transect 3** of the Gülpe demo. Its **Layers** list holds a resistivity model and the misfit
of a re-inversion with pyGIMLi: right-click the misfit → **Misfit summary…**.

## Where to go next

- [Boreholes and logs](boreholes.md) and [Geology, crossing lines and ties](context.md) beside
  the model.
- [Interpretation](interpretation.md): draw on the section.
- [Dataset info](dataset-info.md): note the array, the spacing and the inversion for the plate.
- [Soundings (TEM and VES)](soundings.md) as columns on the same section.
