"""The layers a profile may take its heights from (``ContextGatherer.height_layer_ids``), as
the plugin hands them to the section's provider: restoring a version frozen before this build
keeps its pieces at elevations only while one of these is missing (task 11, round 5)."""
from groundwork_geophysics.core.context_settings import (BoreholeSetting, ContextSettings,
                                                         SoundingSetting)


def _settings():
    return ContextSettings(
        line_layers=["power_lines"], point_layers=["wells"],
        boreholes=[BoreholeSetting("bores", "id", elevation_field="z", log_layer_id="logs")],
        dem_layer_id="dem",
        soundings=[SoundingSetting("tem_pts", id_field="id", elevation_field="z",
                                   log_layer_id="tem_layers"),
                   SoundingSetting("ves_pts", id_field="id", log_layer_id="ves_layers")])


def test_the_ids_are_what_a_profile_takes_its_heights_from(qgis_app):
    from qgis.core import QgsProject

    from groundwork_geophysics.section.context_layers import ContextGatherer
    from groundwork_geophysics.ui.context_dialog import write_settings
    project = QgsProject()
    write_settings(project, _settings())
    gatherer = ContextGatherer(project, "EPSG:25832", on_change=lambda: None)
    try:
        # the elevation model, and soundings with an elevation field with their table;
        # not soundings without one, boreholes, lines or points
        assert gatherer.height_layer_ids() == ["dem", "tem_pts", "tem_layers"]
        write_settings(project, ContextSettings())
        assert gatherer.height_layer_ids() == []
    finally:
        gatherer.close()


def test_the_plugin_hands_them_to_the_provider(qgis_app, fake_iface, store_with_model):
    from qgis.core import QgsProject

    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui.context_dialog import write_settings
    st, p, _src = store_with_model
    project = QgsProject.instance()
    write_settings(project, _settings())
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    try:
        plugin.set_store(st)
        provider = plugin.provider
        assert provider.height_layers is not None
        assert provider.height_layers() == ["dem", "tem_pts", "tem_layers"]
        assert provider.layer_exists("dem") is False          # not in the project
        assert provider._heights_maybe_missing(p.id)           # so heights may be missing
    finally:
        plugin.unload()
        project.clear()
