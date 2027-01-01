"""All the section pictures of a 3D view share one budget of pixels: many profiles make each
picture coarser instead of taking more memory, few look as they always did, Show in 3D says
when the choice costs detail, and a project saved with heavier pictures recovers by itself."""
import numpy as np
import pytest

from groundwork_geophysics.core.context import ContextItems
from groundwork_geophysics.core.model import Dataset, profile_from_polyline
from groundwork_geophysics.core.tiles3d import glb_pixels
from groundwork_geophysics.section import picture
from groundwork_geophysics.section.data import SectionDataProvider
from groundwork_geophysics.store.gpkg_store import ProjectStore
from tests.ui.test_view3d_layers import CRS, _choose, _model

#: these tests run the 3D preparation themselves where they look at it
pytestmark = pytest.mark.background_reads


@pytest.fixture
def three(qgis_app, tmp_path):
    """(store, profiles, provider, project): three 60 m profiles with a model each ("d0",
    "d1", "d2"), all chosen as section pictures."""
    from qgis.core import QgsProject
    st = ProjectStore.create(tmp_path / "p.gpkg", CRS)
    profiles = []
    for k in range(3):
        p = profile_from_polyline(f"P{k}", CRS, np.array([[0.0, 10.0 * k], [60.0, 10.0 * k]]))
        st.save_profile(p)
        _model(st, p, tmp_path, f"d{k}")
        profiles.append(p)
    provider = SectionDataProvider(st)
    provider.context_source = lambda profile: ContextItems()
    prj = QgsProject()
    _pictures(prj, ["d0", "d1", "d2"])
    return st, profiles, provider, prj


def _pictures(prj, models, **kw):
    _choose(prj, models, looks={m: "picture" for m in models}, **kw)


def _pixels(layers: dict) -> dict:
    """profile id -> the pixels of its picture's file."""
    from groundwork_geophysics.ui.view3d_layers import _picture_file
    return {pid: glb_pixels(_picture_file(la).with_suffix(".glb")) for pid, la in layers.items()}


def test_many_pictures_stay_within_the_budget_and_few_keep_full_detail(three, monkeypatch):
    from groundwork_geophysics.ui.view3d_layers import _picture_file, sync
    st, profiles, provider, prj = three
    _pictures(prj, ["d0"])
    alone = sync(st, provider, prj, create=True)["pictures"]
    full = _pixels(alone)[profiles[0].id]
    first = _picture_file(alone[profiles[0].id])
    assert full == 600_000                              # 100 pixels a metre, as always
    # the three together under a budget that holds only one of them in full
    with monkeypatch.context() as patch:
        patch.setattr(picture, "TOTAL_PIXELS", full)
        _pictures(prj, ["d0", "d1", "d2"])
        out = sync(st, provider, prj)["pictures"]
        pixels = _pixels(out)
        assert len(pixels) == 3 and all(n > 0 for n in pixels.values())
        assert sum(pixels.values()) <= full * 1.02
        assert all(n < full / 2 for n in pixels.values())   # each coarser, in halving steps
        assert _picture_file(out[profiles[0].id]) != first  # a file of its own
        assert all(la.isValid() for la in out.values())
    # one profile again: the picture it had alone, in the same file
    _pictures(prj, ["d0"])
    out = sync(st, provider, prj)["pictures"]
    assert _picture_file(out[profiles[0].id]) == first and _pixels(out) == {profiles[0].id: full}


def test_within_the_budget_a_picture_keeps_the_file_it_always_had(three):
    """Up to eight pictures nothing changes: the signature without a level is the one with
    level 0, and a picture small enough for a level keeps its file there too."""
    from groundwork_geophysics.ui.view3d_layers import (_picture_signature, _surface_line,
                                                        picture_level)
    st, profiles, provider, _prj = three
    p = profiles[0]
    layers = provider.layers(p.id)
    topo = _surface_line(provider, p.id)
    assert picture_level(3) == picture_level(8) == 0
    plain = _picture_signature(layers, p, topo)
    assert _picture_signature(layers, p, topo, level=0) == plain
    assert not picture.coarser_at(layers, topo, None, 1)       # 4 MP: more than it has
    assert _picture_signature(layers, p, topo, level=1) == plain
    assert picture.coarser_at(layers, topo, None, 6)
    assert _picture_signature(layers, p, topo, level=6) != plain
    assert _picture_signature(layers, p, topo, level=6) != \
        _picture_signature(layers, p, topo, level=5)


def test_the_preparation_paints_at_the_level_the_fill_expects(three, monkeypatch):
    from groundwork_geophysics.ui import view3d_layers
    from groundwork_geophysics.ui.view3d_prepare import pending_3d, run_job3d
    st, _profiles, provider, prj = three
    monkeypatch.setattr(picture, "TOTAL_PIXELS", 2_000_000)
    jobs = pending_3d(st, provider, prj)
    assert [j.kind for j in jobs] == ["picture"] * 3
    assert {j.level for j in jobs} == {view3d_layers.picture_level(3)} != {0}
    for job in jobs:
        run_job3d(job)
    assert sum(glb_pixels(j.path.with_suffix(".glb")) for j in jobs) <= 2_000_000 * 1.02
    assert pending_3d(st, provider, prj) == []
    monkeypatch.setattr(view3d_layers, "_write_picture",
                        lambda *a, **k: pytest.fail("painted while filling the 3D layers"))
    out = view3d_layers.sync(st, provider, prj, create=True)
    assert len(out["pictures"]) == 3


def test_a_project_saved_with_heavier_pictures_recovers(three, monkeypatch):
    """Pictures written before they shared a budget: opening the project deletes their
    heavy files at once (the layers stay), so no 3D view can load them, and the next fill
    writes them anew within the budget and leaves nothing of the old ones behind."""
    from groundwork_geophysics.ui.view3d_layers import (_picture_file, cloud_folder,
                                                        release_heavy_pictures, sync)
    st, _profiles, provider, prj = three
    old = sync(st, provider, prj, create=True)["pictures"]     # as before: each in full
    old_files = {pid: _picture_file(la) for pid, la in old.items()}
    total = sum(_pixels(old).values())
    assert release_heavy_pictures(st, prj) == 0                # within the budget: untouched
    assert all(f.with_suffix(".glb").exists() for f in old_files.values())
    monkeypatch.setattr(picture, "TOTAL_PIXELS", total // 4)
    assert release_heavy_pictures(st, prj) == 3
    assert not any(f.with_suffix(".glb").exists() for f in old_files.values())
    assert all(f.exists() for f in old_files.values())         # the layers stay valid
    assert release_heavy_pictures(st, prj) == 0                # nothing left to let go
    out = sync(st, provider, prj)["pictures"]
    assert set(out) == set(old) and all(la.isValid() for la in out.values())
    assert all(out[pid] is old[pid] for pid in old)            # the same layers, refilled
    assert sum(_pixels(out).values()) <= total // 4 * 1.02
    from groundwork_geophysics.section.cache_files import KEPT_LOOKS
    left = sorted(f.name for f in cloud_folder(st).iterdir() if f.name != KEPT_LOOKS)
    assert left == sorted(n for la in out.values() for n in (
        _picture_file(la).name, _picture_file(la).with_suffix(".glb").name))


def test_opening_a_project_lets_go_of_heavy_pictures_before_anything_else(
        qgis_app, fake_iface, store_with_model, monkeypatch):
    """The plugin looks at the pictures' weight as soon as it has the project's store, before
    it touches the 3D layers: a 3D view opened next finds no heavy picture to load."""
    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui import view3d_layers
    st, _p, _src = store_with_model
    calls = []
    real = view3d_layers.prune
    monkeypatch.setattr(view3d_layers, "release_heavy_pictures",
                        lambda store, project: calls.append(("release", store)) or 0)
    monkeypatch.setattr(view3d_layers, "prune",
                        lambda *a: calls.append(("prune", a[0])) or real(*a))
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    try:
        plugin.set_store(st, from_project=True)
        assert calls[:2] == [("release", st), ("prune", st)]
    finally:
        plugin.unload()
        QgsProject.instance().clear()


def test_a_picture_whose_file_went_is_painted_in_the_background_again(
        qgis_app, fake_iface, store_with_model, monkeypatch):
    """Pictures are written anew whenever another number of them is shown; going back to a
    number shown before must not paint them on the main thread, where QGIS would stand
    still for all of them."""
    import threading

    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui import view3d_layers
    from groundwork_geophysics.ui.view3d_layers import (Choice, _picture_file, pictures_3d,
                                                        write_choice)
    from tests.section.test_model_reading import _wait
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
        plugin._sync_3d(create=True)
        _wait(qgis_app, lambda: p.id in pictures_3d(project), 60.0)
        tileset = _picture_file(pictures_3d(project)[p.id])
        files = (tileset, tileset.with_suffix(".glb"))
        for f in files:                                 # as after another number was shown
            f.unlink()
        plugin._sync_3d(create=True)
        _wait(qgis_app, lambda: all(f.exists() for f in files) and not plugin._prepare_tasks,
              60.0)
        assert on_main == [False, False]
    finally:
        plugin.unload()
        project.clear()


def test_a_heavy_file_that_is_not_the_plugins_is_left_alone(three, monkeypatch, tmp_path):
    from groundwork_geophysics.ui.view3d_layers import (_picture_file, _picture_source,
                                                        release_heavy_pictures, sync)
    st, profiles, provider, prj = three
    out = sync(st, provider, prj, create=True)["pictures"]
    layer = out[profiles[0].id]
    mine = _picture_file(layer)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for f in (mine, mine.with_suffix(".glb")):
        (elsewhere / f.name).write_bytes(f.read_bytes())
    layer.setDataSource(_picture_source(elsewhere / mine.name), layer.name(), "cesiumtiles")
    monkeypatch.setattr(picture, "TOTAL_PIXELS", 1000)
    assert release_heavy_pictures(st, prj) == 2                # the two in the plugin's folder
    assert (elsewhere / mine.with_suffix(".glb").name).exists()


def test_pictures_no_layer_shows_do_not_pile_up(three):
    """Files a session left behind (it ended before it tidied up, or they were written for
    another number of pictures) go with the next fill; other files in the folder stay."""
    from groundwork_geophysics.ui.view3d_layers import _picture_file, cloud_folder, sync
    st, profiles, provider, prj = three
    out = sync(st, provider, prj, create=True)["pictures"]
    folder = cloud_folder(st)
    orphan = f"{profiles[0].id}-0123456789"
    for name in (f"{orphan}.json", f"{orphan}.glb", "0f" * 16 + "-abcdefabcd.glb"):
        (folder / name).write_bytes(b"old")
    others = ["notes.json", "d0-0123456789.las", "d0-0123456789.contours.npz", "model.glb"]
    for name in others:
        (folder / name).write_bytes(b"kept")
    sync(st, provider, prj)
    names = {f.name for f in folder.iterdir()}
    assert not {f"{orphan}.json", f"{orphan}.glb", "0f" * 16 + "-abcdefabcd.glb"} & names
    assert set(others) <= names
    for layer in out.values():
        assert _picture_file(layer).exists() and _picture_file(layer).with_suffix(".glb").exists()


def test_a_picture_the_user_took_out_keeps_its_file(three):
    """A picture layer the user removed is not made again by itself; its painted file stays,
    so it is not painted anew before every fill."""
    from groundwork_geophysics.ui.view3d_layers import _picture_file, sync
    st, profiles, provider, prj = three
    out = sync(st, provider, prj, create=True)["pictures"]
    gone = _picture_file(out[profiles[1].id])
    prj.removeMapLayer(out[profiles[1].id].id())
    assert set(sync(st, provider, prj)["pictures"]) == {profiles[0].id, profiles[2].id}
    assert gone.exists() and gone.with_suffix(".glb").exists()


def test_glb_pixels_reads_the_picture_sizes_without_decoding(qgis_app, tmp_path):
    from qgis.PyQt.QtGui import QImage

    from groundwork_geophysics.core.tiles3d import glb
    from groundwork_geophysics.ui.view3d_layers import _png

    def piece(width, height):
        image = QImage(width, height, QImage.Format.Format_RGB888)
        image.fill(0)
        return (np.zeros((3, 3)), np.zeros((3, 2)), np.array([[0, 1, 2]]), _png(image))
    path = tmp_path / "two.glb"
    path.write_bytes(glb([piece(300, 20), piece(17, 5)]))
    assert glb_pixels(path) == 300 * 20 + 17 * 5
    assert glb_pixels(tmp_path / "missing.glb") == 0
    (tmp_path / "other.glb").write_bytes(b"not a glTF at all, but long enough to be read")
    assert glb_pixels(tmp_path / "other.glb") == 0


# -- Show in 3D says when the choice costs detail -------------------------------------------
@pytest.fixture
def ten(qgis_app, tmp_path):
    """A store of ten profiles ("p0" .. "p9") with one model each ("m0" .. "m9")."""
    st = ProjectStore.create(tmp_path / "p.gpkg", CRS)
    for k in range(10):
        p = profile_from_polyline(f"P{k}", CRS, np.array([[0.0, 5.0 * k], [60.0, 5.0 * k]]))
        p.id = f"p{k}"
        st.save_profile(p)
        st.save_dataset(Dataset(f"m{k}", p.id, "", "ert_model", "m.dat", 0.0, "", "r2_res_dat",
                                {"z_kind": "elevation"}, {}, name=f"Model {k}"))
    return st


def _dialog(store, models, look="picture", **kw):
    from groundwork_geophysics.ui.view3d_dialog import View3dDialog
    from groundwork_geophysics.ui.view3d_layers import Choice
    return View3dDialog(store, Choice(frozenset(models), frozenset(),
                                      {m: look for m in models}), with_boreholes=set(), **kw)


def _tick(dialog, k: int, on: bool) -> None:
    from qgis.PyQt.QtCore import Qt
    item = dialog.tree.topLevelItem(k).child(0)
    item.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


def _ok(dialog):
    from qgis.PyQt.QtWidgets import QDialogButtonBox
    return dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)


def test_the_dialog_says_when_many_pictures_are_drawn_coarser(ten):
    from groundwork_geophysics.ui.view3d_dialog import COARSER_TEXT
    models = [f"m{k}" for k in range(10)]
    dialog = _dialog(ten, models)
    note = dialog.budget_note
    assert dialog.picture_count() == 10 and not note.isHidden()
    assert note.text() == COARSER_TEXT.format(count=10, full=8)
    assert note.text().startswith("10 section pictures: ") and note.wordWrap()
    assert _ok(dialog).isEnabled()
    _tick(dialog, 0, False)
    assert note.text().startswith("9 section pictures: ") and not note.isHidden()
    _tick(dialog, 1, False)                             # eight: each in full detail
    assert dialog.picture_count() == 8 and note.isHidden()
    _tick(dialog, 1, True)
    assert not note.isHidden()
    # a model standing another way is no picture
    combo = dialog.tree.itemWidget(dialog.tree.topLevelItem(5).child(0), 1)
    combo.setCurrentIndex(combo.findData("cloud"))
    assert dialog.picture_count() == 8 and note.isHidden()
    dialog.set_all_looks("picture")
    assert dialog.picture_count() == 9 and not note.isHidden()
    dialog.deselect_all.click()
    assert dialog.picture_count() == 0 and note.isHidden()
    dialog.select_all.click()
    assert note.text().startswith("10 section pictures: ")


def test_no_note_for_few_pictures_or_other_looks(ten):
    assert _dialog(ten, ["m0", "m1", "m2"]).budget_note.isHidden()
    assert _dialog(ten, [f"m{k}" for k in range(10)], look="cloud").budget_note.isHidden()
    # a profile without real heights has no place in 3D: its picture is not counted
    dialog = _dialog(ten, [f"m{k}" for k in range(10)], local={"p0", "p1"})
    assert dialog.picture_count() == 8 and dialog.budget_note.isHidden()


def test_more_pictures_than_the_coarsest_level_holds_wait_for_fewer_ticks(ten, monkeypatch):
    from qgis.PyQt.QtWidgets import QDialogButtonBox

    from groundwork_geophysics.ui.view3d_dialog import APPLY_TIP, TOO_MANY_TEXT, TOO_MANY_TIP
    monkeypatch.setattr(picture, "TOTAL_PIXELS", picture.MAX_PIXELS)        # one in full
    monkeypatch.setattr(picture, "COARSEST_LEVEL", 2)                       # at most four
    assert picture.most_pictures() == 4
    dialog = _dialog(ten, [f"m{k}" for k in range(10)])
    apply = dialog.buttons.button(QDialogButtonBox.StandardButton.Apply)
    assert not dialog.budget_note.isHidden()
    assert dialog.budget_note.text() == TOO_MANY_TEXT.format(count=10, most=4)
    assert not _ok(dialog).isEnabled() and not apply.isEnabled()
    assert _ok(dialog).toolTip() == apply.toolTip() == TOO_MANY_TIP.format(count=10, most=4)
    for k in range(6):
        _tick(dialog, k, False)
    assert _ok(dialog).isEnabled() and apply.isEnabled()                    # four: coarser
    assert _ok(dialog).toolTip() == "" and apply.toolTip() == APPLY_TIP
    assert dialog.budget_note.text().startswith("4 section pictures: ")
    for k in range(6, 9):
        _tick(dialog, k, False)
    assert dialog.budget_note.isHidden()


def test_the_note_wraps_and_does_not_widen_the_dialog(ten):
    plain = _dialog(ten, ["m0"])
    noted = _dialog(ten, [f"m{k}" for k in range(10)])
    assert noted.sizeHint().width() == plain.sizeHint().width()
    assert noted.minimumSizeHint().width() == plain.minimumSizeHint().width()
    assert noted.sizeHint().height() <= 580


def test_the_fill_holds_the_budget_even_beyond_the_coarsest_level(monkeypatch):
    """Show in 3D does not let so many through; whatever else sets the choice still cannot
    take the pictures beyond their memory."""
    monkeypatch.setattr(picture, "COARSEST_LEVEL", 1)
    level = picture.budget_level(1000)
    assert level > picture.COARSEST_LEVEL
    assert 1000 * picture.level_pixels(level) <= picture.TOTAL_PIXELS
