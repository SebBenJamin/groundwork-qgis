"""A list of profiles to tick, with Select All, Deselect All and a count of what is ticked:
the list of Time Slices… and of Apply to Other Profiles….

The list is as tall as its rows, between two and eight of them (more scroll), so a dialog
with it fits a laptop screen whatever the survey's size."""
from __future__ import annotations

from typing import Callable

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                                 QPushButton, QVBoxLayout, QWidget)

from ..core.numbers import fmt_count

SELECT_ALL_TIP = "Tick every profile"
DESELECT_ALL_TIP = "Untick every profile, to tick only the few that are wanted"
NO_PROFILE = "Tick at least one profile."
#: the most rows shown without scrolling
MAX_ROWS = 8


def counted(n: int, one: str, many: str) -> str:
    """"1 profile", "133 profiles", "2 057 radargrams": a count with its word."""
    return f"{fmt_count(n)} {one if n == 1 else many}"


class ProfileChecklist(QWidget):
    """``rows``: (id, text, ticked) of each profile, in the order shown. ``count_text``:
    the ticked ids -> the text beside the buttons ("133 profiles, 931 radargrams").
    ``changed`` follows every tick (once for Select All and Deselect All)."""
    changed = pyqtSignal()

    def __init__(self, rows: list[tuple[str, str, bool]],
                 count_text: Callable[[list], str], name: str = "profiles", tip: str = "",
                 parent=None):
        super().__init__(parent)
        self._count_text = count_text
        self.list = QListWidget()
        self.list.setObjectName(f"{name}_list")
        if tip:
            self.list.setToolTip(tip)
        for row_id, text, ticked in rows:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, row_id)
            item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            item.setCheckState(Qt.CheckState.Checked if ticked else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        row = max(16, self.list.sizeHintForRow(0))
        frame = 2 * self.list.frameWidth() + 4
        self.list.setMinimumHeight(2 * row + frame)
        self.list.setMaximumHeight(max(2, min(MAX_ROWS, len(rows))) * row + frame)
        self.list.itemChanged.connect(self._ticked)
        self.count_label = QLabel()
        self.count_label.setObjectName(f"{name}_count")
        self.select_all = QPushButton("Select All")
        self.select_all.setObjectName(f"{name}_select_all")
        self.select_all.setToolTip(SELECT_ALL_TIP)
        self.select_all.clicked.connect(lambda: self.tick_all(True))
        self.deselect_all = QPushButton("Deselect All")
        self.deselect_all.setObjectName(f"{name}_deselect_all")
        self.deselect_all.setToolTip(DESELECT_ALL_TIP)
        self.deselect_all.clicked.connect(lambda: self.tick_all(False))
        ticks = QHBoxLayout()
        ticks.addWidget(self.select_all)
        ticks.addWidget(self.deselect_all)
        ticks.addStretch(1)
        ticks.addWidget(self.count_label)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.list, 1)
        box.addLayout(ticks)
        self._show_count()

    def ticked(self) -> list:
        """The ids of the ticked rows, in the order shown."""
        items = (self.list.item(i) for i in range(self.list.count()))
        return [item.data(Qt.ItemDataRole.UserRole) for item in items
                if item.checkState() == Qt.CheckState.Checked]

    def tick_all(self, on: bool) -> None:
        """Tick or untick every row at once (``changed`` is told once, not for each row)."""
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        self.list.blockSignals(True)
        try:
            for i in range(self.list.count()):
                self.list.item(i).setCheckState(state)
        finally:
            self.list.blockSignals(False)
        self.list.viewport().update()
        self._ticked()

    def _show_count(self) -> None:
        self.count_label.setText(self._count_text(self.ticked()))

    def _ticked(self, *_args) -> None:
        self._show_count()
        self.changed.emit()
