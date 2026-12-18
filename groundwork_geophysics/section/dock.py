"""Section panel: a native elevation-profile canvas fed by the workbench profile source,
with a profile chooser, layer list, vertical exaggeration and a cursor readout.

Coordinates: ``open_profile`` always sets the canvas curve in the profile's own direction,
so canvas distance == forward profile chainage (what ``cursor_moved``, ``show_cursor`` and
``SectionDataProvider.identify`` use). Keep it that way, or convert (length - s) here.
"""
from __future__ import annotations

import os
from dataclasses import replace
from functools import partial, wraps

import numpy as np
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsLineString, QgsPoint,
                       QgsProfilePoint, QgsProject, QgsSettings)
from qgis.gui import QgsElevationProfileCanvas, QgsPlotToolPan
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QLineF, QLocale, QRectF, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QKeySequence, QPen, QShortcut
from qgis.PyQt.QtWidgets import (QApplication, QComboBox, QDockWidget, QDoubleSpinBox,
                                 QGraphicsEllipseItem,
                                 QGraphicsLineItem,
                                 QToolTip,
                                 QHBoxLayout, QLabel, QMenu, QMessageBox, QSizePolicy, QSplitter,
                                 QToolButton,
                                 QVBoxLayout,
                                 QWidget)

from ..core.layout import KIND_TEXT, kind_text
from ..core.numbers import fmt_trim
from ..ids import LEGACY_ID
from .data import identify_layers
from .dock_context import context_lines
from .layer_list import FILL_TEXT, LayerList
from .map_link import cursor_xy
from .profile_source import SOURCE_ID, clear_sources, is_cleared
from .readout import format_readout
from .topo_switch import TopoSwitch
from .topography import INTERP_GROUND, waits_to_settle
from .view_extent import data_extent, headroom_px
from .view_fit import ViewFitter, keep_auto_text_whole

OBJECT_NAME = "GeophysicsWorkbenchSectionDock"
AUTO_VE = 0.0                   # the VE box's "Auto": the exaggeration that fills the panel
SPLITTER_KEY = f"{LEGACY_ID}/section/splitter"
IMAGE_DIR_KEY = f"{LEGACY_ID}/section/image_dir"   # where Save Section Image… saved last
DEFAULT_VE = AUTO_VE
#: the empty panel's hint (in the middle of the section; the line under it stays
#: empty, so that it is said once): what to do next, with the menu entries' own words
HINT_NO_PROJECT = ("No Groundwork project is open. Start one with Groundwork › New Groundwork "
                   "Project… or open one with Groundwork › Open Groundwork Project…")
HINT_NO_PROFILES = ("This project has no profiles yet: make one with Groundwork › New "
                    "Profile… or Groundwork › Add Data…")
HINT_NO_PROFILE = "Choose a profile above, or pick one on the map."
#: said once a session, when a profile with a row of channels is first shown
CHANNELS_HINT = ("Left / Right arrow keys or the wheel over the row step through the "
                 "channels.")
_CHANNELS_HINT_SHOWN = False
HINT_NO_PROFILE_LINK = ('Choose a profile above, or <a href="pick">pick one on the map</a>.')
HINT_HOVER = "Move the mouse over the section to read values."
MISSING_PROFILE = "Profile not found in the Groundwork project; it may have been deleted."
SETTLED = "Interpretation on {profile} moved onto the real surface: {n} pieces"
SETTLED_ONE = "Interpretation on {profile} moved onto the real surface: 1 piece"
SETTLE_FAILED = ("Could not move the interpretation on {profile} onto the real surface: "
                 "{error}. It is tried again when the section is refreshed.")
REFERENCE_FAILED = "Could not save the reference height: {error}. Nothing was changed."
REMEMBER_FAILED = ("Could not remember the ground line the interpretation on {profile} hangs "
                   "on: {error}. Nothing was changed; it is tried again when the section is "
                   "refreshed.")
#: after the store was written, something that follows it failed
NOT_REFRESHED = "Saved, but the view could not be refreshed: {error}"
#: what a store write raises (GDAL: RuntimeError) when the file cannot be written
STORE_ERRORS = (ValueError, OSError, RuntimeError)
#: the profile menu's 3D view entries
LOOK_3D_TEXT = "Look at Profile in 3D"
CUT_3D_TEXT = "Cut 3D View Along Profile"
UNCUT_3D_TEXT = "Remove 3D Cut"
SHOW_3D_TEXT = "Show in 3D…"
VIEW3D_BUTTON_TEXT = "3D"
VIEW3D_BUTTON_TIP = "The open profile in QGIS's 3D view: look at it, cut the view along it"
PREVIOUS_TIP = "Previous profile (Page Up)"
NEXT_TIP = "Next profile (Page Down)"
FIRST_TIP = "This is the first profile"
LAST_TIP = "This is the last profile"
NO_PROFILES_TIP = "No profiles yet: make one with New Profile… or Add Data…"
IMAGE_TIP = "Copy the section as a picture, or save it as a PNG file"
IMAGE_OFF_TIP = "Open a profile first; then its section can be copied or saved as a picture"
COPY_IMAGE_TEXT = "Copy Section Image"
SAVE_IMAGE_TEXT = "Save Section Image…"
ZOOM_MAP_TEXT = "Zoom Map to Profile"
READING = "Reading {name} ({done} of {total})…"
INTERPOLATING = "Interpolating {name}…"
#: ms: how often the panel looks whether a model is still being gridded while it draws (a
#: section that is made faster than this never shows the line)
WORKING_MS = 400
READ_CANCELLED = "Reading was cancelled. Open the profile again to read it."
REFRESH_WEB_TEXT = "Refresh Web Layers"
REFRESH_WEB_TIP = ("Fetch the strips from web layers (e.g. a survey's live geology) again: "
                   "they are remembered per profile")
ZOOM_MAP_TIP = "Zoom the map to the open profile's line"
ZOOM_MAP_OFF_TIP = "Open a profile first; then this zooms the map to its line"
HIDE_IN_SECTION = "Hide in Section"
SHOW_IN_SECTION = "Show in Section"
APPLIED_ALL = ("Style applied to {n} other {what}(s) of the project. Ctrl+Z in the "
               "panel takes it back.")
#: Apply Style to All Sections on a fill between soundings
FILL_ALL_QUESTION = ("{n} other profile(s) show these soundings but have no fill between "
                     "them yet.\n\nAdd the fill there too, with this style? The soundings are "
                     "not changed, and Remove from Profile… on a fill takes it away again.")
FILL_ALL_ADD = "Add Fills and Apply"
FILL_ALL_ONLY = "Existing Fills Only"
FILLS_ADDED = "Fill added on {n} profile(s)."
FILL_NO_OTHER = ("No other profile shows two or more of these soundings, so there is no "
                 "other fill to style.")
NO_ID_TIP = "This borehole has no id in its layer, so it cannot be hidden on its own."
FILL_TIP = ("Add a layer to this profile that fills between these soundings, coloured like "
            "a model")
#: the column menu's Fill Between Soundings once the fill exists: ticked while its layer is
#: shown; a click hides or shows it (its row's tick box, the same state)
FILL_HIDE_TIP = ("Hide the fill between these soundings: its layer stays in the Layers list, "
                 "unticked")
FILL_SHOW_TIP = "Show the fill between these soundings again: ticks its layer in the Layers list"
FILL_HIDDEN = ("The fill is hidden. Its layer “{name}” stays in the Layers list: tick it to "
               "show the fill again, or remove it there.")
FILL_SHOWN = "The fill “{name}” is shown again."


def hidden_words(boreholes: bool = True, soundings: bool = False) -> str:
    """What is hidden: "Boreholes", "Soundings" or "Boreholes and Soundings"."""
    words = [w for w, on in (("Boreholes", boreholes), ("Soundings", soundings)) if on]
    return " and ".join(words) or "Boreholes"


def counted(boreholes: int, soundings: int) -> str:
    """"2 boreholes and 1 sounding": what is counted, per kind (none left out)."""
    return " and ".join(f"{n} {one if n == 1 else many}" for n, one, many in (
        (boreholes, "borehole", "boreholes"), (soundings, "sounding", "soundings")) if n)


def show_hidden_text(count: int, boreholes: bool = True, soundings: bool = False) -> str:
    return f"Show Hidden {hidden_words(boreholes, soundings)} ({count})"


def one_pass(method):
    """``method`` of a widget with a ``provider``, its questions to the project store asked in
    one pass (``ProjectStore.reading``): the file is opened once, and what a redraw asks again
    and again is read once. Only for work that never waits for the user (no dialog)."""
    @wraps(method)
    def call(self, *args, **kwargs):
        reading = getattr(getattr(getattr(self, "provider", None), "store", None),
                          "reading", None)
        if reading is None:
            return method(self, *args, **kwargs)
        with reading():
            return method(self, *args, **kwargs)
    return call


def _registered_source_for(provider):
    source = QgsApplication.profileSourceRegistry().findSourceById(SOURCE_ID)
    return source if getattr(source, "provider", None) is provider else None


LOCAL_INFO = "Local section: no heights yet, values are depth below the surface"
#: the line under the section while the ground differs from the interpretation's
GROUND_CHANGED = "The ground line changed since this interpretation was drawn (by up to {x} m)."
#: beside that line while pieces of the open profile are switched off in the Layers panel
HIDDEN_NOTE = "{n} interpretation pieces hidden by layer visibility"
HIDDEN_NOTE_ONE = "1 interpretation piece hidden by layer visibility"
HIDDEN_TIP = ("Switched off in QGIS's Layers panel: tick the interpretation layer, its group "
              "or its symbol there to show them again")


class Readout(QLabel):
    """One line under the section. Its text never sizes the panel (a long readout over
    cores or crossings widened the panel, and the locked-scale canvas seemed to zoom in);
    what does not fit is cut off, and the tooltip shows it all.

    ``wrap_to`` > ``lines``: a text too long for its lines is wrapped onto up to ``wrap_to``
    lines (the last one cut with "…"), the label taller by as many lines; it gets lower again
    only with ``reset_lines`` (the canvas, re-fitted to a lower label, could change the text
    again and the label would swing between two heights). ``text()`` is the whole text."""

    def __init__(self, lines: int = 2, wrap_to: int = 0):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(1)
        self._full = ""
        self._lines = self._shown_lines = lines
        self._wrap_to = max(lines, wrap_to)
        if wrap_to > lines:
            self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        # always two lines tall: a second line (e.g. over a borehole) must not shrink the
        # canvas, which would re-fit the section while the user reads it
        self._set_lines(lines)

    def _set_lines(self, n: int) -> None:
        self._shown_lines = n
        self.setFixedHeight(n * self.fontMetrics().lineSpacing() + 4)

    def text(self) -> str:                      # the whole text, also when it is wrapped
        return self._full

    def setText(self, text):
        self._full = text
        self.setToolTip(text)
        self._fit()

    def reset_lines(self) -> None:
        """As low as its own lines again (the next text decides whether it wraps)."""
        if self._shown_lines != self._lines:
            self._set_lines(self._lines)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._wrap_to > self._lines and event.size().width() != event.oldSize().width():
            self.reset_lines()                  # another width: wrapped anew (the canvas's
                                                # re-fit changes heights only)

    def _fit(self) -> None:
        text = self._full
        if self._wrap_to <= self._lines or not text:
            super().setText(text)
            return
        lines = _wrapped(text, self.font(), max(1, self.contentsRect().width()))
        need = min(self._wrap_to, len(lines))
        if need > self._shown_lines:
            self._set_lines(need)
        n = self._shown_lines
        shown = [part for _start, part in lines[:n]]
        if len(lines) > n:                      # the last line shown takes the rest, cut
            shown[-1] = self.fontMetrics().elidedText(
                text[lines[n - 1][0]:], Qt.TextElideMode.ElideRight,
                max(1, self.contentsRect().width()))
        super().setText("\n".join(shown))


def _wrapped(text: str, font, width: int) -> list[tuple[int, str]]:
    """``text`` broken into lines of at most ``width`` pixels in ``font``, at word
    boundaries (as a label with word wrap breaks it): (where each starts, its text)."""
    from qgis.PyQt.QtGui import QTextLayout, QTextOption
    layout = QTextLayout(text, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WordWrap)
    layout.setTextOption(option)
    layout.beginLayout()
    lines = []
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(width)
        start = line.textStart()
        lines.append((start, text[start:start + line.textLength()].rstrip()))
    layout.endLayout()
    return lines or [(0, text)]


class SectionDock(QDockWidget):
    _reader = None                              # a ModelReader: models read in the background
    _working_text = None                        # the readout's "Interpolating …" line
    _wanted = None                              # (profile id, name, token) read before it opens
    _refresh_token = None                       # the read a refresh waits for
    cursor_moved = pyqtSignal(float, float)     # forward chainage, elevation
    cursor_left = pyqtSignal()                  # the mouse left the section
    profile_changed = pyqtSignal(object)        # open profile id, or None when closed
    borehole_clicked = pyqtSignal(int, str)     # (borehole entry, label): open the viewer
    sounding_clicked = pyqtSignal(int, str)     # (sounding entry, label): open the viewer
    #: the shown stretch of the section changed (zoom, pan, resize): ``visible_stretch()``
    section_view_changed = pyqtSignal()
    rename_requested = pyqtSignal(str)          # profile id: "Profile Properties…"
    delete_requested = pyqtSignal(str)          # profile id: "Delete Profile…"
    #: (profile id, "look" | "cut" | "uncut" | "dialog"): the 3D button's and profile
    #: menu's entries
    view3d_requested = pyqtSignal(str, str)
    zoom_map_requested = pyqtSignal(str)        # profile id: "Zoom Map to Profile"
    #: (profile id, dataset id): another channel of an array radar is shown on the profile
    #: (``shown_channel`` says which and how far beside the line); the dataset id is None
    #: when the profile's channels became separate layers or one row again
    channel_changed = pyqtSignal(str, object)

    def __init__(self, parent=None):
        super().__init__("Geophysics section", parent)
        self.setObjectName(OBJECT_NAME)
        self.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea
                             | Qt.DockWidgetArea.TopDockWidgetArea)
        self.provider = None
        self._source = None
        self._profile = None
        self._typed_ve: dict[str, float] = {}   # profile id -> exaggeration typed for it
        self._layers = None                     # cached provider.layers() of the open profile
        self._ctx = None                        # cached (context items, station line), dock_context
        self._topo = None
        self._coverage = None                   # (min, max) station chainage, with _topo
        self._cursor_s = None
        self._cursor_z = None                   # elevation of a cursor from the 3D view
        self._click_pos = None
        #: another channel was shown and nothing else changed since: the view's extent is
        #: the one kept in ``_extent_kept`` (every channel counts in it, shown or not)
        self._stepping = False
        self._extent_kept = None
        self.details_popup = None               # details with an "Open in borehole viewer" link
        #: set by the plugin: () -> whether a 3D view is cut along a profile, or None in a
        #: QGIS without 3D views; unset or None leaves the 3D entries out of the profile menu
        self.view3d_cut_active = None

        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(180)
        self.profile_combo.currentIndexChanged.connect(self._combo_changed)
        self.profile_combo.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.profile_combo.customContextMenuRequested.connect(self._show_profile_menu)
        self.profile_combo.setToolTip("Right-click for the profile's properties or to delete it")
        self.topo = TopoSwitch(self)
        self.topo_combo = self.topo.combo
        self.ve_spin = QDoubleSpinBox()
        self.ve_spin.setRange(AUTO_VE, 20.0)
        self.ve_spin.setDecimals(1)
        self.ve_spin.setSingleStep(0.5)
        self.ve_spin.setSpecialValueText("Auto")     # the minimum: fill the panel
        self.ve_spin.setValue(DEFAULT_VE)
        self.ve_spin.setSuffix(" ×")
        self.ve_spin.setToolTip("Vertical exaggeration (Auto: fill the panel)")
        keep_auto_text_whole(self.ve_spin)
        self.ve_spin.valueChanged.connect(self._ve_changed)
        zoom_button = QToolButton()
        zoom_button.setText("Zoom Full")
        zoom_button.setToolTip("Show the whole section in the panel")
        zoom_button.clicked.connect(self.zoom_full)

        self.canvas = QgsElevationProfileCanvas()
        QgsApplication.profileSourceRegistry().profileSourceRegistered.connect(
            self._keep_own_source)
        self.canvas.setProject(QgsProject.instance())
        self.canvas.setLockAxisScales(True)
        self.canvas.setMinimumHeight(180)
        # a plot tool must be installed or canvasPointHovered never fires (ADR 0001)
        self._pan_tool = QgsPlotToolPan(self.canvas)
        self.canvas.setTool(self._pan_tool)
        self.canvas.canvasPointHovered.connect(self._hovered)
        self.fit = ViewFitter(self.canvas, self.ve_spin, self._fit_extent, self._update_guide,
                              self, self._fit_headroom)
        self.canvas.activeJobCountChanged.connect(self._jobs_changed)
        self.canvas.plotAreaChanged.connect(self._update_guide)
        self.canvas.scaleChanged.connect(self._update_guide)
        self.canvas.plotAreaChanged.connect(self.section_view_changed)
        self.canvas.scaleChanged.connect(self.section_view_changed)
        # a fit or restore changes the view several times: the line is worked out once after
        self._info_timer = QTimer(self)
        self._info_timer.setSingleShot(True)
        self._info_timer.timeout.connect(self._show_info)
        self.section_view_changed.connect(self._queue_info)
        self.canvas.installEventFilter(self)
        self.canvas.viewport().installEventFilter(self)
        # over the section while the channel on screen has no file to be drawn from
        self.missing_hint = QLabel(self.canvas)
        self.missing_hint.setObjectName("missing_hint")
        self.missing_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.missing_hint.setWordWrap(True)
        self.missing_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.missing_hint.hide()
        self.guide_line = QGraphicsLineItem()
        pen = QPen(QColor(200, 0, 0), 1.5, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        self.guide_line.setPen(pen)
        self.guide_line.setZValue(1000)
        self.guide_line.hide()
        self.canvas.scene().addItem(self.guide_line)
        # where the 3D view's mouse points: a small ring on the guide, in its pen
        self.cursor_marker = QGraphicsEllipseItem(-5.0, -5.0, 10.0, 10.0)
        ring = QPen(pen)
        ring.setStyle(Qt.PenStyle.SolidLine)
        self.cursor_marker.setPen(ring)
        self.cursor_marker.setZValue(1001)
        self.cursor_marker.hide()
        self.canvas.scene().addItem(self.cursor_marker)
        self._pin_scene_rect()

        self.layer_list = LayerList()
        self.layer_list.hide_empty_text()       # nothing open yet
        self.layer_list.apply_all_requested.connect(self.apply_style_to_all)
        self.layer_list.style_changed.connect(self._layers_changed)
        self.layer_list.dataset_removed.connect(self._layers_changed)
        self.layer_list.fill_requested.connect(self.add_fill)
        self.layer_list.channel_shown.connect(self._sync_missing_hint)
        self.layer_list.channel_shown.connect(self._channels_hint)
        self._reveal: str | None = None         # a fill just added: its row is shown
        self._added_text: str | None = None     # the readout's "… added" line, while news
        self.readout = Readout()
        self._reference_error: str | None = None     # set while a reference step applies
        self.readout.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # which electrodes are shown, local section: a long text wraps onto a second line
        self.info = Readout(lines=1, wrap_to=2)
        self.info.hide()
        from ..ui.notes import ERROR, NoteLabel, mute
        # beside it: how many pieces of the open profile are switched off in QGIS's Layers
        # panel, so that the section never looks empty without a reason
        self.hidden_note = NoteLabel(kind=None)
        mute(self.hidden_note)
        self.hidden_note.setToolTip(HIDDEN_TIP)
        self.hidden_note.hide()
        self.errors = NoteLabel(kind=ERROR)
        self.errors.setWordWrap(True)
        self.errors.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.errors.hide()

        top = QHBoxLayout()
        top.addWidget(QLabel("Profile"))
        # step through the profiles in list order: arrows beside the list, Page Up / Down
        self.previous_button, self.next_button = QToolButton(), QToolButton()
        self.previous_button.setArrowType(Qt.ArrowType.LeftArrow)
        self.next_button.setArrowType(Qt.ArrowType.RightArrow)
        for button, step in ((self.previous_button, -1), (self.next_button, 1)):
            button.setAutoRaise(True)
            button.clicked.connect(self._step_previous if step < 0 else self._step_next)
        self.previous_shortcut = QShortcut(QKeySequence("PgUp"), self)
        self.next_shortcut = QShortcut(QKeySequence("PgDown"), self)
        for shortcut, slot in ((self.previous_shortcut, self._step_previous),
                               (self.next_shortcut, self._step_next)):
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)
        # the channels of an array radar: Shift with the same keys (the arrows are in the
        # channels' row of the Layers list)
        from .channel_warm import ChannelWarmer
        from .layer_list import NEXT_CHANNEL_KEY, PREVIOUS_CHANNEL_KEY
        self.previous_channel_shortcut = QShortcut(QKeySequence(PREVIOUS_CHANNEL_KEY), self)
        self.next_channel_shortcut = QShortcut(QKeySequence(NEXT_CHANNEL_KEY), self)
        for shortcut, step in ((self.previous_channel_shortcut, -1),
                               (self.next_channel_shortcut, 1)):
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(partial(self.step_channel, step))
        # the arrow keys too, on a profile with a row of channels and while no field, list or
        # slider of the panel has the keyboard (``_sync_arrow_keys``): elsewhere the keys
        # stay what they are
        from .layer_list import NEXT_CHANNEL_ARROW, PREVIOUS_CHANNEL_ARROW
        self.previous_arrow_shortcut = QShortcut(QKeySequence(PREVIOUS_CHANNEL_ARROW), self)
        self.next_arrow_shortcut = QShortcut(QKeySequence(NEXT_CHANNEL_ARROW), self)
        for shortcut, step in ((self.previous_arrow_shortcut, -1),
                               (self.next_arrow_shortcut, 1)):
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.setEnabled(False)
            shortcut.activated.connect(partial(self._arrow_step, step))
        QApplication.instance().focusChanged.connect(self._sync_arrow_keys)
        self._warmer = ChannelWarmer()
        #: the radar pictures a drawing is about to show, made while the section still
        #: shows the last drawing (``_draw_when_ready``)
        self._preparer = ChannelWarmer()
        self._prepare_token = None
        self._warmed_at: tuple | None = None    # (profile id, channel index) warmed around
        self._channel_timer = QTimer(self)     # steps in a burst: one drawing, the last
        self._channel_timer.setSingleShot(True)
        self._channel_timer.timeout.connect(self._draw_channel)
        top.addWidget(self.previous_button)
        top.addWidget(self.profile_combo)
        top.addWidget(self.next_button)
        # Pick on Map next to the list (the plugin gives it its map tool action)
        self.pick_button = QToolButton()
        self.pick_button.setAutoRaise(True)
        top.addWidget(self.pick_button)
        # the map follows the panel: zoom it to the open profile's line
        self.zoom_map_button = QToolButton()
        self.zoom_map_button.setAutoRaise(True)
        self.zoom_map_button.setIcon(QgsApplication.getThemeIcon("/mActionZoomToSelected.svg"))
        self.zoom_map_button.setText(ZOOM_MAP_TEXT)
        self.zoom_map_button.clicked.connect(self._zoom_map)
        self.profile_changed.connect(self._sync_zoom_map)
        self.profile_changed.connect(self._sync_steps)
        self.profile_changed.connect(self._interp_hidden_changed)
        self._sync_zoom_map()
        self._sync_steps()
        top.addWidget(self.zoom_map_button)
        # the open profile in QGIS's 3D view: a drop-down, filled when it opens
        self.view3d_button = QToolButton()
        self.view3d_button.setText(VIEW3D_BUTTON_TEXT)
        self.view3d_button.setToolTip(VIEW3D_BUTTON_TIP)
        self.view3d_button.setAutoRaise(True)
        self.view3d_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.view3d_menu = QMenu(self.view3d_button)
        self.view3d_menu.aboutToShow.connect(self._fill_view3d_menu)
        self.view3d_button.setMenu(self.view3d_menu)
        self.view3d_button.hide()               # shown by the plugin where QGIS has 3D views
        top.addWidget(self.view3d_button)
        top.addWidget(self.topo.label)
        top.addWidget(self.topo_combo)
        top.addWidget(self.topo.reference_button)
        top.addStretch(1)
        top.addWidget(QLabel("Vertical exaggeration"))
        top.addWidget(self.ve_spin)
        top.addWidget(zoom_button)
        # the section as a picture: for an e-mail or a report, without making a plate
        self.image_button = QToolButton()
        self.image_button.setAutoRaise(True)
        self.image_button.setIcon(QgsApplication.getThemeIcon("/mActionSaveMapAsImage.svg"))
        self.image_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        image_menu = QMenu(self.image_button)
        image_menu.addAction(COPY_IMAGE_TEXT).triggered.connect(self.copy_image)
        image_menu.addAction(SAVE_IMAGE_TEXT).triggered.connect(self._save_image_clicked)
        self.image_button.setMenu(image_menu)
        self.profile_changed.connect(self._sync_image)
        self._sync_image()
        top.addWidget(self.image_button)
        # an empty panel says what to do instead of showing empty axes
        self.empty_hint = QLabel(HINT_NO_PROFILE)
        self.empty_hint.linkActivated.connect(self._hint_link)
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setMinimumHeight(180)
        view = QWidget()
        view_layout = QVBoxLayout(view)
        view_layout.setContentsMargins(0, 0, 0, 0)
        view_layout.addWidget(self.canvas)
        view_layout.addWidget(self.empty_hint)
        self.canvas.hide()
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(view)
        splitter.addWidget(self.layer_list)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setCollapsible(0, False)
        self.splitter = splitter
        state = QgsSettings().value(SPLITTER_KEY)       # the width the user dragged to
        if state is not None and splitter.restoreState(state):
            self.layer_list.sized_by_user = True
        splitter.splitterMoved.connect(self._splitter_moved)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(top)
        from .interp_controller import InterpController
        self.interp = InterpController(self)
        # one setting of a radargram or of the open profile for other profiles: the row
        # menu's Apply to Other Profiles, the Reference Height dialog's tick and the last
        # entry of the Topography list
        from .apply_others import ApplyOthers
        self.apply_others = ApplyOthers(self)
        self.layer_list.apply_others = self.apply_others
        # Ctrl+Z / Ctrl+Y (and Ctrl+Shift+Z) while the panel has focus, as in QGIS
        stack = self.interp.undo.stack
        self.undo_shortcut = QShortcut(QKeySequence("Ctrl+Z"), self)
        self.redo_shortcut = QShortcut(QKeySequence("Ctrl+Y"), self)
        self.redo_shortcut_alt = QShortcut(QKeySequence("Ctrl+Shift+Z"), self)
        for shortcut, slot in ((self.undo_shortcut, stack.undo), (self.redo_shortcut, stack.redo),
                               (self.redo_shortcut_alt, stack.redo)):
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)
        layout.addLayout(self.interp.bar)
        layout.addWidget(splitter, 1)
        info_row = QHBoxLayout()
        info_row.addWidget(self.info, 1)
        info_row.addWidget(self.hidden_note)
        layout.addLayout(info_row)
        layout.addWidget(self.readout)
        layout.addWidget(self.errors)
        self.setWidget(body)

        self._working_timer = QTimer(self)
        self._working_timer.setInterval(WORKING_MS)
        self._working_timer.timeout.connect(self._say_working)
        self._refresh_timer = QTimer(self)      # coalesces bursts of provider changes
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._refresh_now)
        self._interp_timer = QTimer(self)       # an interpretation edit: the section only
        self._interp_timer.setSingleShot(True)
        self._interp_timer.timeout.connect(self._redraw_interp)
        self._set_hint()

    # -- provider ----------------------------------------------------------------------------
    def set_provider(self, provider, source=None) -> None:
        """Show ``provider``'s profiles (``None`` clears the panel). ``source`` is the
        registered profile source for it; when omitted the registry is searched. The old
        source is detached from the canvas first, so it can be unregistered afterwards."""
        if self.provider is not None:
            self.provider.active_profile_id = None
            if self._on_provider_changed in self.provider.on_change:
                self.provider.on_change.remove(self._on_provider_changed)
            if self._on_channel in self.provider.on_channel:
                self.provider.on_channel.remove(self._on_channel)
            if self._reload_interp_layers in self.provider.on_interp_rebuilt:
                self.provider.on_interp_rebuilt.remove(self._reload_interp_layers)
            if self._on_interp_changed in self.provider.on_interp_change:
                self.provider.on_interp_change.remove(self._on_interp_changed)
            if self._on_interp_changed in self.provider.on_interp_shown:
                self.provider.on_interp_shown.remove(self._on_interp_changed)
            if self._interp_hidden_changed in self.provider.on_interp_hidden:
                self.provider.on_interp_hidden.remove(self._interp_hidden_changed)
        clear_sources(self.canvas)
        self._refresh_timer.stop()
        self._interp_timer.stop()
        self._channel_timer.stop()
        self._warmer.cancel()
        self._stop_preparing()
        self.provider = provider
        self._typed_ve.clear()                  # another project's profiles
        self._source = None
        self.set_reader(None)
        self._close_profile()
        if provider is not None:
            self._source = source if source is not None else _registered_source_for(provider)
            provider.on_change.append(self._on_provider_changed)
            provider.on_channel.append(self._on_channel)
            provider.on_interp_rebuilt.append(self._reload_interp_layers)
            provider.on_interp_change.append(self._on_interp_changed)
            # a tick in QGIS's Layers panel: the section only, as after an edit
            provider.on_interp_shown.append(self._on_interp_changed)
            provider.on_interp_hidden.append(self._interp_hidden_changed)
            if self._source is not None:
                self.canvas.setSources([self._source])
        self._fill_combo()
        self._set_hint()

    def _splitter_moved(self, *_args) -> None:
        """The user dragged the handle beside the Layers list: keep that width (also for
        the next session), and stop the list widening by itself."""
        self.layer_list.sized_by_user = True
        QgsSettings().setValue(SPLITTER_KEY, self.splitter.saveState())

    def set_reader(self, reader) -> None:
        """Read models in the background with ``reader`` (a ``ModelReader`` of this panel's
        provider); None: read them on the main thread, as tests and plates do."""
        old = getattr(self, "_reader", None)
        if old is not None:
            try:
                old.progress.disconnect(self._reading_progress)
            except (TypeError, RuntimeError):
                pass
        self._reader = reader
        self._wanted = None                     # the profile being read before it opens
        if reader is not None:
            reader.progress.connect(self._reading_progress)

    @property
    def reader(self):
        return getattr(self, "_reader", None)

    @reader.setter
    def reader(self, value) -> None:
        self.set_reader(value)

    def _reading_progress(self, done: int, total: int, _name: str) -> None:
        if sip.isdeleted(self):                 # the panel went while a task read
            return
        if self._wanted is not None:
            self.readout.setText(READING.format(name=self._wanted[1], done=done, total=total))

    def _read_first(self, profile, then) -> int | None:
        """Read ``profile``'s models in the background and call ``then(ok)`` on the main
        thread (perhaps at once); the number of reads, or None when there is nothing to read
        (or no reader)."""
        if self.reader is None:
            return None
        total = len(self.provider.unread([profile.id], every_channel=True))
        if not self.reader.request([profile.id], then, every_channel=True):
            return None
        return total

    def _opened_after_read(self, profile_id: str, token, after, ok: bool) -> None:
        if sip.isdeleted(self):                 # the panel went while a task read
            return
        if self._wanted is None or self._wanted[2] is not token:
            return                              # another profile was chosen meanwhile
        self._wanted = None
        if ok and self.provider is not None:
            self.open_profile(profile_id, after)
            return
        self.readout.setText(READ_CANCELLED)
        self._fill_combo()                      # the list shows what is open again

    def _keep_own_source(self, *_args) -> None:
        """QGIS adds every newly registered profile source (e.g. a plate frame's) to every
        profile canvas: the panel draws its own source only."""
        if self._source is None:
            return
        own = self._source.profileSourceId()
        if [s.profileSourceId() for s in self.canvas.sources()] != [own]:
            self.canvas.setSources([self._source])

    def _on_provider_changed(self) -> None:
        if not sip.isdeleted(self):
            self._refresh_timer.start(0)

    def _on_interp_changed(self) -> None:
        if not sip.isdeleted(self):
            self._interp_timer.start(0)

    @one_pass
    def _redraw_interp(self) -> None:
        """Only the interpretation changed (``SectionDataProvider.notify_interp``): the
        section is drawn again and the line under it (whether the ground line changed under
        the interpretation) said again; the profile list, the Layers list and the models
        stay as they are, nothing is read or placed again."""
        if self.provider is None or self._profile is None or self._wanted is not None:
            return                              # nothing open, or another one opens soon
        if self._refresh_timer.isActive():
            return                              # a whole refresh is on its way: drawn there
        self._update_info()
        self.canvas.refresh()

    def _interp_hidden_changed(self, profile_id=None) -> None:
        """What of the interpretation the section leaves out changed (switched off in QGIS's
        Layers panel): the note beside the info line says how many pieces; a hidden piece is
        neither selected nor snapped to."""
        if sip.isdeleted(self) or not hasattr(self, "hidden_note"):
            return
        current = self.current_profile_id() if self._profile is not None else None
        if profile_id is not None and profile_id != current:
            return
        hidden = self.provider.hidden_pieces(current) \
            if self.provider is not None and current is not None else {}
        n = len(hidden)
        self.hidden_note.setText("" if not n else HIDDEN_NOTE_ONE if n == 1
                                 else HIDDEN_NOTE.format(n=QLocale().toString(n)))
        self.hidden_note.setVisible(bool(n))
        # the tooltip names what is switched off, as the Layers panel names it
        why = [f"{w[:1].upper()}{w[1:]}." for w in sorted(set(hidden.values()))]
        self.hidden_note.setToolTip("\n".join([HIDDEN_TIP] + why) if why else HIDDEN_TIP)
        interp = getattr(self, "interp", None)
        if interp is None:
            return
        interp._targets = None                  # snapped to: only what is drawn
        tool = self.canvas.tool()
        selected = getattr(tool, "selected", None)
        if selected is not None and selected.id in hidden and \
                getattr(tool, "_drag", None) is None:
            tool.select(None)

    # -- the channels of an array radar ----------------------------------------------------------
    def shown_channel(self):
        """The channel of the open profile's array radar that the section shows
        (``core.channel_group.Channel``: its ``dataset_id`` and its ``offset`` beside the
        line in m, positive to the left of the line's direction); None when the profile has
        no channel group or shows its channels as separate layers. ``channel_changed`` tells
        when it changes."""
        if self.provider is None or self._profile is None:
            return None
        return self.provider.shown_channel(self._profile.id)

    def step_channel(self, step: int, *_args) -> bool:
        """Show the channel ``step`` places on in the open profile's row of channels
        (negative: the previous ones); False at the end of the swath or without channels."""
        if self.provider is None or self._profile is None:
            return False
        return self.layer_list.step_channel(step)

    def _sync_arrow_keys(self, *_args) -> None:
        """The arrow keys step through the channels only where they have no other job: the
        open profile has a row of channels and the keyboard is not in a field, a list or a
        slider."""
        if sip.isdeleted(self) or "layer_list" not in self.__dict__:
            return
        from .layer_list import TYPED_IN
        on = self.layer_list.has_channel_row() and \
            not isinstance(QApplication.focusWidget(), TYPED_IN)
        for shortcut in (self.previous_arrow_shortcut, self.next_arrow_shortcut):
            if shortcut.isEnabled() != on:
                shortcut.setEnabled(on)

    def _tool_busy(self) -> bool:
        """Whether a drawing or editing tool is in the middle of an action (points set and
        not finished, a vertex being dragged, a mouse button held)."""
        tool = self.canvas.tool()
        return bool(getattr(tool, "points", None)) or \
            getattr(tool, "_preview", None) is not None or \
            QApplication.mouseButtons() != Qt.MouseButton.NoButton

    def _arrow_step(self, step: int) -> bool:
        """An arrow key: the previous or the next channel, unless a tool is in the middle of
        an action."""
        if self._tool_busy():
            return False
        return self.step_channel(step)

    def _on_channel(self, profile_id: str, dataset_id) -> None:
        """The provider shows another channel: the open profile's row and section follow at
        once, from what was last drawn (nothing is read or gathered again; the view stays)."""
        if sip.isdeleted(self):
            return
        if dataset_id is not None and self._profile is not None \
                and self._profile.id == profile_id:
            if self._layers is not None and not self._refresh_timer.isActive():
                self.layer_list.sync_channels()     # the same layer objects as ``_layers``
                self._stepping = True
                self._channel_timer.start(0)
            else:                               # a change is on its way: drawn with it
                self._refresh_timer.start(0)
        self.channel_changed.emit(profile_id, dataset_id)

    def _draw_channel(self) -> None:
        if self.provider is not None and self._profile is not None:
            self._draw_when_ready()

    # -- radar pictures made before they are drawn ----------------------------------------------
    def _prepares(self) -> bool:
        """Whether a drawing waits for its radar pictures in the background while the section
        shows the last one: where the panel reads in the background (in QGIS). Without a
        reader (tests, plates) the canvas is drawn at once, as asked."""
        return self.reader is not None

    def _pictures_to_make(self) -> list:
        """The radar sections the next drawing shows whose pictures are not in memory: the
        visible trace layers of the open profile, the shown channel of an array as it is
        drawn."""
        if self.provider is None or self._profile is None or self._layers is None:
            return []
        from .display_render import has_picture
        try:
            group = self.provider.channel_group(self._profile.id)
        except Exception:                       # noqa: BLE001 - drawn as it comes then
            return []
        shown = None if group is None else group.current.dataset_id
        wanted = []
        for la in self._layers:
            if la.traces is None or la.mesh is not None or la.error is not None \
                    or la.style.scale is None:
                continue
            if group is not None and group.index_of(la.dataset.id) is not None:
                if la.dataset.id != shown or not self.provider.style(shown).visible:
                    continue
                la = replace(la, style=replace(la.style, visible=True))
            elif not la.style.visible:
                continue
            if not has_picture(la):
                wanted.append(la)
        return wanted

    def _draw_when_ready(self) -> None:
        """Draw the section again. A radar picture it needs that is not made yet (another
        gain, a channel not made ahead) is made in the background first, and the section
        keeps showing the last drawing until it is ready; the channels next to the shown one
        are made only after that (``_warm_channels``)."""
        self._prepare_token = None
        wanted = self._pictures_to_make() if self._prepares() else []
        if not wanted:
            self._preparer.cancel()
            self.canvas.refresh()
            return
        self._warmer.cancel()                   # what is shown first; the neighbours after
        token = self._prepare_token = object()
        self._preparer.request(wanted, partial(self._prepared, token))

    def _prepared(self, token) -> None:
        if sip.isdeleted(self) or token is not self._prepare_token:
            return                              # the panel went, or another drawing is due
        self._prepare_token = None
        if self.provider is not None and self._profile is not None:
            self.canvas.refresh()

    def _stop_preparing(self) -> None:
        self._prepare_token = None
        self._preparer.cancel()

    def _warm_channels(self) -> None:
        """After a drawing: make the pictures of the channels next to the shown one in the
        background, so that the next step has nothing to work out; the one in the direction
        of the last step first. Channels with more samples than
        ``display_render.PRELOAD_MAX_BYTES`` are left to their own step."""
        if self.provider is None or self._profile is None or self._layers is None:
            return
        if self._prepare_token is not None:
            return                              # the shown picture is still being made
        from .display_render import can_preload, has_picture
        try:
            group = self.provider.channel_group(self._profile.id)
        except Exception:                       # never from a drawing's end
            return
        if group is None:
            return
        here = group.index_of(group.current.dataset_id)
        before = self._warmed_at
        self._warmed_at = (self._profile.id, here)
        neighbours = group.neighbours()
        if before is not None and before[0] == self._profile.id and here is not None \
                and before[1] is not None and here > before[1]:
            neighbours = neighbours[::-1]       # stepping on: the next one first
        by_id = {la.dataset.id: la for la in self._layers}
        wanted = []
        for channel in neighbours:
            la = by_id.get(channel.dataset_id)
            if la is None or not can_preload(la):
                continue
            as_shown = replace(la, style=replace(la.style, visible=True))
            if not has_picture(as_shown):
                wanted.append(as_shown)
        self._warmer.request(wanted)

    @one_pass
    def _refresh_now(self) -> None:
        if self.provider is None:
            return
        self._layers = self._ctx = None
        self._stepping = False
        self._fill_combo()
        self.topo.sync()
        if self._profile is None and self._wanted is None:
            self._set_hint()                    # the first profile made, or the last deleted
        if self._profile is None or self._wanted is not None:
            return                              # nothing open, or another one opens soon
        try:
            profile = self.provider.store.profile(self._profile.id)
        except KeyError:                        # profile deleted from the project
            self._close_profile()
            self._set_hint()
            return
        token = self._refresh_token = object()
        if self._read_first(profile, partial(self._refreshed_after_read, token)) is not None:
            return                              # drawn again when the new data are read
        self._refresh_token = None
        settled = self._settle(profile)
        if not np.array_equal(profile.xy, self._profile.xy):
            self._profile = profile
            self._set_curve(profile)
        with self.provider.store.reading():     # one store pass for the list, notes, drawing
            self._sync_layers()
            self._update_info()
            self._draw_when_ready()
        if settled:
            self.readout.setText(settled)

    def _refreshed_after_read(self, token, ok: bool) -> None:
        if sip.isdeleted(self) or token is not self._refresh_token:
            return                              # the panel went, or a newer read is on
        self._refresh_token = None
        if ok:
            self._refresh_now()
        elif self._wanted is None:
            self.readout.setText(READ_CANCELLED)

    # -- profiles ----------------------------------------------------------------------------
    def _fill_combo(self) -> None:
        profiles = [] if self.provider is None else self.provider.store.profiles()
        wanted = [(None, "Choose a profile…")] + [(p.id, p.name or p.id) for p in profiles]
        have = [(self.profile_combo.itemData(i), self.profile_combo.itemText(i))
                for i in range(self.profile_combo.count())]
        self.profile_combo.blockSignals(True)
        if wanted != have:
            self.profile_combo.clear()
            for pid, name in wanted:
                self.profile_combo.addItem(name, pid)
        shown = self._wanted[0] if self._wanted is not None else (
            self.current_profile_id() if self._profile else None)
        index = self.profile_combo.findData(shown) if shown is not None else 0
        self.profile_combo.setCurrentIndex(max(0, index))
        self.profile_combo.blockSignals(False)
        self._sync_steps()

    def _step_index(self, step: int) -> int | None:
        """The list index ``step`` profiles away from the open one (nothing open: Next is
        the first profile, Previous the last), or None past either end."""
        last = self.profile_combo.count() - 1       # index 0 is "Choose a profile…"
        if last < 1:
            return None
        here = self.profile_combo.findData(self.current_profile_id()) if self._profile else -1
        if here < 1:
            return 1 if step > 0 else last
        there = here + step
        return there if 1 <= there <= last else None

    def _step(self, step: int) -> None:
        index = self._step_index(step)
        if index is not None:
            self.open_profile(self.profile_combo.itemData(index))

    def _step_previous(self, *_args) -> None:
        self._step(-1)

    def _step_next(self, *_args) -> None:
        self._step(1)

    def _sync_steps(self, *_args) -> None:
        for button, step, tip, end in ((self.previous_button, -1, PREVIOUS_TIP, FIRST_TIP),
                                       (self.next_button, 1, NEXT_TIP, LAST_TIP)):
            on = self._step_index(step) is not None
            button.setEnabled(on)
            button.setToolTip(tip if on else end if self.profile_combo.count() > 1
                              else NO_PROFILES_TIP)

    def _combo_changed(self, index: int) -> None:
        pid = self.profile_combo.itemData(index)
        if pid and pid != self.current_profile_id():
            self.open_profile(pid)

    def current_profile_id(self) -> str | None:
        return None if self._profile is None else self._profile.id

    def current_profile(self):
        return self._profile

    def open_profile(self, profile_id: str, after=None) -> bool:
        """Show ``profile_id``: curve in the profile's own direction, CRS of the project
        store, zoomed to the full extent of the data and topography. A profile missing from
        the store shows a message and refreshes the list instead (returns False). Models
        not read yet are read in the background first; ``after()`` is called once the
        profile is open (at once when nothing had to be read), never when another profile
        was chosen meanwhile or the reading was cancelled."""
        if self.provider is None:
            raise RuntimeError("no project is open")
        try:
            profile = self.provider.store.profile(profile_id)
        except KeyError:
            self._close_profile()
            self._fill_combo()
            self.readout.setText(MISSING_PROFILE)
            return False
        token = object()
        name = profile.name or profile.id
        self._wanted = (profile.id, name, token)
        total = self._read_first(profile, partial(self._opened_after_read, profile.id, token,
                                                  after))
        if total is not None:
            if self._wanted is not None and self._wanted[2] is token:   # still reading
                self.readout.setText(READING.format(name=name, done=0, total=total))
                self.profile_combo.blockSignals(True)
                self.profile_combo.setCurrentIndex(
                    max(0, self.profile_combo.findData(profile.id)))
                self.profile_combo.blockSignals(False)
            return True
        self._wanted = None
        if self._profile is not None and self._profile.id != profile.id:
            self._take_ve(profile.id)
        self._profile = profile
        self._stepping = False
        self.empty_hint.hide()
        self.canvas.show()
        self.provider.active_profile_id = profile.id    # wins over profiles on the same line
        settled = self._settle(profile)
        self._layers = self._ctx = None
        self._fill_combo()
        self.topo.sync()
        self.canvas.setCrs(QgsCoordinateReferenceSystem(self.provider.store.crs_authid))
        self._set_curve(profile)
        if self._source is not None and is_cleared(self.canvas):
            self.canvas.setSources([self._source])
        # one store pass for the Layers list, the notes, the drawing's snapshot and the view
        with self.provider.store.reading():
            self._sync_layers()
            self._update_info()
            self._stop_preparing()              # another profile: drawn as it comes
            self.canvas.refresh()
            self.zoom_full()
        self.show_cursor(None)
        self._set_hint()
        self.profile_changed.emit(profile_id)
        if settled:
            self.readout.setText(settled)
        if after is not None:
            after()
        return True

    # -- reference height and the interpretation of a profile without heights ----------------
    def _settle(self, profile) -> str | None:
        """Re-hang the interpretation drawn on ``profile`` while it had no heights, once it
        has real ones (``settle_local_interpretation``); the message to show, or None. An
        older store's flag becomes the list of its pieces first, and an older project's
        ground is remembered silently. None of these is undoable: when one changed what is
        remembered, the undo stack (whose states predate it) is cleared. A store that cannot
        be written gives a message instead (it is tried again on the next refresh); the
        undo stack is cleared then too."""
        if not waits_to_settle(profile.metadata):        # the usual case
            if INTERP_GROUND not in profile.metadata:
                try:                            # an older project: remembered silently
                    if self.provider.remember_ground_if_missing(profile.id):
                        self.interp.undo.clear()
                except STORE_ERRORS as exc:     # nothing changed; tried again next time
                    text = REMEMBER_FAILED.format(profile=profile.name or profile.id,
                                                  error=exc)
                    self.interp.notify(text)    # the message bar, as a warning
                    return text
            return None
        name = profile.name or profile.id
        try:
            if self.provider.convert_legacy_marks(profile.id):
                self.interp.undo.clear()
            before = self.provider.interp_state(profile.id)
            n = self.provider.settle_local_interpretation(profile.id)
            if self.provider.interp_state(profile.id) != before:
                self.interp.undo.clear()
            if not n:                           # nothing moved: no message
                return None
            self._reload_interp_layers()
        except STORE_ERRORS as exc:
            self.interp.undo.clear()
            return SETTLE_FAILED.format(profile=name, error=exc)
        return SETTLED_ONE.format(profile=name) if n == 1 else SETTLED.format(profile=name,
                                                                               n=n)

    def _reload_interp_layers(self) -> None:
        """The map's interpretation layers read the rebuilt derived tables again."""
        from ..ui.interp_layers import reload_interp_layers
        if sip.isdeleted(self) or self.provider is None:
            return
        store = self.provider.store
        if store.has_interpretation():
            reload_interp_layers(store, QgsProject.instance())

    def set_reference_height(self, s: float | None, z: float | None) -> str | None:
        """Set the open profile's reference height (chainage ``s``, height ``z``), or remove
        it with None: one step on the panel's undo stack, the interpretation on the profile
        moving with it. The same value again is no step. Returns the message shown under
        the section when the store could not be written (nothing changed, no step), or
        None."""
        from .topography import reference_height
        profile_id = self.current_profile_id()
        if profile_id is None or self.provider is None:
            return None
        self._reference_error = None
        try:
            stored = reference_height(self.provider.store.profile(profile_id).metadata)
        except STORE_ERRORS as exc:
            return self._reference_failed(exc)
        current = None if stored is None else {"s": stored[0], "z": stored[1]}
        wanted = None if s is None or z is None else {"s": float(s), "z": float(z)}
        if wanted == current:
            return None
        text = "Remove reference height" if wanted is None else "Set reference height"
        try:                                    # the step puts back exactly what it found
            before = self._reference_snapshot(profile_id)
        except (*STORE_ERRORS, KeyError) as exc:
            return self._reference_failed(exc)
        self.interp.undo.push_with(self._apply_reference, text,
                                   (profile_id, current, before), (profile_id, wanted, {}))
        return self._reference_error

    def _reference_snapshot(self, profile_id: str) -> dict:
        """The pieces of the editable version on the profile and what is remembered about
        how they hang on the ground, as a reference-height step keeps them."""
        import copy
        store = self.provider.store
        pieces = (store.pieces(store.current_version().id, profile_id)
                  if store.has_interpretation() else [])
        return {"pieces": copy.deepcopy(pieces),
                "ground": self.provider.interp_state(profile_id)}

    def _apply_reference(self, state, other) -> bool:
        """Apply one side of a reference-height step and zoom the open profile to its full
        extent: the first time the provider works it out (``set_reference_height``) and the
        result is kept in the step; an undo or a later redo puts the kept reference height,
        pieces and remembered state back exactly, in one transaction. False (the stack drops
        the step) when the store could not be written; a failure after the store changed
        (reloading the map's layers) keeps the step."""
        profile_id, ref, snap = state
        if self.provider is None:
            return False
        try:
            if snap:
                self.provider.write_interp_snapshot(profile_id, ref, snap["pieces"],
                                                    snap["ground"])
            else:                               # the first time: worked out, then kept
                if ref is None:
                    dz = self.provider.set_reference_height(profile_id, None, None)
                else:
                    dz = self.provider.set_reference_height(profile_id, ref["s"], ref["z"])
                snap.update(_shifted_snapshot(other[2], dz))
            self._reload_interp_layers()
            if profile_id == self.current_profile_id():     # the data moved: keep them in view
                self._refresh_now()
                self.zoom_full()
        except STORE_ERRORS as exc:
            saved = self._stored_reference(profile_id) == ref
            self._reference_failed(exc, saved)
            return saved
        return True

    def _stored_reference(self, profile_id: str):
        """The profile's stored reference height as a step state; False when unreadable."""
        from .topography import reference_height
        try:
            stored = reference_height(self.provider.store.profile(profile_id).metadata)
        except (*STORE_ERRORS, KeyError):
            return False
        return None if stored is None else {"s": stored[0], "z": stored[1]}

    def _reference_failed(self, exc: BaseException, saved: bool = False) -> str:
        self._reference_error = (NOT_REFRESHED if saved else REFERENCE_FAILED).format(error=exc)
        self.readout.setText(self._reference_error)
        return self._reference_error

    def _set_curve(self, profile) -> None:
        self.canvas.setProfileCurve(QgsLineString([QgsPoint(float(x), float(y))
                                                   for x, y in profile.xy]))

    def _close_profile(self) -> None:
        self.hide_details_popup()
        self._profile = None
        self._stepping = False
        self._channel_timer.stop()
        self._warmer.cancel()
        self._stop_preparing()
        self.canvas.hide()
        self.empty_hint.show()
        if self.provider is not None:
            self.provider.active_profile_id = None
        self._layers = self._topo = self._coverage = self._ctx = None
        self.fit.reset()
        self.canvas.clear()
        self.layer_list.set_layers(self.provider, [])
        self.layer_list.hide_empty_text()       # the panel says what to do, once
        self._sync_arrow_keys()
        self.layer_list.set_fill_offers([])
        self._show_errors([])
        self._update_info()
        self.topo.sync()
        self.show_cursor(None)
        self.profile_changed.emit(None)

    def _current_layers(self) -> list:
        if self._layers is None:
            if self.provider is None or self._profile is None:
                return []
            self._layers = self.provider.layers(self._profile.id)
            self._topo = self.provider.topography(self._profile.id)
            self._coverage = self.provider.coverage(self._profile.id)
        return self._layers

    def _sync_layers(self) -> None:
        layers = self._current_layers()
        self.layer_list.set_layers(self.provider, layers)
        self._sync_arrow_keys()
        if not layers and self._profile is not None and self.provider is not None:
            self.layer_list.set_columns_shown(self._shows_columns(self._profile.id))
        self.layer_list.set_fill_offers(self._fill_offers())
        if self._reveal is not None and self._reveal in self.layer_list.dataset_ids():
            self.layer_list.reveal(self._reveal)
            self._reveal = None
        from .layer_list import MISSING_PATHS_TIP, error_line
        # the channels of a swath whose files are not found: one line for all of them
        missing = set(self.layer_list.missing_channels()) \
            if self.layer_list.channel_group() is not None else set()
        swath, paths = self.layer_list.missing_lines(self._profile.name) \
            if missing and self._profile is not None else ("", "")
        broken = [la for la in layers if la.error is not None and la.dataset.id not in missing]
        lost = {la.dataset.id for la in broken if self.layer_list.file_missing(la.dataset.id)}
        if lost:                                # a file not found: its full path in the tip
            found = "\n".join(str(self.provider.source_path(la.dataset)) for la in broken
                              if la.dataset.id in lost)
            paths = "\n\n".join(p for p in (paths, MISSING_PATHS_TIP.format(paths=found)) if p)
        self._show_errors(([swath] if swath else []) +
                          [error_line(la, la.dataset.id in lost) for la in broken], paths)
        self._sync_missing_hint()

    def _sounding_sets(self) -> list[tuple[str, str, int, float]]:
        """``provider.sounding_sets`` of the open profile; [] when it cannot tell just now."""
        if self._profile is None or self.provider is None:
            return []
        try:
            return self.provider.sounding_sets(self._profile.id)
        except Exception:                       # a broken layer must never break the panel
            return []

    def _fill_offers(self) -> list[tuple[str, str]]:
        """(point layer id, "TEM soundings") of each set the open profile shows two or more
        soundings of and has no fill for: what Fill Between Soundings offers. Two sets of the
        same method are told apart by their layer's name."""
        sets = [(layer_id, label) for layer_id, label, n, _d in self._sounding_sets()
                if n >= 2 and self.provider.fill_of(self._profile.id, layer_id) is None]
        labels = [label for _i, label in sets]
        out = []
        for layer_id, label in sets:
            text = "Soundings" if label == "Sounding" else f"{label} soundings"
            if labels.count(label) > 1:
                layer = QgsProject.instance().mapLayer(layer_id)
                text += f" ({layer.name()})" if layer is not None else ""
            out.append((layer_id, text))
        return out

    def _shows_columns(self, profile_id: str) -> bool:
        """Whether the profile's section shows soundings or boreholes."""
        try:
            return bool(self.provider.profiles_showing_soundings([profile_id])
                        or self.provider.profiles_showing_boreholes([profile_id]))
        except Exception:                       # cannot tell just now: the plain words
            return False

    def info_text(self) -> str:
        return self.info.text()

    @one_pass
    def _update_info(self) -> None:
        """Say which electrodes the section shows, that a local section is in depth, and
        that the ground line comes from the soundings' elevations when it does, and where
        station, DEM and model heights disagree (``height_notes``)."""
        parts = []
        change = None
        if self.provider is not None and self._profile is not None:
            pid = self._profile.id
            found = self.provider.electrodes(pid)
            if found is not None and found.kind in KIND_TEXT:
                spacing = self._profile.metadata.get("electrode_spacing")
                parts.append(kind_text(found.kind, self.provider.station_method(pid),
                                       "" if spacing is None else fmt_trim(float(spacing))))
            if note := self.provider.placement_note(pid):
                parts.append(note)
            if self.provider.is_local(pid):
                parts.append(LOCAL_INFO)
            elif note := self.provider.ground_note(pid):
                parts.append(note)
            try:                                # heights that disagree, and what that does
                parts += self.provider.height_notes(pid)
            except Exception:                   # a note must never break the panel  # nosec B110
                pass
            try:                                # not while a frozen version is shown
                if getattr(self, "interp", None) is None or self.interp.writable():
                    change = self.provider.ground_change(pid)
            except Exception:                   # a note must never break the panel
                change = None
            if change is not None:
                parts.append(GROUND_CHANGED.format(x=fmt_trim(change, 2)))
        if getattr(self, "interp", None) is not None:
            self.interp.refresh_ground(change)
        self._info_parts = parts
        self._show_info()
        self.info.reset_lines()                 # another profile or other data: wrapped anew

    def _queue_info(self, *_args) -> None:
        """``_show_info`` once the event loop turns: a burst of view changes asks once."""
        self._info_timer.start(0)

    @one_pass
    def _show_info(self, *_args) -> None:
        """The line under the section: ``_update_info``'s parts and, at the current zoom,
        how many soundings have no pixel of their own (said again as the view changes)."""
        if "_info_timer" in self.__dict__:
            self._info_timer.stop()             # worked out now: a queued one would repeat it
        if not hasattr(self, "info"):
            return                              # still being built
        parts = list(getattr(self, "_info_parts", []))
        if getattr(self, "provider", None) is not None and \
                getattr(self, "_profile", None) is not None:
            try:
                from .dock_context import undrawn_note
                if note := undrawn_note(self):
                    parts.append(note)
            except Exception:                   # a note must never break the panel  # nosec B110
                pass
        text = " · ".join(parts)
        self.info.setText(text[:1].upper() + text[1:])     # a line under the section
        self.info.setVisible(bool(parts))

    def _show_errors(self, lines: list[str], tip: str = "") -> None:
        self.errors.setText("\n".join(lines))
        self.errors.setToolTip(tip)
        self.errors.setVisible(bool(lines))

    def _sync_missing_hint(self, *_args) -> None:
        """A centred text over the section while the channel on screen has no file to be
        drawn from: what is missing and what to do (an empty section says nothing)."""
        if "missing_hint" not in self.__dict__ or "layer_list" not in self.__dict__:
            return
        text = self.layer_list.shown_missing_text() \
            if getattr(self, "_profile", None) is not None else ""
        self.missing_hint.setText(text)
        self.missing_hint.setVisible(bool(text))
        self._place_missing_hint()

    def _channels_hint(self, *_args) -> None:
        """The first time in a session that a profile shows a row of channels, the readout
        says once how to step through them."""
        global _CHANNELS_HINT_SHOWN
        if _CHANNELS_HINT_SHOWN or "layer_list" not in self.__dict__ or \
                not self.layer_list.has_channel_row():
            return
        _CHANNELS_HINT_SHOWN = True
        self._channels_hint_due = True              # the panel's hint, when it comes next
        self.readout.setText(CHANNELS_HINT)

    def _place_missing_hint(self) -> None:
        hint = self.missing_hint
        if hint.isHidden():
            return
        area = self.canvas.rect()
        width = min(area.width() - 20, max(200, area.width() * 2 // 3))
        hint.setFixedWidth(max(100, width))
        hint.adjustSize()
        hint.move((area.width() - hint.width()) // 2, (area.height() - hint.height()) // 2)
        hint.raise_()

    # -- view --------------------------------------------------------------------------------
    @one_pass
    def _fit_extent(self):
        """Data, topography, station heights and context z (view_extent.data_extent). While
        only the shown channel changes, the extent last worked out stands: every channel
        counts in it, shown or not, so that stepping never moves the view."""
        if self._profile is None:
            return None
        key = (self._profile.id, getattr(self.provider, "_epoch", None))
        if self._stepping and self._extent_kept is not None and self._extent_kept[0] == key:
            return self._extent_kept[1]
        extent = data_extent(self)
        self._extent_kept = (key, extent)
        return extent

    @one_pass
    def _fit_headroom(self) -> float:
        """Pixels the band and label rows need above the data (view_extent.headroom_px)."""
        return 0.0 if self._profile is None else headroom_px(self)

    def zoom_full(self) -> None:
        """Fit the data and topography at the current vertical exaggeration. The view keeps
        being re-fitted (after generation, resize, exaggeration changes) until the user
        presses, scrolls or types in the canvas."""
        self.fit.zoom_full()

    def _ve_changed(self, value: float) -> None:
        if self._profile is not None:
            if value <= self.ve_spin.minimum():
                self._typed_ve.pop(self._profile.id, None)
            else:
                self._typed_ve[self._profile.id] = value
        self.fit.ve_changed(value)

    def _take_ve(self, profile_id: str) -> None:
        """Another profile opens at the exaggeration typed for it in this session, else at
        Auto: one typed for a long, shallow line would squeeze a short, deep one into a
        sliver of the panel (the view fits the whole section at the exaggeration). Silent;
        the zoom that follows fits the view."""
        self.ve_spin.blockSignals(True)
        self.ve_spin.setValue(self._typed_ve.get(profile_id, AUTO_VE))
        self.ve_spin.blockSignals(False)

    @one_pass
    def _jobs_changed(self, count: int) -> None:
        self.fit.jobs_changed(count)
        timer = getattr(self, "_working_timer", None)
        if timer is None:                       # a job while the panel is still being built
            return
        if count > 0:
            timer.start()
        else:
            timer.stop()
            self._say_working()
            self._warm_channels()

    def _say_working(self) -> None:
        """While the section is drawn and a model's smooth field is still being made, the
        readout names it; the line goes when the drawing is done."""
        from .display_render import gridding_now
        name = gridding_now() if self.fit.is_busy() else None
        if name is not None:
            self._working_text = INTERPOLATING.format(name=name)
            self.readout.setText(self._working_text)
        elif self._working_text is not None:
            if self.readout.text() == self._working_text:
                self.readout.setText("")
            self._working_text = None

    def is_busy(self) -> bool:
        """True while the canvas is generating the section, or the radar pictures it is
        about to draw are being made (``_draw_when_ready``)."""
        return self.fit.is_busy() or self._prepare_token is not None

    def eventFilter(self, obj, event):
        if "canvas" not in self.__dict__:
            return False                        # being taken apart (plugin reload): ignore
        etype = event.type()
        if obj is self.canvas.viewport():
            if etype == QEvent.Type.Resize:
                self._pin_scene_rect(event.size())
                if "missing_hint" in self.__dict__:
                    self._place_missing_hint()
            elif etype == QEvent.Type.Leave:
                self.cursor_left.emit()
            elif etype in (QEvent.Type.MouseButtonPress, QEvent.Type.Wheel):
                self.fit.user_navigated()       # the user navigates: keep their view
            if etype == QEvent.Type.MouseButtonPress and \
                    event.button() == Qt.MouseButton.LeftButton:
                self._click_pos = event.position()
            elif etype == QEvent.Type.MouseButtonPress and \
                    event.button() == Qt.MouseButton.RightButton and \
                    self._right_button_free() and self._right_click(event):
                return True
            elif etype == QEvent.Type.MouseButtonRelease and self._click_pos is not None:
                moved = event.position() - self._click_pos
                self._click_pos = None
                if abs(moved.x()) + abs(moved.y()) <= 4 and \
                        self.canvas.tool() is self._pan_tool:
                    self.show_details(event.position(), event.globalPosition())
        elif obj is self.canvas:
            if etype == QEvent.Type.KeyPress:
                self.fit.user_navigated()
            elif etype == QEvent.Type.Resize and self._profile is not None:
                self.fit.schedule_refit()
        return super().eventFilter(obj, event)

    def _pin_scene_rect(self, size=None) -> None:
        """Keep the view's scene rect at the viewport, so the view never scrolls and viewport
        pixels (mouse positions) stay scene pixels (overlay items, canvasPointToPlotPoint).
        Unpinned, the scene grows to every item, also hidden ones and those reaching outside
        the plot, and the view scrolls by a few pixels or more: drawing lands beside the
        cursor. Items outside are clipped."""
        size = self.canvas.viewport().size() if size is None else size
        self.canvas.setSceneRect(QRectF(0.0, 0.0, size.width(), size.height()))
        self.canvas.horizontalScrollBar().setValue(0)
        self.canvas.verticalScrollBar().setValue(0)

    def details_at(self, pos) -> list[str]:
        """Borehole and interpretation details under canvas position ``pos``."""
        if self._profile is None or self.provider is None:
            return []
        pp = self.canvas.canvasPointToPlotPoint(pos)
        if pp.isEmpty():
            return []
        from .dock_context import click_details
        return click_details(self, float(pp.distance()), float(pp.elevation()))

    def show_details(self, pos, global_pos) -> None:
        if self._profile is None or self.provider is None:
            return
        pp = self.canvas.canvasPointToPlotPoint(pos)
        if pp.isEmpty():
            return
        self.handle_click(float(pp.distance()), float(pp.elevation()), global_pos.toPoint())

    def _right_button_free(self) -> bool:
        """Whether the canvas's tool leaves the right button to the column menu: Pan, adding
        points and placing notes do; drawing lines and areas (right-click finishes) and
        editing (right-click ends a move) use it themselves."""
        from .interp_tools import DrawTool, EditTool
        tool = self.canvas.tool()
        if tool is self._pan_tool:
            return True
        if isinstance(tool, EditTool):
            return False
        return not isinstance(tool, DrawTool) or tool.kind == "point"

    def _right_click(self, event) -> bool:
        if self._profile is None or self.provider is None:
            return False
        pp = self.canvas.canvasPointToPlotPoint(event.position())
        if pp.isEmpty():
            return False
        return self.handle_right_click(float(pp.distance()), float(pp.elevation()),
                                       event.globalPosition().toPoint())

    def handle_right_click(self, s: float, z: float, global_point) -> bool:
        """A right-click at (s, z) (Pan, or a tool that leaves the right button free): on a
        borehole or sounding column, a menu to hide
        it in this profile's section (and its plates); on a sounding also to fill between
        its set's soundings (once per profile). True when the menu was shown."""
        from qgis.PyQt.QtGui import QCursor

        from ..core.context import borehole_key
        from .dock_context import borehole_point
        point = borehole_point(self, s, z)
        if point is None:
            return self._show_hidden_menu(global_point)
        key = borehole_key(point)
        menu = QMenu()                          # parentless (round-1 lifetime rule)
        menu.setToolTipsVisible(True)
        action = menu.addAction(HIDE_IN_SECTION)
        sounding = point.kind == "sounding"
        if key is None:
            action.setEnabled(False)
            action.setToolTip(NO_ID_TIP.replace("borehole", "sounding") if sounding
                              else NO_ID_TIP)
        else:
            action.setToolTip("Leave this sounding out of this profile's section and plates"
                              if sounding else
                              "Leave this borehole out of this profile's section and plates; "
                              "the borehole viewer still shows it")
            action.triggered.connect(partial(self._hide_borehole, key, point.label,
                                             sounding))
        if sounding:
            self._add_fill_action(menu, point.layer_id)
        menu.exec(global_point if global_point is not None else QCursor.pos())
        return True

    def _add_fill_action(self, menu: QMenu, layer_id: str) -> None:
        """Fill Between Soundings, a checkable entry: unchecked without a fill (a click adds
        it; with fewer than two soundings of the set shown it cannot, and says why); with the
        fill, checked while its layer is ticked in the Layers list, and a click hides or shows
        it (the row's tick box: one state, two controls)."""
        from ..core.numbers import fmt_trim
        from .data import FILL_TOO_FEW
        action = menu.addAction(FILL_TEXT)
        action.setCheckable(True)
        profile_id = self.current_profile_id()
        fill = self.provider.fill_of(profile_id, layer_id) if profile_id is not None else None
        if fill is not None:
            shown = bool(self.provider.style(fill.id).visible)
            action.setChecked(shown)
            action.setToolTip(FILL_HIDE_TIP if shown else FILL_SHOW_TIP)
            action.triggered.connect(partial(self.set_fill_shown, fill.id, not shown))
            return
        found = next((s for s in self._sounding_sets() if s[0] == layer_id), None)
        if found is None or found[2] < 2:
            action.setEnabled(False)
            distance = found[3] if found is not None else 25.0
            action.setToolTip(FILL_TOO_FEW.format(distance=fmt_trim(distance, 2)))
            return
        action.setToolTip(FILL_TIP)
        action.triggered.connect(partial(self.add_fill, layer_id))

    def add_fill(self, layer_id: str, *_args) -> None:
        """Add the fill between the soundings of ``layer_id`` to the open profile's layers
        (Remove on its row takes it away again; the soundings are never touched); its new
        row is scrolled into view."""
        profile_id = self.current_profile_id()
        if profile_id is None or self.provider is None:
            return
        try:
            d = self.provider.add_fill(profile_id, layer_id)
        except ValueError as exc:
            self.readout.setText(str(exc))
            return
        self._reveal = d.id
        self._added_text = f"“{d.name}” added to this profile's layers"
        self.readout.setText(self._added_text)

    def set_fill_shown(self, dataset_id: str, shown: bool, *_args) -> None:
        """Show or hide a fill as its row's tick box does (nothing is removed), and say so."""
        from .data import layer_name
        d = next((d for d in self.provider.store.datasets(self.current_profile_id() or "")
                  if d.id == dataset_id), None) if self.provider is not None else None
        if d is None:
            return
        self.layer_list.set_visible(dataset_id, shown)
        text = (FILL_SHOWN if shown else FILL_HIDDEN).format(name=layer_name(d))
        self.readout.setText(text)
        bar = self.layer_list.message_bar
        if bar is not None:
            from ..ids import NAME
            bar.pushInfo(NAME, text)

    def _layers_changed(self, *_args) -> None:
        """A layer was restyled or removed: a line saying a fill was added is no news any
        more."""
        if getattr(self, "_added_text", None) and self.readout.text() == self._added_text:
            self.readout.setText("")
        self._added_text = None

    def _show_hidden_menu(self, global_point) -> bool:
        """Off the columns: when boreholes or soundings are hidden in this profile, offer
        them back (the only way back when all are hidden). True when the menu was shown."""
        from qgis.PyQt.QtGui import QCursor
        profile_id = self.current_profile_id()
        hidden = self.provider.hidden_keys(profile_id) if profile_id else set()
        if not hidden:
            return False
        items = self.provider.context(profile_id, include_hidden=True)
        sounding_layers = {v.layer_id for v in items.sounding_views.values()} \
            if items is not None else set()
        soundings = sum(1 for layer_id, _bid in hidden if layer_id in sounding_layers)
        boreholes = len(hidden) - soundings
        menu = QMenu()
        action = menu.addAction(show_hidden_text(len(hidden), boreholes > 0, soundings > 0))
        action.triggered.connect(partial(self._set_hidden, sorted(hidden), False,
                                         f"{counted(boreholes, soundings)} shown again",
                                         hidden_words(boreholes > 0, soundings > 0).lower()))
        menu.exec(global_point if global_point is not None else QCursor.pos())
        return True

    def _hide_borehole(self, key, label: str, sounding: bool = False, *_args) -> None:
        self._set_hidden([key], True, f"{label} hidden in this section – right-click the "
                                      "section to show it again",
                         "sounding" if sounding else "borehole")

    def _set_hidden(self, keys, hidden: bool, message: str, what: str = "", *_args) -> None:
        """Hide or show boreholes or soundings in this profile, on the panel's undo stack;
        ``what`` names them in the undo text."""
        profile_id = self.current_profile_id()
        if profile_id is None or self.provider is None:
            return
        what = what or ("borehole" if hidden else "boreholes")
        text = f"Hide {what}" if hidden else f"Show {what}"
        self.interp.undo.push_with(self._apply_hidden, text,
                                   (profile_id, list(keys), not hidden),
                                   (profile_id, list(keys), hidden))
        self.readout.setText(message)

    def _apply_hidden(self, state, _other) -> None:
        profile_id, keys, hidden = state
        if self.provider is not None:
            self.provider.set_boreholes_hidden(profile_id, keys, hidden)

    def apply_style_to_all(self, dataset_id: str) -> None:
        """Give every other model of the same method (type, quantity and unit), on every
        profile, ``dataset_id``'s style; whether each is shown stays. A radargram of another
        known antenna frequency gets the band-pass and the windows scaled to its antenna.
        One step on the panel's undo stack."""
        from ..core.dataset_types import is_fill_kind, type_label
        from .style_store import antenna_ratio, applied, same_method
        if self.provider is None:
            return
        store = self.provider.store
        source_dataset = next((d for p in store.profiles() for d in store.datasets(p.id)
                               if d.id == dataset_id), None)
        if source_dataset is None:
            return
        added = []
        if is_fill_kind(source_dataset.kind):
            # a fill is made per profile: offer it on the others that show these soundings
            layer_id = (source_dataset.reader_options or {}).get("layer_id")
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                missing = self.provider.profiles_without_fill(layer_id)
            finally:
                QApplication.restoreOverrideCursor()
            if missing:
                answer = self.ask_fill_all(len(missing))
                if answer is None:
                    return
                if answer:
                    added = self.provider.add_fills(missing, layer_id)
        targets = same_method(store, dataset_id)
        if not targets:
            if is_fill_kind(source_dataset.kind):
                self.readout.setText(FILL_NO_OTHER)
            return
        source = self.provider.style(dataset_id)
        before = {d.id: self.provider.style(d.id) for d in targets}
        after = {d.id: applied(source, before[d.id], antenna_ratio(source_dataset, d))
                 for d in targets}
        self.interp.undo.push_with(self._apply_styles, "Apply Style to All Sections",
                                   before, after)
        text = APPLIED_ALL.format(n=len(targets), what=type_label(targets[0].kind))
        if added:
            text = FILLS_ADDED.format(n=len(added)) + " " + text
        self.readout.setText(text)

    def ask_fill_all(self, count: int) -> bool | None:
        """Apply Style to All Sections on a fill, when ``count`` other profiles show its
        soundings without a fill: True to add the fill there and style it, False to style
        the fills there are, None to do nothing."""
        box = QMessageBox(QMessageBox.Icon.Question, "Apply Style to All Sections",
                          FILL_ALL_QUESTION.format(n=count),
                          QMessageBox.StandardButton.NoButton, self)
        add = box.addButton(FILL_ALL_ADD, QMessageBox.ButtonRole.AcceptRole)
        only = box.addButton(FILL_ALL_ONLY, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        clicked = box.clickedButton()
        return True if clicked is add else False if clicked is only else None

    def _apply_styles(self, styles, _other) -> None:
        if self.provider is not None:
            self.provider.set_styles(styles)

    def tool_hint_text(self) -> str:
        return self.readout.text()

    def handle_click(self, s: float, z: float, global_point) -> None:
        """A Pan-mode click at (s, z): on a borehole or sounding column alone it opens the
        borehole viewer on it; together with an interpretation piece the details show as before, with an
        "Open in borehole viewer" link; anywhere else the details tooltip as before."""
        from .dock_context import click_details, column_hit
        self.hide_details_popup()
        hit = column_hit(self, s, z)
        lines = click_details(self, s, z)
        piece = any(line.startswith("Interpretation") for line in lines)
        if hit is not None and not piece:
            self.column_clicked(*hit)
            return
        if hit is not None:
            self._show_popup(lines, hit, global_point)
            return
        if lines and global_point is not None:
            QToolTip.showText(global_point, "\n".join(lines), self.canvas)

    def column_clicked(self, kind: str, entry: int, label: str) -> None:
        """Open the borehole viewer on a clicked column: a borehole's and a sounding's
        entry count in their own lists, so each goes out on its own signal."""
        (self.sounding_clicked if kind == "sounding" else self.borehole_clicked).emit(entry,
                                                                                       label)

    def hide_details_popup(self) -> None:
        if self.details_popup is not None:
            self.details_popup.hide()

    def _show_popup(self, lines: list[str], hit, global_point) -> None:
        import html
        from qgis.PyQt.QtWidgets import QLabel
        if self.details_popup is None:
            # parented: deleted with the dock, still its own small window
            self.details_popup = QLabel(self, Qt.WindowType.ToolTip)
            self.details_popup.setTextFormat(Qt.TextFormat.RichText)
            self.details_popup.setMargin(4)
        popup = self.details_popup
        try:
            popup.linkActivated.disconnect()
        except (TypeError, RuntimeError):
            pass

        def opened(_link, hit=hit):
            popup.hide()
            self.column_clicked(*hit)

        popup.linkActivated.connect(opened)
        body = "<br>".join(html.escape(line).replace("  ", "&nbsp;&nbsp;") for line in lines)
        popup.setText(f"{body}<br><a href='open'>Open in borehole viewer</a>")
        popup.adjustSize()
        if global_point is not None:
            popup.move(global_point)
        popup.show()

    # -- cursor ------------------------------------------------------------------------------
    def _hovered(self, _canvas_point, plot_point) -> None:
        # the arguments are const references: copy the values now (ADR 0001)
        if plot_point.isEmpty() or self._profile is None:
            self.cursor_left.emit()
            return
        s, z = float(plot_point.distance()), float(plot_point.elevation())
        self.cursor_moved.emit(s, z)            # canvas distance == forward chainage (M1)
        self._show_readout(s, z)

    def _show_readout(self, s: float, z: float | None = None) -> None:
        self._channels_hint_due = False         # the hint how to step was there to be read
        profile = self._profile
        inside = 0.0 <= s <= profile.chainage.length
        # where the map's marker is: on the shown channel's way for an array radar, whose
        # channels run centimetres apart (two decimals there)
        x, y, on_channel = cursor_xy(self.provider, profile, s) if inside else (0, 0, False)
        xy = (x, y) if inside else None
        layers = self._current_layers()
        depth, hits, extra = None, [], []
        if z is not None:
            topo = self._topo
            if topo is not None and len(topo[0]) > 1 and topo[0][0] <= s <= topo[0][-1]:
                depth = float(np.interp(s, *topo)) - z
            hits = identify_layers(layers, s, z)
            extra = context_lines(self, s, z)
            group = self.layer_list.channel_group()
            for hit in hits:                    # a channel of a swath: "Channel 6 (LA060001)"
                if group is not None and hit.get("dataset_id") in group.ids:
                    from .layer_list import channel_title
                    hit["name"] = channel_title(group, hit["dataset_id"], hit["name"])
        cover = self._coverage
        beyond = cover is not None and not cover[0] <= s <= cover[1]
        self.readout.setText(format_readout(s, z, depth, xy, hits, beyond, extra,
                                            xy_decimals=2 if on_channel else 1))

    def show_cursor(self, s: float | None, z: float | None = None) -> None:
        """Vertical guide at forward chainage ``s``, with a marker at elevation ``z`` when
        given (the 3D view's mouse); ``None`` hides it."""
        self._cursor_s = None if s is None or self._profile is None else float(s)
        self._cursor_z = None if self._cursor_s is None or z is None else float(z)
        self._update_guide()
        if self._cursor_s is not None:
            self._show_readout(self._cursor_s, self._cursor_z)

    def cursor_chainage(self) -> float | None:
        return self._cursor_s

    def visible_stretch(self) -> tuple[float, float] | None:
        """(s0, s1): the stretch of the open profile the section shows, in forward chainage
        (as the provider's context); None with no profile open."""
        if self._profile is None:
            return None
        d = self.canvas.visibleDistanceRange()
        if not d.upper() > d.lower():
            return None
        return float(d.lower()), float(d.upper())

    def _update_guide(self, *_) -> None:
        s = self._cursor_s
        d = self.canvas.visibleDistanceRange()
        if s is None or not d.lower() <= s <= d.upper():
            self.guide_line.hide()
            self.cursor_marker.hide()
            return
        area = self.canvas.plotArea()
        e = self.canvas.visibleElevationRange()
        # a point outside the visible range maps to (0, 0): use the middle elevation
        x = self.canvas.plotPointToCanvasPoint(
            QgsProfilePoint(s, (e.lower() + e.upper()) / 2)).x()
        self.guide_line.setLine(QLineF(x, area.top(), x, area.bottom()))
        self.guide_line.show()
        z = self._cursor_z
        if z is None or not e.lower() <= z <= e.upper():
            self.cursor_marker.hide()
            return
        at = self.canvas.plotPointToCanvasPoint(QgsProfilePoint(s, z))
        self.cursor_marker.setPos(at.x(), at.y())
        self.cursor_marker.show()

    def profile_menu(self):
        """Right-click menu of the profile list: rename or delete the open profile. The menu
        has no parent and its actions call bound methods (no lambda holding the dock: such a
        reference cycle lets Python free the dock while Qt still uses it)."""
        from ..ui.profile_actions import DELETE_TEXT, RENAME_TEXT
        menu = QMenu()
        enabled = self.current_profile_id() is not None
        for text, slot in ((RENAME_TEXT, self._rename_open_profile),
                           (DELETE_TEXT, self._delete_open_profile),
                           (None, None),
                           (ZOOM_MAP_TEXT, self._zoom_map)):
            if text is None:
                menu.addSeparator()
                continue
            action = menu.addAction(text)
            action.setEnabled(enabled)
            action.triggered.connect(slot)
        if self._web_context():
            action = menu.addAction(REFRESH_WEB_TEXT)
            action.setToolTip(REFRESH_WEB_TIP)
            menu.setToolTipsVisible(True)
            action.triggered.connect(self._refresh_web)
        cut = self._cut_state()
        if cut is not None:
            menu.addSeparator()
            self._add_3d_entries(menu, cut)
        return menu

    def _web_context(self) -> bool:
        provider = self.provider
        if provider is None or provider.refresh_web_layers is None:
            return False
        try:
            return provider.has_web_layers is None or bool(provider.has_web_layers())
        except Exception:                       # settings being rewritten: offer nothing
            return False

    def _refresh_web(self) -> None:
        if self.provider is not None and self.provider.refresh_web_layers is not None:
            self.provider.refresh_web_layers()

    def _cut_state(self) -> bool | None:
        """Whether a 3D view is cut along a profile; None without 3D views."""
        try:
            return None if self.view3d_cut_active is None else self.view3d_cut_active()
        except Exception:                       # a 3D view going away: offer the cut
            return False

    def _add_3d_entries(self, menu, cut: bool) -> None:
        """Look at the open profile in 3D, and cut the 3D view along it or remove the cut."""
        enabled = self.current_profile_id() is not None
        entries = [(LOOK_3D_TEXT, self._look_3d, enabled)]
        entries.append((UNCUT_3D_TEXT, self._uncut_3d, True) if cut
                       else (CUT_3D_TEXT, self._cut_3d, enabled))
        for text, slot, on in entries:
            action = menu.addAction(text)
            action.setEnabled(on)
            action.triggered.connect(slot)

    def _fill_view3d_menu(self) -> None:
        """The 3D button's drop-down, as things are when it opens: the open profile's 3D
        entries and Show in 3D…."""
        menu = self.view3d_menu
        menu.clear()
        self._add_3d_entries(menu, bool(self._cut_state()))
        menu.addSeparator()
        action = menu.addAction(SHOW_3D_TEXT)
        action.setEnabled(self.provider is not None)
        action.triggered.connect(self._show_3d_dialog)

    def set_pick_action(self, action) -> None:
        """The plugin's Pick Profile on Map action, on the button next to the profile list."""
        self.pick_button.setDefaultAction(action)          # its tooltip follows the action

    def _hint_link(self, _href: str) -> None:
        action = self.pick_button.defaultAction()
        if action is not None and action.isEnabled() and not action.isChecked():
            action.trigger()

    def _show_profile_menu(self, pos) -> None:
        menu = self.profile_menu()
        menu.exec(self.profile_combo.mapToGlobal(pos))
        menu.deleteLater()

    def _rename_open_profile(self, *_args) -> None:
        if self.current_profile_id():
            self.rename_requested.emit(self.current_profile_id())

    def _delete_open_profile(self, *_args) -> None:
        if self.current_profile_id():
            self.delete_requested.emit(self.current_profile_id())

    def _zoom_map(self, *_args) -> None:
        if self.current_profile_id():
            self.zoom_map_requested.emit(self.current_profile_id())

    def _sync_image(self, *_args) -> None:
        on = self.current_profile_id() is not None
        self.image_button.setEnabled(on)
        self.image_button.setToolTip(IMAGE_TIP if on else IMAGE_OFF_TIP)

    def section_image(self):
        """The section as shown (axes, models, context, interpretation), without the
        mouse's guide line."""
        shown = [item for item in (self.guide_line, self.cursor_marker) if item.isVisible()]
        for item in shown:
            item.hide()
        try:
            return self.canvas.grab()
        finally:
            for item in shown:
                item.show()

    def copy_image(self, *_args) -> None:
        if self._profile is None:
            return
        from qgis.PyQt.QtWidgets import QApplication
        QApplication.clipboard().setPixmap(self.section_image())
        self.readout.setText(f"{self._profile.name}: section image copied to the clipboard")

    def _save_image_clicked(self, *_args) -> None:
        if self._profile is None:
            return
        from qgis.PyQt.QtWidgets import QFileDialog
        folder = QgsSettings().value(IMAGE_DIR_KEY, "") or QgsProject.instance().homePath()
        name = "".join(c if c.isalnum() or c in " -_." else "_" for c in self._profile.name)
        path, _ = QFileDialog.getSaveFileName(self, SAVE_IMAGE_TEXT,
                                              os.path.join(folder, f"{name}.png"),
                                              "PNG image (*.png)")
        if path:
            QgsSettings().setValue(IMAGE_DIR_KEY, os.path.dirname(path))
            self.save_image(path)

    def save_image(self, path: str) -> None:
        if self._profile is None:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if self.section_image().save(path, "PNG"):
            self.readout.setText(f"{self._profile.name}: section image saved as {path}")
        else:
            self.readout.setText(f"Could not write {path}. Check that the folder exists and "
                                 f"you may write to it.")

    def _sync_zoom_map(self, *_args) -> None:
        on = self.current_profile_id() is not None
        self.zoom_map_button.setEnabled(on)
        self.zoom_map_button.setToolTip(ZOOM_MAP_TIP if on else ZOOM_MAP_OFF_TIP)

    def _look_3d(self, *_args) -> None:
        if self.current_profile_id():
            self.view3d_requested.emit(self.current_profile_id(), "look")

    def _cut_3d(self, *_args) -> None:
        if self.current_profile_id():
            self.view3d_requested.emit(self.current_profile_id(), "cut")

    def _uncut_3d(self, *_args) -> None:
        self.view3d_requested.emit(self.current_profile_id() or "", "uncut")

    def _show_3d_dialog(self, *_args) -> None:
        self.view3d_requested.emit(self.current_profile_id() or "", "dialog")

    def set_tool_hint(self, text: str | None) -> None:
        """The active tool's one-line hint (None: back to the panel's own hint)."""
        self._tool_hint = text
        self._set_hint()

    def _set_hint(self) -> None:
        if self.provider is None:
            text = HINT_NO_PROJECT
        elif self._profile is None:
            text = HINT_NO_PROFILE if self.profile_combo.count() > 1 else HINT_NO_PROFILES
        else:
            text = getattr(self, "_tool_hint", None) or HINT_HOVER
            # once a session, until the mouse reads values; only where there are channels
            if text == HINT_HOVER and getattr(self, "_channels_hint_due", False) and \
                    self.layer_list.has_channel_row():
                text = CHANNELS_HINT
        if self._profile is None:               # said once: in the middle, not below too
            self.readout.setText("")
            self.empty_hint.setText(HINT_NO_PROFILE_LINK if text == HINT_NO_PROFILE else text)
        else:
            self.readout.setText(text)


def _shifted_snapshot(before: dict, dz: float) -> dict:
    """A reference-height step's after side, from its before side: the pieces drawn without
    heights moved up by ``dz`` exactly as ``store.shift_pieces`` moves them, the rest and
    what is remembered as they were (``SectionDataProvider.set_reference_height``)."""
    import copy

    from .topography import marked_ids
    pieces = copy.deepcopy(before["pieces"])
    marked = marked_ids(before["ground"])
    if dz != 0.0:
        for p in pieces:
            if p.id in marked:
                p.vertices = [(float(s), float(float(z) + dz)) for s, z in p.vertices]
    return {"pieces": pieces, "ground": copy.deepcopy(before["ground"])}
