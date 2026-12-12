"""The channel files of an array radar, grouped into swaths (pure NumPy and stdlib).

An array records one swath per pass: several antennas side by side, each channel in a file of
its own. Groundwork keeps one profile per swath and one radargram per channel on it, each with
how far its antenna sits beside the profile's line. The line is the track of the swath's middle
channel; the other channels are placed on it by their own coordinates, and their offsets are the
signed distance of those coordinates from the line (positive to the left of the line's
direction), measured with the traces in the order they were recorded."""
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


def _order_key(places: dict, path: str):
    """Where a file stands among the files of its swath: by channel, then by name (several
    files can be one channel or lie at one offset; the file name tells them apart)."""
    return (places[path].channel, _natural(str(path).replace("\\", "/").rsplit("/", 1)[-1]))


def arrange(places: dict) -> tuple[list[str], dict]:
    """``(paths in table order, the places that form a swath)`` for ``places`` (path -> an
    ``ArrayPlace`` or None, in the order the files were chosen).

    A swath is the set of files whose place names the same swath (``ArrayPlace.group``), when
    it holds two or more files. Within a swath no two files may be the same record: they
    differ in ``(channel, variant)`` (files of the same channel, with no ``variant`` to tell
    them apart, are not made a swath). A channel is not a unique number: files of one swath can
    share it or lie at the same offset, and each stays a record of its own. Swaths come first,
    by name and then by channel and file name; every other file follows in the order it was
    chosen. Nothing is merged or left out."""
    by_swath: dict[str, list[str]] = {}
    for path, place in places.items():
        if place is not None:
            by_swath.setdefault(place.group, []).append(path)
    grouped, order = {}, []
    for group in sorted(by_swath, key=lambda g: _natural(places[by_swath[g][0]].swath) + [g]):
        members = by_swath[group]
        records = [(places[p].channel, places[p].variant) for p in members]
        if len(members) < 2 or len(set(records)) != len(records):
            continue
        members.sort(key=lambda p: _order_key(places, p))
        order += members
        grouped.update({p: places[p] for p in members})
    return order + [p for p in places if p not in grouped], grouped


def swath_members(grouped: dict, group: str) -> list[str]:
    """The files of the swath ``group`` (``ArrayPlace.group``) among the grouped ones, by
    channel and file name."""
    return sorted((p for p, place in grouped.items() if place.group == group),
                  key=lambda p: _order_key(grouped, p))


def middle_channel(members: list[str], grouped: dict, usable=None) -> str | None:
    """The file of the channel in the middle of the swath: the one whose offset lies closest
    to the middle of the swath's offsets (the lower channel, then the name first in order,
    when two do), or, when an offset is not known, the middle one by channel number (the lower
    of two). ``usable``: a function
    of a path that says whether the file can be used (it has coordinates); the middle one
    among those. None when none can."""
    ok = [p for p in members if usable is None or usable(p)]
    if not ok:
        return None
    rank = {p: i for i, p in enumerate(sorted(members, key=lambda p: _order_key(grouped, p)))}
    offsets = [grouped[p].offset for p in members]
    if all(o is not None for o in offsets):
        centre = (min(offsets) + max(offsets)) / 2
        return min(ok, key=lambda p: (abs(grouped[p].offset - centre), rank[p]))
    centre = (len(members) - 1) // 2
    return min(ok, key=lambda p: (abs(rank[p] - centre), rank[p]))


#: m: the offsets of a channel's traces are taken to agree when they lie within this of each other
OFFSET_SPREAD = 0.10
#: the share of a channel's traces whose offsets must agree for their median to stand for it
OFFSET_AGREE = 0.8


def trace_offsets(line_xy, xy) -> np.ndarray:
    """The signed distance of each position of ``xy`` (a channel's traces in the order they
    were recorded, the line's CRS, metres) from the line ``line_xy``, positive to the left of
    the line's direction. The traces are placed on the line in order
    (``Chainage.project_in_order``), so a line that comes back beside itself does not take a
    trace for one of the other stretch."""
    return Chainage(np.asarray(line_xy, float)).project_in_order(np.asarray(xy, float))[1]


def central_offset(offsets) -> float:
    """The offset the traces of a channel share: their median when at least ``OFFSET_AGREE``
    of them lie within ``OFFSET_SPREAD`` of it; else (the antenna turned on the spot or ran
    round a loop for part of the pass, where its place beside the line is not its offset) the
    median of those within ``OFFSET_SPREAD`` of the most crowded place, as a bin of the offsets
    ``OFFSET_SPREAD`` wide finds it. To 1 cm."""
    o = np.asarray(offsets, float)
    o = o[np.isfinite(o)]
    if not o.size:
        raise ValueError("no trace has a position beside the line")
    centre = float(np.median(o))
    if np.mean(np.abs(o - centre) <= OFFSET_SPREAD) < OFFSET_AGREE:
        edges = np.arange(o.min() - OFFSET_SPREAD, o.max() + 2 * OFFSET_SPREAD, OFFSET_SPREAD / 2)
        counts, _ = np.histogram(o, edges)
        window = np.convolve(counts, np.ones(3), mode="same")      # a bin and its neighbours
        peak = float(edges[int(np.argmax(window))] + OFFSET_SPREAD / 2)
        near = o[np.abs(o - peak) <= OFFSET_SPREAD]
        centre = float(np.median(near)) if near.size else centre
    return round(centre, OFFSET_DECIMALS) + 0.0


def measured_offset(line_xy, xy) -> float:
    """How far positions ``xy`` (a channel's traces in recording order) lie beside the line
    ``line_xy`` (same CRS, metres): their signed distances from it (``trace_offsets``) as
    ``central_offset`` takes them, positive to the left of the line's direction, to 1 cm."""
    return central_offset(trace_offsets(line_xy, xy))


def disagrees(stated: float | None, measured: float) -> bool:
    """Whether the offset a file states and the one measured differ by more than 5 cm (a
    stated side that is the other one differs by twice the offset)."""
    return stated is not None and abs(stated - measured) > OFFSET_DISAGREES
