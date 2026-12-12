"""The channels of an array radar on one profile (pure Python).

An array records several antennas side by side in one pass; Groundwork keeps one radargram per
channel on the swath's profile, each with how far its antenna ran beside the line (the reader
option ``lateral_offset``, metres, positive to the left of the line's direction). The
radargrams of a profile form a channel group when there are two or more of them and at least
one runs beside the line; the section panel then shows one of them at a time and steps through
them in the order of the channel numbers their files state (1, 2, 3 …, whichever side of the
line channel 1 ran on). A channel whose number is not known (its file cannot be read and no
number was kept for it) is slotted in among the numbered ones by its distance beside the
line. Where no file states a number, or two state the same, the order is from the left of the
line to the right. Radargrams that all lie on the line (two antennas on one line) are no
group, and datasets of other kinds never belong to one.

A radargram on the line is one of the array's channels (its middle one) only when it belongs
to the array (``_of_array``): another radargram that happens to lie on the same profile stays
a layer of its own."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace

from .dataset_types import is_radar_kind


@dataclass(frozen=True)
class Channel:
    """One channel of a group: its dataset, its name, how far it ran beside the line (m,
    positive to the left of the line's direction) and the channel number its file states (0
    when it states none)."""
    dataset_id: str
    name: str
    offset: float
    number: int = 0


@dataclass(frozen=True)
class ChannelGroup:
    """A profile's channels in the order they are stepped through (``channels_of``), and the
    one shown."""
    channels: tuple
    shown: int = 0

    @property
    def numbered(self) -> bool:
        """Whether every channel has a number of its own from its file, and they stand in
        that order."""
        return numbered(self.channels)

    @property
    def by_number(self) -> bool:
        """Whether the channels stand in the order of their files' channel numbers: all of
        them numbered, or the ones without a known number slotted in among the others by
        their distance beside the line."""
        return _number_order(self.channels) == self.channels

    @property
    def complete(self) -> bool:
        """Whether the known channel numbers are also the channels' places in the group
        (1, 2, 3 … without a gap; a channel without a known number stands where the missing
        number would): only then is "Channel 5 of 7" true."""
        return self.by_number and all(c.number == i + 1 for i, c in enumerate(self.channels)
                                      if c.number >= 1)

    @property
    def current(self) -> Channel:
        return self.channels[self.shown]

    @property
    def ids(self) -> list[str]:
        return [c.dataset_id for c in self.channels]

    def index_of(self, dataset_id: str) -> int | None:
        """Where ``dataset_id`` stands in the group (0 = the first), or None."""
        return next((i for i, c in enumerate(self.channels) if c.dataset_id == dataset_id),
                    None)

    def stepped(self, step: int) -> Channel | None:
        """The channel ``step`` places from the shown one, or None past either end of the
        pass (stepping stops there)."""
        i = self.shown + step
        return self.channels[i] if 0 <= i < len(self.channels) else None

    def neighbours(self) -> list[Channel]:
        """The channels next to the shown one (the previous, then the next; fewer at an
        end)."""
        return [c for c in (self.stepped(-1), self.stepped(1)) if c is not None]

    def showing(self, dataset_id: str) -> "ChannelGroup":
        """The group with ``dataset_id`` shown (unchanged when it is not one of its
        channels)."""
        i = self.index_of(dataset_id)
        return self if i is None else replace(self, shown=i)


#: a channel named alone, as its row in the Layers list names it
CHANNEL_NAME = "Channel {number}"


def channel_name(group: ChannelGroup, dataset_id: str) -> str:
    """"Channel 4": the channel ``dataset_id`` of ``group`` as its row names it, by the
    number its file states, else by its place from the left of the line; a channel whose
    number is not known among numbered ones by its dataset's name (no number is made up).
    "" when it is none of the group's channels."""
    i = group.index_of(dataset_id)
    if i is None:
        return ""
    channel = group.channels[i]
    if not group.by_number:
        return CHANNEL_NAME.format(number=i + 1)
    return CHANNEL_NAME.format(number=channel.number) if channel.number >= 1 else channel.name


def channel_label(group: ChannelGroup, dataset_id: str) -> str:
    """"Channel 4, LA040034": a channel as its row names it and its dataset's name, for
    tables and attribute columns; "" when it is none of the group's channels."""
    i = group.index_of(dataset_id)
    if i is None:
        return ""
    name, dataset = channel_name(group, dataset_id), group.channels[i].name
    return name if name == dataset else f"{name}, {dataset}"


def _natural(text: str) -> list:
    """A sort key that counts the numbers in ``text`` as numbers ("Ch 2" before "Ch 10")."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t.lower())
            for t in re.split(r"(\d+)", text) if t]


def lateral_offset(reader_options) -> float:
    """How far a dataset ran beside its profile's line (m, positive to the left), from its
    reader options; 0 when they do not say or what they say is no number."""
    try:
        value = float((reader_options or {}).get("lateral_offset") or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return value + 0.0 if math.isfinite(value) else 0.0


def numbered(channels) -> bool:
    """Whether every one of ``channels`` has a channel number of its own (1 or above, no two
    the same): only then do the numbers give the order."""
    numbers = [c.number for c in channels]
    return bool(numbers) and min(numbers) >= 1 and len(set(numbers)) == len(numbers)


def _number_order(channels) -> tuple | None:
    """``channels`` in the order of their files' channel numbers, those without a number
    slotted in among the numbered ones by their distance beside the line; None when the
    numbers give no order: fewer than two channels are numbered, two have the same number,
    or (with a channel to slot in) the numbered ones do not run across the swath in one
    direction."""
    known = sorted((c for c in channels if c.number >= 1), key=lambda c: c.number)
    if len(known) < 2 or len({c.number for c in known}) != len(known):
        return None
    others = [c for c in channels if c.number < 1]
    if not others:
        return tuple(known)
    steps = [b.offset - a.offset for a, b in zip(known, known[1:])]
    if all(s > 0 for s in steps):
        side = 1.0                              # channel 1 ran on the right
    elif all(s < 0 for s in steps):
        side = -1.0
    else:
        return None
    out = list(known)
    for c in sorted(others, key=lambda c: (side * c.offset, _natural(c.name), c.dataset_id)):
        at = next((i for i, k in enumerate(out) if side * k.offset > side * c.offset), len(out))
        out.insert(at, c)
    return tuple(out)


def _same_recording(a, b) -> bool:
    """Whether the radargrams ``a`` and ``b`` were read by the same reader and, as far as
    both say, have the same number of samples and the same time window (what the channels of
    one array share)."""
    if getattr(a, "reader", None) != getattr(b, "reader", None):
        return False
    mine, theirs = getattr(a, "provenance", None) or {}, getattr(b, "provenance", None) or {}
    for key in ("n_samples", "window"):
        if mine.get(key) is not None and theirs.get(key) is not None \
                and mine[key] != theirs[key]:
            return False
    return True


def _of_array(d, beside, swaths) -> bool:
    """Whether ``d``, a radargram on the line, is a channel of the array whose channels
    ``beside`` run beside the line. ``swaths``: dataset id -> the swath its file says it is a
    channel of ("": the file says it is no channel of an array; missing or None: not known).

    It is one when its file names the same swath as one of them. It is none when its file
    says otherwise (no array channel, or another swath) while theirs name a swath. Where the
    files say nothing to go by (a format without such a statement, as when the distances were
    typed in, or a file that cannot be read and nothing was kept): when it was recorded like
    one of them (``_same_recording``)."""
    mine = swaths.get(d.id)
    theirs = [swaths.get(b.id) for b in beside]
    if mine and mine in theirs:
        return True
    if mine is not None and any(theirs):
        return False
    return any(_same_recording(d, b) for b in beside)


def channels_of(datasets, numbers=None, swaths=None) -> tuple:
    """The channels among a profile's ``datasets`` (objects with ``id``, ``name``, ``kind``
    and ``reader_options``; ``reader`` and ``provenance`` are looked at when they have
    them); empty when the profile's radargrams form no group (fewer than two, or none beside
    the line). Every radargram beside the line is a channel; one on the line only when it
    belongs to their array (``_of_array``, with ``swaths``).

    ``numbers`` gives the channel number each dataset's file states, by dataset id (missing
    or 0: none is known). They stand in the order of those numbers, a channel without one
    slotted in by its distance beside the line (``_number_order``). Where the numbers give no
    order (a format without channel numbers, combinations of one array at the same place)
    they stand from the left of the line to the right (the offset falling), those at the same
    offset by name in natural order: no number is made up from a name."""
    numbers, swaths = numbers or {}, swaths or {}
    radar = [d for d in datasets if is_radar_kind(d.kind)]
    offsets = {d.id: lateral_offset(d.reader_options) for d in radar}
    beside = [d for d in radar if offsets[d.id] != 0.0]
    if not beside or len(radar) < 2:
        return ()
    members = [d for d in radar if offsets[d.id] != 0.0 or _of_array(d, beside, swaths)]
    channels = [Channel(d.id, d.name or d.id, offsets[d.id],
                        max(int(numbers.get(d.id) or 0), 0)) for d in members]
    if len(channels) < 2:
        return ()
    ordered = _number_order(channels)
    if ordered is not None:
        return ordered
    return tuple(sorted(channels, key=lambda c: (-c.offset, _natural(c.name), c.dataset_id)))


def default_index(channels) -> int:
    """The channel a group shows first: the one closest to the line (the earlier in the
    group's order of two as close)."""
    return min(range(len(channels)), key=lambda i: (abs(channels[i].offset), i))


def group_of(datasets, shown_id: str | None = None, numbers=None,
             swaths=None) -> ChannelGroup | None:
    """The channel group of a profile's ``datasets`` with ``shown_id`` shown (not one of its
    channels, or None: ``default_index``), ordered as ``channels_of`` says (``numbers``: the
    files' channel numbers by dataset id; ``swaths``: the swath each file names); None when
    they form no group."""
    channels = channels_of(datasets, numbers, swaths)
    if not channels:
        return None
    group = ChannelGroup(channels, default_index(channels))
    return group if shown_id is None else group.showing(shown_id)
