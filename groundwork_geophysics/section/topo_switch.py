"""The section panel's "Topography" combo: which surface depth models hang from, and the
"Reference Height…" button of a profile without heights."""
from __future__ import annotations

import weakref

from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QComboBox, QLabel, QToolButton

from .apply_others import (BUTTON_TEXT, TOPO_CHOICE_TIP, TOPO_NO_CHOICE_TIP,
                           TOPO_NO_REFERENCE_TIP, TOPO_REFERENCE_TIP)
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
#: under the section after a reference height was set through the button
REFERENCE_SET = ("Reference height set. The button beside Reference Height… gives it to the "
                 "other profiles without heights.")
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
    undo stack). The small button beside it gives the open profile's topography to other
    profiles (``apply_others``): its reference height to the others without heights, or
    its choice of Stations or DEM to the others that have both."""

    def __init__(self, dock):
        self.dock = weakref.proxy(dock)         # no reference cycle with the dock
        self.label = QLabel("Topography")
        self.combo = QComboBox()
        for text, key in ENTRIES:
            self.combo.addItem(text, key)
        self.combo.setToolTip("Surface the depth models hang from")
        self.combo.currentIndexChanged.connect(self._changed)
        self.reference_button = QToolButton()
        self.reference_button.setText(REFERENCE_TEXT)
        self.reference_button.clicked.connect(self._ask_reference)
        #: (parent, electrodes, length, current) -> (s, z), None (cancel) or False (remove);
        #: tests replace it
        from ..ui.reference_height_dialog import ask_reference_height
        self.ask_reference = ask_reference_height
        self.apply_button = QToolButton()
        self.apply_button.setObjectName("apply_topography")
        self.apply_button.setText(BUTTON_TEXT)
        self.apply_button.setAutoRaise(True)
        icon = QgsApplication.getThemeIcon("/mActionEditCopy.svg")
        if not icon.isNull():
            self.apply_button.setIcon(icon)
        self.apply_button.clicked.connect(self._apply_to_others)
        #: what the button gives to other profiles: "reference", "topography" or None
        self.apply_what: str | None = None
        self.sync()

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
        self.apply_what = None if profile is None else \
            ("reference" if referenced else None) if local else \
            "topography" if both else None
        self.apply_button.setEnabled(self.apply_what is not None)
        self.apply_button.setToolTip(
            NO_PROFILE_TIP if profile is None else
            TOPO_REFERENCE_TIP if self.apply_what == "reference" else
            TOPO_NO_REFERENCE_TIP if local else
            TOPO_CHOICE_TIP if self.apply_what == "topography" else TOPO_NO_CHOICE_TIP)

    def _apply_to_others(self, *_args) -> None:
        """The button beside Reference Height…: Apply to Other Profiles…."""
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
        answer = self.ask_reference(self.reference_button.window(), electrodes,
                                    fresh.chainage.length,
                                    fresh.metadata.get("reference_height"))
        if answer is None:
            return
        if answer is False:
            dock.set_reference_height(None, None)
        elif dock.set_reference_height(*answer) is None and \
                len(provider.store.profiles()) > 1:
            dock.readout.setText(REFERENCE_SET)     # how the other profiles get it
