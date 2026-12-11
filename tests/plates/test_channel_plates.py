"""A plate's frame that shows one channel of an array radar says which one, and how far it
ran beside the line, in its provenance line (as the channel's row in the section says it)."""
import pytest

from swath_store import make_ids_swath, make_swath


@pytest.fixture
def env(qgis_app, tmp_path):
    from qgis.core import QgsProject

    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.plates.items import register_items, set_context_provider
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.project_actions import use_store
    prj = QgsProject.instance()
    prj.clear()
    made = {}

    def make(ids: bool = False):
        st, p = (make_ids_swath if ids else make_swath)(tmp_path)
        use_store(st, prj)
        prov = SectionDataProvider(st)
        prov.context_source = lambda profile: ContextItems()
        register_items()
        set_context_provider(prov)
        made["store"] = st
        return st, p, prov, prj

    yield make
    from groundwork_geophysics.plates.sources import detach_frame_items, unregister_frame_sources
    detach_frame_items(prj)
    unregister_frame_sources()
    set_context_provider(None)
    prj.removeAllMapLayers()
    prj.clear()


def _plate(p, ids):
    from groundwork_geophysics.core.plates import FrameLook, FrameSpec, ModelLook, PlateSpec
    return PlateSpec("pl1", "1", "Swath", "A3_landscape",
                     [FrameSpec("f0", p.id, FrameLook([ModelLook(i) for i in ids]))])


def _provenance(layout) -> str:
    return layout.itemById("wb_provenance_1").text()


def test_frame_names_its_channel_and_distance(env):
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = env()
    layout = create_or_update_plate(prj, st, prov, _plate(p, ["c4"]))
    head = _provenance(layout).splitlines()[0]
    assert "Channel 2 of 5 · +0.12 m beside the line" in head


def test_frame_names_the_number_its_file_states(env):
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = env(ids=True)
    layout = create_or_update_plate(prj, st, prov, _plate(p, ["c2"]))
    assert "Channel 2 of 5" in _provenance(layout).splitlines()[0]


def test_frame_keeps_its_channel_when_the_panel_steps(env):
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = env()
    spec = _plate(p, ["c4"])
    create_or_update_plate(prj, st, prov, spec)
    prov.set_shown_channel(p.id, "c1")
    layout = create_or_update_plate(prj, st, prov, spec)
    assert "Channel 2 of 5" in _provenance(layout).splitlines()[0]


def test_edited_provenance_line_is_kept(env):
    from groundwork_geophysics.plates.build import create_or_update_plate
    st, p, prov, prj = env()
    spec = _plate(p, ["c4"])
    layout = create_or_update_plate(prj, st, prov, spec)
    layout.itemById("wb_provenance_1").setText("my own words")
    layout = create_or_update_plate(prj, st, prov, spec)
    assert _provenance(layout) == "my own words"


def test_no_channel_text_without_a_swath(env):
    from groundwork_geophysics.plates.build import channel_texts
    st, p, prov, prj = env()
    assert channel_texts(prov, "nowhere", []) == {}
