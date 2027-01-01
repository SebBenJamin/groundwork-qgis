import numpy as np, pytest
from groundwork_geophysics.core.chainage import Chainage

L = Chainage(np.array([[0, 0], [100, 0], [100, 50]], float))  # crooked, length 150

def test_length():
    assert L.length == pytest.approx(150)

def test_to_xy_on_second_segment():
    assert L.to_xy(120) == pytest.approx([100, 20])

def test_to_xy_extrapolates_beyond_ends():
    assert L.to_xy(-10) == pytest.approx([-10, 0])
    assert L.to_xy(160) == pytest.approx([100, 60])

def test_project_returns_chainage_and_signed_offset():
    s, off = L.project(np.array([[50, 5], [50, -5], [90, 30]], float))
    assert s == pytest.approx([50, 50, 130])
    assert off == pytest.approx([5, -5, 10])

def test_reversed_flips_chainage():
    r = L.reversed()
    assert r.to_xy(0) == pytest.approx([100, 50])
    assert r.project(np.array([[50, 0.0]]))[0] == pytest.approx([100])

def test_rejects_degenerate_lines():
    with pytest.raises(ValueError):
        Chainage(np.array([[1, 1], [1, 1]], float))

def test_remap_carries_a_position_across():
    from groundwork_geophysics.core.chainage import remap
    old = Chainage(np.array([[0, 0], [100, 0]], float))
    new = Chainage(np.array([[0, 2], [50, 2], [100, 6]], float))
    s = remap(old, new, [25.0, 500.0])
    assert s[0] == pytest.approx(25.0, abs=0.1)
    # beyond the old end: the overhang (400 m) goes on 1:1 past the new end
    assert s[1] == pytest.approx(remap(old, new, 100.0) + 400.0)


def test_remap_carries_the_part_beyond_the_ends_over():
    from groundwork_geophysics.core.chainage import remap
    old = Chainage(np.array([[0, 0], [100, 0]], float))
    moved = Chainage(np.array([[0, 1], [100, 1]], float))         # 1 m sideways
    s = [-20.0, -10.0, 50.0, 115.0, 120.0]
    assert remap(old, moved, s) == pytest.approx(s)
    back = Chainage(np.array([[100, 1], [0, 1]], float))         # and running the other way
    assert remap(old, back, s) == pytest.approx([120.0, 110.0, 50.0, -15.0, -20.0])


def test_projecting_many_points_works_in_chunks_with_the_same_result(monkeypatch):
    # 2 million points on a 25-segment line needed two arrays of 785 MB at once
    from groundwork_geophysics.core import chainage as ch
    line = Chainage(np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [20.0, 15.0]]))
    rng = np.random.default_rng(4)
    pts = rng.uniform(-5, 25, size=(500, 2))
    whole = line.project(pts)
    monkeypatch.setattr(ch, "_PROJECT_CHUNK", 7)
    parts = line.project(pts)
    np.testing.assert_array_equal(parts[0], whole[0])
    np.testing.assert_array_equal(parts[1], whole[1])


# --- a path followed in order -----------------------------------------------------------------

def _walk(points, left=0.0):
    """A path along ``points`` (a dense polyline) with its antenna ``left`` metres to the left of
    the direction of travel."""
    pts = np.asarray(points, float)
    head = np.gradient(pts, axis=0)
    head /= np.hypot(*head.T)[:, None]
    return pts + left * np.c_[-head[:, 1], head[:, 0]]


def _dense(corners, step=0.1):
    out = [np.asarray(corners[0], float)]
    for a, b in zip(corners[:-1], corners[1:]):
        a, b = np.asarray(a, float), np.asarray(b, float)
        k = max(1, int(np.ceil(np.hypot(*(b - a)) / step)))
        out += [a + (b - a) * (i / k) for i in range(1, k + 1)]
    return np.array(out)


def test_an_ordinary_path_is_placed_as_the_nearest_point_places_it():
    track = _dense([(0, 0), (30, 0), (50, 10), (70, 10)])
    line = Chainage(track[::10])
    for left in (0.0, 0.6, -1.2):
        xy = _walk(track, left)
        s, off = line.project(xy)
        s2, off2 = line.project_in_order(xy)
        assert np.allclose(s, s2, atol=1e-9) and np.allclose(off, off2, atol=1e-9)
    # recorded against the line's direction, with a stretch of standing still at the start
    xy = _walk(track, 0.6)[::-1]
    xy = np.vstack([np.repeat(xy[:1], 15, axis=0), xy])
    assert np.allclose(line.project(xy)[0], line.project_in_order(xy)[0], atol=1e-9)
    assert np.allclose(line.project(xy)[1], line.project_in_order(xy)[1], atol=1e-9)


def test_a_path_that_comes_back_beside_itself_keeps_to_its_own_stretch():
    # out along y=0 and back along y=3, the antenna 1.8 m to the left of the direction of travel:
    # on either stretch it lies nearer to the other one
    track = _dense([(0, 0), (40, 0), (40, 3), (0, 3)])
    line = Chainage(track[::10])
    xy = _walk(track, 1.8)
    s_true = np.r_[0.0, np.cumsum(np.hypot(*np.diff(track, axis=0).T))]
    s_near, off_near = line.project(xy)
    s, off = line.project_in_order(xy)
    assert np.abs(s_near - s_true).max() > 30                  # the nearest point jumps
    # (at the corner the antenna cuts the turn: there the place on the line differs a little)
    assert np.mean(np.abs(s - s_true) > 0.5) < 0.1 and np.abs(s - s_true).max() < 5.0
    assert np.median(off) == pytest.approx(1.8, abs=0.05)


def test_a_loop_and_a_turn_on_the_spot_do_not_send_the_path_to_another_stretch():
    angle = np.linspace(0, 2 * np.pi, 120)
    loop = np.c_[20 + 4 * np.sin(angle), 4 - 4 * np.cos(angle)]
    track = np.vstack([_dense([(0, 0), (20, 0)]), loop[1:], _dense([(20, 0), (40, 0)])[1:]])
    line = Chainage(track[::5])
    xy = _walk(track, 1.0)                                      # inside the loop
    s_true = np.r_[0.0, np.cumsum(np.hypot(*np.diff(track, axis=0).T))]
    s, off = line.project_in_order(xy)
    assert np.all(np.diff(s) > -0.25)                           # never far back
    assert np.abs(s - s_true).max() < 1.5
    assert abs(np.median(off) - 1.0) < 0.1


def _bending_line_and_track(k=800, m=2500, seed=3):
    rng = np.random.default_rng(seed)
    t = np.linspace(0.0, 1.0, k + 1)
    line = np.column_stack([t * 180.0, 4.0 * np.sin(t * 9.0)])
    s = np.sort(rng.uniform(0.0, 1.0, m))
    track = np.column_stack([s * 180.0, 4.0 * np.sin(s * 9.0) + 0.45])
    return line, track + rng.normal(0.0, 0.02, track.shape)


@pytest.mark.parametrize("back", [False, True])
def test_a_long_path_on_a_long_line_is_placed_as_against_every_segment(monkeypatch, back):
    """Only the segments near each run of points are looked at; the places are the same, to
    the last bit, as when every segment is (also for a line that comes back beside itself)."""
    import groundwork_geophysics.core.chainage as ch
    line, track = _bending_line_and_track()
    if back:                                            # out and back, 1.2 m apart
        line = np.vstack([line, line[::-1][1:] + [0.0, 1.2]])
    near = Chainage(line)
    assert near._near_runs(track) is not None           # the segments near the runs only
    ch._KEPT.clear()
    s1, o1 = near.project_in_order(track)
    monkeypatch.setattr(ch, "_NEAR_SEGMENTS", 10 ** 9)   # every segment, as before
    ch._KEPT.clear()
    s2, o2 = Chainage(line).project_in_order(track)
    assert s1.tobytes() == s2.tobytes() and o1.tobytes() == o2.tobytes()


def test_the_same_path_on_the_same_line_is_placed_once(monkeypatch):
    import groundwork_geophysics.core.chainage as ch
    line, track = _bending_line_and_track(k=100, m=300)
    ch._KEPT.clear()
    worked = []
    real = Chainage._in_order
    monkeypatch.setattr(Chainage, "_in_order", lambda self, p: worked.append(1) or real(self, p))
    a = Chainage(line).project_in_order(track)
    b = Chainage(line.copy()).project_in_order(track.copy())
    assert len(worked) == 1
    assert all(x.tobytes() == y.tobytes() for x, y in zip(a, b))
    b[0][:] = -1.0                                      # a caller's copy: not what is kept
    c = Chainage(line).project_in_order(track)
    assert c[0].tobytes() == a[0].tobytes()
    Chainage(line).project_in_order(track + 0.001)      # another path: placed again
    assert len(worked) == 2
