"""Time slices of a project's radargrams (``section.time_slices``): the traces of every
radargram on the chosen profiles, read as the section reads them, counted from their own time
zero and put where the profile's line and the radargram's sideways offset say; a radargram
that cannot be read is named and the rest is made."""
from dataclasses import replace

import numpy as np
import pytest

from groundwork_geophysics.section import time_slices as sl
from groundwork_geophysics.section.data import (HANG_KEYS, WORKBENCH_KEYS, SectionDataProvider,
                                                read_options)
from slice_store import NS, add_radargram, cell, make_store

PLAIN = sl.SliceOptions(cell=1.0, fill=0, dewow=False, background=False, level=False)
WINDOW = [(20 * NS, 30 * NS)]


@pytest.fixture
def world(tmp_path):
    store, a, b = make_store(tmp_path)
    return store, SectionDataProvider(store), a, b


def test_the_traces_lie_on_the_line_and_beside_it_with_their_strength(world):
    store, provider, a, b = world
    result = sl.time_slices(store, provider, [a.id, b.id], WINDOW, PLAIN)
    grid = result.grids[0]
    assert (result.used, result.left_out, result.cancelled) == (3, [], False)
    assert grid.cell == 1.0 and grid.values.dtype == np.float32
    assert grid.extent == (0.0, 0.0, 21.0, 10.0)
    for x in (0.5, 4.5, 9.5):
        assert cell(grid, x, 0.5) == 100.0              # a1 on the line
        assert cell(grid, x, 2.5) == 300.0              # a2 two metres to its left
        assert np.isnan(cell(grid, x, 1.5))             # nothing between them
    for y in (0.5, 5.5, 9.5):
        assert cell(grid, 20.5, y) == 50.0              # b1 runs north
    assert np.isnan(cell(grid, 10.5, 0.5))              # ten traces, a metre apart
    assert np.isfinite(grid.values).sum() == 30


def test_the_window_counts_from_each_radargrams_time_zero(world):
    store, provider, a, b = world
    # the strength lies 18 to 32 ns after the stored time zero of 10 ns
    late = sl.time_slices(store, provider, [a.id], [(40 * NS, 50 * NS)], PLAIN).grids[0]
    assert cell(late, 4.5, 0.5) == 0.0
    d = next(d for d in store.datasets(a.id) if d.id == "a1")
    store.save_dataset(replace(d, reader_options={**d.reader_options, "time_zero": 0.0}))
    moved = sl.time_slices(store, provider, [a.id], [(20 * NS, 26 * NS), (34 * NS, 40 * NS)],
                           PLAIN)
    assert cell(moved.grids[0], 4.5, 0.5) == 0.0        # 20 to 26 ns of the record: quiet
    assert cell(moved.grids[1], 4.5, 0.5) == 100.0
    assert cell(moved.grids[1], 4.5, 2.5) == 0.0        # a2 still counts from 10 ns


def test_only_the_chosen_profiles_are_in_the_slice(world):
    store, provider, a, b = world
    grid = sl.time_slices(store, provider, [b.id], WINDOW, PLAIN).grids[0]
    assert grid.extent == (20.0, 0.0, 21.0, 10.0)


def test_levelling_brings_channels_to_one_strength(world):
    store, provider, a, b = world
    grid = sl.time_slices(store, provider, [a.id], WINDOW, replace(PLAIN, level=True)).grids[0]
    assert cell(grid, 4.5, 0.5) == pytest.approx(200.0)
    assert cell(grid, 4.5, 2.5) == pytest.approx(200.0)


def test_gaps_are_filled_only_as_far_as_asked(world):
    store, provider, a, b = world
    grid = sl.time_slices(store, provider, [a.id], WINDOW, replace(PLAIN, fill=1)).grids[0]
    assert cell(grid, 4.5, 1.5) == pytest.approx(200.0)     # between the two channels


def test_removing_the_background_takes_out_what_a_whole_line_shares(world):
    store, provider, a, b = world
    result = sl.time_slices(store, provider, [a.id], WINDOW, replace(PLAIN, background=True))
    assert cell(result.grids[0], 4.5, 0.5) == pytest.approx(0.0, abs=1e-3)


def test_a_radargram_that_cannot_be_read_is_named_and_the_rest_is_made(world, tmp_path):
    store, provider, a, b = world
    gone = add_radargram(store, tmp_path, b, "b2", 70, offset=1.0)
    (tmp_path / "b2.dt").unlink()
    broken = add_radargram(store, tmp_path, b, "b3", 70, offset=-1.0)
    (tmp_path / "b3.dt").write_bytes(b"not a radar file")
    result = sl.time_slices(store, provider, [a.id, b.id], WINDOW, PLAIN)
    assert result.used == 3
    assert [name for name, _why in result.left_out] == ["B: b2", "B: b3"]
    assert all(why for _name, why in result.left_out)
    assert "b2.dt" in result.left_out[0][1]
    assert cell(result.grids[0], 20.5, 5.5) == 50.0
    assert gone.id != broken.id


def test_a_window_past_the_record_gives_no_slice_and_says_so(world):
    store, provider, a, b = world
    result = sl.time_slices(store, provider, [a.id], [(20 * NS, 30 * NS), (200 * NS, 210 * NS)],
                            PLAIN)
    assert result.grids[0] is not None and result.grids[1] is None
    only_late = sl.time_slices(store, provider, [a.id], [(200 * NS, 210 * NS)], PLAIN)
    assert only_late.grids == [None] and only_late.used == 0
    assert [why for _n, why in only_late.left_out] == [sl.OUTSIDE_RECORD] * 2


def test_progress_is_told_and_a_cancel_stops_before_the_next_radargram(world):
    store, provider, a, b = world
    lines = sl.prepare(store, provider, [a.id, b.id])
    told = []
    sl.compute(lines, WINDOW, PLAIN, progress=told.append)
    assert told == pytest.approx([1 / 3, 2 / 3, 1.0])
    asked = []
    result = sl.compute(lines, WINDOW, PLAIN, progress=told.append,
                        cancelled=lambda: asked.append(1) or len(asked) > 1)
    assert result.cancelled and result.grids == [] and len(asked) == 2


def test_the_traces_are_not_kept_in_memory_and_the_remembered_read_is_used(world, monkeypatch):
    store, provider, a, b = world
    sl.time_slices(store, provider, [a.id, b.id], WINDOW, PLAIN)
    assert provider._cache == {}                        # a survey's traces are never all held
    from groundwork_geophysics import readers
    monkeypatch.setattr(readers, "read", lambda *args, **kw: pytest.fail("read again"))
    again = sl.time_slices(store, provider, [a.id, b.id], WINDOW, PLAIN)
    assert again.used == 3


def test_the_offset_is_kept_from_the_reader_and_from_the_read_key(world):
    store, provider, a, b = world
    assert "lateral_offset" in HANG_KEYS and "lateral_offset" in WORKBENCH_KEYS
    assert "lateral_offset" not in read_options({"position": "file", "lateral_offset": 0.36})
    d = next(d for d in store.datasets(a.id) if d.id == "a2")
    profile = store.profile(a.id)
    key = provider._job(d, profile).key
    moved = replace(d, reader_options={**d.reader_options, "lateral_offset": -0.5})
    assert provider._job(moved, profile).key == key     # never read again for it
    assert sl.lateral_offset(d) == 2.0 and sl.lateral_offset(moved) == -0.5


def test_the_offset_does_not_move_the_radargram_in_its_section(world):
    store, provider, a, b = world
    provider.active_profile_id = a.id                   # open: every channel is read
    layers = {la.dataset.id: la for la in provider.layers(a.id)}
    assert layers["a1"].error is None and layers["a2"].error is None
    np.testing.assert_array_equal(layers["a1"].traces.section.x, layers["a2"].traces.section.x)


def test_the_dewow_window_fits_the_antenna():
    from groundwork_geophysics.core.trace_section import TraceSection
    t = np.arange(512) * (90 * NS / 512)
    wave = np.sin(2 * np.pi * 200e6 * t) * np.exp(-((t - 40 * NS) / (15 * NS)) ** 2)
    noise = np.random.default_rng(1).normal(0, 0.02, (40, 512))
    section = TraceSection((wave + noise) * 1000, np.arange(40.0), 0.0, 90 * NS / 512, "time")
    assert sl.dewow_window_of({"frequency_mhz": 400.0}, section, 0.0) == \
        pytest.approx(1.1 / 400e6)
    assert sl.dewow_window_of({}, section, 0.0) == pytest.approx(1.1 / 200e6, rel=0.2)
    flat = TraceSection(np.ones((4, 512)), np.arange(4.0), 0.0, 90 * NS / 512, "time")
    assert sl.dewow_window_of({"window": 90 * NS}, flat, 0.0) == pytest.approx(6 * NS)


def test_what_the_dialog_is_told_about_the_radargrams(world):
    store, provider, a, b = world
    profiles = sl.radar_profiles(store)
    assert [(p.name, len(p.datasets)) for p in profiles] == [("A", 2), ("B", 1)]
    assert sl.has_radargrams(store)
    assert sl.shared_velocity(profiles) == 1.0e8
    assert sl.shortest_record(profiles) == pytest.approx(90 * NS)
    d = profiles[1].datasets[0]
    store.save_dataset(replace(d, reader_options={**d.reader_options, "velocity": 0.9e8}))
    assert sl.shared_velocity(sl.radar_profiles(store)) is None


def test_a_project_without_radargrams_has_none(store_with_model):
    store, _p, _src = store_with_model
    assert sl.radar_profiles(store) == [] and not sl.has_radargrams(store)


def test_a_radargram_placed_by_coordinates_has_each_trace_where_it_was_recorded(world):
    store, provider, a, b = world
    lines = sl.prepare(store, provider, [a.id])
    # a1 is on the line, a2 two metres to its left; their traces are really somewhere else:
    # a1 turns north half-way, which the line and the offset cannot say
    xy = np.c_[np.r_[np.arange(5) + 0.5, np.full(5, 4.5)],
               np.r_[np.full(5, 0.5), np.arange(1, 6) + 0.5]]
    by_name = {line.name.split(": ")[-1]: line for line in lines}
    by_name["a1"].read.positions = lambda n, kept=None: xy[:n]
    seen = {}
    original = by_name["a1"].read.positions

    def positions(n, kept=None):
        seen["n"] = n
        return original(n)
    by_name["a1"].read.positions = positions
    grid = sl.compute(lines, WINDOW, PLAIN).grids[0]
    assert seen["n"] == 10
    assert cell(grid, 2.5, 0.5) == 100.0 and cell(grid, 4.5, 5.5) == 100.0
    assert np.isnan(cell(grid, 8.5, 0.5))               # not where the line would put it
    assert cell(grid, 8.5, 2.5) == 300.0                # a2 is as before: line and offset
    # positions that cannot be read leave the line and the offset
    by_name["a1"].read.positions = lambda n, kept=None: None
    again = sl.compute(lines, WINDOW, PLAIN).grids[0]
    assert cell(again, 8.5, 0.5) == 100.0


def test_the_own_positions_of_a_radargram_come_from_its_coordinate_file(tmp_path):
    from groundwork_geophysics.readers.texttable import TableOptions
    from groundwork_geophysics.section.data import own_positions
    (tmp_path / "t.csv").write_text("100.0,200.0,1\n101.0,200.5,2\n102.0,201.0,3\n")
    options = {"position": "table", "positions_file": "t.csv", "crs": "EPSG:25832",
               "positions_table": TableOptions(delimiter="comma", header=False).to_dict(),
               "positions_columns": {"number": 2, "easting": 0, "northing": 1}}
    found = own_positions(options, str(tmp_path / "a.dt"), "ids_dt", "EPSG:25832")
    assert np.allclose(found(3), [[100, 200], [101, 200.5], [102, 201]])
    assert own_positions({**options, "positions_file": "missing.csv"}, str(tmp_path / "a.dt"),
                         "ids_dt", "EPSG:25832")(3) is None
    for other in ({"position": "file"}, {"position": "spacing", "spacing": 1.0}, {}):
        assert own_positions(other, str(tmp_path / "a.dt"), "ids_dt", "EPSG:25832") is None


def test_the_dominant_frequency_is_measured_once_per_radargram_and_kept(world, monkeypatch):
    """Fitted dewow windows: each radargram's frequency is measured once, kept beside its
    remembered read for later slices and sessions; the slices are the same each time."""
    from groundwork_geophysics.section.data import cache_folder
    store, provider, a, b = world
    measured = []
    real = sl.dominant_frequency
    monkeypatch.setattr(sl, "dominant_frequency",
                        lambda *args: measured.append(1) or real(*args))
    fitted = sl.SliceOptions(cell=1.0, fill=0, dewow=True, background=False, level=False)
    first = sl.time_slices(store, provider, [a.id, b.id], WINDOW, fitted).grids[0]
    assert len(measured) == 3 and (cache_folder(store) / sl.FREQUENCIES_FILE).is_file()
    again = sl.time_slices(store, provider, [a.id, b.id], WINDOW, fitted).grids[0]
    sl._frequencies.clear()                             # another session: from the file
    third = sl.time_slices(store, SectionDataProvider(store), [a.id, b.id], WINDOW,
                           fitted).grids[0]
    assert len(measured) == 3
    for other in (again, third):
        np.testing.assert_array_equal(first.values, other.values)
    d = next(d for d in store.datasets(a.id) if d.id == "a1")      # another time zero
    store.save_dataset(replace(d, reader_options={**d.reader_options, "time_zero": 0.0}))
    sl.time_slices(store, provider, [a.id], WINDOW, fitted)
    assert len(measured) == 4


def test_the_weighted_gridding_takes_its_radius_from_the_traces_or_as_typed(world):
    from groundwork_geophysics.core.time_slice import offered_radius
    store, provider, a, b = world
    plain = sl.SliceOptions(cell=0.5, fill=0, dewow=False, background=False, level=False)
    cells = sl.time_slices(store, provider, [a.id, b.id], WINDOW, plain)
    assert cells.radius is None
    auto = sl.time_slices(store, provider, [a.id, b.id], WINDOW,
                          replace(plain, gridding="weighted"))
    lines = sl.prepare(store, provider, [a.id, b.id])
    xy, keys = [], []
    for i, line in enumerate(lines):
        got, _values, _along = sl._line_values(line, WINDOW, plain)
        xy.append(got)
        keys.append(np.full(len(got), i))
    xy, keys = np.concatenate(xy), np.concatenate(keys)
    assert auto.radius == offered_radius(xy, keys) and auto.radius > 0
    typed = sl.time_slices(store, provider, [a.id, b.id], WINDOW,
                           replace(plain, gridding="weighted", radius=1.5))
    assert typed.radius == 1.5
    finite = np.isfinite(cells.grids[0].values)
    assert np.isfinite(typed.grids[0].values)[finite].all()      # every trace's cell has one
    assert np.isfinite(typed.grids[0].values).sum() > finite.sum()


def test_each_measure_per_trace_does_what_it_says(world):
    """Mean (as always), envelope, RMS and maximum of each trace in the window; the envelope
    worked out on the windows and a margin is that of the whole filtered record."""
    from groundwork_geophysics.core.time_slice import envelope, window_values
    from groundwork_geophysics.core.trace_section import DisplayGain, display_values
    from groundwork_geophysics.section.data import _reserved, run_job
    store, provider, a, b = world
    line = sl.prepare(store, provider, [a.id])[0]
    result = run_job(line.read.job)
    sec, prov = result.traces, result.provenance
    t0 = sl._time_zero(line.read.dataset, prov)
    skip = min(sec.n_samples, _reserved(prov))
    first = sec.first + skip * sec.step
    gain = DisplayGain(dewow_window=4 * NS, background="all")
    full = display_values(sec, gain, skip=skip)[:, skip:]
    got = {m: sl._window_values(sec, gain, skip, first, t0, WINDOW, m)[0]
           for m in ("mean", "envelope", "rms", "max")}
    want_env = window_values(envelope(full), first, sec.step, t0, *WINDOW[0])
    np.testing.assert_allclose(got["envelope"], want_env, rtol=0.02)
    assert np.array_equal(got["mean"], window_values(full, first, sec.step, t0, *WINDOW[0]))
    ok = np.isfinite(got["mean"])
    assert ok.any()
    assert (got["max"][ok] >= got["rms"][ok]).all() and (got["rms"][ok] >= got["mean"][ok]).all()
    options = sl.SliceOptions(cell=1.0, fill=0, measure="max")
    slices = sl.time_slices(store, provider, [a.id, b.id], WINDOW, options)
    assert slices.grids[0] is not None and np.isfinite(slices.grids[0].values).any()


def test_the_levelling_along_each_line_runs_after_the_levelling_and_only_when_asked(world):
    from groundwork_geophysics.core.time_slice import levelled, running_levelled
    store, provider, a, b = world
    plain = sl.SliceOptions(cell=0.5, fill=0, dewow=False, background=False)
    lines = sl.prepare(store, provider, [a.id, b.id])
    xy, v, keys, prof, along = [], [], [], [], []
    for i, line in enumerate(lines):
        got, values, s = sl._line_values(line, WINDOW, plain)
        xy.append(got)
        v.append(values[0])
        keys.append(np.full(len(got), i))
        prof.append(np.full(len(got), 0 if line.profile_id == a.id else 1))
        along.append(s)
    xy, v, keys, prof, along = map(np.concatenate, (xy, v, keys, prof, along))
    want = running_levelled(levelled(levelled(v, keys), prof), keys, prof, along, 4.0)
    from groundwork_geophysics.core.time_slice import bin_grid
    got = sl.time_slices(store, provider, [a.id, b.id], WINDOW,
                         replace(plain, running=True, running_length=4.0)).grids[0]
    np.testing.assert_array_equal(got.values, bin_grid(xy, want, 0.5, 0).values)
    off = sl.time_slices(store, provider, [a.id, b.id], WINDOW, plain).grids[0]
    np.testing.assert_array_equal(
        off.values, bin_grid(xy, levelled(levelled(v, keys), prof), 0.5, 0).values)


def test_frequencies_kept_by_the_earlier_measurement_are_measured_again(world, monkeypatch):
    """The dominant frequency was measured differently before (about half the real one on
    some radars): a project's kept frequencies of that format are not used."""
    import json

    from groundwork_geophysics.section.data import cache_folder
    store, provider, a, b = world
    assert sl.FREQUENCY_FORMAT >= 2
    fitted = sl.SliceOptions(cell=1.0, fill=0, dewow=True, background=False, level=False)
    sl.time_slices(store, provider, [b.id], WINDOW, fitted)
    path = cache_folder(store) / sl.FREQUENCIES_FILE
    kept = json.loads(path.read_text(encoding="utf-8"))
    kept["format"] = 1
    kept["frequencies"] = {key: 1e6 for key in kept["frequencies"]}
    path.write_text(json.dumps(kept), encoding="utf-8")
    sl._frequencies.clear()
    measured = []
    real = sl.dominant_frequency
    monkeypatch.setattr(sl, "dominant_frequency",
                        lambda *args: measured.append(1) or real(*args))
    sl.time_slices(store, provider, [b.id], WINDOW, fitted)
    assert measured == [1]
    assert json.loads(path.read_text(encoding="utf-8"))["format"] == sl.FREQUENCY_FORMAT


def test_a_frequency_that_could_not_be_measured_is_not_kept(world, monkeypatch):
    """A measurement that fails (memory runs short) gives the window from the recorded time
    this once, as before, and is tried again next time; it is never kept as no frequency."""
    from groundwork_geophysics.section.data import cache_folder
    store, provider, a, b = world
    fitted = sl.SliceOptions(cell=1.0, fill=0, dewow=True, background=False, level=False)
    real = sl.dominant_frequency

    def short(*args):
        raise MemoryError("no memory")
    monkeypatch.setattr(sl, "dominant_frequency", short)
    sl.time_slices(store, provider, [b.id], WINDOW, fitted)
    assert not (cache_folder(store) / sl.FREQUENCIES_FILE).exists()
    measured = []
    monkeypatch.setattr(sl, "dominant_frequency",
                        lambda *args: measured.append(1) or real(*args))
    sl.time_slices(store, provider, [b.id], WINDOW, fitted)
    assert measured == [1] and (cache_folder(store) / sl.FREQUENCIES_FILE).is_file()
