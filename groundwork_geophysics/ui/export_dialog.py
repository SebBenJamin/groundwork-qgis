"""Export for Other Programs…: the dialog that asks where to and in which formats, and the
run that gathers the project and writes the files (``export`` does the work)."""
from __future__ import annotations

import threading
from pathlib import Path

from qgis.core import Qgis, QgsMessageLog, QgsProject
from qgis.gui import QgsFileWidget
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox,
                                 QFormLayout, QLabel, QProgressDialog, QVBoxLayout)

from .focus_order import set_reading_order
from ..export.files import FORMATS, Result, Stopped, export_scene
from ..export.gather import Cancelled, gather, slices_note
from .help import add_help_button, plugin_version
from .package_dialog import files_text, fmt_size

MENU_TEXT = "Export for Other Programs…"
MENU_TIP = ("The profiles, models, soundings, boreholes and interpretation in 3D, as files "
            "for Leapfrog, CAD, ParaView, Python and spreadsheets")
TITLE = "Export for Other Programs"
#: px: the dialog's width, which its texts are wrapped to
WIDTH = 640
INTRO = ("The profiles, stations, models, soundings, boreholes and the interpretation of "
         "this project in 3D, as open files other programs read. Every model cell and "
         "every record is written as it is; a text file beside them says what is where.")
FOLDER_LABEL = "Export folder"
FOLDER_TIP = "The files are written into this folder; files of the same name are replaced"
NO_FOLDER = "Choose the folder to write the files into."
NO_FORMAT = "Tick at least one format."
WORKING = "Gathering {name}…"
WRITING = "Writing the files…"
DONE = "The export is written:\n{folder}\n\n{files}, {size}."
NOTHING = "There is nothing to export yet: the project has no profile with heights."
CANCELLED = "The export was cancelled."
FAILED = "The export could not be written: {error}"


def default_folder(project: QgsProject, store) -> Path:
    """Beside the project's folder, named after the project."""
    base = Path(project.fileName() or store.path)
    return base.parent.parent / f"{base.stem}_export"


def scene_name(project: QgsProject, store) -> str:
    return project.title() or Path(project.fileName() or store.path).stem


def before_notes(store, provider) -> list[str]:
    """What the export will leave out, said before it runs: the radargrams (and seismic
    sections) and the time slices, which no export holds, with counts; and the profiles that
    have no heights."""
    from ..export.gather import slices_note, trace_counts, trace_text
    from .view3d_dialog import no_heights_text
    with store.reading():                       # one open project file for every profile
        traces = trace_counts(store.datasets())     # counted as the note after the export
        slices = bool(slices_note(store))
        out = []
        what = [w for w, on in (("radargrams", traces.get(True)),
                                ("seismic sections", traces.get(False)),
                                ("time slices", slices)) if on]
        if what:
            text = ", ".join(what[:-1]) + " and " + what[-1] if len(what) > 1 else what[0]
            out.append(f"{text[:1].upper()}{text[1:]} are not part of this export"
                       + (f" ({trace_text(traces)})." if traces else "."))
        n = 0
        if provider is not None:
            try:
                n = sum(1 for p in store.profiles() if provider.is_local(p.id))
            except Exception:                   # noqa: BLE001 - only a note
                n = 0
        if n:
            out.append(no_heights_text(n, "be exported"))
    return out


class ExportDialog(QDialog):
    def __init__(self, folder: Path, parent=None, notes=()):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        #: what the export leaves out, said before it runs
        self.notes = QLabel("\n".join(notes))
        self.notes.setObjectName("export_notes")
        self.notes.setWordWrap(True)
        self.notes.setVisible(bool(notes))
        self.folder = QgsFileWidget()
        self.folder.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        self.folder.setFilePath(str(folder))
        self.folder.setToolTip(FOLDER_TIP)
        self.folder.fileChanged.connect(lambda _p: self._check())
        self.checks: dict = {}
        for code, text in FORMATS:
            box = QCheckBox(text)
            box.setChecked(True)
            box.toggled.connect(lambda _on: self._check())
            self.checks[code] = box
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        add_help_button(self.buttons, "export")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form = QFormLayout()
        form.addRow(FOLDER_LABEL, self.folder)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(form)
        for box in self.checks.values():
            layout.addWidget(box)
        layout.addWidget(self.notes)
        layout.addWidget(self.message)
        layout.addWidget(self.buttons)
        # the texts get the height they need at the dialog's width (a word-wrapped label
        # asks for too little by itself and is clipped)
        margins = layout.contentsMargins()
        inner = WIDTH - margins.left() - margins.right()
        for label in (intro, self.notes):
            label.setMinimumHeight(label.heightForWidth(inner))
        self.message.setText(NO_FORMAT)
        self.message.setMinimumHeight(self.message.heightForWidth(inner))
        screen = self.screen().availableGeometry()
        self.resize(min(WIDTH, screen.width() - 80),
                    min(self.sizeHint().height(), 580, screen.height() - 80))
        self._check()
        set_reading_order(self)

    def target(self) -> Path | None:
        text = self.folder.filePath().strip()
        return Path(text) if text else None

    def formats(self) -> tuple:
        return tuple(code for code, box in self.checks.items() if box.isChecked())

    def problem(self) -> str | None:
        if self.target() is None:
            return NO_FOLDER
        if self.target().exists() and not self.target().is_dir():
            return NO_FOLDER
        return None if self.formats() else NO_FORMAT

    def _check(self) -> bool:
        problem = self.problem()
        self.message.setText(problem or "")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(problem is None)
        return problem is None

    def accept(self) -> None:
        if self._check():
            super().accept()


def export_project(store, provider, folder, formats, project: QgsProject | None = None,
                   progress=None, cancelled=None) -> Result | None:
    """Gather the project and write it into ``folder`` in ``formats`` (also the way in for
    scripts); None when there is nothing to export. Raises ``Cancelled`` when stopped."""
    scene = gather_scene(store, provider, formats, project, progress, cancelled)
    if not scene.elements:
        return None
    return export_scene(scene, folder, formats)


def gather_scene(store, provider, formats, project: QgsProject | None = None, progress=None,
                 cancelled=None):
    """The project as a ``Scene`` for ``formats``, with the notes of what is left out
    (on the main thread: the context is read from QGIS layers)."""
    project = project or QgsProject.instance()

    def layer_name(layer_id: str) -> str:
        layer = project.mapLayer(layer_id)
        return layer.name() if layer is not None else ""

    scene = gather(store, provider, scene_name(project, store), project.crs().description()
                   if project.crs().authid() == store.crs_authid else "",
                   f"Groundwork {plugin_version()}", layer_name, contours="dxf" in formats,
                   progress=progress, cancelled=cancelled)
    if scene.elements:
        note = slices_note(store)
        if note:
            scene.notes.append(note)
    return scene


#: the share of the progress bar the gathering takes (the files the rest)
GATHER_SHARE = 30


def run_export(store, provider, folder: Path, formats, parent=None) -> tuple:
    """The export with a progress box that can stop it: (result or None, message). The
    project is gathered here (QGIS layers are read); the files are written in a thread of
    their own meanwhile the box keeps moving, and Cancel stops either (no file of the export
    is left then)."""
    box = QProgressDialog(WORKING.format(name="the project"), "Cancel", 0, 100, parent)
    box.setWindowTitle(TITLE)
    box.setWindowModality(Qt.WindowModality.WindowModal)
    box.setMinimumDuration(400)

    def progress(value: float) -> None:
        box.setValue(min(99, int(GATHER_SHARE * value / 100.0)))
        QApplication.processEvents()

    try:
        scene = gather_scene(store, provider, formats, progress=progress,
                             cancelled=box.wasCanceled)
        if not scene.elements:
            return None, NOTHING
        box.setLabelText(WRITING)
        result = _write_beside(scene, folder, formats, box)
    except (Cancelled, Stopped):
        return None, CANCELLED
    except Exception as exc:                    # noqa: BLE001 - said to the user, never raised
        return None, FAILED.format(error=exc)
    finally:
        box.close()
        box.deleteLater()
    return result, done_message(result)


def _write_beside(scene, folder: Path, formats, box) -> Result:
    """``export_scene`` in a thread of its own (it only reads ``scene`` and writes files),
    the box following it from here; Cancel in the box stops it."""
    told = {"percent": 0.0}
    stop = threading.Event()
    out: dict = {}

    def work() -> None:
        try:
            out["result"] = export_scene(scene, folder, formats,
                                         progress=lambda p: told.update(percent=p),
                                         cancelled=stop.is_set)
        except BaseException as exc:            # noqa: BLE001 - raised again below
            out["error"] = exc

    worker = threading.Thread(target=work, name="Groundwork export", daemon=True)
    if box.wasCanceled():
        stop.set()
    worker.start()
    while worker.is_alive():
        worker.join(0.05)
        if box.wasCanceled():
            stop.set()
        box.setValue(min(99, GATHER_SHARE + int((100 - GATHER_SHARE) * told["percent"] / 100)))
        QApplication.processEvents()
    if "error" in out:
        raise out["error"]
    return out["result"]


def done_message(result: Result) -> str:
    text = DONE.format(folder=result.folder, files=files_text(len(result.files)),
                       size=fmt_size(result.size))
    if result.notes:
        shown = result.notes[:12] + ([f"… and {len(result.notes) - 12} more"]
                                     if len(result.notes) > 12 else [])
        text += "\n\nNot in the export:\n" + "\n".join(f"• {note}" for note in shown)
    return text


def log(text: str, ok: bool = True) -> None:
    QgsMessageLog.logMessage(text.replace("\n\n", " ").replace("\n", " "), "Groundwork",
                             Qgis.MessageLevel.Info if ok else Qgis.MessageLevel.Warning)
