"""Chainage (distance along a polyline) for crooked profile lines. Pure NumPy."""
from __future__ import annotations

import hashlib
import math
import threading
from collections import OrderedDict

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
#: a path is looked at in runs of this many points, each against the segments near it only
#: (``Chainage._near_blocks``), on a line of at least ``_NEAR_SEGMENTS`` segments, unless
#: more than ``_NEAR_SHARE`` of them would be needed anyway
_NEAR_BLOCK = 256
_NEAR_SEGMENTS = 64
_NEAR_SHARE = 0.5
#: the places of the last this many paths followed in order (``project_in_order``), by line
#: and path: a radargram of 4,000 traces takes 64 kB
_KEPT_PLACES = 256
_KEPT_BYTES = 64 * 1024 * 1024                  # and no more than this together
_KEPT: OrderedDict = OrderedDict()
_KEPT_LOCK = threading.Lock()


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
        that follows a line without ambiguity this gives what ``project`` gives.

        The last few answers are kept (``_KEPT_PLACES``): the same path on the same line, as
        Add Data asks while listing a file and again while adding it, is placed once."""
        p = np.atleast_2d(np.asarray(xy, dtype=float))
        if len(p) < 2:
            return self.project(p)
        key = (p.shape, hashlib.sha1(self._xy.tobytes() + b"|" + p.tobytes(),
                                     usedforsecurity=False).digest())
        with _KEPT_LOCK:
            kept = _KEPT.get(key)
            if kept is not None:
                _KEPT.move_to_end(key)
        if kept is not None:
            return kept[0].copy(), kept[1].copy()
        s, off = self._in_order(p)
        with _KEPT_LOCK:
            _KEPT[key] = (s.copy(), off.copy())
            while len(_KEPT) > _KEPT_PLACES or (
                    len(_KEPT) > 1 and sum(a.nbytes + b.nbytes for a, b in _KEPT.values())
                    > _KEPT_BYTES):
                _KEPT.popitem(last=False)
        return s, off

    def _in_order(self, p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        step = np.r_[0.0, np.hypot(*np.diff(p, axis=0).T)]
        near = self._near_runs(p)
        if near is None:
            rows = max(1, _PROJECT_CHUNK // len(self._seg_len))
            parts = [self._candidates(p[i:i + rows]) for i in range(0, len(p), rows)]
            s, off, dist = (np.concatenate([part[k] for part in parts]) for k in range(3))
            direction = self._directions(s, dist, step)[0]
        else:
            s, off, dist, direction = self._near_candidates(p, step, *near)
        cost = np.where(np.isfinite(dist), dist ** 2, np.inf)
        pick, _total = _best_places(s, cost, step, direction)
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

    # -- the segments near a path ---------------------------------------------------------------
    # Looking at every segment of a long line for every point of a long path is most of the
    # work of ``project_in_order``. A place on the line far from a point can neither be chosen
    # for it nor change which places are: ``_near_candidates`` looks at the segments near each
    # run of points only, and the places chosen are the same, to the last bit.
    def _seg_boxes(self) -> np.ndarray:
        """(segments, 4) boxes (x min, y min, x max, y max) of the line's segments."""
        boxes = self.__dict__.get("_boxes")
        if boxes is None:
            a, b = self._xy[:-1], self._xy[1:]
            boxes = self._boxes = np.column_stack([np.minimum(a, b), np.maximum(a, b)])
        return boxes

    def _box_gaps(self, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
        """Per segment, how far its box lies from the box ``lo``..``hi`` of some points: no
        point of the box is nearer to the segment."""
        sb = self._seg_boxes()
        gx = np.maximum(np.maximum(sb[:, 0] - hi[0], lo[0] - sb[:, 2]), 0.0)
        gy = np.maximum(np.maximum(sb[:, 1] - hi[1], lo[1] - sb[:, 3]), 0.0)
        return np.hypot(gx, gy)

    def _segment_dist(self, p: np.ndarray, segs: np.ndarray) -> np.ndarray:
        """(points, len(segs)) distances of ``p`` from the segments ``segs``, as
        ``_candidates`` works them out."""
        a = self._xy[:-1][segs]
        d = np.diff(self._xy, axis=0)[segs]
        rel = p[:, None, :] - a[None, :, :]
        t = np.clip(np.einsum("mkc,kc->mk", rel, d) / self._seg_len[segs] ** 2, 0.0, 1.0)
        diff = rel - t[..., None] * d[None, :, :]
        return np.hypot(diff[..., 0], diff[..., 1])

    def _near_runs(self, p: np.ndarray, size: int = _NEAR_BLOCK):
        """``(runs, gaps, nearest)``: the path in runs of ``size`` points ((first, end)), per
        run how far each segment's box lies from the run's box, and each point's distance from
        the line; None where all segments are looked at as before (a short line, a path with
        a point that is not a number)."""
        k, n = len(self._seg_len), len(p)
        if k < _NEAR_SEGMENTS or not np.isfinite(p).all():
            return None
        runs = [(i, min(n, i + size)) for i in range(0, n, size)]
        gaps = [self._box_gaps(p[i:j].min(axis=0), p[i:j].max(axis=0)) for i, j in runs]
        nearest = np.empty(n)
        for (i, j), gap in zip(runs, gaps):
            # every point of the run is no farther than this from the line, so its nearest
            # segment is among those whose box is no farther away
            bound = float(self._segment_dist(p[i:j], np.array([int(np.argmin(gap))])).max())
            segs = np.flatnonzero(gap <= bound * (1 + 1e-9) + 1e-9)
            nearest[i:j] = self._segment_dist(p[i:j], segs).min(axis=1)
        return runs, gaps, nearest

    def _near_candidates(self, p, step, runs, gaps, nearest):
        """``(s, offset, distance, direction)`` as ``project_in_order`` takes them from
        ``_candidates`` over all segments and ``_directions``, from the segments near each run
        of points only. Each point looks at least as far as

        - three times its distance from the line: a place farther than that is "clearly not
          the nearest" for ``_directions`` whether it is looked at or not, so the direction is
          the same; and, the direction known,
        - the square root of its nearest place's cost plus the jumps (``_best_places``) of the
          choice that takes every point's nearest place: any choice through a place farther
          than that costs more than that choice (every other point costs at least its nearest
          place), so it is never the cheapest, nor the cheapest way to any place of the
          cheapest choice.

        A segment counts when its box lies within that reach of the run's box; its neighbours
        are looked at too, so that whether it is a local minimum is decided as over all."""
        k = len(self._seg_len)

        def parts(reach):
            out = []
            for (i, j), gap in zip(runs, gaps):
                inner = gap <= float(reach[i:j].max())
                keep = inner.copy()
                keep[1:] |= inner[:-1]
                keep[:-1] |= inner[1:]
                segs = np.flatnonzero(keep)
                out.append(self._candidates(p[i:j], None if len(segs) > _NEAR_SHARE * k
                                            else segs))
            return [np.concatenate([part[c] for part in out]) for c in range(3)]

        first = 3.0 * nearest * (1 + 1e-9) + 1e-9
        s, off, dist = parts(first)
        direction = self._directions(s, dist, step)[0]
        move = direction * np.diff(s[:, 0])
        ahead = np.maximum(move - step[1:] - _SLACK, 0.0)
        jumps = float(np.sum(_JUMP_WEIGHT * ahead ** 2
                             + _BACK_WEIGHT * np.maximum(-move - _BACK, 0.0)))
        own = float(np.sum(dist[:, 0] ** 2))
        if not (math.isfinite(jumps) and math.isfinite(own)):
            parts_all = [self._candidates(p[i:j]) for i, j in runs]
            s, off, dist = (np.concatenate([part[c] for part in parts_all]) for c in range(3))
            return s, off, dist, direction
        reach = np.sqrt(dist[:, 0] ** 2 + jumps + 1e-6 * (1.0 + own + jumps)) * (1 + 1e-9)
        reach = np.maximum(first, reach)
        if any(float(reach[i:j].max()) > float(first[i:j].max()) for i, j in runs):
            s, off, dist = parts(reach)
        return s, off, dist, direction

    def _candidates(self, p: np.ndarray, segs: np.ndarray | None = None):
        """For each point the places on the line that are nearest on their stretch (the local
        minima of the distance along the segments), the nearest first and each further one at
        least ``_APART`` m along the line from those before it, up to ``_CANDIDATES``:
        ``(s, offset, distance)`` each (points, ``_CANDIDATES``), distance infinite where a
        point has fewer places. ``segs``: only these segments are looked at (``_near_blocks``;
        one whose neighbour is left out may count as a local minimum, which only a place too
        far to be chosen can be)."""
        if segs is None:
            segs = np.arange(len(self._seg_len))
        a = self._xy[:-1][segs]
        d = np.diff(self._xy, axis=0)[segs]
        rel = p[:, None, :] - a[None, :, :]
        t = np.clip(np.einsum("mkc,kc->mk", rel, d) / self._seg_len[segs] ** 2, 0.0, 1.0)
        diff = rel - t[..., None] * d[None, :, :]
        dist = np.hypot(diff[..., 0], diff[..., 1])
        along = self._cum[:-1][segs][None, :] + t * self._seg_len[segs][None, :]
        low = np.ones(dist.shape, dtype=bool)
        joined = np.diff(segs) == 1                     # neighbours on the line
        low[:, 1:] &= (dist[:, 1:] < dist[:, :-1]) | ~joined
        low[:, :-1] &= (dist[:, :-1] <= dist[:, 1:]) | ~joined
        n = len(p)
        s = np.zeros((n, _CANDIDATES))
        offset = np.zeros((n, _CANDIDATES))
        found = np.full((n, _CANDIDATES), np.inf)
        # the places of each point in the order they are taken: nearest first, the first
        # segment among equally near ones (as an argmin over the segments takes them); a place
        # within ``_APART`` along the line of one taken before is passed over. Only the few
        # local minima of each point are looked at, not every segment again for each place.
        pi, sj = np.nonzero(low)
        dd, aa = dist[pi, sj], along[pi, sj]
        order = np.lexsort((sj, dd, pi))
        pi, sj, dd, aa = pi[order], sj[order], dd[order], aa[order]
        alive = np.ones(pi.size, dtype=bool)
        at = np.arange(n)
        for c in range(_CANDIDATES):
            live = np.flatnonzero(alive)
            first = live[np.r_[True, pi[live[1:]] != pi[live[:-1]]]] if live.size else live
            # a point with no place left gets the first segment's, found nowhere (infinite)
            j = np.zeros(n, dtype=np.intp)
            j[pi[first]] = sj[first]
            found[pi[first], c] = dd[first]
            cross = d[j, 0] * rel[at, j, 1] - d[j, 1] * rel[at, j, 0]
            s[:, c] = along[at, j]
            offset[:, c] = np.where(cross >= 0, 1.0, -1.0) * dist[at, j]
            with np.errstate(invalid="ignore"):
                alive &= ~(np.abs(aa - s[pi, c]) < _APART)
            if not np.isfinite(dd[alive]).any():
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
    along it a little.

    Candidates no point has (infinite cost throughout, at the end of the table) can never be
    chosen nor be the cheapest way to a place: they are left out of the work, and with a
    single candidate left each point takes it."""
    live = np.flatnonzero(np.isfinite(cost).any(axis=0))
    width = int(live[-1]) + 1 if live.size else cost.shape[1]
    if width < cost.shape[1]:
        s, cost = s[:, :width], cost[:, :width]
    if width == 1:
        return np.zeros(len(cost), dtype=np.intp), _single_total(s[:, 0], cost[:, 0], step,
                                                                  direction)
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


def _single_total(s, cost, step, direction: float) -> float:
    """``_best_places``' cost of the choice where each point has one candidate, worked out
    in the same order of operations (NaN passed on as ``np.maximum`` does)."""
    def over(x: float) -> float:
        return x if (x > 0.0 or x != x) else 0.0
    s, cost, step = s.tolist(), cost.tolist(), step.tolist()
    total = cost[0]
    for i in range(1, len(cost)):
        move = direction * (s[i] - s[i - 1])
        ahead = over(move - step[i] - _SLACK)
        total = cost[i] + (total + _JUMP_WEIGHT * ahead ** 2 + _BACK_WEIGHT * over(-move - _BACK))
    return float(total)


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
