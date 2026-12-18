"""An interpretation edit takes no model or profile out of the 3D layers: with no 3D map
view open they are only noted as out of date (the next view brings them up to date), not
pruned after every edit as a restyle is."""
import time

from qgis.PyQt.QtCore import QCoreApplication, QEvent


def _wait(qgis_app, ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        qgis_app.processEvents()
        time.sleep(0.01)


def test_an_edit_leaves_the_3d_layers_until_a_view_opens(qgis_app, fake_iface,
                                                         store_with_model, monkeypatch):
    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui import view3d_layers
    st, _p, _src = store_with_model
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    try:
        plugin.set_store(st)
        _wait(qgis_app, 400)
        # the model in its section picture, which paints the interpretation
        view3d_layers.write_choice(QgsProject.instance(), view3d_layers.Choice(
            frozenset({"d1"}), looks={"d1": "picture"}, interpretation=True))
        pruned = []
        monkeypatch.setattr(view3d_layers, "prune", lambda *a: pruned.append(1))
        plugin._view3d_stale = False
        plugin.provider.notify_interp()
        _wait(qgis_app, 500)                    # past the 3D layers' delay
        assert pruned == [] and plugin._view3d_stale
        plugin.provider.notify_redraw()         # a restyle still prunes, as before
        _wait(qgis_app, 500)
        assert pruned == [1]
    finally:
        plugin.unload()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        QgsProject.instance().clear()


def test_an_edit_nothing_in_3d_paints_does_not_refill_3d(qgis_app, fake_iface,
                                                         store_with_model, monkeypatch):
    """Cells, clouds and a picture without the interpretation do not show it: an edit
    leaves the 3D layers as they are, a 3D view open or not."""
    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui import view3d_layers, view3d_view
    st, _p, _src = store_with_model
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    try:
        plugin.set_store(st)
        _wait(qgis_app, 400)
        refills = []
        monkeypatch.setattr(plugin, "_sync_3d", lambda *a, **k: refills.append(1))
        for choice, painted in (
                (view3d_layers.Choice(frozenset({"d1"}), interpretation=True), False),
                (view3d_layers.Choice(frozenset({"d1"}), looks={"d1": "picture"}), False),
                (view3d_layers.Choice(frozenset({"d1"}), looks={"d1": "picture"},
                                      interpretation=True), True)):
            view3d_layers.write_choice(QgsProject.instance(), choice)
            assert view3d_layers.paints_interpretation(st, choice) is painted
            for open_view in (True, False):
                monkeypatch.setattr(view3d_view, "views_open", lambda _iface, o=open_view: o)
                refills.clear()
                plugin._view3d_stale = False
                plugin.provider.notify_interp()
                _wait(qgis_app, 450)            # past the 3D layers' delay
                assert refills == ([1] if painted and open_view else [])
                assert plugin._view3d_stale is (painted and not open_view)
    finally:
        plugin.unload()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        QgsProject.instance().clear()


def test_a_web_strip_arriving_redraws_the_section_but_not_3d(qgis_app, fake_iface,
                                                             store_with_model, monkeypatch):
    """A strip fetched from a web layer is drawn in the section (the gathered context is
    gathered again); nothing in 3D shows strips, so the 3D layers are not refilled."""
    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    st, p, _src = store_with_model
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    try:
        plugin.set_store(st)
        _wait(qgis_app, 400)
        refills, redraws = [], []
        monkeypatch.setattr(plugin, "_sync_3d", lambda *a, **k: refills.append(1))
        plugin.provider.on_change.append(lambda: redraws.append(1))
        plugin.provider.context(p.id)
        assert plugin.provider._gathered.has(p.id)
        plugin.gatherer._kick_strips()            # as when a strip's task has finished
        _wait(qgis_app, 800)
        assert redraws == [1] and refills == []
        assert not plugin.provider._gathered.has(p.id)
        plugin.gatherer._kick_strips()            # a layer change meanwhile: all of it
        plugin.gatherer._kick()
        _wait(qgis_app, 800)
        assert refills == [1]
    finally:
        plugin.unload()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        QgsProject.instance().clear()
