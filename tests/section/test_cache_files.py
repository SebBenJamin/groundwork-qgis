"""The files kept beside a project, counted by kind: left-overs told from what is in use,
deleting only inside the plugin's own folders (never through a junction), the limit taking
left-overs and the files used longest ago first and sparing the open profile, no limit by
default, and a read deleted is read again to the same values."""
import json
import os
import subprocess
import time

import numpy as np
import pytest


@pytest.fixture
def no_limit_setting(monkeypatch):
    """The limit lives in a dict here, never in the QGIS settings of the machine."""
    from groundwork_geophysics.core import cache_use
    from groundwork_geophysics.section import cache_files as cf
    kept = {}
    monkeypatch.setattr(cf, "_read_limit", lambda: kept.get("v", 0))
    monkeypatch.setattr(cf, "_write_limit", lambda v: kept.__setitem__("v", v))
    yield kept
    cache_use.set_limited(False)


def _write(path, size: int, age: float = 0.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if age:
        t = time.time() - age
        os.utime(path, (t, t))
    return path


@pytest.fixture
def project(qgis_app, store_with_model):
    """The model project with its read remembered, and made-up files of every kind."""
    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.section.data import SectionDataProvider, TRACKS_FORMAT
    from groundwork_geophysics.section.time_slices import FREQUENCIES_FILE, FREQUENCY_FORMAT

    st, p, src = store_with_model
    SectionDataProvider(st).layers(p.id)            # the read, remembered
    folders = cf.folders_of(st)
    read = next(folders.cache.glob("d1-*.npz"))
    c, d3, sl = folders.cache, folders.view3d, folders.slices
    made = {
        "levels": _write(c / "d1.0123456789abcdef.levels.npz", 100),
        "old_levels": _write(c / "gone.0123456789abcdef.levels.npz", 110),
        "gone_read": _write(c / "gone-0123456789ab.npz", 120),
        "old_read": _write(c / "d1-0123456789ab.npz", 130),
        "strip": _write(c / "strip-0123456789ab.json", 140),
        "extents": _write(c / "track_extents.json", 150),
        "old_part": _write(c / "x.npz.12-34.part", 160, age=2 * 3600),
        "young_part": _write(c / "y.npz.12-34.part", 170),
        "unknown": _write(c / "notes.txt", 180),
        "contours": _write(d3 / "d1-0123456789.contours.npz", 190),
        "loose_cloud": _write(d3 / "x-0123456789.las", 200),
        "shown_picture": _write(d3 / "y-0123456789.json", 210),
        "shown_glb": _write(d3 / "y-0123456789.glb", 220),
        "slice": _write(sl / "slice_1-2ns.tif", 230),
    }
    np.savez(c / "track_ways.npz", format=np.int64(TRACKS_FORMAT + 1))     # another format
    (c / FREQUENCIES_FILE).write_text(json.dumps({"format": FREQUENCY_FORMAT,
                                                  "frequencies": {}}), encoding="utf-8")
    made["ways"] = c / "track_ways.npz"
    made["frequencies"] = c / FREQUENCIES_FILE
    made["read"] = read
    facts = cf.gather_facts(st)
    facts.layer_files = frozenset({cf.same_path(made["shown_picture"])})
    return st, p, folders, facts, made


def _by_path(survey):
    return {os.path.basename(e.path): e.kind for e in survey.entries}


def test_kinds_and_sizes_are_counted(project):
    from groundwork_geophysics.section import cache_files as cf

    st, _p, _folders, facts, made = project
    survey = cf.survey(facts)
    kinds = _by_path(survey)
    size = lambda key: made[key].stat().st_size     # noqa: E731
    assert kinds[made["read"].name] == cf.READS
    assert kinds[made["levels"].name] == cf.PICTURES
    assert kinds[made["strip"].name] == cf.STRIPS
    assert kinds[made["extents"].name] == cf.HELPERS
    assert kinds[made["frequencies"].name] == cf.HELPERS
    assert kinds[made["contours"].name] == cf.CONTOURS
    assert kinds[made["shown_picture"].name] == cf.VIEW3D
    assert kinds[made["shown_glb"].name] == cf.VIEW3D      # the glTF of a picture shown
    assert kinds[made["slice"].name] == cf.SLICES
    for key in ("old_levels", "gone_read", "old_read", "old_part", "unknown", "loose_cloud",
                "ways"):
        assert kinds[made[key].name] == cf.LEFTOVERS, key
    assert made["young_part"].name not in kinds           # may be written now: not counted
    counts = survey.counts()
    assert counts[cf.READS] == (1, size("read"))
    assert counts[cf.PICTURES] == (1, 100)
    assert counts[cf.LEFTOVERS] == (7, 110 + 120 + 130 + 160 + 180 + 200 + size("ways"))
    assert counts[cf.VIEW3D] == (2, 430)
    assert survey.total() == sum(n for k, (_f, n) in counts.items() if k in cf.DELETABLE)


def test_deleting_the_leftovers_deletes_only_them(project):
    from groundwork_geophysics.section import cache_files as cf

    _st, _p, folders, facts, made = project
    survey = cf.survey(facts)
    left = [e for e in survey.entries if e.kind == cf.LEFTOVERS]
    gone = cf.delete(left, folders)
    assert gone.files == 7 and gone.failed == 0
    assert gone.size == sum(e.size for e in left)
    for key in ("old_levels", "gone_read", "old_read", "old_part", "unknown", "loose_cloud",
                "ways"):
        assert not made[key].exists(), key
    for key in ("read", "levels", "strip", "extents", "frequencies", "contours",
                "shown_picture", "shown_glb", "slice", "young_part"):
        assert made[key].exists(), key
    assert {e.kind for e in cf.survey(facts).entries} >= {cf.READS, cf.VIEW3D}
    assert not [e for e in cf.survey(facts).entries if e.kind == cf.LEFTOVERS]


def test_kept_files_and_files_elsewhere_are_never_deleted(project, tmp_path):
    from groundwork_geophysics.section import cache_files as cf

    _st, _p, folders, facts, made = project
    outside = _write(tmp_path / "elsewhere" / "mine.npz", 50)
    entries = [cf.Entry(str(made["slice"]), cf.SLICES, 1, 0.0),
               cf.Entry(str(made["shown_picture"]), cf.VIEW3D, 1, 0.0),
               cf.Entry(str(outside), cf.LEFTOVERS, 1, 0.0),
               cf.Entry(str(folders.cache / ".." / "elsewhere" / "mine.npz"), cf.LEFTOVERS,
                        1, 0.0)]
    gone = cf.delete(entries, folders)
    assert gone.files == 0 and gone.failed == 4
    assert made["slice"].exists() and made["shown_picture"].exists() and outside.exists()


def _junction(link, target) -> bool:
    try:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
        return True
    except (ImportError, OSError, AttributeError):
        pass
    try:
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True,
                       capture_output=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def test_a_junction_out_of_the_cache_folder_is_never_followed(project, tmp_path):
    from groundwork_geophysics.section import cache_files as cf

    _st, _p, folders, facts, _made = project
    target = tmp_path / "precious"
    victim = _write(target / "victim-0123456789ab.npz", 60)
    link = folders.cache / "inner"
    if not _junction(link, target):
        pytest.skip("no junction can be made here")
    try:
        names = _by_path(cf.survey(facts))
        assert victim.name not in names                 # not counted, not offered
        gone = cf.delete([cf.Entry(str(link / victim.name), cf.LEFTOVERS, 60, 0.0)], folders)
        assert gone.files == 0 and victim.exists()
    finally:
        os.rmdir(link)                                  # the junction only, not its target
    assert victim.exists()


def test_a_cache_folder_that_is_a_junction_is_left_alone(qgis_app, tmp_path):
    from groundwork_geophysics.section import cache_files as cf

    target = tmp_path / "somewhere"
    victim = _write(target / "d1-0123456789ab.npz", 60)
    folders = cf.Folders(tmp_path / "p_cache", tmp_path / "p_3d", tmp_path / "p_slices")
    if not _junction(folders.cache, target):
        pytest.skip("no junction can be made here")
    try:
        survey = cf.survey(cf.Facts(folders))
        assert not survey.entries and survey.notes
        gone = cf.delete([cf.Entry(str(folders.cache / victim.name), cf.READS, 60, 0.0)],
                         folders)
        assert gone.files == 0 and victim.exists()
    finally:
        os.rmdir(folders.cache)
    assert victim.exists()


def test_the_limit_takes_leftovers_then_the_least_recently_used_and_spares_the_open(qgis_app):
    from groundwork_geophysics.section import cache_files as cf

    E = cf.Entry
    entries = [E("a", cf.READS, 100, used=10.0, dataset="a"),
               E("b", cf.READS, 100, used=5.0, dataset="b"),        # oldest, but open
               E("c", cf.PICTURES, 100, used=20.0, dataset="c"),
               E("old", cf.LEFTOVERS, 100, used=30.0),               # newest, but left over
               E("cloud", cf.LEFTOVERS, 100, used=1.0, curtain=True),  # a 3D file: never
               E("kept", cf.VIEW3D, 10_000, used=0.0)]
    plan = cf.limit_plan(entries, 300, open_ids={"b"})
    assert [e.path for e in plan] == ["old", "a"]
    assert cf.limit_plan(entries, None) == []
    assert cf.limit_plan(entries, 10_000) == []
    # far over: everything takeable goes, still never the open profile's nor a 3D file
    assert {e.path for e in cf.limit_plan(entries, 0, open_ids={"b"})} == {"old", "a", "c"}


def test_the_limit_on_real_files_goes_by_when_they_were_used(qgis_app, tmp_path,
                                                             no_limit_setting):
    from groundwork_geophysics.core.cache_use import note_use
    from groundwork_geophysics.section import cache_files as cf

    folders = cf.Folders(tmp_path / "p_cache", tmp_path / "p_3d", tmp_path / "p_slices")
    old = _write(folders.cache / "a-0123456789ab.npz", 1000, age=3000)
    used = _write(folders.cache / "b-0123456789ab.npz", 1000, age=4000)
    new = _write(folders.cache / "c-0123456789ab.npz", 1000, age=100)
    note_use(used)                          # no limit: nothing is touched
    assert time.time() - used.stat().st_mtime > 3000
    cf.set_limit_gb(2000 / 1000 ** 3)
    note_use(used)                          # with a limit: used now
    assert time.time() - used.stat().st_mtime < 60
    facts = cf.Facts(folders, dataset_ids=frozenset({"a", "b", "c"}))
    plan = cf.limit_plan(cf.survey(facts).entries, cf.limit_bytes())
    assert [os.path.basename(e.path) for e in plan] == [old.name]
    cf.delete(plan, folders)
    assert not old.exists() and used.exists() and new.exists()


def test_there_is_no_limit_by_default(qgis_app, store_with_model, no_limit_setting):
    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.ui.cache_dialog import apply_limit

    st, _p, _src = store_with_model
    assert cf.limit_gb() is None and cf.limit_bytes() is None
    assert apply_limit(st) is None                  # nothing runs, nothing is deleted
    cf.set_limit_gb(5.0)
    assert cf.limit_gb() == 5.0 and cf.limit_bytes() == 5 * 1000 ** 3
    cf.set_limit_gb(None)
    assert cf.limit_gb() is None


def test_a_read_deleted_is_read_again_to_the_same_values(qgis_app, store_with_model,
                                                         monkeypatch):
    from groundwork_geophysics import readers
    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.section.data import SectionDataProvider

    calls = []
    real = readers.read
    monkeypatch.setattr(readers, "read", lambda *a, **k: calls.append(a[0]) or real(*a, **k))
    st, p, _src = store_with_model
    first = SectionDataProvider(st).layers(p.id)[0].mesh.values.copy()
    assert len(calls) == 1
    facts = cf.gather_facts(st)
    reads = [e for e in cf.survey(facts).entries if e.kind == cf.READS]
    assert len(reads) == 1
    assert cf.delete(reads, facts.folders).files == 1
    again = SectionDataProvider(st).layers(p.id)[0].mesh.values.copy()
    assert len(calls) == 2                          # read from the file again
    np.testing.assert_array_equal(first, again)
    assert [e.kind for e in cf.survey(cf.gather_facts(st)).entries] == [cf.READS]


def test_the_current_read_file_is_the_one_the_section_writes(qgis_app, store_with_model):
    from groundwork_geophysics.section.data import SectionDataProvider, current_read_file

    st, p, _src = store_with_model
    provider = SectionDataProvider(st)
    provider.layers(p.id)
    d = st.datasets(p.id)[0]
    assert current_read_file(st, d, p) == provider._job(d, p).cache_file
    assert current_read_file(st, d, p).exists()


def test_kept_looks_are_told_from_leftovers_by_the_record(project):
    """A 3D file of a look switched away from (in the record, kept, its model and profile
    still there) is a kind of its own; one whose model is gone, or that is not kept, is left
    over."""
    from groundwork_geophysics.section import cache_files as cf

    st, p, folders, facts, made = project
    d3 = folders.view3d
    kept = _write(d3 / "d1-aaaaaaaaaa.las", 300)
    index = _write(d3 / "d1-aaaaaaaaaa.copc.laz", 30)
    picture = _write(d3 / f"{p.id}-bbbbbbbbbb.json", 40)
    glb = _write(d3 / f"{p.id}-bbbbbbbbbb.glb", 400)
    gone = _write(d3 / "gone-cccccccccc.las", 50)
    cf.write_looks(d3, {
        kept.name: {"look": "cloud", "owner": "d1", "parts": {"d1": "aaaaaaaaaa"},
                    "kept": 5.0},
        picture.name: {"look": "picture", "owner": p.id, "parts": {"d1": "x"}, "kept": 6.0},
        gone.name: {"look": "cloud", "owner": "gone", "parts": {"gone": "c"}, "kept": 7.0},
        made["loose_cloud"].name: {"look": "cloud", "owner": "x", "parts": {"x": "0123456789"},
                                   "kept": 0}})
    kinds = _by_path(cf.survey(facts))
    for f in (kept, index, picture, glb):
        assert kinds[f.name] == cf.LOOKS, f.name
    assert kinds[gone.name] == kinds[made["loose_cloud"].name] == cf.LEFTOVERS
    assert kinds[cf.KEPT_LOOKS] == cf.VIEW3D                    # the record itself: kept
    looks = [e for e in cf.survey(facts).entries if e.kind == cf.LOOKS]
    assert all(e.curtain for e in looks)
    assert {e.used >= 5.0 for e in looks} == {True}
    assert cf.read_looks(d3)[kept.name]["kept"] == 5.0
