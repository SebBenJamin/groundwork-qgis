"""Apply to Other Profiles…: one setting of a radargram, of a swath or of the open profile
given to other profiles of the project, chosen in a list.

A ``Plan`` says what is given (``header``), to which profiles it can go (``targets``: only
those the setting applies to; the ticked ones get it) and what it will change, in a sentence
with counts. Only the chosen setting is copied: everything else each profile and radargram
has stays its own, and a value that belongs to one file (a time zero) is taken from each
file itself, never from the one the choice comes from. Every application is one step on the
section panel's undo stack.

The plans (``*_plan``) read the store only; ``ApplyOthers`` asks, applies and says what was
done and what was left as it was."""
from __future__ import annotations

import math
import weakref
from dataclasses import dataclass, field

from ..core.dataset_types import is_radar_kind
from ..core.numbers import fmt_count, fmt_trim

MENU_TEXT = "Apply to Other Profiles"
TITLE = "Apply to Other Profiles"
BUTTON_TEXT = "Apply to Other Profiles…"
#: the entries of a radargram's row: (what, text)
ENTRIES = (("look", "Display…"), ("velocity", "Velocity…"), ("time_zero", "Time Zero Source…"),
           ("channel", "Shown Channel…"))
TIPS = {
    "look": "Give other radargrams this one's display: its steps, clip, colours, opacity and "
            "the depth shown",
    "velocity": "Set this radargram's velocity on the radargrams of other profiles",
    "time_zero": "Take time zero from the same source on other radargrams: each gets its own "
                 "value, from its own file",
    "channel": "Show the channel with this number on other swaths too",
}
UNDO_HINT = "Ctrl+Z in the section panel takes it back."
ONLY_THIS = "Nothing else is changed."
NO_VELOCITY_TIP = "This radargram has no velocity yet: set it in Dataset info… first"
TYPED_ZERO_TIP = ("This radargram's time zero was typed, so there is no source to give to "
                  "others: choose From the file or First arrival in Dataset info… first")
UNKNOWN_ZERO = ("It cannot be told where the time zero of “{name}” comes from: choose From "
                "the file or First arrival in Dataset info… first.")
NO_CHANNELS_TIP = "Only for a swath: this radargram is not one of several channels"
SEPARATE_TIP = ("This swath shows its channels as separate layers, so it has no one channel "
                "shown")
NO_NUMBER_TIP = "The files of this swath state no channel numbers to go by"
NO_OTHER_RADAR_TIP = "There is no other radargram in the project"
#: said instead of the list when no profile is left to apply to
NONE_LEFT = {
    "look": "There is no other radargram in the project to give this display to.",
    "velocity": "Every other radargram of the project has this velocity already.",
    "time_zero": "There is no other radargram in the project.",
    "channel": "No other swath can show channel {n}: {why}.",
    "reference": "No other profile is without heights at {s} m along its line.",
    "topography": "No other profile has both stations with heights and an elevation model "
                  "set to another choice.",
}
MOVES = ("Drawings on {n} of them stay at their heights and may no longer sit on their "
         "reflectors.")
SOURCE_WORDS = {"file": "From the file", "first_arrival": "First arrival"}
WILL_ZERO = {
    "file": "Time zero of {where} will be the value each radargram's own file states.",
    "first_arrival": "Time zero of {where} will be measured in each file: every radargram "
                     "gets its own first arrival.",
}
DONE_ZERO = {
    "file": "Time zero of {where} is now the value each radargram's own file states.",
    "first_arrival": "Time zero of {where} is now each radargram's own first arrival.",
}
#: why a radargram kept its time zero (``ui.radar_box.own_time_zero``)
LEFT_WHY = {"no_value": "the file states no time zero", "not_found": "file not found",
            "unreadable": "file cannot be read", "unclear": "no clear first arrival"}
MEASURING = "Measuring the first arrival: file {i} of {n}"
CANCELLED = "Cancelled: nothing was changed."
FAILED = "Could not write the Groundwork file: {error}. Nothing was changed."
#: Apply to Other Profiles… at the end of the Topography list
TOPO_REFERENCE_TIP = ("Apply to Other Profiles…: give this profile's reference height to "
                      "other profiles without heights")
TOPO_CHOICE_TIP = ("Apply to Other Profiles…: set Topography on other profiles that have "
                   "stations with heights and an elevation model as on this one")
TOPO_NO_REFERENCE_TIP = ("This profile has no heights yet: set a reference height first; "
                         "then it can be given to the other profiles without heights")
TOPO_NO_CHOICE_TIP = ("This profile's ground has one source only, so there is no choice to "
                      "give to other profiles. An elevation model chosen in Context Layers… "
                      "serves every profile at once")
TOPO_WORDS = {"stations": "Stations", "dem": "DEM"}


def counted(n: int, one: str, many: str) -> str:
    return f"{fmt_count(n)} {one if n == 1 else many}"


@dataclass
class Target:
    """A profile a setting can go to: its ``items`` are the ids of the radargrams that get
    it (empty when the setting is the profile's own); ``text`` is its row in the list and
    ``ticked`` whether the row starts ticked."""
    profile_id: str
    name: str
    items: list = field(default_factory=list)
    text: str = ""
    ticked: bool = True


@dataclass
class Plan:
    """One setting to give to other profiles. ``will`` and ``done`` are sentences with
    ``{where}`` ("931 radargrams of 133 profiles"); ``notes`` are lines said under the list;
    ``moves``: the change moves sections under what was drawn on them; ``value`` is what
    ``ApplyOthers`` applies; ``none``: why there is nothing to do (then no targets)."""
    what: str
    header: str
    will: str = ""
    done: str = ""
    targets: list = field(default_factory=list)
    by_items: bool = True
    notes: list = field(default_factory=list)
    moves: bool = False
    value: dict = field(default_factory=dict)
    none: str = ""
    drawn: set = field(default_factory=set)     # the profiles with drawings on them

    def chosen(self, profile_ids) -> list:
        wanted = set(profile_ids)
        return [t for t in self.targets if t.profile_id in wanted]

    def where(self, profile_ids) -> str:
        """"931 radargrams of 133 profiles", or "133 profiles" for a profile's setting."""
        targets = self.chosen(profile_ids)
        profiles = counted(len(targets), "profile", "profiles")
        if not self.by_items:
            return profiles
        n = sum(len(t.items) for t in targets)
        return f"{counted(n, 'radargram', 'radargrams')} of {profiles}"

    def count_text(self, profile_ids) -> str:
        """The count beside Select All: "133 profiles, 931 radargrams"."""
        targets = self.chosen(profile_ids)
        text = counted(len(targets), "profile", "profiles")
        if self.by_items:
            n = sum(len(t.items) for t in targets)
            text += f", {counted(n, 'radargram', 'radargrams')}"
        return text

    def will_text(self, profile_ids) -> str:
        """What OK will change, with the lines that go with it."""
        lines = [self.will.format(where=self.where(profile_ids))]
        drawn = len(self.drawn & set(profile_ids)) if self.moves else 0
        if drawn:
            lines.append(MOVES.format(n=fmt_count(drawn)))
        return " ".join(lines)


def _rows(targets: list, own_id: str = "") -> None:
    """Give every target its row text: its name and how many radargrams get the setting."""
    for t in targets:
        if t.text:
            continue
        n = counted(len(t.items), "radargram", "radargrams")
        if t.profile_id == own_id:
            n = counted(len(t.items), "other radargram", "other radargrams")
            t.text = f"{t.name} (this profile, {n})"
        else:
            t.text = f"{t.name} ({n})" if t.items else t.name


def _radar_by_profile(store) -> list:
    """[(profile, its radargrams)] of the profiles that hold radargrams, in the store's
    order; the datasets are read at once."""
    found: dict = {}
    for d in store.datasets():
        if is_radar_kind(d.kind):
            found.setdefault(d.profile_id, []).append(d)
    return [(p, found[p.id]) for p in store.profiles() if p.id in found]


def _find(rows: list, dataset_id: str):
    return next((d for _p, ds in rows for d in ds if d.id == dataset_id), None)


def _profile_name(rows: list, profile_id: str) -> str:
    return next((p.name for p, _ds in rows if p.id == profile_id), "")


def velocity_of(dataset) -> float | None:
    """The radar velocity (m/s) the radargram is hung with, None without a usable one."""
    try:
        v = float((dataset.reader_options or {}).get("velocity"))
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def velocity_text(v: float) -> str:
    """"0.112": a radar velocity in m/ns as the fields show it, in the QGIS locale."""
    return fmt_trim(v * 1e-9, 4)


def _drawn_profiles(provider) -> set:
    """The ids of the profiles with drawings in the interpretation version shown."""
    store = provider.store
    try:
        if not store.has_interpretation():
            return set()
        version = provider.shown_interp_version() or store.current_version().id
        return {p.profile_id for p in store.pieces(version)}
    except Exception:                           # noqa: BLE001 - a note, never an error
        return set()


def velocity_plan(provider, dataset_id: str) -> Plan | None:
    """This radargram's velocity for every other radargram that has another one."""
    from .data import layer_name
    rows = _radar_by_profile(provider.store)
    source = _find(rows, dataset_id)
    if source is None:
        return None
    v = velocity_of(source)
    if v is None:
        return Plan("velocity", "", none=NO_VELOCITY_TIP + ".")
    text = velocity_text(v)
    plan = Plan("velocity", f"Velocity {text} m/ns of “{layer_name(source)}” "
                            f"({_profile_name(rows, source.profile_id)})",
                f"Velocity {text} m/ns will be set on {{where}}.",
                f"Velocity {text} m/ns set on {{where}}.", moves=True,
                value={"velocity": v}, drawn=_drawn_profiles(provider))
    same = 0
    for profile, datasets in rows:
        items = []
        for d in datasets:
            if d.id == source.id:
                continue
            other = velocity_of(d)
            if other is not None and math.isclose(other, v, rel_tol=1e-9):
                same += 1
            else:
                items.append(d.id)
        if items:
            plan.targets.append(Target(profile.id, profile.name, items))
    _rows(plan.targets, source.profile_id)
    if same and plan.targets:
        plan.notes.append(f"{counted(same, 'other radargram has', 'other radargrams have')} "
                          "this velocity already.")
    if not plan.targets:
        plan.none = NONE_LEFT["velocity"]
    return plan


def look_source(provider, dataset) -> tuple:
    """(the style whose look a row of ``dataset`` stands for, the ids that share it
    already): a swath's one look and its channels, else the radargram's own."""
    group = provider.channel_group(dataset.profile_id)
    if group is not None and group.index_of(dataset.id) is not None:
        return provider.style(group.current.dataset_id), set(group.ids)
    return provider.style(dataset.id), {dataset.id}


def look_plan(provider, dataset_id: str) -> Plan | None:
    """This radargram's (or its swath's) display for the other radargrams of the same
    kind."""
    from .data import layer_name
    from .layer_list import trace_look_text
    from .style_store import same_method
    store = provider.store
    rows = _radar_by_profile(store)
    source = _find(rows, dataset_id)
    if source is None:
        return None
    style, shared = look_source(provider, source)
    look = trace_look_text(style.clip_percent, style.gain, style.scale, style.max_depth)
    opacity = f", opacity {fmt_trim(100 * style.opacity, 0)} %" if style.opacity < 1 else ""
    plan = Plan("look", f"The display of “{layer_name(source)}” "
                        f"({_profile_name(rows, source.profile_id)}): {look}{opacity}",
                "This display will be given to {where}. Which channel a swath shows and "
                "whether a layer is ticked stay.",
                "Display given to {where}.", value={"source": source.id})
    wanted = {d.id for d in same_method(store, dataset_id)} - shared
    for profile, datasets in rows:
        items = [d.id for d in datasets if d.id in wanted]
        if items:
            plan.targets.append(Target(profile.id, profile.name, items))
    _rows(plan.targets, source.profile_id)
    if not plan.targets:
        plan.none = NONE_LEFT["look"]
    return plan


def time_zero_plan(provider, dataset_id: str, source: str) -> Plan | None:
    """The time zero source ("file" or "first_arrival") for every other radargram, each
    with the value of its own file."""
    from .data import layer_name
    rows = _radar_by_profile(provider.store)
    found = _find(rows, dataset_id)
    if found is None:
        return None
    plan = Plan("time_zero", f"Time zero source “{SOURCE_WORDS[source]}” of "
                             f"“{layer_name(found)}” "
                             f"({_profile_name(rows, found.profile_id)})",
                WILL_ZERO[source], DONE_ZERO[source], moves=True, value={"source": source},
                drawn=_drawn_profiles(provider))
    for profile, datasets in rows:
        items = [d.id for d in datasets if d.id != found.id]
        if items:
            plan.targets.append(Target(profile.id, profile.name, items))
    _rows(plan.targets, found.profile_id)
    if not plan.targets:
        plan.none = NONE_LEFT["time_zero"]
    return plan


def channel_plan(provider, dataset_id: str) -> Plan | None:
    """The channel number this swath shows, for the other swaths that have a channel with
    that number and show another one."""
    store = provider.store
    rows = _radar_by_profile(store)
    source = _find(rows, dataset_id)
    if source is None:
        return None
    group = provider.channel_group(source.profile_id)
    if group is None:
        tip = SEPARATE_TIP if provider.channels(source.profile_id) is not None \
            else NO_CHANNELS_TIP
        return Plan("channel", "", none=tip + ".")
    number = group.current.number
    if not group.by_number or number < 1:
        return Plan("channel", "", none=NO_NUMBER_TIP + ".")
    plan = Plan("channel", f"Channel {number}, as shown on "
                           f"{_profile_name(rows, source.profile_id)}",
                f"Channel {number} will be shown on {{where}}.",
                f"Channel {number} is shown on {{where}}.", by_items=False,
                value={"number": number, "shown": {}})
    already = without = 0
    for profile, _datasets in rows:
        if profile.id == source.profile_id:
            continue
        other = provider.channel_group(profile.id)
        if other is None:
            continue                            # no swath, or its channels are separate
        hit = next((c for c in other.channels if c.number == number), None) \
            if other.by_number else None
        if hit is None:
            without += 1
        elif other.current.dataset_id == hit.dataset_id:
            already += 1
        else:
            plan.targets.append(Target(profile.id, profile.name, text=profile.name))
            plan.value["shown"][profile.id] = hit.dataset_id
    plan.value["without"] = without
    if already:
        plan.notes.append(f"{counted(already, 'swath shows', 'swaths show')} channel "
                          f"{number} already.")
    if without:
        plan.notes.append(f"{counted(without, 'swath has', 'swaths have')} no channel "
                          f"{number} and {'keeps its' if without == 1 else 'keep their'} "
                          "channel.")
    if not plan.targets:
        why = "they show it already" if already and not without else \
            "none of them has a channel with this number" if without and not already else \
            "they show it already or have no channel with this number"
        if not already and not without:
            why = "there is no other swath"
        plan.none = NONE_LEFT["channel"].format(n=number, why=why)
    return plan


def reference_plan(provider, profile_id: str) -> Plan | None:
    """The open profile's reference height for the other profiles without heights whose
    line reaches as far as the point it is given at."""
    from .topography import LOCAL_KINDS, reference_height
    store = provider.store
    profiles = store.profiles()
    source = next((p for p in profiles if p.id == profile_id), None)
    ref = None if source is None else reference_height(source.metadata)
    if ref is None:
        return None
    s, z = ref
    s_text, z_text = fmt_trim(s, 2), fmt_trim(z, 2)
    plan = Plan("reference", f"Reference height {z_text} m at {s_text} m along the profile, "
                             f"as on {source.name}",
                f"Reference height {z_text} m at {s_text} m along the profile will be set "
                "on {where}. What was drawn on them without heights moves with the "
                "section.",
                f"Reference height {z_text} m set on {{where}}.", by_items=False,
                value={"reference": {"s": float(s), "z": float(z)}})
    short = 0
    for p in profiles:
        if p.id == profile_id:
            continue
        surface = provider.surface(p.id)
        if surface is None or surface.kind not in LOCAL_KINDS:
            continue                            # it has real heights: nothing to lift
        if p.chainage.length + 1e-6 < s:
            short += 1
            continue
        own = reference_height(p.metadata)
        if own is not None and math.isclose(own[0], s, abs_tol=1e-6) \
                and math.isclose(own[1], z, abs_tol=1e-6):
            continue                            # it has this reference height already
        target = Target(p.id, p.name, text=p.name)
        if own is not None:                     # the user's own value: only when ticked
            target.text = (f"{p.name} (has {fmt_trim(own[1], 2)} m at "
                           f"{fmt_trim(own[0], 2)} m)")
            target.ticked = False
        plan.targets.append(target)
    if short:
        some = counted(short, "profile without heights is", "profiles without heights are")
        plan.notes.append(f"{some} shorter than {s_text} m and not listed.")
    if any(not t.ticked for t in plan.targets):
        plan.notes.append("Profiles that have a reference height of their own are not "
                          "ticked: tick them to replace it.")
    if not plan.targets:
        plan.none = NONE_LEFT["reference"].format(s=s_text)
    return plan


def has_choice(provider, profile_id: str) -> bool:
    """Whether Topography offers Stations and DEM for the profile: it has stations with
    heights and the elevation model has data along it."""
    from .topography import station_line
    try:
        return station_line(provider.store.station_sets(profile_id)) is not None \
            and provider.has_dem(profile_id)
    except Exception:                           # noqa: BLE001 - asked for a button's state
        return False


def topography_plan(provider, profile_id: str) -> Plan | None:
    """The open profile's choice of Stations or DEM for the other profiles that have both
    and are set to the other one."""
    store = provider.store
    profiles = store.profiles()
    source = next((p for p in profiles if p.id == profile_id), None)
    if source is None or not has_choice(provider, profile_id):
        return None
    choice = source.metadata.get("topography", "stations")
    if choice not in TOPO_WORDS:
        return None
    word = TOPO_WORDS[choice]
    plan = Plan("topography", f"Topography “{word}”, as on {source.name}",
                f"Topography “{word}” will be set on {{where}}.",
                f"Topography “{word}” set on {{where}}.", by_items=False,
                value={"topography": choice})
    for p in profiles:
        if p.id != profile_id and p.metadata.get("topography", "stations") != choice \
                and has_choice(provider, p.id):
            plan.targets.append(Target(p.id, p.name, text=p.name))
    if not plan.targets:
        plan.none = NONE_LEFT["topography"]
    return plan


#: the message-bar line after an Apply to Other Profiles step is undone or done again
UNDONE, REDONE = "Undone", "Done again"
AGAIN = "{word}: {step} ({n} {profiles})."


def _profiles_in(provider, state) -> int:
    """How many profiles an Apply step's state touches: its keys are profile ids or dataset
    ids (then their profiles are counted)."""
    try:
        keys = set(state)
        ids = {p.id for p in provider.store.profiles()}
        if keys <= ids:
            return len(keys)
        return len({d.profile_id for d in provider.store.datasets() if d.id in keys})
    except Exception:                           # noqa: BLE001 - only a count in a message
        return 0


def left_text(left: dict) -> str:
    """"6 left as they were: file not found (4), no clear first arrival (2).": the
    radargrams that kept their time zero, by why (``LEFT_WHY``); "" when none was left."""
    total = sum(left.values())
    if not total:
        return ""
    if total == 1:
        why = next(why for why, n in left.items() if n)
        return f"1 left as it was: {LEFT_WHY[why]}."
    parts = [f"{LEFT_WHY[why]} ({fmt_count(n)})" for why, n in left.items() if n]
    return f"{fmt_count(total)} left as they were: {', '.join(parts)}."


class ApplyOthers:
    """Apply to Other Profiles… of the section panel ``dock``: the entries of a radargram's
    row, the Topography list and the Reference Height dialog, the list dialog, the application as one undo
    step and the message that says what was done."""

    def __init__(self, dock):
        self.dock = weakref.proxy(dock)         # no reference cycle with the dock
        from ..ui.apply_dialog import ask_apply, measuring_progress
        #: (parent, plan) -> the ticked profile ids, or None when cancelled; tests replace it
        self.ask = ask_apply
        #: (parent, count) -> a progress with ``step(i) -> bool`` (False: cancelled) and
        #: ``close()``; tests replace it
        self.progress = measuring_progress
        self._error: str | None = None

    # -- the entries of a row ------------------------------------------------------------------
    def entries(self, dataset_id: str) -> list:
        """[(what, text, why it is off or "", tooltip)] for the row of ``dataset_id``;
        empty when it is no radargram. Cheap: nothing is read from the files."""
        provider = self.dock.provider
        if provider is None:
            return []
        store = provider.store
        datasets = store.datasets()
        d = next((d for d in datasets if d.id == dataset_id), None)
        if d is None or not is_radar_kind(d.kind):
            return []
        others = any(is_radar_kind(o.kind) and o.id != d.id for o in datasets)
        out = []
        for what, text in ENTRIES:
            off = "" if others else NO_OTHER_RADAR_TIP
            if not off and what == "velocity" and velocity_of(d) is None:
                off = NO_VELOCITY_TIP
            if not off and what == "time_zero" and \
                    (d.reader_options or {}).get("time_zero_from") == "user":
                off = TYPED_ZERO_TIP
            if what == "channel":               # a swath's alone, whatever else there is
                off = channel_off(provider, d) or off
            out.append((what, text, off, TIPS[what]))
        return out

    # -- asking and applying -------------------------------------------------------------------
    def _plan(self, what: str, dataset_id: str | None) -> Plan | None:
        dock = self.dock
        provider = dock.provider
        if what == "velocity":
            return velocity_plan(provider, dataset_id)
        if what == "look":
            return look_plan(provider, dataset_id)
        if what == "channel":
            return channel_plan(provider, dataset_id)
        if what == "time_zero":
            source = self._zero_source(dataset_id)
            return source if isinstance(source, Plan) or source is None else \
                time_zero_plan(provider, dataset_id, source)
        profile_id = dock.current_profile_id()
        if profile_id is None:
            return None
        if what == "reference":
            return reference_plan(provider, profile_id)
        return topography_plan(provider, profile_id)

    def _zero_source(self, dataset_id: str):
        """"file" or "first_arrival": the source the radargram's time zero comes from, as
        Dataset info… shows it (the one kept with it, else what its value amounts to,
        measured in its file); a ``Plan`` that says why not when it cannot be told."""
        import os

        from ..readers.radar_info import radar_source
        from ..ui.radar_box import measured_first_arrival, source_of
        from .data import layer_name
        provider = self.dock.provider
        d = next((d for d in provider.store.datasets() if d.id == dataset_id), None)
        if d is None:
            return None
        options, p = d.reader_options or {}, d.provenance or {}
        kept = options.get("time_zero_from")
        if kept in SOURCE_WORDS:
            return kept
        if kept == "user":
            return Plan("time_zero", "", none=TYPED_ZERO_TIP + ".")
        path = provider.source_path(d)
        found = measured_first_arrival(d.reader, radar_source(path, options),
                                       p.get("reserved_samples")) \
            if os.path.isfile(path) else None
        arrival = found[0] if found is not None and found[1] else None
        zero = options.get("time_zero")
        if zero is None:                        # hung at the file's value (or at 0)
            zero = p.get("time_zero_file")
        source = source_of(zero, p.get("time_zero_file"), arrival, p.get("step"))
        if source is None:
            return Plan("time_zero", "", none=UNKNOWN_ZERO.format(name=layer_name(d)))
        return source

    def start(self, what: str, dataset_id: str | None = None) -> bool:
        """Ask which profiles get the setting ``what`` and give it to them. True when it
        was applied."""
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtWidgets import QApplication
        try:
            dock = self.dock
            provider = dock.provider
        except ReferenceError:                  # the dock is gone
            return False
        if provider is None:
            return False
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)   # every profile is asked
        try:
            with provider.store.reading():
                plan = self._plan(what, dataset_id)
        finally:
            QApplication.restoreOverrideCursor()
        if plan is None:
            return False
        if plan.none or not plan.targets:
            self._say(plan.none)
            return False
        ticked = self.ask(dock.window(), plan)
        if not ticked:
            return False
        return self.apply(plan, ticked)

    def apply(self, plan: Plan, profile_ids) -> bool:
        """Give the plan's setting to its targets among ``profile_ids``: one undo step, one
        redraw, one message."""
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtWidgets import QApplication
        targets = plan.chosen(profile_ids)
        if not targets:
            return False
        ids = [t.profile_id for t in targets]
        self._error = None
        extra = ""
        if plan.what == "time_zero":            # its own progress: the files are read
            done = self._apply_time_zero(plan, targets)
            if done is None:
                return False
            ids, extra = done
        else:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                getattr(self, f"_do_{plan.what}")(plan, targets)
            finally:
                QApplication.restoreOverrideCursor()
        if self._error is not None:
            self._say(self._error)
            return False
        text = plan.done.format(where=plan.where(ids)) if ids else ""
        text = " ".join(part for part in (text, extra, UNDO_HINT if ids else "") if part)
        self._say(text)
        return bool(ids)

    def _say(self, text: str) -> None:
        if not text:
            return
        dock = self.dock
        dock.readout.setText(text)
        dock.layer_list.say(text)

    def _push(self, apply, text: str, before, after) -> None:
        """One undo step named ``text`` (the Undo and Redo buttons' tooltips show it). When it
        is undone or done again, one line in the message bar says so, with how many
        profiles it touches, and the readout's sentence about the step goes."""
        n = _profiles_in(self.dock.provider, before)
        calls = [0]
        proxy = self

        def run(state, other):
            ok = apply(state, other)
            calls[0] += 1
            if calls[0] > 1 and ok is not False:  # the first call is the step itself
                proxy._said_again(UNDONE if calls[0] % 2 == 0 else REDONE, text, n)
            return ok
        self.dock.interp.undo.push_with(run, text, before, after)

    def _said_again(self, word: str, text: str, n: int) -> None:
        try:
            dock = self.dock
        except ReferenceError:                  # the panel went meanwhile
            return
        line = AGAIN.format(word=word, step=text, n=fmt_count(n),
                            profiles="profile" if n == 1 else "profiles")
        if dock.readout.text() and dock.readout.text() != line:
            dock.readout.setText("")            # the step's own sentence no longer holds
        dock.layer_list.say(line)

    # -- velocity and time zero: reader options ------------------------------------------------
    def _options_step(self, text: str, after: dict) -> None:
        """One undo step that sets ``after`` (dataset id -> {key: value}); undoing it puts
        back what each dataset had for those keys."""
        provider = self.dock.provider
        had = {d.id: d.reader_options or {} for d in provider.store.datasets()
               if d.id in after}
        before = {i: {k: had[i].get(k) for k in keys} for i, keys in after.items()
                  if i in had}
        self._push(self._set_options, text, before, {i: after[i] for i in before})

    def _set_options(self, state, _other) -> bool:
        from .dock import STORE_ERRORS
        try:
            self.dock.provider.set_options(state)
        except STORE_ERRORS as exc:
            self._error = FAILED.format(error=exc)
            self.dock.readout.setText(self._error)
            return False
        return True

    def _do_velocity(self, plan: Plan, targets: list) -> None:
        self._options_step("Apply Velocity to Other Profiles",
                           {i: dict(plan.value) for t in targets for i in t.items})

    def _apply_time_zero(self, plan: Plan, targets: list):
        """(the profile ids with a radargram that took the source, what was left and why),
        or None when cancelled. Every radargram gets the value of its own file."""
        from ..ui.radar_box import own_time_zero
        provider = self.dock.provider
        source = plan.value["source"]
        wanted = {i: t for t in targets for i in t.items}
        datasets = [d for d in provider.store.datasets() if d.id in wanted]
        progress = self.progress(self.dock.window(), len(datasets)) \
            if source == "first_arrival" else None
        after, left, taken = {}, {}, {}
        try:
            for i, d in enumerate(datasets):
                if progress is not None and not progress.step(i):
                    self._say(CANCELLED)
                    return None
                value, why = own_time_zero(d, provider.source_path(d), source)
                if value is None:
                    left[why] = left.get(why, 0) + 1
                    continue
                after[d.id] = {"time_zero": float(value), "time_zero_from": source}
                taken.setdefault(wanted[d.id].profile_id, []).append(d.id)
        finally:
            if progress is not None:
                progress.close()
        for t in targets:                       # the counts say what took the source
            t.items = taken.get(t.profile_id, [])
        ids = [t.profile_id for t in targets if t.items]
        if after:
            self._options_step("Apply Time Zero Source to Other Profiles", after)
        extra = left_text(left)
        if after and self._error is None and self._slices_old(ids):
            from ..ui.time_slice_layers import SLICES_OLD
            extra = " ".join(part for part in (extra, SLICES_OLD) if part)
        return ids, extra

    def _slices_old(self, profile_ids) -> bool:
        from qgis.core import QgsProject

        from ..ui.time_slice_layers import slice_layers
        try:
            return bool(profile_ids) and bool(slice_layers(QgsProject.instance()))
        except Exception:                       # noqa: BLE001 - a note, never an error
            return False

    # -- the display ---------------------------------------------------------------------------
    def _do_look(self, plan: Plan, targets: list) -> None:
        from .style_store import antenna_ratio, applied
        dock = self.dock
        provider = dock.provider
        wanted = {i for t in targets for i in t.items}
        datasets = {d.id: d for d in provider.store.datasets()}
        source = datasets[plan.value["source"]]
        style, _shared = look_source(provider, source)
        before = {i: provider.style(i) for i in wanted if i in datasets}
        after = {i: applied(style, before[i], antenna_ratio(source, datasets[i]))
                 for i in before}
        self._push(dock._apply_styles, "Apply Display to Other Profiles", before, after)

    # -- the channel shown ---------------------------------------------------------------------
    def _do_channel(self, plan: Plan, targets: list) -> None:
        provider = self.dock.provider
        after = {t.profile_id: plan.value["shown"][t.profile_id] for t in targets}
        before = {}
        for profile_id in after:
            group = provider.channel_group(profile_id)
            if group is not None:
                before[profile_id] = group.current.dataset_id
        self._push(self._show_channels, "Show Channel on Other Profiles", before,
                   {i: after[i] for i in before})

    def _show_channels(self, state, _other) -> bool:
        self.dock.provider.set_shown_channels(state)    # the open profile's row follows
        return True

    # -- topography ----------------------------------------------------------------------------
    def _do_topography(self, plan: Plan, targets: list) -> None:
        provider = self.dock.provider
        ids = {t.profile_id for t in targets}
        before = {p.id: {"topography": p.metadata.get("topography")}
                  for p in provider.store.profiles() if p.id in ids}
        self._push(self._set_metadata, "Apply Topography to Other Profiles", before,
                   {i: dict(plan.value) for i in before})

    def _set_metadata(self, state, _other) -> bool:
        from .dock import STORE_ERRORS
        try:
            self.dock.provider.set_profile_metadata(state)
        except STORE_ERRORS as exc:
            self._error = FAILED.format(error=exc)
            self.dock.readout.setText(self._error)
            return False
        return True

    def _do_reference(self, plan: Plan, targets: list) -> None:
        """Profiles with nothing drawn on them get the reference height in one write; one
        with drawings is lifted as Reference Height… lifts it, its drawings with it."""
        from .topography import reference_height, waits_to_settle
        dock = self.dock
        provider = dock.provider
        store = provider.store
        ids = {t.profile_id for t in targets}
        wanted = dict(plan.value["reference"])
        with store.reading():
            drawn = _drawn_current(store)
            plain_before, careful_before, careful_after = {}, [], []
            for p in store.profiles():
                if p.id not in ids:
                    continue
                stored = reference_height(p.metadata)
                current = None if stored is None else {"s": stored[0], "z": stored[1]}
                if p.id in drawn or waits_to_settle(p.metadata):
                    careful_before.append((p.id, current, dock._reference_snapshot(p.id)))
                    careful_after.append((p.id, dict(wanted), {}))
                else:
                    plain_before[p.id] = {"reference_height": current}
        before = {"plain": plain_before, "careful": careful_before}
        after = {"plain": {i: {"reference_height": dict(wanted)} for i in plain_before},
                 "careful": careful_after}
        self._push(self._set_references, "Apply Reference Height to Other Profiles",
                   before, after)

    def _set_references(self, state, other) -> bool:
        from .dock import STORE_ERRORS, _shifted_snapshot
        dock = self.dock
        provider = dock.provider
        try:
            with provider.held():
                if state["plain"]:
                    provider.set_profile_metadata(state["plain"])
                for (profile_id, ref, snap), (_i, _r, other_snap) in zip(state["careful"],
                                                                         other["careful"]):
                    if snap:
                        provider.write_interp_snapshot(profile_id, ref, snap["pieces"],
                                                       snap["ground"])
                    else:                       # the first time: worked out, then kept
                        s, z = (None, None) if ref is None else (ref["s"], ref["z"])
                        dz = provider.set_reference_height(profile_id, s, z)
                        snap.update(_shifted_snapshot(other_snap, dz))
            if state["careful"]:
                dock._reload_interp_layers()
        except STORE_ERRORS as exc:
            self._error = FAILED.format(error=exc)
            dock.readout.setText(self._error)
            return False
        return True


def _drawn_current(store) -> set:
    """The ids of the profiles with pieces in the editable interpretation version."""
    if not store.has_interpretation():
        return set()
    return {p.profile_id for p in store.pieces(store.current_version().id)}


def channel_off(provider, dataset) -> str:
    """Why Shown Channel… is off for the row of ``dataset`` ("" when it is on)."""
    group = provider.channel_group(dataset.profile_id)
    if group is None:
        return SEPARATE_TIP if provider.channels(dataset.profile_id) is not None \
            else NO_CHANNELS_TIP
    if group.index_of(dataset.id) is None:
        return NO_CHANNELS_TIP
    if not group.by_number or group.current.number < 1:
        return NO_NUMBER_TIP
    return ""
