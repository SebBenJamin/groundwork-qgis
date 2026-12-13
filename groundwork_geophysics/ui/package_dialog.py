"""Package Project…: the dialog that lists what goes into the package, and the task that
writes it in the background (``package_project`` does the work)."""
from __future__ import annotations

from pathlib import Path

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsTask
from qgis.gui import QgsFileWidget
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout,
                                 QHeaderView, QLabel, QTreeWidget, QTreeWidgetItem,
                                 QVBoxLayout)

from .focus_order import set_reading_order
from ..core.numbers import fmt
from .help import add_help_button
from .package_project import (Cancelled, Plan, Result, layer_sources, skipped_lines,
                              write_package)

MENU_TEXT = "Package Project…"
MENU_TIP = ("A copy of the QGIS project, the Groundwork file, the model files and the local "
            "layers in one folder, to pass on")
TITLE = "Package Project"
INTRO = ("A copy of this project in one folder, to pass on: the QGIS project, the Groundwork "
         "file, the model files and the local layers, with every link inside the folder. "
         "Your own project and files are not changed.")
FOLDER_LABEL = "Package folder"
FOLDER_TIP = "A new or empty folder; the package is written into it"
ZIP_TEXT = "Also write a zip file beside the folder"
GROUPS = (("project", "Project"), ("data", "Model and data files"), ("layer", "Layers"),
          ("file", "Other files"))
NOT_PACKED = "Not packed"
SWATH_ROW = "{profile}: {n} channel files"
SWATH_TIP = "{first} … {last}\n{folder}\n{files} files in all"
LAYER_TIP = "Untick to leave this layer's file out; the project keeps its place for it"
TOTAL = "Total: {size} in {files}"
NOT_EMPTY = "This folder is not empty. Choose a new or empty folder."
NO_FOLDER = "Choose the folder to write the package into."
INSIDE = "Choose a folder outside the files that are packed."
TASK_TITLE = "Packaging the project"
DONE = "The package is written:\n{folder}\n\n{files}, {size}."
DONE_ZIP = "Zip file: {path}"
CANCELLED = "Packaging was cancelled. Nothing was written."
FAILED = "The package could not be written: {error}"
#: running tasks: Python must hold them until they finish
_RUNNING: set = set()
_KEY = Qt.ItemDataRole.UserRole


def fmt_size(n: int) -> str:
    """A file size for reading: "812 kB", "3.4 MB", "1.2 GB"."""
    if n < 1000 * 1000:
        return f"{max(1, round(n / 1000))} kB"
    if n < 1000 ** 3:
        return f"{fmt(n / 1000 ** 2, 1)} MB"
    return f"{fmt(n / 1000 ** 3, 1)} GB"


def files_text(n: int) -> str:
    """"1 file", "200 files" (grouped as counts are)."""
    from ..core.numbers import fmt_count
    return f"{fmt_count(n)} {'file' if n == 1 else 'files'}"


def default_folder(plan: Plan) -> Path:
    """Beside the project's folder, named after the project: never inside what is packed."""
    folder = plan.project_file.parent
    return folder.parent / f"{plan.project_file.stem}_package"


class PackageDialog(QDialog):
    def __init__(self, plan: Plan, parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.plan = plan
        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        self.folder = QgsFileWidget()
        self.folder.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.folder.setFilePath(str(default_folder(plan)))
        self.folder.setToolTip(FOLDER_TIP)
        self.folder.fileChanged.connect(lambda _p: self._check())
        self.zip_check = QCheckBox(ZIP_TEXT)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["What", "In the package", "Size"])
        self.tree.setRootIsDecorated(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._rows: dict = {}
        for kind, title in GROUPS:
            items = [i for i in plan.items
                     if i.kind == kind or (kind == "project" and i.kind == "store")]
            if not items:
                continue
            top = QTreeWidgetItem([title])
            self.tree.addTopLevelItem(top)
            swaths: dict = {}
            for item in items:
                if item.swath:
                    swaths.setdefault(item.swath, []).append(item)
            said = set()
            for item in items:
                files = 1 + len(item.parts)
                together = swaths.get(item.swath, []) if item.swath else []
                if len(together) > 1:               # a swath's channel files: one row
                    if item.swath in said:
                        continue
                    said.add(item.swath)
                    files = sum(1 + len(i.parts) for i in together)
                    row = QTreeWidgetItem([
                        SWATH_ROW.format(profile=item.swath, n=len(together)),
                        item.target.rsplit("/", 1)[0] + "/",
                        fmt_size(sum(i.size for i in together))])
                    row.setToolTip(0, SWATH_TIP.format(
                        first=together[0].source.name, last=together[-1].source.name,
                        folder=together[0].source.parent, files=files))
                else:
                    row = QTreeWidgetItem([item.label, item.target, fmt_size(item.size)])
                    row.setToolTip(0, f"{item.source}"
                                   + (f"\n{files} files" if files > 1 else ""))
                row.setTextAlignment(2, Qt.AlignmentFlag.AlignRight
                                     | Qt.AlignmentFlag.AlignVCenter)
                if item.optional:
                    row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    row.setCheckState(0, Qt.CheckState.Checked)
                    row.setToolTip(1, LAYER_TIP)
                    row.setData(0, _KEY, item.key)
                    self._rows[item.key] = row
                top.addChild(row)
            top.setExpanded(True)
        if plan.skipped:
            top = QTreeWidgetItem([NOT_PACKED])
            self.tree.addTopLevelItem(top)
            for label, reason in skipped_lines(plan):
                row = QTreeWidgetItem([label, reason, ""])
                row.setDisabled(True)
                top.addChild(row)
            top.setExpanded(True)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        self.tree.itemChanged.connect(lambda _i, _c: self._say_total())
        self.total = QLabel()
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Package")
        add_help_button(self.buttons, "package")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form = QFormLayout()
        form.addRow(FOLDER_LABEL, self.folder)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.total)
        layout.addWidget(self.zip_check)
        layout.addWidget(self.message)
        layout.addWidget(self.buttons)
        self.resize(720, 480)
        self._say_total()
        self._check()
        set_reading_order(self)

    # -- what the user chose ----------------------------------------------------------------
    def left_out(self) -> frozenset:
        """The keys of the layers the user unticked."""
        return frozenset(key for key, row in self._rows.items()
                         if row.checkState(0) != Qt.CheckState.Checked)

    def target(self) -> Path | None:
        text = self.folder.filePath().strip()
        return Path(text) if text else None

    def as_zip(self) -> bool:
        return self.zip_check.isChecked()

    def _say_total(self) -> None:
        out = self.left_out()
        chosen = [i for i in self.plan.items if i.key not in out]
        self.total.setText(TOTAL.format(size=fmt_size(sum(i.size for i in chosen)),
                                        files=files_text(sum(1 + len(i.parts)
                                                             for i in chosen))))

    def problem(self) -> str | None:
        """Why the package cannot be written into the chosen folder, or None."""
        folder = self.target()
        if folder is None:
            return NO_FOLDER
        resolved = folder.resolve()
        for item in self.plan.items:
            source = item.source.resolve()
            if resolved == source or resolved in source.parents:
                return INSIDE                   # it would hold (or be) a file it copies
        if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
            return NOT_EMPTY
        return None

    def _check(self) -> bool:
        problem = self.problem()
        self.message.setText(problem or "")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(problem is None)
        return problem is None

    def accept(self) -> None:
        if self._check():
            super().accept()


class PackageTask(QgsTask):
    """Writes the package off the main thread; ``done`` tells the result on the main thread:
    (result or None, message)."""

    done = pyqtSignal(object, str)

    def __init__(self, plan: Plan, folder: Path, sources: dict, left_out, as_zip: bool):
        super().__init__(TASK_TITLE, QgsTask.Flag.CanCancel)
        self.args = (plan, Path(folder), sources, left_out, as_zip)
        self.result: Result | None = None
        self.message = ""

    def run(self) -> bool:
        plan, folder, sources, left_out, as_zip = self.args
        try:
            self.result = write_package(plan, folder, sources, left_out, as_zip,
                                        progress=self.setProgress, cancelled=self.isCanceled)
        except Cancelled:
            self.message = CANCELLED
            return False
        except Exception as exc:                # noqa: BLE001 - said to the user, never raised
            self.message = FAILED.format(error=exc)
            return False
        return True

    def finished(self, ok: bool) -> None:
        try:
            if ok and self.result is not None:
                self.message = done_message(self.result)
            self.done.emit(self.result if ok else None, self.message or CANCELLED)
        finally:
            _RUNNING.discard(self)


def done_message(result: Result) -> str:
    text = DONE.format(folder=result.folder, files=files_text(result.files),
                       size=fmt_size(result.size))
    if result.zip_path is not None:
        text += "\n" + DONE_ZIP.format(path=result.zip_path)
    if result.notes:
        shown = result.notes[:12] + ([f"… and {len(result.notes) - 12} more"]
                                     if len(result.notes) > 12 else [])
        text += "\n\nNot in the package:\n" + "\n".join(f"• {note}" for note in shown)
    return text


def start_package(plan: Plan, folder: Path, left_out, as_zip: bool) -> PackageTask:
    """Start writing the package in QGIS's task manager (main thread: the layers' new
    sources are worked out here); connect to ``done`` right away."""
    task = PackageTask(plan, folder, layer_sources(plan, Path(folder)), left_out, as_zip)
    _RUNNING.add(task)
    QgsApplication.taskManager().addTask(task)
    return task


def log(text: str, ok: bool = True) -> None:
    QgsMessageLog.logMessage(text.replace("\n\n", " ").replace("\n", " "), "Groundwork",
                             Qgis.MessageLevel.Info if ok else Qgis.MessageLevel.Warning)
