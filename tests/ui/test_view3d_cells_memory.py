"""Show in 3D asks before building cells that would take much of the memory free now:
"Choose Another Look" builds nothing, "Show as Cells Anyway" builds them; small projects and
an unknown free memory are never asked."""
import pytest

from tests.section.test_model_reading import _wait

#: these tests run the 3D preparation as the plugin does (in its tasks)
pytestmark = pytest.mark.background_reads

GB = 1024 ** 3


class _Job:
    def __init__(self, kind, n):
        from types import SimpleNamespace
        self.kind = kind
        self.section_layer = SimpleNamespace(mesh=SimpleNamespace(cells=[0] * n))


def test_the_estimate_asks_only_above_a_share_of_the_free_memory():
    from groundwork_geophysics.ui.view3d_prepare import (ASK_FLOOR, ASK_SHARE, CELL_BYTES,
                                                         cells_in, cells_too_big)
    jobs = [_Job("cells", 1_000_000), _Job("cells", 500_000), _Job("cloud", 7)]
    assert cells_in(jobs) == 1_500_000
    need = 1_500_000 * CELL_BYTES
    assert cells_too_big(jobs, None) is None                     # unknown: never asked
    assert cells_too_big(jobs, int(need / ASK_SHARE) + 1) is None
    assert cells_too_big(jobs, int(need / ASK_SHARE) - 1) == (1_500_000, need)
    small = [_Job("cells", ASK_FLOOR // CELL_BYTES)]            # a small project
    assert cells_too_big(small, 1) is None


def test_the_question_names_the_numbers_and_defaults_to_another_look(qgis_app):
    from qgis.PyQt.QtCore import QLocale

    from groundwork_geophysics.ui.view3d_dialog import (CELLS_ANYWAY, CELLS_OTHER,
                                                        cells_question_box)
    box, anyway = cells_question_box(None, 2_400_000, int(6.72 * GB), int(5.06 * GB))
    text = box.text()
    assert QLocale().toString(2_400_000) in text
    assert f"about {QLocale().toString(6.7, 'f', 1)} GB" in text
    assert f"{QLocale().toString(5.1, 'f', 1)} GB is free" in text
    assert "point clouds or section pictures" in text
    assert anyway.text() == CELLS_ANYWAY
    assert box.defaultButton().text() == CELLS_OTHER and box.escapeButton().text() == CELLS_OTHER
    box.deleteLater()


@pytest.fixture
def plugin_3d(qgis_app, fake_iface, store_with_model):
    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    st, _p, _src = store_with_model
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    project = QgsProject.instance()
    plugin.set_store(st)
    yield plugin, project
    plugin.unload()
    project.clear()


def _apply_with_cells(plugin):
    """Show in 3D with the model ticked as in the section (cells), then Apply."""
    from qgis.PyQt.QtWidgets import QDialogButtonBox
    plugin.show_in_3d()
    dialog = plugin._view3d_dialog
    dialog.tick({"d1"}, set())
    dialog.buttons.button(QDialogButtonBox.StandardButton.Apply).click()
    return dialog


def _patch(monkeypatch, free, answer):
    from groundwork_geophysics.core import memory
    from groundwork_geophysics.ui import view3d_dialog
    asked = []
    monkeypatch.setattr(memory, "free_bytes", lambda: free)
    monkeypatch.setattr(view3d_dialog, "ask_cells",
                        lambda parent, cells, need, free_: asked.append((cells, need, free_))
                        or answer)
    return asked


def _cells(project) -> int:
    from groundwork_geophysics.ui.view3d_layers import layers_3d
    layer = layers_3d(project).get("models")
    return 0 if layer is None else layer.featureCount()


def test_choose_another_look_builds_nothing(qgis_app, plugin_3d, monkeypatch):
    from groundwork_geophysics.ui import view3d_prepare
    from groundwork_geophysics.ui.view3d_layers import read_choice
    plugin, project = plugin_3d
    before = read_choice(project)
    asked = _patch(monkeypatch, 1024, False)                    # 1 KB free: any cells ask
    monkeypatch.setattr(view3d_prepare, "ASK_FLOOR", 0)
    dialog = _apply_with_cells(plugin)
    _wait(qgis_app, lambda: asked, 60.0)
    qgis_app.processEvents()
    (cells, need, free), = asked
    assert cells > 0 and need == cells * view3d_prepare.CELL_BYTES and free == 1024
    assert not plugin._prepare_tasks and _cells(project) == 0
    assert read_choice(project) == before                       # the choice before is kept
    assert dialog.isVisible() and "d1" in dialog.choice().models  # the choice asked for


def test_after_ok_choose_another_look_opens_show_in_3d_again(qgis_app, plugin_3d, monkeypatch):
    from qgis.PyQt.QtWidgets import QDialogButtonBox

    from groundwork_geophysics.ui import view3d_prepare
    plugin, project = plugin_3d
    asked = _patch(monkeypatch, 1024, False)
    monkeypatch.setattr(view3d_prepare, "ASK_FLOOR", 0)
    plugin.show_in_3d()
    first = plugin._view3d_dialog
    first.tick({"d1"}, set())
    first.buttons.button(QDialogButtonBox.StandardButton.Ok).click()
    _wait(qgis_app, lambda: asked, 60.0)
    qgis_app.processEvents()
    again = plugin._view3d_dialog
    assert again is not None and again.isVisible() and "d1" in again.choice().models
    assert _cells(project) == 0


def test_ok_with_the_models_read_stays_open_after_another_look(qgis_app, plugin_3d,
                                                               monkeypatch):
    # the models already read: the question comes while OK is pressed, and the dialog stays
    from qgis.PyQt.QtWidgets import QDialogButtonBox

    from groundwork_geophysics.ui import view3d_prepare
    plugin, project = plugin_3d
    plugin.provider.layers(plugin.store.profiles()[0].id)
    assert not plugin.provider.unread([plugin.store.profiles()[0].id])
    asked = _patch(monkeypatch, 1024, False)
    monkeypatch.setattr(view3d_prepare, "ASK_FLOOR", 0)
    plugin.show_in_3d()
    dialog = plugin._view3d_dialog
    dialog.tick({"d1"}, set())
    dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).click()
    assert len(asked) == 1                                      # asked at once
    qgis_app.processEvents()
    assert plugin._view3d_dialog is dialog and dialog.isVisible()
    assert _cells(project) == 0


def test_show_as_cells_anyway_builds_them(qgis_app, plugin_3d, monkeypatch):
    from groundwork_geophysics.ui import view3d_prepare
    plugin, project = plugin_3d
    asked = _patch(monkeypatch, 1024, True)
    monkeypatch.setattr(view3d_prepare, "ASK_FLOOR", 0)
    _apply_with_cells(plugin)
    _wait(qgis_app, lambda: _cells(project) > 0, 60.0)
    assert len(asked) == 1


@pytest.mark.parametrize("free", [None, 64 * GB])
def test_no_question_when_it_fits_or_free_memory_is_unknown(qgis_app, plugin_3d, monkeypatch,
                                                            free):
    plugin, project = plugin_3d
    asked = _patch(monkeypatch, free, False)
    _apply_with_cells(plugin)
    _wait(qgis_app, lambda: _cells(project) > 0, 60.0)
    assert asked == []


def test_free_memory_is_found_on_this_computer():
    from groundwork_geophysics.core.memory import free_bytes
    free = free_bytes()
    assert free is None or free > 0
