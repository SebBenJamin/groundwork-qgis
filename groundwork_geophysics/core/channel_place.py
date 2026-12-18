"""Where a channel of an array radar ran on the map (pure Python).

An interpretation piece drawn on a channel lies beside its profile's line, where that channel
ran: at the positions its traces were recorded at when the radargram brings coordinates
(``ChannelTrack``), else beside the line by the channel's sideways distance (``ChannelLine``).
Both answer ``to_xy(s)`` for distances along the profile as a ``Chainage`` does, so a piece's
map and 3D shape is made from them in the same way (``core.interpretation.to_3d``). Positions
come out to the centimetre, never finer."""
from __future__ import annotations

import numpy as np

from .time_slice import offset_xy

#: map positions are given to this many decimals (1 cm)
DECIMALS = 2
#: a track is kept as few points: none of the recorded positions lies farther than this (m)
#: from the kept line
TOLERANCE = 0.01
#: beyond a track's ends a piece goes on in the direction of its last stretch of this length (m)
END_STRETCH = 1.0


def _distance(path: np.ndarray, xy) -> float:
    """How far the map position ``xy`` lies from the line through the points ``path``."""
    p = np.asarray(xy, dtype=np.float64).reshape(2)
    a, d = path[:-1], np.diff(path, axis=0)
    length = np.einsum("kc,kc->k", d, d)
    with np.errstate(invalid="ignore", divide="ignore"):
        t = np.where(length > 0, np.einsum("kc,kc->k", p - a, d) / length, 0.0)
    away = p - (a + np.clip(t, 0.0, 1.0)[:, None] * d)
    return float(np.hypot(away[:, 0], away[:, 1]).min())


class ChannelLine:
    """A channel that ran ``offset`` metres beside the profile's line (``chainage``; positive
    to the left of its direction): the same place the time slices put its traces at."""

    #: the channel as tables and attribute columns name it ("Channel 4, LA040034"); set by
    #: who knows the channel (``SectionDataProvider.channel_places``)
    label = ""

    def __init__(self, chainage, offset: float):
        self._chainage, self._offset = chainage, float(offset)

    @property
    def xy(self) -> np.ndarray:
        """The line's own vertices: the channel bends where the line bends."""
        return self._chainage.xy

    def to_xy(self, s) -> np.ndarray:
        return np.round(offset_xy(self._chainage, s, self._offset), DECIMALS)

    def path(self) -> np.ndarray:
        """The channel's way on the map, (n, 2): the line's vertices moved sideways."""
        xy = self._chainage.xy
        s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
        return self.to_xy(s)

    def distance(self, xy) -> float:
        """How far the map position ``xy`` lies from the channel's way."""
        return _distance(self.path(), xy)


def _kept(s: np.ndarray, xy: np.ndarray, tolerance: float) -> np.ndarray:
    """Which of the points (in the order of ``s``) describe the track to within
    ``tolerance``: the ends, and between two kept points the one farthest from the straight
    stretch between them, as long as one is farther than the tolerance."""
    keep = np.zeros(len(s), dtype=bool)
    keep[[0, -1]] = True
    todo = [(0, len(s) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        t = (s[a + 1:b] - s[a]) / (s[b] - s[a])
        straight = xy[a] + t[:, None] * (xy[b] - xy[a])
        away = np.hypot(*(xy[a + 1:b] - straight).T)
        i = int(np.argmax(away))
        if away[i] > tolerance:
            keep[a + 1 + i] = True
            todo += [(a, a + 1 + i), (a + 1 + i, b)]
    return keep


class ChannelTrack:
    """A channel whose traces bring their own positions: ``xy`` (n, 2) in the map's CRS at
    the distances ``s`` along the profile (as the section places the traces). Positions that
    are no numbers are left out, and of several at one distance the first counts. Raises
    ValueError when fewer than two places are left."""

    #: as ``ChannelLine.label``
    label = ""

    def __init__(self, s, xy, tolerance: float = TOLERANCE):
        s = np.asarray(s, dtype=np.float64).ravel()
        xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
        if len(s) != len(xy):
            raise ValueError("a track needs one position per distance")
        ok = np.isfinite(s) & np.isfinite(xy).all(axis=1)
        s, xy = s[ok], xy[ok]
        order = np.argsort(s, kind="stable")
        s, xy = s[order], xy[order]
        if len(s):
            first = np.r_[True, np.diff(s) > 0]
            s, xy = s[first], xy[first]
        if len(s) < 2:
            raise ValueError("a track needs at least two places")
        keep = _kept(s, xy, float(tolerance))
        self._s, self._xy = s[keep], xy[keep]

    @classmethod
    def of_kept(cls, knots, xy) -> "ChannelTrack":
        """The track another one kept (its ``knots`` and ``xy``), with these places as they
        are: none is left out again. Raises ValueError when there are fewer than two."""
        track = cls.__new__(cls)
        track._s = np.array(knots, dtype=np.float64).ravel()
        track._xy = np.array(xy, dtype=np.float64).reshape(-1, 2)
        if len(track._s) != len(track._xy) or len(track._s) < 2:
            raise ValueError("a track needs at least two places")
        return track

    @property
    def knots(self) -> np.ndarray:
        """The distances along the profile at which the track bends."""
        return self._s.copy()

    @property
    def xy(self) -> np.ndarray:
        return self._xy.copy()

    def path(self) -> np.ndarray:
        """The channel's way on the map, (n, 2): the places where the track bends."""
        return np.round(self._xy, DECIMALS)

    def distance(self, xy) -> float:
        """How far the map position ``xy`` lies from the channel's way."""
        return _distance(self._xy, xy)

    def _direction(self, end: int) -> np.ndarray:
        """Map metres per metre along the profile at the track's first (0) or last (-1)
        place, over its last ``END_STRETCH``."""
        s, xy = self._s, self._xy
        if end == 0:
            j = min(int(np.searchsorted(s, s[0] + END_STRETCH)), len(s) - 1) or 1
            return (xy[j] - xy[0]) / (s[j] - s[0])
        j = max(int(np.searchsorted(s, s[-1] - END_STRETCH, side="right")) - 1, 0)
        j = min(j, len(s) - 2)
        return (xy[-1] - xy[j]) / (s[-1] - s[j])

    def to_xy(self, s) -> np.ndarray:
        """The map position at each distance ``s`` along the profile; beyond the track's
        ends straight on."""
        s = np.asarray(s, dtype=np.float64)
        out = np.stack([np.interp(s, self._s, self._xy[:, k]) for k in (0, 1)], axis=-1)
        before, after = s < self._s[0], s > self._s[-1]
        if np.any(before):
            out[before] = self._xy[0] + (s[before] - self._s[0])[..., None] * self._direction(0)
        if np.any(after):
            out[after] = self._xy[-1] + (s[after] - self._s[-1])[..., None] * self._direction(-1)
        return np.round(out, DECIMALS)
