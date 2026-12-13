"""Attribute form for an interpretation feature: open classification, never a fixed list."""
from __future__ import annotations

import copy

from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                                 QLineEdit)

from .focus_order import set_reading_order
from ..core.interpretation import CONFIDENCE, InterpFeature
from .notes import WARNING, NoteLabel


class InterpForm(QDialog):
    def __init__(self, parent, feature: InterpFeature, suggestions: list[str],
                 names_in_use: set[str], drawn_on: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Interpretation")
        #: which channel of a swath the piece will belong to ("" for none)
        self.drawn_on = QLabel(drawn_on)
        self.drawn_on.setObjectName("drawn_on")
        self.drawn_on.setWordWrap(True)
        self._feature = feature
        self._names = {x.strip().lower() for x in names_in_use if x}
        self.type_combo = QComboBox()
        self.type_combo.setEditable(True)
        self.type_combo.addItems(suggestions)
        self.type_combo.setEditText(feature.type)
        self.type_combo.setToolTip("Any text; the list only suggests types already used")
        self.name_edit = QLineEdit(feature.name)
        self.name_edit.setPlaceholderText("e.g. Clay A")
        self.name_edit.setToolTip("Any text; drawn as the label on the section")
        self.name_warning = NoteLabel("This name is already used by another feature.", WARNING)
        self.name_edit.textChanged.connect(self._check_name)
        self.confidence = QComboBox()
        self.confidence.addItems(("",) + CONFIDENCE)
        self.confidence.setCurrentText(feature.confidence)
        self.note = QLineEdit(feature.note)
        form = QFormLayout(self)
        if drawn_on:
            form.addRow(self.drawn_on)
        form.addRow("Type", self.type_combo)
        form.addRow("Name", self.name_edit)
        form.addRow("", self.name_warning)
        form.addRow("Confidence", self.confidence)
        form.addRow("Note", self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self._check_name(feature.name)
        set_reading_order(self)

    def _check_name(self, text: str) -> None:
        own = self._feature.name.strip().lower()
        t = text.strip().lower()
        self.name_warning.setVisible(bool(t) and t != own and t in self._names)

    def feature(self) -> InterpFeature:
        f = copy.deepcopy(self._feature)
        f.type = self.type_combo.currentText().strip()
        f.name = self.name_edit.text().strip()
        f.confidence = self.confidence.currentText()
        f.note = self.note.text().strip()
        return f


def ask_feature(parent, feature, suggestions, names_in_use,
                drawn_on: str = "") -> InterpFeature | None:
    """The form for a new or edited feature; ``drawn_on``: "Drawn on channel 6 of LA0001"
    for a piece on a channel of a swath."""
    form = InterpForm(parent, feature, suggestions, names_in_use, drawn_on)
    return form.feature() if form.exec() == QDialog.DialogCode.Accepted else None
