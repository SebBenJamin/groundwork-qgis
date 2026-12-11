"""Dataset info…: what the user knows about a dataset, entered once (method, array, spacing,
date, inversion software and settings, reference, note). Shown next to what the readers
detected; used for the plates' provenance line.

A reflection section also shows its traces and samples and how it is hung (the vertical
rows of "SEG-Y Section": samples in time or depth, sample step, velocity, where time zero
lies and its height), which can be changed here; how its traces are placed cannot. A
radargram shows the vertical rows of "Radargram" (velocity or dielectric constant, time zero,
where time zero lies and its height). Below its rows one line names the display steps its
picture is shown with (``section.layer_list.display_steps``), since they change the picture
only and never the file's traces. When the change moves the section and the profile has
drawings in the shown interpretation version, the user is asked first (the drawings stay at
their heights)."""
from __future__ import annotations

import os

from qgis.PyQt.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
                                 QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                                 QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..core.dataset_info import (INFO_FIELDS, dataset_info, fill_lines, rms_text, traces_text,
                                 with_info)
from ..core.dataset_types import is_fill_kind, is_radar_kind, is_trace_kind

LABELS = {"method": "Method", "array": "Array", "spacing": "Electrode / geophone spacing",
          "date": "Acquisition date", "software": "Inversion software and settings",
          "reference": "Reference / citation", "note": "Note"}
HINTS = {"method": "e.g. ERT, seismic refraction", "array": "e.g. dipole-dipole, Wenner",
         "spacing": "e.g. 1 m", "date": "e.g. 2024-06-12",
         "software": "e.g. BERT, λ = 100, robust", "reference": "e.g. Pohle et al. 2025"}
#: a reflection section's words for the same info keys (it is processed, not inverted, and
#: has no electrode array); the stored keys stay ``software`` and ``spacing``
SECTION_LABELS = {"software": "Processing software and settings", "spacing": "Trace spacing"}
SECTION_HINTS = {"software": "e.g. migrated stack, contractor, year", "spacing": "e.g. 2 m"}
SECTION_TITLE = "Section"
#: what a soundings fill does not have (it is made from the soundings, never inverted)
FILL_HIDDEN = ("array", "spacing", "software")
#: the reader options edited here: how the samples are read (a change reads the file again)
#: and how the section is hung (``section.data.HANG_KEYS``; never read again)
READ_KEYS = ("domain", "sample_step")
MOVE_TEXT = ("The section will move. Drawings on this profile stay at their heights and may no "
             "longer sit on their reflectors. Apply the change?")
TEXT_TIP = "The 40 lines of text at the start of the file"
NO_TEXT_TIP = "The text header of {name} cannot be shown: {why}"


def _detected(d) -> str:
    p = d.provenance or {}
    parts = [f"File: {d.source_path}"] if d.source_path else []
    if rms_text(p):
        parts.append(rms_text(p))
    if isinstance(p.get("note"), str) and p["note"]:
        parts.append(p["note"])                     # what the reader worked out itself
    for key, label in (("chi2", "χ² {:.2f}"), ("n_readings", "{} readings")):
        value = p.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            parts.append(label.format(value))
    from ..core.dataset_info import averaged_from_text
    if averaged_from_text(d):
        parts.append(averaged_from_text(d))
    return " · ".join(parts) or "nothing detected"


def _fill_text(d, provider, project) -> str:
    """A soundings fill's lines: its set and method, how many soundings feed it, the gap."""
    from ..section.data import FILL_GONE
    facts = provider.fill_facts(d) if provider is not None else None
    if facts is None:
        return FILL_GONE
    layer = project.mapLayer(facts.layer_id)
    return "\n".join(fill_lines(layer.name() if layer is not None else "", facts))


def _edit_keys() -> tuple:
    from ..section.data import HANG_KEYS
    return READ_KEYS + tuple(HANG_KEYS)


def _hanging(options: dict) -> tuple:
    """What decides where a section's samples lie, with the provider's defaults filled in
    (so a stored option that only differs in its spelling counts as no change)."""
    from ..core.trace_section import Velocity
    o = options or {}
    domain = o.get("domain") or "time"
    zero = o.get("zero") or "ground"
    velocity = Velocity.from_options(o) if domain == "time" else None
    return (domain, o.get("sample_step"), velocity, zero,
            o.get("datum") if zero != "ground" else None,
            o.get("replacement_velocity") if zero == "datum_ground" else None,
            o.get("time_zero"),
            float(o.get("ground_smoothing") or 0.0) if zero != "datum" else None)


def _beside(options: dict) -> float:
    """How far the antenna ran beside the profile line (m, ``lateral_offset``; 0 without)."""
    try:
        return float((options or {}).get("lateral_offset") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _stored_info(d):
    """A ``SegyInfo`` from what the reader recorded when the section was added (the file
    itself is not at hand); None when too little was recorded."""
    from ..readers.segy import SegyInfo
    p = d.provenance or {}
    try:
        return SegyInfo(int(p["n_traces"]), int(p["n_samples"]), float(p.get("step") or 0.0),
                        float(p.get("first") or 0.0), str(p.get("endian") or "big"),
                        int(p.get("sample_format") or 0), str(p.get("text") or ""), {},
                        p.get("velocity"), bool(p.get("unstacked", False)))
    except (KeyError, TypeError, ValueError):
        return None


def _stored_radar_info(d):
    """A ``RadarInfo`` from what the radar reader recorded when the radargram was added (the
    file itself is not at hand); None when too little was recorded."""
    from ..readers.radar_info import RadarInfo
    p = d.provenance or {}
    try:
        return RadarInfo(int(p["n_traces"]), int(p["n_samples"]), float(p["step"]),
                         float(p.get("window") or 0.0), 0.0, p.get("time_zero_file"), None,
                         p.get("dielectric"), str(p.get("antenna") or ""),
                         p.get("frequency_mhz"), p.get("trace_step"), 0.0, None)
    except (KeyError, TypeError, ValueError):
        return None


class DatasetInfoDialog(QDialog):
    def __init__(self, store, dataset_id: str, parent=None, provider=None, project=None):
        """``project``: the QGIS project whose layers a soundings fill names (default: the
        current one)."""
        super().__init__(parent)
        from qgis.core import QgsProject
        self.project = project if project is not None else QgsProject.instance()
        self.store = store
        self.provider = provider
        self.dataset = next(d for p in store.profiles() for d in store.datasets(p.id)
                            if d.id == dataset_id)
        #: True after OK saved new vertical settings (the section moved or is read again)
        self.moved = False
        #: the radargram's distance beside the line was changed (OK): what was drawn on this
        #: channel follows on the map
        self.beside_changed = False
        self.segy_box = self.radar_box = self.traces_label = self.text_button = None
        #: a trace section's display steps in words; None for a model, without the section's
        #: provider and before the section was drawn (it has no look yet)
        self.display_label = None
        self._text = ""
        self._time_zero_shown = None                # a radargram's time zero when not stored
        self.setWindowTitle(f"Dataset info – {self.dataset.name or self.dataset.id}")
        info = dataset_info(self.dataset)
        trace = is_trace_kind(self.dataset.kind)
        fill = is_fill_kind(self.dataset.kind)
        page = QWidget() if trace else self         # a section's rows scroll
        form = QFormLayout(page)
        self.detected = QLabel(_fill_text(self.dataset, provider, self.project) if fill else
                               _detected(self.dataset))
        self.detected.setWordWrap(True)
        form.addRow("Soundings" if fill else "Detected", self.detected)
        self.fields = {}
        for key in INFO_FIELDS:
            if key == "note":
                w = QPlainTextEdit(info.get(key, ""))
                w.setMaximumHeight(70)
            else:
                w = QLineEdit(info.get(key, ""))
                w.setPlaceholderText((SECTION_HINTS if trace else {}).get(key, HINTS.get(key, "")))
            form.addRow((SECTION_LABELS if trace else {}).get(key, LABELS[key]), w)
            if (trace and key == "array") or (fill and key in FILL_HIDDEN):
                form.labelForField(w).hide()        # a section has no array, a fill neither
                w.hide()                            # array, spacing nor inversion: kept
            self.fields[key] = w
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if not trace:
            form.addRow(buttons)
            self.resize(520, 360)
            return
        form.addRow(self._section_group())
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(page)
        outer = QVBoxLayout(self)
        outer.addWidget(scroll, 1)
        outer.addWidget(buttons)
        screen = self.screen().availableGeometry()
        hint = page.sizeHint()
        self.resize(min(max(560, hint.width() + 40), 1000),
                    min(hint.height() + 70, 580, screen.height() - 80))
        self._check()

    # -- a reflection section ------------------------------------------------------------------
    def _path(self) -> str:
        d = self.dataset
        if self.provider is not None:
            return self.provider.source_path(d)
        if os.path.isabs(d.source_path):
            return d.source_path
        return os.path.normpath(os.path.join(str(self.store.path.parent), d.source_path))

    def _file_info(self):
        """(``SegyInfo`` of the file, why it could not be read): the file's headers when it
        and segyio are there, else what was recorded when it was added."""
        from .. import libs
        path = self._path()
        name = os.path.basename(path) or self.dataset.name
        if not os.path.isfile(path):
            why = f"the file is not at {path}."
        elif not libs.available("segyio"):
            why = "reading SEG-Y needs the library segyio, which is not installed."
        else:
            from ..readers import segy
            try:
                return segy.inspect(path), ""
            except (OSError, ValueError) as exc:
                why = f"{exc}"
        return _stored_info(self.dataset), NO_TEXT_TIP.format(name=name, why=why)

    def _box(self):
        """The box of the section's vertical rows: ``SegyBox`` or ``RadarBox``."""
        return self.radar_box if self.radar_box is not None else self.segy_box

    def _radar_rows(self, box_layout) -> None:
        """A radargram's rows: from its header when the file is there, else from what was
        recorded; then the stored options. Without a stored time zero the one it hangs at."""
        from .radar_box import RadarBox
        self.radar_box = box = RadarBox(vertical_only=True)
        box.setTitle("")                            # its rows sit in this group, unframed
        box.setStyleSheet("QGroupBox#radar_box { border: none; margin: 0; padding: 0; }")
        box.layout().setContentsMargins(0, 0, 0, 0)
        info, path = None, self._path()
        if os.path.isfile(path):
            try:
                from ..readers.radar_info import module_of
                inspect = module_of(self.dataset.reader).inspect
                info = inspect(path)
            except (OSError, ValueError):
                info = None
        info = info or _stored_radar_info(self.dataset)
        if info is not None:
            box.set_info(info, path)
        options = dict(self.dataset.reader_options or {})
        if options.get("time_zero") is None:        # as the section hangs it (never estimated)
            stated = (self.dataset.provenance or {}).get("time_zero_file")
            self._time_zero_shown = float(stated) if stated is not None else 0.0
            options["time_zero"] = self._time_zero_shown
        options.setdefault("ground_smoothing", 0.0)     # added before smoothing: off
        box.set_options(options)
        box.changed.connect(self._check)
        box_layout.addWidget(box)

    def _section_group(self) -> QGroupBox:
        from .segy_box import SegyBox
        group = QGroupBox(SECTION_TITLE)
        box_layout = QVBoxLayout(group)
        self.traces_label = QLabel(traces_text(self.dataset))
        self.traces_label.setWordWrap(True)
        box_layout.addWidget(self.traces_label)
        if is_radar_kind(self.dataset.kind):
            self._radar_rows(box_layout)
            self.problems = QLabel()
            self.problems.setObjectName("segy_problems")
            self.problems.setWordWrap(True)
            box_layout.addWidget(self.problems)
            self._display_row(box_layout)
            return group
        self.segy_box = SegyBox(vertical_only=True)
        self.segy_box.setTitle("")                  # its rows sit in this group, unframed
        self.segy_box.setStyleSheet("QGroupBox#segy_box { border: none; margin: 0; "
                                    "padding: 0; }")
        self.segy_box.layout().setContentsMargins(0, 0, 0, 0)
        info, why = self._file_info()
        if info is not None:
            self.segy_box.set_info(info, self._path())
        self.segy_box.set_options(self.dataset.reader_options or {})
        self.segy_box.changed.connect(self._check)
        box_layout.addWidget(self.segy_box)
        self.problems = QLabel()
        self.problems.setObjectName("segy_problems")
        self.problems.setWordWrap(True)
        box_layout.addWidget(self.problems)
        self._display_row(box_layout)
        self.text_button = QPushButton("Text Header…")
        self._text = info.text if info is not None else ""
        self.text_button.setEnabled(bool(self._text))
        self.text_button.setToolTip(TEXT_TIP if self._text else why or
                                    NO_TEXT_TIP.format(name=self.dataset.name,
                                                       why="the file has none."))
        self.text_button.clicked.connect(self._show_text)
        row = QHBoxLayout()
        row.addWidget(self.text_button)
        row.addStretch(1)
        box_layout.addLayout(row)
        return group

    def _drawn_look(self):
        """The style the section is drawn with (a channel's: its swath's look); None without
        the provider and before it was drawn."""
        if self.provider is None:
            return None
        style = self.provider.drawn_style(self.dataset)
        return style if style.scale is not None else None

    def _display_row(self, box_layout) -> None:
        if self._drawn_look() is None:
            return
        self.display_label = QLabel()
        self.display_label.setObjectName("display_label")
        self.display_label.setWordWrap(True)
        box_layout.addWidget(self.display_label)

    def _show_display(self) -> None:
        """The display steps in words, with the time zero as it stands in the rows."""
        from ..section.layer_list import DISPLAY_ONLY, DISPLAY_SWATH, display_steps
        style = self._drawn_look()
        if self.display_label is None or style is None:
            return
        radar = self.radar_box is not None
        zero = self.radar_box.time_zero() if radar else self.segy_box.options().get("time_zero")
        depth = not radar and self.segy_box.domain() == "depth"
        text = f"Display: {display_steps(style, zero, radar, depth)}. {DISPLAY_ONLY}"
        group = self.provider.channel_group(self.dataset.profile_id)
        if group is not None and group.index_of(self.dataset.id) is not None:
            text += " " + DISPLAY_SWATH.format(n=len(group.channels))
        self.display_label.setText(text)

    def _show_text(self) -> None:
        from .segy_box import TextHeaderDialog
        dialog = getattr(self, "text_dialog", None)
        if dialog is None:
            name = os.path.basename(self._path() or "")
            self.text_dialog = dialog = TextHeaderDialog(self._text, self, name)
        dialog.show()
        dialog.raise_()

    def _apply_move(self) -> bool:
        """Ask before the section moves under drawings: Apply or Cancel (the default)."""
        box = QMessageBox(QMessageBox.Icon.Question, self.windowTitle(), MOVE_TEXT,
                          QMessageBox.StandardButton.NoButton, self)
        apply = box.addButton("Apply", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is apply

    def _check(self) -> None:
        """OK waits for what the section cannot be hung without (said below the rows); an
        unusual velocity is said there too, without stopping OK."""
        box = self._box()
        problems = box.problems() if box is not None else []
        warnings = box.warnings() if box is not None else []
        self.problems.setText(" ".join(problems + warnings))
        self.problems.setVisible(bool(problems or warnings))
        self.ok_button.setEnabled(not problems)
        self.ok_button.setToolTip(" ".join(problems))
        self._show_display()

    def new_options(self) -> dict:
        """The dataset's reader options with the vertical rows' values (placement kept)."""
        keys = _edit_keys()
        old = dict(self.dataset.reader_options or {})
        out = {k: v for k, v in old.items() if k not in keys}
        out.update({k: v for k, v in self._box().options().items() if k in keys})
        return out

    def _drawings_here(self) -> bool:
        """True when the dataset's profile has interpretation pieces in the version the
        section shows (the current one unless a frozen one is shown)."""
        store = self.store
        try:
            if not store.has_interpretation():
                return False
            version = self.provider.shown_interp_version() if self.provider is not None \
                else store.current_version().id
            return version is not None and bool(store.pieces(version,
                                                             self.dataset.profile_id))
        except Exception:                       # noqa: BLE001 - an unreadable store: ask
            return True

    # -- out -------------------------------------------------------------------------------------
    def values(self) -> dict:
        return {k: (w.toPlainText() if isinstance(w, QPlainTextEdit) else w.text())
                for k, w in self.fields.items()}

    def accept(self):
        d = with_info(self.dataset, self.values())
        if self._box() is not None:
            from dataclasses import replace
            options = self.new_options()
            old = dict(self.dataset.reader_options or {})
            if self._time_zero_shown is not None:   # shown, not stored: no move by itself
                old["time_zero"] = self._time_zero_shown
            moves = _hanging(options) != _hanging(old)
            self.beside_changed = _beside(options) != _beside(old)
            if moves and self._drawings_here() and not self._apply_move():
                return                          # nothing saved; the dialog stays open
            if moves:
                d = replace(d, reader_options=options)
                self.moved = True
            elif _beside(options) != _beside(old):  # moves nothing in the section
                kept = {k: v for k, v in (self.dataset.reader_options or {}).items()
                        if k != "lateral_offset"}
                if _beside(options):
                    kept["lateral_offset"] = _beside(options)
                d = replace(d, reader_options=kept)
        self.store.save_dataset(d)
        super().accept()
