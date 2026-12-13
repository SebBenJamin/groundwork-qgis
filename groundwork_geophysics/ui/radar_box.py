"""'Radargram': how a radar file (GSSI .dzt and .nx, pulseEKKO .dt1 + .hd) is hung (the radar velocity,
typed as a velocity or as a dielectric constant; time zero; where time zero lies; how far the
antenna ran beside the profile line, for the channels of an array) and how its traces are
placed along the profile (the distances in the file, a trace spacing, or a coordinate file; for
several files at once a coordinate file beside each, named by a rule).

The same public shape as ``segy_box.SegyBox``: used by Add Data, and by Dataset Info with its
vertical rows only (``vertical_only``). The box knows the file only through its
``RadarInfo``; ``set_info`` / ``set_options`` / ``set_estimate`` are silent, ``changed``
follows every edit by the user (typed numbers on ``editingFinished`` only).

Units: ``options()`` and the stored options are in seconds and m/s; the fields show ns, m/ns
and the dielectric constant, typed and shown in QGIS's locale (a decimal comma always works).
A velocity or time zero taken from the file is marked so, until the user edits it; nothing is
assumed: without a dielectric in the header the velocity is empty and needed."""
from __future__ import annotations

import math
import os

import numpy as np
from qgis.core import QgsCoordinateReferenceSystem, QgsProject
from qgis.gui import QgsDoubleSpinBox, QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import QLocale, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QGridLayout, QGroupBox,
                                 QLabel, QRadioButton, QSizePolicy, QWidget)

from ..core.dataset_info import radar_dielectric_text, radar_velocity_text
from ..core.numbers import fmt_count, fmt_trim
from ..core.trace_section import (BAD_DIELECTRIC, BAD_RADAR_VELOCITY, BEYOND_RECORD,
                                  C_M_PER_NS, NOT_A_TIME_ZERO)
from ..readers.radar_info import INTERVAL_UNITS, INTERVAL_WORDS, RadarInfo, radar_source
from .notes import WARNING, NoteLabel
from .trace_fields import (NO_CRS, NO_DATUM, NO_SPACING, CoordinateFile, line_edit, note,
                           number, positive, row, show, zero_combo)

TITLE = "Radargram"
NS = 1e-9
LIGHT = C_M_PER_NS * 1e9                    # m/s
FROM_FILE = "from the file"
#: a dielectric in a GSSI header is what the instrument was set to, not a measurement
FROM_HEADER = "from the file's header (an instrument setting; check it)"
ESTIMATED = "estimated from the first arrival (first break of the direct wave)"
#: a velocity offered from the last radargram added (the file states none)
REMEMBERED_VELOCITY = "the velocity you gave the last radargram added; check it"
#: the choice beside the time zero field: the stored word (``time_zero_from`` in a dataset's
#: reader options) and what the choice shows; a typed number is the user's own
SOURCES = (("file", "From the file"), ("first_arrival", "First arrival"),
           ("user", "Set by you"))
#: the stored word in the words of a sentence ("time zero 6.5 ns (from the file)")
SOURCE_WORDS = {"file": "from the file", "first_arrival": "first arrival",
                "user": "set by you"}
SOURCE_LABEL = "Source"
SOURCE_TIP = ("Where time zero is taken from: the value the file states (the instrument's or "
              "the survey software's), or the first arrival measured in the traces (the first "
              "break of the direct wave). A number typed in the field is your own.")
SOURCE_ALL_FILES = "Applies to all files chosen: each file gets its own value."
#: under the field when several files are added: the number is the first file's
EACH_FILE = "The first file's value: each file gets its own (Time Zero in the Files table)."
NO_FILE_VALUE = "The file states no time zero"
NOT_MEASURED = "The first arrival is measured once the file is read"
NOT_MEASURABLE = "The first arrival cannot be measured: the file is not found"
NOT_READABLE = "The first arrival cannot be measured: the file cannot be read"
NOT_CLEAR = "The first arrival cannot be made out clearly in the traces"
OWN_TIP = "A time zero you typed in the field"
#: s: the file's time zero and the first arrival are said to differ beyond this
DIFFERS = 1.0e-9
DIFFERENCE = "The file states {file} ns; the first arrival is at {arrival} ns."
DIFFERENCE_DEPTH = " The difference is {depth} at {velocity} m/ns."
ALL_CHANNELS = "For all {n} channels of this swath"
ALL_CHANNELS_TIP = ("Take time zero from the same source for every channel of this swath. Each "
                    "channel gets its own value (its own file's, or its own first arrival), "
                    "also a channel whose time zero was typed")
ALL_CHANNELS_OWN = ("A typed time zero is this channel's alone: choose From the file or First "
                    "arrival for the whole swath")
NO_WHEEL = "This file was recorded without a distance wheel."
NO_WHEEL_TIP = "The file holds no distances: enter the trace spacing"
GPS_TEXT = "Positions in the file (GPS)"
GPS_TIP = ("The GPS positions the trace headers hold (longitude and latitude, WGS84), turned "
           "into the project's CRS; a trace without a fix lies between the fixes by trace "
           "number")
GPS_NOTE = "The file holds GPS positions: choose {text} to place the traces by them."
#: the same choice for the map positions a SEG-Y radargram's trace headers hold
OWN_TEXT = "Positions in the file"
OWN_TIP = ("The trace positions in the file's trace headers ({fields}), in the CRS below; "
           "repeated positions are kept as they are")
OWN_NOTE = "The file holds trace positions: choose {text} to place the traces by them."
CRS_NAMED = "Named in the file's text header."
CRS_ASKED = "The file names no CRS for its positions: the project's is proposed. Check it."
#: the sample interval of a file that does not state its unit (SEG-Y): the reading chosen
INTERVAL_TIP = ("The file's sample interval field is meant in microseconds, which no radar "
                "interval fits; choose how its number is read")
INTERVAL_ITEM = "{step} ns ({raw} read as {words})"
#: decimals of a sample interval in ns wherever it is shown (trailing zeros dropped): 0.0967
INTERVAL_DECIMALS = 5
INTERVAL_WHY = {
    "text": "The file states {raw}; its text header says the unit is {words}.",
    "side": "The file states {raw}; {source} beside it gives {stated}.",
    "window": ("The file states {raw} and names no unit: read as {words}, the time window is "
               "{window} ns. Check it."),
    "chosen": "The file states {raw}; read as {words}, as you chose."}
NO_VELOCITY = "Type a velocity or a dielectric constant."
NO_TIME_ZERO = "Enter time zero in ns."
#: the length the file's own trace positions give: a distance wheel's, or the nominal steps
#: of a header (an array's files have no wheel)
FACTS_LENGTH = "{length} m from the file's trace positions"
LENGTH_TEXT = ("The file is {file} m long, the stretch from From to To {line} m "
               "({share} % {word}).")
SAME_LENGTH = "The file and the stretch from From to To are both {file} m long."
FIT_TEXT = "Fit the file between these two points"
FIT_TIP = ("Stretch the file's distances evenly so that its first trace lies at From and its last "
           "trace at To")
FROM_TIP = ("Where the file's first trace lies along the profile, in m; untouched, it follows "
            "\"Distance 0 is at\" and the offset")
TO_TIP = ("Where the file's last trace lies along the profile, in m: smaller than From runs the "
          "file against the profile's direction. Without the tick only From and the direction "
          "count")
NO_SPAN = "Enter From and To in metres along the profile."
#: To smaller than From: From and To decide the direction, whatever "Distance 0 is at" says
AGAINST_NOTE = "The file runs against the profile's direction."
RULE_TIP = ("How the name of each file's coordinate file is made from the file's own name: what "
            "is added to the end of it (.gps.sav gives LA040034.dt.gps.sav), or, written with "
            "{stem}, what replaces its suffix ({stem}.csv gives LA040034.csv)")
RULE_PLACEHOLDER = "added to the file's name, e.g. .gps.sav"
SMOOTHING_TIP = ("Average the ground under the radargram over this length along the profile "
                 "before hanging it, so that steps of the elevation model do not show as "
                 "seams; 0 hangs it on the ground as sampled. The ground line itself is not "
                 "smoothed")
#: m: the ground under a new radargram is averaged over this length
DEFAULT_SMOOTHING = 2.0
BAD_SMOOTHING = "The smoothing length must be 0 m or more."
SAME_POINTS = "From and To must be two different points."
VELOCITY_TIP = ("Radar velocity in the ground, in m/ns (0.1 m/ns is common in dry sand); "
                "Groundwork assumes none")
DIELECTRIC_TIP = "Relative dielectric constant: the velocity is 0.2998 m/ns divided by its root"
OFFSET_TIP = ("For the channels of an array: how far this antenna ran beside the line, in m; "
              "positive to the left of the direction of travel. Used for time slices; the "
              "radargram is drawn the same")
#: beside the offset of a channel placed by its own coordinates (Dataset Info): not typed
MEASURED_NOTE = "Measured from the file's coordinates"
MEASURED_TIP = ("This channel is placed by its own coordinates: its distance beside the line is "
                "measured from them (the usual one over its traces) and cannot be typed")
#: m: the largest distance beside the line that can be entered
MAX_OFFSET = 1000.0
TIME_ZERO_TIP = "Samples before time zero are above the ground and are not drawn."
#: the "Time zero is" choices of a radargram (no correction to the ground)
ZEROS = ("ground", "datum")
#: metres: lengths closer than this are the same
SAME = 0.005


#: what is missing or wrong -> the note row under its field that says so (as a warning)
MISSING_ROWS = {NO_VELOCITY: "velocity_note", BAD_DIELECTRIC: "velocity_note",
                BAD_RADAR_VELOCITY: "velocity_note", NO_TIME_ZERO: "time_zero_note",
                NOT_A_TIME_ZERO: "time_zero_note", BEYOND_RECORD: "time_zero_note",
                NO_DATUM: "datum_note", NO_SPACING: "spacing_note", NO_CRS: "crs_note"}


def _note_label(name: str) -> NoteLabel:
    """A note row under a field: its own note, or as a warning what the field still needs."""
    label = NoteLabel(kind=None)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def _velocity_text(v_m_s: float) -> str:
    return radar_velocity_text(v_m_s)           # as Dataset info says it too


def _dielectric_text(eps: float) -> str:
    return radar_dielectric_text(eps)


def difference_text(file_zero, arrival, velocity=None) -> str:
    """One line when the time zero a file states (s) and the measured first arrival (s) lie
    more than ``DIFFERS`` apart, with what that is in depth at ``velocity`` (m/s; left out
    without one): "The file states 6.50 ns; the first arrival is at 3.87 ns. The difference
    is 15 cm at 0.112 m/ns." "" when one is not known or they agree. Numbers in the QGIS
    locale, the velocity as the Velocity field shows it, the depth never finer than 1 cm."""
    try:
        f, a = float(file_zero), float(arrival)
    except (TypeError, ValueError):
        return ""
    if not (math.isfinite(f) and math.isfinite(a)) or abs(f - a) <= DIFFERS:
        return ""
    loc = QLocale()
    text = DIFFERENCE.format(file=loc.toString(f / NS, "f", 2),
                             arrival=loc.toString(a / NS, "f", 2))
    if velocity is not None and math.isfinite(velocity) and velocity > 0:
        cm = int(round(abs(f - a) * velocity / 2.0 * 100.0))
        depth = "less than 1 cm" if cm < 1 else f"{cm} cm" if cm < 100 else \
            f"{loc.toString(cm / 100.0, 'f', 2)} m"
        text += DIFFERENCE_DEPTH.format(depth=depth,
                                        velocity=_velocity_text(velocity))
    return text


def measured_first_arrival(reader: str, path, reserved: int | None = None):
    """(the first arrival in s, whether it is a clear one: ``measured_arrival``) of the radar
    file ``path`` (a radar source: ``radar_info.radar_source``) of the reader ``reader``,
    from the stride of traces the estimate takes
    (``sample_traces``: the whole file is not kept), its leading samples that are not data
    left out (``reserved``; None: as the file's header says). None when the file cannot be
    read."""
    from ..core.trace_section import measured_arrival
    from ..readers.radar_info import module_of
    try:
        radar = module_of(reader)
        if reserved is None:
            reserved = radar.inspect(path).reserved
        t, clear = measured_arrival(radar.sample_traces(path), skip=int(reserved or 0))
    except (OSError, ValueError):
        return None
    return (float(t), bool(clear)) if math.isfinite(t) else None


#: why a radargram gets no time zero from a source (``own_time_zero``)
NO_VALUE, NOT_FOUND, UNREADABLE, UNCLEAR = "no_value", "not_found", "unreadable", "unclear"


def own_time_zero(dataset, path: str, source: str) -> tuple[float | None, str]:
    """The time zero (s) the ``source`` gives the radargram ``dataset`` whose file is at
    ``path``: "file" the value its own file states (as kept when it was added),
    "first_arrival" the first arrival measured in its own traces. (the value, "") or (None,
    why there is none: ``NO_VALUE`` the file states none, ``NOT_FOUND`` the file is not
    there, ``UNREADABLE`` it cannot be read, ``UNCLEAR`` no clear first arrival). Every
    radargram gets a value of its own; none is ever given another one's."""
    p = dataset.provenance or {}
    if source == "file":
        try:
            value = float(p.get("time_zero_file"))
        except (TypeError, ValueError):
            return None, NO_VALUE
        return (value, "") if math.isfinite(value) else (None, NO_VALUE)
    if not os.path.isfile(path):
        return None, NOT_FOUND
    found = measured_first_arrival(dataset.reader,
                                   radar_source(path, dataset.reader_options or {}),
                                   p.get("reserved_samples"))
    if found is None:
        return None, UNREADABLE
    return (found[0], "") if found[1] else (None, UNCLEAR)


def source_of(time_zero, file_zero, arrival, step=None) -> str | None:
    """Which source a time zero (s) without a remembered one amounts to: "file" when it is
    the value the file states, "first_arrival" when it is the measured first arrival (each
    to a tenth of a sample, ``step`` s); None when it is neither (typed, or from a file
    that has changed since: not known)."""
    try:
        t = float(time_zero)
    except (TypeError, ValueError):
        return None
    same = 0.1 * step if step else 1e-12

    def at(v) -> bool:
        return v is not None and math.isfinite(v) and abs(t - v) <= same
    if at(file_zero):
        return "file"
    return "first_arrival" if at(arrival) else None


class RadarBox(QGroupBox):
    changed = pyqtSignal()
    rule_changed = pyqtSignal()                     # the name rule of the coordinate files

    def __init__(self, vertical_only: bool = False, parent=None):
        super().__init__(TITLE, parent)
        self.setObjectName("radar_box")
        self.vertical_only = vertical_only
        self.info: RadarInfo | None = None
        self.path = ""                              # the radar file ("" when not known)
        self._busy = True                           # no slot runs before the rows exist
        self._exact: dict = {}                      # field -> (text shown, exact value)
        self._velocity_from = "velocity"            # the field the velocity is taken from
        self._time_zero_from = None                 # "file", "estimate", "stored", "user"
        self._first_arrival = None                  # s, measured in the traces (None: not yet)
        self._arrival_missing = NOT_MEASURED        # why there is no first arrival
        self._source_chosen = None                  # the source the user chose in the list
        self._channels = 0                          # the channels of the dataset's swath
        self._position_chosen = False
        self._span = None                           # (file length, From, To) offered, m
        self._span_typed = False                    # From or To typed by the user
        self._crs_chosen: QgsCoordinateReferenceSystem | None = None
        self._interval_chosen: str | None = None    # the reading of the interval the user chose
        self._several = self._array = False         # several files: a coordinate file beside each
        self._rule_problem = ""                     # why no coordinate file is found, "" if one is
        prj = QgsProject.instance().crs()
        self._default_crs = prj if prj.isValid() else QgsCoordinateReferenceSystem()
        self._build()
        self._busy = False
        self._sync()

    # -- building ----------------------------------------------------------------------------
    def _build(self) -> None:
        self.facts_label = note("radar_facts")
        self.interval_combo = QComboBox()
        self.interval_combo.setObjectName("interval_combo")
        self.interval_combo.setToolTip(INTERVAL_TIP)
        self.interval_combo.setAccessibleName("Sample interval")
        self.interval_combo.activated.connect(self._interval_picked)
        self.interval_note = note("interval_note")
        self.crs_note = _note_label("crs_note")
        self.velocity_edit = line_edit("velocity_edit", VELOCITY_TIP, self._velocity_typed)
        self.velocity_edit.setPlaceholderText("m/ns")
        self.dielectric_edit = line_edit("dielectric_edit", DIELECTRIC_TIP,
                                         self._dielectric_typed)
        self.velocity_note = _note_label("velocity_note")
        self.spacing_note = _note_label("spacing_note")
        self.datum_note = _note_label("datum_note")
        self.time_zero_edit = line_edit("time_zero_edit", TIME_ZERO_TIP, self._time_zero_typed)
        self.time_zero_edit.setPlaceholderText("ns")
        self.time_zero_combo = QComboBox()
        self.time_zero_combo.setObjectName("time_zero_combo")
        for value, text in SOURCES:
            self.time_zero_combo.addItem(text, value)
        self.time_zero_combo.setPlaceholderText("Not known")
        self.time_zero_combo.setAccessibleName("Source of time zero")
        self.time_zero_combo.activated.connect(self._source_picked)
        self.source_label = QLabel(SOURCE_LABEL)
        self.source_label.setBuddy(self.time_zero_combo)
        self.time_zero_note = _note_label("time_zero_note")
        self.all_channels_check = QCheckBox()
        self.all_channels_check.setObjectName("all_channels_check")
        self.all_channels_check.toggled.connect(lambda _on: self._edited())
        self.zero_combo = zero_combo("radar_zero_combo", ZEROS, self._edited)
        self.datum_edit = line_edit("datum_edit", "Height of time zero above sea level, in m",
                                    self._edited)
        self.smoothing_edit = line_edit("smoothing_edit", SMOOTHING_TIP, self._edited)
        self.smoothing_edit.setText(show(DEFAULT_SMOOTHING, 2))
        self.offset_spin = QgsDoubleSpinBox()
        self.offset_spin.setObjectName("lateral_offset_spin")
        self.offset_spin.setDecimals(2)
        self.offset_spin.setRange(-MAX_OFFSET, MAX_OFFSET)
        self.offset_spin.setSingleStep(0.01)
        self.offset_spin.setAccessibleName("Beside the line (m)")
        #: beside the spin box when the offset is measured, not typed (Dataset Info)
        self.offset_note = QLabel()
        self.offset_note.setObjectName("offset_note")
        self.offset_note.hide()
        self.offset_spin.setClearValue(0.0)
        self.offset_spin.setToolTip(OFFSET_TIP)
        self.offset_spin.valueChanged.connect(self._edited)
        group = QButtonGroup(self)
        self.by_file, self.by_spacing, self.by_table, self.by_gps = (
            QRadioButton(t) for t in ("Distance in the file", "Trace spacing", "A coordinate file",
                                      GPS_TEXT))
        self.by_gps.setToolTip(GPS_TIP)
        for r in (self.by_file, self.by_spacing, self.by_table, self.by_gps):
            group.addButton(r)
            r.toggled.connect(lambda on: on and self._edited())
            r.clicked.connect(self._position_clicked)
        self.by_file.setChecked(True)
        self.position_note = note("position_note")
        self.from_edit = line_edit("from_edit", FROM_TIP, self._span_edited)
        self.to_edit = line_edit("to_edit", TO_TIP, self._span_edited)
        self.length_label = note("length_label")
        self.direction_note = note("direction_note")
        self.fit_check = QCheckBox(FIT_TEXT)
        self.fit_check.setObjectName("fit_check")
        self.fit_check.setToolTip(FIT_TIP)
        self.fit_check.toggled.connect(lambda _on: self._edited())
        self.spacing_edit = line_edit("spacing_edit", "Distance between two traces along the line",
                                      self._edited)
        self.coords = CoordinateFile(self, "radar", self._trace_numbers, lambda: self.path,
                                     lambda: self._busy)
        self.coords.chosen.connect(self._table_chosen)
        self.coords.changed.connect(self._edited)
        self.rule_edit = line_edit("rule_edit", RULE_TIP, self._rule_edited)
        self.rule_edit.setPlaceholderText(RULE_PLACEHOLDER)
        self.rule_note = note("rule_note")
        self.crs_widget = QgsProjectionSelectionWidget()
        self.crs_widget.setObjectName("radar_crs")
        self.crs_widget.setToolTip("Coordinate reference system of the trace positions")
        self.crs_widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.crs_widget.crsChanged.connect(self._crs_edited)

        rows = (("facts", "", self.facts_label),
                ("interval", "Sample interval", row(self.interval_combo)),
                ("interval_note", "", self.interval_note),
                ("velocity", "Velocity (m/ns)",
                 row(self.velocity_edit, QLabel("Dielectric constant"), self.dielectric_edit)),
                ("velocity_note", "", self.velocity_note),
                ("time_zero", "Time zero (ns)",
                 row(self.time_zero_edit, self.source_label, self.time_zero_combo)),
                ("time_zero_all", "", self.all_channels_check),
                ("time_zero_note", "", self.time_zero_note),
                ("zero", "Time zero is", row(self.zero_combo)),
                ("datum", "Height of time zero (m)", row(self.datum_edit)),
                ("datum_note", "", self.datum_note),
                ("smoothing", "Smooth the ground over (m)", row(self.smoothing_edit)),
                ("offset", "Beside the line (m)", row(self.offset_spin, self.offset_note)),
                ("position", "Traces are placed by",
                 row(self.by_file, self.by_spacing, self.by_table, self.by_gps)),
                ("position_note", "", self.position_note),
                ("span", "From (m)", row(self.from_edit, QLabel("To (m)"), self.to_edit)),
                ("direction", "", self.direction_note),
                ("length", "", self.length_label),
                ("fit", "", self.fit_check),
                ("spacing", "Trace spacing (m)", row(self.spacing_edit)),
                ("spacing_note", "", self.spacing_note),
                ("table_file", "Coordinate file", self.coords.file),
                ("rule", "Each file's coordinate file", self.rule_edit),
                ("rule_note", "", self.rule_note),
                ("table_options", "", self.coords.options_box),
                ("columns", "", self.coords.columns_row),
                ("table_note", "", self.coords.note),
                ("crs", "CRS", self.crs_widget),
                ("crs_note", "", self.crs_note))
        grid = QGridLayout(self)
        grid.setColumnStretch(1, 1)
        self._rows: dict[str, tuple[QLabel, QWidget]] = {}
        for r, (name, text, widget) in enumerate(rows):
            label = QLabel(text)
            if name == "facts":
                grid.addWidget(widget, r, 0, 1, 2)
            else:
                grid.addWidget(label, r, 0)
                grid.addWidget(widget, r, 1)
            self._rows[name] = (label, widget)
        chain = (self.interval_combo, self.velocity_edit, self.dielectric_edit, self.time_zero_edit,
                 self.time_zero_combo, self.all_channels_check, self.zero_combo,
                 self.datum_edit, self.smoothing_edit, self.offset_spin, self.by_file, self.by_spacing,
                 self.by_table, self.by_gps, self.from_edit, self.to_edit, self.fit_check, self.spacing_edit,
                 self.coords.file, self.rule_edit, self.coords.number_combo, self.coords.easting_combo,
                 self.coords.northing_combo, self.crs_widget)
        for first, second in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, second)

    # -- in ------------------------------------------------------------------------------------
    def set_default_crs(self, crs: QgsCoordinateReferenceSystem) -> None:
        """The CRS offered for a coordinate file (normally the project's)."""
        self._default_crs = QgsCoordinateReferenceSystem(crs)
        self._preset_crs()

    def _preset_crs(self) -> None:
        was, self._busy = self._busy, True
        named = self._named_crs()
        self.crs_widget.setCrs(self._crs_chosen or (
            QgsCoordinateReferenceSystem(named) if named else self._default_crs))
        self._busy = was

    def _named_crs(self) -> str:
        """The CRS the file names for its own positions ("" when none)."""
        return (self.info.positions_crs or "") if self.info is not None else ""

    def _own_positions(self) -> bool:
        """Whether the file's positions are map positions in a CRS of their own (a SEG-Y
        radargram's trace headers), not WGS84 GPS fixes."""
        return self.info is not None and self.info.positions_crs is not None and \
            bool(self.info.positions.get("gps"))

    def set_info(self, info: RadarInfo, path: str | None = None) -> None:
        """Show what the header of ``path`` says. Another file starts afresh: its velocity
        (only from a dielectric the header states), its time zero (only when stated; else the
        estimate comes later, ``set_estimate``), its height and CRS; the user's choices of
        where time zero lies and how the traces are placed stay. Silent."""
        new_file = self.info is None or str(path or "") != self.path
        # the same file read with another sample interval: its times start afresh
        rescaled = not new_file and self.info is not None and \
            not math.isclose(self.info.step, info.step)
        self.info, self.path = info, str(path or "")
        self.coords.forget()
        self._busy = True
        try:
            self.facts_label.setText(self._facts())
            self._fill_interval(new_file)
            if rescaled:
                self._first_arrival, self._arrival_missing = None, NOT_MEASURED
                self._source_chosen = None
                self._fill_time_zero(info.time_zero, FROM_FILE)
                self._time_zero_from = "file" if info.time_zero is not None else None
            if new_file:
                self._crs_chosen = None
                self.datum_edit.clear()
                self.smoothing_edit.setText(show(DEFAULT_SMOOTHING, 2))
                self.spacing_edit.clear()
                self.offset_spin.setValue(0.0)      # each channel of an array has its own
                self.fit_check.setChecked(False)
                self._span, self._span_typed = None, False
                self._fill_velocity(info.velocity if info.dielectric else None,
                                    FROM_HEADER if info.dielectric else "")
                if info.dielectric:
                    self._velocity_from = "dielectric"
                    self._set_exact(self.dielectric_edit, _dielectric_text(info.dielectric),
                                    float(info.dielectric))
                self._first_arrival, self._arrival_missing = None, NOT_MEASURED
                if self._source_chosen == "first_arrival" and self._several:
                    self._fill_time_zero(None, "")  # all files: this one's comes with its read
                    self._time_zero_from = None
                else:
                    self._source_chosen = None
                    self._fill_time_zero(info.time_zero, FROM_FILE)
                    self._time_zero_from = "file" if info.time_zero is not None else None
            wheel = info.length is not None or info.trace_step is not None
            self.by_file.setEnabled(wheel)
            self.by_file.setToolTip("" if wheel else NO_WHEEL_TIP)
            gps = bool(info.positions.get("gps"))
            self.by_gps.setEnabled(gps)
            own = self._own_positions()
            self.by_gps.setText(OWN_TEXT if own else GPS_TEXT)
            self.by_gps.setToolTip(OWN_TIP.format(fields=info.positions_from) if own
                                   else GPS_TIP)
            if not gps and self.by_gps.isChecked():
                self.by_file.setChecked(True)
            if own and not self._position_chosen:   # nothing to set up: the file says where
                self.by_gps.setChecked(True)
            elif not wheel and self.by_file.isChecked():
                self.by_spacing.setChecked(True)
            elif wheel and not self._position_chosen:
                self.by_file.setChecked(True)
            self.by_file.setToolTip("" if wheel else (info.no_distance or NO_WHEEL_TIP))
            self._preset_crs()
            if self.coords.path_text():
                self.coords.read_columns(keep=True)
        finally:
            self._busy = False
        self._sync()

    def _fill_interval(self, new_file: bool) -> None:
        """The readings of the sample interval of a file that does not state its unit, the
        one used chosen; a new file forgets the reading the user chose for the last one."""
        combo, interval = self.interval_combo, self.info.interval if self.info else None
        if new_file:
            self._interval_chosen = None
        combo.clear()
        if interval is None:
            self.interval_note.setText("")
            return
        for unit, factor in INTERVAL_UNITS.items():
            combo.addItem(INTERVAL_ITEM.format(step=fmt_trim(interval.raw * factor / NS,
                                                             INTERVAL_DECIMALS),
                                               raw=fmt_trim(interval.raw, 3),
                                               words=INTERVAL_WORDS[unit]), unit)
        combo.setCurrentIndex(max(0, combo.findData(interval.unit)))
        stated = "" if interval.stated is None else \
            f"a sample interval of {fmt_trim(interval.stated / NS, INTERVAL_DECIMALS)} ns"
        self.interval_note.setText(INTERVAL_WHY[interval.why].format(
            raw=fmt_trim(interval.raw, 3), words=INTERVAL_WORDS[interval.unit],
            source=interval.source, stated=stated or "the time window",
            window=fmt_trim(self.info.window / NS, 1)))

    def interval_unit(self) -> str | None:
        """The reading of the sample interval the user chose (None: the file's proposal)."""
        return self._interval_chosen

    def _interval_picked(self, index: int) -> None:
        if self._busy:
            return
        unit = self.interval_combo.itemData(index)
        if self.info is not None and self.info.interval is not None and \
                unit == self.info.interval.unit:
            return
        self._interval_chosen = unit
        self._edited()

    def set_estimate(self, time_zero: float, clear: bool = True) -> None:
        """The first arrival measured in the samples (s): kept for the choice beside the
        field and for the line that says where it differs from the file's time zero; shown
        as time zero only when nothing else gives one (the file, stored options or the
        user's own number win). One that is not ``clear`` (no quiet stretch before it) is
        only that last resort: beside a time zero the file states it is not offered and
        not compared. Silent."""
        if time_zero is None or not math.isfinite(time_zero):
            return
        if not clear and self.info is not None and self.info.time_zero is not None:
            self.set_no_estimate(NOT_CLEAR)
            return
        self._first_arrival = float(time_zero)
        if self._time_zero_from is not None:
            self._sync()
            return
        self._busy = True
        try:
            self._fill_time_zero(float(time_zero), ESTIMATED)
            self._time_zero_from = "estimate"
        finally:
            self._busy = False
        self._sync()

    def set_no_estimate(self, why: str = NOT_MEASURABLE) -> None:
        """The first arrival cannot be measured, and ``why`` (the choice's tooltip). Silent."""
        self._first_arrival, self._arrival_missing = None, why
        self._sync()

    def set_channels(self, n: int) -> None:
        """The dataset is one of ``n`` channels of a swath: the choice of where time zero
        comes from is offered for all of them at once (fewer than 2: not offered). Silent."""
        self._channels = int(n)
        self.all_channels_check.setText(ALL_CHANNELS.format(n=self._channels))
        self._sync()

    def set_remembered_velocity(self, v_m_s) -> None:
        """Offer the velocity (m/s) the user gave the last radargram added, marked so, when
        the file states none and nothing is typed yet. Silent."""
        try:
            v = float(v_m_s)
        except (TypeError, ValueError):
            return
        if not (0 < v <= LIGHT) or self.velocity_edit.text().strip() or \
                (self.info is not None and self.info.dielectric):
            return
        self._busy = True
        try:
            self._fill_velocity(v, REMEMBERED_VELOCITY)
        finally:
            self._busy = False
        self._sync()

    def set_offset_measured(self, measured: bool) -> None:
        """The distance beside the line is measured from the file's own coordinates (a
        channel placed by them): shown, not typed, with a note saying so. Silent."""
        self.offset_spin.setReadOnly(measured)
        self.offset_spin.setButtonSymbols(
            QgsDoubleSpinBox.ButtonSymbols.NoButtons if measured
            else QgsDoubleSpinBox.ButtonSymbols.UpDownArrows)
        self.offset_spin.setShowClearButton(not measured)
        self.offset_spin.setToolTip(MEASURED_TIP if measured else OFFSET_TIP)
        self.offset_note.setText(MEASURED_NOTE if measured else "")
        self.offset_note.setVisible(measured)

    def offset_measured(self) -> bool:
        return self.offset_spin.isReadOnly()

    def all_channels(self) -> str | None:
        """The source ("file" or "first_arrival") to take for every channel of the swath,
        None when that is not asked for."""
        source = self.time_zero_from()
        on = self._channels > 1 and self.all_channels_check.isChecked()
        return source if on and source in ("file", "first_arrival") else None

    def first_arrival(self) -> float | None:
        """The first arrival measured in the traces (s), None while it is not known."""
        return self._first_arrival

    def source_chosen(self) -> str | None:
        """The source the user chose in the list ("file" or "first_arrival"), None while
        the list was not touched: what the other files chosen with this one follow."""
        return self._source_chosen

    def set_line_length(self, file_length: float | None, line_length: float | None) -> None:
        """A new line: From 0 and To its length (``set_span``). Silent."""
        self.set_span(file_length, 0.0, line_length)

    def set_span(self, file_length: float | None, start: float | None,
                 end: float | None) -> None:
        """The file's length and where the placement puts its first and last trace along the
        profile (m), offered in From and To while the user has not typed there; None when
        there is no line to fit to (the fields and the tick are then hidden and not given).
        Silent."""
        values = (file_length, start, end)
        ok = all(v is not None and math.isfinite(v) for v in values) and file_length > 0
        self._span = tuple(float(v) for v in values) if ok else None
        if self._span is not None and not self._span_typed:
            self._busy = True
            try:
                self._set_exact(self.from_edit, show(self._span[1], 2), self._span[1])
                self._set_exact(self.to_edit, show(self._span[2], 2), self._span[2])
            finally:
                self._busy = False
        self._sync()

    def set_options(self, options: dict) -> None:
        """Show stored options; keys that are missing keep what is shown. Silent."""
        o = options or {}
        self._busy = True
        try:
            if o.get("velocity") is not None:
                try:
                    v = float(o["velocity"])
                except (TypeError, ValueError):
                    v = None
                self._fill_velocity(v, "")
            if o.get("time_zero") is not None:
                try:
                    self._fill_time_zero(float(o["time_zero"]), "")
                    self._time_zero_from = {"file": "file", "first_arrival": "estimate",
                                            "user": "user"}.get(o.get("time_zero_from"),
                                                                "stored")
                except (TypeError, ValueError):
                    self.time_zero_edit.setText(str(o["time_zero"]))
            if o.get("zero") in ZEROS:
                self.zero_combo.setCurrentIndex(self.zero_combo.findData(o["zero"]))
            if o.get("datum") is not None:
                self.datum_edit.setText(show(float(o["datum"]), 3))
            if o.get("ground_smoothing") is not None:
                try:
                    self.smoothing_edit.setText(show(float(o["ground_smoothing"]), 2))
                except (TypeError, ValueError):
                    self.smoothing_edit.setText(str(o["ground_smoothing"]))
            if o.get("lateral_offset") is not None:
                try:
                    self.offset_spin.setValue(float(o["lateral_offset"]))
                except (TypeError, ValueError):
                    self.offset_spin.setValue(0.0)
            if not self.vertical_only:
                self._set_placement(o)
        finally:
            self._busy = False
        self._sync()

    def _set_placement(self, o: dict) -> None:
        position = o.get("position")
        if position == "file" and self.by_file.isEnabled():
            self.by_file.setChecked(True)
        elif position == "spacing":
            self.by_spacing.setChecked(True)
        elif position == "table":
            self.by_table.setChecked(True)
        elif position == "gps" and self.by_gps.isEnabled():
            self.by_gps.setChecked(True)
        self._position_chosen = self._position_chosen or position in (
            "file", "spacing", "table", "gps")
        if o.get("spacing") is not None:
            self.spacing_edit.setText(show(float(o["spacing"]), 3))
        if o.get("crs"):
            self._crs_chosen = QgsCoordinateReferenceSystem(str(o["crs"]))
            self._preset_crs()
        if o.get("positions_file"):
            self.coords.set_options(o)

    def set_several(self, several: bool, array: bool = False) -> None:
        """Several files are added together: a coordinate file is then named by a rule and
        found beside each file. ``array``: they are channels of array swaths, whose offset
        beside the line is each file's own (in the files table), not this box's. Silent."""
        if (several, array) != (self._several, self._array):
            self._several, self._array = several, array
            self.time_zero_edit.setPlaceholderText("ns, the first file's" if several else "ns")
            self._sync()

    def rule(self) -> str:
        """The rule that names each file's coordinate file ("" when none)."""
        return self.rule_edit.text().strip()

    def set_rule(self, rule: str) -> None:
        """Show ``rule`` (silent)."""
        self.rule_edit.setText(rule)

    def set_rule_state(self, note_text: str, found: bool, problem: str = "") -> None:
        """What the rule gives for the file shown ("LA040034.dt.gps.sav"), and ``problem``:
        why no coordinate file is found for it, "" when one is. Silent."""
        self.rule_note.setText(note_text)
        self._rule_problem = problem
        self._sync()

    def set_zero(self, zero: str) -> None:
        i = self.zero_combo.findData(zero)
        if i >= 0:
            self.zero_combo.setCurrentIndex(i)
        self._sync()

    def set_positions_file(self, path: str) -> None:
        """Use the coordinate file ``path`` (as if chosen): its layout and columns guessed."""
        self.coords.set_file(path)

    def _fill_velocity(self, v_m_s: float | None, why: str) -> None:
        """Both velocity fields from ``v_m_s`` (empty for None), with the note ``why``."""
        self._exact.pop(self.velocity_edit, None)
        self._exact.pop(self.dielectric_edit, None)
        self._velocity_from = "velocity"
        if v_m_s is None or not math.isfinite(v_m_s):
            self.velocity_edit.clear()
            self.dielectric_edit.clear()
        else:
            self._set_exact(self.velocity_edit, _velocity_text(v_m_s), v_m_s)
            if 0 < v_m_s <= LIGHT:
                self.dielectric_edit.setText(_dielectric_text((LIGHT / v_m_s) ** 2))
            else:
                self.dielectric_edit.clear()
        self.velocity_note.setText(why if v_m_s is not None else "")

    def _fill_time_zero(self, t: float | None, why: str) -> None:
        self._exact.pop(self.time_zero_edit, None)
        if t is None:
            self.time_zero_edit.clear()
            self.time_zero_note.setText("")
            return
        self._set_exact(self.time_zero_edit, show(t / NS, 2), t)
        self.time_zero_note.setText(why)

    def _set_exact(self, edit, text: str, value: float) -> None:
        """Show ``text`` in ``edit`` but keep ``value`` while the text is not changed (a
        rounded figure never moves a section)."""
        edit.setText(text)
        self._exact[edit] = (text, value)

    def _exact_or(self, edit, scale: float) -> float | None:
        held = self._exact.get(edit)
        if held is not None and held[0] == edit.text():
            return held[1]
        v = number(edit.text())
        return None if v is None else v * scale

    # -- out -----------------------------------------------------------------------------------
    def zero(self) -> str:
        return self.zero_combo.currentData()

    def position(self) -> str:
        if self.by_file.isChecked():
            return "file"
        if self.by_gps.isChecked():
            return "gps"
        return "table" if self.by_table.isChecked() else "spacing"

    def warnings(self) -> list[str]:
        """Nothing to warn about without stopping the radargram (the shape of ``SegyBox``)."""
        return []

    def position_warning(self) -> str:
        return ""

    def velocity(self) -> float | None:
        """The velocity (m/s) the fields give, None when it is missing or impossible."""
        if self._velocity_from == "dielectric":
            eps = self._exact_or(self.dielectric_edit, 1.0)
            return LIGHT / math.sqrt(eps) if eps is not None and eps >= 1 else None
        v = self._exact_or(self.velocity_edit, 1e9)
        return v if v is not None and 0 < v <= LIGHT * (1 + 1e-12) else None

    def time_zero(self) -> float | None:
        """Time zero (s) as typed, None when it is not a number."""
        return self._exact_or(self.time_zero_edit, NS)

    def time_zero_source(self) -> str | None:
        """Where the time zero shown comes from: "file", "estimate", "stored", "user", or
        None before there is one."""
        return self._time_zero_from

    def time_zero_from(self) -> str | None:
        """Where the time zero shown comes from, in the stored words: "file",
        "first_arrival" or "user"; for a stored time zero without a remembered source what
        its value amounts to (``source_of``), None when that cannot be told."""
        known = self._remembered_source()
        if known is not None:
            return known
        if self._time_zero_from != "stored" or self.info is None:
            return None
        return source_of(self.time_zero(), self.info.time_zero, self._first_arrival,
                         self.info.step)

    def _remembered_source(self) -> str | None:
        """The source to store with the dataset: one the file, the measurement or the user
        gave; never one that is only read off a stored value."""
        return {"file": "file", "estimate": "first_arrival",
                "user": "user"}.get(self._time_zero_from)

    def options(self) -> dict:
        """The reader options and the hanging (``velocity`` m/s, ``time_zero`` s and where
        it comes from, ``time_zero_from``, when that is known, ``zero``,
        ``datum``, ``lateral_offset`` in m when it is not 0); ``span`` (From, To in m) when
        the user typed them and ``fit_length`` when the file is to be fitted between them;
        only the keys that apply, and only values that can be read."""
        o: dict = {}
        if not self.vertical_only:
            o.update(self._placement_options())
        v = self.velocity()
        if v is not None:
            o["velocity"] = v
        t = self.time_zero()
        if t is not None:
            o["time_zero"] = t
            if self._remembered_source() is not None:
                o["time_zero_from"] = self._remembered_source()
        o["zero"] = self.zero()
        if o["zero"] != "ground":
            datum = number(self.datum_edit.text())
            if datum is not None:
                o["datum"] = datum
        else:
            smoothing = number(self.smoothing_edit.text())
            if smoothing is not None and smoothing >= 0:
                o["ground_smoothing"] = smoothing
        offset = round(self.offset_spin.value(), 2)
        if offset:
            o["lateral_offset"] = offset
        if self._fit_shown():
            span = self.span()
            if self._span_typed and span is not None:
                o["span"] = span
            if self.fit_check.isChecked():
                o["fit_length"] = True
        return o

    def span(self) -> tuple[float, float] | None:
        """(From, To) in m as shown (typed or offered), None when hidden or unreadable."""
        if not self._fit_shown():
            return None
        a, b = self._exact_or(self.from_edit, 1.0), self._exact_or(self.to_edit, 1.0)
        return None if a is None or b is None else (a, b)

    def _placement_options(self) -> dict:
        position = self.position()
        o: dict = {"position": position}
        if self.info is not None and self.info.interval is not None:
            o["interval_unit"] = self.info.interval.unit    # the reading used, always kept
        if position == "spacing":
            spacing = positive(self.spacing_edit.text())
            if spacing is not None:
                o["spacing"] = spacing
        elif position == "gps" and self._own_positions():
            crs = self.crs_widget.crs()
            if crs.isValid():
                o["crs"] = crs.authid() or "WKT:" + crs.toWkt()
        elif position == "table":
            o.update(self.coords.options())
            crs = self.crs_widget.crs()
            if crs.isValid():
                o["crs"] = crs.authid() or "WKT:" + crs.toWkt()
        return o

    def problems(self) -> list[str]:
        """What must be entered before the radargram can be read and hung."""
        return self.read_problems() + self.hang_problems() + self.span_problems()

    def span_problems(self) -> list[str]:
        """From and To, when shown: two numbers, and two points to fit between."""
        if not self._fit_shown():
            return []
        span = self.span()
        if span is None:
            return [NO_SPAN]
        if self.fit_check.isChecked() and abs(span[1] - span[0]) < SAME:
            return [SAME_POINTS]
        return []

    def read_problems(self) -> list[str]:
        """What the file cannot be read without: the trace positions."""
        if self.vertical_only:
            return []
        position = self.position()
        if position == "spacing":
            return [] if positive(self.spacing_edit.text()) is not None else [NO_SPACING]
        if position == "gps" and self._own_positions():
            return [] if self.crs_widget.crs().isValid() else [NO_CRS]
        if position == "table" and self._several:       # each file's row says its own
            return self.coords.problems() + ([] if self.crs_widget.crs().isValid() else
                                             [NO_CRS])
        if position == "table":
            out = self.coords.problems()
            return out + ([] if self.crs_widget.crs().isValid() else [NO_CRS])
        return []

    def hang_problems(self) -> list[str]:
        """What the radargram cannot be hung without: velocity, time zero, height."""
        out = self._velocity_problems()
        text = self.time_zero_edit.text().strip()
        t = self.time_zero()
        if not text:
            out.append(NO_TIME_ZERO)
        elif t is None:
            out.append(NOT_A_TIME_ZERO)
        elif self.info is not None:
            end = self.info.first + (max(1, self.info.n_samples) - 1) * self.info.step
            if t > end + 1e-6 * self.info.step:
                out.append(BEYOND_RECORD)
        if self.zero() != "ground" and number(self.datum_edit.text()) is None:
            out.append(NO_DATUM)
        if self.zero() == "ground":
            smoothing = number(self.smoothing_edit.text())
            if smoothing is None or smoothing < 0:
                out.append(BAD_SMOOTHING)
        return out

    def _velocity_problems(self) -> list[str]:
        if self._velocity_from == "dielectric":
            text, scale, edit = self.dielectric_edit.text(), 1.0, self.dielectric_edit
        else:
            text, scale, edit = self.velocity_edit.text(), 1e9, self.velocity_edit
        value = self._exact_or(edit, scale)
        if not text.strip() or value is None:
            return [NO_VELOCITY]
        if self._velocity_from == "dielectric":
            return [] if value >= 1 else [BAD_DIELECTRIC]
        return [] if 0 < value <= LIGHT * (1 + 1e-12) else [BAD_RADAR_VELOCITY]

    # -- texts ---------------------------------------------------------------------------------
    def _facts(self) -> str:
        i = self.info
        parts = [f"{fmt_count(i.n_traces)} traces × {fmt_count(i.n_samples)} samples",
                 f"{show(i.window / NS, 1)} ns"]
        if i.antenna:
            parts.append(i.antenna)
        if i.length is not None:
            parts.append(FACTS_LENGTH.format(length=show(i.length, 2)))
        return " · ".join(parts)

    def _length_text(self) -> str:
        span = self.span()
        if span is None:
            return ""
        file_length, line_length = self._span[0], abs(span[1] - span[0])
        if abs(line_length - file_length) < SAME:
            return SAME_LENGTH.format(file=show(file_length, 2))
        share = abs(line_length - file_length) / file_length * 100.0
        return LENGTH_TEXT.format(file=show(file_length, 2), line=show(line_length, 2),
                                  share=show(round(share, 1), 1),
                                  word="shorter" if line_length < file_length else "longer")

    def _fit_shown(self) -> bool:
        return not self.vertical_only and self.position() == "file" and self._span is not None

    # -- state ---------------------------------------------------------------------------------
    def _trace_numbers(self):
        return None if self.info is None else np.arange(1, self.info.n_traces + 1)

    def _velocity_typed(self) -> None:
        if self._busy:
            return
        held = self._exact.get(self.velocity_edit)
        if held is not None and held[0] == self.velocity_edit.text():
            return                                  # focus left the field, nothing typed
        self._exact.pop(self.velocity_edit, None)
        self._exact.pop(self.dielectric_edit, None)
        self._velocity_from = "velocity"
        v = number(self.velocity_edit.text())
        self.dielectric_edit.setText(_dielectric_text((C_M_PER_NS / v) ** 2)
                                     if v is not None and 0 < v <= C_M_PER_NS else "")
        self.velocity_note.setText("")
        self._edited()

    def _dielectric_typed(self) -> None:
        if self._busy:
            return
        held = self._exact.get(self.dielectric_edit)
        if held is not None and held[0] == self.dielectric_edit.text():
            return
        self._exact.pop(self.velocity_edit, None)
        self._exact.pop(self.dielectric_edit, None)
        self._velocity_from = "dielectric"
        eps = number(self.dielectric_edit.text())
        self.velocity_edit.setText(_velocity_text(LIGHT / math.sqrt(eps))
                                   if eps is not None and eps >= 1 else "")
        self.velocity_note.setText("")
        self._edited()

    def _time_zero_typed(self) -> None:
        if self._busy:
            return
        held = self._exact.get(self.time_zero_edit)
        if held is not None and held[0] == self.time_zero_edit.text():
            return
        self._exact.pop(self.time_zero_edit, None)
        self._time_zero_from = "user"
        self._edited()

    def _source_picked(self, index: int) -> None:
        """The user chose where time zero comes from: the file's value or the measured
        first arrival goes into the field; "Set by you" keeps the number as their own."""
        if self._busy:
            return
        source = self.time_zero_combo.itemData(index)
        self._busy = True
        try:
            if source == "file" and self.info is not None and self.info.time_zero is not None:
                self._fill_time_zero(self.info.time_zero, FROM_FILE)
                self._time_zero_from = self._source_chosen = "file"
            elif source == "first_arrival" and self._first_arrival is not None:
                self._fill_time_zero(self._first_arrival, ESTIMATED)
                self._time_zero_from, self._source_chosen = "estimate", "first_arrival"
            elif source == "user" and self.time_zero() is not None:
                self._time_zero_from = "user"
        finally:
            self._busy = False
        self._edited()

    def _sync_source(self) -> None:
        """The list beside time zero shows where the value comes from; a source that is
        not there cannot be chosen, and its tooltip says why."""
        combo = self.time_zero_combo
        file_ok = self.info is not None and self.info.time_zero is not None
        measured = self._first_arrival is not None
        states = {"file": (file_ok, "" if file_ok else NO_FILE_VALUE),
                  "first_arrival": (measured, "" if measured else self._arrival_missing),
                  "user": (True, OWN_TIP)}
        for i in range(combo.count()):
            on, tip = states[combo.itemData(i)]
            combo.model().item(i).setEnabled(on)
            combo.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
        source = self.time_zero_from()
        was = combo.blockSignals(True)
        combo.setCurrentIndex(combo.findData(source) if source else -1)
        combo.blockSignals(was)
        missing = [tip for on, tip in (states["file"], states["first_arrival"]) if not on]
        tip = SOURCE_TIP + ("\n" + SOURCE_ALL_FILES if self._several else "")
        combo.setToolTip(tip + "".join(f"\n{m}." for m in missing))
        own = source not in ("file", "first_arrival")
        self.all_channels_check.setEnabled(not own)
        self.all_channels_check.setToolTip(ALL_CHANNELS_OWN if own else ALL_CHANNELS_TIP)

    def _time_zero_line(self) -> str:
        """The line under time zero: where the file's value and the first arrival differ,
        both and what the difference is in depth; else, where a file is added, that the
        value shown is the file's or was estimated."""
        differs = difference_text(self.info.time_zero if self.info is not None else None,
                                  self._first_arrival, self.velocity())
        each = EACH_FILE if self._several and not self.vertical_only else ""
        if differs or self.vertical_only or not self.time_zero_edit.text().strip():
            return f"{each} {differs}".strip()
        how = {"file": FROM_FILE, "estimate": ESTIMATED}.get(self._time_zero_from, "")
        return f"{each} {how[:1].upper()}{how[1:]}{'.' if how else ''}".strip() if each else how

    def _span_edited(self) -> None:
        if self._busy:
            return
        if all(self._exact.get(e) is not None and self._exact[e][0] == e.text()
               for e in (self.from_edit, self.to_edit)):
            return                                  # focus left the field, nothing typed
        self._span_typed = True
        self._edited()

    def _crs_edited(self, *_args) -> None:
        if self._busy:
            return
        self._crs_chosen = QgsCoordinateReferenceSystem(self.crs_widget.crs())
        self._edited()

    def _rule_edited(self) -> None:
        if self._busy:
            return
        self.rule_changed.emit()
        self._edited()

    def _position_clicked(self, *_args) -> None:
        self._position_chosen = True

    def _table_chosen(self) -> None:
        self._busy = True
        try:
            self.by_table.setChecked(True)
            self._position_chosen = True
        finally:
            self._busy = False
        self._edited()

    def _edited(self, *_args) -> None:
        if self._busy:
            return
        self._sync()
        self.changed.emit()

    def _sync(self) -> None:
        place = not self.vertical_only
        position = self.position()
        no_wheel = self.info is not None and not self.by_file.isEnabled()
        gps_offered = self.info is not None and bool(self.info.positions.get("gps"))
        own = self._own_positions()
        offer = (OWN_NOTE.format(text=OWN_TEXT) if own else GPS_NOTE.format(text=GPS_TEXT)) \
            if place and gps_offered and position != "gps" else ""
        self.position_note.setText(
            offer if own else (self.info.no_distance or NO_WHEEL) if place and no_wheel
            else offer)
        own_crs = place and own and position == "gps"
        self.crs_note.setText((CRS_NAMED if self._named_crs() and self._crs_chosen is None
                               else CRS_ASKED if not self._named_crs() else "")
                              if own_crs else "")
        self._sync_source()
        self.time_zero_note.setText(self._time_zero_line())
        fit = self._fit_shown()
        self.length_label.setText(self._length_text() if fit else "")
        span = self.span() if fit else None
        self.direction_note.setText(AGAINST_NOTE if span is not None and span[1] < span[0]
                                    else "")
        interval = place and self.info is not None and self.info.interval is not None
        self._say_missing()
        shown = {
            "facts": place and bool(self.facts_label.text()),     # Dataset Info has its own
            "interval": interval, "interval_note": interval and bool(self.interval_note.text()),
            "velocity": True, "velocity_note": bool(self.velocity_note.text()),
            "time_zero": True, "time_zero_note": bool(self.time_zero_note.text()),
            "time_zero_all": self.vertical_only and self._channels > 1,
            "zero": True, "datum": self.zero() != "ground",
            "datum_note": self.zero() != "ground" and bool(self.datum_note.text()),
            "smoothing": self.zero() == "ground", "offset": not self._array,
            "position": place, "position_note": bool(self.position_note.text()),
            "span": fit, "length": fit and bool(self.length_label.text()),
            "direction": fit and bool(self.direction_note.text()),
            "fit": fit,
            "spacing": place and position == "spacing",
            "spacing_note": place and position == "spacing" and bool(self.spacing_note.text()),
            "table_file": place and position == "table" and not self._several,
            "rule": place and position == "table" and self._several,
            "rule_note": place and position == "table" and self._several
            and bool(self.rule_note.text()),
            "table_options": place and position == "table",
            "columns": place and position == "table",
            "table_note": place and position == "table",
            "crs": place and position == "table" or own_crs,
            "crs_note": (place and position == "table" or own_crs)
            and bool(self.crs_note.text())}
        for name, on in shown.items():
            label, widget = self._rows[name]
            label.setVisible(on and bool(label.text()))
            widget.setVisible(on)
        for w in (self.by_file, self.by_spacing, self.by_table):
            w.setVisible(place)
        self.by_gps.setVisible(place and gps_offered)
        text = self.coords.note_text(self.info.n_traces if self.info is not None else None) \
            if shown["table_note"] else ""
        # what the coordinate file still needs (several files: the rule's note says it)
        wanted = self.coords.problems() if shown["table_note"] and not text and not (
            self._several and not self.coords.path_text()) else []
        self.coords.note.setText(text or (wanted[0] if wanted else ""))
        self.coords.note.set_kind(WARNING if wanted and not text else None)
        self.coords.note.setVisible(bool(self.coords.note.text()))

    def _say_missing(self) -> None:
        """Under each field that is still missing or wrong, what to enter, as a warning
        (``MISSING_ROWS``); a field that is fine again shows its own note, or none."""
        missing: dict[str, str] = {}
        for text in self.problems():
            missing.setdefault(MISSING_ROWS.get(text, ""), text)
        for name in ("velocity_note", "time_zero_note", "datum_note", "spacing_note",
                     "crs_note"):
            label = getattr(self, name)
            if name in missing:
                label.setText(missing[name])
                label.set_kind(WARNING)
            elif label.kind() == WARNING:
                label.set_kind(None)
                if label.text() in MISSING_ROWS:    # not a note given since (a "why")
                    label.setText("")
