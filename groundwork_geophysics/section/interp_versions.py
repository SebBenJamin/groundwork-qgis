"""The interpretation version bar: freeze the current version, view frozen ones, start anew
from one. Frozen versions are read-only: while one is shown the drawing tools are disabled."""
from __future__ import annotations

from qgis.PyQt.QtGui import QAction, QActionGroup, QPalette
from qgis.PyQt.QtWidgets import (QComboBox, QHBoxLayout, QInputDialog, QLabel, QMenu,
                                 QMessageBox, QToolButton, QWidget)

DRAW_KEYS = ("line", "polygon", "point", "edit", "undo", "redo", "types")
#: what each control of the interpretation needs: an open profile, an editable version, or
#: just a project (undo and redo follow their stack besides)
NEEDS_PROFILE = ("line", "polygon", "point", "edit", "note", "field_notes")
NEEDS_PROJECT = ("types", "export", "freeze")
#: a greyed-out control says why (as the Groundwork menu does)
NO_PROJECT_TIP = "Open or create a Groundwork project first"
NO_PROFILE_TIP = "Open a profile first"
FROZEN_TIP = ("A frozen version is shown (read-only); choose “Current” under Version "
              "to draw and edit")
#: what a store that cannot be read or written raises
STORE_ERRORS = (OSError, ValueError, RuntimeError)
#: Freeze…'s question: freezing clears the panel's undo history (its steps belong to what
#: was frozen)
FREEZE_ASK = "Name for the frozen version (the steps before it can no longer be undone)"
FREEZE_FAILED ="The version could not be frozen: {error}. Nothing was changed."
RESTORE_FAILED = "The version could not be restored: {error}. Nothing was changed."
FROZEN_NOT_RESTORED = ("The current interpretation was frozen as \u201c{name}\u201d, but the "
                       "version could not be restored: {error}. The current interpretation "
                       "is unchanged.")
KEPT_AT_ELEVATIONS = ("The interpretation on {profiles} is kept at its elevations: a layer or "
                      "file that may give heights is missing just now.")


class VersionBar:
    """The Version combo (always visible) plus actions for the Interpretation menu:
    ``freeze_button``, ``restore_button`` and the ``compare_menu``."""

    def __init__(self, ctl):
        self.ctl = ctl
        self.widget = QWidget()
        row = QHBoxLayout(self.widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Version"))
        self.combo = QComboBox()
        self.combo.setMinimumWidth(160)
        row.addWidget(self.combo)
        self.freeze_button = QAction("Freeze…", self.widget)
        self.freeze_button.setToolTip("Keep the current interpretation as a named, read-only "
                                      "version and carry on working")
        self.restore_button = QAction("Start from This Version", self.widget)
        self.restore_button.setEnabled(False)
        self.compare_menu = QMenu("Compare With", self.widget)
        self.compare_menu.setToolTipsVisible(True)
        self._compare_group = QActionGroup(self.widget)
        self._compare_group.setExclusive(True)
        self._compare_group.triggered.connect(self._compare_selected)
        self.freeze_button.triggered.connect(self.freeze)
        self.restore_button.triggered.connect(self.start_from)
        self.combo.currentIndexChanged.connect(self._selected)
        #: dialogs (tests replace them)
        self.ask_name = lambda title: _ask_name(self.widget, title)
        self.ask_restore = lambda: _ask_restore(self.widget)

    # -- compare (a checkable list in the Interpretation menu) -----------------------------
    def compare_items(self) -> list[str]:
        return [a.text() for a in self._compare_group.actions()]

    def compare_index(self) -> int:
        acts = self._compare_group.actions()
        return next((i for i, a in enumerate(acts) if a.isChecked()), 0)

    def set_compare(self, index: int) -> None:
        self._compare_group.actions()[index].trigger()

    def is_readonly(self) -> bool:
        return bool(self.combo.currentData())

    def _store(self):
        prov = self.ctl.dock.provider
        return None if prov is None else prov.store

    def refresh(self, select: str | None = None) -> None:
        store = self._store()
        self.combo.blockSignals(True)
        try:
            self.combo.clear()
            self.combo.addItem("Current", "")
            if store is not None and store.has_interpretation():
                frozen = [v for v in store.versions() if v.frozen]
                for v in sorted(frozen, key=lambda v: v.created):
                    self.combo.addItem(f"{v.name} ({v.created[:10]})", v.id)
            self.combo.setCurrentIndex(max(0, self.combo.findData(select or "")))
        finally:
            self.combo.blockSignals(False)
        self._refresh_compare(store)
        self._apply_selection()

    def _refresh_compare(self, store) -> None:
        prov = self.ctl.dock.provider
        wanted = prov.interp_compare_version_id if prov is not None else None
        for act in self._compare_group.actions():
            self._compare_group.removeAction(act)
            act.deleteLater()
        self.compare_menu.clear()
        found = False
        for i in range(self.combo.count()):
            text = "(none)" if i == 0 else self.combo.itemText(i)
            vid = self.combo.itemData(i) or ""
            act = QAction(text, self.compare_menu)
            act.setCheckable(True)
            act.setData(vid)
            act.setChecked(vid == (wanted or ""))
            found = found or (bool(wanted) and vid == wanted)
            self._compare_group.addAction(act)
            self.compare_menu.addAction(act)
        if not found:
            self._compare_group.actions()[0].setChecked(True)
            if prov is not None and wanted:
                prov.interp_compare_version_id = None   # deleted or unknown: no comparison

    def _compare_selected(self, action) -> None:
        prov = self.ctl.dock.provider
        if prov is None:
            return
        prov.interp_compare_version_id = action.data() or None
        prov.notify_redraw()

    def _selected(self, _index: int) -> None:
        self.ctl.stop()
        self.ctl.undo.clear()
        self._apply_selection()
        store = self._store()
        if store is not None and store.has_interpretation():
            prov = self.ctl.dock.provider
            self.ctl.changed(prov.interp_version_id or store.current_version().id)

    def _apply_selection(self) -> None:
        prov = self.ctl.dock.provider
        vid = self.combo.currentData() or None
        if prov is not None:
            prov.interp_version_id = vid
        frozen = vid is not None
        for key in DRAW_KEYS:
            if key in self.ctl.buttons:
                self.ctl.buttons[key].setEnabled(not frozen and (
                    key not in ("undo", "redo") or getattr(self.ctl.undo.stack,
                                                           "can" + key.capitalize())()))
        self._sync_needs(frozen)
        self.restore_button.setEnabled(frozen)
        if frozen:                      # read-only: said by the combo itself, no extra label
            c = self.combo.palette().color(QPalette.ColorRole.Highlight)
            self.combo.setStyleSheet("QComboBox { background-color: rgba(%d, %d, %d, 70); }"
                                     % (c.red(), c.green(), c.blue()))
            self.combo.setToolTip("Viewing a frozen version, read-only. Choose \u201cCurrent\u201d "
                                  "to draw and edit.")
        else:
            self.combo.setStyleSheet("")
            self.combo.setToolTip("Interpretation version shown on the section")

    def _sync_needs(self, frozen: bool) -> None:
        """Grey out what cannot be used now (no project, no profile open, a frozen version
        shown), its tooltip saying why; enabled again, its own tooltip comes back."""
        dock = self.ctl.dock
        project = dock is not None and dock.provider is not None
        profile = project and dock.current_profile_id() is not None
        controls = dict(self.ctl.buttons, freeze=self.freeze_button)
        for key in NEEDS_PROFILE + NEEDS_PROJECT:
            control = controls.get(key)
            if control is None:
                continue
            tip = control.property("enabled_tip")
            if tip is None:                         # the first time: its own tooltip
                tip = control.toolTip()
                control.setProperty("enabled_tip", tip)
            why = NO_PROJECT_TIP if not project else \
                NO_PROFILE_TIP if key in NEEDS_PROFILE and not profile else \
                FROZEN_TIP if frozen and key in DRAW_KEYS else None
            control.setEnabled(why is None)
            if why is not None and isinstance(control, QToolButton):   # the name stays
                why = f"{tip}: {why[0].lower()}{why[1:]}"
            control.setToolTip(tip if why is None else why)

    def freeze(self) -> None:
        store = self._store()
        if store is None:
            return
        name = self.ask_name(FREEZE_ASK)
        if not name:
            return
        try:
            store.ensure_interpretation()
            # its pieces with the ground they hang on, in one transaction
            self.ctl.dock.provider.freeze_interpretation(name)
        except STORE_ERRORS as exc:             # nothing was frozen: the steps stay valid
            self.ctl.notify(FREEZE_FAILED.format(error=exc))
            return
        self.ctl.undo.clear()                   # its steps belong to what was frozen
        self.refresh(self.combo.currentData() or "")

    def start_from(self) -> None:
        store = self._store()
        vid = self.combo.currentData()
        if store is None or not vid:
            return
        choice = self.ask_restore()
        if choice is None:
            return
        provider = self.ctl.dock.provider
        frozen_first = None
        if choice == "freeze":
            name = self.ask_name("Name for the current version before replacing it")
            if not name:
                return
            try:
                provider.freeze_interpretation(name)
            except STORE_ERRORS as exc:
                self.ctl.notify(FREEZE_FAILED.format(error=exc))
                return
            self.ctl.undo.clear()
            frozen_first = name
        try:
            # the pieces and the ground they hang on as frozen, in one transaction
            unsure = provider.restore_interpretation(vid)
        except (*STORE_ERRORS, KeyError) as exc:    # nothing was replaced: the steps stay
            self.ctl.notify(FROZEN_NOT_RESTORED.format(name=frozen_first, error=exc)
                            if frozen_first else RESTORE_FAILED.format(error=exc))
            self.refresh(vid)
            return
        self.ctl.undo.clear()                   # an older step could save replaced pieces
        self.refresh("")
        self.ctl.changed(store.current_version().id)
        if unsure:
            self.ctl.notify(KEPT_AT_ELEVATIONS.format(profiles=", ".join(unsure)))


def _ask_name(parent, title: str) -> str | None:
    text, ok = QInputDialog.getText(parent, "Interpretation version", title)
    return text.strip() if ok and text.strip() else None


def _ask_restore(parent) -> str | None:
    box = QMessageBox(parent)
    box.setWindowTitle("Start from This Version")
    box.setText("The current interpretation will be replaced by a copy of this version.")
    keep = box.addButton("Freeze current first", QMessageBox.ButtonRole.AcceptRole)
    replace = box.addButton("Replace", QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    clicked = box.clickedButton()
    return "freeze" if clicked is keep else "replace" if clicked is replace else None
