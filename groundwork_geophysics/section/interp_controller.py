"""Interpretation controls of the section dock: the tool bar row, drawing, saving.

Every finished piece goes through the open attribute form, is saved to the store at once,
the derived 3D/footprint layers are rebuilt and the section is redrawn.
"""
from __future__ import annotations

import weakref

import numpy as np

from qgis.core import QgsExpressionContextUtils, QgsProject
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtWidgets import QButtonGroup, QHBoxLayout, QMenu, QMessageBox, QToolButton

from ..core.interpretation import (InterpFeature, InterpPiece, clamp_to_surface, new_id,
                                   normalise, type_suggestions)
from ..ui.interp_form import ask_feature
from .interp_tools import DrawTool, EditTool, plot_tolerance
from .interp_undo import InterpUndo

#: one line per tool in the panel's hint line: how to use it (as in QGIS digitising)
TOOL_HINTS = {
    "line": "Line: click to add points, right-click to finish, Esc to cancel",
    "polygon": "Polygon: click to add corners, right-click to close, Esc to cancel",
    "point": "Point: click to place it",
    "note": "Note: click for a note at one place, drag for a stretch",
    "edit": "Edit: click a piece to select it, drag its points, right-click for more",
}
#: the ground line changed under the interpretation: the two commands and their words
FOLLOW_TEXT = "Follow the New Ground Line"
KEEP_TEXT = "Keep Elevations"
FOLLOW_TIP = ("Every piece keeps its depth below the ground: the interpretation moves with "
              "the new ground line")
KEEP_TIP = "No piece moves: the new ground line becomes the one the interpretation hangs on"
NO_GROUND_CHANGE_TIP = "The ground line has not changed since this interpretation was drawn"
GROUND_QUESTION = ("The ground line of this profile changed since its interpretation was drawn "
                   "(by up to {x} m). Should the interpretation follow the new ground line, or "
                   "keep its elevations?")
FOLLOWED = "{n} interpretation pieces moved with the ground line (by up to {x} m)."
FOLLOWED_ONE = "1 interpretation piece moved with the ground line (by up to {x} m)."
KEPT = "The interpretation keeps its elevations."
GROUND_FAILED = "The interpretation could not be saved: {error}. Nothing was changed."
LAYERS_NOT_REFRESHED = ("The interpretation was saved, but the interpretation layers on the "
                        "map could not be refreshed: {error}.")
#: after an edit the map's interpretation layers read the new shapes this much later (ms),
#: once for a burst of edits, so that the section shows the edit first
LAYERS_RELOAD_MS = 150
#: a piece stored at elevations on a profile that lost its heights
KEEPS_ELEVATIONS = ("This piece keeps the elevations it was drawn at. It can be edited again "
                    "when the profile has heights.")
TOOL_STOPPED = ("The ground line changed: choose Follow the New Ground Line or Keep Elevations "
                "in the Interpretation menu before drawing on.")
#: what a store that cannot be read or written raises
STORE_ERRORS = (OSError, ValueError, RuntimeError)
#: messages shown as warnings in the message bar (the others are confirmations)
WARNING_STARTS = ("The interpretation could not be saved", "The version could not be",
                  "The interpretation was saved, but", "Could not remember",
                  "The current interpretation was frozen", "This piece keeps",
                  "The ground line changed:", "The interpretation on ")
TOOLS = (("pan", "Pan"), ("line", "Line"), ("polygon", "Polygon"), ("point", "Point"),
         ("edit", "Edit"), ("note", "Note"))
#: QGIS theme icons of the row's buttons (the text is the fallback and the tooltip)
ICONS = {"pan": "mActionPan.svg", "line": "mActionCaptureLine.svg",
         "polygon": "mActionCapturePolygon.svg", "point": "mActionCapturePoint.svg",
         "edit": "mActionVertexToolActiveLayer.svg", "snap": "mIconSnapping.svg",
         "note": "mActionTextAnnotation.svg",
         "undo": "mActionUndo.svg", "redo": "mActionRedo.svg"}


def _icon_button(icon_name: str, text: str) -> QToolButton:
    from qgis.core import QgsApplication
    b = QToolButton()
    icon = QgsApplication.getThemeIcon(icon_name)
    if icon.isNull() or not icon.availableSizes():
        b.setText(text if len(text) <= 12 else text.split(" ")[0])
    else:
        b.setIcon(icon)
        b.setAutoRaise(True)
    b.setToolTip(text)
    return b


#: coverage-edge snap lines per (layer, settings): computing them grids the coverage
_EDGE_CACHE: dict = {}
#: soundings with at most this many layers give their layer tops as snap targets (a few-layer
#: model's boundaries; a smooth model's tops are a grid, not boundaries)
SNAP_LAYERS = 12


def current_author() -> str:
    scope = QgsExpressionContextUtils.globalScope()
    for name in ("user_full_name", "user_account_name"):
        value = scope.variable(name)
        if value:
            return str(value)
    import getpass
    try:
        return getpass.getuser()
    except Exception:                       # no account name available
        return ""


class InterpController(QObject):
    def __init__(self, dock):
        super().__init__(dock)
        # weak: a strong back-reference makes dock <-> controller a Python cycle, so the dock's
        # wrapper outlives its C++ object and a late garbage collection deletes it twice
        self._dock = weakref.ref(dock)
        self.tool = None
        self._sync = None
        self._targets = None                    # (exclude, SnapTargets): no store reads per move
        #: the map's layers read an edit's shapes after the section showed it (``changed``)
        self._layers_timer = QTimer(self)
        self._layers_timer.setSingleShot(True)
        self._layers_timer.timeout.connect(self._reload_layers_now)
        self._layers_store = None
        #: (feature, type suggestions, names in use) -> edited feature or None (cancel).
        #: Every drawn piece starts its own feature: interpretation stays per profile;
        #: linking across profiles is a separate, deliberate step.
        self.form_factory = lambda f, s, names: ask_feature(self.dock, f, s, names,
                                                            self.drawn_on)
        #: "Drawn on channel 6 of LA0001" while the form of a piece on a channel is asked
        self.drawn_on = ""
        #: (note, known categories) -> edited note or None (cancel)
        from ..ui.field_notes_dialog import ask_note
        self.note_form_factory = lambda note, cats: ask_note(self.dock, note, cats)
        self.bar = QHBoxLayout()
        self.buttons: dict = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for key, text in TOOLS:
            b = _icon_button(ICONS[key], text)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.stop() if k == "pan" else self.start(k))
            self.group.addButton(b)
            self.bar.addWidget(b)
            self.buttons[key] = b
        b = _icon_button(ICONS["snap"], "Snap to vertices of drawn pieces, borehole layer "
                                        "boundaries, the coverage fade edge and the ground "
                                        "line")
        b.setCheckable(True)
        b.setChecked(True)
        self.bar.addWidget(b)
        self.buttons["snap"] = b
        self.undo = InterpUndo(self, self._apply, self._apply_rows)
        # after every undo/redo the Edit tool's selection is read again from the store (it
        # must never hold an undone shape: the next edit would save it back)
        self.undo.stack.indexChanged.connect(self._refresh_selection)
        for text, slot, signal in (("Undo", self.undo.stack.undo, self.undo.stack.canUndoChanged),
                                   ("Redo", self.undo.stack.redo, self.undo.stack.canRedoChanged)):
            b = _icon_button(ICONS[text.lower()], text)
            b.setEnabled(False)
            b.clicked.connect(slot)
            signal.connect(b.setEnabled)
            self.bar.addWidget(b)
            self.buttons[text.lower()] = b
        # the buttons name the step they take back or do again ("Undo: Show Channel on Other
        # Profiles")
        self.undo.stack.undoTextChanged.connect(
            lambda t: self.buttons["undo"].setToolTip(f"Undo: {t}" if t else "Undo"))
        self.undo.stack.redoTextChanged.connect(
            lambda t: self.buttons["redo"].setToolTip(f"Redo: {t}" if t else "Redo"))
        #: everything that is not drawing lives in one menu, so the row stays short
        self.menu = QMenu(dock)
        self.menu.setToolTipsVisible(True)
        act = self.menu.addAction("Types…")
        act.setToolTip("Rename or merge interpretation types")
        act.triggered.connect(self.show_types)
        self.buttons["types"] = act
        act = self.menu.addAction("Export…")
        act.setToolTip("Export the selected feature's 3D pieces (in Edit), or all features of "
                       "the shown version, to GeoPackage or DXF")
        act.triggered.connect(self.export)
        self.buttons["export"] = act
        self.menu.addSeparator()
        act = self.menu.addAction("Field Notes…")
        act.setToolTip("The field notes of this profile: add, edit, switch off, delete")
        act.triggered.connect(self.show_field_notes)
        self.buttons["field_notes"] = act
        act = self.menu.addAction("Show Field Notes")
        act.setCheckable(True)
        act.setChecked(True)
        act.setToolTip("Draw the field notes along the top of the section")
        act.toggled.connect(self._show_field_notes)
        self.buttons["show_notes"] = act
        menu_button = QToolButton()
        menu_button.setText("Interpretation")
        menu_button.setToolTip("Types, export, field notes and versions of the interpretation")
        menu_button.setMenu(self.menu)
        menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.bar.addWidget(menu_button)
        #: asks for the export file (None cancels) and reports the result; tests replace them
        self.ask_path = self._ask_path
        self.info = lambda text: QMessageBox.information(self.dock, "Interpretation", text)
        self.bar.addStretch(1)
        from .interp_versions import VersionBar
        self.versions = VersionBar(self)
        self.menu.addSeparator()
        self.menu.addAction(self.versions.freeze_button)
        self.menu.addAction(self.versions.restore_button)
        self.menu.addSeparator()
        self.menu.addMenu(self.versions.compare_menu)
        self.menu.addSeparator()                # when the ground line changed under it
        for key, text, slot in (("follow_ground", FOLLOW_TEXT, self.follow_ground),
                                ("keep_elevations", KEEP_TEXT, self.keep_elevations)):
            act = self.menu.addAction(text)
            act.triggered.connect(lambda _=False, fn=slot: fn())
            self.buttons[key] = act
        self.menu.aboutToShow.connect(self.refresh_ground)
        self.bar.addWidget(self.versions.widget)
        self.buttons["pan"].setChecked(True)
        #: asks whether the interpretation follows a changed ground line: "follow", "keep" or
        #: None (cancel); tests replace it
        self.ask_ground = self._ask_ground
        #: a non-blocking message (the message bar); tests replace it
        self.notify = self._notify
        self.refresh_ground()
        #: asks the user to confirm a deletion; tests replace it
        self.confirm = lambda text: QMessageBox.question(
            self.dock, "Interpretation", text) == QMessageBox.StandardButton.Yes
        self.versions.refresh()                 # greyed out, saying why, until a profile opens
        dock.profile_changed.connect(self._profile_changed)

    @property
    def dock(self):
        return self._dock()

    # -- tools -------------------------------------------------------------------------------
    def writable(self) -> bool:
        """False while a frozen version is shown (read-only)."""
        prov = self.dock.provider
        if prov is None or prov.interp_version_id is None:
            return True
        store = prov.store
        return not store.has_interpretation() or prov.interp_version_id == \
                store.current_version().id

    def surface(self):
        """The drawn ground line of the open profile, or None."""
        try:
            self.dock._current_layers()         # fills the dock's cached topography
        except Exception:                       # a broken layer must not block drawing  # nosec B110
            pass
        return self.dock._topo

    def snap_targets(self, exclude: str | None = None):
        """Vertices of the open profile's current pieces (all features, but not the piece
        ``exclude`` being edited), the layer boundaries of the boreholes (none in a local
        section) and soundings drawn, and the ground line."""
        from ..core.interp_snap import SnapTargets
        if self._targets is not None and self._targets[0] == exclude:
            return self._targets[1]
        verts = [v for p in self.shown_pieces() if p.id != exclude for v in p.vertices]
        bounds = []
        try:
            ctx = self.dock.provider.drawn_context(self.dock.current_profile_id())
        except Exception:                       # broken context must not block drawing
            ctx = None
        surface = self.surface()
        for p in (ctx.points if ctx is not None else []):
            if p.kind not in ("borehole", "sounding"):
                continue
            top = p.z_top
            if top is None and surface is not None and len(surface[0]):
                top = float(np.interp(p.s, *surface))   # hung from the ground, as drawn
            if top is None:
                continue
            for iv in p.log:
                bounds += [(p.s, top - iv.top), (p.s, top - iv.bottom)]
            # a sounding's layer tops (the drawn bottom is no boundary); a smooth model's many
            # tops are no boundaries either (and 150,000 of them on a towed line)
            if p.kind == "sounding" and p.tops is not None and len(p.tops) <= SNAP_LAYERS:
                bounds += [(p.s, top - float(d)) for d in p.tops]
        targets = SnapTargets(verts, sorted(set(bounds)), surface,
                              lines=self._coverage_edges(surface))
        self._targets = (exclude, targets)
        return targets

    def _coverage_edges(self, surface) -> list:
        """The faded edge (coverage threshold contour) of every visible layer with its
        coverage fade on: the user draws "unreliable" zones along it by hand. Memoised per
        layer and settings; a mesh that cannot be gridded gives no edge."""
        from ..core import gridding
        prov = self.dock.provider
        out = []
        try:
            layers = prov.layers(self.dock.current_profile_id())
        except Exception:                       # a broken layer must not block drawing
            return out
        for layer in layers:
            st, mesh = layer.style, layer.mesh
            if (mesh is None or not st.visible or not st.fade_coverage
                    or mesh.coverage is None):
                continue
            thr = st.coverage_threshold
            if thr is None:
                thr = gridding.default_threshold(mesh.coverage,
                                                 getattr(mesh, "coverage_cut", None))
            topo_key = None if surface is None else (np.asarray(surface[0]).tobytes(),
                                                     np.asarray(surface[1]).tobytes())
            key = (layer.dataset.id, hash(mesh.vertices.tobytes()),
                   hash(mesh.coverage.tobytes()), thr, st.grid_cell, topo_key,
                   st.interpolation.key())
            lines = _EDGE_CACHE.get(key)
            if lines is None:
                try:
                    grid = gridding.grid_coverage(mesh, surface,
                                                  gridding.grid_shape(mesh, st.grid_cell),
                                                  st.interpolation)
                    lines = [x for _lv, ls in gridding.contour_lines(grid, [thr], False)
                             for x in ls]
                except ValueError:              # cannot be gridded: drawn as cells, no edge
                    lines = []
                _EDGE_CACHE[key] = lines
                while len(_EDGE_CACHE) > 8:
                    _EDGE_CACHE.pop(next(iter(_EDGE_CACHE)))
            out += lines
        return out

    def snap(self, s: float, z: float, tol_s: float, tol_z: float,
             exclude: str | None = None) -> tuple[float, float]:
        """(s, z) snapped to the nearest target when snapping is on; else unchanged."""
        from ..core.interp_snap import snap
        if not self.buttons["snap"].isChecked():
            return s, z
        hit = snap(s, z, self.snap_targets(exclude), tol_s, tol_z)
        return (s, z) if hit is None else hit

    def hover(self, plot_point) -> None:
        self.dock._hovered(None, plot_point)

    def current_pieces(self) -> list:
        store = self.dock.provider.store
        if not store.has_interpretation():
            return []
        return store.pieces(store.current_version().id, self.dock.current_profile_id())

    def shown_pieces(self) -> list:
        """``current_pieces`` without those switched off in QGIS's Layers panel: what the
        section draws, and all that can be picked or snapped to."""
        hidden = self.dock.provider.hidden_pieces(self.dock.current_profile_id())
        return [p for p in self.current_pieces() if p.id not in hidden]

    def start(self, kind: str) -> None:
        self._targets = None
        if kind == "note":
            self._start_note()
            return
        if (self.dock.provider is None or self.dock.current_profile_id() is None
                or not self.writable()):
            self.stop()
            return
        if kind != "edit" and self.decide_ground() is None:
            self.stop()                         # cancelled: no drawing starts
            return
        if kind == "edit":
            self.tool = EditTool(self.dock.canvas, self)
            self.dock.canvas.setTool(self.tool)
            self.buttons["edit"].setChecked(True)
            self.dock.canvas.setFocus()
            self._show_hint("edit")
            return
        canvas = self.dock.canvas
        self.tool = DrawTool(canvas, kind, lambda pts, k=kind: self._finished(k, pts),
                             on_cancel=self.stop,
                             on_hover=lambda pp: self.dock._hovered(None, pp),
                             snap=lambda s, z, pos: self.snap(s, z,
                                                              *plot_tolerance(canvas, pos)))
        self.dock.canvas.setTool(self.tool)
        self.buttons[kind].setChecked(True)
        self.dock.canvas.setFocus()
        self._show_hint(kind)

    def ensure_sync(self) -> None:
        """Rebuild the derived layers when attributes are edited in QGIS's own tools."""
        from ..ui.interp_layers import InterpSync, interp_layers
        prov = self.dock.provider
        layer = None
        if prov is not None and prov.store.has_interpretation():
            layer = interp_layers(prov.store, QgsProject.instance()).get("interp_features")
        if self._sync is not None and (layer is None or self._sync._layer is not layer):
            self._sync.detach()                 # another store, or none: never act on it again
            self._sync = None
        if layer is None or self._sync is not None:
            return
        store = prov.store
        # the derived (map/3D) layers always hold the current version; bound to this store
        self._sync = InterpSync(store, QgsProject.instance(), prov.notify_redraw,
                                version_id=lambda: store.current_version().id,
                                chainages=lambda: {p.id: p.chainage for p in store.profiles()},
                                places=prov.channel_places)

    def _profile_changed(self, *_args) -> None:
        self._targets = None
        self.ensure_sync()
        self.stop()
        self.undo.clear()
        self.versions.refresh(self.versions.combo.currentData() or "")

    def stop(self) -> None:
        dock = self.dock
        if dock is None:
            return
        dock.canvas.setTool(dock._pan_tool)
        self.tool = None
        self.buttons["pan"].setChecked(True)
        dock.set_tool_hint(None)

    def _refresh_selection(self, *_args) -> None:
        tool = self.tool
        selected = getattr(tool, "selected", None)
        if selected is None or self.dock is None or self.dock.provider is None:
            return
        store = self.dock.provider.store
        fresh = next((p for p in store.pieces(selected.version_id, selected.profile_id)
                      if p.id == selected.id), None)
        vertex = getattr(tool, "vertex", None)
        if fresh is None or vertex is None or vertex >= len(fresh.vertices):
            vertex = None
        tool.select(fresh, vertex)                      # a dragged vertex stays selected

    def _show_hint(self, kind: str) -> None:
        self.dock.set_tool_hint(TOOL_HINTS.get(kind))

    # -- saving ------------------------------------------------------------------------------
    def _based_on(self, profile_id: str) -> tuple[str, str]:
        try:
            for layer in self.dock.provider.layers(profile_id):
                if layer.mesh is not None or layer.traces is not None:
                    return layer.dataset.id, str(layer.dataset.version)
        except Exception:                   # a broken layer must not block saving  # nosec B110
            pass
        return "", ""

    def _drawn_on_text(self, piece) -> str:
        """"Drawn on channel 6 of LA0001": the channel of a swath a new piece belongs to, for
        the form; "" for a piece on no channel."""
        try:
            from .dock_context import drawn_on
            channel = drawn_on(self.dock.provider, piece)
            profile = self.dock.provider.store.profile(piece.profile_id)
        except Exception:                       # noqa: BLE001 - only the form's words
            return ""
        if not channel:
            return ""
        return f"Drawn on {channel[:1].lower()}{channel[1:]} of {profile.name}"

    def chainages(self) -> dict:
        return {p.id: p.chainage for p in self.dock.provider.store.profiles()}

    def _finished(self, kind: str, points: list) -> None:
        store = self.dock.provider.store
        profile_id = self.dock.current_profile_id()
        if profile_id is None:
            return
        if self.decide_ground() is None:        # the ground changed under it: cancelled
            return
        try:                                    # a tool event never raises
            with store.reading():               # one open file for all these questions
                store.ensure_interpretation()
                version = store.current_version()
                dataset, dversion = self._based_on(profile_id)
                points = clamp_to_surface(points, self.surface())
                # drawn on a channel of an array radar, the piece belongs to that channel
                piece = normalise(InterpPiece(
                    new_id(), version.id, "", profile_id, kind, points,
                    based_on_dataset=dataset, based_on_version=dversion,
                    channel_dataset=self.dock.provider.drawing_channel(profile_id)))
                names = self._names_on_profile(store, version.id, profile_id)
                types = type_suggestions(store.used_types())
                self.drawn_on = self._drawn_on_text(piece)  # the form says which channel
        except (*STORE_ERRORS, KeyError) as exc:
            self.notify(GROUND_FAILED.format(error=exc))
            return
        feature = InterpFeature(new_id(), version.id, author=current_author())
        edited = self.form_factory(feature, types, names)
        if edited is None:
            return
        if self.decide_ground() is None:        # changed while the form was open
            return
        edited.author = edited.author or feature.author
        piece.feature_id = edited.id
        # what is remembered goes with the step: whether the piece was drawn without heights,
        # and the ground the pieces hang on (undo and redo put both back exactly)
        try:
            with store.reading():
                without = self._drawn_without_heights(profile_id)
                states = self._states(profile_id, piece, without)
        except (*STORE_ERRORS, KeyError) as exc:
            self.notify(GROUND_FAILED.format(error=exc))
            return
        if states is not None:
            self.undo.push("Add piece", (None, None, states[0]), (edited, piece, states[1]))
            from .interp_visibility import say_if_hidden
            say_if_hidden(self, piece, edited)

    def changed(self, _version_id: str | None = None, pieces=None, features=(),
                written: bool = False) -> None:
        """Rebuild the derived layers from the current version (map and 3D never show a
        frozen one), add them if new, redraw the section (which shows the chosen version).
        ``pieces`` (ids): an edit of only these pieces and of the features ``features``
        (ids): only their map and 3D shapes are written anew (in the store, before this
        returns; ``written``: the edit's own write did that already), only the section is
        drawn again at once, and the map's layers read the new shapes a moment later
        (``LAYERS_RELOAD_MS``), once for a burst of edits."""
        from ..ui.interp_layers import (add_interp_layers, reload_interp_layers,
                                        sync_interp_categories)
        from .style_watch import own_change
        self._targets = None
        provider = self.dock.provider
        store = provider.store
        project = QgsProject.instance()
        with own_change(), store.reading():     # no restyle: redrawn once, below
            add_interp_layers(store, project)
            self.ensure_sync()
            if pieces is None:
                provider.rebuild_interpretation(store.current_version().id)
                reload_interp_layers(store, project)
            else:
                if not written:
                    provider.update_interpretation(pieces, features,
                                                   store.current_version().id)
                if features:                    # the section's symbols name the features
                    sync_interp_categories(store, project)
        if pieces is None:
            self._layers_timer.stop()           # just reloaded
            provider.notify_redraw()
            return
        provider.notify_interp()
        self._layers_store = store
        self._layers_timer.start(LAYERS_RELOAD_MS)

    def _reload_layers_now(self) -> None:
        """The map's interpretation layers read the shapes the edits wrote (deferred from
        ``changed``; the store holds them already)."""
        from ..ui.interp_layers import reload_interp_layers
        from .style_watch import own_change
        store, self._layers_store = self._layers_store, None
        dock = self.dock
        if store is None or dock is None or dock.provider is None \
                or dock.provider.store is not store or not store.has_interpretation():
            return                              # another project: its layers are its own
        try:
            with own_change():                  # a reload is no restyle: nothing redrawn
                reload_interp_layers(store, QgsProject.instance())
        except STORE_ERRORS as exc:             # saved; only the map's layers lag behind
            self.notify(LAYERS_NOT_REFRESHED.format(error=exc))

    # -- edits (through the undo stack) ------------------------------------------------------
    def _feature(self, piece):
        return next((f for f in self.dock.provider.store.features(piece.version_id)
                     if f.id == piece.feature_id), None)

    def replace_piece(self, old, new):
        """Save ``new`` in place of ``old`` (undoable); returns the saved piece. While the
        ground line changed under the interpretation the user decides first
        (``decide_ground``): cancelled, or after the pieces followed the ground, nothing is
        saved and the piece as it is now is returned."""
        import copy
        with self.dock.provider.store.reading():    # one open file for both questions
            why = self.edit_refusal(old)
            change = None if why else self.ground_change()
        if why:
            self.notify(why)
            return copy.deepcopy(old)
        answer = self.decide_ground(change)     # asks (outside the pass) only on a change
        if answer is None or answer == "followed":
            fresh = next((p for p in self.current_pieces() if p.id == old.id), None)
            return copy.deepcopy(fresh if fresh is not None else old)
        new = copy.deepcopy(new)
        with self.dock.provider.store.reading():    # one open file for these questions
            new.vertices = clamp_to_surface(new.vertices, self.surface())
            new = normalise(new)
            states = self._states(old.profile_id, old, None)
        if states is None:
            return copy.deepcopy(old)
        index = self.undo.stack.index()
        self.undo.push("Edit piece", (None, old, states[0]), (None, new, states[1]))
        if self.undo.stack.index() == index:
            return copy.deepcopy(old)           # could not be saved: as it is stored
        return new

    def delete_piece(self, piece) -> None:
        store = self.dock.provider.store
        try:                                    # from a tool event: never raises
            with store.reading():
                store._writable(piece.version_id)
                feature = self._feature(piece)
        except PermissionError:                 # a frozen version: never offered, refused
            raise
        except (*STORE_ERRORS, KeyError) as exc:
            self.notify(GROUND_FAILED.format(error=exc))
            return
        with store.reading():
            states = self._states(piece.profile_id, piece, None, deleting=True)
        if states is not None:
            self.undo.push("Delete piece", (feature, piece, states[0]),
                           (None, None, states[1]))

    def edit_refusal(self, piece) -> str | None:
        """Why ``piece`` cannot be edited now, or None: on a profile without heights a
        piece stored at elevations would be pulled onto the flat line."""
        from .topography import REAL_KINDS, marked_ids
        prov = self.dock.provider
        try:
            with prov.store.reading():
                surface = prov.surface(piece.profile_id)
                marked = marked_ids(prov.interp_state(piece.profile_id))
        except Exception:                       # cannot tell: the edit goes on as before
            return None
        if surface is None or surface.kind in REAL_KINDS or piece.id in marked:
            return None
        return KEEPS_ELEVATIONS

    def _states(self, profile_id: str, piece, without_heights, deleting: bool = False):
        """(before, after): what is remembered about how the profile's interpretation hangs
        on the ground (``topography.ground_state``) before and after ``piece`` is saved
        (drawn: ``without_heights`` says how; edited: None) or deleted. A piece drawn
        without heights is listed; one deleted leaves the list; a piece saved on real
        heights with nothing to decide agrees with the current ground only outside the
        stretch the pieces already hung on it cover (inside it the remembered line stays,
        so small changes add up until the note says so). None (with a message) when the
        store cannot be read."""
        import copy

        from .topography import (INTERP_GROUND, LOCAL_PIECE_IDS, REAL_KINDS, agreed_ground,
                                 hung_stretch, marked_ids)
        prov = self.dock.provider
        try:
            before = prov.interp_state(profile_id)
            after = copy.deepcopy(before)
            marked = marked_ids(before)
            if deleting:
                marked.discard(piece.id)
                after[LOCAL_PIECE_IDS] = sorted(marked) or None
                return before, after
            if without_heights:
                after[LOCAL_PIECE_IDS] = sorted(marked | {piece.id})
                return before, after
            surface = prov.surface(profile_id)
            if surface is None or surface.kind not in REAL_KINDS or piece.id in marked:
                return before, after
            store = prov.store
            pieces = store.pieces(store.current_version().id, profile_id)
            after[INTERP_GROUND] = agreed_ground(before[INTERP_GROUND], surface.line,
                                                 hung_stretch(pieces, before))
            return before, after
        except (*STORE_ERRORS, KeyError) as exc:
            self.notify(GROUND_FAILED.format(error=exc))
            return None

    def _drawn_without_heights(self, profile_id: str) -> bool:
        """Whether a piece drawn now on ``profile_id`` is drawn without real heights (in
        depth below a local or referenced local surface)."""
        from .topography import LOCAL_KINDS
        surface = self.dock.provider.surface(profile_id)
        return surface is not None and surface.kind in LOCAL_KINDS

    @staticmethod
    def _names_on_profile(store, version_id: str, profile_id, exclude=None) -> set[str]:
        """Names of the features drawn on this profile: interpretation is per profile, so
        "Clay A" on another profile is no clash."""
        here = {p.feature_id for p in store.pieces(version_id, profile_id)}
        return {f.name for f in store.features(version_id)
                if f.name and f.id in here and f.id != exclude}

    def edit_feature(self, feature_id: str) -> None:
        store = self.dock.provider.store
        version = store.current_version()
        feature = next((f for f in store.features(version.id) if f.id == feature_id), None)
        if feature is None:
            return
        names = self._names_on_profile(store, version.id, self.dock.current_profile_id(),
                                       exclude=feature_id)
        edited = self.form_factory(feature, type_suggestions(store.used_types()), names)
        if edited is None:
            return
        edited.author = edited.author or feature.author
        edited.extra = edited.extra or feature.extra
        self.undo.push("Edit attributes", (feature, None), (edited, None))

    def _apply(self, state: tuple, other: tuple) -> bool | None:
        """One side of an Add / Edit / Delete / attributes step: its feature and piece, and
        what is remembered about the profile's ground (``state[2]``, when the step carries
        it), written in one transaction. False (the step is dropped, nothing changed, said
        in the message bar) when the store cannot be written."""
        import copy

        from .topography import put_ground_state
        store = self.dock.provider.store
        feat, piece, *rest = state
        ofeat, opiece, *_ = other
        ground = rest[0] if rest else None
        version = (piece or feat or opiece or ofeat).version_id
        either = piece or opiece

        def rows() -> dict:                     # fresh copies: a write stamps what it saves
            return dict(features=[copy.deepcopy(feat)] if feat is not None else [],
                        pieces=[copy.deepcopy(piece)] if piece is not None else [],
                        deleted=[opiece.id] if piece is None and opiece is not None else [],
                        profile=copy.deepcopy(profile))
        written = False
        try:
            profile = None
            with store.reading():
                if ground is not None and either is not None:
                    profile = store.profile(either.profile_id)
                    put_ground_state(profile.metadata, ground)
                try:                            # the map and 3D shapes in the same write
                    inputs = self.dock.provider.derived_inputs(
                        [piece, opiece], [feat.id] if feat is not None else [], version)
                    store.write_interp(**rows(), derived=inputs)
                    written = True
                except Exception:               # noqa: BLE001 - the shapes must never cost  # nosec B110
                    pass                        # the edit: saved alone, shapes after it
                if not written:
                    store.write_interp(**rows())
        except (*STORE_ERRORS, KeyError) as exc:   # a slot never raises: the step is dropped
            self.notify(GROUND_FAILED.format(error=exc))
            return False
        try:                                    # only the shapes of what this step touched
            self.changed(version, pieces={p.id for p in (piece, opiece) if p is not None},
                         features={f.id for f in (feat, ofeat) if f is not None},
                         written=written)
        except STORE_ERRORS as exc:             # saved; only the map's layers lag behind
            self.notify(LAYERS_NOT_REFRESHED.format(error=exc))

    # -- the ground line changed under the interpretation -----------------------------------
    def ground_change(self) -> float | None:
        """``SectionDataProvider.ground_change`` of the open profile (None: nothing to
        decide, also when it cannot be told just now)."""
        dock = self.dock
        try:
            provider, pid = getattr(dock, "provider", None), dock.current_profile_id()
            if provider is None or pid is None:
                return None
            with provider.store.reading():
                return provider.ground_change(pid)
        except Exception:                       # still being built, or a broken layer: it
            return None                         # must not block drawing

    def refresh_ground(self, change=False) -> None:
        """The two ground commands are enabled only while there is something to decide
        (``change``: ``ground_change`` as already worked out). A drawing or edit tool active
        when the ground changes is stopped, with a message: nothing is drawn on a ground the
        interpretation does not hang on until the user decided."""
        if "follow_ground" not in self.buttons:
            return
        if change is False:
            change = self.ground_change()
        on = change is not None and self.writable()
        if on and isinstance(self.tool, (DrawTool, EditTool)):
            self.stop()
            self.notify(TOOL_STOPPED)
        for key, tip in (("follow_ground", FOLLOW_TIP), ("keep_elevations", KEEP_TIP)):
            self.buttons[key].setEnabled(on)
            self.buttons[key].setToolTip(tip if on else NO_GROUND_CHANGE_TIP)

    def _ask_ground(self, change: float) -> str | None:
        from ..core.numbers import fmt_trim
        box = QMessageBox(QMessageBox.Icon.Question, "Interpretation",
                          GROUND_QUESTION.format(x=fmt_trim(change, 2)),
                          QMessageBox.StandardButton.NoButton, self.dock)
        follow = box.addButton(FOLLOW_TEXT, QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton(KEEP_TEXT, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        return "follow" if clicked is follow else "keep" if clicked is keep else None

    def _notify(self, text: str) -> None:
        dock = self.dock
        if dock is not None:
            dock.readout.setText(text)
        try:
            from qgis.utils import iface

            from ..ids import NAME
            if iface is not None:
                bar = iface.messageBar()
                # what could not be done, or must be decided first, is a warning
                (bar.pushWarning if text.startswith(WARNING_STARTS) else bar.pushSuccess)(
                    NAME, text)
        except Exception:                       # no QGIS window (tests, a closed bar)  # nosec B110
            pass

    def decide_ground(self, change=False) -> str | None:
        """Before drawing or editing: when the ground line changed under the interpretation,
        ask once whether it follows; "unchanged" when there was nothing to decide,
        "followed" / "kept" after the answer, None when cancelled or when the answer could
        not be saved (then nothing is drawn or saved either). ``change``: ``ground_change``
        as just worked out (False: worked out here)."""
        if change is False:
            change = self.ground_change()
        if change is None or not self.writable():
            return "unchanged"
        answer = self.ask_ground(change)
        if answer == "follow":
            return "followed" if self.follow_ground() is not None else None
        if answer == "keep":
            return "kept" if self.keep_elevations() else None
        return None

    def _ground_state(self, profile_id: str) -> tuple:
        """(profile id, the editable version's pieces on it, what is remembered about how
        they hang on the ground): what a ground command changes, for its undo step."""
        import copy
        return (profile_id, copy.deepcopy(self.current_pieces()),
                self.dock.provider.interp_state(profile_id))

    def follow_ground(self) -> int | None:
        """Every piece of the open profile in the editable version hung on the remembered
        ground keeps its depth below ground: re-hung from the remembered ground line onto
        the current one, which becomes the remembered one (on a profile now without heights
        the pieces are in depth again, listed as drawn without heights, and settle once
        heights return). Pieces drawn without heights since stay as drawn. One undo step;
        returns how many pieces moved, None when it could not be saved."""
        import copy

        from ..core.numbers import fmt_trim
        from .topography import (INTERP_GROUND, KEPT_LOCAL, LOCAL_PIECE_IDS, REAL_KINDS,
                                 ground_record, marked_ids, remembered_ground)
        change = self.ground_change()
        if change is None or not self.writable():
            return 0
        prov, pid = self.dock.provider, self.dock.current_profile_id()
        try:
            before = self._ground_state(pid)
            surface = prov.surface(pid)
        except (*STORE_ERRORS, KeyError) as exc:
            self.notify(GROUND_FAILED.format(error=exc))
            return None
        old = remembered_ground(before[2])
        waiting = marked_ids(before[2])
        pieces = copy.deepcopy(before[1])
        (os_, oz), (ns, nz) = old, surface.line
        n = 0
        for p in pieces:
            if p.id in waiting:
                continue
            n += 1
            p.vertices = [(float(s), float(np.interp(s, ns, nz) - (np.interp(s, os_, oz) - z)))
                          for s, z in p.vertices]
        after = copy.deepcopy(before[2])
        if surface.kind in REAL_KINDS:
            after[INTERP_GROUND], after[KEPT_LOCAL] = ground_record(surface.line), None
        else:                                   # all in depth again: they settle later
            after = {INTERP_GROUND: None, LOCAL_PIECE_IDS: sorted(p.id for p in pieces) or None,
                     KEPT_LOCAL: None}
        self.undo.push_with(self._apply_ground, FOLLOW_TEXT, before, (pid, pieces, after))
        if getattr(self, "_ground_failed", False):
            return None
        x = fmt_trim(change, 2)
        self.notify(FOLLOWED_ONE.format(x=x) if n == 1 else FOLLOWED.format(n=n, x=x))
        return n

    def keep_elevations(self) -> bool:
        """No piece moves; the current ground line becomes the remembered one (on a
        profile now without heights the remembered real ground stays, so that nothing can
        be shifted twice, and the question rests until heights return). One undo step;
        False when there was nothing to keep or it could not be saved."""
        import copy

        from .topography import INTERP_GROUND, KEPT_LOCAL, REAL_KINDS, ground_record
        if self.ground_change() is None or not self.writable():
            return False
        prov, pid = self.dock.provider, self.dock.current_profile_id()
        try:
            before = self._ground_state(pid)
            surface = prov.surface(pid)
        except (*STORE_ERRORS, KeyError) as exc:
            self.notify(GROUND_FAILED.format(error=exc))
            return False
        after = copy.deepcopy(before[2])
        if surface.kind in REAL_KINDS:
            after[INTERP_GROUND] = ground_record(surface.line)
        else:
            after[KEPT_LOCAL] = True
        self.undo.push_with(self._apply_ground, KEEP_TEXT, before, (pid, before[1], after))
        if getattr(self, "_ground_failed", False):
            return False
        self.notify(KEPT)
        return True

    def _apply_ground(self, state: tuple, _other: tuple) -> bool | None:
        """One side of a ground command: the pieces as they were (or moved) and what is
        remembered about how they hang on the ground, in one transaction."""
        import copy

        from .topography import put_ground_state
        pid, pieces, ground = state
        store = self.dock.provider.store
        self._ground_failed = False
        try:
            profile = store.profile(pid)
            put_ground_state(profile.metadata, ground)
            store.save_pieces(copy.deepcopy(pieces), profile)     # all or nothing
        except (*STORE_ERRORS, KeyError) as exc:   # a slot never raises: the step is
            self._ground_failed = True             # dropped, nothing changed
            self.notify(GROUND_FAILED.format(error=exc))
            return False
        try:                                    # only the shapes of the profile's pieces
            self.changed(store.current_version().id,
                         pieces={p.id for p in pieces} | {p.id for p in _other[1]})
        except STORE_ERRORS as exc:             # saved; only the map's layers lag behind
            self.notify(LAYERS_NOT_REFRESHED.format(error=exc))
        self.dock._update_info()

    def _start_note(self) -> None:
        from .interp_tools import NoteTool
        if self.dock.provider is None or self.dock.current_profile_id() is None:
            self.stop()
            return
        from qgis.core import QgsProject

        from ..ui.field_note_layers import stretch_rgb
        rgb = stretch_rgb(self.dock.provider.store, QgsProject.instance())
        self.tool = NoteTool(self.dock.canvas, self._note_finished, on_cancel=self.stop,
                             on_hover=self.hover, rgb=rgb)
        self.dock.canvas.setTool(self.tool)
        self.buttons["note"].setChecked(True)
        self.dock.canvas.setFocus()
        self._show_hint("note")

    def _note_finished(self, s_from: float, s_to: float | None) -> None:
        from ..core.field_notes import FieldNote
        from ..core.interpretation import new_id
        from ..ui.field_notes_dialog import categories
        store, profile_id = self.dock.provider.store, self.dock.current_profile_id()
        if profile_id is None:
            return
        note = self.note_form_factory(FieldNote(new_id(), profile_id, s_from, s_to, ""),
                                      categories(store))
        if note is None:
            return
        self.undo.push_with(self._apply_note, "Add note", (None,), (note,))

    def _apply_note(self, state: tuple, other: tuple) -> None:
        """Undo/redo of a field note: save the state's note, or delete the other one."""
        from ..ui.field_notes_dialog import after_change, save_note
        store = self.dock.provider.store
        (note,), (other_note,) = state, other
        if note is not None:
            save_note(store, note)
        elif other_note is not None:
            store.delete_field_note(other_note.id)
        after_change(store, self.dock.provider)

    def show_field_notes(self) -> None:
        from ..ui.field_notes_dialog import FieldNotesDialog, after_change
        profile_id = self.dock.current_profile_id()
        if self.dock.provider is None or profile_id is None:
            return
        store = self.dock.provider.store
        changed = []

        def on_change():
            changed.append(True)
            after_change(store, self.dock.provider)
        dlg = FieldNotesDialog(store, profile_id, on_change, self.dock,
                               provider=self.dock.provider)
        dlg.exec()
        dlg.deleteLater()
        if changed:     # the list's edits are not on the stack: its note commands are stale
            self.undo.clear()

    def _show_field_notes(self, on: bool) -> None:
        provider = self.dock.provider
        if provider is not None:
            provider.show_field_notes = bool(on)
            provider.notify_redraw()                # notes are read with each context

    def show_types(self) -> None:
        from ..ui.interp_types import TypesDialog
        if self.dock.provider is None:          # greyed out then; never raises if called
            return
        store = self.dock.provider.store
        if not self.writable():
            return
        store.ensure_interpretation()
        TypesDialog(self.dock, lambda: store.type_counts(store.current_version().id),
                    self.rename_type).exec()

    def _ask_path(self) -> str | None:
        from qgis.PyQt.QtWidgets import QFileDialog
        path, _f = QFileDialog.getSaveFileName(self.dock, "Export interpretation", "",
                                               "GeoPackage (*.gpkg);;DXF (*.dxf)")
        return path or None

    def export(self) -> int:
        """Export the selected piece's feature (Edit tool) or every feature of the shown
        version; returns the number of pieces written."""
        from ..ui.interp_export import export_pieces, held_back_lines
        prov = self.dock.provider
        version = None if prov is None else prov.shown_interp_version()
        if version is None:
            return 0
        selected = getattr(self.tool, "selected", None)
        ids = None if selected is None else {selected.feature_id}
        path = self.ask_path()
        if not path:
            return 0
        if not path.lower().endswith((".gpkg", ".dxf")):
            path += ".gpkg"
        try:
            # pieces drawn while a profile had no heights, which has them now, are re-hung
            # first (settling otherwise waits until that profile is opened in the panel);
            # when that cannot be written, nothing is exported
            settled, changed = [], False
            try:
                from .topography import waits_to_settle
                for p in prov.store.profiles():
                    if not waits_to_settle(p.metadata):
                        continue
                    if prov.settle_local_interpretation(p.id):
                        settled.append(p.id)
                    changed = changed or not waits_to_settle(prov.store.profile(p.id).metadata)
            except BaseException:
                self.undo.clear()               # the pieces may have moved: stale states
                raise
            if changed:                         # what is remembered changed: stale states
                self.undo.clear()
            if settled:
                self.dock._reload_interp_layers()
            # a profile without heights is held back: its pieces have no real elevations
            held = {p.id for p in prov.store.profiles() if prov.is_local(p.id)}
            n = export_pieces(prov.store, version, ids, path, held_back=held,
                              places=prov.channel_places(version))
        except (OSError, ValueError, RuntimeError) as exc:
            self.info(f"Export failed: {exc}")
            return 0
        lines = [f"Exported {n} piece{'s' if n != 1 else ''} to {path}"]
        self.info("\n".join(lines + held_back_lines(prov.store, version, ids, held)))
        return n

    # -- regrouping (one undo step each) -----------------------------------------------------
    def _apply_rows(self, state: tuple, other: tuple) -> None:
        import copy
        store = self.dock.provider.store
        feats, pieces = state
        ofeats, opieces = other
        for f in feats:
            store.save_feature(copy.deepcopy(f))
        for p in pieces:
            store.save_piece(copy.deepcopy(p))
        keep_p = {p.id for p in pieces}
        for p in opieces:
            if p.id not in keep_p:
                store.delete_piece(p.id)
        keep_f = {f.id for f in feats}
        gone = [f for f in ofeats if f.id not in keep_f]
        if gone:
            # a feature still holding a piece drawn after this step stays: deleting it would
            # take that piece with it (delete_feature cascades)
            used = {p.feature_id for p in store.pieces(gone[0].version_id)}
            for f in gone:
                if f.id not in used:
                    store.delete_feature(f.id)
        # only the shapes of the rows this step touched (and of their features' pieces)
        self.changed(pieces={p.id for p in (*pieces, *opieces)},
                     features={f.id for f in (*feats, *ofeats)})

    def move_piece_to(self, piece, feature_id: str | None) -> None:
        """Give ``piece`` to feature ``feature_id``; ``None`` splits it off as a new feature
        with the old one's attributes (no name). A feature left without pieces goes."""
        import copy
        store = self.dock.provider.store
        store._writable(piece.version_id)
        if feature_id == piece.feature_id:
            return
        feats = {f.id: f for f in store.features(piece.version_id)}
        if feature_id is not None and feature_id not in feats:
            raise KeyError(feature_id)
        old = feats.get(piece.feature_id)
        before_f, after_f = ([old] if old else []), []
        if feature_id is None:
            new = InterpFeature(new_id(), piece.version_id, author=current_author())
            if old is not None:
                new.type, new.confidence, new.note = old.type, old.confidence, old.note
                new.extra = copy.deepcopy(old.extra)
            after_f.append(new)
            feature_id = new.id
        moved = copy.deepcopy(piece)
        moved.feature_id = feature_id
        if old is not None and any(p.feature_id == old.id and p.id != piece.id
                                   for p in store.pieces(piece.version_id)):
            after_f.append(old)
        self.undo.push_rows("Move piece", (before_f, [piece]), (after_f, [moved]))

    def merge_features(self, gone_id: str, keep_id: str) -> None:
        """All pieces of ``gone_id`` join ``keep_id``; ``gone_id`` is deleted."""
        import copy
        store = self.dock.provider.store
        feats = {}
        for v in store.versions():
            feats.update({f.id: f for f in store.features(v.id)})
        gone, keep = feats.get(gone_id), feats.get(keep_id)
        if gone is None or keep is None:
            raise KeyError(gone_id if gone is None else keep_id)
        store._writable(gone.version_id)
        if gone_id == keep_id:
            return
        if keep.version_id != gone.version_id:
            raise ValueError("features of different versions cannot be merged")
        pieces = [p for p in store.pieces(gone.version_id) if p.feature_id == gone_id]
        moved = [copy.deepcopy(p) for p in pieces]
        for p in moved:
            p.feature_id = keep_id
        self.undo.push_rows("Merge features", ([gone], pieces), ([], moved))

    def rename_type(self, old: str, new: str) -> int:
        """Every current feature of type ``old`` (any case) gets ``new``; a type already used
        with ``new``'s spelling in another case is taken over, which merges the two."""
        import copy
        store = self.dock.provider.store
        if not store.has_interpretation() or not new.strip():
            return 0
        feats = store.features(store.current_version().id)
        targets = [f for f in feats if f.type.strip().lower() == old.strip().lower()]
        spelling = next((f.type for f in feats if f not in targets
                         and f.type.strip().lower() == new.strip().lower()), new.strip())
        before = [f for f in targets if f.type != spelling]
        if not before:
            return 0
        after = [copy.deepcopy(f) for f in before]
        for f in after:
            f.type = spelling
        self.undo.push_rows("Rename type", (before, []), (after, []))
        return len(after)
