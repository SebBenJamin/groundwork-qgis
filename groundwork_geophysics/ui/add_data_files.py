"""Add Data with several files: one row per file with the profile it goes to (guessed from
its name, ``core.file_profiles``, and changeable), the coarser cells offered for an over-fine
file, a radargram's own time zero, and whether the file is ready. The dialog's other
settings are the first file's and apply to every file.

The channel files of an array radar are rows like any other, listed swath by swath, channel
by channel: the Profile cell of every channel of a swath proposes the same target, and the
"Beside line" cell holds how far that antenna sits beside the line (m, positive to the left
of the line's direction): from the file's header, typed over by the user, or measured from
the file's own coordinates (then it is shown and cannot be typed over)."""
from __future__ import annotations

from pathlib import Path

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QGroupBox,
                                 QHBoxLayout, QHeaderView, QLabel, QLineEdit, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout, QWidget)

from ..core.file_profiles import guess_profile
from ..core.numbers import fmt, parse
from ..readers.radar_info import ArrayPlace, file_of, shown_name
from .focus_order import set_reading_order

FILES_HINT = ("Format, columns and method are read from the first file and used for every "
              "file. Each file goes to the profile in its row.")
#: the hint for radargrams, which have no columns
FILES_HINT_RADAR = ("Format and method are taken from the first file and used for every file. "
                    "Each file goes to the profile in its row.")
CHOOSE_PROFILE = "Choose a profile…"
NEW_PROFILE = "New profile from its coordinates"
NEW_TIP = "A new profile through the file's own map coordinates, named after the file"
NEW_SWATH = "New profile: {swath}"
NEW_SWATH_TIP = ("A new profile along the middle channel of the swath, from its coordinate "
                 "file; the other channels of the swath are placed on it by their own "
                 "coordinates")
READY = "Ready"
#: the Beside the line column says which sign is which: a typed number is positive to the left
COLUMNS = ("File", "Profile", "Beside the line (m, + left)", "Read as cells of", "Time Zero",
           "Status")
BESIDE_TIP = ("How far this antenna sits beside the line, in m: positive to the left of the "
              "direction of travel. Empty: not known, the radargram is taken to lie on the line")
#: the tooltip of the column's header
BESIDE_HEADER_TIP = ("How far each antenna sits beside the line, in m: positive to the left of "
                     "the direction of travel. A distance measured from the file's own "
                     "coordinates is shown as left or right of the line")
BESIDE_PLACEHOLDER = "not known"
MAX_TABLE_HEIGHT = 200
#: px: the Beside the line cell while a number is typed in it
BESIDE_WIDTH = 80


#: statuses said in a few words in the cell (the full sentence is in its tooltip)
_SHORT = (("Complete the ", "Settings above first"),
          ("Assign the columns first", "Columns above first"),
          ("No coordinate file", "No coordinate file"),
          ("Recorded without a distance wheel", "No distance wheel"),
          ("A coordinate file is for one file", "Add it on its own"),
          ("Enter time zero first", "Time zero above first"))


def short_status(text: str) -> str:
    """A status as the narrow cell shows it: a long known sentence in a few words, an error of
    the file's reader as "Cannot be read"; any other as it is."""
    for start, short in _SHORT:
        if text.startswith(start):
            return short
    if len(text) > 40 and ": " in text:         # "<file>: <what the reader says>"
        return "Cannot be read"
    return text


class FilesBox(QGroupBox):
    """The files chosen together, each with its target profile (an id, ``NEW`` or None)."""
    changed = pyqtSignal()
    NEW = "__new__"
    BESIDE, CELLS, TIME_ZERO, STATUS = 2, 3, 4, 5           # columns

    def __init__(self, parent=None):
        super().__init__("Files", parent)
        self.setObjectName("files_box")
        self._paths: list[str] = []
        self._profiles: list[tuple[str, str]] = []
        self._on_map = False
        self._places: dict[str, ArrayPlace] = {}
        self._typed: list[str] = []                 # the text each Beside line cell was given
        self._measured: dict[int, float] = {}       # row -> offset measured (m), shown in words
        self.hint_label = hint = QLabel(FILES_HINT)
        hint.setWordWrap(True)
        self.summary_label = QLabel()
        self.summary_label.setObjectName("files_summary")
        self.summary_label.setWordWrap(True)
        self.note_label = QLabel()
        self.note_label.setObjectName("files_note")
        self.note_label.setWordWrap(True)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("files_table")
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.horizontalHeaderItem(self.BESIDE).setToolTip(BESIDE_HEADER_TIP)
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in (1, self.BESIDE, self.CELLS):         # fitted to their widgets
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(self.TIME_ZERO, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.table.setColumnHidden(self.TIME_ZERO, True)    # radargrams only
        self.table.setColumnHidden(self.BESIDE, True)       # array radars only
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.summary_label)
        layout.addWidget(self.note_label)
        layout.addWidget(self.table, 1)             # the room the dialog has left, if any
        self.summary_label.hide()
        self.note_label.hide()

    # -- filling -----------------------------------------------------------------------------
    def set_files(self, paths: list[str], profiles: list[tuple[str, str]], on_map: bool,
                  places: dict[str, ArrayPlace] | None = None) -> None:
        """One row per file, in the order given, its profile guessed from its name (a map file
        without one: a new profile). ``places``: the files that are channels of an array
        swath; they are guessed from the swath's name, and their Beside line cell starts with
        the offset the file states."""
        self._paths, self._profiles, self._on_map = [str(p) for p in paths], list(profiles), \
            on_map
        self._places = dict(places or {})
        self._typed, self._measured = [], {}
        self.table.setRowCount(len(self._paths))
        labels = self._labels()
        for row, path in enumerate(self._paths):
            item = QTableWidgetItem(shown_name(path) + (f"  ({labels[path]})"
                                                        if path in labels else ""))
            item.setToolTip(str(file_of(path)))
            self.table.setItem(row, 0, item)
            place = self._places.get(path)
            combo = QComboBox()
            self._fill_combo(combo, guess_profile(place.swath if place else Path(path).stem,
                                                  self._profiles), place)
            combo.currentIndexChanged.connect(lambda *_a: self.changed.emit())
            self.table.setCellWidget(row, 1, combo)
            self.table.setCellWidget(row, self.BESIDE, self._beside_cell(place))
            self.table.setCellWidget(row, self.CELLS, self._cells_cell())
            self.table.setItem(row, self.TIME_ZERO, QTableWidgetItem(""))
            self.table.setItem(row, self.STATUS, QTableWidgetItem(""))
        self.table.setColumnHidden(self.BESIDE, not self._places)
        self.set_summary("")
        self.set_note("")
        self._fit()
        set_reading_order(self.window())            # each row's fields where they stand

    def _labels(self) -> dict[str, str]:
        """What the table adds to the name of each file whose swath holds files that differ in
        it (``ArrayPlace.label``: the antennas' separation): every file of that swath."""
        by_group: dict[str, set] = {}
        for place in self._places.values():
            by_group.setdefault(place.group, set()).add(place.label)
        return {path: place.label for path, place in self._places.items()
                if place.label and len(by_group[place.group]) > 1}

    def _beside_cell(self, place: ArrayPlace | None) -> QWidget:
        """The "Beside line" cell: the offset the file states, typed over by the user."""
        edit = QLineEdit()
        edit.setPlaceholderText(BESIDE_PLACEHOLDER)
        edit.setToolTip(BESIDE_TIP)
        edit.setMaximumWidth(BESIDE_WIDTH)
        text = "" if place is None or place.offset is None else fmt(round(place.offset, 2), 2)
        edit.setText(text)
        self._typed.append(text)
        edit.setEnabled(place is not None)
        edit.editingFinished.connect(self._beside_edited)
        return edit

    def _beside_edited(self) -> None:
        for row in range(self.table.rowCount()):
            edit = self._beside(row)
            if not edit.isReadOnly() and edit.text() != self._typed[row]:
                self._typed[row] = edit.text()
                self.changed.emit()

    def _cells_cell(self) -> QWidget:
        """The "Read as cells of" cell: a ticked check box, hidden until a size is offered.
        The table shows its cell widgets again whenever it lays them out, so the box sits in
        a plain holder and only the box itself is hidden."""
        holder = QWidget()
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(4, 0, 4, 0)
        check = QCheckBox()
        check.setChecked(True)
        check.toggled.connect(lambda *_a: self.changed.emit())
        check.hide()
        layout.addWidget(check)
        return holder

    def _check(self, row: int) -> QCheckBox:
        return self.table.cellWidget(row, self.CELLS).findChild(QCheckBox)

    def _beside(self, row: int) -> QLineEdit:
        return self.table.cellWidget(row, self.BESIDE)

    def _fit(self) -> None:
        """Columns wide enough for their combo boxes and check boxes; the table as tall as
        its rows: at least ``MAX_TABLE_HEIGHT`` of them (then it scrolls), and more when the
        dialog has room to spare."""
        header = self.table.horizontalHeader()
        for column in (1, self.BESIDE, self.CELLS):
            widths = [header.sectionSizeHint(column)]
            for row in range(self.table.rowCount()):
                w = self.table.cellWidget(row, column)
                if w is not None and column == self.CELLS:
                    w = self._check(row)
                if w is not None and not w.isHidden():
                    widths.append(w.sizeHint().width() + 8)
            self.table.setColumnWidth(column, max(widths))
        rows = sum(self.table.rowHeight(r) for r in range(self.table.rowCount()))
        full = header.sizeHint().height() + rows + 2 * self.table.frameWidth() + 6
        self.table.setMinimumHeight(min(MAX_TABLE_HEIGHT, full))
        self.table.setMaximumHeight(full)

    def _fill_combo(self, combo: QComboBox, target, place: ArrayPlace | None = None) -> None:
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(CHOOSE_PROFILE, None)
        if self._on_map:
            combo.addItem(NEW_SWATH.format(swath=place.swath) if place else NEW_PROFILE,
                          self.NEW)
            combo.setItemData(1, NEW_SWATH_TIP if place else NEW_TIP,
                              Qt.ItemDataRole.ToolTipRole)
        for pid, name in self._profiles:
            combo.addItem(name or pid, pid)
        if target is None and self._on_map:
            target = self.NEW
        combo.setCurrentIndex(max(0, combo.findData(target)))
        combo.blockSignals(False)

    def profiles(self) -> list[tuple[str, str]]:
        """The (id, name) of the profiles offered in the rows."""
        return list(self._profiles)

    def set_profiles(self, profiles: list[tuple[str, str]]) -> None:
        """The project's profiles changed (one made or deleted while the dialog is open): each
        row offers them; a row's chosen profile stays while it exists, a row without one (or
        whose profile is gone) takes the profile its name points to, as at the start."""
        self._profiles = list(profiles)
        ids = {pid for pid, _n in self._profiles}
        for row, path in enumerate(self._paths):
            combo = self._combo(row)
            target = combo.currentData()
            place = self._places.get(path)
            if target is None or (target != self.NEW and target not in ids):
                target = guess_profile(place.swath if place else Path(path).stem,
                                       self._profiles)
            self._fill_combo(combo, target, place)
        self._fit()
        self.changed.emit()

    def set_on_map(self, on_map: bool) -> None:
        """Map files may go to a new profile; files in distance along the line may not."""
        if on_map == self._on_map:
            return
        self._on_map = on_map
        for row in range(self.table.rowCount()):
            combo = self._combo(row)
            target = combo.currentData()
            self._fill_combo(combo, None if target == self.NEW else target,
                             self._places.get(self._paths[row]))
        self._fit()

    # -- reading -----------------------------------------------------------------------------
    def _combo(self, row: int) -> QComboBox:
        return self.table.cellWidget(row, 1)

    def paths(self) -> list[str]:
        return list(self._paths)

    def targets(self) -> list[tuple[str, str | None]]:
        return [(path, self._combo(row).currentData()) for row, path in enumerate(self._paths)]

    def place(self, row: int) -> ArrayPlace | None:
        """The array channel the file of ``row`` is, None for an ordinary file."""
        return self._places.get(self._paths[row])

    def places(self) -> dict[str, ArrayPlace]:
        return dict(self._places)

    def set_target(self, row: int, target) -> None:
        combo = self._combo(row)
        combo.setCurrentIndex(max(0, combo.findData(target)))

    def set_status(self, row: int, text: str, tip: str = "") -> None:
        """The row's status; ``tip``: more for the tooltip (the status text is always in it).
        A long status shows in a few words (``short_status``), in full in the tooltip, so
        the narrow cell never cuts a sentence."""
        item = self.table.item(row, self.STATUS)
        item.setText(short_status(text))
        item.setData(Qt.ItemDataRole.UserRole, text)
        item.setToolTip(f"{text}\n{tip}" if tip else text)

    def status(self, row: int) -> str:
        """The row's status in full."""
        item = self.table.item(row, self.STATUS)
        full = item.data(Qt.ItemDataRole.UserRole)
        return full if full is not None else item.text()

    def show_time_zero(self, shown: bool) -> None:
        """The "Time zero" column: for radargrams, each file's own (and the hint without
        columns: radargrams have none)."""
        self.table.setColumnHidden(self.TIME_ZERO, not shown)
        self.hint_label.setText(FILES_HINT_RADAR if shown else FILES_HINT)

    def show_cells(self, shown: bool) -> None:
        """The "Read as cells of" column: for text tables only."""
        self.table.setColumnHidden(self.CELLS, not shown)

    def set_time_zero(self, row: int, text: str) -> None:
        item = self.table.item(row, self.TIME_ZERO)
        if item.text() != text:
            item.setText(text)
            item.setToolTip(text)

    def time_zero_text(self, row: int) -> str:
        return self.table.item(row, self.TIME_ZERO).text()

    # -- beside the line ---------------------------------------------------------------------
    def offset(self, row: int) -> float | None:
        """The offset the Beside line cell gives (m, to 1 cm): the one measured from the
        file's coordinates while it is shown, else the number typed; None when it is empty or
        not a number; None for a file that is not an array channel."""
        edit = self._beside(row)
        if self._paths[row] not in self._places:
            return None
        if edit.isReadOnly() and row in self._measured:
            return round(self._measured[row], 2) + 0.0
        if not edit.text().strip():
            return None
        try:
            return round(parse(edit.text()), 2) + 0.0
        except ValueError:
            return None

    def offset_problem(self, row: int) -> str:
        """Why the cell cannot be read ("" when it is empty or a number)."""
        edit = self._beside(row)
        if self._paths[row] in self._places and edit.text().strip() and \
                self.offset(row) is None:
            return "Beside the line is not a number"
        return ""

    def set_measured(self, row: int, value: float | None, tip: str = "") -> None:
        """Show the offset measured from the file's coordinates (cannot be typed over) in
        words, "0.36 m right" (``beside_text``), or ``None``: the cell goes back to what the
        file states or the user typed."""
        from ..section.layer_list import beside_text
        edit = self._beside(row)
        if self._paths[row] not in self._places:
            return
        if value is None:
            self._measured.pop(row, None)
            if edit.isReadOnly():
                edit.setReadOnly(False)
                edit.setFrame(True)
                edit.setMaximumWidth(BESIDE_WIDTH)
                edit.setText(self._typed[row])
                edit.setToolTip(BESIDE_TIP)
            return
        self._measured[row] = float(value)
        text = beside_text(value)
        if edit.isReadOnly() and edit.text() == text and edit.toolTip() == tip:
            return
        edit.setReadOnly(True)
        edit.setFrame(False)                        # plain text: it cannot be typed over
        edit.setText(text)
        edit.setMaximumWidth(max(BESIDE_WIDTH, edit.fontMetrics().horizontalAdvance(text) + 12))
        edit.setToolTip(tip)

    def set_summary(self, text: str) -> None:
        """What will happen in plain words, above the table."""
        self.summary_label.setText(text)
        self.summary_label.setVisible(bool(text))

    def set_note(self, text: str) -> None:
        self.note_label.setText(text)
        self.note_label.setVisible(bool(text))

    # -- cells -------------------------------------------------------------------------------
    def set_cells(self, row: int, text: str) -> None:
        """The coarser cells offered for the file ("" when none): a ticked box with the size."""
        check = self._check(row)
        if (check.text(), not check.isHidden()) == (text, bool(text)):
            return
        check.setText(text)
        check.setToolTip("Average the file's points in blocks of this size; untick to read "
                         "every point" if text else "")
        check.setVisible(bool(text))
        self._fit()

    def cells_text(self, row: int) -> str:
        check = self._check(row)
        return "" if check.isHidden() else check.text()

    def cells_checked(self, row: int) -> bool:
        check = self._check(row)
        return not check.isHidden() and check.isChecked()
