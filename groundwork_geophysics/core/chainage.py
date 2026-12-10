"""Chainage (distance along a polyline) for crooked profile lines. Pure NumPy."""
from __future__ import annotations

import numpy as np

#: (points x segments) projected at once: bounds the memory of ``Chainage.project``
_PROJECT_CHUNK = 2_000_000
#: places on the line kept as candidates for each point of a path followed in order
_CANDIDATES = 8
#: 1/m²: how much a jump along the line that the path did not make costs against a point's
#: squared distance from the line (a jump of 1 m costs as much as 100 m² of distance)
_JUMP_WEIGHT = 100.0
#: m: the places kept for a point lie at least this far apart along the line
_APART = 1.0
#: m: how far back along the line successive points of a path may go for nothing (the noise of
#: positions); further back costs ``_BACK_WEIGHT`` per m
_BACK = 0.02
_BACK_WEIGHT = 100.0
#: m: how much further on than the points are apart successive points may go along the line
_SLACK = 0.5


class Chainage:
    """A polyline with a distance-along-line coordinate ``s``."""

    def __init__(self, xy: np.ndarray):
        pts = np.asarray(xy, dtype=float)
        if pts.ndim != 2 or pts.shape[1] != 2:
            raise ValueError("xy must have shape (n, 2)")
        if len(pts) > 1:
            keep = np.r_[True, np.any(np.diff(pts, axis=0) != 0, axis=1)]
            pts = pts[keep]
        if len(pts) < 2:
            raise ValueError("a line needs at least two distinct points")
        self._xy = pts
        seg = np.diff(pts, axis=0)
        self._seg_len = np.hypot(seg[:, 0], seg[:, 1])
        self._cum = np.r_[0.0, np.cumsum(self._seg_len)]
        if self._cum[-1] <= 0:
            raise ValueError("line has zero length")

    @property
    def xy(self) -> np.ndarray:
        return self._xy.copy()

    @property
    def length(self) -> float:
        return float(self._cum[-1])

    def to_xy(self, s) -> np.ndarray:
        """Coordinates at chainage ``s``; beyond the ends it extrapolates
        along the first/last segment."""
        s = np.asarray(s, dtype=float)
        i = np.clip(np.searchsorted(self._cum, s, side="right") - 1, 0, len(self._seg_len) - 1)
        a = self._xy[i]
        d = (self._xy[i + 1] - a) / self._seg_len[i][..., None]
        return a + d * (s - self._cum[i])[..., None]

    def project(self, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Project points onto the line, returning ``(s, offset)``.

        ``s`` is the chainage of the nearest point ON the polyline (clamped to
        ``[0, length]``, no extrapolation); ``offset`` is the signed distance
        to it, positive to the left of the line direction.
        """
        p = np.atleast_2d(np.asarray(xy, dtype=float))
        rows = max(1, _PROJECT_CHUNK // len(self._seg_len))   # bounded (points x segments)
        if len(p) <= rows:
            return self._project(p)
        parts = [self._project(p[i:i + rows]) for i in range(0, len(p), rows)]
        return (np.concatenate([s for s, _o in parts]),
                np.concatenate([o for _s, o in parts]))

    def _project(self, p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        a = self._xy[:-1]
        d = np.diff(self._xy, axis=0)
        rel = p[:, None, :] - a[None, :, :]                      # (m, k, 2)
        t = np.clip(np.einsum("mkc,kc->mk", rel, d) / self._seg_len**2, 0.0, 1.0)
        diff = rel - t[..., None] * d[None, :, :]
        dist = np.hypot(diff[..., 0], diff[..., 1])
        best = np.argmin(dist, axis=1)
        rows = np.arange(len(p))
        cross = d[best, 0] * rel[rows, best, 1] - d[best, 1] * rel[rows, best, 0]
        s = self._cum[best] + t[rows, best] * self._seg_len[best]
        offset = np.where(cross >= 0, 1.0, -1.0) * dist[rows, best]
        return s, offset

    def project_in_order(self, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Project the points of a path, taken in the order they were recorded, onto the line,
        returning ``(s, offset)`` as ``project`` does.

        Where the line comes back near itself (a return strand beside the outward one, a loop,
        a turn on the spot) the nearest point of the line can be on the wrong stretch. Each
        point therefore keeps its nearest place on every stretch of the line (up to a few) and
        the places are chosen for the whole path at once: a point's own distance from the line
        counts, and so does a jump along the line that the path did not make between two
        points (the distance along the line between two successive points should be about the
        distance between the points themselves, the path running along the line or against
        it throughout). For a path
        that follows a line without ambiguity this gives what ``project`` gives."""
        p = np.atleast_2d(np.asarray(xy, dtype=float))
        if len(p) < 2:
            return self.project(p)
        rows = max(1, _PROJECT_CHUNK // len(self._seg_len))
        parts = [self._candidates(p[i:i + rows]) for i in range(0, len(p), rows)]
        s, off, dist = (np.concatenate([part[k] for part in parts]) for k in range(3))
        cost = np.where(np.isfinite(dist), dist ** 2, np.inf)
        step = np.r_[0.0, np.hypot(*np.diff(p, axis=0).T)]
        pick, _total = _best_places(s, cost, step, self._directions(s, dist, step)[0])
        at = np.arange(len(p))
        return s[at, pick], off[at, pick]

    @staticmethod
    def _directions(s: np.ndarray, dist: np.ndarray, step: np.ndarray) -> tuple:
        """The direction to follow a path whose candidate places on the line are ``s`` (with
        their ``dist`` from the points): against the line (-1) when nearly all the small moves
        along the line between successive points that are clearly nearest to one place (no other
        place within three times the distance) run back, else along it (1), the direction a
        line made from the path itself has. (Where a line comes back beside itself and the
        path lies nearer to the other stretch, the nearest places say nothing about the
        direction: the path is then taken to run along the line. At least three in ten of
        the moves must be of the clear kind.)"""
        clear = dist[:, 1] > 3 * dist[:, 0]
        move = np.diff(s[:, 0])
        small = clear[1:] & clear[:-1] & (np.abs(move) < 1.0) & (step[1:] > 0)
        if small.sum() >= max(20, 0.3 * len(step)) and float(np.mean(move[small] > 0)) < 0.05:
            return (-1.0,)
        return (1.0,)

    def _candidates(self, p: np.ndarray):
        """For each point the places on the line that are nearest on their stretch (the local
        minima of the distance along the segments), the nearest first and each further one at
        least ``_APART`` m along the line from those before it, up to ``_CANDIDATES``:
        ``(s, offset, distance)`` each (points, ``_CANDIDATES``), distance infinite where a
        point has fewer places."""
        a = self._xy[:-1]
        d = np.diff(self._xy, axis=0)
        rel = p[:, None, :] - a[None, :, :]
        t = np.clip(np.einsum("mkc,kc->mk", rel, d) / self._seg_len ** 2, 0.0, 1.0)
        diff = rel - t[..., None] * d[None, :, :]
        dist = np.hypot(diff[..., 0], diff[..., 1])
        along = self._cum[:-1][None, :] + t * self._seg_len[None, :]
        low = np.ones(dist.shape, dtype=bool)
        low[:, 1:] &= dist[:, 1:] < dist[:, :-1]
        low[:, :-1] &= dist[:, :-1] <= dist[:, 1:]
        masked = np.where(low, dist, np.inf)
        at = np.arange(len(p))
        s = np.zeros((len(p), _CANDIDATES))
        offset = np.zeros((len(p), _CANDIDATES))
        found = np.full((len(p), _CANDIDATES), np.inf)
        for c in range(_CANDIDATES):
            j = np.argmin(masked, axis=1)
            best = masked[at, j]
            found[:, c] = best
            cross = d[j, 0] * rel[at, j, 1] - d[j, 1] * rel[at, j, 0]
            s[:, c] = along[at, j]
            offset[:, c] = np.where(cross >= 0, 1.0, -1.0) * dist[at, j]
            masked[np.abs(along - s[:, c][:, None]) < _APART] = np.inf
            if not np.isfinite(masked).any():
                break
        return s, offset, found

    def reversed(self) -> "Chainage":
        return Chainage(self._xy[::-1])


def _best_places(s: np.ndarray, cost: np.ndarray, step: np.ndarray, direction: float):
    """The candidate chosen for each point of a path (``Chainage.project_in_order``) and the
    cost of the whole choice, for a path that runs along the line (``direction`` 1) or against
    it (-1). Between two successive points the place on the line may not go back (more than
    ``_BACK`` m, each metre further costs ``_BACK_WEIGHT``) nor on further than the points are
    apart plus ``_SLACK`` m (a jump onto another stretch of the line costs what it exceeds by,
    squared): an antenna beside a bending line, or one that turns on the spot, still moves
    along it a little."""
    n = len(cost)
    back = np.zeros(cost.shape, dtype=np.intp)
    total = cost[0].copy()
    for i in range(1, n):
        move = direction * (s[i][:, None] - s[i - 1][None, :])
        ahead = np.maximum(move - step[i] - _SLACK, 0.0)
        trans = total[None, :] + _JUMP_WEIGHT * ahead ** 2 \
            + _BACK_WEIGHT * np.maximum(-move - _BACK, 0.0)
        back[i] = np.argmin(trans, axis=1)
        total = cost[i] + trans[np.arange(trans.shape[0]), back[i]]
    pick = np.empty(n, dtype=np.intp)
    pick[-1] = int(np.argmin(total))
    for i in range(n - 1, 0, -1):
        pick[i - 1] = back[i, pick[i]]
    return pick, float(total[pick[-1]])


def _direction(ch: Chainage, s: float) -> np.ndarray:
    """Unit direction of ``ch`` at chainage ``s`` (its first/last segment at the ends)."""
    i = int(np.clip(np.searchsorted(ch._cum, s, side="right") - 1, 0, len(ch._seg_len) - 1))
    return (ch._xy[i + 1] - ch._xy[i]) / ch._seg_len[i]


def remap(old: Chainage, new: Chainage, s) -> np.ndarray:
    """Chainages on ``old`` as chainages on ``new``: each position goes to its map point on
    the old line, then to the nearest point of the new line. The part beyond an end of the
    old line is carried over 1:1 from where that end lands, along the new line's direction
    there (backwards when the new line runs the other way), so nothing drawn past the ends
    is folded onto them."""
    s = np.asarray(s, dtype=float)
    flat = s.ravel()
    if not flat.size:
        return np.empty(s.shape)
    inside = np.clip(flat, 0.0, old.length)
    out = new.project(old.to_xy(inside))[0]
    for end, beyond in ((0.0, flat < 0.0), (old.length, flat > old.length)):
        if beyond.any():
            landed = float(new.project(old.to_xy(np.array([end])))[0][0])
            sign = 1.0 if _direction(old, end) @ _direction(new, landed) >= 0 else -1.0
            out[beyond] += sign * (flat[beyond] - inside[beyond])
    return out.reshape(s.shape)
