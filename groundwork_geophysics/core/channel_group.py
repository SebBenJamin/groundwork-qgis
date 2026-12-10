"""The channels of an array radar on one profile (pure Python).

An array records several antennas side by side in one pass; Groundwork keeps one radargram per
channel on the pass's profile, each with how far its antenna ran beside the line (the reader
option ``lateral_offset``, metres, positive to the left of the line's direction). The
radargrams of a profile form a channel group when there are two or more of them and at least
one runs beside the line; the section panel then shows one of them at a time and steps through
them from the left of the line to the right. Radargrams that all lie on the line (two antennas
on one line) are no group, and datasets of other kinds never belong to one."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace

from .dataset_types import is_radar_kind


@dataclass(frozen=True)
class Channel:
    """One channel of a group: its dataset, its name and how far it ran beside the line (m,
    positive to the left of the line's direction)."""
    dataset_id: str
    name: str
    offset: float


@dataclass(frozen=True)
class ChannelGroup:
    """A profile's channels from the left of the line to the right, and the one shown."""
    channels: tuple
    shown: int = 0

    @property
    def current(self) -> Channel:
        return self.channels[self.shown]

    @property
    def ids(self) -> list[str]:
        return [c.dataset_id for c in self.channels]

    def index_of(self, dataset_id: str) -> int | None:
        """Where ``dataset_id`` stands in the group (0 = the leftmost), or None."""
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


def channels_of(datasets) -> tuple:
    """The channels among a profile's ``datasets`` (objects with ``id``, ``name``, ``kind``
    and ``reader_options``), from the left of the line to the right (the offset falling),
    those at the same offset by name in natural order; empty when the profile's radargrams
    form no group (fewer than two, or none beside the line)."""
    radar = [d for d in datasets if is_radar_kind(d.kind)]
    channels = [Channel(d.id, d.name or d.id, lateral_offset(d.reader_options)) for d in radar]
    if len(channels) < 2 or not any(c.offset != 0.0 for c in channels):
        return ()
    return tuple(sorted(channels, key=lambda c: (-c.offset, _natural(c.name), c.dataset_id)))


def default_index(channels) -> int:
    """The channel a group shows first: the one closest to the line (the leftmost of two as
    close)."""
    return min(range(len(channels)), key=lambda i: (abs(channels[i].offset), i))


def group_of(datasets, shown_id: str | None = None) -> ChannelGroup | None:
    """The channel group of a profile's ``datasets`` with ``shown_id`` shown (not one of its
    channels, or None: ``default_index``); None when they form no group."""
    channels = channels_of(datasets)
    if not channels:
        return None
    group = ChannelGroup(channels, default_index(channels))
    return group if shown_id is None else group.showing(shown_id)
