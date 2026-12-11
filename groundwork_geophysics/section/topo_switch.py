"""The section panel's "Topography" combo: which surface depth models hang from, and the
"Reference Height…" button of a profile without heights."""
from __future__ import annotations

import weakref

from qgis.PyQt.QtWidgets import QComboBox, QLabel, QToolButton

from .apply_others import BUTTON_TEXT, TOPO_CHOICE_TIP, TOPO_NO_CHOICE_TIP
from .topography import LOCAL_KINDS, reference_height, station_line

#: "Local", "Model top" and "Soundings" are indicators, never chosen by hand: "Local" is shown
#: (and the only entry enabled) while the profile has no heights of its own (a local model's
#: top or the flat line); "Model top" while the ground is the top of a model with elevations;
#: "Soundings" while it is the line through the elevations of the profile's soundings
ENTRIES = (("Stations", "stations"), ("DEM", "dem"), ("Local", "local"),
           ("Model top", "model"), ("Soundings", "soundings"))
LOCAL_INDEX = 2
MODEL_INDEX = 3
SOUNDINGS_INDEX = 4
INDICATORS = ("local", "model", "soundings")
REFERENCE_TEXT = "Reference Height…"
REFERENCE_TIP = ("Type the height of one point on this profile, which has no heights yet: the "
                 "section and its interpretation move to real elevations through it")
REFERENCE_OFF_TIP = ("Only for a profile without heights; this one has heights from its "
                     "stations, the DEM, a model or its soundings")
NO_PROFILE_TIP = "Open a profile first"
LOCAL_TIP = ("This profile has no heights yet: the section is drawn in depth below its "
             "surface. Set a reference height, or add stations with heights, or choose an "
             "elevation model in Context Layers…, which serves every profile at once.")
#: under the section after a reference height was set while other profiles have none
REFERENCE_SET = ("Reference height set. Reference Height… can give it to the other profiles "
                 "without heights too: tick Also give it to the other profiles there.")
#: the last entry of the Topography list: an action, not a choice
APPLY = "apply"
#: the "Stations" entry, disabled while the profile hangs from the DEM for want of them
NO_STATIONS_TIP = "This profile has no stations with heights"
MODEL_TOP_TIP = ("The ground is the top edge of the first model with elevations; add stations "
                 "with heights or an elevation model for a surveyed ground")
SOUNDINGS_TIP = ("The ground is the line through the elevations of this profile's soundings, "
                 "straight between them and level beyond the outermost. Add stations with "
                 "heights or an elevation model for a surveyed ground.")


class TopoSwitch:
    """Combo (Stations/DEM/Local) bound to the open profile of ``dock``. The choice is saved
    in the profile by ``provider.set_topography_source``; DEM is disabled without DEM data.
    "Reference Height…" sets the reference of a profile without heights (on the dock's
    undo stack); its dialog offers, unticked, to give it to the other profiles without
    heights too (``apply_others``, one more undo step). "Apply to Other Profiles…" at the end
    of the list gives the choice of Stations or DEM to the others that have both."""

    def __init__(self, dock):
        self.dock = weakref.proxy(dock)         # no reference cycle with the dock
        self.label = QLabel("Topography")
        self.combo = QComboBox()
        for text, key in ENTRIES:
            self.combo.addItem(text, key)
        # the last entry gives the choice of Stations or DEM to other profiles (not a choice
        # of its own: picking it opens Apply to Other Profiles…)
        self.combo.insertSeparator(self.combo.count())
        self.combo.addItem(BUTTON_TEXT, APPLY)
        self.apply_index = self.combo.count() - 1
        self.combo.setToolTip("Surface the depth models hang from")
        self.combo.currentIndexChanged.connect(self._changed)
        self.reference_button = QToolButton()
        self.reference_button.setText(REFERENCE_TEXT)
        self.reference_button.clicked.connect(self._ask_reference)
        #: (parent, electrodes, length, current) -> (s, z), None (cancel) or False (remove);
        #: (s, z, give it to the others too) when the dialog offered that; tests replace it
        self.ask_reference = self._ask_dialog
        #: the other profiles without heights the dialog offers to give the same (asked)
        self._others = 0
        #: what Apply to Other Profiles… of the list gives: "topography" or None
        self.apply_what: str | None = None
        self.sync()

    def _ask_dialog(self, parent, electrodes, length, current):
        from ..ui.reference_height_dialog import ask_reference_height
        return ask_reference_height(parent, electrodes, length, current, self._others)

    def _surface_kind(self, provider, profile) -> str | None:
        try:
            surface = provider.surface(profile.id)
        except Exception:                       # a broken dataset must not break the panel
            return None
        return None if surface is None else surface.kind

    def sync(self) -> None:
        """Show the open profile's saved choice; disable DEM when it has no data. A saved
        "dem" without DEM data shows "Stations", the surface actually used (the saved
        choice is kept, so the DEM is used again once it has data). A profile without
        stations with heights that hangs from the DEM (a line from the map) shows "DEM",
        "Stations" disabled. A profile whose ground is the top of a model with elevations
        shows "Model top" (DEM stays enabled when it has data), one whose ground is the line
        through its soundings' elevations "Soundings" (likewise). A profile without heights
        shows "Local", the only entry enabled, and enables "Reference Height…"."""
        try:
            provider, profile = self.dock.provider, self.dock._profile
        except ReferenceError:                  # the dock is gone
            return
        have_dem = False
        choice = "stations"
        local = no_stations = model_top = soundings = referenced = False
        if provider is not None and profile is not None:
            have_dem = provider.has_dem(profile.id)
            try:                                # fresh: the dock's copy may predate a switch
                metadata = provider.store.profile(profile.id).metadata
                choice = metadata.get("topography", "stations")
                referenced = reference_height(metadata) is not None
                no_stations = station_line(provider.store.station_sets(profile.id)) is None
            except KeyError:
                pass
            kind = self._surface_kind(provider, profile)
            local = kind in LOCAL_KINDS
            model_top = kind == "model"
            soundings = kind == "soundings"
            no_stations = no_stations and kind == "dem"   # on the DEM for want of stations
        if choice == "dem" and not have_dem:
            choice = "stations"
        if no_stations:
            choice = "dem"
        if model_top:
            choice = "model"
        if soundings:
            choice = "soundings"
        if local:
            choice = "local"
        model = self.combo.model()
        self.combo.blockSignals(True)
        indicated = model_top or soundings
        model.item(0).setEnabled(not local and not no_stations and not indicated)
        model.item(0).setToolTip(NO_STATIONS_TIP if no_stations or indicated else "")
        model.item(1).setEnabled(have_dem and not local)
        model.item(LOCAL_INDEX).setEnabled(local)
        model.item(MODEL_INDEX).setEnabled(model_top)
        model.item(MODEL_INDEX).setToolTip(MODEL_TOP_TIP)
        model.item(SOUNDINGS_INDEX).setEnabled(soundings)
        model.item(SOUNDINGS_INDEX).setToolTip(SOUNDINGS_TIP)
        self.combo.view().setRowHidden(LOCAL_INDEX, not local)
        self.combo.view().setRowHidden(MODEL_INDEX, not model_top)
        self.combo.view().setRowHidden(SOUNDINGS_INDEX, not soundings)
        self.combo.setCurrentIndex(max(0, self.combo.findData(choice)))
        self.combo.setEnabled(profile is not None)
        self.combo.setToolTip(LOCAL_TIP if local else MODEL_TOP_TIP if model_top else
                              SOUNDINGS_TIP if soundings else
                              "Surface the depth models hang from")
        self.combo.blockSignals(False)
        self.reference_button.setEnabled(local)
        self.reference_button.setToolTip(REFERENCE_TIP if local else
                                         NO_PROFILE_TIP if profile is None else
                                         REFERENCE_OFF_TIP)
        both = model.item(0).isEnabled() and model.item(1).isEnabled()
        self.apply_what = "topography" if profile is not None and not local and both \
            else None
        apply = model.item(self.apply_index)
        apply.setEnabled(self.apply_what is not None)
        apply.setToolTip(NO_PROFILE_TIP if profile is None else
                         TOPO_CHOICE_TIP if self.apply_what else TOPO_NO_CHOICE_TIP)
        self.combo.view().setRowHidden(self.apply_index, local)
        self.combo.view().setRowHidden(self.apply_index - 1, local)     # its separator

    def _apply_to_others(self, *_args) -> None:
        """Apply to Other Profiles… at the end of the list: the choice of Stations or DEM."""
        try:
            if self.apply_what is not None:
                self.dock.apply_others.start(self.apply_what)
        except ReferenceError:                  # the dock is gone
            return

    def _changed(self, _index: int) -> None:
        try:
            dock = self.dock
            if dock.provider is None or dock._profile is None:
                return
            source = self.combo.currentData()
            if source == APPLY:                 # an action, not a choice: the list goes back
                self.sync()
                self._apply_to_others()
                return
            if source in INDICATORS:            # an indicator, not a choice
                return
            dock.provider.set_topography_source(dock._profile.id, source)
        except ReferenceError:                  # the dock is gone
            return

    def _ask_reference(self, *_args) -> None:
        try:
            dock = self.dock
            provider, profile = dock.provider, dock._profile
        except ReferenceError:                  # the dock is gone
            return
        if provider is None or profile is None:
            return
        from .dock import REFERENCE_FAILED, STORE_ERRORS
        try:
            fresh = provider.store.profile(profile.id)
            electrodes = provider.electrodes(profile.id)
        except KeyError:
            return
        except STORE_ERRORS as exc:             # a slot never raises
            dock.readout.setText(REFERENCE_FAILED.format(error=exc))
            return
        self._others = self._without_heights(provider, profile.id)
        answer = self.ask_reference(self.reference_button.window(), electrodes,
                                    fresh.chainage.length,
                                    fresh.metadata.get("reference_height"))
        if answer is None:
            return
        if answer is False:
            dock.set_reference_height(None, None)
            return
        also = len(answer) > 2 and bool(answer[2])
        if dock.set_reference_height(*answer[:2]) is not None:
            return                                  # not set: the readout says why
        if also:                                    # the Apply machinery: one step, one line
            from .apply_others import reference_plan
            plan = reference_plan(provider, profile.id)
            ticked = [t.profile_id for t in plan.targets if t.ticked]
            if ticked:
                dock.apply_others.apply(plan, ticked)
        elif self._others:
            dock.readout.setText(REFERENCE_SET)     # how the other profiles get it

    @staticmethod
    def _without_heights(provider, profile_id: str) -> int:
        """The other profiles without heights and without a reference height of their own:
        those the dialog offers to give the same."""
        try:
            return sum(1 for p in provider.store.profiles()
                       if p.id != profile_id and provider.is_local(p.id)
                       and reference_height(p.metadata) is None)
        except Exception:                           # noqa: BLE001 - only an offer
            return 0
