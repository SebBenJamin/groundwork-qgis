"""Undo/redo for interpretation edits: each command stores (feature, piece) before and after,
or, for regrouping, lists of features and pieces (``push_rows``).

``None`` for a piece means "no piece" (created or deleted); a feature in a state is saved when
the state is applied, which restores attributes and brings back a feature deleted with its
last piece.
"""
from __future__ import annotations

import copy

from qgis.PyQt.QtGui import QUndoCommand, QUndoStack


class _Command(QUndoCommand):
    """``apply(state, other)``; when it returns False the step did not happen, and the
    command is made obsolete, so the stack drops it instead of claiming the change. When an
    undo or a later redo fails, the stack no longer matches what is stored (the steps around
    it assume it happened): ``owner`` clears it once the stack is done with the step."""

    def __init__(self, apply, text, before, after, owner):
        super().__init__(text)
        self._apply, self.before, self.after = apply, before, after
        self._owner, self._done = owner, False

    def redo(self):
        first, self._done = not self._done, True
        if self._apply(self.after, self.before) is False:
            self.setObsolete(True)
            if not first:                       # pushed: nothing else assumed it yet
                self._owner.broken = True

    def undo(self):
        if self._apply(self.before, self.after) is False:
            self.setObsolete(True)
            self._owner.broken = True


class InterpUndo:
    def __init__(self, parent, apply, apply_rows=None):
        self.stack = QUndoStack(parent)
        self._apply = apply
        self._apply_rows = apply_rows
        #: an undo or redo failed: the stack is cleared once it has dropped that step
        self.broken = False
        self.stack.indexChanged.connect(self._index_changed)

    def _index_changed(self, _index: int) -> None:
        if self.broken:
            self.broken = False
            self.stack.clear()

    def push(self, text: str, before: tuple, after: tuple) -> None:
        self.stack.push(_Command(self._apply, text, copy.deepcopy(before),
                                 copy.deepcopy(after), self))

    def push_with(self, apply, text: str, before: tuple, after: tuple) -> None:
        """A command applied by ``apply(state, other)`` (e.g. field notes)."""
        self.stack.push(_Command(apply, text, copy.deepcopy(before), copy.deepcopy(after),
                                 self))

    def push_rows(self, text: str, before: tuple, after: tuple) -> None:
        """Several rows at once: ``(features, pieces)`` before and after. Applying a state
        saves its rows and deletes the rows only the other state has."""
        self.stack.push(_Command(self._apply_rows, text, copy.deepcopy(before),
                                 copy.deepcopy(after), self))

    def clear(self) -> None:
        self.stack.clear()
