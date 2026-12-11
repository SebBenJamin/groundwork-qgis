"""Where a channel of an array radar ran on the map, and the map shape of a piece drawn on
it."""
import numpy as np
import pytest

from groundwork_geophysics.core.chainage import Chainage
from groundwork_geophysics.core.channel_place import ChannelLine, ChannelTrack
from groundwork_geophysics.core.interpretation import InterpPiece, footprint, place_of, to_3d

LINE = Chainage(np.array([[100.0, 200.0], [110.0, 200.0]]))        # runs east


def _piece(kind, vertices, channel=""):
    return InterpPiece("p", "v", "f", "P1", kind, vertices, channel_dataset=channel)


def test_a_channel_beside_the_line_lies_left_for_a_positive_distance():
    left, right = ChannelLine(LINE, 0.36), ChannelLine(LINE, -0.12)
    assert np.allclose(left.to_xy(np.array([0.0, 4.0])), [[100, 200.36], [104, 200.36]])
    assert np.allclose(right.to_xy(np.array([4.0])), [[104, 199.88]])
    assert np.allclose(left.xy, LINE.xy)                # it bends where the line bends


def test_positions_come_out_to_the_centimetre():
    xy = ChannelLine(LINE, 0.123456).to_xy(np.array([1.23456789]))
    assert np.array_equal(xy, np.round(xy, 2)) and np.allclose(xy, [[101.23, 200.12]])
    track = ChannelTrack([0.0, 10.0], [[100.0, 200.0], [110.0, 203.3333333]])
    xy = track.to_xy(np.array([1.0, 2.5]))
    assert np.array_equal(xy, np.round(xy, 2))


def test_a_track_keeps_only_the_places_where_it_bends():
    s = np.linspace(0.0, 10.0, 201)
    xy = np.column_stack([100.0 + s, np.where(s < 5.0, 200.3, 200.3 + 0.2 * (s - 5.0))])
    track = ChannelTrack(s, xy)
    assert np.allclose(track.knots, [0.0, 5.0, 10.0])
    assert np.allclose(track.to_xy(np.array([2.0, 5.0, 7.5])),
                       [[102, 200.3], [105, 200.3], [107.5, 200.8]])
    # a wobble below a centimetre is no bend, one above it is
    wobble = xy + np.column_stack([np.zeros(201), 0.004 * np.sin(s * 7.0)])
    assert len(ChannelTrack(s, wobble).knots) == 3
    assert len(ChannelTrack(s, xy + np.column_stack([np.zeros(201),
                                                    0.05 * np.sin(s)])).knots) > 3


def test_a_track_goes_straight_on_beyond_its_ends():
    track = ChannelTrack([2.0, 4.0, 8.0], [[102.0, 200.5], [104.0, 200.5], [108.0, 200.5]])
    assert np.allclose(track.to_xy(np.array([0.0, 10.0])), [[100, 200.5], [110, 200.5]])


def test_a_track_takes_its_places_in_the_order_of_the_distances():
    track = ChannelTrack([4.0, 0.0, 4.0, np.nan, 8.0],
                         [[104.0, 201.0], [100.0, 200.0], [999.0, 999.0], [1.0, 1.0],
                          [108.0, 200.0]])
    assert np.allclose(track.knots, [0.0, 4.0, 8.0])    # of two at one distance the first
    assert np.allclose(track.to_xy(np.array([4.0])), [[104, 201]])
    with pytest.raises(ValueError):
        ChannelTrack([1.0, 1.0], [[0.0, 0.0], [1.0, 1.0]])
    with pytest.raises(ValueError):
        ChannelTrack([1.0, 2.0], [[0.0, 0.0]])


def test_a_piece_follows_the_bends_of_its_channels_track():
    track = ChannelTrack([0.0, 5.0, 10.0], [[100.0, 200.3], [105.0, 200.3], [110.0, 201.3]])
    line = _piece("line", [(2.0, 50.0), (8.0, 44.0)], "c4")
    xyz = to_3d(line, track)
    assert np.allclose(xyz, [(102, 200.3, 50), (105, 200.3, 47), (108, 200.9, 44)])
    assert np.allclose(footprint(line, track), [(102, 200.3), (105, 200.3), (108, 200.9)])
    point = _piece("point", [(5.0, 49.0)], "c4")
    assert np.allclose(to_3d(point, track), [(105, 200.3, 49)])
    assert np.allclose(footprint(point, track), [(105, 200.3)])


def test_the_place_of_a_piece_is_its_channels_or_its_profiles_line():
    place = ChannelLine(LINE, 0.24)
    chainages = {"P1": LINE}
    assert place_of(_piece("point", [(1.0, 1.0)], "c4"), chainages, {"c4": place}) is place
    assert place_of(_piece("point", [(1.0, 1.0)]), chainages, {"c4": place}) is LINE
    # a channel nobody knows (its radargram was removed): on the line, as without
    assert place_of(_piece("point", [(1.0, 1.0)], "gone"), chainages, {"c4": place}) is LINE
    assert place_of(_piece("point", [(1.0, 1.0)], "c4"), chainages) is LINE
    assert place_of(_piece("point", [(1.0, 1.0)], "c4"), {}, {}) is None


def test_a_channel_says_how_far_a_map_position_lies_from_its_way():
    left = ChannelLine(LINE, 0.36)
    assert np.allclose(left.path(), [[100, 200.36], [110, 200.36]])
    assert left.distance([104.0, 200.30]) == pytest.approx(0.06)
    assert left.distance([104.0, 199.90]) == pytest.approx(0.46)
    assert left.distance([97.0, 200.36]) == pytest.approx(3.0)      # before its start
    track = ChannelTrack([0.0, 5.0, 10.0], [[100.0, 200.3], [105.0, 200.3], [110.0, 201.3]])
    assert np.allclose(track.path(), [[100, 200.3], [105, 200.3], [110, 201.3]])
    assert track.distance([102.0, 200.5]) == pytest.approx(0.2)
    assert track.distance([110.0, 201.3]) == pytest.approx(0.0)
    assert track.distance([113.0, 205.3]) == pytest.approx(5.0)     # beyond its end
    path = ChannelLine(LINE, 0.123456).path()
    assert np.array_equal(path, np.round(path, 2))                  # to the centimetre
