"""Cache…: what the files Groundwork keeps beside the project take, by kind, and deleting
them, with a limit for this computer (``section.cache_files`` does the work). The window
opens at once; the files are counted in a thread of their own and the table fills while
they are."""
from __future__ import annotations

import threading
from pathlib import Path

from qgis.gui import QgsDoubleSpinBox
from qgis.PyQt.QtCore import Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout,
                                 QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                                 QProgressBar, QPushButton, QSizePolicy, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout)

from ..core.numbers import fmt_count
from ..section import cache_files as cf
from .focus_order import no_auto_default, set_reading_order
from .help import add_help_button
from .notes import INFO, WARNING, NoteLabel, mute
from .package_dialog import files_text, fmt_size

MENU_TEXT = "Cache…"
MENU_TIP = ("See and delete the files Groundwork keeps beside the project so that "
            "radargrams, pictures and the 3D view open fast")
TITLE = "Cache"
INTRO = ("Groundwork keeps these files beside the project so that radargrams, pictures and "
         "the 3D view open fast. Deleting them is safe: what is needed is made again, which "
         "takes time once.")
FOLDER_LABEL = "Folder"
OPEN_FOLDER = "Open Folder"
OPEN_TIP = "Show the folder in the file manager"
SIZE_LABEL = "Size"
COUNTING = "Counting… {size} in {files} so far"
TOTAL = "{size} in {files}"
EMPTY = "The cache is empty."
HEADERS = ("Kind", "Files", "Size", "What deleting costs")
LIMIT_GROUP = "Limit"
LIMIT_LABEL = "Keep the cache under"
LIMIT_TIP = ("When the cache grows over this size, the files used longest ago are deleted, "
             "left-overs first. Off: nothing is ever deleted by itself.")
LIMIT_NOTE = ("For every project on this computer. Leftovers go first, then the files used "
              "longest ago; the profile open in the section is spared.")
OVER = "The cache is over the limit: files are deleted after this window is closed."
DELETE_LEFTOVERS = "Delete Leftovers"
DELETE_SELECTED = "Delete Selected…"
DELETE_ALL = "Delete All…"
LEFTOVERS_TIP = "Delete the files nothing uses any more"
SELECTED_TIP = "Delete the kinds ticked in the table"
ALL_TIP = "Delete every file of the cache; the files of the project's layers are kept"
NO_LEFTOVERS = "There are no left-overs."
NOTHING_TICKED = "Tick the kinds to delete in the table."
NOTHING = "There is nothing to delete."
ASK = "Delete {size} of {what}?"
ASK_COST = "{costs}"
DELETING = "Deleting…"
DELETED = "Deleted {files}, {size}."
DELETED_SOME = "Deleted {files}, {size}. {failed} could not be deleted: another program holds them."
KEEP = "Keep"
DELETE = "Delete"
#: px: the dialog's width
WIDTH = 820

#: how often the table follows the counting (ms)
_POLL = 120


def _right(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    item.setFlags(Qt.ItemFlag.ItemIsEnabled)
    return item


class CacheDialog(QDialog):
    """``store``: the Groundwork project; ``project``: the QGIS project (its layers' files are
    kept); ``provider``: the section's data (its open profile is spared by the limit);
    ``busy()``: a sentence why nothing may be deleted now ("" when it may)."""

    def __init__(self, store, project=None, provider=None, busy=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.store, self.project, self.provider = store, project, provider
        self.busy = busy or (lambda: "")
        self.folders = cf.folders_of(store)
        self._survey = cf.Survey()
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._seen = 0                          # entries counted into ``_counts`` so far
        self._counts = {k.key: [0, 0] for k in cf.KINDS}
        self._deleting: dict | None = None      # the running deletion's result holder

        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        self.folder_label = QLabel(str(self.folders.cache))
        self.folder_label.setToolTip(str(self.folders.cache))
        self.folder_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                        QSizePolicy.Policy.Preferred)
        self.folder_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.open_button = QPushButton(OPEN_FOLDER)
        self.open_button.setToolTip(OPEN_TIP)
        self.open_button.clicked.connect(self.open_folder)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder_label, 1)
        folder_row.addWidget(self.open_button)
        self.total = QLabel()
        self.busy_bar = QProgressBar()
        self.busy_bar.setRange(0, 0)            # moving while the files are counted
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setMaximumWidth(120)
        self.busy_bar.setMaximumHeight(self.total.sizeHint().height())
        total_row = QHBoxLayout()
        total_row.addWidget(self.total, 1)
        total_row.addWidget(self.busy_bar)
        form = QFormLayout()
        form.addRow(FOLDER_LABEL, folder_row)
        form.addRow(SIZE_LABEL, total_row)

        self.table = QTableWidget(len(cf.KINDS), len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for row, kind in enumerate(cf.KINDS):
            name = QTableWidgetItem(kind.title)
            name.setData(Qt.ItemDataRole.UserRole, kind.key)
            if kind.deletable:
                name.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                name.setCheckState(Qt.CheckState.Unchecked)
            else:
                name.setFlags(Qt.ItemFlag.NoItemFlags)      # shown, never deleted here
            what = QTableWidgetItem(kind.what)
            what.setToolTip(kind.what)
            what.setFlags(Qt.ItemFlag.ItemIsEnabled if kind.deletable
                          else Qt.ItemFlag.NoItemFlags)
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 3, what)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col in (1, 2):
            self.table.horizontalHeaderItem(col).setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.itemChanged.connect(lambda _i: self._enable())

        self.delete_leftovers = QPushButton(DELETE_LEFTOVERS)
        self.delete_leftovers.setToolTip(LEFTOVERS_TIP)
        self.delete_leftovers.clicked.connect(lambda: self.delete_kinds((cf.LEFTOVERS,)))
        self.delete_selected = QPushButton(DELETE_SELECTED)
        self.delete_selected.setToolTip(SELECTED_TIP)
        self.delete_selected.clicked.connect(lambda: self.delete_kinds(self.ticked()))
        self.delete_all = QPushButton(DELETE_ALL)
        self.delete_all.setToolTip(ALL_TIP)
        self.delete_all.clicked.connect(lambda: self.delete_kinds(cf.DELETABLE))
        delete_row = QHBoxLayout()
        for button in (self.delete_leftovers, self.delete_selected, self.delete_all):
            delete_row.addWidget(button)
        delete_row.addStretch(1)

        self.limit = QgsDoubleSpinBox()
        self.limit.setRange(0.0, 10000.0)
        self.limit.setDecimals(1)
        self.limit.setSingleStep(1.0)
        self.limit.setSuffix(" GB")
        self.limit.setSpecialValueText("Off")
        self.limit.setClearValueMode(QgsDoubleSpinBox.ClearValueMode.MinimumValue)
        self.limit.setShowClearButton(True)
        self.limit.setToolTip(LIMIT_TIP)
        self.limit.setValue(cf.limit_gb() or 0.0)
        self.limit.valueChanged.connect(self._limit_changed)
        limit_note = QLabel(LIMIT_NOTE)
        limit_note.setWordWrap(True)
        mute(limit_note)
        self.over = NoteLabel("", INFO)
        self.over.setWordWrap(True)
        self.over.setVisible(False)
        limit_form = QFormLayout()
        limit_row = QHBoxLayout()
        limit_row.addWidget(self.limit)
        limit_row.addStretch(1)
        limit_form.addRow(LIMIT_LABEL, limit_row)
        limit_box = QGroupBox(LIMIT_GROUP)
        limit_layout = QVBoxLayout(limit_box)
        limit_layout.addLayout(limit_form)
        limit_layout.addWidget(limit_note)
        limit_layout.addWidget(self.over)

        self.message = NoteLabel("", INFO)
        self.message.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        add_help_button(self.buttons, "cache")
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(self.table)
        layout.addLayout(delete_row)
        layout.addWidget(self.message)
        layout.addWidget(limit_box)
        layout.addStretch(1)                    # room to spare goes below, not between
        layout.addWidget(self.buttons)

        self._timer = QTimer(self)
        self._timer.setInterval(_POLL)
        self._timer.timeout.connect(self._follow)
        self._show_counts()
        self._fit()
        no_auto_default(self)
        set_reading_order(self)
        self.recount()

    # -- size ----------------------------------------------------------------------------
    def _fit(self) -> None:
        self.table.resizeRowsToContents()
        height = self.table.horizontalHeader().height() + 2 * self.table.frameWidth() + sum(
            self.table.rowHeight(r) for r in range(self.table.rowCount()))
        self.table.setMinimumHeight(min(height, 320))
        self.table.setMaximumHeight(height)     # no empty rows below the kinds
        screen = self.screen().availableGeometry()
        self.resize(min(WIDTH, screen.width() - 40),
                    min(self.sizeHint().height(), 580, screen.height() - 80))

    # -- counting ------------------------------------------------------------------------
    def recount(self) -> None:
        """Count the files again (in a thread of its own; the table fills as they are)."""
        if self._worker is not None and self._worker.is_alive():
            return
        try:
            facts = cf.gather_facts(self.store, self.project, self.provider)
        except Exception as exc:                # noqa: BLE001 - said, never raised
            facts = cf.Facts(self.folders)
            self._say(f"The project could not be read: {exc}", WARNING)
        self._facts = facts
        self._survey = cf.Survey()
        self._seen = 0
        self._counts = {k.key: [0, 0] for k in cf.KINDS}
        survey = self._survey
        stop = self._stop

        def work() -> None:
            try:
                cf.survey(facts, into=survey, cancelled=stop.is_set)
            except Exception as exc:            # noqa: BLE001 - said in the window
                survey.notes.append(f"The files could not all be counted: {exc}")
            survey.done = True

        self._worker = threading.Thread(target=work, name="Groundwork cache count", daemon=True)
        self.busy_bar.setVisible(True)
        self._enable()
        self._worker.start()
        self._timer.start()

    def counting(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def _follow(self) -> None:
        entries = self._survey.entries
        n = len(entries)
        for e in entries[self._seen:n]:
            self._counts[e.kind][0] += 1
            self._counts[e.kind][1] += e.size
        self._seen = n
        if self._deleting is not None and self._deleting.get("done"):
            self._deleted()
            return
        if self._survey.done and not self.counting():
            self._timer.stop()
            self.busy_bar.setVisible(False)
            if self._survey.notes:
                self._say(" ".join(dict.fromkeys(self._survey.notes)), WARNING)
            self._enable()
        self._show_counts()

    def _show_counts(self) -> None:
        self.table.blockSignals(True)
        try:
            for row, kind in enumerate(cf.KINDS):
                files, size = self._counts[kind.key]
                self.table.setItem(row, 1, _right(fmt_count(files) if files else "–"))
                self.table.setItem(row, 2, _right(fmt_size(size) if files else "–"))
                if not kind.deletable:
                    for col in (1, 2):
                        self.table.item(row, col).setFlags(Qt.ItemFlag.NoItemFlags)
        finally:
            self.table.blockSignals(False)
        files = sum(self._counts[k][0] for k in cf.DELETABLE)
        size = sum(self._counts[k][1] for k in cf.DELETABLE)
        done = self._survey.done and not self.counting()
        if done and not files:
            self.total.setText(EMPTY)
        else:
            self.total.setText((TOTAL if done else COUNTING).format(
                size=fmt_size(size) if files else "0 MB", files=files_text(files)))
        limit = cf.limit_bytes()
        self.over.setText(OVER)
        self.over.setVisible(done and limit is not None and size > limit)

    def _enable(self) -> None:
        idle = not self.counting() and self._deleting is None
        have = {k: self._counts[k][0] > 0 for k in cf.DELETABLE}
        self.delete_leftovers.setEnabled(idle and have[cf.LEFTOVERS])
        self.delete_selected.setEnabled(idle and bool(self.ticked()))
        self.delete_all.setEnabled(idle and any(have.values()))
        why = "Wait until the files are counted" if not idle else ""
        for button, tip, none in ((self.delete_leftovers, LEFTOVERS_TIP, NO_LEFTOVERS),
                                  (self.delete_selected, SELECTED_TIP, NOTHING_TICKED),
                                  (self.delete_all, ALL_TIP, NOTHING)):
            button.setToolTip(tip if button.isEnabled() else (why or none))

    def ticked(self) -> tuple:
        out = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable and \
                    item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return tuple(out)

    def set_ticked(self, kinds) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(Qt.CheckState.Checked
                                   if item.data(Qt.ItemDataRole.UserRole) in kinds
                                   else Qt.CheckState.Unchecked)

    # -- deleting ------------------------------------------------------------------------
    def question(self, kinds) -> QMessageBox:
        """The question before files in use are deleted: Delete / Keep (the default, Esc)."""
        chosen = [e for e in self._survey.entries if e.kind in kinds]
        size = sum(e.size for e in chosen)
        used = [cf.KIND_OF[k] for k in cf.DELETABLE if k in kinds and k != cf.LEFTOVERS
                and self._counts[k][0]]
        what = _join([k.title[:1].lower() + k.title[1:] for k in used]) if len(kinds) < len(
            cf.DELETABLE) else "the cache"
        costs = "\n".join(f"• {k.title}: {k.what}" for k in used)
        box = QMessageBox(QMessageBox.Icon.Question, TITLE,
                          ASK.format(size=fmt_size(size), what=what), parent=self)
        box.setInformativeText(ASK_COST.format(costs=costs))
        delete = box.addButton(DELETE, QMessageBox.ButtonRole.DestructiveRole)
        keep = box.addButton(KEEP, QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        box.setProperty("delete_button", delete)
        return box

    def delete_kinds(self, kinds, ask: bool = True) -> bool:
        """Delete the files of ``kinds``; files in use only after the question. False when
        nothing was deleted (refused, asked and kept, nothing there)."""
        kinds = tuple(k for k in kinds if k in cf.DELETABLE)
        if not kinds:
            self._say(NOTHING_TICKED, WARNING)
            return False
        if self.counting() or self._deleting is not None:
            return False
        why = self.busy()
        if why:
            self._say(why, WARNING)
            return False
        chosen = [e for e in self._survey.entries if e.kind in kinds]
        if not chosen:
            self._say(NO_LEFTOVERS if kinds == (cf.LEFTOVERS,) else NOTHING, INFO)
            return False
        if ask and any(k != cf.LEFTOVERS for k in kinds) and \
                any(e.kind != cf.LEFTOVERS for e in chosen):
            box = self.question(kinds)
            box.exec()
            if box.clickedButton() is not box.property("delete_button"):
                return False
        # 3D files here (a 3D fill on this thread may take one up), the rest in a thread
        curtains = [e for e in chosen if e.curtain]
        first = cf.delete(curtains, self.folders, shown=cf.layer_files(self.project))
        rest = [e for e in chosen if not e.curtain]
        holder: dict = {"first": first}
        self._deleting = holder
        self._say(DELETING, INFO)
        self.busy_bar.setVisible(True)
        self._enable()

        def work() -> None:
            try:
                holder["result"] = cf.delete(rest, self.folders)
            except Exception as exc:            # noqa: BLE001 - said in the window
                holder["error"] = str(exc)
            holder["done"] = True

        threading.Thread(target=work, name="Groundwork cache delete", daemon=True).start()
        self._timer.start()
        return True

    def wait(self, timeout: float = 60.0) -> None:
        """Let the running count or deletion finish (tests, closing)."""
        import time

        from qgis.PyQt.QtWidgets import QApplication
        end = time.monotonic() + timeout
        while (self.counting() or self._deleting is not None or self._timer.isActive()) \
                and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.01)
            self._follow()

    def _deleted(self) -> None:
        holder, self._deleting = self._deleting, None
        self._timer.stop()
        first, result = holder["first"], holder.get("result") or cf.Deleted()
        files, size = first.files + result.files, first.size + result.size
        failed = first.failed + result.failed
        text = (DELETED_SOME if failed else DELETED).format(
            files=files_text(files), size=fmt_size(size) if files else "0 MB",
            failed=files_text(failed))
        if "error" in holder:
            text += f" {holder['error']}"
        self.recount()
        self._say(text, WARNING if failed or "error" in holder else INFO)

    # -- the rest ------------------------------------------------------------------------
    def _limit_changed(self, value: float) -> None:
        cf.set_limit_gb(value if value > 0 else None)
        self._show_counts()

    def open_folder(self) -> None:
        folder = self.folders.cache if self.folders.cache.is_dir() else Path(self.store.path).parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _say(self, text: str, kind: str = INFO) -> None:
        self.message.set_kind(kind if text else None)
        self.message.setText(text)

    def done(self, result: int) -> None:  # noqa: D401 - Qt's name
        self._stop.set()                        # a count still running stops
        self._timer.stop()
        super().done(result)


def _join(words: list) -> str:
    if not words:
        return "the files"
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


class LimitRun:
    """One bringing of the cache under its limit (``apply_limit``): counted and deleted in a
    thread of its own; the 3D files of looks not shown that it takes are deleted on the main
    thread by ``finish``, once the thread is done (a 3D fill may take one up meanwhile)."""

    def __init__(self, facts, limit: int, project=None, log=None):
        self.facts, self.limit, self.project, self.log = facts, limit, project, log
        self.curtains: list = []
        self.gone = cf.Deleted()
        self.finished = False
        self.thread = threading.Thread(target=self._work, name="Groundwork cache limit",
                                       daemon=True)

    def _work(self) -> None:
        try:
            survey = cf.survey(self.facts)
            plan = cf.limit_plan(survey.entries, self.limit, self.facts.open_ids)
            self.curtains = [e for e in plan if e.curtain]
            self.gone = cf.delete([e for e in plan if not e.curtain], self.facts.folders)
        except Exception as exc:                # noqa: BLE001 - never raised out of a thread
            self._say(f"Cache: the limit could not be applied: {exc}")

    def is_alive(self) -> bool:
        return not self.finished

    def finish(self) -> bool:
        """Delete the 3D files taken (main thread) and say what went; False while the
        thread still counts."""
        if self.finished:
            return True
        if self.thread.is_alive():
            return False
        self.finished = True
        gone = self.gone
        if self.curtains:
            try:
                more = cf.delete(self.curtains, self.facts.folders,
                                 shown=cf.layer_files(self.project))
                gone = cf.Deleted(gone.files + more.files, gone.size + more.size,
                                  gone.failed + more.failed)
            except Exception as exc:            # noqa: BLE001 - said, never raised
                self._say(f"Cache: the limit could not be applied: {exc}")
        if gone.files:
            self._say(f"Cache: {files_text(gone.files)} used longest ago deleted "
                      f"({fmt_size(gone.size)}) to keep it under {fmt_size(self.limit)}.")
        return True

    def _say(self, text: str) -> None:
        if self.log is not None:
            self.log(text)


def apply_limit(store, project=None, provider=None, log=None) -> LimitRun | None:
    """Bring the project's cache under the limit set on this computer (the facts are
    gathered here, on the main thread; counted and deleted in a thread of its own, the 3D
    files taken by ``LimitRun.finish`` on the main thread); None when no limit is set.
    ``log(text)`` is told what was deleted."""
    limit = cf.limit_bytes()
    if limit is None or store is None:
        return None
    run = LimitRun(cf.gather_facts(store, project, provider), limit, project, log)
    run.thread.start()
    return run
