"""The channels of an array radar on one profile (pure Python).

An array records several antennas side by side in one pass; Groundwork keeps one radargram per
channel on the pass's profile, each with how far its antenna ran beside the line (the reader
option ``lateral_offset``, metres, positive to the left of the line's direction). The
radargrams of a profile form a channel group when there are two or more of them and at least
one runs beside the line; the section panel then shows one of them at a time and steps through
them in the order of the channel numbers their files state (1, 2, 3 …, whichever side of the
line channel 1 ran on). Where a file states no number, or two state the same, the order is from
the left of the line to the right. Radargrams that all lie on the line (two antennas on one
line) are no group, and datasets of other kinds never belong to one."""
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
        """Whether the channels stand in the order of their files' channel numbers."""
        return numbered(self.channels)

    @property
    def complete(self) -> bool:
        """Whether the files' channel numbers are 1, 2, 3 … without a gap, so that a channel's
        number is also its place in the group."""
        return self.numbered and [c.number for c in self.channels] == list(
            range(1, len(self.channels) + 1))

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


def channels_of(datasets, numbers=None) -> tuple:
    """The channels among a profile's ``datasets`` (objects with ``id``, ``name``, ``kind``
    and ``reader_options``); empty when the profile's radargrams form no group (fewer than
    two, or none beside the line).

    ``numbers`` gives the channel number each dataset's file states, by dataset id (missing
    or 0: it states none). When every channel has a number of its own they stand in that
    order. Otherwise (a format without channel numbers, combinations of one array at the same
    place, a file that cannot be read) they stand from the left of the line to the right (the
    offset falling), those at the same offset by name in natural order: no number is made up
    from a name."""
    numbers = numbers or {}
    radar = [d for d in datasets if is_radar_kind(d.kind)]
    channels = [Channel(d.id, d.name or d.id, lateral_offset(d.reader_options),
                        max(int(numbers.get(d.id) or 0), 0)) for d in radar]
    if len(channels) < 2 or not any(c.offset != 0.0 for c in channels):
        return ()
    if numbered(channels):
        return tuple(sorted(channels, key=lambda c: c.number))
    return tuple(sorted(channels, key=lambda c: (-c.offset, _natural(c.name), c.dataset_id)))


def default_index(channels) -> int:
    """The channel a group shows first: the one closest to the line (the earlier in the
    group's order of two as close)."""
    return min(range(len(channels)), key=lambda i: (abs(channels[i].offset), i))


def group_of(datasets, shown_id: str | None = None, numbers=None) -> ChannelGroup | None:
    """The channel group of a profile's ``datasets`` with ``shown_id`` shown (not one of its
    channels, or None: ``default_index``), ordered as ``channels_of`` says (``numbers``: the
    files' channel numbers by dataset id); None when they form no group."""
    channels = channels_of(datasets, numbers)
    if not channels:
        return None
    group = ChannelGroup(channels, default_index(channels))
    return group if shown_id is None else group.showing(shown_id)
