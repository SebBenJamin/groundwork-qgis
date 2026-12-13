"""'Apply to Other Profiles': the list of the profiles one setting can go to, what it is and
what OK will change, in a sentence with counts (``section.apply_others.Plan``).

Only profiles the setting applies to are listed, so Select All is always safe; OK waits
until one is ticked and says so."""
from __future__ import annotations

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QDialog, QDialogButtonBox, QGroupBox, QLabel,
                                 QProgressDialog, QSizePolicy, QVBoxLayout)

from ..section.apply_others import MEASURING, ONLY_THIS, TITLE, UNDO_HINT, Plan
from .focus_order import set_reading_order
from .profile_checklist import NO_PROFILE, ProfileChecklist

WIDTH = 520
LIST_TIP = "The ticked profiles get the setting; the others stay as they are"


def _text(name: str, text: str = "") -> QLabel:
    """A label whose text wraps and never widens the dialog."""
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    return label


class ApplyDialog(QDialog):
    def __init__(self, plan: Plan, parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setObjectName("apply_dialog")
        self.plan = plan
        self.header = _text("apply_header", plan.header)
        group = QGroupBox("Profiles")
        box = QVBoxLayout(group)
        self.checklist = ProfileChecklist(
            [(t.profile_id, t.text or t.name, t.ticked) for t in plan.targets],
            plan.count_text, "apply", LIST_TIP)
        box.addWidget(self.checklist)
        self.will = _text("apply_will")
        self.notes = _text("apply_notes", " ".join([*plan.notes, ONLY_THIS, UNDO_HINT]))
        self.problem = _text("apply_problem")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        outer = QVBoxLayout(self)
        outer.addWidget(self.header)
        outer.addWidget(group)
        outer.addWidget(self.will)
        outer.addWidget(self.notes)
        outer.addWidget(self.problem)
        outer.addStretch(1)
        outer.addWidget(buttons)
        self.checklist.changed.connect(self._sync)
        # the texts get the room they need at the dialog's width once, for their longest
        # form (everything ticked): a tick never moves the list or the buttons
        margins = outer.contentsMargins()
        inner = WIDTH - margins.left() - margins.right()
        every = [t.profile_id for t in plan.targets]
        self.will.setText(plan.will_text(every))
        for label in (self.header, self.will, self.notes):
            label.setMinimumHeight(label.heightForWidth(inner))
        self.problem.setText(NO_PROFILE)
        self.problem.setMinimumHeight(self.problem.heightForWidth(inner))
        screen = self.screen().availableGeometry()
        self.resize(min(WIDTH, screen.width() - 80),
                    min(self.sizeHint().height(), 580, screen.height() - 80))
        self._sync()
        set_reading_order(self)

    def profile_ids(self) -> list:
        """The ticked profiles' ids."""
        return self.checklist.ticked()

    def accept(self):
        if self.profile_ids():
            super().accept()

    def _sync(self) -> None:
        ticked = self.profile_ids()
        self.will.setText(self.plan.will_text(ticked) if ticked else "")
        problem = "" if ticked else NO_PROFILE
        self.problem.setText(problem)
        self.ok_button.setEnabled(not problem)
        self.ok_button.setToolTip(problem)


def ask_apply(parent, plan: Plan) -> list | None:
    """The profile ids ticked in the dialog, None when it was cancelled."""
    dialog = ApplyDialog(plan, parent)
    try:
        return dialog.profile_ids() if dialog.exec() else None
    finally:
        dialog.deleteLater()


class _Measuring:
    """A progress window over ``count`` files that can be cancelled; it shows only when the
    work takes longer than a moment."""

    def __init__(self, parent, count: int):
        self.count = count
        self.dialog = QProgressDialog("", "Cancel", 0, max(1, count), parent)
        self.dialog.setWindowTitle(TITLE)
        self.dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.dialog.setMinimumDuration(800)

    def step(self, i: int) -> bool:
        """Before file ``i`` (from 0): False when the user cancelled."""
        self.dialog.setLabelText(MEASURING.format(i=i + 1, n=self.count))
        self.dialog.setValue(i)
        return not self.dialog.wasCanceled()

    def close(self) -> None:
        self.dialog.reset()
        self.dialog.deleteLater()


def measuring_progress(parent, count: int) -> _Measuring:
    return _Measuring(parent, count)
