"""The 3D view's point clouds and contour lines are computed in a QGIS task; filling the 3D
layers afterwards only picks up the files."""
import pytest

from tests.section.test_model_reading import _wait
from tests.ui.test_view3d_layers import _choose, _mode, setup  # noqa: F401

#: these tests run the 3D preparation themselves (not at once, as other tests get it)
pytestmark = pytest.mark.background_reads


def test_pending_lists_missing_files_only(setup):  # noqa: F811
    from groundwork_geophysics.ui.view3d_prepare import pending_3d, run_job3d
    st, p, provider, prj = setup
    _mode(provider, p, "smooth+contours")
    _choose(prj, ["d"])
    jobs = pending_3d(st, provider, prj)
    assert sorted(j.kind for j in jobs) == ["cloud", "contours"]
    for job in jobs:
        run_job3d(job)
    assert all(job.path.exists() for job in jobs)
    assert pending_3d(st, provider, prj) == []


def test_run_job3d_writes_what_sync_reuses(setup, monkeypatch):  # noqa: F811
    from groundwork_geophysics.core import view3d
    from groundwork_geophysics.ui import view3d_layers
    from groundwork_geophysics.ui.view3d_prepare import pending_3d, run_job3d
    st, p, provider, prj = setup
    _mode(provider, p, "smooth+contours")
    _choose(prj, ["d"])
    for job in pending_3d(st, provider, prj):
        run_job3d(job)
    calls = []
    monkeypatch.setattr(view3d_layers, "_write_cloud", lambda *a: calls.append("cloud") or 0)
    real = view3d.field_contours
    monkeypatch.setattr(view3d, "field_contours",
                        lambda *a, **k: calls.append("contours") or real(*a, **k))
    out = view3d_layers.sync(st, provider, prj, create=True)
    assert calls == []
    assert out["clouds"]["d"].isValid() and out["contours"].featureCount() > 0


def test_show_in_3d_reads_and_grids_in_the_background(qgis_app, fake_iface, store_with_model):
    """The plugin's 3D refill returns at once; the clouds come when the tasks are done."""
    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui.view3d_layers import Choice, clouds_3d, write_choice
    st, p, _src = store_with_model
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    project = QgsProject.instance()
    try:
        plugin.set_store(st)
        style = plugin.provider.style("d1")
        from dataclasses import replace
        plugin.provider.set_style("d1", replace(style, mode="smooth"))
        write_choice(project, Choice(frozenset(["d1"])))
        assert plugin._sync_3d(create=True) == {}           # nothing waited for
        _wait(qgis_app, lambda: "d1" in clouds_3d(project), 60.0)
    finally:
        plugin.unload()
        project.clear()


def test_a_refill_while_preparing_waits_for_the_task(qgis_app, fake_iface, store_with_model,
                                                      monkeypatch):
    """A style change during "Preparing 3D" never makes the clouds on the main thread."""
    import threading
    from dataclasses import replace

    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui import view3d_layers
    from groundwork_geophysics.ui.view3d_layers import Choice, clouds_3d, write_choice
    main = threading.get_ident()
    on_main = []
    real = view3d_layers._write_cloud
    monkeypatch.setattr(view3d_layers, "_write_cloud", lambda *a: on_main.append(
        threading.get_ident() == main) or real(*a))
    st, _p, _src = store_with_model
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    project = QgsProject.instance()
    try:
        plugin.set_store(st)
        plugin.provider.set_style("d1", replace(plugin.provider.style("d1"), mode="smooth"))
        write_choice(project, Choice(frozenset(["d1"])))
        plugin._sync_3d(create=True)
        _wait(qgis_app, lambda: plugin._prepare_tasks or "d1" in clouds_3d(project))
        plugin._sync_3d(create=True)                    # a refill while it runs
        _wait(qgis_app, lambda: "d1" in clouds_3d(project), 60.0)
        assert on_main and not any(on_main)
    finally:
        plugin.unload()
        project.clear()


def test_a_section_picture_is_painted_by_the_job_not_the_fill(setup, monkeypatch):  # noqa: F811
    """Show in 3D with every model as a Section Picture: the picture is listed with the
    other files to prepare, the job paints it, and filling the 3D layers only picks it up."""
    from groundwork_geophysics.ui import view3d_layers
    from groundwork_geophysics.ui.view3d_prepare import pending_3d, run_job3d
    st, p, provider, prj = setup
    _choose(prj, ["d"], looks={"d": "picture"})
    jobs = pending_3d(st, provider, prj)
    assert [j.kind for j in jobs] == ["picture"]
    for job in jobs:
        run_job3d(job)
    assert jobs[0].path.exists() and jobs[0].path.with_suffix(".glb").exists()
    assert pending_3d(st, provider, prj) == []
    monkeypatch.setattr(view3d_layers, "_write_picture",
                        lambda *a, **k: pytest.fail("painted while filling the 3D layers"))
    out = view3d_layers.sync(st, provider, prj, create=True)
    assert out["pictures"][p.id].isValid()


def test_the_plugin_paints_section_pictures_off_the_main_thread(qgis_app, fake_iface,
                                                                store_with_model, monkeypatch):
    import threading

    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui import view3d_layers
    from groundwork_geophysics.ui.view3d_layers import Choice, pictures_3d, write_choice
    main = threading.get_ident()
    on_main = []
    real = view3d_layers._write_picture
    monkeypatch.setattr(view3d_layers, "_write_picture", lambda *a, **k: on_main.append(
        threading.get_ident() == main) or real(*a, **k))
    st, p, _src = store_with_model
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    project = QgsProject.instance()
    try:
        plugin.set_store(st)
        write_choice(project, Choice(frozenset(["d1"]), looks={"d1": "picture"}))
        assert plugin._sync_3d(create=True) == {}           # nothing waited for
        _wait(qgis_app, lambda: p.id in pictures_3d(project), 60.0)
        assert on_main and not any(on_main)
    finally:
        plugin.unload()
        project.clear()


_FRESH_SESSION = """
import os, sys, threading
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem,
                       QgsCoordinateTransform, QgsCoordinateTransformContext, QgsVector3D)
app = QgsApplication([], False)
app.initQgis()
from groundwork_geophysics.ui.view3d_layers import ecef_transform
context = QgsCoordinateTransformContext()
to_ecef = ecef_transform("EPSG:26916", context)        # as pending_3d does, main thread
out = []
def job():                                              # as _write_picture does in the task
    mine = QgsCoordinateTransform(to_ecef)
    out.append(mine.transform(QgsVector3D(703866.5, 3399220.7, 5.0)))
worker = threading.Thread(target=job)
worker.start()
worker.join()
# what broke the session: the main thread asks for the same transform, then for another
ecef_transform("EPSG:26916", context).transform(QgsVector3D(703866.5, 3399220.7, 5.0))
back = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4978"),
                              QgsCoordinateReferenceSystem("EPSG:26916"), context)
xy = back.transform(out[0])
print("RESULT", back.isValid(), round(out[0].x()), round(xy.x()), round(xy.y()))
sys.stdout.flush()
os._exit(0)
"""


def test_painting_in_a_task_leaves_the_3d_views_transforms_valid():
    """A QGIS session whose first transform to EPSG:4978 was made in a thread that has ended
    gets invalid ones on the main thread afterwards, and the 3D view places no picture. The
    job is therefore handed a transform made on the main thread. Needs a session of its own:
    the order of the session's first transforms is what matters."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    repo = Path(__file__).resolve().parents[2]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(
        [str(repo)] + [p for p in [os.environ.get("PYTHONPATH")] if p]))
    done = subprocess.run([sys.executable, "-c", _FRESH_SESSION], env=env, cwd=repo,
                          capture_output=True, text=True, timeout=120)
    result = [line for line in done.stdout.splitlines() if line.startswith("RESULT")]
    assert result, done.stderr[-2000:]
    valid, ecef_x, x, y = result[0].split()[1:]
    assert valid == "True"
    assert abs(int(ecef_x) - 490651) <= 2               # earth-centred, not left as it was
    assert abs(int(x) - 703866) <= 8 and abs(int(y) - 3399221) <= 8   # and back (datum shift)


def _cells(layer):
    return sorted((tuple(str(a) for a in f.attributes()), f.geometry().asWkt(4))
                  for f in layer.getFeatures())


def test_cells_are_made_in_the_task_and_taken_by_the_fill(setup, tmp_path,
                                                         monkeypatch):  # noqa: F811
    """A model shown as cells is made into features by the preparation (any thread); the
    fill only adds them, and they are the features the fill would have made itself."""
    from qgis.core import QgsProject

    from groundwork_geophysics.ui import view3d_layers
    from groundwork_geophysics.ui.view3d_prepare import keep_results, pending_3d, run_job3d
    from tests.ui.test_view3d_layers import _model
    st, p, provider, prj = setup
    _model(st, p, tmp_path, did="e")
    provider.notify_changed()
    _choose(prj, ["d", "e"])
    other = QgsProject()
    _choose(other, ["d", "e"])
    own = view3d_layers.sync(st, provider, other, create=True)["models"]    # main thread
    want = _cells(own)
    jobs = pending_3d(st, provider, prj)
    assert sorted((j.kind, j.dataset.id) for j in jobs) == [("cells", "d"), ("cells", "e")]
    for job in jobs:
        run_job3d(job)
    assert keep_results(jobs) == []
    assert pending_3d(st, provider, prj) == []              # made: not asked for again
    monkeypatch.setattr(view3d_layers, "_model_features",
                        lambda *a: pytest.fail("cells made on the main thread"))
    updates = []
    real = view3d_layers._updated
    monkeypatch.setattr(view3d_layers, "_updated", lambda la: updates.append(la) or real(la))
    lyr = view3d_layers.sync(st, provider, prj, create=True)["models"]
    assert _cells(lyr) == want and view3d_layers._cells_ready == {}
    assert sum(1 for la in updates if la is lyr) == 1      # one 3D rebuild for both models
    assert pending_3d(st, provider, prj) == []              # built: nothing to make


def test_cells_made_for_an_older_look_are_not_used(setup, monkeypatch):  # noqa: F811
    from dataclasses import replace

    from groundwork_geophysics.ui import view3d_layers
    from groundwork_geophysics.ui.view3d_prepare import keep_results, pending_3d, run_job3d
    st, p, provider, prj = setup
    _choose(prj, ["d"])
    jobs = pending_3d(st, provider, prj)
    for job in jobs:
        run_job3d(job)
    keep_results(jobs)
    style = provider.style("d")
    provider.set_style("d", replace(style, scale=replace(style.scale, cmap="viridis")))
    made = []
    real = view3d_layers._model_features
    monkeypatch.setattr(view3d_layers, "_model_features",
                        lambda *a: made.append(1) or real(*a))
    lyr = view3d_layers.sync(st, provider, prj, create=True)["models"]
    assert made == [1] and lyr.featureCount() > 0 and view3d_layers._cells_ready == {}


def test_a_cells_job_that_makes_nothing_is_not_asked_for_again(setup):  # noqa: F811
    from groundwork_geophysics.ui.view3d_prepare import keep_results, pending_3d
    st, p, provider, prj = setup
    _choose(prj, ["d"])
    jobs = pending_3d(st, provider, prj)                    # never run (failed)
    assert [j.kind for j in jobs] == ["cells"] and keep_results(jobs) == jobs


def test_the_cells_of_each_model_are_let_go_once_in_the_layer(setup, tmp_path,
                                                             monkeypatch):  # noqa: F811
    """The cells made by the preparation are held only until their model is in "Models in
    3D": each model's are let go before the next model's are added."""
    from groundwork_geophysics.ui import view3d_layers
    from groundwork_geophysics.ui.view3d_prepare import keep_results, pending_3d, run_job3d
    from tests.ui.test_view3d_layers import _model
    st, p, provider, prj = setup
    _model(st, p, tmp_path, did="e")
    provider.notify_changed()
    _choose(prj, ["d", "e"])
    gone = []

    class Held(list):
        def __del__(self):
            gone.append(self.model)

    real_keep = view3d_layers.keep_cells

    def keep(dataset_id, signature, fields, features):
        held = Held(features)
        held.model = dataset_id
        real_keep(dataset_id, signature, fields, held)
    monkeypatch.setattr(view3d_layers, "keep_cells", keep)
    jobs = pending_3d(st, provider, prj)
    for job in jobs:
        run_job3d(job)
    keep_results(jobs)
    added = []
    real_edit = view3d_layers._edit

    def edit(layer, drop_ids, features, update=True):
        if isinstance(features, Held):           # the cells (other layers: their own)
            added.append((features.model, list(gone)))
        return real_edit(layer, drop_ids, features, update)
    monkeypatch.setattr(view3d_layers, "_edit", edit)
    monkeypatch.setattr(view3d_layers, "_model_features",
                        lambda *a: pytest.fail("cells made on the main thread"))
    lyr = view3d_layers.sync(st, provider, prj, create=True)["models"]
    assert [m for m, _gone in added] == ["d", "e"]
    assert added[1][1] == ["d"]                 # the first let go before the second came
    assert sorted(gone) == ["d", "e"] and view3d_layers._cells_ready == {}
    assert lyr.featureCount() > 0


def test_a_cancelled_preparation_leaves_the_3d_layers_as_they_were(
        qgis_app, fake_iface, store_with_model, tmp_path, monkeypatch):
    """Cancel while "Preparing 3D" makes the cells of a new look: the 3D layers stay as they
    were, the cells made so far are let go (not kept for a later fill), and the next Show in
    3D makes them again."""
    from dataclasses import replace

    from qgis.core import QgsProject

    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui import view3d_layers, view3d_prepare
    from groundwork_geophysics.ui.view3d_layers import Choice, layers_3d, write_choice
    from tests.ui.test_view3d_layers import _model
    st, p, _src = store_with_model
    _model(st, p, tmp_path, did="e")
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    project = QgsProject.instance()

    def settled():
        layer = layers_3d(project).get("models")
        return not plugin._prepare_tasks and layer is not None and layer.featureCount() > 0
    try:
        plugin.set_store(st)
        write_choice(project, Choice(frozenset(["d1", "e"])))
        plugin._sync_3d(create=True)
        _wait(qgis_app, settled, 60.0)
        layer = layers_3d(project)["models"]
        before = _cells(layer)
        assert {a[2] for a, _g in before} == {"d1", "e"}
        prov = plugin.provider
        for did in ("d1", "e"):
            la = next(la for la in prov.layers(p.id) if la.dataset.id == did)
            scale = prov.style(did).scale or ColorScale.auto(la.mesh.values)
            prov.set_style(did, replace(prov.style(did), scale=replace(scale, cmap="viridis")))
        ran = []
        real_run = view3d_prepare.run_job3d

        def run(job):                           # cancelled after the first model's cells
            real_run(job)
            ran.append(job)
            for task in list(plugin._prepare_tasks):
                task.cancel()
        monkeypatch.setattr(view3d_prepare, "run_job3d", run)
        plugin._sync_3d(create=True)
        _wait(qgis_app, lambda: ran and not plugin._prepare_tasks, 60.0)
        assert [j.kind for j in ran] == ["cells"]
        assert _cells(layers_3d(project)["models"]) == before
        assert view3d_layers._cells_ready == {} and ran[0].result is None
        monkeypatch.setattr(view3d_prepare, "run_job3d", real_run)
        plugin._sync_3d(create=True)            # asked again: made again, the new look
        _wait(qgis_app, lambda: settled() and _cells(layers_3d(project)["models"]) != before,
              60.0)
    finally:
        plugin.unload()
        project.clear()
