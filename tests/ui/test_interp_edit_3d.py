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
