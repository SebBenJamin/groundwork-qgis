"""Show in 3D: the point cloud or section picture of a look the user switched away from is
kept while it still fits its model, so switching back takes it up instead of making it
again; a changed model makes it again as before; a removed model or profile takes its kept
files along; the Cache window lists them as a kind of their own, deletes them, and the look
is made again afterwards; the limit may take them, never the files of a look shown."""
import os
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from groundwork_geophysics.core.model import profile_from_polyline
from tests.ui.test_view3d_layers import CRS, _choose, _model, _mode, setup  # noqa: F401


@pytest.fixture
def writes(monkeypatch):
    """The clouds and pictures written, by file name."""
    from groundwork_geophysics.ui import view3d_layers as v3
    made = []
    real_cloud, real_picture = v3._write_cloud, v3._write_picture

    def cloud(path, *a, **k):
        made.append(Path(path).name)
        return real_cloud(path, *a, **k)

    def picture(path, *a, **k):
        made.append(Path(path).name)
        return real_picture(path, *a, **k)
    monkeypatch.setattr(v3, "_write_cloud", cloud)
    monkeypatch.setattr(v3, "_write_picture", picture)
    return made


def _gone(path, again) -> bool:
    """Whether ``path`` is deleted, by ``again()`` too when QGIS still held it (a point
    cloud's file, for a moment after its layer went: deleted by a later fill, as always)."""
    for _ in range(20):
        if not path.exists():
            return True
        time.sleep(0.1)
        again()
    return not path.exists()


def _look(prj, look, models=("d",)):
    _choose(prj, list(models), looks={m: look for m in models} if look != "section" else {})


def _picture_path(prj, pid):
    from groundwork_geophysics.ui.view3d_layers import _picture_file, pictures_3d
    return _picture_file(pictures_3d(prj)[pid])


def _kinds(st, prj):
    from groundwork_geophysics.section import cache_files as cf
    facts = cf.gather_facts(st, prj)
    return {os.path.basename(e.path): e.kind for e in cf.survey(facts).entries}


def test_switching_back_takes_up_the_kept_files_without_making_them_again(setup, writes):
    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.ui.view3d_layers import clouds_3d, pictures_3d, sync
    st, p, provider, prj = setup
    _mode(provider, p, "cells")
    _look(prj, "cloud")
    cloud = Path(sync(st, provider, prj, create=True)["clouds"]["d"].source())
    _look(prj, "picture")
    sync(st, provider, prj, create=True)
    picture = _picture_path(prj, p.id)
    assert not clouds_3d(prj) and cloud.exists()            # kept, not shown
    kinds = _kinds(st, prj)
    assert kinds[cloud.name] == cf.LOOKS and kinds[picture.name] == cf.VIEW3D
    made = len(writes)
    _look(prj, "cloud")
    again = sync(st, provider, prj, create=True)["clouds"]["d"]
    assert Path(again.source()) == cloud and again.isValid()
    assert not pictures_3d(prj) and picture.exists() and picture.with_suffix(".glb").exists()
    _look(prj, "picture")
    sync(st, provider, prj, create=True)
    assert _picture_path(prj, p.id) == picture
    assert len(writes) == made                              # nothing made again
    _look(prj, "section")                                   # cells: both looks kept
    out = sync(st, provider, prj, create=True)
    sync(st, provider, prj)                                 # a redraw keeps them too
    assert out["models"].featureCount() > 0 and not clouds_3d(prj) and not pictures_3d(prj)
    kinds = _kinds(st, prj)
    assert kinds[cloud.name] == kinds[picture.name] == kinds[picture.with_suffix(".glb").name] \
        == cf.LOOKS


@pytest.mark.parametrize("change", ["scale", "interpolator"])
def test_a_kept_look_of_a_changed_model_is_made_again(setup, writes, change):
    from groundwork_geophysics.core.interpolators import Interpolation
    from groundwork_geophysics.ui.view3d_layers import cloud_path, sync
    st, p, provider, prj = setup
    _mode(provider, p, "cells")
    _look(prj, "cloud")
    cloud = Path(sync(st, provider, prj, create=True)["clouds"]["d"].source())
    _look(prj, "picture")
    sync(st, provider, prj, create=True)
    picture = _picture_path(prj, p.id)
    _look(prj, "section")
    sync(st, provider, prj, create=True)
    assert cloud.exists() and picture.exists()
    style = provider.style("d")
    provider.set_style("d", replace(style, scale=replace(style.scale, cmap="viridis"))
                       if change == "scale" else replace(style, interpolation=Interpolation("idw")))
    sync(st, provider, prj)                                 # the redraw the change brings
    assert not picture.exists()                             # no longer fits: deleted as before
    assert _gone(cloud, lambda: sync(st, provider, prj))    # (once QGIS lets go of it)
    made = len(writes)
    _look(prj, "cloud")
    new = Path(sync(st, provider, prj, create=True)["clouds"]["d"].source())
    la = next(la for la in provider.layers(p.id) if la.dataset.id == "d")
    from groundwork_geophysics.ui.view3d_layers import _surface_line
    assert new == cloud_path(st, "d", p, la, _surface_line(provider, p.id)) and new != cloud
    _look(prj, "picture")
    sync(st, provider, prj, create=True)
    assert _picture_path(prj, p.id) != picture
    assert len(writes) == made + 2                          # both made again


def test_kept_looks_go_with_their_model_or_profile(setup, tmp_path):
    from groundwork_geophysics.ui.view3d_layers import cloud_folder, prune, sync
    st, p, provider, prj = setup
    q = profile_from_polyline("P2", CRS, np.array([[0.0, 10.0], [60.0, 10.0]]))
    st.save_profile(q)
    _model(st, q, tmp_path, "f")
    _mode(provider, p, "cells")
    _mode(provider, q, "cells", did="f")
    _look(prj, "cloud", ("d", "f"))
    clouds = sync(st, provider, prj, create=True)["clouds"]
    files = {did: Path(la.source()) for did, la in clouds.items()}
    _look(prj, "picture", ("d", "f"))
    sync(st, provider, prj, create=True)
    pictures = {pid: _picture_path(prj, pid) for pid in (p.id, q.id)}
    _look(prj, "section", ("d", "f"))
    sync(st, provider, prj, create=True)
    assert all(f.exists() for f in [*files.values(), *pictures.values()])
    st.delete_dataset("d")
    prune(st, prj)                                          # no 3D view open
    assert _gone(files["d"], lambda: prune(st, prj)) and not pictures[p.id].exists()
    assert not pictures[p.id].with_suffix(".glb").exists()
    assert files["f"].exists() and pictures[q.id].exists()
    st.delete_profile(q.id)
    sync(st, provider, prj)                                 # with a 3D view
    assert _gone(files["f"], lambda: sync(st, provider, prj)) and not pictures[q.id].exists()
    from groundwork_geophysics.section.cache_files import KEPT_LOOKS
    assert not [f for f in cloud_folder(st).iterdir()
                if f.suffix in (".las", ".json", ".glb") and f.name != KEPT_LOOKS]


def _two_profiles(setup, tmp_path):
    """Profile P1 with model d, P2 with model f, both as cells in their sections."""
    st, p, provider, prj = setup
    q = profile_from_polyline("P2", CRS, np.array([[0.0, 10.0], [60.0, 10.0]]))
    st.save_profile(q)
    _model(st, q, tmp_path, "f")
    _mode(provider, p, "cells")
    _mode(provider, q, "cells", did="f")
    return q


# (the Cache window lets the event loop run: pictures only here, no point cloud layer is
# taken down meanwhile)
def test_the_cache_window_deletes_kept_looks_and_the_look_is_made_again(setup, writes,
                                                                        monkeypatch, tmp_path):
    from qgis.PyQt.QtCore import Qt

    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.ui.cache_dialog import CacheDialog
    from groundwork_geophysics.ui.view3d_layers import sync
    monkeypatch.setattr(cf, "_read_limit", lambda: 0)
    st, p, provider, prj = setup
    q = _two_profiles(setup, tmp_path)
    _look(prj, "picture", ("d", "f"))
    sync(st, provider, prj, create=True)
    kept, shown = _picture_path(prj, p.id), _picture_path(prj, q.id)
    _choose(prj, ["d", "f"], looks={"f": "picture"})        # d back to cells
    sync(st, provider, prj, create=True)
    assert kept.exists() and _picture_path(prj, q.id) == shown
    dialog = CacheDialog(st, prj)
    dialog.wait()
    try:
        row = [k.key for k in cf.KINDS].index(cf.LOOKS)
        name = dialog.table.item(row, 0)
        assert name.text() == "3D looks not shown"
        assert name.flags() & Qt.ItemFlag.ItemIsUserCheckable
        assert dialog.table.item(row, 1).text() == "2"       # the tileset and its glTF
        dialog.set_ticked((cf.LOOKS,))
        assert dialog.delete_kinds(dialog.ticked(), ask=False)
        dialog.wait()
        assert dialog.table.item(row, 1).text() == "–"
    finally:
        dialog.reject()
    assert not kept.exists() and not kept.with_suffix(".glb").exists()
    assert shown.exists() and shown.with_suffix(".glb").exists()
    made = len(writes)
    _look(prj, "picture", ("d", "f"))
    sync(st, provider, prj, create=True)
    assert _picture_path(prj, p.id) == kept and kept.exists()
    assert writes[made:] == [kept.name]                     # made again, the same file


def test_delete_all_takes_kept_looks_but_never_a_shown_look(setup, monkeypatch, tmp_path):
    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.ui.cache_dialog import CacheDialog
    from groundwork_geophysics.ui.view3d_layers import sync
    monkeypatch.setattr(cf, "_read_limit", lambda: 0)
    st, p, provider, prj = setup
    q = _two_profiles(setup, tmp_path)
    _look(prj, "picture", ("d", "f"))
    sync(st, provider, prj, create=True)
    kept, shown = _picture_path(prj, p.id), _picture_path(prj, q.id)
    _choose(prj, ["d", "f"], looks={"f": "picture"})
    sync(st, provider, prj, create=True)
    dialog = CacheDialog(st, prj)
    dialog.wait()
    try:
        assert dialog.delete_kinds(cf.DELETABLE, ask=False)
        dialog.wait()
    finally:
        dialog.reject()
    assert not kept.exists()
    assert shown.exists() and shown.with_suffix(".glb").exists()


def test_the_limit_takes_kept_looks_but_never_a_shown_look(setup, monkeypatch, tmp_path):
    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.ui.cache_dialog import apply_limit
    from groundwork_geophysics.ui.view3d_layers import sync
    limit = {"v": 0}
    monkeypatch.setattr(cf, "_read_limit", lambda: limit["v"])
    monkeypatch.setattr(cf, "_write_limit", lambda v: limit.__setitem__("v", v))
    st, p, provider, prj = setup
    q = _two_profiles(setup, tmp_path)
    _look(prj, "picture", ("d", "f"))
    sync(st, provider, prj, create=True)
    kept, shown = _picture_path(prj, p.id), _picture_path(prj, q.id)
    _choose(prj, ["d", "f"], looks={"f": "picture"})
    sync(st, provider, prj, create=True)
    try:
        cf.set_limit_gb(1e-9)                               # one byte: everything it may take
        run = apply_limit(st, prj)
        run.thread.join(60)
        assert kept.exists()                                # 3D files only on the main thread
        assert run.finish()
    finally:
        cf.set_limit_gb(None)
    assert not kept.exists() and not kept.with_suffix(".glb").exists()
    assert shown.exists() and shown.with_suffix(".glb").exists()
    sync(st, provider, prj)                                 # forgotten, nothing breaks
    assert cf.read_looks(cf.folders_of(st).view3d).get(kept.name) is None


def test_the_limit_spares_a_kept_look_taken_up_again_meanwhile(setup, monkeypatch):
    from groundwork_geophysics.section import cache_files as cf
    from groundwork_geophysics.ui.cache_dialog import apply_limit
    from groundwork_geophysics.ui.view3d_layers import sync
    limit = {"v": 0}
    monkeypatch.setattr(cf, "_read_limit", lambda: limit["v"])
    monkeypatch.setattr(cf, "_write_limit", lambda v: limit.__setitem__("v", v))
    st, p, provider, prj = setup
    _mode(provider, p, "cells")
    _look(prj, "cloud")
    cloud = Path(sync(st, provider, prj, create=True)["clouds"]["d"].source())
    _look(prj, "picture")
    sync(st, provider, prj, create=True)
    try:
        cf.set_limit_gb(1e-9)
        run = apply_limit(st, prj)
        run.thread.join(60)
        _look(prj, "cloud")                                 # switched back before it ends
        assert Path(sync(st, provider, prj, create=True)["clouds"]["d"].source()) == cloud
        run.finish()
    finally:
        cf.set_limit_gb(None)
    assert cloud.exists()


def test_the_limit_plan_orders_kept_looks_by_use(qgis_app):
    from groundwork_geophysics.section import cache_files as cf
    E = cf.Entry
    entries = [E("old", cf.LEFTOVERS, 100, used=30.0),
               E("loose", cf.LEFTOVERS, 100, used=1.0, curtain=True),     # never
               E("look_new", cf.LOOKS, 100, used=20.0, curtain=True),
               E("look_old", cf.LOOKS, 100, used=2.0, curtain=True),
               E("read", cf.READS, 100, used=10.0, dataset="a"),
               E("shown", cf.VIEW3D, 10_000, used=0.0)]
    assert [e.path for e in cf.limit_plan(entries, 300)] == ["old", "look_old"]
    assert {e.path for e in cf.limit_plan(entries, 0)} == {"old", "look_old", "read",
                                                           "look_new"}
