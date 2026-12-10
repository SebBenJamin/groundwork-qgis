"""The channel files of an array radar, grouped into swaths (pure NumPy and stdlib).

An array records one swath per pass: several antennas side by side, each channel in a file of
its own. Groundwork keeps one profile per swath and one radargram per channel on it, each with
how far its antenna sits beside the profile's line. The line is the track of the swath's middle
channel; the other channels are placed on it by their own coordinates, and their offsets are the
median signed distance of those coordinates from the line (positive to the left of the line's
direction)."""
from __future__ import annotations

import re

import numpy as np

from .chainage import Chainage

#: cm: a channel's offset is never stated finer than this
OFFSET_DECIMALS = 2
#: m: the line along a channel's track keeps no position of the track further away than this
#: (the channels beside it are placed by their distance from the line, so it must follow the
#: track closely: 2 cm of the usual simplification cost 0.01 in correlation on real data)
TRACK_TOLERANCE = 0.005
#: m: a header's offset that differs from the measured one by more than this is said
OFFSET_DISAGREES = 0.05


def _natural(text: str) -> list:
    """A sort key that counts the numbers in ``text`` as numbers ("Line 2" before "Line 10")."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def arrange(places: dict) -> tuple[list[str], dict]:
    """``(paths in table order, the places that form a swath)`` for ``places`` (path -> an
    ``ArrayPlace`` or None, in the order the files were chosen).

    A swath is the set of files whose place names the same swath, when it holds two or more
    files with different channels. Swaths come first, by name and then by channel; every
    other file follows in the order it was chosen. Nothing is merged or left out."""
    by_swath: dict[str, list[str]] = {}
    for path, place in places.items():
        if place is not None:
            by_swath.setdefault(place.swath, []).append(path)
    grouped, order = {}, []
    for swath in sorted(by_swath, key=_natural):
        members = by_swath[swath]
        channels = [places[p].channel for p in members]
        if len(members) < 2 or len(set(channels)) != len(channels):
            continue
        members.sort(key=lambda p: places[p].channel)
        order += members
        grouped.update({p: places[p] for p in members})
    return order + [p for p in places if p not in grouped], grouped


def swath_members(grouped: dict, swath: str) -> list[str]:
    """The files of ``swath`` among the grouped ones, by channel."""
    return sorted((p for p, place in grouped.items() if place.swath == swath),
                  key=lambda p: grouped[p].channel)


def middle_channel(members: list[str], grouped: dict, usable=None) -> str | None:
    """The file of the channel in the middle of the swath: the one whose offset lies closest
    to the middle of the swath's offsets (the lower channel when two do), or, when an offset
    is not known, the middle one by channel number (the lower of two). ``usable``: a function
    of a path that says whether the file can be used (it has coordinates); the middle one
    among those. None when none can."""
    ok = [p for p in members if usable is None or usable(p)]
    if not ok:
        return None
    offsets = [grouped[p].offset for p in members]
    if all(o is not None for o in offsets):
        centre = (min(offsets) + max(offsets)) / 2
        return min(ok, key=lambda p: (abs(grouped[p].offset - centre), grouped[p].channel))
    ranked = sorted(members, key=lambda p: grouped[p].channel)
    centre = ranked[(len(ranked) - 1) // 2]
    return min(ok, key=lambda p: (abs(ranked.index(p) - ranked.index(centre)),
                                  grouped[p].channel))


def measured_offset(line_xy, xy) -> float:
    """How far positions ``xy`` lie beside the line ``line_xy`` (same CRS, metres): the
    median of their signed distances, positive to the left of the line's direction, to 1 cm."""
    _s, offset = Chainage(np.asarray(line_xy, float)).project(np.asarray(xy, float))
    return round(float(np.median(offset)), OFFSET_DECIMALS) + 0.0


def disagrees(stated: float | None, measured: float) -> bool:
    """Whether the offset a file states and the one measured differ by more than 5 cm (a
    stated side that is the other one differs by twice the offset)."""
    return stated is not None and abs(stated - measured) > OFFSET_DISAGREES
