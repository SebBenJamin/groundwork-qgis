"""Clearing the sources of a profile canvas or a layout profile item.

QGIS 4.2 takes ``setSources([])``. QGIS 4.4 refuses an empty list from Python ("First
argument is not a list or is empty.", issue #26), so there ``clear_sources`` attaches a
registered source that draws nothing. The 4.4 refusal is stood in for by a subclass that
raises the same error, so the path is run on whatever QGIS the tests run in.
"""
import pytest


def _ids(target):
    return [s.profileSourceId() for s in target.sources()]


def _registered_ids():
    from qgis.core import QgsApplication
    return [s.profileSourceId() for s in QgsApplication.profileSourceRegistry().profileSources()]


@pytest.fixture
def refusing_canvas(qgis_app):
    """A profile canvas that refuses an empty list as QGIS 4.4 does."""
    from qgis.core import QgsProject
    from qgis.gui import QgsElevationProfileCanvas

    from groundwork_geophysics.section.profile_source import unregister_blank_source

    class Refusing(QgsElevationProfileCanvas):
        def setSources(self, sources):
            if not sources:
                raise TypeError("First argument is not a list or is empty.")
            super().setSources(sources)

    canvas = Refusing()
    canvas.setProject(QgsProject.instance())
    yield canvas
    canvas.deleteLater()
    unregister_blank_source()
    qgis_app.processEvents()


def test_clear_leaves_nothing_of_ours_to_draw(qgis_app, store_with_model):
    from qgis.core import QgsProject
    from qgis.gui import QgsElevationProfileCanvas

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.profile_source import (BLANK_ID, clear_sources,
                                                              is_cleared, register_source,
                                                              unregister_blank_source,
                                                              unregister_source)
    st, _, _ = store_with_model
    source = register_source(SectionDataProvider(st))
    canvas = QgsElevationProfileCanvas()
    canvas.setProject(QgsProject.instance())
    try:
        canvas.setSources([source])
        assert not is_cleared(canvas)
        clear_sources(canvas)
        assert _ids(canvas) in ([], [BLANK_ID])     # 4.2: empty; 4.4: the blank source
        assert is_cleared(canvas)
    finally:
        canvas.deleteLater()
        unregister_source(source)
        unregister_blank_source()
    assert BLANK_ID not in _registered_ids()


def test_refused_empty_list_gets_the_blank_source(qgis_app, store_with_model, refusing_canvas):
    from qgis.PyQt.QtCore import QEventLoop, QTimer

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.profile_source import (BLANK_ID, clear_sources,
                                                              is_cleared, register_source,
                                                              unregister_blank_source,
                                                              unregister_source)
    st, _, _ = store_with_model
    source = register_source(SectionDataProvider(st))
    try:
        refusing_canvas.setSources([source])
        clear_sources(refusing_canvas)              # must not raise
        assert _ids(refusing_canvas) == [BLANK_ID]
        assert is_cleared(refusing_canvas)
        clear_sources(refusing_canvas)              # again: one blank source, not two
        assert _registered_ids().count(BLANK_ID) == 1
        assert _ids(refusing_canvas) == [BLANK_ID]

        refusing_canvas.resize(400, 200)            # drawing with it draws nothing, no fault
        refusing_canvas.show()
        refusing_canvas.refresh()
        loop = QEventLoop()
        QTimer.singleShot(300, loop.quit)
        loop.exec()
        assert source.last_results is None
    finally:
        refusing_canvas.hide()
        unregister_source(source)
    unregister_blank_source()
    assert BLANK_ID not in _registered_ids()
    unregister_blank_source()                       # twice is harmless


def test_dock_opens_a_profile_after_a_refused_clear(qgis_app, store_with_model, monkeypatch):
    """The panel is cleared at start and on every project change; on QGIS 4.4 its canvas
    then holds the blank source, and the next profile must still get the panel's own."""
    from qgis.gui import QgsElevationProfileCanvas

    from groundwork_geophysics.section import dock as dock_module
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.profile_source import (SOURCE_ID, register_source,
                                                              unregister_blank_source,
                                                              unregister_source)

    class Refusing(QgsElevationProfileCanvas):
        def setSources(self, sources):
            if not sources:
                raise TypeError("First argument is not a list or is empty.")
            super().setSources(sources)

    monkeypatch.setattr(dock_module, "QgsElevationProfileCanvas", Refusing)
    st, p, _ = store_with_model
    dock = dock_module.SectionDock()
    source = None
    try:
        dock.set_provider(None)                     # as the plugin does when it loads
        provider = SectionDataProvider(st)
        source = register_source(provider)
        dock.set_provider(provider, source)
        dock.set_provider(None)                     # project closed
        dock.set_provider(provider, source)         # and read again
        dock.resize(900, 400)
        dock.show()
        qgis_app.processEvents()
        dock.open_profile(p.id)
        assert _ids(dock.canvas) == [SOURCE_ID]
    finally:
        dock.set_provider(None)
        if source is not None:
            unregister_source(source)
        dock.close()
        dock.deleteLater()
        unregister_blank_source()
        qgis_app.processEvents()
