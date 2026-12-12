"""Station, DEM and model heights that disagree: an ERT model stored with the file's flat
heights (0 m, stations at 0 m) on a profile whose topography is a DEM 65 m higher. The model
stays at its heights without colours above it, and the line under the section says why."""
import numpy as np
import pytest


def _profile(tmp_path):
    """A 50 m profile, stations at height 0, an R2 model (z_kind elevation) 3 m deep, top 0."""
    from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations
    from groundwork_geophysics.store.gpkg_store import ProjectStore

    src = tmp_path / "f001_res.dat"
    rows = [f"{x:.2f}\t{z:.2f}\t{50.0 + x:.2f}\t{np.log10(50.0 + x):.5f}"
            for z in (-0.5, -1.5, -2.5) for x in np.arange(1.0, 50.0, 2.0)]
    src.write_text("\n".join(rows) + "\n")
    st = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    p, s = profile_from_stations("ERT A", "EPSG:25832",
                                 np.array([[0.0, 0.0, 0.0], [50.0, 0.0, 0.0]]))
    st.save_profile(p)
    st.save_station_set(s)
    mt, sha = file_fingerprint(src)
    st.save_dataset(Dataset("d1", p.id, s.id, "ert_model", str(src), mt, sha, "r2_res_dat",
                            {"z_kind": "elevation"}, {}, name="ERT A model"))
    return st, p


def _provider(st, dem_z, tolerance=1.0):
    """The DEM rises from ``dem_z`` at s = 0 to ``dem_z`` + 0.5 m at s = 50."""
    from groundwork_geophysics.core.context import ContextItems
    from groundwork_geophysics.section.data import SectionDataProvider

    s = np.linspace(0.0, 50.0, 11)
    prov = SectionDataProvider(st)
    prov.context_source = lambda profile: ContextItems(dem=(s, dem_z + 0.01 * s),
                                                       dem_tolerance=tolerance)
    return prov


def test_a_model_far_below_the_dem_keeps_its_heights_and_the_panel_says_why(qgis_app,
                                                                              tmp_path):
    from groundwork_geophysics.core.numbers import fmt_trim
    from groundwork_geophysics.section.data import MODEL_OWN_HEIGHTS, STATIONS_OFF_DEM
    from groundwork_geophysics.section.display_render import build_drawing

    st, p = _profile(tmp_path)
    prov = _provider(st, 65.0)
    prov.set_topography_source(p.id, "dem")
    [layer] = prov.layers(p.id)
    assert layer.error is None
    assert layer.mesh.bounds()[3] == pytest.approx(0.0)              # stays at its heights
    layer.style.mode = "smooth"
    drawing = build_drawing(layer, prov.topography(p.id))
    assert drawing.field is not None
    _image, rect = drawing.field
    assert max(rect.top(), rect.bottom()) < 0.5                     # nothing up to the DEM
    assert prov.height_notes(p.id) == [
        STATIONS_OFF_DEM.format(x=fmt_trim(65.5), tol="1"),
        MODEL_OWN_HEIGHTS.format(name="ERT A model")]


def test_heights_that_agree_say_nothing(qgis_app, tmp_path):
    st, p = _profile(tmp_path)
    prov = _provider(st, 0.3)                                       # within 1 m of the stations
    prov.set_topography_source(p.id, "dem")
    prov.layers(p.id)
    assert prov.height_notes(p.id) == []


def test_on_its_stations_the_model_meets_the_ground_and_only_the_stations_are_said(
        qgis_app, tmp_path):
    from groundwork_geophysics.core.numbers import fmt_trim
    from groundwork_geophysics.section.data import STATIONS_OFF_DEM

    st, p = _profile(tmp_path)
    far = _provider(st, 65.0)
    far.set_topography_source(p.id, "stations")                     # the stations' own ground
    far.layers(p.id)
    assert far.height_notes(p.id) == [STATIONS_OFF_DEM.format(x=fmt_trim(65.5), tol="1")]


def test_the_stations_note_follows_the_tolerance(qgis_app, tmp_path):
    from groundwork_geophysics.core.numbers import fmt_trim
    from groundwork_geophysics.section.data import STATIONS_OFF_DEM

    st, p = _profile(tmp_path)
    prov = _provider(st, 0.3, tolerance=0.25)
    prov.set_topography_source(p.id, "dem")
    prov.layers(p.id)
    # the model meets this ground (0.3 .. 0.8 m over its 1 m top cells): only the stations
    assert prov.height_notes(p.id) == [STATIONS_OFF_DEM.format(x=fmt_trim(0.8),
                                                               tol=fmt_trim(0.25))]
