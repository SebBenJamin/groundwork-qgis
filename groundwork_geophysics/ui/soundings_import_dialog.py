"""Import Soundings…: the files (their format in the user's words; a table's columns assigned
by hand), the method, where the positions come from (the files, or a point layer matched by
name, correctable per sounding), the ground elevation, whether to add to an existing entry,
and a profile per line. What is left out is listed before Import is pressed; the import
itself is ``soundings_import.run_import``."""
from __future__ import annotations

from pathlib import Path

from qgis.core import QgsCoordinateReferenceSystem, QgsFieldProxyModel, QgsMapLayerProxyModel
from qgis.gui import QgsFieldComboBox, QgsMapLayerComboBox, QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import QRect, QSize, Qt
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog,
                                 QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
                                 QHBoxLayout, QHeaderView, QLabel, QListWidget,
                                 QPlainTextEdit, QPushButton, QRadioButton, QScrollArea,
                                 QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout,
                                 QWidget)

from ..core import soundings as sounding_core
from ..core.numbers import fmt, fmt_count
from . import soundings_import as imp
from .dialog_size import MAX_HEIGHT

NO_FILES_TIP = "Add the files with the soundings first"
NO_METHOD_TIP = "Choose the method of the soundings: TEM or VES"
NO_CRS_TIP = "Choose the coordinate system of the positions: the files do not name one"
NO_POSITION_TIP = "No sounding has a position yet: choose where the positions come from"
NO_XY_TIP = "The files hold no positions: take them from a point layer"
NO_FILE_HEIGHTS_TIP = "The files hold no ground elevations"
NO_LAYER_HEIGHTS_TIP = "Take the positions from a layer and choose its elevation field first"
MATCHED = "Matched"
UNMATCHED = "No point: left out"
AMBIGUOUS = "Several points fit: choose one"
CHOOSE_POINT = "Choose a point…"
ELEVATIONS = (("From the files", "file"), ("From the layer's field", "layer"),
              ("None (from the elevation model)", "none"))
ASSIGN_TIP = "Say which columns of the table hold the soundings' layers"
ASSIGN_NONE_TIP = "Every file's format is recognised"
MAX_WIDTH = 1000
MIN_WIDTH = 860             # long file names and the match table side by side
#: the table reader's options in the user's words, per layout
COLUMN_WORDS = {"id": "Sounding", "name": "Sounding", "value": "Resistivity",
                "thickness": "Thickness", "top": "Top depth", "bottom": "Bottom depth",
                "x": "Easting", "y": "Northing", "elevation": "Ground elevation",
                "doi": "Depth of investigation (DOI)", "first_value": "First resistivity",
                "first_thickness": "First thickness", "first_top": "First top depth"}
NOT_USED = "(none)"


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


class SoundingColumnsDialog(QDialog):
    """Which columns of a table of soundings are what (the table reader's options), proposed
    from the column names."""

    def __init__(self, path, options: dict | None = None, parent=None):
        from ..readers.sounding_table import LAYOUTS, OPTION_KEYS, guess_table, table_columns
        super().__init__(parent)
        self.setWindowTitle("Assign Columns")
        names = table_columns(path)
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
                self.combos[(layout, key)] = combo
                self.form.addRow(COLUMN_WORDS[key], combo)
        hint = QLabel(f"Proposed from the column names of {Path(path).name}. Change any of "
                      "them.")
        hint.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(self.form)
        layout.addWidget(buttons)
        self.per_layer.toggled.connect(lambda _on: self._sync())
        self._sync()

    def layout_name(self) -> str:
        return "per_sounding" if self.per_sounding.isChecked() else "per_layer"

    def _sync(self) -> None:
        for (layout, _key), combo in self.combos.items():
            self.form.setRowVisible(combo, layout == self.layout_name())

    def options(self) -> dict:
        chosen = self.layout_name()
        out = {"layout": chosen, "delimiter": None}
        out.update({key: combo.currentData() for (layout, key), combo in self.combos.items()
                    if layout == chosen})
        return out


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
        self._busy = True                       # no state updates while building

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
        layout = QVBoxLayout(self)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.summary)
        layout.addWidget(self.buttons)
        self._reread(first=True)
        screen = self.screen()
        if screen is not None:
            self.fit_screen(screen.availableGeometry())

    # -- building ----------------------------------------------------------------------------
    def _left(self) -> QVBoxLayout:
        files_box = QGroupBox("Files")
        self.file_list = QListWidget()
        self.file_list.setMinimumHeight(70)
        self.file_list.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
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
        self.method_combo.addItem("Choose…", "")
        for label, code in sounding_core.METHODS:
            self.method_combo.addItem(label, code)
        self.method_combo.setToolTip("The method of the soundings; set from the file where it "
                                     "says")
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
        self.lines_check.setToolTip("One profile through each line's soundings, in file "
                                    "order, with their elevations as its heights")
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
        left.addWidget(self.notes)
        self.method_combo.currentIndexChanged.connect(lambda _i: self._method_changed())
        self.elevation_combo.currentIndexChanged.connect(lambda _i: self._sync())
        self.add_to_combo.currentIndexChanged.connect(lambda _i: self._sync())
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
        self.layer_form = QWidget()
        form = QFormLayout(self.layer_form)
        form.setContentsMargins(20, 0, 0, 0)
        form.addRow("Point layer", self.layer_combo)
        form.addRow("Name field", self.name_combo)
        form.addRow("Elevation field", self.height_combo)
        form.addRow(self.match_table)
        lay = QVBoxLayout(box)
        lay.addWidget(self.from_files)
        files_row = QVBoxLayout()
        files_row.setContentsMargins(20, 0, 0, 0)
        files_row.addWidget(self.file_crs_label)
        files_row.addWidget(self.crs_widget)
        lay.addLayout(files_row)
        lay.addWidget(self.from_layer)
        lay.addWidget(self.layer_form, 10)
        lay.addStretch(1)                       # the radios stay on top while it is hidden
        self.from_files.setChecked(True)
        self.from_files.toggled.connect(lambda _on: self._sync())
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
        return [p for p in self.files if not imp.detect_soundings(p)]

    def _assign_columns(self) -> None:
        tables = self._table_files()
        if not tables:
            return
        try:
            dialog = SoundingColumnsDialog(tables[0], self.table_options or None, self)
        except (OSError, ValueError) as exc:
            self.notes.setPlainText(str(exc))
            return
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.table_options = dialog.options()
            self._reread()
        dialog.deleteLater()

    def _reread(self, first: bool = False) -> None:
        try:
            self.read, self.read_error = imp.read_all(self.files, None, self.table_options), ""
        except ValueError as exc:
            self.read, self.read_error = None, str(exc)
        ready = bool(self.table_options)
        self.file_list.clear()
        for path in self.files:
            self.file_list.addItem(f"{path.name} – {imp.format_words(path, None, ready)}")
            item = self.file_list.item(self.file_list.count() - 1)
            item.setToolTip(item.text())
        tables = bool(self._table_files())
        self.assign_button.setEnabled(tables)
        self.assign_button.setToolTip(ASSIGN_TIP if tables else ASSIGN_NONE_TIP)
        got = self.read
        self._busy = True
        try:
            if got is not None and (first or not self.method_combo.currentData()):
                self.method_combo.setCurrentIndex(max(0, self.method_combo.findData(got.method)))
            has_xy = got is not None and any(s.x is not None and s.y is not None
                                             for s in got.soundings)
            self.from_files.setEnabled(has_xy)
            self.from_files.setToolTip("" if has_xy else NO_XY_TIP)
            if not has_xy:
                self.from_layer.setChecked(True)
            elif first:
                self.from_files.setChecked(True)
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
        finally:
            self._busy = False
        self._names = list(dict.fromkeys(s.name for s in (got.soundings if got else [])))
        self._fill_add_to()
        self._fill_matches()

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

    def _fill_matches(self) -> None:
        layer = self.layer_combo.currentLayer()
        name_field = self.name_combo.currentField()
        points = imp.point_places(layer, name_field) if layer is not None and name_field else []
        fits = sounding_core.fitting_names(self._names, [n for _fid, n, _p in points])
        self._ambiguous = {n for n, hits in zip(self._names, fits) if len(hits) > 1}
        counts: dict[str, int] = {}
        for _fid, n, _p in points:
            counts[sounding_core.plain_name(n)] = counts.get(sounding_core.plain_name(n), 0) + 1
        repeated = {n for n in counts if counts[n] > 1}
        self.match_table.setRowCount(0)                 # no widget of the last fill stays
        self.match_table.setRowCount(len(self._names))
        for row, (name, hits) in enumerate(zip(self._names, fits)):
            self.match_table.setItem(row, self._NAME, QTableWidgetItem(name))
            combo = QComboBox()
            combo.addItem(CHOOSE_POINT, None)
            for fid, n, place in points:
                combo.addItem(point_text(n, place) if sounding_core.plain_name(n) in repeated
                              else n, fid)
            proposed = points[hits[0]][0] if len(hits) == 1 else None
            combo.setCurrentIndex(max(0, combo.findData(proposed)))
            combo.currentIndexChanged.connect(lambda _i: self._sync())
            self.match_table.setCellWidget(row, self._POINT, combo)
            self.match_table.setItem(row, self._STATUS, QTableWidgetItem(""))
        self.match_table.resizeColumnsToContents()
        self._sync()

    def set_match(self, row: int, fid) -> None:
        combo = self.match_table.cellWidget(row, self._POINT)
        combo.setCurrentIndex(max(0, combo.findData(fid)))

    def match_status(self, row: int) -> str:
        return self.match_table.item(row, self._STATUS).text()

    def _matches(self) -> dict:
        return {self._names[r]: self.match_table.cellWidget(r, self._POINT).currentData()
                for r in range(self.match_table.rowCount())}

    # -- add to ------------------------------------------------------------------------------
    def _method_changed(self) -> None:
        if not self._busy:
            self._fill_add_to()
            self._sync()

    def _fill_add_to(self) -> None:
        keep = self.add_to_combo.currentData()
        self.add_to_combo.blockSignals(True)
        self.add_to_combo.clear()
        self.add_to_combo.addItem("New set", None)
        method = self.method_combo.currentData() or ""
        for i in imp.append_targets(self.entries, self.store, self.project, method):
            layer = self.project.mapLayer(self.entries[i].layer_id)
            self.add_to_combo.addItem(layer.name() if layer is not None else f"Entry {i + 1}",
                                      i)
        self.add_to_combo.setCurrentIndex(max(0, self.add_to_combo.findData(keep)))
        self.add_to_combo.blockSignals(False)

    # -- state -------------------------------------------------------------------------------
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
        for row, name in enumerate(self._names):
            fid = self.match_table.cellWidget(row, self._POINT).currentData()
            text = MATCHED if fid is not None else \
                AMBIGUOUS if name in self._ambiguous else UNMATCHED
            self.match_table.item(row, self._STATUS).setText(text)
        self._show_notes()
        n = self._positioned()
        if self.read is None:
            ok, tip = False, self.read_error or NO_FILES_TIP
        elif not self.method_combo.currentData():
            ok, tip = False, NO_METHOD_TIP
        elif not on_layer and not self._file_crs():
            ok, tip = False, NO_CRS_TIP
        elif n == 0:
            ok, tip = False, NO_POSITION_TIP
        else:
            ok, tip = True, ""
        self.ok_button.setEnabled(ok)
        self.ok_button.setToolTip(tip)
        total = len(self.read.soundings) if self.read is not None else 0
        self.summary.setText(f"{n} of {total} soundings have a position and will be imported."
                             if self.read is not None else "")

    def _show_notes(self) -> None:
        got = self.read
        if got is None:
            lines = [self.read_error] if self.read_error else []
        else:
            lines = [m for _n, m in got.refused] + list(got.notes)
            lines += [f"{name}: {reason}" for name, reason in got.skipped]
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
            method=self.method_combo.currentData() or "",
            positions="layer" if on_layer else "file",
            file_crs="" if on_layer else self._file_crs(),
            position_layer_id=layer.id() if on_layer and layer is not None else "",
            position_name_field=self.name_combo.currentField() if on_layer else "",
            position_elevation_field=self.height_combo.currentField() if on_layer else "",
            matches=self._matches() if on_layer else {},
            elevation=self.elevation_combo.currentData(),
            append_to=self.add_to_combo.currentData(),
            profiles_per_line=self.lines_check.isVisibleTo(self) and self.lines_check.isChecked())
