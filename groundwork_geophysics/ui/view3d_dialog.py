"""Show in 3D: which models stand as curtains and which profiles' boreholes as columns in
QGIS's 3D view, and how each model stands there. One tick per model and per profile's
boreholes (a profile's own tick sets all of them) and a representation per model; below,
whether the section pictures show the interpretation, a button that restyles the
interpretation's 3D layers from 2D at once, and the sizes of borehole columns and station
spheres. A line under the list says when so many section pictures are ticked that each is
drawn coarser (they share the 3D view's memory, ``section.picture``). Non-modal: Apply shows
the choice in the open 3D view and keeps the dialog open, so looks can be compared there; OK
applies and closes."""
from __future__ import annotations

from qgis.gui import QgsCollapsibleGroupBox, QgsDoubleSpinBox
from qgis.PyQt.QtCore import QLocale, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                                 QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton, QTreeWidget,
                                 QTreeWidgetItem, QVBoxLayout)

from .focus_order import set_reading_order
from ..core.dataset_types import type_label
from .help import add_help_button
from .view3d_layers import (Choice, auto_borehole_width, auto_station_size, in_3d,
                            representations)

TITLE = "Show in 3D"
INTRO = ("Tick what to show in the 3D view and choose how each model stands there: models "
         "as curtains under their profile, boreholes and soundings as columns at their "
         "position.")
HEADERS = ("Show", "Show As")
BOREHOLES = "Boreholes"
BOREHOLES_TIP = "The boreholes this profile's section shows, at their map position"
SOUNDINGS = "Soundings"
SOUNDINGS_TIP = ("The soundings this profile's section shows, as resistivity columns at "
                 "their map position")
BOTH = "Boreholes and Soundings"
BOTH_TIP = ("The boreholes and soundings this profile's section shows, at their map "
            "position")
LOCAL_TIP = ("This profile has no real heights, so it has no place in 3D. Choose an "
             "elevation model in Groundwork › Context Layers…, or set Reference Height… in "
             "the section panel.")
#: under a list whose profiles without heights are left out (Show in 3D, Export)
NO_HEIGHTS_LINE = ("{n} {profiles} no heights, so {they} cannot {what}: choose an elevation "
                   "model in Groundwork › Context Layers…, or set Reference Height… in the "
                   "section panel.")


def no_heights_text(n: int, what: str) -> str:
    """"14 profiles have no heights, so they cannot stand in 3D: …" ("" for none)."""
    if n <= 0:
        return ""
    return NO_HEIGHTS_LINE.format(n=n, profiles="profile has" if n == 1 else "profiles have",
                                  they="it" if n == 1 else "they", what=what)
#: (representation, combo text, tooltip)
LOOK_ITEMS = (
    ("section", "As in the Section",
     "As the section panel shows the model: cells, a point cloud (smooth) or contour lines. "
     "Style them in QGIS and identify their values."),
    ("cloud", "Point Cloud",
     "A point cloud of the model's smooth field, whatever the section shows, with the "
     "section's contour lines when it shows them. Style it in QGIS and identify its values."),
    ("picture", "Section Picture",
     "A picture of the section exactly as the panel draws it, labels included; all of a "
     "profile's pictured models in one picture. No values on Identify."))
#: the row of an array radar's channels that share one row in the section
SWATH_TIP = ("The channels of this array radar share one row in the section. The 3D view "
             "shows the channel the section shows, where that channel ran, and follows "
             "when you step through the channels.")
LOOK_TIP = "How this model stands in the 3D view"
LOOK_OFF_TIP = "Tick the model to choose how it stands in the 3D view"
LOOK_ALL_TEXT = "Show All As"
LOOK_ALL_TIP = ("Set Show As for every model at once. A model that cannot stand that way (a "
                "reflection section is always a section picture) keeps its own.")
INTERP_TEXT = "Section pictures show the interpretation"
INTERP_TIP = ("Paint the interpretation into each profile's section picture as the section "
              "panel draws it: fills, hatches, transparency and names")
RESTYLE_TEXT = "Restyle Interpretation from 2D"
RESTYLE_TIP = ("Now: the interpretation's 3D style follows its 2D style (Symbology) again "
               "for every entity, also ones you restyled in the layer's 3D View")
APPLY_TIP = "Show the choice in the 3D view and keep this dialog open"
#: under the list, only while the ticked section pictures are more than have full detail
COARSER_TEXT = ("{count} section pictures: they are drawn coarser so that the 3D view stays "
                "within memory. With {full} or fewer, each has full detail.")
TOO_MANY_TEXT = ("{count} section pictures are more than the 3D view can hold in memory. "
                 "Tick fewer profiles: up to {most} can stand as section pictures.")
TOO_MANY_TIP = ("Too many section pictures for the 3D view's memory ({count}, at most "
                "{most}). Tick fewer profiles.")
SIZES_TITLE = "Sizes"
BOREHOLE_LABEL = "Borehole column width"
BOREHOLE_TIP = "The diameter of the borehole columns in 3D.\nAuto: {} m from the station spacing"
STATION_LABEL = "Station sphere size"
STATION_TIP = ("The diameter of the station spheres in 3D, while their 3D style is the "
               "plugin's own.\nAuto: {} m from the station spacing")
#: asked before cells are built that need much of the memory free now (``ask_cells``)
CELLS_QUESTION = ("The models shown as cells make {cells} cells in 3D. They need about "
                  "{need} GB of memory, and {free} GB is free now: QGIS may become very slow "
                  "or close.\n\nShown as point clouds or section pictures, the same models "
                  "need far less memory.")
CELLS_ANYWAY = "Show as Cells Anyway"
CELLS_OTHER = "Choose Another Look"
MAX_SIZE = 50.0                         # m
_KIND, _ID = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1


def _size_box(value: float | None, auto: float, tip: str) -> QgsDoubleSpinBox:
    """Metres, or "Auto" at the minimum (the clear button goes back to it)."""
    box = QgsDoubleSpinBox()
    box.setRange(0.0, MAX_SIZE)
    box.setDecimals(2)
    box.setSingleStep(0.05)
    box.setSuffix(" m")
    box.setSpecialValueText("Auto")
    box.setClearValueMode(QgsDoubleSpinBox.ClearValueMode.MinimumValue)
    box.setShowClearButton(True)
    box.setValue(value or 0.0)
    box.setToolTip(tip.format(QLocale().toString(float(auto), "f", 2)))
    return box


def _gb(n_bytes: float) -> str:
    return QLocale().toString(n_bytes / 1024 ** 3, "f", 1)


def cells_question_box(parent, cells: int, need: int, free: int):
    """The question asked before building cells that need much of the free memory: the
    box, with ``CELLS_OTHER`` its default and what Esc gives (``ask_cells``)."""
    from qgis.PyQt.QtWidgets import QMessageBox
    box = QMessageBox(QMessageBox.Icon.Warning, TITLE,
                      CELLS_QUESTION.format(cells=QLocale().toString(int(cells)),
                                            need=_gb(need), free=_gb(free)),
                      QMessageBox.StandardButton.NoButton, parent)
    box.setObjectName("cells_question")
    anyway = box.addButton(CELLS_ANYWAY, QMessageBox.ButtonRole.AcceptRole)
    other = box.addButton(CELLS_OTHER, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(other)
    box.setEscapeButton(other)
    return box, anyway


def ask_cells(parent, cells: int, need: int, free: int) -> bool:
    """True when the user still wants the cells built (``CELLS_ANYWAY``)."""
    box, anyway = cells_question_box(parent, cells, need, free)
    box.exec()
    return box.clickedButton() is anyway


def _swath_text(group) -> str:
    """A swath's row: the shown channel's name, its place among the swath's channels and how
    far it ran beside the line, in the words of the section's Layers list ("Channel 4
    (LA040034) · 4 of 7 · 0.24 m left")."""
    from ..section.layer_list import beside_text, channel_title
    current = group.current
    return (f"{channel_title(group, current.dataset_id, current.name)} · "
            f"{group.shown + 1} of {len(group.channels)} · {beside_text(current.offset)}")


class View3dDialog(QDialog):
    """The store's profiles with their models and boreholes; ``choice()`` gives the ticks,
    representations and options. Profiles in ``local`` (no real heights) are listed greyed
    out, saying why; a profile not in ``with_boreholes`` (None: every profile may have
    some) nor in ``with_soundings`` has no Boreholes entry; one in ``with_soundings`` names
    its soundings there (one tick for both). ``applied`` is emitted by Apply and by OK (before the
    dialog closes); ``restyle_requested`` by the restyle button. ``channel_groups``: profile
    id -> the channels of its array radar while the section shows them in one row
    (``SectionDataProvider.channel_group``): they are one row here too, ticked when any of
    them was chosen, and stand for all of them."""

    applied = pyqtSignal()
    restyle_requested = pyqtSignal()

    def __init__(self, store, choice: Choice, local=(), parent=None, with_boreholes=None,
                 with_soundings=(), channel_groups=None):
        super().__init__(parent)
        groups = {pid: g for pid, g in (channel_groups or {}).items() if g is not None}
        self._swath_items: dict[str, QTreeWidgetItem] = {}
        self.setWindowTitle(TITLE)
        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(list(HEADERS))
        # "ERT02 model (Silbermann et al. 2025, BERT)": the start and the end both matter
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setToolTip("Tick a profile to show all of it")
        self.tree.setMinimumSize(420, 260)          # room for model names; grows with the dialog
        self._looks: dict[str, QComboBox] = {}
        self._look_items: dict[str, QTreeWidgetItem] = {}
        self.budget_note = QLabel()
        self.budget_note.setWordWrap(True)
        self.budget_note.setObjectName("budget_note")
        self.budget_note.hide()
        self.buttons = None                     # made below; the note sets OK and Apply
        self.stay_open = False                  # see ``_ok``
        for profile in store.profiles():
            top = QTreeWidgetItem([profile.name])
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable
                         | Qt.ItemFlag.ItemIsAutoTristate)
            self.tree.addTopLevelItem(top)
            group = groups.get(profile.id)
            members = set() if group is None else set(group.ids)
            for d in store.datasets(profile.id):
                if d.id in members:             # the swath's one row, where its first stands
                    if profile.id in self._swath_items:
                        continue
                    item = self._child(top, _swath_text(group), "swath", sorted(members),
                                       bool(members & choice.models))
                    item.setToolTip(0, SWATH_TIP)
                    self._swath_items[profile.id] = item
                    combo = self._look_combo(item, "picture", ("picture",))
                    for member in members:
                        self._looks[member] = combo
                        self._look_items[member] = item
                    continue
                if in_3d(d.kind):
                    item = self._child(top, d.name or d.id, "model", d.id,
                                       d.id in choice.models)
                    item.setToolTip(0, f"{d.name or d.id}\n{type_label(d.kind)}")
                    self._looks[d.id] = self._look_combo(item, choice.look_for(d),
                                                         representations(d))
                    self._look_items[d.id] = item
            # a section without boreholes has no entry for them (a greyed one would leave the
            # profile's own tick half-set for good)
            boreholes = with_boreholes is None or profile.id in with_boreholes
            if boreholes or profile.id in with_soundings:
                text, tip = ((BOREHOLES, BOREHOLES_TIP) if profile.id not in with_soundings
                             else (BOTH, BOTH_TIP) if boreholes else (SOUNDINGS, SOUNDINGS_TIP))
                child = self._child(top, text, "boreholes", profile.id,
                                    profile.id in choice.boreholes)
                child.setToolTip(0, tip)
            top.setExpanded(True)
            if profile.id in local:
                top.setDisabled(True)
                top.setToolTip(0, LOCAL_TIP)
        # greyed rows say why in a line everyone sees, not only in a tooltip
        n_local = sum(1 for p in store.profiles() if p.id in local)
        self.local_note = QLabel(no_heights_text(n_local, "stand in 3D"))
        self.local_note.setWordWrap(True)
        self.local_note.setObjectName("local_note")
        self.local_note.setVisible(n_local > 0)
        self.tree.itemChanged.connect(lambda *_: self._enable_looks())
        self.tree.itemChanged.connect(lambda *_: self._note_budget())
        self._enable_looks()
        self.interpretation = QCheckBox(INTERP_TEXT)
        self.interpretation.setToolTip(INTERP_TIP)
        self.interpretation.setChecked(choice.interpretation)
        self.restyle = QPushButton(RESTYLE_TEXT)
        self.restyle.setToolTip(RESTYLE_TIP)
        self.restyle.clicked.connect(self.restyle_requested.emit)
        self.sizes = QgsCollapsibleGroupBox(SIZES_TITLE)
        self.sizes.setSaveCollapsedState(False)
        self.borehole_width = _size_box(choice.borehole_width, auto_borehole_width(store),
                                        BOREHOLE_TIP)
        self.station_size = _size_box(choice.station_size, auto_station_size(store),
                                      STATION_TIP)
        form = QFormLayout(self.sizes)
        for text, box in ((BOREHOLE_LABEL, self.borehole_width),
                          (STATION_LABEL, self.station_size)):
            label = QLabel(text)
            label.setToolTip(box.toolTip())
            form.addRow(label, box)
        self.sizes.setCollapsed(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Apply
                                        | QDialogButtonBox.StandardButton.Cancel)
        add_help_button(self.buttons, "view3d")
        apply = self.buttons.button(QDialogButtonBox.StandardButton.Apply)
        apply.setToolTip(APPLY_TIP)
        apply.clicked.connect(self.applied.emit)
        self.buttons.accepted.connect(self._ok)
        self.buttons.rejected.connect(self.reject)
        self.select_all = QPushButton("Select All")
        self.select_all.setToolTip("Tick every model and every profile's boreholes")
        self.select_all.clicked.connect(lambda: self._tick_all(True))
        self.deselect_all = QPushButton("Deselect All")
        self.deselect_all.setToolTip("Untick everything: nothing is shown in 3D")
        self.deselect_all.clicked.connect(lambda: self._tick_all(False))
        ticks = QHBoxLayout()
        ticks.addWidget(self.select_all)
        ticks.addWidget(self.deselect_all)
        ticks.addStretch(1)
        self.look_all = QPushButton(LOOK_ALL_TEXT)
        self.look_all.setToolTip(LOOK_ALL_TIP)
        menu = QMenu(self.look_all)
        menu.setToolTipsVisible(True)
        for value, text, tip in LOOK_ITEMS:
            action = menu.addAction(text)
            action.setToolTip(tip)
            action.setData(value)
            action.triggered.connect(lambda _=False, v=value: self.set_all_looks(v))
        self.look_all.setMenu(menu)
        self.look_all.setEnabled(bool(self._looks))
        ticks.addWidget(self.look_all)
        interp = QHBoxLayout()
        interp.addWidget(self.interpretation, 1)
        interp.addWidget(self.restyle)
        # named parts: the documentation's picture numbers them (scripts/render_doc_images.py)
        self.tree.setObjectName("view3d_tree")
        self.select_all.setObjectName("select_all")
        self.interpretation.setObjectName("interp_check")
        self.restyle.setObjectName("restyle_button")
        self.sizes.setObjectName("sizes_box")
        apply.setObjectName("apply_button")
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.local_note)
        layout.addWidget(self.budget_note)
        layout.addLayout(ticks)
        layout.addLayout(interp)
        layout.addWidget(self.sizes)
        layout.addWidget(self.buttons)
        self._note_budget()
        set_reading_order(self)

    def _ok(self) -> None:
        # a slot of ``applied`` sets ``stay_open`` when the user chose another look in the
        # question before building cells (``ask_cells``): the dialog stays as it is then
        self.stay_open = False
        self.applied.emit()
        if not self.stay_open:
            self.accept()

    def picture_count(self) -> int:
        """The section pictures the ticks give: one per profile (one that can be shown) with
        a ticked model standing as a section picture."""
        count = 0
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.isDisabled():
                continue
            for k in range(top.childCount()):
                item = top.child(k)
                if item.checkState(0) != Qt.CheckState.Checked:
                    continue
                kind = item.data(0, _KIND)
                combo = self.tree.itemWidget(item, 1)
                if kind == "swath" or (kind == "model" and combo is not None
                                       and combo.currentData() == "picture"):
                    count += 1
                    break
        return count

    def _note_budget(self) -> None:
        """Say under the list when the ticked section pictures are drawn coarser to stay
        within the 3D view's memory; beyond what even the coarsest level holds, OK and
        Apply wait for fewer ticks and say so."""
        if self.buttons is None:                # still being built
            return
        from ..section import picture
        count = self.picture_count()
        level = picture.budget_level(count)
        too_many = level > picture.COARSEST_LEVEL
        if too_many:
            self.budget_note.setText(TOO_MANY_TEXT.format(count=count,
                                                          most=picture.most_pictures()))
        elif level:
            self.budget_note.setText(COARSER_TEXT.format(
                count=count, full=picture.full_detail_pictures()))
        self.budget_note.setVisible(level > 0)
        tip = TOO_MANY_TIP.format(count=count, most=picture.most_pictures())
        for which, usual in ((QDialogButtonBox.StandardButton.Ok, ""),
                             (QDialogButtonBox.StandardButton.Apply, APPLY_TIP)):
            button = self.buttons.button(which)
            button.setEnabled(not too_many)
            button.setToolTip(tip if too_many else usual)

    def _tick_all(self, ticked: bool) -> None:
        """Tick or untick every model and boreholes entry of the profiles that can be shown
        (a profile without real heights stays as it is)."""
        state = Qt.CheckState.Checked if ticked else Qt.CheckState.Unchecked
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.isDisabled():
                continue
            for k in range(top.childCount()):
                top.child(k).setCheckState(0, state)

    def set_all_looks(self, look: str) -> None:
        """Set every model's Show As to ``look`` where the model offers it (ticked or not, so
        a model ticked later stands the same way)."""
        for combo in self._looks.values():
            i = combo.findData(look)
            if i >= 0:
                combo.setCurrentIndex(i)

    def tick(self, models, boreholes) -> None:
        """Tick these models (dataset ids) and these profiles' boreholes (profile ids): what
        was shown from elsewhere while the dialog is open, so Apply does not take it out."""
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for k in range(top.childCount()):
                item = top.child(k)
                if item.data(0, _KIND) == "swath":
                    if set(item.data(0, _ID)) & set(models):
                        item.setCheckState(0, Qt.CheckState.Checked)
                    continue
                wanted = models if item.data(0, _KIND) == "model" else boreholes
                if item.data(0, _ID) in wanted:
                    item.setCheckState(0, Qt.CheckState.Checked)

    def sync_channels(self, channel_groups: dict) -> None:
        """Another channel of a swath is shown: its row names that one (``channel_groups``
        as given to the dialog; a swath no longer among them keeps its text)."""
        for profile_id, item in self._swath_items.items():
            group = channel_groups.get(profile_id)
            if group is not None:
                item.setText(0, _swath_text(group))

    def _enable_looks(self) -> None:
        """A model's Show As choice is open while it is ticked (on a profile with heights)."""
        for did, combo in self._looks.items():
            item = self._look_items[did]
            on = item.checkState(0) == Qt.CheckState.Checked and not item.isDisabled()
            combo.setEnabled(on)
            combo.setToolTip(LOOK_TIP if on else LOOK_OFF_TIP)

    @staticmethod
    def _child(top, text: str, kind: str, item_id: str, checked: bool) -> QTreeWidgetItem:
        item = QTreeWidgetItem([text])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setData(0, _KIND, kind)
        item.setData(0, _ID, item_id)
        top.addChild(item)
        item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        return item

    def _look_combo(self, item, look: str, offered=None) -> QComboBox:
        """The Show As combo with the ``offered`` representations (all by default; a
        reflection section has only its section picture)."""
        combo = QComboBox()
        for value, text, tip in LOOK_ITEMS:
            if offered is None or value in offered:
                combo.addItem(text, value)
                combo.setItemData(combo.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        combo.setCurrentIndex(max(0, combo.findData(look)))
        combo.currentIndexChanged.connect(lambda _i: self._note_budget())
        self.tree.setItemWidget(item, 1, combo)
        return combo

    def choice(self) -> Choice:
        models, boreholes = set(), set()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for k in range(top.childCount()):
                item = top.child(k)
                if item.checkState(0) != Qt.CheckState.Checked:
                    continue
                if item.data(0, _KIND) == "swath":
                    models.update(item.data(0, _ID))
                    continue
                (models if item.data(0, _KIND) == "model" else boreholes).add(item.data(0, _ID))
        looks = {did: combo.currentData() for did, combo in self._looks.items()}
        return Choice(frozenset(models), frozenset(boreholes), looks,
                      self.interpretation.isChecked(),
                      self.borehole_width.value() or None, self.station_size.value() or None)
