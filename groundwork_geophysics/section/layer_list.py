"""Layer list of the section panel: visibility, opacity and colour scale per dataset, and
a context menu to remove a dataset from its profile. The channels of an array radar share
one row, which shows one channel at a time and steps through them."""
from __future__ import annotations

import os
from dataclasses import replace

from qgis.PyQt.QtCore import QByteArray, QEvent, QMimeData, QPoint, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QDrag, QIcon, QPalette
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QMenu,
                                 QMessageBox, QScrollArea, QSizePolicy, QSlider, QSplitter,
                                 QToolButton, QVBoxLayout, QWidget)

from ..core.dataset_types import is_fill_kind, type_label
from .data import SectionLayer, layer_name
from .readout import format_value, unit_label
from .scale_dialog import DisplayDialog, ramp_icon

MIN_WIDTH = 240
MAX_HINT_WIDTH = 300            # preferred width: full layer names, up to this (the section gets the room)
#: ... and wider, up to this, when only then the longest name fits in full (its look summary
#: at its least, the colour swatch)
MAX_FIT_WIDTH = 420
MIN_NAME_WIDTH = 60             # a long name is cut (full name in the tooltip), not the controls
#: the look summary, cut, keeps at least its colour swatch and this (the full look is in its
#: tooltip): the layer name gets the room first
MIN_SUMMARY_TEXT = "…"
REMOVE_TEXT = "Remove from Profile…"
LOCATE_TEXT = "Locate File…"
LOCATE_TIP = ("The file of this layer is not found. Choose it where it is now: the display "
              "and the placement are kept.")
#: the panel's line of a layer whose file is not found (the full path in the line's tooltip);
#: the file is named when the layer's name does not name it
MISSING_LINE = "{name}: file not found. Right-click the layer and choose " + LOCATE_TEXT
MISSING_FILE_LINE = ("{name}: file {file} not found. Right-click the layer and choose "
                     + LOCATE_TEXT)
MISSING_PATHS_TIP = "Not found:\n{paths}"
#: after one file was located: the other missing files found beside it
LOCATED_MORE = "{n} more missing {files} found in the same folder and linked again."
LOCATED_DIFFER = ("{n} {files} of the same name there {have} other content than the project's "
                  "and {were} left as {they}: use Locate File… on {them} to take {them}.")
LOCATED_LEFT = "{n} {files} of the project {are} still not found."
#: under the name of a swath's row while files of its channels are not found
CHANNELS_MISSING = "{n} of {total} files not found"
CHANNELS_MISSING_TIP = ("The files of {n} of this swath's {total} channels are not found. "
                        "Right-click the row and choose Locate File…: choose one of them where "
                        "it is now, the others are looked for in the same folder.")
LOCATE_OTHER = ("“{new}” is not the file this layer was made from (its content differs "
                "from “{old}”).\n\nUse it anyway? The display and the placement are kept "
                "as they are and may not fit other data.")
#: what removing a soundings fill keeps
FILL_STAYS = ("The soundings stay; you can fill between them again with Fill Between "
              "Soundings under the Layers list or from a sounding's right-click menu.")
#: the button under the list while the profile shows two or more soundings of a set without
#: a fill (several such sets: it opens a menu naming each)
FILL_TEXT = "Fill Between Soundings"
FILL_BUTTON_TIP = ("Adds a layer that fills between this profile's soundings. You choose how "
                   "it is drawn and interpolated in its Display dialog; Remove takes it away "
                   "again.")
#: first entry of a layer whose reader needs a library that is not installed
INSTALL_TEXT = "Install {name}…"
INSTALL_HINT = "Right-click the layer and choose " + INSTALL_TEXT
NEEDS_LIBRARY_TIP = "Install {name} first"
#: style fields the Display dialog edits
DISPLAY_FIELDS = ("scale", "mode", "contour_step", "contour_major", "contour_minor",
                  "grid_cell", "interpolation", "fade_coverage", "coverage_threshold",
                  "fade_mode", "shown", "clip_percent", "gain", "contour_colour",
                  "contour_width", "max_depth", "fill_gap", "fill_columns")
DISPLAY_TEXT = "Display…"
MISFIT_TEXT = "Misfit summary…"
INFO_TEXT = "Dataset info…"
NO_DATASETS = "No datasets on this profile yet: add one with Groundwork › Add Data…"
NO_DATASETS_COLUMNS = ("No datasets on this profile yet: add one with Groundwork › Add Data… "
                       "The soundings and boreholes shown here come from Context Layers.")
APPLY_ALL_TEXT = "Apply Style to All Sections"
APPLY_ALL_TIP = ("Give every other {what} of the project this model's colours, display "
                 "and contours (shown or hidden stays as it is)")
APPLY_ALL_FILL_TIP = ("Give every other fill of the project this fill's colours, display "
                      "and interpolation. Profiles that show these soundings without a fill "
                      "can get one: you are asked first")
APPLY_ALL_OFF_TIP = "There is no other {what} in the project to apply this style to"
APPLY_ALL_TRACES_TIP = ("Give every other {what} of the project this section's colours, clip "
                        "and amplitude display (shown or hidden stays as it is)")
#: the drawing order: the top row is drawn on top (as in the QGIS layer tree)
MOVE_TOP_TEXT = "Move to Top"
MOVE_UP_TEXT = "Move Up"
MOVE_DOWN_TEXT = "Move Down"
MOVE_BOTTOM_TEXT = "Move to Bottom"
ON_TOP_TIP = "This layer is already drawn on top"
AT_BOTTOM_TIP = "This layer is already drawn at the bottom"
HANDLE_TIP = "Drag to change the drawing order (the top row is drawn on top)"
#: what a dragged row carries: its dataset id
ROW_MIME = "application/x-groundwork-section-layer"
SCALE_TIP = "Colour scale and display (cells, smooth, contours, coverage)"
SCALE_TRACES_TIP = "Colour scale, clip and amplitude display"
#: the look button of a layer that could not be read: why it is greyed out
SCALE_MISSING_TIP = ("The file of this layer is not found: right-click the layer and choose "
                     + LOCATE_TEXT)
SCALE_OFF_TIP = "This layer could not be read: the line under the section says why"
#: the row of an array radar's channels: its key among the rows (the others have their
#: dataset's id)
CHANNELS_ROW = "channels"
#: the keys that step through the channels while the section panel has the keyboard (Page
#: Up and Page Down alone step through the profiles)
PREVIOUS_CHANNEL_KEY = "Shift+PgUp"
NEXT_CHANNEL_KEY = "Shift+PgDown"
#: the arrow keys step too, while the section panel has the keyboard and no field is typed in
PREVIOUS_CHANNEL_ARROW = "Left"
NEXT_CHANNEL_ARROW = "Right"
PREVIOUS_CHANNEL_TIP = "Previous channel (Left arrow key, or Shift+Page Up)"
NEXT_CHANNEL_TIP = "Next channel (Right arrow key, or Shift+Page Down)"
FIRST_CHANNEL_TIP = "This is the first channel of this swath"
LAST_CHANNEL_TIP = "This is the last channel of this swath"
#: the files state no channel numbers: the place among the channels from left to right
CHANNEL_POSITION = "{i} of {n} · {beside}"
#: the files number the channels 1 to n / with a gap (a channel's file is not in the project)
CHANNEL_NUMBER = "Channel {number} of {n} · {beside}"
CHANNEL_NUMBER_ALONE = "Channel {number} · {beside}"
#: how far a channel ran beside the line, in running text (left of the direction of travel)
BESIDE_LEFT = "{d} m left"
BESIDE_RIGHT = "{d} m right"
#: the remove entry and question of a channel of a swath (one radargram, not the swath)
REMOVE_CHANNEL_TEXT = "Remove {channel} from Profile…"
REMOVE_CHANNEL_ASK = ("Remove {channel_lower} ({name}) from {profile}? The other {others} "
                      "{channels} stay. The file stays where it is; you can add it again with "
                      "Add Data.")
REMOVE_ASK = "Remove “{name}” from this profile?\n\n{stays}"
#: one line under the section for the channels of a swath whose files are not found
SWATH_MISSING = ("{n} of {total} channel files of {swath} {are} not found ({names}). "
                 "Right-click the row and choose Locate File….")
#: the section, when the channel shown has no file to draw from
SHOWN_MISSING = ("The file of {channel} ({name}) is not found.\nRight-click its row and choose "
                 "Locate File…, or step to another channel.")
CHANNEL_STEP_TIP = ("Step through the channels with the arrows, the Left and Right arrow keys, "
                    "the mouse wheel over this row, or Shift+Page Up and Shift+Page Down. The "
                    "view and the display stay.")
CHANNEL_POSITION_TIP = ("Channel {i} of {n}, counted from the left of the line (the files "
                        "state no channel numbers); it ran {beside}.\n" + CHANNEL_STEP_TIP)
CHANNEL_NUMBER_TIP = ("Channel {number} as its file numbers it, {i} of {n} on this profile; "
                      "it ran {beside}.\n" + CHANNEL_STEP_TIP)
#: a channel whose number is not known, among channels that are numbered
CHANNEL_UNKNOWN_TIP = ("Channel {i} of {n} on this profile, placed among the numbered "
                       "channels by its distance beside the line: its own number is not "
                       "known, because its file is not found; it ran {beside}.\n"
                       + CHANNEL_STEP_TIP)
CHANNEL_ON_LINE = "on the line"
CHANNEL_LEFT = "{d} m to the left of the line"
CHANNEL_RIGHT = "{d} m to the right of the line"
SEPARATE_TEXT = "Show Channels as Separate Layers"
SEPARATE_TIP = ("One row per channel, each with its own display, opacity and tick, to draw "
                "channels over each other. Unticked: one row that shows one channel at a "
                "time and steps through them")


def _scale_text(layer: SectionLayer) -> str:
    scale = layer.style.scale
    if scale is None:
        return "Scale…"
    if layer.traces is not None:
        return trace_look_text(layer.style.clip_percent, layer.style.gain, scale,
                               layer.style.max_depth)
    log = " log" if scale.log else ""
    return f"{format_value(scale.vmin)}–{format_value(scale.vmax)}{log}"


def gain_word(gain) -> str:
    """"AGC" when AGC is on, "gain" for gain with time or trace balance, else "" (a swapped
    polarity is not a gain)."""
    if gain is None:
        return ""
    if gain.agc_window is not None and gain.agc_window > 0:
        return "AGC"
    if (gain.time_power is not None and gain.time_power != 0) or gain.balance_traces:
        return "gain"
    return ""


def filter_words(gain) -> list[str]:
    """The display filters that are on, in processing order: "dewow", "band-pass",
    "background"."""
    if gain is None:
        return []
    out = ["dewow"] if gain.dewow_window is not None and gain.dewow_window > 0 else []
    out += ["band-pass"] if gain.band_on() else []
    return out + (["background"] if gain.background in ("all", "window") else [])


def trace_look_text(clip_percent, gain, scale=None, max_depth=None) -> str:
    """A trace section's look in a few words, what is on in processing order: "clip 98 %",
    "clip 98 % · band-pass · background · AGC", or the typed limits ("-500–500 · gain");
    the depth it is shown down to last ("to 8 m")."""
    if clip_percent is not None or scale is None:
        text = clip_text(98.0 if clip_percent is None else clip_percent)
    else:
        text = f"{format_value(scale.vmin)}–{format_value(scale.vmax)}"
    words = filter_words(gain) + ([gain_word(gain)] if gain_word(gain) else [])
    if max_depth is not None and max_depth > 0:
        words.append(f"to {depth_text(max_depth)} m")
    return " · ".join([text] + words)


#: Dataset info…: said after a section's display steps
DISPLAY_ONLY = "Only the picture is changed: the traces in the file are unchanged."
#: and for a channel of an array radar shown in its group
DISPLAY_SWATH = "The {n} channels of this swath share this look and one clip."
_BACKGROUND_WORDS = {"all": "whole line", "window": "moving window, {n} traces"}


def display_steps(style, time_zero: float | None = None, radar: bool = True,
                  depth: bool = False, time_zero_from: str = "") -> str:
    """What a trace section's picture is shown with, each step with its setting: "time zero
    3.7 ns, band-pass 135–540 MHz, background (whole line), AGC 18.5 ns; clip 98 %". The
    steps stand in processing order and in the words of the row's summary
    (``trace_look_text``), with the Display dialog's units (ns and MHz for a radargram, ms
    and Hz for another time section, m for a ``depth`` section); the clip (or the typed
    limits) and the depth shown come last. ``time_zero`` (s): said first when given, with
    ``time_zero_from`` in brackets after it ("from the file", "first arrival", "set by you").
    Numbers in the QGIS locale."""
    from ..core.numbers import fmt_trim
    gain = style.gain

    def corner(v) -> float:                     # a corner that is off: 0
        return float(v) if v is not None and float(v) > 0 else 0.0
    unit, per = ("m", 1.0) if depth else ("ns", 1e9) if radar else ("ms", 1e3)
    hertz, per_hz = ("MHz", 1e-6) if radar else ("Hz", 1.0)
    steps = []
    if time_zero is not None and not depth:
        steps.append(f"time zero {fmt_trim(time_zero * per, 2)} {unit}"
                     + (f" ({time_zero_from})" if time_zero_from else ""))
    if gain.dewow_window is not None and gain.dewow_window > 0:
        steps.append(f"dewow {fmt_trim(gain.dewow_window * per, 1)} {unit}")
    low, high = corner(gain.band_low) * per_hz, corner(gain.band_high) * per_hz
    if not depth and low > 0 and high > 0:
        steps.append(f"band-pass {fmt_trim(low, 1)}–{fmt_trim(high, 1)} {hertz}")
    elif not depth and (low > 0 or high > 0):
        steps.append(f"band-pass from {fmt_trim(low, 1)} {hertz}" if low > 0
                     else f"band-pass up to {fmt_trim(high, 1)} {hertz}")
    if gain.background in _BACKGROUND_WORDS:
        words = _BACKGROUND_WORDS[gain.background].format(n=max(3, gain.background_traces | 1))
        steps.append(f"background ({words})")
    powered = gain.time_power is not None and gain.time_power != 0
    if powered:
        steps.append(f"gain with {'depth' if depth else 'time'} "
                     f"(power {fmt_trim(gain.time_power, 1)})")
    if gain.agc_window is not None and gain.agc_window > 0:
        steps.append(f"AGC {fmt_trim(gain.agc_window * per, 1)} {unit}")
    if gain.balance_traces:                     # "gain" in the row's summary too
        balanced = "traces balanced against each other"
        steps.append(balanced if powered else f"gain ({balanced})")
    if gain.reverse_polarity:
        steps.append("polarity swapped")
    if style.clip_percent is not None or style.scale is None:
        last = clip_text(98.0 if style.clip_percent is None else style.clip_percent)
    else:
        last = f"limits {format_value(style.scale.vmin)} to {format_value(style.scale.vmax)}"
    if style.max_depth is not None and style.max_depth > 0:
        last += f", shown down to {depth_text(style.max_depth)} m"
    return "; ".join(part for part in (", ".join(steps), last) if part)


def depth_text(metres: float) -> str:
    """"8", "2.5", "0.25": a depth limit to the centimetre without trailing zeros, in the
    QGIS locale."""
    from qgis.PyQt.QtCore import QLocale
    v = round(float(metres), 2)
    decimals = 0 if v == int(v) else 1 if round(v, 1) == v else 2
    return QLocale().toString(v, "f", decimals)


def error_line(layer: SectionLayer, missing: bool = False) -> str:
    """The panel's error line of a layer: its name and error, and for a missing library how
    to install it. A layer whose file is not found (``missing``): its name once, and Locate
    File… (the full path goes to the line's tooltip, ``missing_paths``)."""
    name = layer_name(layer.dataset)
    if missing:
        file = os.path.basename((layer.dataset.source_path or "").replace("\\", "/"))
        return (MISSING_LINE if not file or file in name else MISSING_FILE_LINE).format(
            name=name, file=file)
    text = f"{name}: {layer.error}"
    if layer.missing_library:
        text += " " + INSTALL_HINT.format(name=layer.missing_library)
    return text


def clip_text(percent: float) -> str:
    """"clip 98 %": a trace layer's clip, with at most one decimal, in the QGIS locale."""
    from qgis.PyQt.QtCore import QLocale
    p = round(float(percent), 1)
    return f"clip {QLocale().toString(p, 'f', 0 if p == int(p) else 1)} %"


def offset_text(offset: float) -> str:
    """"+0.12", "-0.36", "0.00": how far a channel ran beside the line in m (positive to the
    left), to the centimetre with its sign, in the QGIS locale."""
    from qgis.PyQt.QtCore import QLocale
    v = round(float(offset), 2) + 0.0
    return ("+" if v > 0 else "") + QLocale().toString(v, "f", 2)


def beside_text(offset: float) -> str:
    """"0.24 m left", "0.36 m right" (of the direction of travel), "on the line": how far a
    channel ran beside the line, to the centimetre, in the QGIS locale."""
    from qgis.PyQt.QtCore import QLocale
    v = round(float(offset), 2) + 0.0
    if v == 0:
        return CHANNEL_ON_LINE
    return (BESIDE_LEFT if v > 0 else BESIDE_RIGHT).format(d=QLocale().toString(abs(v), "f", 2))


def channel_title(group, dataset_id: str, name: str) -> str:
    """"Channel 6 (LA060001)": a radargram of a swath as it is named to the user, the channel
    first, its file's name after it; the name alone when the channel has no name of its own
    (its number not known)."""
    channel = channel_name(group, dataset_id)
    return name if not channel or channel == name else f"{channel} ({name})"


def located_text(found: int, differ: int, left: int) -> str:
    """What Locate File… did about the other missing files, in a sentence each ("" when
    there were none)."""
    def files(n):
        return "file" if n == 1 else "files"
    parts = []
    if found:
        parts.append(LOCATED_MORE.format(n=found, files=files(found)))
    if differ:
        one = differ == 1
        parts.append(LOCATED_DIFFER.format(
            n=differ, files=files(differ), have="has" if one else "have",
            were="was" if one else "were", they="it is" if one else "they are",
            them="it" if one else "them"))
    if left:
        parts.append(LOCATED_LEFT.format(n=left, files=files(left),
                                         are="is" if left == 1 else "are"))
    return " ".join(parts)


def channel_position_text(group) -> str:
    """"Channel 4 of 7 · 0.24 m left": which channel of its swath a group shows, by the number
    its file states, and how far it ran beside the line (``beside_text``); "Channel 4 · on the
    line" when the numbers have a gap, "4 of 7 · 0.12 m right" (its place in the group) when
    the files state none or this channel's number is not known."""
    known = group.by_number and group.current.number >= 1
    text = (CHANNEL_POSITION if not known else CHANNEL_NUMBER if group.complete
            else CHANNEL_NUMBER_ALONE)
    return text.format(i=group.shown + 1, n=len(group.channels), number=group.current.number,
                       beside=beside_text(group.current.offset))


def channel_name(group, dataset_id: str) -> str:
    """"Channel 4": the channel ``dataset_id`` of ``group`` as its row names it, by the
    number its file states, else by its place from the left of the line; a channel whose
    number is not known among numbered ones by its dataset's name (no number is made up).
    "" when it is none of the group's channels."""
    from ..core.channel_group import channel_name as named
    return named(group, dataset_id)


def channel_position_tip(group) -> str:
    """The tooltip of the position text: where the count comes from, and how to step."""
    text = (CHANNEL_POSITION_TIP if not group.by_number else CHANNEL_NUMBER_TIP
            if group.current.number >= 1 else CHANNEL_UNKNOWN_TIP)
    return text.format(i=group.shown + 1, n=len(group.channels), number=group.current.number,
                       beside=_beside_text(group.current.offset))


def _beside_text(offset: float) -> str:
    v = round(float(offset), 2) + 0.0
    if v == 0:
        return CHANNEL_ON_LINE
    return (CHANNEL_LEFT if v > 0 else CHANNEL_RIGHT).format(d=offset_text(abs(v)).lstrip("+"))


def _exec_once(menu: QMenu, pos) -> None:
    """Show a context menu, then free it (it is parented to the list and would pile up)."""
    menu.exec(pos)
    menu.deleteLater()


def typed_in_types() -> tuple:
    """The kinds of widget that use the arrow keys themselves (fields, spin boxes, lists,
    sliders): while one of them has the keyboard the arrow keys are its own."""
    from qgis.PyQt.QtWidgets import (QAbstractItemView, QAbstractSlider, QAbstractSpinBox,
                                     QComboBox, QLineEdit, QPlainTextEdit, QTextEdit)
    return (QLineEdit, QAbstractSpinBox, QComboBox, QAbstractSlider, QTextEdit,
            QPlainTextEdit, QAbstractItemView)


TYPED_IN = typed_in_types()


class _ElidedCheck(QCheckBox):
    """A check box whose text is cut in the middle with "…" (names on one line often share
    their start; the full name is in the tooltip)."""

    def __init__(self, text: str):
        super().__init__(text)
        self._full = text

    def full_text(self) -> str:
        return self._full

    def set_full_text(self, text: str) -> None:
        """Another name in the same place (the row of an array's channels), cut as the
        box's width needs."""
        if text != self._full:
            self._full = text
            self._elide()

    def sizeHint(self):
        hint = super().sizeHint()
        cut = self.fontMetrics().horizontalAdvance(self.text())
        full = self.fontMetrics().horizontalAdvance(self._full)
        return QSize(hint.width() - cut + full, hint.height())

    def _elide(self) -> None:
        indicator = self.style().pixelMetric(self.style().PixelMetric.PM_IndicatorWidth) + 8
        if not self.icon().isNull():            # a failed layer's sign before the name
            indicator += self.iconSize().width() + 4
        room = max(10, self.width() - indicator)
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle,
                                                      room))

    def resizeEvent(self, event):
        self._elide()
        super().resizeEvent(event)


class _ElidedLabel(QLabel):
    """A note on one line that takes the room there is and is cut at its end with "…": it
    never makes its row wider (the full text is in the tooltip)."""

    def __init__(self):
        super().__init__()
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def full_text(self) -> str:
        return self._full

    def set_full_text(self, text: str) -> None:
        self._full = text
        self._elide()

    def _elide(self) -> None:
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight,
                                                      max(10, self.width())))

    def resizeEvent(self, event):
        self._elide()
        super().resizeEvent(event)


class _SummaryButton(QToolButton):
    """The look summary beside a layer name: its text is cut at the end with "…" when the
    row is short of room (the full text leads its tooltip); the colour swatch always stays."""

    def __init__(self):
        super().__init__()
        self._full = ""
        self._tip = ""

    def full_text(self) -> str:
        return self._full

    def set_summary(self, text: str, tip: str) -> None:
        self._full, self._tip = text, tip
        super().setText(text)
        self._elide()
        self.updateGeometry()

    def _overhead(self) -> int:
        """Width of the button without its text (swatch, margins)."""
        return super().sizeHint().width() - self.fontMetrics().horizontalAdvance(self.text())

    def sizeHint(self):
        hint = super().sizeHint()
        cut = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(hint.width() - cut + self.fontMetrics().horizontalAdvance(self._full),
                     hint.height())

    def minimumSizeHint(self):
        room = self.fontMetrics().horizontalAdvance(MIN_SUMMARY_TEXT)
        full = self.fontMetrics().horizontalAdvance(self._full)
        return QSize(self._overhead() + min(room, full), self.sizeHint().height())

    def _elide(self) -> None:
        if not self._full:
            self.setToolTip(self._tip)
            return
        room = max(10, self.width() - self._overhead())
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, room)
        if shown != self.text():
            super().setText(shown)
        self.setToolTip(self._tip if shown == self._full else f"{self._full}\n{self._tip}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


class _DragHandle(QLabel):
    """The grip at the start of a row: dragging it moves the row (and the layer's drawing
    order)."""

    def __init__(self, row: "_LayerRow"):
        super().__init__("≡")
        self._row = row
        self._press = None
        self.setToolTip(HANDLE_TIP)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedWidth(self.fontMetrics().horizontalAdvance("≡") + 4)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        if (event.position().toPoint() - self._press).manhattanLength() \
                < QApplication.startDragDistance():
            return
        self._press = None
        self._row.start_drag()

    def mouseReleaseEvent(self, event):
        self._press = None
        super().mouseReleaseEvent(event)


class _LayerRow(QWidget):
    def __init__(self, layer: SectionLayer, owner: "LayerList"):
        super().__init__()
        self.dataset_id = layer.dataset.id
        #: the row's key among the list's rows: its dataset's id (``CHANNELS_ROW`` for the
        #: row of an array's channels, whose dataset is the channel shown)
        self.key = self.dataset_id
        self._owner = owner
        self.handle = _DragHandle(self)
        self.check = _ElidedCheck(layer_name(layer.dataset))
        self.check.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.check.setMinimumWidth(MIN_NAME_WIDTH)
        self.check.toggled.connect(lambda on: owner.set_visible(self.dataset_id, on))
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setFixedWidth(60)
        self.opacity.setToolTip("Opacity")
        self.opacity.valueChanged.connect(self._opacity_changed)
        self.opacity.sliderReleased.connect(self._opacity_changed)
        self.scale_button = _SummaryButton()
        self.scale_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.scale_button.setIconSize(QSize(40, 10))
        self._scale_tip = SCALE_TIP if layer.traces is None else SCALE_TRACES_TIP
        self.scale_button.clicked.connect(lambda: owner.edit_scale(self.dataset_id))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: _exec_once(owner.row_menu(self.dataset_id), self.mapToGlobal(pos)))
        for child in (self.check, self.opacity, self.scale_button):     # menu on the controls too
            child.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        # the controls in one line; a row of channels adds a second one below it
        box = QVBoxLayout(self)
        box.setContentsMargins(2, 1, 2, 1)
        gap = box.spacing()                     # the style's, between the controls
        box.setSpacing(0)
        row = self._line = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(gap)
        box.addLayout(row)
        row.addWidget(self.handle)
        row.addWidget(self.check, 1)
        row.addWidget(self.opacity)
        row.addWidget(self.scale_button)
        self._add_lines(box)
        self.update_from(layer)

    def _add_lines(self, box: QVBoxLayout) -> None:
        """More lines under the controls (none for an ordinary row)."""

    def update_from(self, layer: SectionLayer) -> None:
        style = layer.style
        for widget, setter, value in ((self.check, self.check.setChecked, style.visible),
                                      (self.opacity, self.opacity.setValue,
                                       round(style.opacity * 100))):
            widget.blockSignals(True)
            setter(value)
            widget.blockSignals(False)
        ok = layer.error is None
        self.opacity.setEnabled(ok)
        self.scale_button.setEnabled(ok)
        if style.scale is not None:
            self.scale_button.setIcon(ramp_icon(style.scale, 40, 10))
        self.scale_button.set_summary(_scale_text(layer),
                                      self._scale_tip if ok else self._off_tip(layer))
        d = layer.dataset
        tip = f"{layer_name(d)} (version {d.version})\n{type_label(d.kind)}"
        tip += f"\n{d.source_path}" if d.source_path else ""
        self.check.setToolTip(tip if ok else f"{tip}\n\n{layer.error}")
        # a layer that cannot be drawn: QGIS's critical icon in the row, the reason in the tip
        from ..ui.notes import ERROR, note_icon
        self.check.setIcon(QIcon() if ok else note_icon(ERROR))
        self.check._elide()
        self._share_room()

    def _off_tip(self, layer: SectionLayer) -> str:
        """Why the colour scale cannot be changed: the layer could not be read."""
        if layer.missing_library:
            return NEEDS_LIBRARY_TIP.format(name=layer.missing_library)
        if self._owner.file_missing(layer.dataset.id):
            return SCALE_MISSING_TIP
        return SCALE_OFF_TIP

    def _others(self) -> int:
        """Width of the row without the name and the summary: margins, the handle, the
        opacity slider and the spacing between them."""
        margins = self.layout().contentsMargins()
        shown = [w for w in (self.handle, self.check, self.opacity, self.scale_button)
                 if not w.isHidden()]
        fixed = sum(w.minimumWidth() for w in shown if w in (self.handle, self.opacity))
        gaps = max(0, self._line.spacing()) * (len(shown) - 1)
        return margins.left() + margins.right() + fixed + gaps

    def widths(self) -> tuple[int, int]:
        """(least, full): the row's width with the name and the summary at their least, and
        with both in full."""
        button = self.scale_button
        return (self._others() + MIN_NAME_WIDTH + button.minimumSizeHint().width(),
                self._others() + self.check.sizeHint().width() + button.sizeHint().width())

    def name_width(self) -> int:
        """The row's width with the name in full and the summary at its least."""
        return (self._others() + self.check.sizeHint().width()
                + self.scale_button.minimumSizeHint().width())

    def minimumSizeHint(self):
        """The row at its least (name and summary cut), whatever width the summary is held
        at just now: the layout's own least would follow the summary's width, which follows
        the row's (``_share_room``), and the list's width could swing between two states."""
        return QSize(self.widths()[0], super().minimumSizeHint().height())

    def _share_room(self) -> None:
        """The name gets the room first: the summary is cut (down to its least) before the
        name is; only then is the name cut too."""
        button = self.scale_button
        room = self.width() - self._others()
        full, least = button.sizeHint().width(), button.minimumSizeHint().width()
        width = max(least, min(full, room - max(MIN_NAME_WIDTH, self.check.sizeHint().width())))
        if button.minimumWidth() != width or button.maximumWidth() != width:
            button.setFixedWidth(width)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._share_room()

    def start_drag(self) -> None:
        """Drag this row (the list's drop moves it; a picture of the row follows the
        mouse)."""
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(ROW_MIME, QByteArray(self.key.encode("utf-8")))
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(QPoint(self.handle.width() // 2, self.height() // 2))
        drag.exec(Qt.DropAction.MoveAction)

    def _opacity_changed(self, *_):
        if self.opacity.isSliderDown():          # apply once on release, not per pixel
            return
        self._owner.set_opacity(self.dataset_id, self.opacity.value() / 100.0)


class _ChannelRow(_LayerRow):
    """The row of an array radar's channels: the controls of the channel shown, as any row
    has them, and under them where it stands in its swath ("Channel 4 of 7 · 0.24 m left",
    ``channel_position_text``) between an arrow
    to the previous and one to the next channel. The mouse wheel over the row steps too. The
    row is as wide as an ordinary one: the position has a fixed place under the name."""

    def __init__(self, layer: SectionLayer, owner: "LayerList", group):
        self._group = group
        self._wheel = 0
        super().__init__(layer, owner)
        self.key = CHANNELS_ROW
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)     # a click: the arrow keys step

    def _add_lines(self, box: QVBoxLayout) -> None:
        self.previous_button, self.next_button = QToolButton(), QToolButton()
        self.previous_button.setArrowType(Qt.ArrowType.LeftArrow)
        self.next_button.setArrowType(Qt.ArrowType.RightArrow)
        for button, step in ((self.previous_button, -1), (self.next_button, 1)):
            button.setAutoRaise(True)
            button.setAutoRepeat(True)          # held down: on through the channels
            button.setAutoRepeatDelay(400)
            button.setAutoRepeatInterval(150)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.clicked.connect(lambda _=False, s=step: self._step_clicked(s))
        self.position = QLabel()
        self.position.setAlignment(Qt.AlignmentFlag.AlignCenter)
        line = QHBoxLayout()
        line.setContentsMargins(self.handle.minimumWidth(), 0, 0, 2)
        line.setSpacing(2)
        for widget in (self.previous_button, self.position, self.next_button):
            widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            line.addWidget(widget)
        # files not found: a warning sign whose tooltip says it all (a text would be cut in
        # the narrow row); never widens the row
        from qgis.core import QgsApplication
        self.missing = QLabel()
        self.missing.setObjectName("channels_missing")
        size = self.fontMetrics().height()
        self.missing.setPixmap(QgsApplication.getThemeIcon("/mIconWarning.svg").pixmap(
            QSize(size, size)))
        self.missing.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.missing.hide()
        line.addWidget(self.missing)
        line.addStretch(1)
        box.addLayout(line)
        self._stepper = line
        self.opacity.installEventFilter(self)   # the wheel steps over the whole row

    def update_from(self, layer: SectionLayer, group=None) -> None:
        if group is not None:
            self._group = group
        self.dataset_id = layer.dataset.id
        self.check.set_full_text(layer_name(layer.dataset))
        super().update_from(layer)
        self._sync_position()

    def _step_clicked(self, step: int) -> None:
        """An arrow of the row was pressed: step, and take the keyboard, so that the arrow
        keys step on from here (a field being typed in keeps it)."""
        from qgis.PyQt.QtWidgets import QApplication, QDockWidget
        has, panel = QApplication.focusWidget(), self._owner
        while panel.parentWidget() is not None and not isinstance(panel, QDockWidget):
            panel = panel.parentWidget()
        if not (isinstance(has, TYPED_IN) and panel.isAncestorOf(has)):
            self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._owner.step_channel(step)

    def set_missing(self, n: int) -> None:
        """Say that the files of ``n`` of the swath's channels are not found (0: nothing)."""
        total = len(self._group.channels)
        text = CHANNELS_MISSING.format(n=n, total=total) if n else ""
        self.missing.setAccessibleName(text)
        self.missing.setToolTip(f"{text}.\n{CHANNELS_MISSING_TIP.format(n=n, total=total)}"
                                if n else "")
        self.missing.setVisible(bool(n))

    def missing_text(self) -> str:
        """"2 of 7 files not found" while some are, else "" (the sign's accessible name)."""
        return self.missing.accessibleName() if not self.missing.isHidden() else ""

    def _sync_position(self) -> None:
        from dataclasses import replace as with_
        group = self._group
        metrics = self.position.fontMetrics()
        # as wide as the widest position of this swath: the arrows stay where they are
        widest = max(metrics.horizontalAdvance(channel_position_text(with_(group, shown=i)))
                     for i in range(len(group.channels)))
        if self.position.minimumWidth() != widest + 4:
            self.position.setFixedWidth(widest + 4)
        self.position.setText(channel_position_text(group))
        self.position.setToolTip(channel_position_tip(group))
        for button, step, tip, end in (
                (self.previous_button, -1, PREVIOUS_CHANNEL_TIP, FIRST_CHANNEL_TIP),
                (self.next_button, 1, NEXT_CHANNEL_TIP, LAST_CHANNEL_TIP)):
            on = group.stepped(step) is not None
            if not on and button.isDown():
                button.setDown(False)           # held down to the end: the repeat stops
            button.setEnabled(on)
            button.setToolTip(tip if on else end)

    def _name_hint(self) -> int:
        """The name's width in full for the longest name of the swath: the list's width does
        not change from channel to channel."""
        own = self.check.sizeHint().width() - \
            self.check.fontMetrics().horizontalAdvance(self.check.full_text())
        return own + max(self.check.fontMetrics().horizontalAdvance(c.name)
                         for c in self._group.channels)

    def widths(self) -> tuple[int, int]:
        button = self.scale_button
        return (self._others() + MIN_NAME_WIDTH + button.minimumSizeHint().width(),
                self._others() + self._name_hint() + button.sizeHint().width())

    def name_width(self) -> int:
        return self._others() + self._name_hint() + self.scale_button.minimumSizeHint().width()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        margins = self.layout().contentsMargins()
        stepper = self._stepper.minimumSize().width() + margins.left() + margins.right()
        return QSize(max(hint.width(), stepper), hint.height())

    def wheelEvent(self, event):
        """One notch of the wheel, one channel: away from the user the previous one, towards
        the user the next. Taken also at the ends of the swath, so that the list does not
        scroll instead."""
        self._wheel += event.angleDelta().y()
        steps = int(self._wheel / 120)          # whole notches; the rest is kept
        self._wheel -= steps * 120
        for _ in range(abs(steps)):
            if not self._owner.step_channel(-1 if steps > 0 else 1):
                break
        event.accept()

    def eventFilter(self, obj, event):
        if obj is self.opacity and event.type() == QEvent.Type.Wheel:
            self.wheelEvent(event)
            return True
        return super().eventFilter(obj, event)


class LayerList(QWidget):
    """One row per dataset of the open profile, topmost layer first; the channels of an
    array radar share one row (``_ChannelRow``) unless the profile shows them as separate
    layers."""

    style_changed = pyqtSignal(str)
    dataset_removed = pyqtSignal(str)
    #: Apply Style to All Sections chosen for a model (the panel applies it, undoably)
    apply_all_requested = pyqtSignal(str)
    #: Fill Between Soundings pressed for the soundings of this point layer id
    fill_requested = pyqtSignal(str)
    #: the row of channels shows another channel (or the rows were made again)
    channel_shown = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.provider = None
        #: where an install's result is said (QGIS's message bar; None: QGIS's own)
        self.message_bar = None
        #: the panel's Apply to Other Profiles (``apply_others.ApplyOthers``); None: a list
        #: without a panel, which offers none
        self.apply_others = None
        self._install_task = None
        self._layers: dict[str, SectionLayer] = {}
        self._rows: dict[str, _LayerRow] = {}   # by row key, top first
        self._order: list[str] = []             # every layer's dataset id, top first
        self._group = None                      # the open profile's channels in one row
        title = QLabel("<b>Layers</b>")
        self._empty = QLabel(NO_DATASETS)
        from ..ui.notes import mute
        mute(self._empty)                       # the theme's muted text, not a fixed grey
        self._empty.setWordWrap(True)
        self._box = QWidget()
        self._box_layout = QVBoxLayout(self._box)
        self._box_layout.setContentsMargins(0, 0, 0, 0)
        self._box_layout.setSpacing(0)
        self._box_layout.addStretch(1)
        self._box.setAcceptDrops(True)
        self._box.installEventFilter(self)
        # Fill Between Soundings: under the rows (or the empty text), outside their scroll
        # area, so it is in view however many rows there are and nothing above moves when
        # it appears; hidden (taking no room) until the profile offers a fill
        self.fill_button = QToolButton()
        self.fill_button.setText(FILL_TEXT)
        self.fill_button.setToolTip(FILL_BUTTON_TIP)
        self.fill_button.clicked.connect(self._fill_clicked)
        self._fill_menu = QMenu(self)
        self._fill_offers: list[tuple[str, str]] = []
        self._fill_box = QWidget()
        fill_row = QHBoxLayout(self._fill_box)
        fill_row.setContentsMargins(2, 4, 2, 2)
        fill_row.addWidget(self.fill_button)
        fill_row.addStretch(1)
        self._fill_box.hide()
        self._scrolled = QWidget()
        scrolled = QVBoxLayout(self._scrolled)
        scrolled.setContentsMargins(0, 0, 0, 0)
        scrolled.setSpacing(0)
        scrolled.addWidget(self._box)
        scrolled.addStretch(1)
        self._scrolled.setAcceptDrops(True)
        self._scrolled.installEventFilter(self)
        # the room below the rows (and the button) takes a drop too: it lands last; above
        # the rows (the title) is no place to drop
        self.setAcceptDrops(True)
        self.installEventFilter(self)
        # where a dragged row will land: a line in the selection colour
        self._drop_line = QFrame(self._box)
        self._drop_line.setFrameShape(QFrame.Shape.HLine)
        self._drop_line.setFrameShadow(QFrame.Shadow.Plain)
        self._drop_line.setLineWidth(2)
        palette = self._drop_line.palette()
        palette.setColor(QPalette.ColorRole.WindowText,
                         palette.color(QPalette.ColorRole.Highlight))
        self._drop_line.setPalette(palette)
        self._drop_line.hide()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll = scroll
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._scrolled)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(title)
        layout.addWidget(self._empty)
        # the rows take the room, at most as tall as they are (``_fit_height``): what is
        # left goes below the button, so it sits right under the last row. No spacing
        # between the rows and the button's row: hiding it gives back exactly its height
        rows_and_button = QVBoxLayout()
        rows_and_button.setSpacing(0)
        rows_and_button.addWidget(scroll, 1)
        rows_and_button.addWidget(self._fill_box)
        rows_and_button.addStretch(0)
        layout.addLayout(rows_and_button, 1)
        self._hint_width = MIN_WIDTH
        #: the user dragged the splitter (or a saved width was restored): the list no longer
        #: widens by itself, so a list narrowed or collapsed by hand stays that way
        self.sized_by_user = False
        self.setMinimumWidth(MIN_WIDTH)

    def dataset_ids(self) -> list[str]:
        """The dataset of each row, top first (of a row of channels: the channel shown)."""
        return [row.dataset_id for row in self._rows.values()]

    def channel_group(self):
        """The channels the list shows in one row (``core.channel_group.ChannelGroup``), or
        None."""
        return self._group

    def _channels_of(self, layers: list[SectionLayer]):
        """The channel group of the profile ``layers`` belong to, when the provider shows
        its channels as one layer and every channel is among the layers."""
        group_of = getattr(self.provider, "channel_group", None)
        if not layers or group_of is None:
            return None
        group = group_of(layers[0].dataset.profile_id)
        if group is None or any(i not in self._layers for i in group.ids):
            return None
        return group

    def _key_of(self, dataset_id: str) -> str:
        """The key of the row that shows ``dataset_id`` (a row's key is taken as it is)."""
        if dataset_id not in self._rows and self._group is not None \
                and self._group.index_of(dataset_id) is not None:
            return CHANNELS_ROW
        return dataset_id

    def _row_of(self, dataset_id: str) -> _LayerRow | None:
        return self._rows.get(self._key_of(dataset_id))

    def set_layers(self, provider, layers: list[SectionLayer]) -> None:
        """Show ``layers`` (drawing order, bottom first). Rows are rebuilt only when the
        set of datasets changes, otherwise updated in place. The channels of an array radar
        get one row, where the topmost of them is drawn."""
        self.provider = provider
        self._layers = {la.dataset.id: la for la in layers}
        self._order = [la.dataset.id for la in reversed(layers)]
        group = self._group = self._channels_of(layers)
        members = set() if group is None else set(group.ids)
        keys = []
        for dataset_id in self._order:
            if dataset_id not in members:
                keys.append(dataset_id)
            elif CHANNELS_ROW not in keys:
                keys.append(CHANNELS_ROW)
        shown = {key: self._layers[group.current.dataset_id if key == CHANNELS_ROW else key]
                 for key in keys}
        if keys != list(self._rows):
            for row in self._rows.values():
                self._box_layout.removeWidget(row)
                row.deleteLater()
            self._rows = {}
            for i, key in enumerate(keys):
                row = _ChannelRow(shown[key], self, group) if key == CHANNELS_ROW \
                    else _LayerRow(shown[key], self)
                self._box_layout.insertWidget(i, row)
                self._rows[key] = row
        else:
            for key, row in self._rows.items():
                if key == CHANNELS_ROW:
                    row.update_from(shown[key], group)
                else:
                    row.update_from(shown[key])
        for row in self._rows.values():          # one layer: there is no order to change
            row.handle.setVisible(len(self._rows) > 1)
        if CHANNELS_ROW in self._rows:
            self._rows[CHANNELS_ROW].set_missing(len(self.missing_channels()))
        elif layers:
            self._name_separate_channels(layers[0].dataset.profile_id)
        self.channel_shown.emit()
        self._empty.setVisible(not keys)
        self._empty.setText(NO_DATASETS)
        self._fit_height()
        self._fit_width()

    def _name_separate_channels(self, profile_id: str) -> None:
        """Channels shown as separate layers: each row says which channel it is and where it
        ran, "LA010001 · Channel 1 · 0.36 m right" (the row of channels says it under the
        name)."""
        channels_of = getattr(self.provider, "channels", None)
        try:
            group = channels_of(profile_id) if channels_of is not None else None
        except Exception:                           # a name must never break the list
            group = None
        if group is None:
            return
        for channel in group.channels:
            row = self._rows.get(channel.dataset_id)
            layer = self._layers.get(channel.dataset_id)
            if row is None or layer is None:
                continue
            parts = [layer_name(layer.dataset), channel_name(group, channel.dataset_id),
                     beside_text(channel.offset)]
            row.check.set_full_text(" · ".join(dict.fromkeys(p for p in parts if p)))
            row.check.setToolTip(row.check.full_text())

    def set_fill_offers(self, offers: list[tuple[str, str]]) -> None:
        """(point layer id, "TEM soundings") of each set the open profile can fill between:
        none hides Fill Between Soundings, one adds that set's fill, several open a menu
        naming each. Nothing is added until the user presses it."""
        offers = list(offers)
        if offers == self._fill_offers and self._fill_box.isHidden() == (not offers):
            return
        self._fill_offers = offers
        self._fill_menu.clear()
        if len(offers) > 1:
            for layer_id, label in offers:
                self._fill_menu.addAction(label).triggered.connect(
                    lambda _=False, i=layer_id: self.fill_requested.emit(i))
            self.fill_button.setMenu(self._fill_menu)
            self.fill_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        else:
            self.fill_button.setMenu(None)
            self.fill_button.setPopupMode(QToolButton.ToolButtonPopupMode.DelayedPopup)
        self._fill_box.setVisible(bool(offers))

    def fill_offers(self) -> list[tuple[str, str]]:
        """What Fill Between Soundings offers now (empty while it is hidden)."""
        return list(self._fill_offers) if not self._fill_box.isHidden() else []

    def _fill_clicked(self, *_args) -> None:
        if len(self._fill_offers) == 1:
            self.fill_requested.emit(self._fill_offers[0][0])

    def reveal(self, dataset_id: str) -> None:
        """Scroll ``dataset_id``'s row into view and give its tick box the focus (a row just
        added by the user)."""
        row = self._row_of(dataset_id)
        if row is None:
            return
        self._scroll.ensureWidgetVisible(row)
        row.check.setFocus(Qt.FocusReason.OtherFocusReason)

    def hide_empty_text(self) -> None:
        """No profile open: the list says nothing (the panel says what to do next); the
        next profile's rows show the empty text again where there are none."""
        self._empty.hide()

    def set_columns_shown(self, shown: bool) -> None:
        """A profile without datasets whose section shows soundings or boreholes: the empty
        text says where those come from."""
        self._empty.setText(NO_DATASETS_COLUMNS if shown else NO_DATASETS)

    def _fit_height(self) -> None:
        """The rows' scroll area no taller than the rows (it scrolls when the list is
        shorter)."""
        rows = sum(r.sizeHint().height() for r in self._rows.values())   # no spacing
        self._scroll.setMaximumHeight(rows + 2 * self._scroll.frameWidth())

    def _fit_width(self) -> None:
        """Wide enough for every row's controls (the list never scrolls sideways). The
        preferred width shows every name and look in full up to ``MAX_HINT_WIDTH``, and the
        longest name in full (its look cut to the swatch) up to ``MAX_FIT_WIDTH``."""
        rows = list(self._rows.values())
        extra = (self.layout().contentsMargins().left() + self.layout().contentsMargins().right()
                 + self._scroll.verticalScrollBar().sizeHint().width() + 4)
        need = max([r.widths()[0] for r in rows], default=0) + extra
        full = max([r.widths()[1] for r in rows], default=0) + extra
        names = max([r.name_width() for r in rows], default=0) + extra
        self.setMinimumWidth(max(MIN_WIDTH, need))
        self._hint_width = max(self.minimumWidth(), min(full, MAX_HINT_WIDTH),
                               min(names, MAX_FIT_WIDTH))
        self.updateGeometry()
        self._grow_in_splitter()

    def _grow_in_splitter(self) -> None:
        """A splitter reads size hints only when first shown: widen this list to its hint
        by taking space from the widest neighbour. Never shrinks, and does nothing once the
        user has sized the list (``sized_by_user``)."""
        splitter = self.parentWidget()
        if self.sized_by_user or not isinstance(splitter, QSplitter):
            return
        sizes = splitter.sizes()
        i = splitter.indexOf(self)
        if i < 0 or sum(sizes) <= 0 or sizes[i] >= self._hint_width:
            return
        j = max((k for k in range(len(sizes)) if k != i), key=lambda k: sizes[k], default=None)
        if j is None:
            return
        grow = min(self._hint_width - sizes[i], max(0, sizes[j] - 200))
        sizes[i] += grow
        sizes[j] -= grow
        splitter.setSizes(sizes)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(max(hint.width(), self._hint_width), hint.height())

    def clear(self) -> None:
        self.set_layers(self.provider, [])

    # -- drawing order -----------------------------------------------------------------------
    def move_layer(self, dataset_id: str, where: str) -> None:
        """Move a row "top", "up", "down" or "bottom" (the top row is drawn on top)."""
        keys = list(self._rows)
        key = self._key_of(dataset_id)
        if key not in keys:
            return
        i = keys.index(key)
        target = {"top": 0, "up": i - 1, "down": i + 1, "bottom": len(keys) - 1}[where]
        self.move_to_row(key, min(max(target, 0), len(keys) - 1))

    def move_to_row(self, dataset_id: str, row: int) -> None:
        """Put ``dataset_id``'s row at ``row`` (0 = the top) and draw the layers in the new
        order; the order is kept with the profile. The channels of an array move together,
        in the order they have among themselves."""
        keys = list(self._rows)
        key = self._key_of(dataset_id)
        if key not in keys or self.provider is None:
            return
        keys.remove(key)
        keys.insert(min(max(row, 0), len(keys)), key)
        if keys == list(self._rows):
            return
        members = [] if self._group is None else \
            [i for i in self._order if self._group.index_of(i) is not None]
        ids = [i for k in keys for i in (members if k == CHANNELS_ROW else [k])]
        bottom_first = ids[::-1]
        layers = [self._layers[i] for i in bottom_first]
        self.provider.set_layer_order(layers[0].dataset.profile_id, bottom_first)
        self.set_layers(self.provider, layers)

    def _drop_slot(self, y: float) -> int:
        """The row a drop at ``y`` (in the box) lands on: before the first row whose middle
        lies below it."""
        rows = list(self._rows.values())
        return sum(1 for r in rows if r.geometry().center().y() < y)

    def _show_drop_line(self, slot: int) -> None:
        rows = list(self._rows.values())
        if not rows:
            return
        y = rows[slot].geometry().top() if slot < len(rows) else rows[-1].geometry().bottom()
        self._drop_line.setGeometry(0, max(0, y - 1), self._box.width(), 3)
        self._drop_line.raise_()
        self._drop_line.show()

    def eventFilter(self, obj, event):
        if obj is self._scrolled and event.type() == QEvent.Type.LayoutRequest:
            self._fit_height()                  # rows added, removed or grown
        if obj is self._box or obj is self._scrolled or obj is self:
            kind = event.type()
            if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
                if not event.mimeData().hasFormat(ROW_MIME):
                    return False
                if obj is self and kind != QEvent.Type.DragEnter and \
                        event.position().y() < self._scroll.geometry().top():
                    self._drop_line.hide()          # above the rows: not here
                    event.ignore()
                    return True
                # in the rows' box (the room under the list: past the last row)
                y = (event.position().y() if obj is self._box else
                     self._box.mapFrom(obj, event.position().toPoint()).y())
                if kind == QEvent.Type.Drop:
                    self._drop_line.hide()
                    dataset_id = bytes(event.mimeData().data(ROW_MIME)).decode("utf-8")
                    event.acceptProposedAction()
                    self.move_to_row(dataset_id, self._drop_slot(y))
                else:
                    self._show_drop_line(self._drop_slot(y))
                    event.acceptProposedAction()
                return True
            if kind == QEvent.Type.DragLeave:
                self._drop_line.hide()
        return super().eventFilter(obj, event)

    # -- style changes ---------------------------------------------------------------------
    def _update_style(self, dataset_id: str, **changes) -> None:
        if self.provider is None:
            return
        with self.provider.store.reading():     # one open file for what follows the change
            self._change_style(dataset_id, **changes)
        self.style_changed.emit(dataset_id)

    def _change_style(self, dataset_id: str, **changes) -> None:
        layer = self._layers.get(dataset_id)
        if layer is not None and self._group is not None \
                and self._group.index_of(dataset_id) is not None:
            # a channel of an array: the group has one look, opacity and tick
            profile_id = layer.dataset.profile_id
            style = replace(self.provider.style(self._group.current.dataset_id), **changes)
            self.provider.set_group_style(profile_id, style)
            self.sync_channels()
            self._fit_width()
            return
        style = replace(self.provider.style(dataset_id), **changes)
        self.provider.set_style(dataset_id, style)
        if layer is not None:
            layer.style = style
            row = self._rows.get(dataset_id)
            if row is not None:
                row.update_from(layer)
                self._fit_width()               # the scale text may have grown

    # -- the channels of an array radar --------------------------------------------------------
    def sync_channels(self) -> None:
        """The row of channels as the provider shows them now (another channel, or the
        group's look changed): the layers take the styles they are drawn with, the row the
        channel shown. The list keeps its width."""
        group = self._group
        if group is None or self.provider is None:
            return
        profile_id = self._layers[group.current.dataset_id].dataset.profile_id
        self.provider.restyle_channels(profile_id, list(self._layers.values()))
        now = self.provider.channel_group(profile_id)
        if now is None or now.ids != group.ids:
            return                              # the rows are made again with the layers
        self._group = now
        row = self._rows.get(CHANNELS_ROW)
        if row is not None:
            row.update_from(self._layers[now.current.dataset_id], now)
        self.channel_shown.emit()

    def has_channel_row(self) -> bool:
        """Whether the list shows the row of an array radar's channels."""
        return CHANNELS_ROW in self._rows

    def channel_group(self):
        """The channels the row of channels steps through (None without such a row)."""
        return self._group if CHANNELS_ROW in self._rows else None

    def missing_lines(self, swath: str) -> tuple[str, str]:
        """(one line for the panel, its tooltip) about the channels of the row whose files
        are not found: "2 of 7 channel files of LA0003 are not found (LA020003.DT,
        LA050003.DT). Right-click …", the full paths in the tooltip; ("", "") when all are
        found."""
        import os
        missing = self.missing_channels()
        group = self.channel_group()
        if not missing or group is None:
            return "", ""
        datasets = [self._layers[i].dataset for i in missing if i in self._layers]
        names = [os.path.basename((d.source_path or d.name).replace("\\", "/"))
                 for d in datasets]
        shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
        text = SWATH_MISSING.format(n=len(missing), total=len(group.channels), swath=swath,
                                    are="is" if len(missing) == 1 else "are", names=shown)
        paths = []
        for d in datasets:
            try:
                paths.append(str(self.provider.source_path(d)))
            except Exception:                       # noqa: BLE001 - the name is enough then
                paths.append(d.source_path or d.name)
        return text, "Not found:\n" + "\n".join(paths)

    def shown_missing_text(self) -> str:
        """The text the section shows in place of the channel on screen when its file is not
        found ("" when it is found, or without a row of channels)."""
        group = self.channel_group()
        if group is None or not self.file_missing(group.current.dataset_id):
            return ""
        current = group.current
        return SHOWN_MISSING.format(channel=channel_name(group, current.dataset_id) or "the "
                                    "channel", name=current.name)

    def step_channel(self, step: int) -> bool:
        """Show the channel ``step`` places on (negative: the previous ones) in the row of
        channels; False at the end of the swath, and without such a row."""
        group = self._group
        if group is None or self.provider is None:
            return False
        profile_id = self._layers[group.current.dataset_id].dataset.profile_id
        if not self.provider.step_channel(profile_id, step):
            return False
        self.sync_channels()
        return True

    def set_channels_separate(self, profile_id: str, separate: bool) -> None:
        """Show the profile's channels as separate layers (``separate``) or in one row
        again; kept with the profile."""
        if self.provider is None:
            return
        self.provider.set_channels_separate(profile_id, separate)
        layers = [self._layers[i] for i in reversed(self._order)]
        for la in layers:                       # each as it is drawn now
            la.style = self.provider.drawn_style(la.dataset)
        self.set_layers(self.provider, layers)

    def _add_channels(self, menu: QMenu, dataset_id: str) -> None:
        """Show Channels as Separate Layers, for a channel of an array radar (ticked while
        they are)."""
        layer = self._layers.get(dataset_id)
        channels_of = getattr(self.provider, "channels", None)
        if layer is None or channels_of is None:
            return
        profile_id = layer.dataset.profile_id
        channels = channels_of(profile_id)
        if channels is None or channels.index_of(dataset_id) is None:
            return
        action = menu.addAction(SEPARATE_TEXT)
        action.setCheckable(True)
        action.setChecked(self.provider.channels_separate(profile_id))
        action.setToolTip(SEPARATE_TIP)
        action.triggered.connect(
            lambda on=False: self.set_channels_separate(profile_id, bool(on)))
        menu.setToolTipsVisible(True)
        menu.addSeparator()

    def set_visible(self, dataset_id: str, visible: bool) -> None:
        self._update_style(dataset_id, visible=bool(visible))

    def set_opacity(self, dataset_id: str, opacity: float) -> None:
        self._update_style(dataset_id, opacity=min(1.0, max(0.0, float(opacity))))

    def set_scale(self, dataset_id: str, scale) -> None:
        self._update_style(dataset_id, scale=scale)

    # -- removing ----------------------------------------------------------------------------
    def row_menu(self, dataset_id: str) -> QMenu:
        """Context menu of a row (the caller shows and owns it)."""
        menu = QMenu(self)
        layer = self._layers.get(dataset_id)
        name = None if layer is None else layer.missing_library
        if name:
            action = menu.addAction(INSTALL_TEXT.format(name=name))
            action.setEnabled(self._install_task is None)
            action.triggered.connect(lambda: self.install_library(name))
            menu.addSeparator()
        lost = dataset_id if self.file_missing(dataset_id) else None
        if lost is None and self._group is not None and dataset_id in self._group.ids \
                and CHANNELS_ROW in self._rows:     # a channel that is not shown just now
            lost = next(iter(self.missing_channels()), None)
        if lost is not None:
            action = menu.addAction(LOCATE_TEXT)
            action.setToolTip(LOCATE_TIP)
            action.triggered.connect(lambda: self.locate_file(lost))
            menu.setToolTipsVisible(True)
            menu.addSeparator()
        display = menu.addAction(DISPLAY_TEXT)
        display.triggered.connect(lambda: self.edit_scale(dataset_id))
        if name:                                    # nothing read: nothing to display yet
            display.setEnabled(False)
            display.setToolTip(NEEDS_LIBRARY_TIP.format(name=name))
            menu.setToolTipsVisible(True)
        readings = None if layer is None or layer.mesh is None else layer.mesh.readings
        if readings is not None and readings.has_calculated:
            menu.addAction(MISFIT_TEXT).triggered.connect(
                lambda: self.show_misfit(dataset_id))
        menu.addAction(INFO_TEXT).triggered.connect(lambda: self.edit_info(dataset_id))
        menu.addSeparator()
        self._add_channels(menu, dataset_id)
        if len(self._rows) > 1:                     # one layer: there is no order to change
            self._add_moves(menu, dataset_id)
            menu.addSeparator()
        # a radargram's look goes over by Apply to Other Profiles › Display…; the old entry
        # stays where that submenu does not exist (models, fills)
        if not self._add_apply_others(menu, dataset_id):
            self._add_apply_all(menu, dataset_id)
        menu.addSeparator()
        channel = self._channel_of(dataset_id)
        menu.addAction(REMOVE_CHANNEL_TEXT.format(channel=channel) if channel else
                       REMOVE_TEXT).triggered.connect(lambda: self.remove_dataset(dataset_id))
        return menu

    def _channel_of(self, dataset_id: str) -> str:
        """"Channel 1": the channel of a swath ``dataset_id`` is, as its row names it; "" for
        a dataset that is no channel of the open profile's swath."""
        group = self._group
        if group is None or dataset_id not in group.ids:
            return ""
        return channel_name(group, dataset_id)

    def _add_moves(self, menu: QMenu, dataset_id: str) -> None:
        """Move to Top, Move Up, Move Down, Move to Bottom (disabled where they do
        nothing, the tooltip says why)."""
        ids = list(self._rows)
        key = self._key_of(dataset_id)
        i = ids.index(key) if key in ids else -1
        on_top, at_bottom = i <= 0, i < 0 or i == len(ids) - 1
        for text, where, off, tip in ((MOVE_TOP_TEXT, "top", on_top, ON_TOP_TIP),
                                      (MOVE_UP_TEXT, "up", on_top, ON_TOP_TIP),
                                      (MOVE_DOWN_TEXT, "down", at_bottom, AT_BOTTOM_TIP),
                                      (MOVE_BOTTOM_TEXT, "bottom", at_bottom, AT_BOTTOM_TIP)):
            action = menu.addAction(text)
            action.setEnabled(not off)
            if off:
                action.setToolTip(tip)
            action.triggered.connect(lambda _=False, w=where: self.move_layer(dataset_id, w))
        menu.setToolTipsVisible(True)

    def _add_apply_all(self, menu: QMenu, dataset_id: str) -> None:
        from ..core.dataset_types import type_label
        from .style_store import same_method
        targets = same_method(self.provider.store, dataset_id) if self.provider else []
        layer = self._layers.get(dataset_id)
        what = type_label(layer.dataset.kind) if layer is not None else "model"
        action = menu.addAction(APPLY_ALL_TEXT)
        missing = None if layer is None else layer.missing_library
        # a fill can also be added on the other profiles that show its soundings (asked on
        # the click: finding them reads every profile's soundings)
        fill = layer is not None and is_fill_kind(layer.dataset.kind) and \
            len(self.provider.store.profiles()) > 1
        if fill:
            targets = targets or [None]
        action.setEnabled(bool(targets) and not missing)
        tip = APPLY_ALL_FILL_TIP if fill else \
            APPLY_ALL_TIP if layer is None or layer.traces is None else APPLY_ALL_TRACES_TIP
        action.setToolTip(NEEDS_LIBRARY_TIP.format(name=missing) if missing else
                          (tip if targets else APPLY_ALL_OFF_TIP).format(what=what))
        menu.setToolTipsVisible(True)
        action.triggered.connect(lambda: self.apply_all_requested.emit(dataset_id))

    def _add_apply_others(self, menu: QMenu, dataset_id: str) -> bool:
        """Apply to Other Profiles, for a radargram: one of its settings (display, velocity,
        time zero source, the channel shown) for other profiles chosen in a list. An entry
        that cannot be used is greyed and says why. False when the row has no such menu."""
        entries = self.apply_others.entries(dataset_id) if self.apply_others is not None \
            else []
        if not entries:
            return False
        from .apply_others import MENU_TEXT
        sub = menu.addMenu(MENU_TEXT)
        sub.setToolTipsVisible(True)
        for what, text, off, tip in entries:
            action = sub.addAction(text)
            action.setEnabled(not off)
            action.setToolTip(off or tip)
            action.triggered.connect(
                lambda _=False, w=what: self.apply_others.start(w, dataset_id))
        return True

    def install_library(self, name: str) -> None:
        """Install segyio… (a layer whose reader needs a library that is missing): ask, then
        install it in a QGIS task; the result goes to the message bar, and on success the
        sections are read again."""
        from ..ui.lib_install import ask_install, start_install
        if self._install_task is not None or not ask_install(self, name):
            return
        self._install_task = start_install(name)
        self._install_task.done.connect(lambda ok, message: self._installed(name, ok, message))

    def _installed(self, name: str, ok: bool, message: str) -> None:
        from ..ui.lib_install import show_result
        self._install_task = None
        show_result(self.message_bar, name, ok, message, self)
        if ok and self.provider is not None:
            self.provider.notify_changed()          # the failed layers are read again

    def edit_info(self, dataset_id: str) -> None:
        """Dataset info…: method, array, spacing, inversion, reference (for provenance); a
        reflection section's vertical settings (the section is drawn again when they move it)."""
        from ..ui.dataset_info_dialog import DatasetInfoDialog
        if self.provider is None:
            return
        from qgis.core import QgsProject
        dlg = DatasetInfoDialog(self.provider.store, dataset_id, self, provider=self.provider,
                                project=QgsProject.instance())     # the section's project
        dlg.exec()
        if dlg.moved:
            self.provider.notify_changed()
        if dlg.result() and (dlg.swath_report or dlg.time_zero_changed):
            layer = self._layers.get(dataset_id)
            name = layer_name(layer.dataset) if layer is not None else dlg.dataset.name
            old = self._slices_outdated(dlg.dataset.profile_id)
            if dlg.swath_report or old:         # one radargram: the section shows the move
                from ..ui.time_slice_layers import SLICES_OLD
                said = dlg.swath_report or f"“{name}” has another time zero now."
                self.say(said + (" " + SLICES_OLD if old else ""))
        if dlg.result() and dlg.beside_changed:
            self.provider.channel_moved(dataset_id)
            layer = self._layers.get(dataset_id)
            if layer is not None and self._slices_outdated(layer.dataset.profile_id):
                from ..ui.time_slice_layers import SLICES_OLD
                self.say(f"“{layer_name(layer.dataset)}” runs at another distance beside "
                         f"the line now. {SLICES_OLD}")
        dlg.deleteLater()

    def _slices_outdated(self, profile_id: str) -> bool:
        """Whether time slices made before will not show a change to this profile's
        radargrams (``time_slice_layers.slices_outdated``)."""
        from qgis.core import QgsProject

        from ..ui.time_slice_layers import slices_outdated
        return self.provider is not None and slices_outdated(
            self.provider.store, QgsProject.instance(), profile_id)

    def say(self, text: str) -> None:
        """A line in QGIS's message bar (nothing without one, as in a bare test)."""
        if self.message_bar is not None:
            from ..ids import NAME
            self.message_bar.pushInfo(NAME, text)

    def file_missing(self, dataset_id: str) -> bool:
        """Whether the layer is read from a file that is not found now."""
        import os
        layer = self._layers.get(dataset_id)
        if self.provider is None or layer is None or not layer.dataset.source_path:
            return False
        if is_fill_kind(layer.dataset.kind):
            return False
        return not os.path.isfile(self.provider.source_path(layer.dataset))

    def missing_channels(self) -> list[str]:
        """The channels of the row of channels whose files are not found now (dataset ids,
        in the order they are stepped through)."""
        group = self._group
        return [] if group is None else [i for i in group.ids if self.file_missing(i)]

    def locate_others(self, folder: str, but: str = "") -> tuple[int, int, int]:
        """After one file was located in ``folder``: the other datasets of the project whose
        files are not found are looked for there by file name and linked again when the file
        is the one they were made from (the same content, as Locate File… checks; a file of
        other content is left). (linked again, left for other content, still not found)."""
        import os
        from pathlib import Path

        from ..core.model import file_fingerprint
        from ..ui.project_actions import model_source_path
        found, differ, left = {}, 0, 0
        for d in self.provider.missing_files():
            if d.id == but:
                continue
            there = os.path.join(folder, os.path.basename(d.source_path.replace("\\", "/")))
            try:
                mtime, sha1 = file_fingerprint(there) if os.path.isfile(there) else (0.0, "")
            except OSError:
                sha1 = ""
            if not sha1:
                left += 1
            elif d.source_sha1 and sha1 != d.source_sha1:
                differ += 1
            else:
                found[d.id] = (model_source_path(self.provider.store, Path(there)), mtime, sha1)
        self.provider.set_sources(found)
        return len(found), differ, left

    def locate_file(self, dataset_id: str) -> bool:
        """Locate File…: point the layer at its file where it lies now. Another file than
        the one it was made from is said and asked first. Its display and placement stay."""
        import os

        from qgis.PyQt.QtWidgets import QFileDialog

        from ..core.model import file_fingerprint
        from ..ui.project_actions import model_source_path
        layer = self._layers.get(dataset_id)
        if self.provider is None or layer is None:
            return False
        d = layer.dataset
        old = os.path.basename(d.source_path.replace("\\", "/"))
        start = os.path.join(str(self.provider.store.path.parent), old)
        path, _filter = QFileDialog.getOpenFileName(self, f"Locate {old}", start)
        if not path:
            return False
        try:
            mtime, sha1 = file_fingerprint(path)
        except OSError as exc:
            QMessageBox.warning(self, "Locate File", f"The file could not be read: {exc}")
            return False
        if d.source_sha1 and sha1 != d.source_sha1:
            answer = QMessageBox.question(
                self, "Locate File",
                LOCATE_OTHER.format(new=os.path.basename(path), old=old),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return False
        from pathlib import Path

        from qgis.PyQt.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)    # files are read whole
        try:
            self.provider.set_source(
                dataset_id, model_source_path(self.provider.store, Path(path)), mtime, sha1)
            counts = self.locate_others(os.path.dirname(path), dataset_id)
        finally:
            QApplication.restoreOverrideCursor()
        text = located_text(*counts)
        if text:
            self.say(text)
        return True

    def remove_dataset(self, dataset_id: str) -> bool:
        """Ask, then remove the dataset from its profile (store, provider; the section panel
        refreshes on the provider's change notice). The model file is not touched."""
        layer = self._layers.get(dataset_id)
        if self.provider is None or layer is None:
            return False
        d = layer.dataset
        from ..core.dataset_types import is_trace_kind
        traces = layer.traces is not None or is_trace_kind(d.kind)
        stays = (FILL_STAYS if is_fill_kind(d.kind) else
                 "The file stays where it is; you can add it again with Add Data." if traces
                 else "The model file stays where it is; you can add it again with Add Data.")
        channel = self._channel_of(dataset_id)
        if channel:                                 # one channel of a swath, not the swath
            others = len(self._group.channels) - 1
            profile = self.provider.store.profile(d.profile_id)
            text = REMOVE_CHANNEL_ASK.format(
                channel_lower=channel[:1].lower() + channel[1:], name=layer_name(d),
                profile=profile.name if profile is not None else "this profile",
                others=others, channels="channel" if others == 1 else "channels")
        else:
            text = REMOVE_ASK.format(name=layer_name(d), stays=stays)
        if traces and self._slices_outdated(d.profile_id):
            from ..ui.time_slice_layers import SLICES_OLD
            text += "\n\n" + SLICES_OLD
        answer = QMessageBox.question(
            self, "Remove from Profile", text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self.provider.remove_dataset(dataset_id)
        self.dataset_removed.emit(dataset_id)
        return True

    def edit_scale(self, dataset_id: str) -> None:
        layer = self._layers.get(dataset_id)
        if layer is None:
            return
        dialog = DisplayDialog(self, layer)
        dialog.applied_style.connect(lambda style: self.set_display(dataset_id, **{
            f: getattr(style, f) for f in DISPLAY_FIELDS}))
        dialog.exec()
        dialog.deleteLater()

    def show_misfit(self, dataset_id: str) -> None:
        """Open (or bring forward) the misfit summary for this layer."""
        from ..ui.misfit_panel import MisfitSummary
        layer = self._layers.get(dataset_id)
        if layer is None or layer.mesh is None or layer.mesh.readings is None:
            return
        if getattr(self, "_misfit", None) is None:
            self._misfit = MisfitSummary(self)
        self._misfit.show_layer(layer)
        self._misfit.show()
        self._misfit.raise_()

    def set_display(self, dataset_id: str, **changes) -> None:
        """Change how a layer is drawn (scale, mode, contours, coverage fade)."""
        self._update_style(dataset_id, **changes)
