"""The ground line a profile's interpretation hangs on is stored to the centimetre and thinned
with a vertical tolerance; a change of more than 5 cm is a change (round 2, finding 5)."""
import json

import numpy as np
import pytest

from groundwork_geophysics.section.topography import (GROUND_CHANGE_M, INTERP_GROUND,
                                                      ground_record,
                                                      largest_change, remembered_ground)


def _slope(gradient, seed=1):
    s = np.arange(0.0, 3000.0 + 1e-9, 0.5)
    z = 100.0 + gradient * s + np.random.default_rng(seed).uniform(-0.002, 0.002, len(s))
    return s, z


@pytest.mark.parametrize("gradient", [0.4, 1.0, 2.0])
def test_a_steep_line_remembered_and_compared_with_itself_has_not_changed(gradient):
    line = _slope(gradient)
    stored = remembered_ground({INTERP_GROUND: ground_record(line)})
    assert largest_change(stored, line, 0.0, 3000.0) <= GROUND_CHANGE_M
    assert GROUND_CHANGE_M == 0.05
    assert len(json.dumps(ground_record(line))) < 20_000


@pytest.mark.parametrize("gradient", [0.4, 1.0, 2.0])
def test_six_centimetres_are_found_four_are_not(gradient):
    s, z = _slope(gradient)
    stored = remembered_ground({INTERP_GROUND: ground_record((s, z))})
    bump = np.where((s > 1000.0) & (s < 1010.0), 1.0, 0.0)
    assert largest_change(stored, (s, z + 0.06 * bump), 0.0, 3000.0) > GROUND_CHANGE_M
    assert largest_change(stored, (s, z + 0.04 * bump), 0.0, 3000.0) <= GROUND_CHANGE_M


def test_keep_clears_the_note_on_steep_ground(tmp_path, make_dock):
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    st = ProjectStore.create(tmp_path / "s.gpkg", "EPSG:25832")
    p = profile_from_polyline("Dam", "EPSG:25832", np.array([[0.0, 0.0], [3000.0, 0.0]]))
    st.save_profile(p)
    dock = make_dock(st)
    s, z = _slope(1.0)
    dem = {"z": z}
    dock.provider.context_source = lambda profile: ContextItems(dem=(s, dem["z"]))
    dock.open_profile(p.id)
    ctl = dock.interp
    ctl.form_factory = lambda f, sug, names: f
    ctl._finished("line", [(100.0, 150.0), (2900.0, 2950.0)])
    assert dock.provider.ground_change(p.id) is None      # no false alarm
    dem["z"] = z + 0.3                                    # a new elevation model
    dock.provider.notify_changed()
    dock._refresh_now()
    assert dock.provider.ground_change(p.id) == pytest.approx(0.3, abs=0.02)
    ctl.keep_elevations()
    assert dock.provider.ground_change(p.id) is None
