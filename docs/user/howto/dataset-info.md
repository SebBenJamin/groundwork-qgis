# Dataset info

Note where a dataset comes from: what its files do not say.


Right-click a model or data layer in the section's layer list and choose **Dataset info…**. There you can enter what the files do not say:

| Field | Example |
|---|---|
| Method | ERT |
| Array | dipole-dipole |
| Electrode / geophone spacing | 1 m |
| Acquisition date | 2025-06-12 |
| Inversion software and settings | BERT inversion |
| Reference / citation | Pohle et al. 2025 |
| Note | free text |

The dialog also shows what the readers found in the files, e.g. the RMS of a misfit. Plates use these fields for each section's **provenance line** and for the [title block](plates.md#the-title-block), e.g.:

> Transect 3 · ERT model: BERT inversion (Pohle et al. 2025) · dipole-dipole, 1 m spacing · RMS 8.0 %

Only what is known is shown. An empty field is left out; nothing is guessed.

A model read as [coarser cells](add-data.md#very-fine-models) says so in the dialog, e.g. "averaged from
623 241 cells of 0.25 × 0.1 m to 1 × 0.5 m", and its provenance line on a plate ends with
"averaged to 1 × 0.5 m cells".

For a [radargram](gpr.md) or a [reflection section](reflection-sections.md) the dialog names
the display steps its picture is shown with, e.g. "Display: time zero 3.7 ns (first arrival), dewow 7.4 ns,
background (whole line), AGC 18.5 ns; clip 98 %". These steps change the picture only: the
traces in the file are unchanged. Change them in **Display…**.

A radargram's time zero has a **Source** beside it: **From the file**, **First arrival** or
**Set by you**. Where the file's value and the first arrival differ by more than 1 ns, one
line gives both and the difference in depth; the display line names the source ("time zero
6.5 ns (from the file)"). For a channel of an array swath the source can be taken for all
channels at once, each with its own value ([Array radar](array-radar.md#time-zero)). See
[From the file, or the first arrival](gpr.md#from-the-file-or-the-first-arrival).

For a channel of an array swath the dialog names the channel first, in its title and in a
line such as *Channel 6 of 7 · 0.24 m left of the line*. **Beside the line (m)** is how far it
ran beside the line, positive to the left of the direction of travel. A channel placed by its
own coordinates (a coordinate file or the GPS in its file) shows the distance measured from
them, marked *Measured from the file's coordinates*, and it cannot be typed; for a channel
placed by the line and an offset it is typed here.
