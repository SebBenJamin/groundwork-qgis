"""'Time Slices' dialog: which profiles' radargrams go into a time slice, the time window (one
slice or several of the same thickness), the grid and the picture-only steps.

The dialog only collects the choice (``profile_ids``, ``windows``, ``options``); the plugin
makes the slices in a QGIS task on OK. The last choice is kept in the QGIS project as JSON
(project entry ``time_slices`` in the legacy scope, ids.LEGACY_ID); ``read_settings`` /
``write_settings`` need no widgets."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from qgis.core import QgsProject
from qgis.gui import QgsCollapsibleGroupBox, QgsDoubleSpinBox, QgsSpinBox
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QLocale, Qt, QTimer
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QGroupBox,
                                 QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..core.numbers import fmt_trim
from ..core.time_slice import RADIUS_SPACINGS
from ..section.scale_dialog import DEWOW_TEXT
from ..section.time_slices import (DEWOW_PERIODS, RadarProfile, SliceOptions, dewow_is_measured,
                                   known_frequency, radar_profiles, shared_velocity, shortest_record,
                                   suggested_dewow)
from .focus_order import set_reading_order
from .help import add_help_button
from .profile_checklist import (DESELECT_ALL_TIP, NO_PROFILE, SELECT_ALL_TIP,  # noqa: F401
                                ProfileChecklist, counted)
from .project_actions import SCOPE
from .time_slice_layers import window_text

TITLE = "Time Slices"
MENU_TEXT = "Time Slices…"
MENU_TIP = "A map of how strong the radar reflections are in one time window"
NO_RADAR_TIP = "This project has no radargrams yet: add radar files with Add Data… first"
KEY = "time_slices"
NS = 1e-9
#: positions are never finer than 1 cm in a Groundwork project
MIN_CELL, DEFAULT_CELL, DEFAULT_FILL = 0.01, 0.05, 2
MAX_SLICES = 50
#: without a recorded time to go by, the window first offered (ns)
DEFAULT_WINDOW = (10.0, 20.0)
AUTOMATIC = "Automatic"
#: beside the dewow window, as the Display dialog labels it
WINDOW_LABEL = "Window"
NO_THICKNESS = "To must be later than From."
TOO_THIN = "Too many slices for this time window: each would be thinner than 0.1 ns."
DEWOW_TIP = ("The slow drift of each trace is taken off as a running mean over this time. "
             f"{AUTOMATIC}: {fmt_trim(DEWOW_PERIODS, 1)} periods of each radargram's antenna "
             "frequency, measured from its traces when the file does not state it")
BACKGROUND_TIP = ("What all traces of a line share is taken off: the antenna's ringing, but "
                  "also a flat layer that runs along the whole line. Such a layer vanishes "
                  "from the slice; read it in the profile")
LEVEL_TIP = ("Antennas and swaths differ in strength as a whole. Each radargram, then each "
             "profile, is scaled to the same median, so they do not show as stripes")
FILL_TIP = ("Empty cells this close to a cell with traces take the mean of their neighbours; "
            "0 leaves every cell without a trace empty")
CELL_TIP = "The size of the slice's cells"
#: how a cell's value is made (``SliceOptions.gridding``), as the Grid group offers it
GRIDDINGS = {"cells": "Traces in the Cell", "weighted": "Weighted within a Radius"}
GRIDDING_TIP = ("Traces in the Cell: each cell shows the mean of the traces that fall into it, "
                "gaps can be filled from neighbouring cells.\nWeighted within a Radius: each "
                "cell shows the mean of all traces within the radius, nearer ones counting "
                "more. It calms the speckle of single traces and the hatch where lines lie "
                "side by side, and blurs what is smaller than the radius. A cell with no trace "
                "within the radius stays empty")
RADIUS_TIP = ("Traces this close to a cell count for it. "
              f"{AUTOMATIC}: {fmt_trim(RADIUS_SPACINGS, 1)} times the larger of the distance "
              "between neighbouring traces along a line and between neighbouring lines, "
              "measured from the traces' positions")
MAX_RADIUS = 100.0
#: what is taken of each trace in the window (``SliceOptions.measure``): the choice, its tip
MEASURE_CHOICES = {
    "mean": ("Mean Absolute Amplitude", "The mean of the samples' strength in the window"),
    "envelope": ("Envelope", "The mean of the wave's envelope (its outline) in the window: "
                             "a little calmer, less dependent on where a wavelet's peaks "
                             "fall"),
    "rms": ("RMS", "The root mean square of the samples in the window: strong samples "
                   "count more than in the mean"),
    "max": ("Maximum", "The strongest sample in the window: single strong reflections "
                       "stand out, and so does noise"),
}
MEASURE_TIP = "What each trace gives for the slice from its samples in the time window"
#: said under the time window when a slice is thinner than about one period (``THIN_SHARE``
#: of it) of the radargrams' dominant frequency
THIN = ("{which} thinner than one period of these radargrams' dominant frequency (about "
        "{period} ns): single wavelets may show as speckle; a thicker slice is calmer.")
THIN_SHARE = 0.9
DEFAULT_RUNNING = 10.0
RUNNING_TIP = ("Each radargram is brought to the level of the others on its profile place by "
               "place, with the median over this length along the line: stripes that come "
               "and go along the line fade. It costs this: anything that runs along a line "
               "for longer than this length is weakened as well")
COUNT_TIP = ("More than one: the time from From to To is cut into this many slices of the "
             "same thickness, each a layer of its own")
NOT_CHANGED = "The radargrams are not changed."


@dataclass
class SliceSettings:
    """The dialog's last choice. Times in ns; ``t_from`` / ``t_to`` None: offered from the
    recorded time, and they hold all ``count`` slices between them (``spans``; a choice kept
    by an earlier version had the first slice between them and is read as what it gave);
    ``dewow_ns`` None: the window offered for the radargrams (0: fitted to each);
    ``unticked``: the ids of the profiles left out."""
    t_from: float | None = None
    t_to: float | None = None
    count: int = 1
    spans: bool = True
    cell: float = DEFAULT_CELL
    fill: int = DEFAULT_FILL
    dewow: bool = True
    dewow_ns: float | None = None
    background: bool = True
    level: bool = True
    unticked: list = field(default_factory=list)
    #: "cells" or "weighted" (``SliceOptions.gridding``); ``radius`` m, None: automatic
    gridding: str = "cells"
    radius: float | None = None
    #: what is taken of each trace (``SliceOptions.measure``)
    measure: str = "mean"
    #: the levelling along each line (``SliceOptions.running``) and its length, m
    running: bool = False
    running_m: float = DEFAULT_RUNNING

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, text: str) -> "SliceSettings":
        """From ``to_json``; missing or unreadable values take the defaults."""
        try:
            raw = json.loads(text) if text else {}
        except ValueError:
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        out = cls()

        def number(key, lowest=None):
            v = raw.get(key)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
                return None
            return None if lowest is not None and v < lowest else float(v)
        out.t_from, out.t_to = number("t_from", 0.0), number("t_to", 0.0)
        out.dewow_ns = number("dewow_ns", 0.0)
        cell, fill, count = number("cell", MIN_CELL), number("fill", 0), number("count", 1)
        out.cell = DEFAULT_CELL if cell is None else cell
        out.fill = DEFAULT_FILL if fill is None else int(fill)
        out.count = 1 if count is None else min(MAX_SLICES, int(count))
        if raw.get("spans") is not True and out.t_from is not None and out.t_to is not None:
            # kept by a version whose From-To was the first slice: the same slices as then
            out.t_to = round(out.t_from + out.count * (out.t_to - out.t_from), 1)
        for key in ("dewow", "background", "level"):
            if isinstance(raw.get(key), bool):
                setattr(out, key, raw[key])
        if isinstance(raw.get("unticked"), list):
            out.unticked = [str(v) for v in raw["unticked"]]
        if raw.get("gridding") in GRIDDINGS:
            out.gridding = raw["gridding"]
        if raw.get("measure") in MEASURE_CHOICES:
            out.measure = raw["measure"]
        if isinstance(raw.get("running"), bool):
            out.running = raw["running"]
        running_m = number("running_m", 0.5)
        out.running_m = DEFAULT_RUNNING if running_m is None else min(10000.0, running_m)
        radius = number("radius", MIN_CELL)
        out.radius = None if radius is None else min(MAX_RADIUS, radius)
        return out


def read_settings(project) -> SliceSettings:
    return SliceSettings.from_json(project.readEntry(SCOPE, KEY, "")[0])


def write_settings(project, settings: SliceSettings) -> None:
    project.writeEntry(SCOPE, KEY, settings.to_json())


def offered_window(profiles: list[RadarProfile]) -> tuple[float, float]:
    """The time window (ns) first offered: a tenth of the shortest recorded time thick,
    starting a tenth of it after time zero, in whole ns."""
    record = shortest_record(profiles)
    if record is None:
        return DEFAULT_WINDOW
    tenth = max(1.0, round(record / NS / 10))
    return tenth, 2 * tenth


def _spin(name: str, lo: float, hi: float, decimals: int, suffix: str, tip: str = ""
          ) -> QgsDoubleSpinBox:
    box = QgsDoubleSpinBox()
    box.setObjectName(name)
    box.setDecimals(decimals)
    box.setRange(lo, hi)
    box.setSuffix(suffix)
    if tip:
        box.setToolTip(tip)
    return box


class TimeSlicesDialog(QDialog):
    def __init__(self, store, provider=None, project: QgsProject | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setObjectName("time_slices_dialog")
        self.store, self.provider = store, provider
        self.project = project if project is not None else QgsProject.instance()
        self.profiles = radar_profiles(store)
        saved = read_settings(self.project)
        self._saved_dewow = saved.dewow_ns
        self._velocity = shared_velocity(self.profiles)
        #: the dewow window offered (ns; 0: none); None while it is still to be measured on a
        #: radargram, which is done once the dialog shows (``suggest``)
        self._suggested_ns = None
        if not dewow_is_measured(self.profiles) or provider is None:
            self._suggested_ns = self._offered(suggested_dewow(provider, self.profiles))

        page = QWidget()
        column = QVBoxLayout(page)
        column.addWidget(self._profiles_group(saved))
        column.addWidget(self._window_group(saved))
        column.addWidget(self._grid_group(saved))
        self.picture_group = self._picture_group(saved)
        column.addWidget(self.picture_group)
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(page)

        self.problem = QLabel()
        self.problem.setObjectName("slice_problem")
        self.problem.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        add_help_button(buttons, "time_slices")
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        outer = QVBoxLayout(self)
        outer.addWidget(scroll, 1)
        outer.addWidget(self.problem)
        outer.addWidget(buttons)
        screen = self.screen().availableGeometry()
        hint = page.sizeHint()
        self.resize(min(max(480, hint.width() + 40), 1000, screen.width() - 80),
                    min(hint.height() + 80, 580, screen.height() - 80))
        self._sync()
        set_reading_order(self)

    @staticmethod
    def _offered(suggested: float | None) -> float:
        return 0.0 if suggested is None else round(suggested / NS, 1)

    def showEvent(self, event):
        super().showEvent(event)
        if self._suggested_ns is None:          # once the dialog is drawn
            QTimer.singleShot(50, self.suggest)

    def suggest(self) -> None:
        """Measure the dewow window offered on a radargram when that is still to be done
        (the dialog shows first: reading the radargram takes a moment) and offer it: in the
        field, unless the user's last choice is kept, and as its clear value."""
        if self._suggested_ns is not None:
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._suggested_ns = self._offered(suggested_dewow(self.provider, self.profiles))
        finally:
            QGuiApplication.restoreOverrideCursor()
        if sip.isdeleted(self.dewow_spin):
            return
        self.dewow_spin.setClearValue(self._suggested_ns)
        if self._saved_dewow is None and not self._dewow_typed:     # never over the user's
            self.dewow_spin.setValue(self._suggested_ns)
        self._sync()                            # a frequency measured now: the note

    # -- building ----------------------------------------------------------------------------
    def _profiles_group(self, saved: SliceSettings) -> QGroupBox:
        group = QGroupBox("Profiles")
        box = QVBoxLayout(group)
        rows = [(p.id, f"{p.name} ({counted(len(p.datasets), 'radargram', 'radargrams')})",
                 p.id not in saved.unticked) for p in self.profiles]
        self.checklist = ProfileChecklist(
            rows, self._count_text, "slice",
            "The radargrams of the ticked profiles go into the slice")
        self.profile_list = self.checklist.list
        self.profile_list.setObjectName("slice_profiles")
        self.count_label = self.checklist.count_label
        self.select_all = self.checklist.select_all
        self.deselect_all = self.checklist.deselect_all
        self.checklist.changed.connect(lambda: self._sync())
        box.addWidget(self.checklist)
        return group

    def _tick_all(self, on: bool) -> None:
        """Tick or untick every profile at once (the texts are brought up to date once, not
        for each profile)."""
        self.checklist.tick_all(on)

    def _window_group(self, saved: SliceSettings) -> QGroupBox:
        group = QGroupBox("Time Window")
        grid = QGridLayout(group)
        first, last = offered_window(self.profiles)
        tip = "Counted from each radargram's own time zero"
        self.from_spin = _spin("slice_from", 0.0, 100000.0, 1, " ns", tip)
        self.to_spin = _spin("slice_to", 0.0, 100000.0, 1, " ns", tip)
        self.from_spin.setClearValue(first)
        self.to_spin.setClearValue(last)
        self.from_spin.setValue(first if saved.t_from is None else saved.t_from)
        self.to_spin.setValue(last if saved.t_to is None else saved.t_to)
        self.count_spin = QgsSpinBox()
        self.count_spin.setObjectName("slice_number")
        self.count_spin.setRange(1, MAX_SLICES)
        self.count_spin.setClearValue(1)
        self.count_spin.setValue(saved.count)
        self.count_spin.setToolTip(COUNT_TIP)
        self.window_note = QLabel()
        self.window_note.setObjectName("slice_window_note")
        self.window_note.setWordWrap(True)
        self.window_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        grid.addWidget(QLabel("From"), 0, 0)
        grid.addWidget(self.from_spin, 0, 1)
        grid.addWidget(QLabel("To"), 0, 2)
        grid.addWidget(self.to_spin, 0, 3)
        grid.addWidget(QLabel("Number of slices"), 1, 0)
        grid.addWidget(self.count_spin, 1, 1)
        grid.addWidget(self.window_note, 2, 0, 1, 5)
        grid.setColumnStretch(4, 1)
        for spin in (self.from_spin, self.to_spin, self.count_spin):
            spin.valueChanged.connect(self._sync)
        return group

    def _grid_group(self, saved: SliceSettings) -> QGroupBox:
        group = QGroupBox("Grid")
        grid = QGridLayout(group)
        self.cell_spin = _spin("slice_cell", MIN_CELL, 100.0, 2, " m", CELL_TIP)
        self.cell_spin.setSingleStep(0.01)
        self.cell_spin.setClearValue(DEFAULT_CELL)
        self.cell_spin.setValue(saved.cell)
        self.fill_spin = QgsSpinBox()
        self.fill_spin.setObjectName("slice_fill")
        self.fill_spin.setRange(0, 50)
        self.fill_spin.setSuffix(" cells")
        self.fill_spin.setMinimumWidth(self.fill_spin.fontMetrics().horizontalAdvance("50 cells") + 60)
        self.fill_spin.setSpecialValueText("Off")
        self.fill_spin.setClearValue(DEFAULT_FILL)
        self.fill_spin.setValue(saved.fill)
        self.fill_spin.setToolTip(FILL_TIP)
        self.gridding_combo = QComboBox()
        self.gridding_combo.setObjectName("slice_gridding")
        for key, text in GRIDDINGS.items():
            self.gridding_combo.addItem(text, key)
        self.gridding_combo.setCurrentIndex(max(0, self.gridding_combo.findData(saved.gridding)))
        self.gridding_combo.setToolTip(GRIDDING_TIP)
        self.radius_spin = _spin("slice_radius", 0.0, MAX_RADIUS, 2, " m", RADIUS_TIP)
        self.radius_spin.setSingleStep(0.05)
        self.radius_spin.setSpecialValueText(AUTOMATIC)
        self.radius_spin.setClearValue(0.0)
        self.radius_spin.setValue(saved.radius or 0.0)
        self.fill_label = QLabel("Fill gaps up to")
        self.fill_label.setBuddy(self.fill_spin)
        self.radius_label = QLabel("Radius")
        self.radius_label.setBuddy(self.radius_spin)
        gridding_label = QLabel("Cell value")
        gridding_label.setBuddy(self.gridding_combo)
        grid.addWidget(QLabel("Cell size"), 0, 0)
        grid.addWidget(self.cell_spin, 0, 1)
        grid.addWidget(gridding_label, 1, 0)
        grid.addWidget(self.gridding_combo, 1, 1)
        grid.addWidget(self.fill_label, 1, 2)
        grid.addWidget(self.fill_spin, 1, 3)
        grid.addWidget(self.radius_label, 1, 2)
        grid.addWidget(self.radius_spin, 1, 3)
        grid.setColumnStretch(4, 1)
        self.gridding_combo.currentIndexChanged.connect(self._sync)
        return group

    def _picture_group(self, saved: SliceSettings) -> QgsCollapsibleGroupBox:
        group = QgsCollapsibleGroupBox("Picture")
        group.setObjectName("slice_picture")
        grid = QGridLayout(group)
        self.dewow_check = QCheckBox(DEWOW_TEXT)            # as in the Display dialog
        self.dewow_check.setObjectName("slice_dewow")
        self.dewow_check.setChecked(saved.dewow)
        self.dewow_check.setToolTip(DEWOW_TIP)
        self.dewow_spin = _spin("slice_dewow_window", 0.0, 10000.0, 1, " ns", DEWOW_TIP)
        self.dewow_spin.setSpecialValueText(AUTOMATIC)
        offered = self._suggested_ns or 0.0
        self.dewow_spin.setClearValue(offered)
        self.dewow_spin.setValue(offered if saved.dewow_ns is None else saved.dewow_ns)
        self._dewow_typed = False               # the user changed the window (``suggest``)
        self.dewow_spin.valueChanged.connect(lambda *_: setattr(self, "_dewow_typed", True))
        self.background_check = QCheckBox("Remove background (mean trace of each line)")
        self.background_check.setObjectName("slice_background")
        self.background_check.setChecked(saved.background)
        self.background_check.setToolTip(BACKGROUND_TIP)
        self.level_check = QCheckBox("Level lines and channels")
        self.level_check.setObjectName("slice_level")
        self.level_check.setChecked(saved.level)
        self.level_check.setToolTip(LEVEL_TIP)
        self.not_changed = QLabel(NOT_CHANGED)
        self.not_changed.setObjectName("slice_not_changed")
        self.dewow_label = QLabel(WINDOW_LABEL)
        self.dewow_label.setBuddy(self.dewow_spin)
        self.measure_combo = QComboBox()
        self.measure_combo.setObjectName("slice_measure")
        for i, (key, (text, tip)) in enumerate(MEASURE_CHOICES.items()):
            self.measure_combo.addItem(text, key)
            self.measure_combo.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
        self.measure_combo.setCurrentIndex(max(0, self.measure_combo.findData(saved.measure)))
        self.measure_combo.setToolTip(MEASURE_TIP)
        measure_label = QLabel("Value per trace")
        measure_label.setBuddy(self.measure_combo)
        grid.addWidget(measure_label, 0, 0)
        grid.addWidget(self.measure_combo, 0, 1, 1, 2)
        grid.addWidget(self.dewow_check, 1, 0)
        grid.addWidget(self.dewow_label, 1, 1)
        grid.addWidget(self.dewow_spin, 1, 2)
        grid.addWidget(self.background_check, 2, 0, 1, 4)
        grid.addWidget(self.level_check, 3, 0, 1, 4)
        self.running_check = QCheckBox("Level along each line over")
        self.running_check.setObjectName("slice_running")
        self.running_check.setChecked(saved.running)
        self.running_check.setToolTip(RUNNING_TIP)
        self.running_spin = _spin("slice_running_length", 0.5, 10000.0, 1, " m", RUNNING_TIP)
        self.running_spin.setClearValue(DEFAULT_RUNNING)
        self.running_spin.setValue(saved.running_m)
        grid.addWidget(self.running_check, 4, 0)
        grid.addWidget(self.running_spin, 4, 1, 1, 2)
        self.running_check.toggled.connect(self._sync)
        grid.addWidget(self.not_changed, 5, 0, 1, 4)
        grid.setColumnStretch(3, 1)
        self.dewow_check.toggled.connect(self._sync)
        return group

    # -- out -----------------------------------------------------------------------------------
    def profile_ids(self) -> list[str]:
        """The ticked profiles' ids."""
        return self.checklist.ticked()

    def windows(self) -> list[tuple[float, float]]:
        """The (from, to) of every slice asked for, in ns after time zero."""
        first, last = self.from_spin.value(), self.to_spin.value()
        n = self.count_spin.value()
        edges = [round(first + i * (last - first) / n, 1) for i in range(n)] + [round(last, 1)]
        return list(zip(edges[:-1], edges[1:]))

    def options(self) -> SliceOptions:
        self.suggest()
        window = self.dewow_spin.value()
        return SliceOptions(cell=round(self.cell_spin.value(), 2), fill=self.fill_spin.value(),
                            dewow=self.dewow_check.isChecked(),
                            dewow_window=window * NS if window > 0 else None,
                            background=self.background_check.isChecked(),
                            level=self.level_check.isChecked(),
                            gridding=self.gridding_combo.currentData(),
                            radius=self._radius(),
                            measure=self.measure_combo.currentData(),
                            running=self.running_check.isChecked(),
                            running_length=round(self.running_spin.value(), 1))

    def _radius(self) -> float | None:
        """The radius typed (m), None for automatic."""
        radius = round(self.radius_spin.value(), 2)
        return radius if radius > 0 else None

    def settings(self) -> SliceSettings:
        self.suggest()
        ticked = set(self.profile_ids())
        dewow = round(self.dewow_spin.value(), 1)
        return SliceSettings(
            t_from=self.from_spin.value(), t_to=self.to_spin.value(),
            count=self.count_spin.value(), cell=round(self.cell_spin.value(), 2),
            fill=self.fill_spin.value(), dewow=self.dewow_check.isChecked(),
            # the window offered is not a choice: another survey is offered its own
            dewow_ns=None if dewow == self._suggested_ns else dewow,
            background=self.background_check.isChecked(), level=self.level_check.isChecked(),
            unticked=[p.id for p in self.profiles if p.id not in ticked],
            gridding=self.gridding_combo.currentData(), radius=self._radius(),
            measure=self.measure_combo.currentData(), running=self.running_check.isChecked(),
            running_m=round(self.running_spin.value(), 1))

    def problems(self) -> list[str]:
        out = [] if self.profile_ids() else [NO_PROFILE]
        if not self.to_spin.value() > self.from_spin.value():
            out.append(NO_THICKNESS)
        elif any(not b > a for a, b in self.windows()):
            out.append(TOO_THIN)
        return out

    def accept(self):
        if self.problems():
            return
        write_settings(self.project, self.settings())
        super().accept()

    # -- state ---------------------------------------------------------------------------------
    def _count_text(self, ticked=None) -> str:
        ticked = set(self.profile_ids() if ticked is None else ticked)
        profiles = [p for p in self.profiles if p.id in ticked]
        n, m = len(profiles), sum(len(p.datasets) for p in profiles)
        return f"{counted(n, 'profile', 'profiles')}, {counted(m, 'radargram', 'radargrams')}"

    def _depth_text(self, first: float, last: float) -> str:
        """The window as depth when the radargrams share a velocity, else ""."""
        if self._velocity is None:
            return ""
        v = self._velocity * NS                 # m/ns
        return (f"about {fmt_trim(first * v / 2, 1)}–{fmt_trim(last * v / 2, 1)} m at "
                f"{fmt_trim(v, 3)} m/ns")

    def _window_text(self) -> str:
        if {NO_THICKNESS, TOO_THIN} & set(self.problems()):
            return ""
        windows = self.windows()
        parts = []
        if len(windows) > 1:
            thick = fmt_trim((windows[-1][1] - windows[0][0]) / len(windows), 1)
            parts.append(f"{len(windows)} slices of {thick} ns, from "
                         f"{window_text(*windows[0])} to {window_text(*windows[-1])}")
        depth = self._depth_text(windows[0][0], windows[-1][1])
        if depth:
            parts.append(depth)
        text = "; ".join(parts)
        text = text[:1].upper() + text[1:]
        hint = self._thin_text(windows)
        return f"{text}\n{hint}" if text and hint else (text or hint)

    def _thin_text(self, windows) -> str:
        """A sentence when the slices are thinner than one period of the ticked radargrams'
        dominant frequency, where it is known and trustworthy (``known_frequency``); ""
        otherwise. Only a hint: nothing is blocked or changed."""
        ticked = set(self.profile_ids())
        hz = known_frequency(self.store, [p for p in self.profiles if p.id in ticked])
        if not hz:
            return ""
        period = 1.0 / hz / NS
        thick = min(b - a for a, b in windows)
        if thick >= THIN_SHARE * period:
            return ""
        which = "Each slice is" if len(windows) > 1 else "The slice is"
        return THIN.format(which=which, period=QLocale().toString(round(period, 1), "f", 1))

    def _sync(self, *_args) -> None:
        for w in (self.dewow_label, self.dewow_spin):
            w.setEnabled(self.dewow_check.isChecked())
        self.running_spin.setEnabled(self.running_check.isChecked())
        weighted = self.gridding_combo.currentData() == "weighted"
        for w in (self.fill_label, self.fill_spin):
            w.setVisible(not weighted)
        for w in (self.radius_label, self.radius_spin):
            w.setVisible(weighted)
        text = self._window_text()
        self.window_note.setText(text)
        self.window_note.setVisible(bool(text))
        problems = self.problems()
        self.problem.setText(" ".join(problems))
        self.problem.setVisible(bool(problems))
        self.ok_button.setEnabled(not problems)
        self.ok_button.setToolTip(" ".join(problems))
