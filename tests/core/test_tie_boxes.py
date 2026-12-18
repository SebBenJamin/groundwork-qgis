"""The bounding-box test before the exact tie test: it rules out only pairs that cannot tie,
so the ties found are those of trying every pair."""
import numpy as np
import pytest

from groundwork_geophysics.core.context import line_boxes, may_tie, tie_hits


def _lines(seed=3, n=60):
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        start = rng.uniform(0, 2000, 2)
        steps = rng.normal(0, 60, (int(rng.integers(1, 6)), 2))
        out.append(np.vstack([start, start + np.cumsum(steps, axis=0)]))
    # lines that just touch, meet end to end and pass within the near miss of each other
    out += [np.array([[0.0, -50.0], [100.0, -50.0]]), np.array([[100.0, -50.0], [200.0, -50.0]]),
            np.array([[0.0, -60.0], [100.0, -60.0]]), np.array([[110.0, -70.0], [110.0, -200.0]])]
    return out


@pytest.mark.parametrize("near_miss", [0.0, 10.0, 25.0])
def test_the_box_test_keeps_every_pair_that_ties(near_miss):
    lines = _lines()
    boxes = line_boxes(lines)
    tried = kept = 0
    for i, a in enumerate(lines):
        maybe = may_tie(boxes, boxes[i], near_miss)
        for j, b in enumerate(lines):
            if i == j:
                continue
            tried += 1
            hits = tie_hits(a, b, near_miss)
            if hits:
                assert maybe[j], (i, j)
            kept += bool(maybe[j])
    assert kept < tried                         # and it does rule pairs out


def test_a_box_without_a_finite_point_is_never_ruled_out():
    boxes = line_boxes([np.array([[np.nan, np.nan], [np.nan, np.nan]]),
                        np.array([[0.0, 0.0], [1.0, 1.0]])])
    assert np.isnan(boxes[0]).all()
    assert may_tie(boxes, boxes[1], 10.0).tolist() == [True, True]
    assert may_tie(boxes, boxes[0], 10.0).tolist() == [True, True]
    assert may_tie(boxes, boxes[1], float("nan")).tolist() == [True, True]


def test_build_ties_finds_what_every_pair_finds():
    from groundwork_geophysics.core.model import Profile
    from groundwork_geophysics.section.ties_data import build_ties
    profiles = [Profile(f"p{k}", f"P{k}", xy, "EPSG:25832", {}) for k, xy in enumerate(_lines())]
    for p in profiles:
        got = [(t.other_id, t.s, t.s_other, t.distance, t.stretch)
               for t in build_ties(p.id, profiles, 10.0, lambda _pid: [])]
        want = sorted(((o.id, h.s, h.s_other, h.distance, h.stretch)
                       for o in profiles if o.id != p.id
                       for h in tie_hits(p.xy, o.xy, 10.0)), key=lambda t: t[1])
        assert got == want


def test_line_boxes_are_each_lines_extent():
    lines = [np.array([[3.0, 4.0], [1.0, 7.0], [2.0, -1.0]]), np.zeros((0, 2)),
             np.array([[np.nan, 5.0], [2.0, 2.0], [4.0, 3.0]]), np.array([[1.0, 1.0]])]
    boxes = line_boxes(lines)
    assert boxes[0].tolist() == [1.0, -1.0, 3.0, 7.0]
    assert np.isnan(boxes[1]).all()
    assert boxes[2].tolist() == [2.0, 2.0, 4.0, 3.0]    # a point with a nan is not used
    assert boxes[3].tolist() == [1.0, 1.0, 1.0, 1.0]
