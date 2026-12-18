"""Import Soundings…: the files (their format in the user's words, or why one is not read; a
table's columns assigned by hand), the method, where the positions come from (the files, or a
point layer matched by name, correctable per sounding), the ground elevation, whether to add
to an existing entry, and a profile per line. What is left out, positions that do not fit
their coordinate system and soundings far from every profile are said before Import is
pressed; the import itself is ``soundings_import.run_import``."""
from __future__ import annotations

from pathlib import Path

from qgis.core import (QgsCoordinateReferenceSystem, QgsFieldProxyModel,
                       QgsMapLayerProxyModel, QgsWkbTypes)
from qgis.gui import QgsFieldComboBox, QgsMapLayerComboBox, QgsProjectionSelectionWidget
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QPointF, QRect, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QFontMetricsF, QPalette, QStandardItem, QStandardItemModel
from qgis.PyQt.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox,
                                 QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                                 QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                                 QListView, QListWidget, QPlainTextEdit, QPushButton,
                                 QRadioButton, QScrollArea, QSizePolicy, QStyle,
                                 QStyledItemDelegate, QStyleOptionComboBox,
                                 QStyleOptionViewItem, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import soundings as sounding_core
from ..core.numbers import fmt, fmt_count
from . import soundings_import as imp
from .dialog_size import MAX_HEIGHT
from .focus_order import set_reading_order
from .help import add_help_button
from .notes import WARNING, NoteLabel

NO_FILES_TIP = "Add the files with the soundings first"
NO_METHOD_TIP = "Choose the method of the soundings: TEM or VES"
NO_CRS_TIP = "Choose the coordinate system of the positions: the files do not name one"
NO_POSITION_TIP = "No sounding has a position yet: choose where the positions come from"
NO_XY_TIP = "The files hold no positions: take them from a point layer"
NO_FILE_HEIGHTS_TIP = "The files hold no ground elevations"
NO_LAYER_HEIGHTS_TIP = "Take the positions from a layer and choose its elevation field first"
METHOD_HINT = "Choose or type…"
#: a file line's parts (name, " – format", ": not read — why"), for ``FileLineDelegate``
PARTS_ROLE = Qt.ItemDataRole.UserRole + 1
LINE_PAD = 3                    # px around a file line's text
MATCHED = "Matched"
UNMATCHED = "No point: left out"
AMBIGUOUS = "Several points fit: choose one"
CHOOSE_POINT = "Choose a point…"
ELEVATION_NONE = "None (elevation model, or the section's ground line)"
ELEVATIONS = (("From the files", "file"), ("From the layer's field", "layer"),
              (ELEVATION_NONE, "none"))
ASSIGN_TIP = "Say which columns of the table hold the soundings' layers"
ASSIGN_NONE_TIP = "No file here can be read as a table"
MAX_WIDTH = 1000
MIN_WIDTH = 860             # long file names and the match table side by side
PREVIEW_ROWS = 5
#: the table reader's options in the user's words, per layout
COLUMN_WORDS = {"id": "Sounding", "name": "Sounding", "value": "Resistivity",
                "thickness": "Thickness", "top": "Top depth", "bottom": "Bottom depth",
                "x": "Easting", "y": "Northing", "elevation": "Ground elevation",
                "doi": "Depth of investigation (DOI)", "first_value": "First resistivity",
                "first_thickness": "First thickness", "first_top": "First top depth"}
NOT_USED = "(none)"
#: the repeats' tick boxes: (several, one)
REPEAT_STORED = ("Leave out {n} soundings that are already in the project",
                 "Leave out 1 sounding that is already in the project")
REPEAT_TWICE = ("Leave out {n} soundings that come twice in these files",
                "Leave out 1 sounding that comes twice in these files")
#: ... when some are only nearly the same as the other sounding (unticked at first)
NEAR_STORED = ("Leave out {n} soundings nearly the same as ones in the project",
               "Leave out 1 sounding nearly the same as one in the project")
NEAR_TWICE = ("Leave out {n} soundings nearly the same as others in these files",
              "Leave out 1 sounding nearly the same as another in these files")
_REPEATS_NAMED = 3


def repeat_tip(names: list[str], exact: bool = True) -> str:
    """"V1, V2, V3 and 2 more: the same position within 1 cm and the same layers as another
    sounding. Untick to import them as well." (not ``exact``: some only nearly the same,
    "…: the same position within 1 cm and layers within 1 % of another sounding. Tick to
    leave them out.")"""
    shown = ", ".join(names[:_REPEATS_NAMED])
    more = len(names) - _REPEATS_NAMED
    if more > 0:
        shown += f" and {fmt_count(more)} more"
    them = "it" if len(names) == 1 else "them"
    if not exact:
        return f"{shown}: {imp.NEAR_WORDS} of another sounding. Tick to leave {them} out."
    return f"{shown}: {imp.SAME_WORDS} as another sounding. Untick to import {them} as well."


def point_text(name: str, place) -> str:
    """A point of a repeated name told apart by its coordinates, to the metre:
    "SEV 4 – 640185 / 5650035"."""
    if place is None:
        return f"{name} – no position"
    return f"{name} – {fmt(place[0], 0)} / {fmt(place[1], 0)}"


def _crs_text(crs: QgsCoordinateReferenceSystem) -> str:
    if not crs.isValid():
        return ""
    return crs.authid() or "WKT:" + crs.toWkt()


def _method_code(text: str) -> str:
    text = (text or "").strip()
    return {label.casefold(): code for label, code in sounding_core.METHODS}.get(
        text.casefold(), text)


class SoundingColumnsDialog(QDialog):
    """Which columns of a table of soundings are what (the table reader's options), proposed
    from the column names, with the table's first rows below."""

    def __init__(self, path, options: dict | None = None, parent=None):
        from ..readers.sounding_table import LAYOUTS, OPTION_KEYS, guess_table, table_preview
        from .table_widgets import PreviewTable
        super().__init__(parent)
        self.setWindowTitle("Assign Columns")
        names, rows, decimal = table_preview(path, PREVIEW_ROWS)
        self._names, self._rows, self._decimal = names, rows, decimal
        start = dict(options or guess_table(path))
        self.per_layer = QRadioButton("One row per layer")
        self.per_sounding = QRadioButton("One row per sounding")
        group = QButtonGroup(self)
        for radio in (self.per_layer, self.per_sounding):
            group.addButton(radio)
        (self.per_sounding if start.get("layout") == "per_sounding" else
         self.per_layer).setChecked(True)
        self.form = QFormLayout()
        radios = QHBoxLayout()
        radios.addWidget(self.per_layer)
        radios.addWidget(self.per_sounding)
        radios.addStretch(1)
        self.form.addRow("Layout", radios)
        self.combos: dict[tuple[str, str], QComboBox] = {}
        for layout in LAYOUTS:
            for key in OPTION_KEYS[layout]:
                combo = QComboBox()
                combo.addItem(NOT_USED, None)
                for n in names:
                    combo.addItem(n, n)
                if start.get("layout", "per_layer") == layout:
                    combo.setCurrentIndex(max(0, combo.findData(start.get(key))))
                combo.currentIndexChanged.connect(lambda _i: self._show_rows())
                self.combos[(layout, key)] = combo
                self.form.addRow(COLUMN_WORDS[key], combo)
        hint = QLabel(f"Proposed from the column names of {Path(path).name}. Change any of "
                      "them.")
        hint.setWordWrap(True)
        self.preview = PreviewTable()
        self.preview.setObjectName("columns_preview")
        self.preview.verticalHeader().setVisible(False)
        self.preview.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 6)
        self.preview.setMaximumHeight(170)
        preview_box = QGroupBox("First Rows")
        QVBoxLayout(preview_box).addWidget(self.preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(self.form)
        layout.addWidget(preview_box, 1)
        layout.addWidget(buttons)
        self.per_layer.toggled.connect(lambda _on: self._sync())
        self._sync()
        set_reading_order(self)
        self.setMinimumWidth(520)                   # the first rows readable beside the names

    def layout_name(self) -> str:
        return "per_sounding" if self.per_sounding.isChecked() else "per_layer"

    def _sync(self) -> None:
        for (layout, _key), combo in self.combos.items():
            self.form.setRowVisible(combo, layout == self.layout_name())
        self._show_rows()

    def _show_rows(self) -> None:
        """The first rows, each column headed by its name and what it was assigned."""
        from ..readers.texttable import TextTable
        roles = {}
        for (layout, key), combo in self.combos.items():
            if layout == self.layout_name() and combo.currentData() in self._names:
                roles[self._names.index(combo.currentData())] = COLUMN_WORDS[key]
        table = TextTable(self._names, self._rows, list(range(1, len(self._rows) + 1)),
                          self._decimal)
        self.preview.show(table, roles, PREVIEW_ROWS)

    def options(self) -> dict:
        chosen = self.layout_name()
        out = {"layout": chosen, "delimiter": None}
        out.update({key: combo.currentData() for (layout, key), combo in self.combos.items()
                    if layout == chosen})
        return out


def _wrapped(fm, text: str, width: float) -> list[str]:
    """``text`` in lines no wider than ``width``, broken between words (a word wider than a
    line is cut at its end)."""
    rows: list[str] = []
    for word in text.split(" "):
        if rows and fm.horizontalAdvance(f"{rows[-1]} {word}") <= width:
            rows[-1] = f"{rows[-1]} {word}"
        else:
            rows.append(fm.elidedText(word, Qt.TextElideMode.ElideRight, width)
                        if fm.horizontalAdvance(word) > width else word)
    return rows


def file_line_rows(fm, width: float, name: str, words: str, tail: str) -> list[str]:
    """A file line in rows ``width`` wide: as it is when it fits; else the name cut in the
    middle, never the format (``words``) or why it is not read (``tail``): that goes on in
    the rows below when the name would keep fewer than a few letters beside it."""
    full = name + words + tail
    if fm.horizontalAdvance(full) <= width:
        return [full]
    least = fm.horizontalAdvance(name[:4] + "…" + name[-4:])
    one_line = not tail or width - fm.horizontalAdvance(words + tail) >= least
    rest = words + tail if one_line else words + ":"
    room = max(0.0, width - fm.horizontalAdvance(rest))
    first = fm.elidedText(name, Qt.TextElideMode.ElideMiddle, room) + rest
    return [first] if one_line else [first] + _wrapped(fm, tail[2:], width)


class FileLineDelegate(QStyledItemDelegate):
    """Draws the import dialog's file lines by ``file_line_rows``: the name cut in the
    middle, the format and a refused file's reason always whole (the reason on a second
    line when it is long). The full line is the item's tooltip."""

    def __init__(self, view):
        super().__init__(view)
        self._view = view

    def _rows(self, option, index) -> list[str]:
        parts = index.data(PARTS_ROLE)
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        if not parts:
            return [text]
        width = max(1.0, self._view.viewport().width() - 2.0 * LINE_PAD)
        return file_line_rows(QFontMetricsF(option.font), width, *parts)

    def sizeHint(self, option, index) -> QSize:
        rows = self._rows(option, index)
        height = QFontMetricsF(option.font).lineSpacing() * len(rows) + 2 * LINE_PAD
        return QSize(max(1, self._view.viewport().width()), int(height + 0.999))

    def paint(self, painter, option, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        rows = self._rows(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        colour = (opt.palette.color(QPalette.ColorRole.HighlightedText) if selected
                  else brush.color() if brush is not None
                  else opt.palette.color(QPalette.ColorRole.Text))
        fm = QFontMetricsF(opt.font)
        painter.save()
        painter.setFont(opt.font)
        painter.setPen(colour)
        y = opt.rect.top() + LINE_PAD + fm.ascent()
        for row in rows:
            painter.drawText(QPointF(opt.rect.left() + LINE_PAD, y), row)
            y += fm.lineSpacing()
        painter.restore()


#: the feature id of the point chosen for a row (None: "Choose a point…"), in the Point cell
FID_ROLE = Qt.ItemDataRole.UserRole


class PointChoiceDelegate(QStyledItemDelegate):
    """The match table's Point cells: drawn as a combo box showing the chosen point; a combo
    over the points of the layer opens only in the cell being edited. Every row's combo shares
    one model, so the table costs one row per sounding instead of a combo of every point per
    sounding."""

    def __init__(self, table, model):
        super().__init__(table)
        self._table, self._model = table, model
        self._width = 0                         # the widest point's text, px (``set_width``)
        self.popup_next = False                 # a click opened the editor: drop it down

    def set_width(self, width: int) -> None:
        self._width = width

    def _combo_option(self, option, index) -> QStyleOptionComboBox:
        opt = QStyleOptionComboBox()
        opt.initFrom(self._table)
        opt.rect = option.rect
        opt.state = option.state | QStyle.StateFlag.State_Enabled
        opt.state &= ~QStyle.StateFlag.State_Selected
        opt.editable = False
        opt.frame = True
        opt.currentText = index.data(Qt.ItemDataRole.DisplayRole) or ""
        return opt

    def paint(self, painter, option, index) -> None:
        opt = self._combo_option(option, index)
        style = self._table.style()
        style.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt, painter, self._table)
        style.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, opt, painter, self._table)

    def sizeHint(self, option, index) -> QSize:
        opt = self._combo_option(option, index)
        fm = option.fontMetrics
        text = max(self._width, fm.horizontalAdvance(opt.currentText))
        return self._table.style().sizeFromContents(
            QStyle.ContentsType.CT_ComboBox, opt, QSize(text, fm.height()), self._table)

    def createEditor(self, parent, option, index):
        combo = QComboBox(parent)
        combo.setModel(self._model)
        # a choice counts at once (the status follows), as in a combo of its own
        combo.currentIndexChanged.connect(lambda _i, c=combo: self.commitData.emit(c))
        combo.activated.connect(lambda _i, c=combo: self._chosen(c))
        if self.popup_next:
            self.popup_next = False
            QTimer.singleShot(0, lambda: None if sip.isdeleted(combo) else combo.showPopup())
        return combo

    def _chosen(self, combo) -> None:
        self.commitData.emit(combo)
        self.closeEditor.emit(combo, QStyledItemDelegate.EndEditHint.NoHint)

    def setEditorData(self, editor, index) -> None:
        editor.blockSignals(True)
        editor.setCurrentIndex(max(0, editor.findData(index.data(FID_ROLE))))
        editor.blockSignals(False)

    def setModelData(self, editor, model, index) -> None:
        fid = editor.currentData()
        if fid == index.data(FID_ROLE) and editor.currentText() == index.data():
            return
        model.setItemData(index, {Qt.ItemDataRole.DisplayRole: editor.currentText(),
                                  FID_ROLE: fid})

    def updateEditorGeometry(self, editor, option, index) -> None:
        editor.setGeometry(option.rect)


class SoundingsImportDialog(QDialog):
    _NAME, _POINT, _STATUS = range(3)

    def __init__(self, project, store, files, entries, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import Soundings")
        self.project, self.store, self.entries = project, store, list(entries)
        self.files = [Path(p) for p in files]
        self.table_options: dict = {}
        self.read: imp.FilesRead | None = None
        self.read_error = ""
        self._names: list[str] = []
        self._ambiguous: set[str] = set()
        self._places: dict = {}
        self._point_rows: dict = {}             # feature id -> its row of ``point_model``
        #: the match table is filled only while positions come from a layer (where it is
        #: shown): on a survey of tens of thousands of soundings filling it took seconds
        self._matches_stale = True
        self._far_key, self._far = None, None
        self._repeat_key, self._repeat = None, []
        self._busy = True                      # no state updates while building

        page = QWidget()
        columns = QHBoxLayout(page)
        columns.addLayout(self._left(), 1)
        columns.addWidget(self._positions_box(), 1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setWidget(page)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText("Import")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        add_help_button(self.buttons, "soundings")
        layout = QVBoxLayout(self)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.summary)
        layout.addWidget(self.buttons)
        self._reread(first=True)
        screen = self.screen()
        if screen is not None:
            self.fit_screen(screen.availableGeometry())
        set_reading_order(self)                 # the first field has the focus

    # -- building ----------------------------------------------------------------------------
    def _left(self) -> QVBoxLayout:
        files_box = QGroupBox("Files")
        self.file_list = QListWidget()
        self.file_list.setMinimumHeight(70)
        self.file_list.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        # the name cut in the middle, never the format or the reason (full line: tooltip)
        self.file_list.setItemDelegate(FileLineDelegate(self.file_list))
        self.file_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.file_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.file_list.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        add, remove = QPushButton("Add…"), QPushButton("Remove")
        add.setToolTip("Add more result files")
        add.clicked.connect(self._add_files)
        remove.clicked.connect(self._remove_file)
        self.assign_button = QPushButton("Assign Columns…")
        self.assign_button.clicked.connect(self._assign_columns)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(self.assign_button)
        row.addStretch(1)
        row.addWidget(remove)
        box = QVBoxLayout(files_box)
        box.addWidget(self.file_list, 1)
        box.addLayout(row)

        self.method_combo = QComboBox()
        self.method_combo.setEditable(True)
        self.method_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.method_combo.addItem("", "")
        for label, code in sounding_core.METHODS:
            self.method_combo.addItem(label, code)
        self.method_combo.lineEdit().setPlaceholderText(METHOD_HINT)
        self.method_combo.setToolTip("TEM, VES or a method of your own; set from the file "
                                     "where it says")
        self.elevation_combo = QComboBox()
        for text, value in ELEVATIONS:
            self.elevation_combo.addItem(text, value)
        self.elevation_combo.setToolTip("Where the soundings' ground elevation comes from; "
                                        "without one the elevation model or the section's "
                                        "ground line gives it")
        self.add_to_combo = QComboBox()
        self.add_to_combo.setToolTip("A new entry, or add to an imported entry of the same "
                                     "method")
        self.lines_check = QCheckBox("Make a profile for each line in the files")
        self.lines_check.setToolTip("For each line, a profile through its soundings in their "
                                    "order along it; the elevations chosen under Ground "
                                    "elevation become its heights (none: no heights)")
        # repeats are the user's choice: shown only when the files hold some
        self.stored_check = QCheckBox()
        self.twice_check = QCheckBox()
        for check in (self.stored_check, self.twice_check):
            check.setChecked(True)
            check.setVisible(False)
        form = QFormLayout()
        form.addRow("Method", self.method_combo)
        form.addRow("Ground elevation", self.elevation_combo)
        form.addRow("Add to", self.add_to_combo)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(90)
        self.notes.setToolTip("Files and soundings that will be left out, and why")
        left = QVBoxLayout()
        left.addWidget(files_box, 1)
        left.addLayout(form)
        left.addWidget(self.lines_check)
        left.addWidget(self.stored_check)
        left.addWidget(self.twice_check)
        left.addWidget(self.notes)
        self.method_combo.currentIndexChanged.connect(lambda _i: self._method_changed())
        self.method_combo.editTextChanged.connect(lambda _t: self._method_changed())
        self.elevation_combo.currentIndexChanged.connect(lambda _i: self._sync())
        self.add_to_combo.currentIndexChanged.connect(lambda _i: self._sync())
        self.lines_check.toggled.connect(lambda _on: self._sync())
        self.stored_check.toggled.connect(lambda _on: self._sync())
        self.twice_check.toggled.connect(lambda _on: self._sync())
        return left

    def _positions_box(self) -> QGroupBox:
        box = QGroupBox("Positions")
        self.from_files = QRadioButton("From the files")
        self.from_layer = QRadioButton("From a layer")
        group = QButtonGroup(self)
        group.addButton(self.from_files)
        group.addButton(self.from_layer)
        self.file_crs_label = QLabel()
        self.file_crs_label.setWordWrap(True)
        self.crs_widget = QgsProjectionSelectionWidget()
        self.crs_widget.setToolTip("The coordinate system of the positions in the files")
        self.crs_widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.layer_combo = QgsMapLayerComboBox()
        self.layer_combo.setFilters(QgsMapLayerProxyModel.Filter.PointLayer)
        self.layer_combo.setProject(self.project)
        self.layer_combo.setAllowEmptyLayer(True)
        self.layer_combo.setExceptedLayerList(self._not_points())
        self.layer_combo.setLayer(None)
        self.layer_combo.setToolTip("A point layer with one point per sounding")
        self.name_combo = QgsFieldComboBox()
        self.name_combo.setToolTip("The field whose values are the soundings' names")
        self.height_combo = QgsFieldComboBox()
        self.height_combo.setFilters(QgsFieldProxyModel.Filter.Numeric)
        self.height_combo.setAllowEmptyFieldName(True)
        self.height_combo.setToolTip("Optional: the ground elevation of each point")
        self.match_table = QTableWidget(0, 3)
        self.match_table.setHorizontalHeaderLabels(["Sounding", "Point", "Status"])
        self.match_table.verticalHeader().setVisible(False)
        header = self.match_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.match_table.setMinimumHeight(110)
        # the points to choose from: one model for every row's combo
        self.point_model = QStandardItemModel(self)
        self._point_delegate = PointChoiceDelegate(self.match_table, self.point_model)
        self.match_table.setItemDelegateForColumn(self._POINT, self._point_delegate)
        self.match_table.pressed.connect(self._point_pressed)
        self.match_table.itemChanged.connect(self._match_changed)
        self.layer_form = QWidget()
        form = QFormLayout(self.layer_form)
        form.setContentsMargins(20, 0, 0, 0)
        form.addRow("Point layer", self.layer_combo)
        form.addRow("Name field", self.name_combo)
        form.addRow("Elevation field", self.height_combo)
        form.addRow(self.match_table)
        self.where_label = NoteLabel(kind=WARNING)
        self.where_label.setObjectName("where_label")
        self.where_label.setWordWrap(True)
        self.where_text = ""
        lay = QVBoxLayout(box)
        lay.addWidget(self.from_files)
        files_row = QVBoxLayout()
        files_row.setContentsMargins(20, 0, 0, 0)
        files_row.addWidget(self.file_crs_label)
        files_row.addWidget(self.crs_widget)
        lay.addLayout(files_row)
        lay.addWidget(self.from_layer)
        lay.addWidget(self.layer_form, 10)
        lay.addWidget(self.where_label)
        lay.addStretch(1)                       # the radios stay on top while it is hidden
        self.from_files.setChecked(True)
        self.from_files.toggled.connect(lambda _on: self._positions_changed())
        self.crs_widget.crsChanged.connect(lambda _c: self._sync())
        self.layer_combo.layerChanged.connect(self._layer_changed)
        self.name_combo.fieldChanged.connect(lambda _f: self._fill_matches())
        self.height_combo.fieldChanged.connect(self._height_field_changed)
        return box

    def fit_screen(self, available: QRect) -> None:
        """Open at the content's size, at most 580 px tall, 1000 px wide and the screen."""
        page = self.scroll.widget()
        page.layout().activate()
        margins = self.layout().contentsMargins()
        extra = (self.summary.sizeHint().height() + self.buttons.sizeHint().height()
                 + 2 * self.layout().spacing() + margins.top() + margins.bottom())
        want = page.sizeHint() + QSize(margins.left() + margins.right()
                                       + self.scroll.verticalScrollBar().sizeHint().width(),
                                       extra)
        self.resize(min(max(want.width(), MIN_WIDTH), MAX_WIDTH, available.width() - 40),
                    min(want.height(), MAX_HEIGHT, available.height() - 80))

    # -- files -------------------------------------------------------------------------------
    def _add_files(self) -> None:
        from .soundings_tab import FILE_FILTER
        paths, _f = QFileDialog.getOpenFileNames(self, "Sounding Files", "", FILE_FILTER)
        known = {p.resolve() for p in self.files}
        self.files += [Path(p) for p in paths if Path(p).resolve() not in known]
        if paths:
            self._reread()

    def _remove_file(self) -> None:
        row = self.file_list.currentRow()
        if 0 <= row < len(self.files):
            del self.files[row]
            self._reread()

    def _table_files(self) -> list[Path]:
        """The files that can only be read as a table whose columns are assigned."""
        from ..readers.sounding_table import table_problem
        return [p for p in self.files if not imp.detect_soundings(p) and table_problem(p) is None]

    def _assign_columns(self) -> None:
        tables = self._table_files()
        if not tables:
            return
        try:
            dialog = SoundingColumnsDialog(tables[0], self.table_options or None, self)
        except (OSError, ValueError) as exc:
            self.notes.setPlainText(str(exc))
            self.notes.setVisible(True)
            return
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.table_options = dialog.options()
            self._reread()
        dialog.deleteLater()

    def _reread(self, first: bool = False) -> None:
        had_xy = self.from_files.isEnabled() and self.read is not None
        try:
            got = imp.read_all(self.files, None, self.table_options, strict=False)
            if got.soundings:
                self.read, self.read_error = got, ""
            else:
                self.read = None
                self.read_error = "; ".join(m for _n, m in got.refused) or "No sounding was found."
        except ValueError as exc:
            got, self.read, self.read_error = None, None, str(exc)
        refused = dict(got.refused) if got is not None else {}
        ready = bool(self.table_options)
        self.file_list.clear()
        for path in self.files:
            name, words, tail, readable = imp.file_parts(path, refused, ready)
            text = name + words + tail
            self.file_list.addItem(text)
            item = self.file_list.item(self.file_list.count() - 1)
            item.setToolTip(text)
            item.setData(PARTS_ROLE, (name, words, tail))
            if not readable:
                item.setForeground(self.palette().color(self.palette().ColorGroup.Disabled,
                                                        self.palette().ColorRole.Text))
        tables = bool(self._table_files())
        self.assign_button.setEnabled(tables)
        self.assign_button.setToolTip(ASSIGN_TIP if tables else ASSIGN_NONE_TIP)
        got = self.read
        self._busy = True
        try:
            if got is not None and (first or not self.method()):
                self.method_combo.setCurrentIndex(max(0, self.method_combo.findData(got.method)))
            has_xy = got is not None and any(s.x is not None and s.y is not None
                                             for s in got.soundings)
            self.from_files.setEnabled(has_xy)
            self.from_files.setToolTip("" if has_xy else NO_XY_TIP)
            if not has_xy:
                self.from_layer.setChecked(True)
            elif first or (not had_xy and not self._layer_matched()):
                self.from_files.setChecked(True)   # e.g. once a table's columns give them
            named = got.crs if got is not None else ""
            if named:
                crs = QgsCoordinateReferenceSystem(named)
                self.file_crs_label.setText(f"Coordinates in {crs.userFriendlyIdentifier()}")
            else:
                self.file_crs_label.setText("The files name no coordinate system: choose it")
            self.crs_widget.setVisible(has_xy and not named)
            self.file_crs_label.setVisible(has_xy)
            has_lines = got is not None and any((s.line or "").strip() for s in got.soundings)
            self.lines_check.setVisible(has_lines)
            has_heights = got is not None and any(s.elevation is not None
                                                  for s in got.soundings)
            self.elevation_combo.model().item(0).setEnabled(has_heights)
            self.elevation_combo.setItemData(0, "" if has_heights else NO_FILE_HEIGHTS_TIP,
                                             Qt.ItemDataRole.ToolTipRole)
            if first or (not has_heights and self.elevation_combo.currentData() == "file"):
                self.elevation_combo.setCurrentIndex(0 if has_heights else 2)
            if first and not has_xy:
                self._preselect_layer()
        finally:
            self._busy = False
        self._names = list(dict.fromkeys(s.name for s in (got.soundings if got else [])))
        self._fill_add_to()
        self._fill_matches()

    def _preselect_layer(self) -> None:
        """The project's only point layer, when it has exactly one."""
        own = {lyr.id() for lyr in self._not_points()}
        points = [lyr for lyr in self.project.mapLayers().values()
                  if lyr.id() not in own and hasattr(lyr, "geometryType")
                  and lyr.geometryType() == QgsWkbTypes.GeometryType.PointGeometry]
        if len(points) == 1:
            self.layer_combo.setLayer(points[0])            # its fields follow (layerChanged)

    def _not_points(self) -> list:
        """The plugin's own point layers (stations, imported soundings): never positions."""
        from ..section.crossing_lines import own_layer_ids
        ids = imp.sounding_table_ids(self.store, self.project)
        if self.store is not None:
            ids |= own_layer_ids(self.store, self.project)
        return [lyr for lyr in (self.project.mapLayer(i) for i in ids) if lyr is not None]

    # -- positions from a layer --------------------------------------------------------------
    def _layer_changed(self, layer) -> None:
        self.name_combo.setLayer(layer)
        self.height_combo.setLayer(layer)
        if layer is not None:
            from ..core.soundings import plain_name
            fields = layer.fields().names()
            guess = next((f for f in fields if plain_name(f) in ("name", "site", "station",
                                                                 "id")), fields[0] if fields
                         else "")
            self.name_combo.setField(guess)
            self.height_combo.setField(next((f for f in fields if plain_name(f) in (
                "elevation", "z", "height", "elev")), ""))
        self._fill_matches()

    def _height_field_changed(self, name: str) -> None:
        """A chosen elevation field is what the elevations come from (the user can still
        choose otherwise below)."""
        if self._busy:
            return
        self._sync()
        if name:
            self.elevation_combo.setCurrentIndex(self.elevation_combo.findData("layer"))

    def _positions_changed(self) -> None:
        if self._busy:
            return
        if self.from_layer.isChecked() and self._matches_stale:
            self._fill_matches()                # also brings the rest up to date
        else:
            self._sync()

    def _fill_matches(self, now: bool = False) -> None:
        """The match table for the chosen point layer and name field; while the positions
        come from the files it is only marked to be filled once they come from a layer
        (``now``: filled anyway)."""
        if not now and not self.from_layer.isChecked():
            self._matches_stale = True
            self._sync()
            return
        self._matches_stale = False
        layer = self.layer_combo.currentLayer()
        name_field = self.name_combo.currentField()
        points = imp.point_places(layer, name_field) if layer is not None and name_field else []
        self._places = {fid: place for fid, _n, place in points}
        fits = sounding_core.fitting_names(self._names, [n for _fid, n, _p in points])
        self._ambiguous = {n for n, hits in zip(self._names, fits) if len(hits) > 1}
        plain = [sounding_core.plain_name(n) for _fid, n, _p in points]
        counts: dict[str, int] = {}
        for key in plain:
            counts[key] = counts.get(key, 0) + 1
        texts = [point_text(n, place) if counts[key] > 1 else n
                 for (_fid, n, place), key in zip(points, plain)]
        self._fill_points(points, texts)
        self.match_table.blockSignals(True)             # rows being made are no user choice
        try:
            self.match_table.setRowCount(0)
            self.match_table.setRowCount(len(self._names))
            for row, (name, hits) in enumerate(zip(self._names, fits)):
                self.match_table.setItem(row, self._NAME, QTableWidgetItem(name))
                proposed = hits[0] if len(hits) == 1 else None
                cell = QTableWidgetItem(CHOOSE_POINT if proposed is None else texts[proposed])
                cell.setData(FID_ROLE, None if proposed is None else points[proposed][0])
                self.match_table.setItem(row, self._POINT, cell)
                self.match_table.setItem(row, self._STATUS, QTableWidgetItem(""))
        finally:
            self.match_table.blockSignals(False)
        self.match_table.resizeColumnsToContents()
        self._sync()

    def _fill_points(self, points: list, texts: list[str]) -> None:
        """The choices of every row's Point combo: "Choose a point…", then the points."""
        self.point_model.clear()
        first = QStandardItem(CHOOSE_POINT)
        first.setData(None, FID_ROLE)
        self.point_model.appendRow(first)
        self._point_rows = {}
        for (fid, _n, _p), text in zip(points, texts):
            item = QStandardItem(text)
            item.setData(fid, FID_ROLE)
            self._point_rows.setdefault(fid, self.point_model.rowCount())
            self.point_model.appendRow(item)
        fm = self.match_table.fontMetrics()
        self._point_delegate.set_width(max(fm.horizontalAdvance(t)
                                           for t in [CHOOSE_POINT] + texts))

    def _point_pressed(self, index) -> None:
        """A click on a Point cell opens its combo, dropped down, as on a combo of its own."""
        if index.column() != self._POINT:
            return
        self._point_delegate.popup_next = True
        self.match_table.edit(index)
        self._point_delegate.popup_next = False

    def _match_changed(self, item) -> None:
        if item.column() == self._POINT:
            self._sync()

    def set_match(self, row: int, fid) -> None:
        """Choose the point ``fid`` for ``row`` (None or an unknown id: no point)."""
        choice = self.point_model.item(self._point_rows.get(fid, 0))
        index = self.match_table.model().index(row, self._POINT)
        self.match_table.model().setItemData(index, {
            Qt.ItemDataRole.DisplayRole: choice.text(), FID_ROLE: choice.data(FID_ROLE)})

    def match_status(self, row: int) -> str:
        return self.match_table.item(row, self._STATUS).text()

    def point_choices(self) -> list[str]:
        """The texts every row's Point combo offers, "Choose a point…" first."""
        return [self.point_model.item(r).text() for r in range(self.point_model.rowCount())]

    def _layer_matched(self) -> bool:
        """Whether positions come from a layer and a sounding is matched to one of its
        points: the user's choice, kept when a file with positions is added."""
        return self.from_layer.isChecked() and any(
            fid is not None for fid in self._matches().values())

    def _matches(self) -> dict:
        if self._matches_stale:
            self._fill_matches(now=True)
        return {self._names[r]: self.match_table.item(r, self._POINT).data(FID_ROLE)
                for r in range(self.match_table.rowCount())}

    # -- add to ------------------------------------------------------------------------------
    def method(self) -> str:
        """The method chosen or typed, as stored ("tem", "ves" or the text typed)."""
        return _method_code(self.method_combo.currentText())

    def _method_changed(self) -> None:
        if not self._busy:
            self._fill_add_to()
            self._sync()

    def _fill_add_to(self) -> None:
        keep = self.add_to_combo.currentData()
        self.add_to_combo.blockSignals(True)
        self.add_to_combo.clear()
        self.add_to_combo.addItem("New set", None)
        for i in imp.append_targets(self.entries, self.store, self.project, self.method()):
            layer = self.project.mapLayer(self.entries[i].layer_id)
            self.add_to_combo.addItem(layer.name() if layer is not None else f"Entry {i + 1}",
                                      i)
        self.add_to_combo.setCurrentIndex(max(0, self.add_to_combo.findData(keep)))
        self.add_to_combo.blockSignals(False)

    # -- state -------------------------------------------------------------------------------
    def _placed(self) -> tuple[list, list, QgsCoordinateReferenceSystem | None]:
        """(the soundings with a position, their x/y, the positions' CRS or None)."""
        got = self.read
        if got is None:
            return [], [], None
        if self.from_layer.isChecked():
            layer = self.layer_combo.currentLayer()
            matches = self._matches()
            kept = [s for s in got.soundings if matches.get(s.name) is not None
                    and self._places.get(matches[s.name]) is not None]
            return (kept, [self._places[matches[s.name]] for s in kept],
                    layer.crs() if layer is not None else None)
        kept = [s for s in got.soundings if s.x is not None and s.y is not None]
        crs = imp._crs(self._file_crs())
        return kept, [(s.x, s.y) for s in kept], crs if crs.isValid() else None

    def _positioned(self) -> int:
        got = self.read
        if got is None:
            return 0
        if self.from_layer.isChecked():
            matched = {n for n, fid in self._matches().items() if fid is not None}
            return sum(1 for s in got.soundings if s.name in matched)
        return sum(1 for s in got.soundings if s.x is not None and s.y is not None)

    def _file_crs(self) -> str:
        if self.read is not None and self.read.crs:
            return self.read.crs
        return _crs_text(self.crs_widget.crs())

    def _far_km(self, xy, crs) -> float | None:
        """How far the soundings lie from the project's profiles when far (cached)."""
        key = (_crs_text(crs), tuple(xy))
        if key != self._far_key:
            self._far_key = key
            self._far = imp.far_from_profiles(self.store, self.project, xy, crs)
        return self._far

    def _sync(self) -> None:
        if self._busy:
            return
        on_layer = self.from_layer.isChecked()
        self.layer_form.setVisible(on_layer)
        self.crs_widget.setEnabled(not on_layer)
        layer_heights = on_layer and bool(self.height_combo.currentField())
        self.elevation_combo.model().item(1).setEnabled(layer_heights)
        self.elevation_combo.setItemData(1, "" if layer_heights else NO_LAYER_HEIGHTS_TIP,
                                         Qt.ItemDataRole.ToolTipRole)
        if self.elevation_combo.currentData() == "layer" and not layer_heights:
            self.elevation_combo.setCurrentIndex(2)
        for row, name in enumerate(self._names if not self._matches_stale else []):
            fid = self.match_table.item(row, self._POINT).data(FID_ROLE)
            text = MATCHED if fid is not None else \
                AMBIGUOUS if name in self._ambiguous else UNMATCHED
            status = self.match_table.item(row, self._STATUS)
            if status.text() != text:
                status.setText(text)
        self._show_notes()
        n = self._positioned()
        kept, xy, crs = self._placed()
        problem = imp.position_problem(xy, crs) if crs is not None and not on_layer else None
        far = self._far_km(xy, crs) if crs is not None and xy and not problem else None
        self.where_text = problem or (imp.distance_words(far) if far else "")
        self.where_label.setText(self.where_text)
        self.where_label.setToolTip(self.where_text)
        self.where_label.setVisible(bool(self.where_text))
        if self.read is None:
            ok, tip = False, self.read_error or NO_FILES_TIP
        elif not self.method():
            ok, tip = False, NO_METHOD_TIP
        elif not on_layer and not self._file_crs():
            ok, tip = False, NO_CRS_TIP
        elif n == 0:
            ok, tip = False, NO_POSITION_TIP
        elif problem:
            ok, tip = False, problem
        else:
            ok, tip = True, ""
        self.ok_button.setEnabled(ok)
        self.ok_button.setToolTip(tip)
        left = self._show_repeats(kept, xy, crs)
        self.summary.setText(self._summary(n, kept, xy, left) if self.read is not None else "")

    def _repeats(self, kept: list, xy: list, crs) -> list:
        """``imp.repeat_kinds`` of the soundings about to be imported, in the CRS they are written
        in (cached: the entries' tables are read)."""
        if not kept or crs is None:
            return []
        index = self.add_to_combo.currentData()
        target = QgsCoordinateReferenceSystem(self.store.crs_authid)
        if index is not None:
            layer = self.project.mapLayer(self.entries[index].layer_id)
            target = layer.crs() if layer is not None else target
        key = (_crs_text(crs), _crs_text(target), tuple(xy), tuple(id(s) for s in kept))
        if key != self._repeat_key:
            self._repeat_key = key
            try:
                moved = imp._moved(xy, crs, target, self.project)
                self._repeat = imp.repeat_kinds(kept, moved, self.entries, target,
                                                self.project)
            except Exception:                   # noqa: BLE001 - the import says why
                self._repeat = []
            # found afresh: a box is ticked at first only when every repeat it leaves out
            # is exactly the same as the other sounding (otherwise every record is imported)
            for check, reason in ((self.stored_check, imp.STORED),
                                  (self.twice_check, imp.TWICE)):
                check.blockSignals(True)
                check.setChecked(all(reason in exact for kinds, exact in self._repeat
                                     if reason in kinds))
                check.blockSignals(False)
        return self._repeat

    def _show_repeats(self, kept: list, xy: list, crs) -> int:
        """One tick box per kind of repeat the files hold, ticked by default; how many will
        be left out."""
        found = self._repeats(kept, xy, crs)
        for check, reason, words, near in (
                (self.stored_check, imp.STORED, REPEAT_STORED, NEAR_STORED),
                (self.twice_check, imp.TWICE, REPEAT_TWICE, NEAR_TWICE)):
            names = [s.name for s, (kinds, _e) in zip(kept, found) if reason in kinds]
            exact = all(reason in e for kinds, e in found if reason in kinds)
            check.setVisible(bool(names))
            if names:
                check.setText((words if exact else near)[len(names) == 1].format(
                    n=fmt_count(len(names))))
                check.setToolTip(repeat_tip(names, exact))
        ticked = {k for k, check in ((imp.STORED, self.stored_check),
                                     (imp.TWICE, self.twice_check))
                  if check.isChecked() and not check.isHidden()}
        return sum(1 for kinds, _e in found if kinds & ticked)

    def _summary(self, n: int, kept: list, xy: list, left: int = 0) -> str:
        """"9 of 9 soundings have a position and will be imported." (with ``left`` repeats
        ticked to be left out: "…have a position; 3 will be imported, 6 left out as
        repeats.") and, when a profile per line is asked for, how many will be made."""
        total = len(self.read.soundings)
        text = (f"{fmt_count(n)} of {fmt_count(total)} sounding{'' if total == 1 else 's'} "
                "have a position")
        text += (f"; {fmt_count(n - left)} will be imported, {fmt_count(left)} left out as "
                 "repeats." if left else " and will be imported.")
        if self.lines_check.isVisibleTo(self) and self.lines_check.isChecked():
            made = len(imp.lines_of(kept)) - imp.lines_without_profile(kept, xy)
            single = imp.lines_without_profile(kept, xy)
            text += f" {fmt_count(made)} profile{'' if made == 1 else 's'} will be made"
            text += (f" ({fmt_count(single)} line{' has' if single == 1 else 's have'} a "
                     "single sounding)." if single else ".")
        return text

    def _show_notes(self) -> None:
        got = self.read
        if got is None:
            lines = [self.read_error] if self.read_error else []
        else:
            lines = got.note_lines()
            if self.from_files.isChecked():
                lines += [f"{s.name}: no position in the file" for s in got.soundings
                          if s.x is None or s.y is None]
        self.notes.setPlainText("\n".join(lines))
        self.notes.setVisible(bool(lines))

    def plan(self) -> imp.ImportPlan:
        on_layer = self.from_layer.isChecked()
        layer = self.layer_combo.currentLayer()
        return imp.ImportPlan(
            files=list(self.files), reader=None, reader_options=dict(self.table_options),
            method=self.method(),
            positions="layer" if on_layer else "file",
            file_crs="" if on_layer else self._file_crs(),
            position_layer_id=layer.id() if on_layer and layer is not None else "",
            position_name_field=self.name_combo.currentField() if on_layer else "",
            position_elevation_field=self.height_combo.currentField() if on_layer else "",
            matches=self._matches() if on_layer else {},
            elevation=self.elevation_combo.currentData(),
            append_to=self.add_to_combo.currentData(),
            profiles_per_line=self.lines_check.isVisibleTo(self) and self.lines_check.isChecked(),
            leave_out_stored=self.stored_check.isChecked() and self.stored_check.isVisibleTo(self),
            leave_out_twice=self.twice_check.isChecked() and self.twice_check.isVisibleTo(self))
