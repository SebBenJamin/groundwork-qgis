"""The 'Soundings' tab of Context Layers…: a list of sounding entries (TEM, VES). Each entry
is a point layer of soundings (id, name, ground elevation and DOI fields), its table of
layers (id, top, bottom, resistivity), the method, its own search distance and how the
section draws its columns. Import Soundings… under the list reads result files into the
Groundwork project as a new entry or adds them to one."""
from __future__ import annotations

from typing import Callable

from qgis.core import QgsVectorLayer, QgsWkbTypes
from qgis.gui import QgsDoubleSpinBox, QgsSpinBox
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout,
                                 QLabel, QListWidget, QMessageBox, QPushButton,
                                 QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from ..core import soundings as sounding_core
from ..core.context_settings import (COLUMN_PX_RANGE, MAX_DISTANCE, OPACITY_RANGE,
                                     ContextSettings, SoundingSetting)
from .borehole_mapping import MISSING, field_of, fill_field_combo, fill_layer_combo, keep_missing

EMPTY_TEXT = ("No soundings yet. Import result files, or add an entry for layers you "
              "already have.")
ELEVATION_NONE = "None (elevation model, or the section's ground line)"
IMPORT_TEXT = "Import Soundings…"
IMPORT_TIP = ("Read TEM or VES result files into the Groundwork project: a new entry, or "
              "added to one")
IMPORT_NO_STORE = "Open or create a Groundwork project first: the soundings are kept in it"
STYLE_TIP = "Colour the layers with QGIS's own style editor"
STYLE_NO_TABLE = "Choose the layer table first"
DEPTH_TIP = "How deep the open last layer is drawn, in metres below the sounding's top"
DEPTH_OFF_TIP = "Choose “A depth” to type one"
DISTANCE_LABEL = "Search distance for these soundings"
DISTANCE_TIP = ("Used for these soundings instead of the search distance below, which applies "
                "to points and boreholes.")
FILE_FILTER = ("Sounding results (*.xyz *.XYZ *.res *.RES *.mdl *.MDL *.csv *.txt *.dat);;"
               "All files (*)")
COLOURS = (("Scale of the section", "section"), ("QGIS style", "style"))
DRAW_TO = (("Depth of investigation", "doi"), ("Auto", "auto"), ("A depth", "depth"))
#: the field each combo proposes when a layer has one of that name (the import's tables)
_PROPOSED = {"id_field": "id", "name_field": "name", "elevation_field": "elevation",
             "doi_field": "doi", "log_id_field": "id", "top_field": "top",
             "bottom_field": "bottom", "value_field": "resistivity"}


def _narrow(combo: QComboBox) -> None:
    """A combo as narrow as its shortest useful text: long names never widen the entry."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(8)


def _is_point(layer) -> bool:
    return layer.geometryType() == QgsWkbTypes.GeometryType.PointGeometry


def _method_code(text: str) -> str:
    text = (text or "").strip()
    return {label.casefold(): code for label, code in sounding_core.METHODS}.get(
        text.casefold(), text)


def _method_text(code: str) -> str:
    return sounding_core.method_label(code) if (code or "").strip() else ""


class SoundingGroup(QGroupBox):
    """One sounding entry."""

    def __init__(self, project, point_layers, tables, on_styled=None, on_layer_changed=None):
        super().__init__("Sounding Entry")
        self.project, self.on_styled = project, on_styled
        self.loaded: SoundingSetting | None = None
        combos = ("layer", "id", "name", "elevation", "doi", "log", "log_id", "top", "bottom",
                  "value")
        for key in combos:
            combo = QComboBox()
            combo.setObjectName(f"sounding_{key}")
            setattr(self, f"{key}_combo", combo)
        fill_layer_combo(self.layer_combo, point_layers)
        fill_layer_combo(self.log_combo, tables)
        self.method_combo = QComboBox()
        self.method_combo.setEditable(True)
        for label, code in sounding_core.METHODS:
            self.method_combo.addItem(label, code)
        self.method_combo.setToolTip("TEM, VES or a method of your own")
        self.method_combo.lineEdit().setPlaceholderText("Choose or type…")
        self.method_combo.setCurrentIndex(-1)           # a new entry says no method
        self.distance_spin = QgsDoubleSpinBox()
        self.distance_spin.setRange(0.0, MAX_DISTANCE)
        self.distance_spin.setDecimals(2)
        self.distance_spin.setSuffix(" m")
        self.distance_spin.setClearValue(25.0)
        self.distance_spin.setToolTip(DISTANCE_TIP)
        for key in combos:
            _narrow(getattr(self, f"{key}_combo"))
        _narrow(self.method_combo)
        form = QFormLayout(self)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)   # never wider than the tab
        form.addRow("Soundings layer", self.layer_combo)
        form.addRow("Sounding id field", self.id_combo)
        form.addRow("Sounding name field", self.name_combo)
        form.addRow("Ground elevation field", self.elevation_combo)
        form.addRow("Depth of investigation (DOI) field", self.doi_combo)
        form.addRow("Layer table", self.log_combo)
        form.addRow("Layers: sounding id field", self.log_id_combo)
        form.addRow("Layers: top depth field", self.top_combo)
        form.addRow("Layers: bottom depth field", self.bottom_combo)
        # bottoms come from the next layer's top: the field is kept, never asked for
        form.setRowVisible(self.bottom_combo, False)
        form.addRow("Layers: resistivity field", self.value_combo)
        form.addRow("Method", self.method_combo)
        form.addRow(DISTANCE_LABEL, self.distance_spin)
        form.addRow(self._section_box())
        self.layer_combo.currentIndexChanged.connect(lambda _i: self._refill_points())
        self.log_combo.currentIndexChanged.connect(lambda _i: self._refill_log())
        if on_layer_changed is not None:
            self.layer_combo.currentIndexChanged.connect(lambda _i: on_layer_changed(self))
            self.method_combo.editTextChanged.connect(lambda _t: on_layer_changed(self))
        self._refill_points()
        self._refill_log()
        self._sync_depth()

    def _section_box(self) -> QGroupBox:
        box = QGroupBox("On the Section")
        self.column_spin = QgsSpinBox()
        self.column_spin.setRange(*COLUMN_PX_RANGE)
        self.column_spin.setSuffix(" px")
        self.column_spin.setClearValue(16)
        self.column_spin.setValue(16)
        self.opacity_spin = QgsDoubleSpinBox()
        self.opacity_spin.setRange(*OPACITY_RANGE)
        self.opacity_spin.setDecimals(2)
        self.opacity_spin.setSingleStep(0.1)
        self.opacity_spin.setClearValue(1.0)
        self.opacity_spin.setValue(1.0)
        self.text_check = QCheckBox("Layer text")
        self.text_check.setToolTip("Write each layer's resistivity in its column")
        self.curve_check = QCheckBox("Resistivity curve")
        self.curve_check.setToolTip("Draw each sounding's resistivity as a step curve beside "
                                    "its column")
        self.colour_combo = QComboBox()
        for text, value in COLOURS:
            self.colour_combo.addItem(text, value)
        self.colour_combo.setToolTip("The colours of the profile's colour scale, or the QGIS "
                                     "style of the layer table")
        self.style_button = QPushButton("Soundings Style…")
        self.style_button.setObjectName("sounding_style")
        self.style_button.clicked.connect(self._open_style)
        self.draw_combo = QComboBox()
        for text, value in DRAW_TO:
            self.draw_combo.addItem(text, value)
        self.draw_combo.setToolTip("Where the open last layer of a sounding ends on the "
                                   "section")
        self.depth_spin = QgsDoubleSpinBox()
        self.depth_spin.setRange(0.0, 100000.0)
        self.depth_spin.setDecimals(2)
        self.depth_spin.setSuffix(" m")
        self.draw_combo.currentIndexChanged.connect(lambda _i: self._sync_depth())
        _narrow(self.colour_combo)
        # three short fixed texts: the whole of each shows (the row wraps when narrow)
        self.draw_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        form = QFormLayout(box)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow("Column width", self.column_spin)
        form.addRow("Opacity", self.opacity_spin)
        checks = QHBoxLayout()
        checks.addWidget(self.text_check)
        checks.addWidget(self.curve_check)
        checks.addStretch(1)
        form.addRow(checks)
        colours = QHBoxLayout()
        colours.addWidget(self.colour_combo, 1)
        colours.addWidget(self.style_button)
        form.addRow("Colours", colours)
        draw = QHBoxLayout()
        draw.addWidget(self.draw_combo, 1)
        draw.addWidget(self.depth_spin)
        form.addRow("Draw the last layer down to", draw)
        return box

    # -- state -------------------------------------------------------------------------------
    def _layer(self, combo):
        return self.project.mapLayer(combo.currentData() or "")

    def _fill(self, combo, layer, name: str, setting, optional: bool) -> None:
        current = getattr(setting, name) if setting is not None else _PROPOSED.get(name, "")
        fill_field_combo(combo, layer, current, optional)
        combo.setEnabled(layer is not None)

    def _refill_points(self, setting: SoundingSetting | None = None) -> None:
        layer = self._layer(self.layer_combo)
        self._fill(self.id_combo, layer, "id_field", setting, False)
        for combo, name in ((self.name_combo, "name_field"),
                            (self.elevation_combo, "elevation_field"),
                            (self.doi_combo, "doi_field")):
            self._fill(combo, layer, name, setting, True)
        self.elevation_combo.setItemText(0, ELEVATION_NONE)

    def _refill_log(self, setting: SoundingSetting | None = None) -> None:
        layer = self._layer(self.log_combo)
        for combo, name, optional in ((self.log_id_combo, "log_id_field", False),
                                      (self.top_combo, "top_field", False),
                                      (self.bottom_combo, "bottom_field", True),
                                      (self.value_combo, "value_field", False)):
            self._fill(combo, layer, name, setting, optional)
        self.style_button.setEnabled(layer is not None)
        self.style_button.setToolTip(STYLE_TIP if layer is not None else STYLE_NO_TABLE)

    def _sync_depth(self) -> None:
        on = self.draw_combo.currentData() == "depth"
        self.depth_spin.setEnabled(on)
        self.depth_spin.setToolTip(DEPTH_TIP if on else DEPTH_OFF_TIP)

    def load(self, setting: SoundingSetting | None) -> None:
        if setting is None:
            return
        self.loaded = setting
        for combo, layer_id in ((self.layer_combo, setting.layer_id),
                                (self.log_combo, setting.log_layer_id)):
            keep_missing(combo, self.project, layer_id)
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(layer_id)))
            combo.blockSignals(False)
        self._refill_points(setting)
        self._refill_log(setting)
        self.method_combo.setCurrentText(_method_text(setting.method))
        self.distance_spin.setValue(setting.distance)
        self.column_spin.setValue(setting.column_px)
        self.opacity_spin.setValue(setting.opacity)
        self.text_check.setChecked(setting.layer_text)
        self.curve_check.setChecked(setting.curve)
        self.colour_combo.setCurrentIndex(max(0, self.colour_combo.findData(setting.colour)))
        self.draw_combo.setCurrentIndex(max(0, self.draw_combo.findData(setting.draw_to)))
        self.depth_spin.setValue(setting.draw_depth)

    def setting(self) -> SoundingSetting | None:
        layer_id = self.layer_combo.currentData() or ""
        log_id = self.log_combo.currentData() or ""
        if not layer_id and not log_id:
            return None
        old = self.loaded
        same = old is not None and old.layer_id == layer_id
        keep = same and self._layer(self.layer_combo) is None          # layer gone
        keep_log = old is not None and old.log_layer_id == log_id \
            and self._layer(self.log_combo) is None
        points = {name: getattr(old, name) if keep else field_of(combo)
                  for name, combo in (("id_field", self.id_combo),
                                      ("name_field", self.name_combo),
                                      ("elevation_field", self.elevation_combo),
                                      ("doi_field", self.doi_combo))}
        log = {name: getattr(old, name) if keep_log else field_of(combo)
               for name, combo in (("log_id_field", self.log_id_combo),
                                   ("top_field", self.top_combo),
                                   ("bottom_field", self.bottom_combo),
                                   ("value_field", self.value_combo))}
        text = self.method_combo.currentText().strip()
        method = old.method if old is not None and _method_text(old.method) == text \
            else _method_code(text)                     # as saved while it reads the same
        return SoundingSetting(
            layer_id, log_layer_id=log_id, **points, **log,
            residual_field=old.residual_field if same else "",
            method=method,
            distance=self.distance_spin.value(), column_px=self.column_spin.value(),
            opacity=self.opacity_spin.value(), layer_text=self.text_check.isChecked(),
            colour=self.colour_combo.currentData(), draw_to=self.draw_combo.currentData(),
            draw_depth=self.depth_spin.value(), curve=self.curve_check.isChecked())

    def missing_count(self) -> int:
        return sum(1 for c in (self.layer_combo, self.log_combo) if c.currentText() == MISSING)

    def _open_style(self) -> None:
        from .borehole_style_dialog import BoreholeStyleDialog
        setting = self.setting()
        if setting is None or self._layer(self.log_combo) is None:
            return
        try:
            dlg = BoreholeStyleDialog(self.project, setting, [],
                                      self.on_styled or (lambda: None), self,
                                      title="Soundings style")
        except ValueError as exc:
            QMessageBox.warning(self, "Soundings style", str(exc))
            return
        dlg.exec()
        dlg.deleteLater()


class SoundingsTab(QWidget):
    """The sounding entries: a list on the left with Import Soundings… under it, the chosen
    entry's editor on the right (or what to do when there is none)."""

    def __init__(self, project, store: Callable[[], object] = lambda: None, on_styled=None,
                 buffer: Callable[[], float] = lambda: 25.0, on_imported=None):
        super().__init__()
        self.project, self.store, self.on_styled = project, store, on_styled
        self.buffer, self.on_imported = buffer, on_imported
        self.list = QListWidget()
        self.list.setMaximumWidth(180)
        self.stack = QStackedWidget()
        self.empty_label = QLabel(EMPTY_TEXT)
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        add, remove = QPushButton("Add"), QPushButton("Remove")
        add.setToolTip("An entry for soundings layers you already have")
        add.clicked.connect(lambda: self.add_entry())
        remove.clicked.connect(self.remove_current)
        self.import_button = QPushButton(IMPORT_TEXT)
        self.import_button.setObjectName("import_soundings")
        self.import_button.clicked.connect(lambda: self.import_soundings())
        left = QVBoxLayout()
        left.addWidget(self.list)
        buttons = QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(remove)
        left.addLayout(buttons)
        left.addWidget(self.import_button)
        right = QVBoxLayout()
        # only the entry scrolls: the list and its buttons stay in view
        self.form_scroll = QScrollArea()
        self.form_scroll.setWidgetResizable(True)
        self.form_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.form_scroll.setWidget(self.stack)
        right.addWidget(self.form_scroll, 1)
        right.addWidget(self.empty_label, 1)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addLayout(left)
        row.addLayout(right, 1)
        self.list.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.groups: list[SoundingGroup] = []
        self._read_layers()
        self._sync()

    def _read_layers(self) -> None:
        layers = sorted(self.project.mapLayers().values(), key=lambda lyr: lyr.name().lower())
        vectors = [lyr for lyr in layers if isinstance(lyr, QgsVectorLayer)]
        self.point_layers = [lyr for lyr in vectors if _is_point(lyr)]
        self.tables = vectors

    def _sync(self) -> None:
        empty = not self.groups
        self.form_scroll.setVisible(not empty)
        self.empty_label.setVisible(empty)
        ok = self.store() is not None
        self.import_button.setEnabled(ok)
        self.import_button.setToolTip(IMPORT_TIP if ok else IMPORT_NO_STORE)

    def _label(self, group: SoundingGroup) -> str:
        """The entry's title: "TEM · My soundings" (the method only when the layer's name
        does not start with it)."""
        name = group.layer_combo.currentText() if group.layer_combo.currentData() \
            else "(new entry)"
        method = group.method_combo.currentText().strip()
        if method and not name.casefold().startswith(method.casefold()):
            return f"{method} · {name}"
        return name

    def _relabel(self, group: SoundingGroup) -> None:
        if group in self.groups:
            self.list.item(self.groups.index(group)).setText(self._label(group))

    def add_entry(self, setting: SoundingSetting | None = None) -> SoundingGroup:
        group = SoundingGroup(self.project, self.point_layers, self.tables, self.on_styled,
                              self._relabel)
        if setting is None:
            group.distance_spin.setValue(self.buffer())
        group.load(setting)
        self.groups.append(group)
        self.stack.addWidget(group)
        self.list.addItem(self._label(group))
        self.list.setCurrentRow(len(self.groups) - 1)
        self._sync()
        return group

    def remove_current(self) -> None:
        if not self.groups:
            return
        i = max(0, self.list.currentRow())
        group = self.groups.pop(i)
        self.stack.removeWidget(group)
        group.deleteLater()
        self.list.takeItem(i)
        self._sync()

    def load(self, entries: list[SoundingSetting]) -> None:
        for group in self.groups:
            self.stack.removeWidget(group)
            group.deleteLater()
        self.groups.clear()
        self.list.clear()
        for entry in entries:
            self.add_entry(entry)
        if self.groups:
            self.list.setCurrentRow(0)
        self._sync()

    def entries(self) -> list[SoundingSetting]:
        return [s for s in (g.setting() for g in self.groups) if s is not None]

    def missing_count(self) -> int:
        return sum(g.missing_count() for g in self.groups)

    # -- Import Soundings… -------------------------------------------------------------------
    def import_soundings(self):
        """Pick result files, choose in the import dialog how they come in, import them and
        show the entry; ``on_imported(result)`` is told. The ImportResult, or None."""
        from qgis.PyQt.QtWidgets import QDialog, QFileDialog

        from .soundings_import import WrittenError, run_import
        from .soundings_import_dialog import SoundingsImportDialog
        store = self.store()
        if store is None:
            return None
        paths, _f = QFileDialog.getOpenFileNames(self, "Sounding Files", "", FILE_FILTER)
        if not paths:
            return None
        entries = self.entries()
        dialog = SoundingsImportDialog(self.project, store, paths, entries, self)
        try:
            while True:                     # a failure leaves the dialog open, as it was
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return None
                settings = ContextSettings(buffer=self.buffer(), soundings=list(entries))
                try:
                    result = run_import(dialog.plan(), store, self.project, settings)
                    break
                except WrittenError as exc:     # written already: a retry would write twice
                    QMessageBox.warning(dialog, "Import Soundings", str(exc))
                    return None
                except (ValueError, OSError, RuntimeError) as exc:
                    QMessageBox.warning(dialog, "Import Soundings", str(exc))
        finally:
            dialog.deleteLater()
        if result.setting is not None:
            self._read_layers()                     # the new tables are offered too
            self.load(settings.soundings)
            self.list.setCurrentRow(result.entry)
        if self.on_imported is not None:
            self.on_imported(result)
        return result
