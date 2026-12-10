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
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QGroupBox,
                                 QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                                 QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..core.numbers import fmt_count, fmt_trim
from ..section.time_slices import (DEWOW_PERIODS, RadarProfile, SliceOptions, radar_profiles,
                                   shared_velocity, shortest_record, suggested_dewow)
from .help import add_help_button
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
NO_PROFILE = "Tick at least one profile."
SELECT_ALL_TIP = "Tick every profile"
DESELECT_ALL_TIP = "Untick every profile, to tick only the few that are wanted"
NO_THICKNESS = "To must be later than From."
DEWOW_TIP = ("The slow drift of each trace is taken off as a running mean over this time. "
             f"{AUTOMATIC}: {fmt_trim(DEWOW_PERIODS, 1)} periods of each radargram's antenna "
             "frequency, measured from its traces when the file does not state it")
BACKGROUND_TIP = ("What all traces of a line share is taken off: the antenna's ringing, but "
                  "also a flat layer that runs along the whole line. Such a layer vanishes "
                  "from the slice; read it in the profile")
LEVEL_TIP = ("Antennas and passes differ in strength as a whole. Each radargram, then each "
             "profile, is scaled to the same median, so they do not show as stripes")
FILL_TIP = ("Empty cells this close to a cell with traces take the mean of their neighbours; "
            "0 leaves every cell without a trace empty")
CELL_TIP = "The size of the slice's cells; all traces that fall into a cell are averaged"
COUNT_TIP = ("More than one: slices of the same thickness one after the other, starting at "
             "From, each a layer of its own")
NOT_CHANGED = "The radargrams are not changed."


@dataclass
class SliceSettings:
    """The dialog's last choice. Times in ns; ``t_from`` / ``t_to`` None: offered from the
    recorded time; ``dewow_ns`` None: the window offered for the radargrams (0: fitted to
    each); ``unticked``: the ids of the profiles left out."""
    t_from: float | None = None
    t_to: float | None = None
    count: int = 1
    cell: float = DEFAULT_CELL
    fill: int = DEFAULT_FILL
    dewow: bool = True
    dewow_ns: float | None = None
    background: bool = True
    level: bool = True
    unticked: list = field(default_factory=list)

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
        for key in ("dewow", "background", "level"):
            if isinstance(raw.get(key), bool):
                setattr(out, key, raw[key])
        if isinstance(raw.get("unticked"), list):
            out.unticked = [str(v) for v in raw["unticked"]]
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
        self._velocity = shared_velocity(self.profiles)
        suggested = suggested_dewow(provider, self.profiles)
        self._suggested_ns = 0.0 if suggested is None else round(suggested / NS, 1)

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

    # -- building ----------------------------------------------------------------------------
    def _profiles_group(self, saved: SliceSettings) -> QGroupBox:
        group = QGroupBox("Profiles")
        box = QVBoxLayout(group)
        self.profile_list = QListWidget()
        self.profile_list.setObjectName("slice_profiles")
        self.profile_list.setToolTip("The radargrams of the ticked profiles go into the slice")
        for p in self.profiles:
            n = len(p.datasets)
            item = QListWidgetItem(f"{p.name} ({fmt_count(n)} "
                                   f"{'radargram' if n == 1 else 'radargrams'})")
            item.setData(Qt.ItemDataRole.UserRole, p.id)
            item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            item.setCheckState(Qt.CheckState.Unchecked if p.id in saved.unticked
                               else Qt.CheckState.Checked)
            self.profile_list.addItem(item)
        # as tall as its profiles, between two and six rows (more scroll): the dialog fits a
        # laptop screen whatever the survey's size
        row = max(16, self.profile_list.sizeHintForRow(0))
        frame = 2 * self.profile_list.frameWidth() + 4
        self.profile_list.setMinimumHeight(2 * row + frame)
        self.profile_list.setMaximumHeight(max(2, min(8, len(self.profiles))) * row + frame)
        self.profile_list.itemChanged.connect(self._sync)
        self.count_label = QLabel()
        self.count_label.setObjectName("slice_count")
        self.select_all = QPushButton("Select All")
        self.select_all.setObjectName("slice_select_all")
        self.select_all.setToolTip(SELECT_ALL_TIP)
        self.select_all.clicked.connect(lambda: self._tick_all(True))
        self.deselect_all = QPushButton("Deselect All")
        self.deselect_all.setObjectName("slice_deselect_all")
        self.deselect_all.setToolTip(DESELECT_ALL_TIP)
        self.deselect_all.clicked.connect(lambda: self._tick_all(False))
        ticks = QHBoxLayout()
        ticks.addWidget(self.select_all)
        ticks.addWidget(self.deselect_all)
        ticks.addStretch(1)
        ticks.addWidget(self.count_label)
        box.addWidget(self.profile_list, 1)
        box.addLayout(ticks)
        return group

    def _tick_all(self, on: bool) -> None:
        """Tick or untick every profile at once (the texts are brought up to date once, not
        for each profile)."""
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        self.profile_list.blockSignals(True)
        try:
            for i in range(self.profile_list.count()):
                self.profile_list.item(i).setCheckState(state)
        finally:
            self.profile_list.blockSignals(False)
        self.profile_list.viewport().update()
        self._sync()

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
        grid.addWidget(QLabel("Cell size"), 0, 0)
        grid.addWidget(self.cell_spin, 0, 1)
        grid.addWidget(QLabel("Fill gaps up to"), 0, 2)
        grid.addWidget(self.fill_spin, 0, 3)
        grid.setColumnStretch(4, 1)
        return group

    def _picture_group(self, saved: SliceSettings) -> QgsCollapsibleGroupBox:
        group = QgsCollapsibleGroupBox("Picture")
        group.setObjectName("slice_picture")
        grid = QGridLayout(group)
        self.dewow_check = QCheckBox("Remove drift (dewow) over")
        self.dewow_check.setObjectName("slice_dewow")
        self.dewow_check.setChecked(saved.dewow)
        self.dewow_check.setToolTip(DEWOW_TIP)
        self.dewow_spin = _spin("slice_dewow_window", 0.0, 10000.0, 1, " ns", DEWOW_TIP)
        self.dewow_spin.setSpecialValueText(AUTOMATIC)
        self.dewow_spin.setClearValue(self._suggested_ns)
        self.dewow_spin.setValue(self._suggested_ns if saved.dewow_ns is None
                                 else saved.dewow_ns)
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
        grid.addWidget(self.dewow_check, 0, 0)
        grid.addWidget(self.dewow_spin, 0, 1)
        grid.addWidget(self.background_check, 1, 0, 1, 3)
        grid.addWidget(self.level_check, 2, 0, 1, 3)
        grid.addWidget(self.not_changed, 3, 0, 1, 3)
        grid.setColumnStretch(2, 1)
        self.dewow_check.toggled.connect(self._sync)
        return group

    # -- out -----------------------------------------------------------------------------------
    def profile_ids(self) -> list[str]:
        """The ticked profiles' ids."""
        items = (self.profile_list.item(i) for i in range(self.profile_list.count()))
        return [item.data(Qt.ItemDataRole.UserRole) for item in items
                if item.checkState() == Qt.CheckState.Checked]

    def windows(self) -> list[tuple[float, float]]:
        """The (from, to) of every slice asked for, in ns after time zero."""
        first, last = self.from_spin.value(), self.to_spin.value()
        thick = round(last - first, 1)
        return [(round(first + i * thick, 1), round(first + (i + 1) * thick, 1))
                for i in range(self.count_spin.value())]

    def options(self) -> SliceOptions:
        window = self.dewow_spin.value()
        return SliceOptions(cell=round(self.cell_spin.value(), 2), fill=self.fill_spin.value(),
                            dewow=self.dewow_check.isChecked(),
                            dewow_window=window * NS if window > 0 else None,
                            background=self.background_check.isChecked(),
                            level=self.level_check.isChecked())

    def settings(self) -> SliceSettings:
        ticked = set(self.profile_ids())
        dewow = round(self.dewow_spin.value(), 1)
        return SliceSettings(
            t_from=self.from_spin.value(), t_to=self.to_spin.value(),
            count=self.count_spin.value(), cell=round(self.cell_spin.value(), 2),
            fill=self.fill_spin.value(), dewow=self.dewow_check.isChecked(),
            # the window offered is not a choice: another survey is offered its own
            dewow_ns=None if dewow == self._suggested_ns else dewow,
            background=self.background_check.isChecked(), level=self.level_check.isChecked(),
            unticked=[p.id for p in self.profiles if p.id not in ticked])

    def problems(self) -> list[str]:
        out = [] if self.profile_ids() else [NO_PROFILE]
        if not self.to_spin.value() > self.from_spin.value():
            out.append(NO_THICKNESS)
        return out

    def accept(self):
        if self.problems():
            return
        write_settings(self.project, self.settings())
        super().accept()

    # -- state ---------------------------------------------------------------------------------
    def _count_text(self) -> str:
        ticked = set(self.profile_ids())
        profiles = [p for p in self.profiles if p.id in ticked]
        n, m = len(profiles), sum(len(p.datasets) for p in profiles)
        return (f"{fmt_count(n)} {'profile' if n == 1 else 'profiles'}, "
                f"{fmt_count(m)} {'radargram' if m == 1 else 'radargrams'}")

    def _depth_text(self, first: float, last: float) -> str:
        """The window as depth when the radargrams share a velocity, else ""."""
        if self._velocity is None:
            return ""
        v = self._velocity * NS                 # m/ns
        return (f"about {fmt_trim(first * v / 2, 1)}–{fmt_trim(last * v / 2, 1)} m at "
                f"{fmt_trim(v, 3)} m/ns")

    def _window_text(self) -> str:
        if self.problems() and NO_THICKNESS in self.problems():
            return ""
        windows = self.windows()
        parts = []
        if len(windows) > 1:
            thick = fmt_trim(windows[0][1] - windows[0][0], 1)
            parts.append(f"{len(windows)} slices of {thick} ns, from "
                         f"{window_text(*windows[0])} to {window_text(*windows[-1])}")
        depth = self._depth_text(windows[0][0], windows[-1][1])
        if depth:
            parts.append(depth)
        text = "; ".join(parts)
        return text[:1].upper() + text[1:]

    def _sync(self, *_args) -> None:
        self.count_label.setText(self._count_text())
        self.dewow_spin.setEnabled(self.dewow_check.isChecked())
        text = self._window_text()
        self.window_note.setText(text)
        self.window_note.setVisible(bool(text))
        problems = self.problems()
        self.problem.setText(" ".join(problems))
        self.problem.setVisible(bool(problems))
        self.ok_button.setEnabled(not problems)
        self.ok_button.setToolTip(" ".join(problems))
