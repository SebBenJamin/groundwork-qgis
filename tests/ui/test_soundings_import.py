"""Import Soundings…: reading the files, positions from the files or a point layer, the
Groundwork tables added to the project with a resistivity style, the Context Layers entry,
a profile per line, and the dialog (which never shows to the user here)."""
import numpy as np
import pytest

from tests.sounding_files import ipi2win_res, workbench_csv, workbench_xyz


def _plan(files, **kw):
    from groundwork_geophysics.ui.soundings_import import ImportPlan
    base = dict(files=list(files), reader=None, reader_options={}, method="tem",
                positions="file", file_crs="", position_layer_id="", position_name_field="",
                position_elevation_field="", matches={}, elevation="file", append_to=None,
                profiles_per_line=False)
    base.update(kw)
    return ImportPlan(**base)


#: the import's last sentence in a project without a profile (polish 2, item 5)
NOWHERE = "The soundings are on the map; they show on any profile drawn within 40 m of them."


def _names(project):
    return sorted(layer.name() for layer in project.mapLayers().values())


def _settings(buffer=40.0):
    from groundwork_geophysics.core.context_settings import ContextSettings
    return ContextSettings(buffer=buffer)


def test_a_workbench_file_becomes_two_layers_and_an_entry(project_store, tmp_path):
    from qgis.core import QgsGraduatedSymbolRenderer

    from groundwork_geophysics.core.context_settings import SoundingSetting
    from groundwork_geophysics.section.borehole_style import load_renderer
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    path = workbench_xyz(tmp_path / "survey.xyz", n_soundings=3, n_layers=4)
    before = set(_names(prj))
    settings = _settings(40.0)
    result = run_import(_plan([path]), st, prj, settings)

    assert set(_names(prj)) - before == {"TEM soundings", "TEM sounding layers"}
    points = next(lyr for lyr in prj.mapLayers().values() if lyr.name() == "TEM soundings")
    table = next(lyr for lyr in prj.mapLayers().values() if lyr.name() == "TEM sounding layers")
    assert result.setting == SoundingSetting(
        points.id(), id_field="id", name_field="name", elevation_field="elevation",
        doi_field="doi", residual_field="residual", log_layer_id=table.id(), log_id_field="id",
        top_field="top", bottom_field="bottom", value_field="resistivity", method="tem",
        distance=40.0)
    assert settings.soundings == [result.setting] and result.entry == 0
    assert result.imported == 3 and result.left_out == [] and result.profiles == []
    assert result.message == "3 soundings on 1 line imported. " + NOWHERE
    assert points.featureCount() == 3 and table.featureCount() == 12
    assert points.crs().authid() == "EPSG:25832"           # moved into the store's CRS
    # beside the plugin's other layers (where "LAS curves" goes)
    group = prj.layerTreeRoot().findGroup("Groundwork")
    assert group is not None and group.findLayer(points.id()) is not None

    renderer = load_renderer(prj, table.id())
    assert isinstance(renderer, QgsGraduatedSymbolRenderer)
    assert renderer.classAttribute() == "resistivity"
    # 10–42 ohm.m: quarter decades over 10–56, the first and last class open-ended
    bounds = [(r.lowerValue(), r.upperValue()) for r in renderer.ranges()]
    assert len(bounds) == 3
    assert bounds[0][0] == 0.0 and bounds[-1][1] >= 1e9
    assert bounds[1] == (pytest.approx(10 ** 1.25), pytest.approx(10 ** 1.5))
    assert [r.label() for r in renderer.ranges()][0] == "< 18 Ω·m"
    colours = {r.symbol().color().name() for r in renderer.ranges()}
    assert len(colours) == 3                                 # the ramp, not one colour


def test_the_style_uses_the_sections_resistivity_ramp(project_store, tmp_path):
    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.section.borehole_style import load_renderer
    from groundwork_geophysics.section.ramps import ramp_for_cmap
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    result = run_import(_plan([workbench_xyz(tmp_path / "s.xyz")]), st, prj, _settings())
    ranges = load_renderer(prj, result.setting.log_layer_id).ranges()
    ramp = ramp_for_cmap(ColorScale().cmap)
    assert ranges[0].symbol().color().name() == ramp.color(0.0).name()
    assert ranges[-1].symbol().color().name() == ramp.color(1.0).name()


def test_one_outlier_does_not_pale_the_default_classes():
    from groundwork_geophysics.ui.soundings_import import default_class_breaks
    values = [20.0, 30.0, 40.0, 50.0, 60.0] * 20 + [100000.0]
    breaks = default_class_breaks(values)
    assert breaks[0] == 0.0 and breaks[-1] >= 1e9
    assert breaks[-2] < 100.0                               # the outlier takes the end colour


def test_an_append_renews_only_the_imports_own_style(project_store, tmp_path):
    from groundwork_geophysics.section.borehole_style import load_renderer, save_renderer
    from groundwork_geophysics.ui.soundings_import import has_default_style, run_import
    st, prj = project_store
    settings = _settings()
    first = run_import(_plan([workbench_xyz(tmp_path / "a.xyz", n_layers=2)]), st, prj, settings)
    table = first.setting.log_layer_id
    before = len(load_renderer(prj, table).ranges())
    assert has_default_style(prj, table)
    run_import(_plan([workbench_xyz(tmp_path / "b.xyz", n_layers=12)], append_to=0), st, prj,
               settings)
    assert len(load_renderer(prj, table).ranges()) > before    # made again over the new values
    mine = load_renderer(prj, table)
    mine.deleteClass(0)
    save_renderer(prj, table, mine)                            # the user changed it
    assert not has_default_style(prj, table)
    kept = len(mine.ranges())
    run_import(_plan([workbench_xyz(tmp_path / "c.xyz", n_layers=3)], append_to=0), st, prj,
               settings)
    assert len(load_renderer(prj, table).ranges()) == kept


def _points(prj, rows, crs="EPSG:25832"):
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer
    layer = QgsVectorLayer(f"Point?crs={crs}&field=site:string&field=z:double", "Sites",
                           "memory")
    feats = []
    for name, x, y, z in rows:
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        f.setAttributes([name, z])
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    prj.addMapLayer(layer)
    return layer


def _ves_files(tmp_path, names):
    return [ipi2win_res(tmp_path / f"{n}.res", "acueducto_", [100.0, 20.0, 300.0], [2.0, 5.0])
            for n in names]


def test_a_one_sounding_file_is_named_after_the_file(tmp_path):
    from groundwork_geophysics.ui.soundings_import import read_files
    soundings, method, crs, notes = read_files(_ves_files(tmp_path, ["SEV1", "SEV2"]), None, {})
    assert [s.name for s in soundings] == ["SEV1", "SEV2"]     # not the point name inside
    assert method == "ves" and crs == "" and notes == []


def test_files_named_alike_lose_their_shared_ending_and_match_their_points(project_store,
                                                                         tmp_path):
    from groundwork_geophysics.ui.soundings_import import propose_matches, read_all
    st, prj = project_store
    stems = ["L2-40-1_Project56_SMOOTH_inv", "L2-40-2b_Project58_SMOOTH_inv",
             "L2-40-4_Project60_SMOOTH_inv"]
    got = read_all(_ves_files(tmp_path, stems))
    names = [s.name for s in got.soundings]
    assert names == ["L2-40-1_Project56", "L2-40-2b_Project58", "L2-40-4_Project60"]
    layer = _points(prj, [("L2-40-1", 1000.0, 2000.0, 50.0), ("L2-40-2b", 1010.0, 2000.0, 51.0),
                          ("L2-40-3", 1020.0, 2000.0, 52.0)])
    ids = {f["site"]: f.id() for f in layer.getFeatures()}
    assert propose_matches(names, layer, "site") == {
        "L2-40-1_Project56": ids["L2-40-1"], "L2-40-2b_Project58": ids["L2-40-2b"],
        "L2-40-4_Project60": None}


def test_points_of_one_name_are_told_apart_by_their_coordinates(project_store, tmp_path,
                                                                make_dialog):
    from groundwork_geophysics.ui.soundings_import_dialog import AMBIGUOUS, point_text
    st, prj = project_store
    layer = _points(prj, [("SEV 4", 640185.4, 5650035.2, 50.0), ("SEV 4", 640190.0, 5650040.0,
                                                                  51.0)])
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["SEV4"]))
    dlg.layer_combo.setLayer(layer)
    dlg.name_combo.setField("site")
    assert dlg.match_status(0) == AMBIGUOUS
    assert dlg.point_choices()[1:] == ["SEV 4 – 640185 / 5650035", "SEV 4 – 640190 / 5650040"]
    assert point_text("A", None) == "A – no position"


def test_a_file_with_several_soundings_keeps_their_names(tmp_path):
    from groundwork_geophysics.ui.soundings_import import read_files
    path = workbench_xyz(tmp_path / "s.xyz", header="spia", names=["P1", "P2", "P3"])
    soundings, method, crs, _notes = read_files([path], None, {})
    assert [s.name for s in soundings] == ["P1", "P2", "P3"]
    assert method == "tem" and crs == "EPSG:32632"


def test_positions_from_a_layer_leave_out_the_unmatched_and_the_ambiguous(project_store,
                                                                          tmp_path):
    from groundwork_geophysics.ui.soundings_import import propose_matches, run_import
    st, prj = project_store
    files = _ves_files(tmp_path, ["A", "B", "C", "D"])
    layer = _points(prj, [("A", 1000.0, 2000.0, 50.0), ("b", 1010.0, 2000.0, 51.0),
                          ("C", 1020.0, 2000.0, 52.0), ("c ", 1030.0, 2000.0, 53.0)])
    ids = {f["site"]: f.id() for f in layer.getFeatures()}
    matches = propose_matches(["A", "B", "C", "D"], layer, "site")
    assert matches == {"A": ids["A"], "B": ids["b"], "C": None, "D": None}
    plan = _plan(files, method="ves", positions="layer", position_layer_id=layer.id(),
                 position_name_field="site", position_elevation_field="z", matches=matches,
                 elevation="layer")
    result = run_import(plan, st, prj, _settings())
    assert result.imported == 2
    assert result.left_out == [("C", "with more than one matching point"),
                               ("D", "without a matching point")]
    assert result.message == ("2 soundings imported; 2 left out: 1 with more than one matching "
                              "point (C), 1 without a matching point (D). " + NOWHERE)
    points = prj.mapLayer(result.setting.layer_id)
    assert points.name() == "VES soundings"
    got = {f["name"]: (f.geometry().asPoint().x(), f["elevation"]) for f in points.getFeatures()}
    assert got == {"A": (pytest.approx(1000.0), 50.0), "B": (pytest.approx(1010.0), 51.0)}


def test_a_corrected_match_is_used(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    layer = _points(prj, [("X", 1000.0, 2000.0, 50.0), ("Y", 1010.0, 2000.0, 51.0)])
    ids = {f["site"]: f.id() for f in layer.getFeatures()}
    plan = _plan(_ves_files(tmp_path, ["A"]), method="ves", positions="layer",
                 position_layer_id=layer.id(), position_name_field="site",
                 matches={"A": ids["Y"]}, elevation="none")
    result = run_import(plan, st, prj, _settings())
    f = next(prj.mapLayer(result.setting.layer_id).getFeatures())
    assert f.geometry().asPoint().x() == pytest.approx(1010.0) and f["elevation"] is None


def test_left_out_soundings_are_counted_by_reason(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import read_files, run_import
    st, prj = project_store
    path = workbench_xyz(tmp_path / "s.xyz", n_soundings=4, header="spia",
                         names=["V1", "V2", "V3", "V4"], dummy_rows=(2,))
    _s, _m, _c, notes = read_files([path], None, {})
    assert notes == ["V3: a resistivity is missing"]              # as the dialog lists it
    result = run_import(_plan([path]), st, prj, _settings())
    assert result.left_out == [("V3", "a resistivity is missing")]
    assert result.message == ("3 soundings on 1 line imported; 1 left out: "
                              "1 (V3): a resistivity is missing. " + NOWHERE)


def test_soundings_without_a_position_are_left_out(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    files = _ves_files(tmp_path, ["A"]) + [workbench_xyz(tmp_path / "s.xyz", n_soundings=2)]
    result = run_import(_plan(files), st, prj, _settings())
    assert result.imported == 2 and result.left_out == [("A", "without a position")]
    assert result.message == ("2 soundings on 1 line imported; 1 left out: without a position "
                              "(A). " + NOWHERE)


def test_a_file_that_cannot_be_read_is_named_and_the_others_come_in(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import read_files, run_import
    st, prj = project_store
    bad = tmp_path / "broken.xyz"
    bad.write_text("/ nothing here\n", encoding="ascii")
    good = workbench_xyz(tmp_path / "s.xyz", n_soundings=2)
    soundings, _m, _c, notes = read_files([good, bad], None, {})
    assert len(soundings) == 2 and len(notes) == 1 and notes[0].startswith("broken.xyz: ")
    result = run_import(_plan([good, bad]), st, prj, _settings())
    assert result.message.startswith("2 soundings on 1 line imported.")
    assert "1 file not read: broken.xyz" in result.message
    with pytest.raises(ValueError, match="broken.xyz"):
        read_files([bad], None, {})


def test_files_in_two_coordinate_systems_are_refused(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import read_files, run_import
    st, prj = project_store
    files = [workbench_xyz(tmp_path / "a.xyz", epsg=32632),
             workbench_xyz(tmp_path / "b.xyz", epsg=32633)]
    with pytest.raises(ValueError) as err:
        read_files(files, None, {})
    assert str(err.value) == "The files use different coordinate systems; import them separately."
    with pytest.raises(ValueError):
        run_import(_plan(files), st, prj, _settings())
    assert not any(lyr.name().startswith("TEM") for lyr in prj.mapLayers().values())


def test_a_file_without_a_crs_takes_the_chosen_one(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    path = workbench_csv(tmp_path / "s.csv", n_soundings=2)
    result = run_import(_plan([path], file_crs="EPSG:25832"), st, prj, _settings())
    f = next(prj.mapLayer(result.setting.layer_id).getFeatures())
    assert f.geometry().asPoint().x() == pytest.approx(500000.0)
    with pytest.raises(ValueError, match="coordinate system"):
        run_import(_plan([path]), st, prj, _settings())


def test_appending_keeps_one_entry_and_adds_rows(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    settings = _settings()
    first = run_import(_plan([workbench_xyz(tmp_path / "a.xyz", n_soundings=3)]), st, prj,
                       settings)
    layers = len(prj.mapLayers())
    second = run_import(_plan([workbench_xyz(tmp_path / "b.xyz", n_soundings=2, n_layers=4,
                                             x0=500100.0)], append_to=0), st, prj, settings)
    assert len(settings.soundings) == 1 and second.entry == 0
    assert second.setting == first.setting
    assert len(prj.mapLayers()) == layers                   # no new layers
    points = prj.mapLayer(first.setting.layer_id)
    assert points.featureCount() == 5
    ids = [f["id"] for f in points.getFeatures()]
    assert len(set(ids)) == 5                               # repeated names made unique
    assert prj.mapLayer(first.setting.log_layer_id).featureCount() == 20


def test_append_targets_offered_are_store_tables_of_the_method(project_store, tmp_path):
    from qgis.core import QgsVectorLayer

    from groundwork_geophysics.core.context_settings import SoundingSetting
    from groundwork_geophysics.ui.soundings_import import append_targets, run_import
    st, prj = project_store
    settings = _settings()
    run_import(_plan([workbench_xyz(tmp_path / "a.xyz")]), st, prj, settings)
    own = QgsVectorLayer("Point?crs=EPSG:25832&field=id:string", "My soundings", "memory")
    prj.addMapLayer(own)
    settings.soundings.append(SoundingSetting(own.id(), "id", method="tem"))
    assert append_targets(settings.soundings, st, prj, "tem") == [0]   # never the user's own
    assert append_targets(settings.soundings, st, prj, "ves") == []


def test_a_profile_for_each_line(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    before = len(st.profiles())
    path = workbench_xyz(tmp_path / "s.xyz", n_soundings=3)
    result = run_import(_plan([path], profiles_per_line=True), st, prj, _settings())
    assert result.profiles == ["TEM line 100"]
    profiles = st.profiles()
    assert len(profiles) == before + 1
    made = next(p for p in profiles if p.name == "TEM line 100")
    (sset,) = st.station_sets(made.id)
    assert sset.method == "tem"
    assert np.allclose(sset.xyz[:, 2], [70.0, 70.1, 70.2])  # the soundings' elevations
    other = workbench_xyz(tmp_path / "t.xyz", n_soundings=3, x0=501000.0)
    again = run_import(_plan([other], profiles_per_line=True), st, prj, _settings())
    assert again.profiles == ["TEM line 100 (2)"]           # never two of one name


def test_no_profile_when_not_asked(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    before = len(st.profiles())
    run_import(_plan([workbench_xyz(tmp_path / "s.xyz")]), st, prj, _settings())
    assert len(st.profiles()) == before


def test_profiles_for_lines_in_file_order():
    from groundwork_geophysics.core.soundings import Sounding
    from groundwork_geophysics.ui.soundings_import import profiles_for_lines
    tops, values = np.array([0.0, 2.0]), np.array([10.0, 20.0])
    soundings = [Sounding(n, tops, values, line=line)
                 for n, line in (("a", "1"), ("b", "2"), ("c", "1"), ("d", "2"), ("e", "3"),
                                 ("f", ""), ("g", ""))]
    xy = [(0, 0), (0, 10), (5, 0), (5, 10), (9, 9), (1, 1), (2, 2)]
    elevations = [10.0, 11.0, 12.0, None, 13.0, 14.0, 15.0]
    made = profiles_for_lines(soundings, xy, elevations, "ves", "EPSG:25832")
    assert [p.name for p, _s in made] == ["VES line 1", "VES line 2"]
    (p1, s1), (p2, s2) = made
    assert s1.method == "ves" and s1.names == ["a", "c"]
    assert np.allclose(p1.xy, [[0, 0], [5, 0]])
    assert s1.xyz[0, 2] == 10.0 and np.isnan(s2.xyz[1, 2])


def test_a_line_from_soundings_in_any_order_runs_straight_along_them():
    from groundwork_geophysics.core.soundings import Sounding
    from groundwork_geophysics.ui.soundings_import import profiles_for_lines
    tops, values = np.array([0.0, 2.0]), np.array([10.0, 20.0])
    rng = np.random.default_rng(1)
    along = np.array([0.0, 300.0, 100.0, 600.0, 200.0, 500.0, 400.0, 700.0])   # files in any order
    xy = [(1000.0 + a, 2000.0 + 0.5 * a + w) for a, w in zip(along, rng.uniform(-0.4, 0.4, 8))]
    soundings = [Sounding(f"S{i}", tops, values, line="4") for i in range(8)]
    ((profile, sset),) = profiles_for_lines(soundings, xy, [None] * 8, "tem", "EPSG:25832", 25.0)
    assert len(profile.xy) == 2                              # wobbles under 1 m: straight
    assert profile.chainage.length == pytest.approx(np.hypot(700.0, 350.0), abs=1.0)
    assert sset.names == ["S0", "S2", "S4", "S1", "S6", "S5", "S3", "S7"]
    assert np.all(np.diff(sset.chainage) > 0) and np.all(np.abs(sset.offset) <= 1.0)
    # a bend beyond the tolerance stays; a search distance below 1 m keeps them closer
    bent = [(0.0, 0.0), (100.0, 0.0), (200.0, 30.0), (300.0, 60.0)]
    ((p2, _s),) = profiles_for_lines(soundings[:4], bent, [None] * 4, "tem", "EPSG:25832")
    assert len(p2.xy) == 3


def test_doubles_and_soundings_already_imported_are_left_out(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    settings = _settings()
    xyz = workbench_xyz(tmp_path / "s.xyz", n_soundings=3)
    twin = workbench_csv(tmp_path / "s.csv", n_soundings=3)
    rounded = []                                   # the twin keeps three digits, as programs do
    for i, line in enumerate(twin.read_text(encoding="ascii").splitlines()):
        cells = line.split(",")
        if i:
            cells = [f"{float(c):.3g}" if "E" in c else c for c in cells]
        rounded.append(",".join(cells))
    twin.write_text("\n".join(rounded) + "\n", encoding="ascii")
    # only nearly the same: imported unless asked to leave them out (the default leaves out
    # exact repeats only, as the dialog does)
    assert run_import(_plan([xyz, twin]), st, prj, _settings()).imported == 6
    first = run_import(_plan([xyz, twin], leave_out_twice=True), st, prj, settings)
    assert first.imported == 3
    assert first.message == ("3 soundings on 1 line imported; 3 left out: the same sounding "
                             "twice (Station1, Station2, Station3). " + NOWHERE)
    layers = len(prj.mapLayers())
    again = run_import(_plan([xyz], profiles_per_line=True), st, prj, settings)
    assert again.setting is None and again.imported == 0 and len(settings.soundings) == 1
    assert again.message == ("No sounding imported; 3 left out: already imported (100/1, "
                             "100/2, 100/3). No set, layer or profile was made.")
    assert len(prj.mapLayers()) == layers and st.profiles() == []
    added = run_import(_plan([xyz, workbench_xyz(tmp_path / "t.xyz", n_soundings=1,
                                                  x0=600000.0)], append_to=0), st, prj, settings)
    assert added.imported == 1 and prj.mapLayer(first.setting.layer_id).featureCount() == 4


def test_the_result_says_how_many_reach_a_profile(project_store, tmp_path):
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.ui.soundings_import import reach_words, run_import
    st, prj = project_store
    # the store is in EPSG:25832, the file in EPSG:32632 (the same zone 32 metres)
    st.save_profile(profile_from_polyline("ERT01", "EPSG:25832",
                                          np.array([[500000.0, 6199992.0], [500005.0, 6199992.0]])))
    result = run_import(_plan([workbench_xyz(tmp_path / "s.xyz", n_soundings=3)]), st, prj,
                        _settings(buffer=10.0))
    assert "1 of 3 lie within 10 m of a profile." in result.message
    assert reach_words(np.array([8.0, 9.0]), 5.0) == (
        "None of them lies within 5 m of a profile: raise “Search distance for these "
        "soundings” in Context Layers › Soundings.")
    assert reach_words(np.array([1.0]), 5.0) == "" and reach_words(None, 5.0) == ""


def test_the_readers_notes_and_lines_without_a_profile_are_in_the_result(project_store,
                                                                         tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    path = workbench_xyz(tmp_path / "s.xyz", n_soundings=1, quantity="sigma")
    result = run_import(_plan([path], profiles_per_line=True), st, prj, _settings())
    assert result.message == ("1 sounding on 1 line imported. Conductivity (mS/m) was "
                              "converted to resistivity. 1 line with a single sounding got no "
                              "profile. " + NOWHERE)


def test_a_profile_that_fails_part_way_says_which(project_store, tmp_path, monkeypatch):
    from groundwork_geophysics.core.soundings import Sounding
    from groundwork_geophysics.ui import soundings_import
    st, prj = project_store
    calls = []
    real = st.save_import

    def save(profile, sset, dataset):
        calls.append(profile.name)
        if len(calls) == 2:
            raise OSError("the disk is full")
        return real(profile, sset, dataset)
    monkeypatch.setattr(st, "save_import", save)

    def save_all(*_a, **_k):                    # the one transaction for all fails as well
        raise OSError("the disk is full")
    monkeypatch.setattr(st, "save_imports", save_all)
    tops, values = np.array([0.0, 2.0]), np.array([10.0, 20.0])
    soundings = [Sounding(str(i), tops, values, line=str(i // 2)) for i in range(6)]
    xy = [(500000.0 + 10 * i, 6200000.0 + 100 * (i // 2)) for i in range(6)]
    names, failed = soundings_import._make_profiles(st, prj, soundings, xy, [None] * 6, "tem",
                                                    25.0)
    assert names == ["TEM line 0"]
    assert failed == ("No profile was made for TEM line 1 and the lines after it: the disk is "
                      "full.")


def test_positions_that_do_not_fit_the_coordinate_system_are_refused(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import position_problem, run_import
    st, prj = project_store
    path = workbench_csv(tmp_path / "s.csv", n_soundings=2)        # UTM metres, no CRS
    with pytest.raises(ValueError, match="not longitude and latitude in degrees"):
        run_import(_plan([path], file_crs="EPSG:4326"), st, prj, _settings())
    assert "look like longitude and latitude" in position_problem([(9.1, 50.2), (9.2, 50.3)],
                                                                  _crs("EPSG:25832"))
    assert position_problem([(500000.0, 6200000.0)], _crs("EPSG:25832")) is None


def test_the_line_count_is_said(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import import_message
    assert import_message(212, 4, [], []) == "212 soundings on 4 lines imported."
    assert import_message(1, 0, [], []) == "1 sounding imported."
    assert import_message(30, 0, [("a", "without a position"), ("b", "without a position"),
                                  ("VES 7", "a resistivity is zero or negative")], []) == (
        "30 soundings imported; 3 left out: 2 without a position (a, b), "
        "1 (VES 7): a resistivity is zero or negative.")


# -- the dialog -------------------------------------------------------------------------------
@pytest.fixture
def make_dialog(qgis_app):
    from groundwork_geophysics.ui.soundings_import_dialog import SoundingsImportDialog
    made = []

    def make(project, store, files, entries=()):
        dlg = SoundingsImportDialog(project, store, list(files), list(entries))
        made.append(dlg)
        return dlg

    yield make
    for dlg in made:
        dlg.deleteLater()
    qgis_app.processEvents()


def test_ok_waits_for_a_method(project_store, tmp_path, make_dialog):
    from groundwork_geophysics.ui.soundings_import_dialog import NO_METHOD_TIP
    st, prj = project_store
    dlg = make_dialog(prj, st, [workbench_csv(tmp_path / "s.csv")])   # says no method
    dlg.crs_widget.setCrs(_crs("EPSG:25832"))
    assert dlg.method_combo.currentData() == ""
    assert not dlg.ok_button.isEnabled() and dlg.ok_button.toolTip() == NO_METHOD_TIP
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("tem"))
    assert dlg.ok_button.isEnabled()


def _crs(authid):
    from qgis.core import QgsCoordinateReferenceSystem
    return QgsCoordinateReferenceSystem(authid)


def test_the_method_comes_from_the_file_and_the_format_is_named(project_store, tmp_path,
                                                                 make_dialog):
    st, prj = project_store
    dlg = make_dialog(prj, st, [workbench_xyz(tmp_path / "s.xyz")])
    assert dlg.method_combo.currentData() == "tem" and dlg.ok_button.isEnabled()
    assert "Aarhus Workbench / SPIA model" in dlg.file_list.item(0).text()
    assert dlg.from_files.isChecked() and "EPSG:32632" in dlg.file_crs_label.text()
    assert not dlg.crs_widget.isVisibleTo(dlg)
    assert dlg.lines_check.isVisibleTo(dlg) and not dlg.lines_check.isChecked()
    plan = dlg.plan()
    assert plan.method == "tem" and plan.positions == "file" and plan.file_crs == "EPSG:32632"
    assert plan.profiles_per_line is False and plan.append_to is None


def test_no_line_numbers_no_profile_tick(project_store, tmp_path, make_dialog):
    st, prj = project_store
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["A"]))
    assert not dlg.lines_check.isVisibleTo(dlg)


def test_positions_from_a_layer_in_the_dialog(project_store, tmp_path, make_dialog):
    from groundwork_geophysics.ui.soundings_import_dialog import NO_POSITION_TIP
    st, prj = project_store
    layer = _points(prj, [("A", 1000.0, 2000.0, 50.0), ("B", 1010.0, 2000.0, 51.0)])
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["A", "B", "Z"]))
    assert not dlg.from_files.isEnabled() and dlg.from_layer.isChecked()   # no coordinates
    assert dlg.method_combo.currentData() == "ves"
    dlg.layer_combo.setLayer(layer)
    dlg.name_combo.setField("site")
    assert dlg.match_status(0) == "Matched" and dlg.match_status(2) == "No point: left out"
    assert dlg.ok_button.isEnabled()
    dlg.set_match(2, next(f.id() for f in layer.getFeatures() if f["site"] == "B"))
    assert dlg.match_status(2) == "Matched"
    plan = dlg.plan()
    assert plan.positions == "layer" and plan.position_layer_id == layer.id()
    assert plan.position_name_field == "site" and set(plan.matches) == {"A", "B", "Z"}
    for row in range(3):
        dlg.set_match(row, None)
    assert not dlg.ok_button.isEnabled() and dlg.ok_button.toolTip() == NO_POSITION_TIP


def test_left_out_soundings_are_listed_before_ok(project_store, tmp_path, make_dialog):
    st, prj = project_store
    path = workbench_xyz(tmp_path / "s.xyz", n_soundings=4, header="spia",
                         names=["V1", "V2", "V3", "V4"], dummy_rows=(2,))
    dlg = make_dialog(prj, st, [path])
    assert "V3: a resistivity is missing" in dlg.notes.toPlainText()


def test_add_to_offers_entries_of_the_same_method(project_store, tmp_path, make_dialog):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    settings = _settings()
    run_import(_plan([workbench_xyz(tmp_path / "a.xyz")]), st, prj, settings)
    dlg = make_dialog(prj, st, [workbench_xyz(tmp_path / "b.xyz")], settings.soundings)
    assert [dlg.add_to_combo.itemData(i) for i in range(dlg.add_to_combo.count())] == [None, 0]
    dlg.add_to_combo.setCurrentIndex(1)
    assert dlg.plan().append_to == 0


@pytest.mark.parametrize("width,height", [(1366, 768), (1280, 690)])
def test_the_dialog_fits_a_laptop(project_store, tmp_path, make_dialog, width, height):
    from qgis.PyQt.QtCore import QRect
    st, prj = project_store
    _points(prj, [("A", 1000.0, 2000.0, 50.0)])
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["A", "B"]))
    dlg.fit_screen(QRect(0, 0, width, height - 40))       # minus the taskbar
    assert dlg.height() <= 580 and dlg.minimumSizeHint().height() <= 580
    assert dlg.width() <= min(1000, width) and dlg.minimumSizeHint().width() <= width


# -- Add Data says where soundings go -----------------------------------------------------------
def test_add_data_points_a_sounding_file_to_the_import(qgis_app, fake_iface, project_store,
                                                       tmp_path):
    from groundwork_geophysics.ui.add_data_dialog import SOUNDINGS_HINT, AddDataDialog
    st, prj = project_store
    assert SOUNDINGS_HINT == ("This file holds soundings. Import it under Groundwork › "
                              "Context Layers… › Soundings › Import Soundings…")
    dlg = AddDataDialog(fake_iface, st, None, project=prj)
    try:
        for path in (workbench_xyz(tmp_path / "s.xyz"), _ves_files(tmp_path, ["A"])[0]):
            dlg.set_file(path)
            assert dlg.summary_label.text() == SOUNDINGS_HINT
            assert not dlg.add_button.isEnabled()
    finally:
        dlg.close()
        dlg.deleteLater()


def test_hig_rules_in_the_import_dialogs(project_store, tmp_path, make_dialog):
    from groundwork_geophysics.ui.soundings_import_dialog import SoundingColumnsDialog
    from tests.sounding_files import layer_table
    from tests.ui.test_hig_strings import collect, problems
    st, prj = project_store
    _points(prj, [("A", 1000.0, 2000.0, 50.0)])
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["A"]) + [workbench_xyz(tmp_path / "s.xyz")])
    assert not problems(collect(dlg), "Import soundings")
    path = layer_table(tmp_path / "t.csv", [([10.0, 20.0], [2.0])], names=["S1"])
    columns = SoundingColumnsDialog(path)
    try:
        assert columns.options()["value"] == "Res" and columns.options()["id"] == "Station"
        assert not problems(collect(columns), "Assign columns")
    finally:
        columns.deleteLater()


def test_a_table_file_is_imported_once_its_columns_are_assigned(project_store, tmp_path,
                                                                make_dialog):
    from groundwork_geophysics.ui.soundings_import import TABLE_WORDS
    from groundwork_geophysics.ui.soundings_import_dialog import SoundingColumnsDialog
    from tests.sounding_files import layer_table
    st, prj = project_store
    path = layer_table(tmp_path / "t.csv", [([10.0, 20.0], [2.0]), ([30.0, 40.0], [3.0])],
                       names=["S1", "S2"])
    dlg = make_dialog(prj, st, [path])
    assert TABLE_WORDS in dlg.file_list.item(0).text() and dlg.assign_button.isEnabled()
    assert not dlg.ok_button.isEnabled()
    dlg.table_options = SoundingColumnsDialog(path).options()
    dlg._reread()
    assert "Table of sounding layers" in dlg.file_list.item(0).text()
    assert dlg.read is not None and [s.name for s in dlg.read.soundings] == ["S1", "S2"]


def test_appending_to_a_set_in_a_third_crs(project_store, tmp_path):
    """The entry's tables are in EPSG:32632, the store in EPSG:25832, the file in
    EPSG:32633: the added sounding lands in the tables' CRS."""
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY,
                           QgsVectorLayer)

    from groundwork_geophysics.core.context_settings import SoundingSetting
    from groundwork_geophysics.core.soundings import Sounding
    from groundwork_geophysics.store.soundings_table import write_soundings
    from groundwork_geophysics.ui.soundings_import import _gdal_errors, run_import
    st, prj = project_store
    with _gdal_errors():
        p, t, _ids = write_soundings(st.path, [Sounding("X", [0.0], [10.0])],
                                     [(400000.0, 6100000.0)], [None], "tem", "EPSG:32632")
    points = QgsVectorLayer(f"{st.path}|layername={p}", "Old soundings", "ogr")
    table = QgsVectorLayer(f"{st.path}|layername={t}", "Old sounding layers", "ogr")
    for layer in (points, table):
        prj.addMapLayer(layer)
    assert points.crs().authid() == "EPSG:32632"
    settings = _settings()
    settings.soundings.append(SoundingSetting(points.id(), "id", log_layer_id=table.id(),
                                              method="tem"))
    path = workbench_xyz(tmp_path / "b.xyz", n_soundings=1, epsg=32633)
    result = run_import(_plan([path], append_to=0), st, prj, settings)
    assert result.entry == 0 and len(settings.soundings) == 1 and points.featureCount() == 2
    ct = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32633"),
                                QgsCoordinateReferenceSystem("EPSG:32632"), prj)
    want = ct.transform(QgsPointXY(500000.0, 6200000.0))
    got = next(f.geometry().asPoint() for f in points.getFeatures() if f["name"] != "X")
    assert got.x() == pytest.approx(want.x(), abs=0.01)
    assert got.y() == pytest.approx(want.y(), abs=0.01)
    assert abs(got.x() - 500000.0) > 1000                    # really moved


def test_a_crs_that_cannot_be_written_is_said_plainly(project_store, tmp_path, monkeypatch):
    from groundwork_geophysics.ui import soundings_import
    st, prj = project_store
    monkeypatch.setattr(soundings_import, "_gdal_crs", lambda crs: "USER:100000")
    with pytest.raises(ValueError) as err:
        soundings_import.run_import(_plan([workbench_xyz(tmp_path / "s.xyz")]), st, prj,
                                    _settings())
    assert "choose a coordinate system with an EPSG code" in str(err.value)
    assert "GDAL" not in str(err.value)


def test_a_failure_after_writing_still_makes_the_entry(project_store, tmp_path, monkeypatch):
    from groundwork_geophysics.ui import soundings_import
    st, prj = project_store

    def no_style(*_a, **_k):
        raise RuntimeError("no style today")

    def no_profiles(*_a, **_k):
        raise ValueError("the line has no length")
    monkeypatch.setattr(soundings_import, "default_sounding_style", no_style)
    monkeypatch.setattr(soundings_import, "profiles_for_lines", no_profiles)
    settings = _settings()
    result = soundings_import.run_import(
        _plan([workbench_xyz(tmp_path / "s.xyz")], profiles_per_line=True), st, prj, settings)
    assert settings.soundings == [result.setting] and result.imported == 3
    assert result.message == ("3 soundings on 1 line imported. No style was made for the "
                              "layers (no style today). No profile was made for the lines: "
                              "the line has no length. " + NOWHERE)


def test_disabled_elevation_choices_say_why(project_store, tmp_path, make_dialog):
    from qgis.PyQt.QtCore import Qt

    from groundwork_geophysics.ui.soundings_import_dialog import (NO_FILE_HEIGHTS_TIP,
                                                                  NO_LAYER_HEIGHTS_TIP)
    st, prj = project_store
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["A"]))
    combo = dlg.elevation_combo
    assert combo.itemData(0, Qt.ItemDataRole.ToolTipRole) == NO_FILE_HEIGHTS_TIP
    assert combo.itemData(1, Qt.ItemDataRole.ToolTipRole) == NO_LAYER_HEIGHTS_TIP


# -- the dialog says what will happen ---------------------------------------------------------
def test_positions_that_do_not_fit_are_refused_in_the_dialog(project_store, tmp_path,
                                                            make_dialog):
    st, prj = project_store
    dlg = make_dialog(prj, st, [workbench_csv(tmp_path / "s.csv", n_soundings=2)])
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("tem"))
    dlg.crs_widget.setCrs(_crs("EPSG:4326"))                # UTM metres taken for degrees
    assert not dlg.ok_button.isEnabled()
    assert "not longitude and latitude in degrees" in dlg.ok_button.toolTip()
    assert dlg.where_label.isVisibleTo(dlg) and dlg.where_text == dlg.ok_button.toolTip()
    dlg.crs_widget.setCrs(_crs("EPSG:32632"))
    assert dlg.ok_button.isEnabled() and not dlg.where_label.isVisibleTo(dlg)


def test_soundings_far_from_every_profile_are_said(project_store, tmp_path, make_dialog):
    from groundwork_geophysics.core.model import profile_from_polyline
    st, prj = project_store
    st.save_profile(profile_from_polyline("ERT01", "EPSG:25832",
                                          np.array([[600000.0, 5600000.0], [600100.0, 5600000.0]])))
    dlg = make_dialog(prj, st, [workbench_csv(tmp_path / "s.csv", n_soundings=2)])
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("tem"))
    dlg.crs_widget.setCrs(_crs("EPSG:32632"))               # 600 km north of the profile
    assert dlg.where_text == ("These soundings lie about 608 km from the profiles of this "
                              "project.")
    assert dlg.ok_button.isEnabled()                        # said, not refused
    near = make_dialog(prj, st, [workbench_csv(tmp_path / "n.csv", n_soundings=2)])
    near.crs_widget.setCrs(_crs("EPSG:32632"))
    st.save_profile(profile_from_polyline("ERT02", "EPSG:25832",
                                          np.array([[500000.0, 6190000.0], [500100.0, 6190000.0]])))
    near._far_key = None
    near._sync()
    assert near.where_text == "" and not near.where_label.isVisibleTo(near)   # 10 km


def test_files_that_will_not_be_read_say_why_in_the_list(project_store, tmp_path, make_dialog):
    from groundwork_geophysics.ui.soundings_import_dialog import ASSIGN_NONE_TIP
    st, prj = project_store
    zipped = tmp_path / "p.qgz"
    zipped.write_bytes(b"PK\x03\x04" + bytes(range(256)))
    readme = tmp_path / "Readme.txt"
    readme.write_text("Smooth models of each sounding.\nSee the dictionary.\n", encoding="utf-8")
    bad = workbench_xyz(tmp_path / "L2-40-3.xyz", n_soundings=1, header="spia")
    text = bad.read_text(encoding="ascii").replace("  70.0  ", "  seventy  ")
    bad.write_text(text, encoding="ascii")                 # the row does not fit its columns
    good = workbench_xyz(tmp_path / "s.xyz")
    dlg = make_dialog(prj, st, [zipped, readme, bad, good])
    rows = [dlg.file_list.item(i).text() for i in range(4)]
    assert rows[0] == "p.qgz: not read — not a text file"
    assert rows[1] == "Readme.txt: not read — not a table of soundings"
    assert rows[2].startswith("L2-40-3.xyz – Aarhus Workbench / SPIA model: not read — ")
    assert rows[3] == "s.xyz – Aarhus Workbench / SPIA model"
    assert not dlg.assign_button.isEnabled() and dlg.assign_button.toolTip() == ASSIGN_NONE_TIP


def test_assigned_columns_with_positions_take_the_positions_from_the_files(project_store,
                                                                           tmp_path,
                                                                           make_dialog):
    from groundwork_geophysics.ui.soundings_import_dialog import SoundingColumnsDialog
    from tests.sounding_files import layer_table
    st, prj = project_store
    path = layer_table(tmp_path / "t.csv", [([10.0, 20.0], [2.0]), ([30.0, 40.0], [3.0])],
                       names=["S1", "S2"])
    dlg = make_dialog(prj, st, [path])
    assert dlg.from_layer.isChecked()                      # nothing read yet
    columns = SoundingColumnsDialog(path)
    try:
        header = columns.preview.horizontalHeaderItem(0).text()
        assert header == "Station\nSounding" and columns.preview.rowCount() == 4
        dlg.table_options = columns.options()
    finally:
        columns.deleteLater()
    dlg._reread()
    assert dlg.from_files.isChecked() and "2 of 2 soundings" in dlg.summary.text()


def test_the_only_point_layer_is_proposed_and_profiles_are_counted(project_store, tmp_path,
                                                                   make_dialog):
    st, prj = project_store
    layer = _points(prj, [("A", 1000.0, 2000.0, 50.0)])
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["A"]))
    assert dlg.layer_combo.currentLayer() is layer and dlg.match_status(0) == "Matched"
    path = workbench_xyz(tmp_path / "s.xyz", n_soundings=3)
    one = workbench_xyz(tmp_path / "one.xyz", n_soundings=1)
    one.write_text(one.read_text(encoding="ascii").replace("\n100  ", "\n7  "), encoding="ascii")
    dlg2 = make_dialog(prj, st, [path, one])
    dlg2.lines_check.setChecked(True)
    # one.xyz repeats the first sounding of s.xyz: said, and left out while ticked (Task 11 g)
    assert dlg2.summary.text() == ("4 of 4 soundings have a position; 3 will be imported, 1 "
                                   "left out as repeats. 1 profile will be made (1 line has a "
                                   "single sounding).")


def test_the_method_can_be_typed_and_help_is_offered(project_store, tmp_path, make_dialog):
    from qgis.PyQt.QtWidgets import QDialogButtonBox
    st, prj = project_store
    dlg = make_dialog(prj, st, [workbench_csv(tmp_path / "s.csv")])
    dlg.crs_widget.setCrs(_crs("EPSG:32632"))
    dlg.method_combo.setEditText("NMR")
    assert dlg.ok_button.isEnabled() and dlg.plan().method == "NMR"
    dlg.method_combo.setEditText("tem")
    assert dlg.plan().method == "tem"
    assert dlg.buttons.button(QDialogButtonBox.StandardButton.Help) is not None


def test_the_imported_tables_are_the_plugins_own_layers(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import, sounding_table_ids
    st, prj = project_store
    mine = _points(prj, [("A", 1000.0, 2000.0, 50.0)])
    result = run_import(_plan([workbench_xyz(tmp_path / "s.xyz")]), st, prj, _settings())
    ids = sounding_table_ids(st, prj)
    assert ids == {result.setting.layer_id, result.setting.log_layer_id}
    assert mine.id() not in ids and sounding_table_ids(None, prj) == set()


def test_add_data_points_several_sounding_files_to_the_import(qgis_app, fake_iface,
                                                              project_store, tmp_path):
    from groundwork_geophysics.ui.add_data_dialog import SOUNDINGS_HINT, AddDataDialog
    st, prj = project_store
    dlg = AddDataDialog(fake_iface, st, None, project=prj)
    try:
        dlg.set_files([workbench_xyz(tmp_path / "s.xyz"), _ves_files(tmp_path, ["A"])[0]])
        assert dlg.summary_label.text() == (
            "s.xyz, A.res hold soundings. Import them under Groundwork › Context Layers… › "
            "Soundings › Import Soundings…")
        assert not dlg.add_button.isEnabled()
        assert not dlg._form.isRowVisible(dlg.format_combo)       # no "text table" or "ERT"
        assert not dlg._form.isRowVisible(dlg.method_combo)
        dlg.set_files([workbench_xyz(tmp_path / "t.xyz")])
        assert dlg.summary_label.text() == SOUNDINGS_HINT
        assert not dlg._form.isRowVisible(dlg.format_combo)
    finally:
        dlg.close()
        dlg.deleteLater()


def test_a_sounding_beyond_a_profiles_end_does_not_reach_it(project_store, tmp_path):
    # the section drops a sounding beyond the line's end: the count says so too
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.ui.soundings_import import profile_reach, run_import
    st, prj = project_store
    st.save_profile(profile_from_polyline("ERT01", "EPSG:25832",
                                          np.array([[500000.0, 6199995.0], [500005.0, 6199995.0]])))
    # S1 5 m beside the line, S2 11 m past its end, S3 farther
    reach = profile_reach(st, [(500000.0, 6200000.0), (500010.0, 6200005.0)])
    assert reach[0] == pytest.approx(5.0) and np.isinf(reach[1])
    result = run_import(_plan([workbench_xyz(tmp_path / "s.xyz", n_soundings=3)]), st, prj,
                        _settings(buffer=12.0))
    assert "1 of 3 lie within 12 m of a profile." in result.message


GROUND = ("Profiles without an elevation model or station heights take their ground line "
          "from these soundings.")


def test_the_result_says_when_the_soundings_give_profiles_their_ground(project_store, tmp_path):
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    st.save_profile(profile_from_polyline("Drawn", "EPSG:25832",
                                          np.array([[499990.0, 6200000.0], [500030.0, 6200010.0]])))
    plain = run_import(_plan([workbench_xyz(tmp_path / "a.xyz", n_soundings=3)],
                             elevation="none"), st, prj, _settings())
    assert GROUND not in plain.message                   # no elevations: no ground line
    given = run_import(_plan([workbench_xyz(tmp_path / "b.xyz", n_soundings=3, x0=500001.0)]),
                       st, prj, _settings())
    assert given.message.endswith(GROUND)


def test_no_ground_sentence_where_profiles_have_heights_or_a_dem(project_store, tmp_path):
    from groundwork_geophysics.core.context_settings import ContextSettings
    from groundwork_geophysics.core.model import profile_from_stations
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    p, s = profile_from_stations("Surveyed", "EPSG:25832", np.array(
        [[499990.0, 6200000.0, 70.0], [500030.0, 6200010.0, 72.0]]))
    st.save_profile(p)
    st.save_station_set(s)
    result = run_import(_plan([workbench_xyz(tmp_path / "a.xyz", n_soundings=3)]), st, prj,
                        _settings())
    assert GROUND not in result.message
    st.delete_profile(p.id)
    from groundwork_geophysics.core.model import profile_from_polyline
    st.save_profile(profile_from_polyline("Drawn", "EPSG:25832", np.array(
        [[499990.0, 6200000.0], [500030.0, 6200010.0]])))
    here, away = _dem(prj, tmp_path / "here.tif", 499980.0), _dem(prj, tmp_path / "away.tif",
                                                                  600000.0)
    with_dem = run_import(_plan([workbench_xyz(tmp_path / "b.xyz", n_soundings=3, x0=500001.0)]),
                          st, prj, ContextSettings(buffer=40.0, dem_layer_id=here.id()))
    assert GROUND not in with_dem.message
    # an elevation model that does not cover the profile gives it no ground
    elsewhere = run_import(_plan([workbench_xyz(tmp_path / "c.xyz", n_soundings=3,
                                                x0=500002.0)]),
                           st, prj, ContextSettings(buffer=40.0, dem_layer_id=away.id()))
    assert elsewhere.message.endswith(GROUND)


def _dem(prj, path, x0):
    """A 60 m x 30 m elevation model from (x0, 6200020) down, 50 m everywhere."""
    from osgeo import gdal, osr
    from qgis.core import QgsRasterLayer
    with gdal.ExceptionMgr(useExceptions=True), osr.ExceptionMgr(useExceptions=True):
        ds = gdal.GetDriverByName("GTiff").Create(str(path), 60, 30, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((x0, 1.0, 0, 6200020.0, 0, -1.0))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(25832)
        ds.SetProjection(srs.ExportToWkt())
        ds.GetRasterBand(1).WriteArray(np.full((30, 60), 50.0, dtype="float32"))
        ds = None
    layer = QgsRasterLayer(str(path), path.stem)
    assert layer.isValid()
    prj.addMapLayer(layer)
    return layer


def test_a_towed_line_with_a_turn_keeps_the_files_order():
    # a turn under one line number zigzagged when ordered along one axis
    from groundwork_geophysics.core.soundings import Sounding
    from groundwork_geophysics.ui.soundings_import import profiles_for_lines
    tops, values = np.array([0.0, 2.0]), np.array([10.0, 20.0])
    xy = [(float(x), 0.0) for x in range(0, 101, 20)] + \
        [(float(x), 30.0) for x in range(100, -1, -20)]
    soundings = [Sounding(f"S{i}", tops, values, line="7") for i in range(len(xy))]
    ((profile, sset),) = profiles_for_lines(soundings, xy, [None] * len(xy), "tem",
                                            "EPSG:25832")
    assert sset.names == [s.name for s in soundings]                 # the track's order
    assert profile.chainage.length == pytest.approx(100.0 + 30.0 + 100.0, abs=1.0)


def test_adding_a_file_with_positions_keeps_the_points_matched_from_a_layer(project_store,
                                                                            tmp_path,
                                                                            make_dialog):
    st, prj = project_store
    layer = _points(prj, [("A", 1000.0, 2000.0, 50.0), ("B", 1010.0, 2000.0, 51.0)])
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["A", "B"]))
    dlg.layer_combo.setLayer(layer)
    dlg.name_combo.setField("site")
    assert dlg.from_layer.isChecked() and dlg.match_status(0) == "Matched"
    dlg.files.append(workbench_xyz(tmp_path / "s.xyz", n_soundings=2))   # with positions
    dlg._reread()
    assert dlg.from_files.isEnabled() and dlg.from_layer.isChecked()     # the user's choice


def _table_names(prj, layer_id):
    return [(f["name"], f["name_in_file"]) for f in prj.mapLayer(layer_id).getFeatures()]


def test_one_sounding_files_keep_the_name_in_the_file_beside_the_shown_one(project_store,
                                                                         tmp_path):
    from groundwork_geophysics.ui.soundings_import import read_all, run_import
    st, prj = project_store
    files = _ves_files(tmp_path, ["SEV1", "SEV2"])
    got = read_all(files)
    assert [(s.name, s.name_in_file) for s in got.soundings] == [("SEV1", "acueducto_"),
                                                                 ("SEV2", "acueducto_")]
    layer = _points(prj, [("SEV1", 1000.0, 2000.0, 50.0), ("SEV2", 1010.0, 2000.0, 51.0)])
    ids = {f["site"]: f.id() for f in layer.getFeatures()}
    result = run_import(_plan(files, method="ves", positions="layer",
                              position_layer_id=layer.id(), position_name_field="site",
                              matches={"SEV1": ids["SEV1"], "SEV2": ids["SEV2"]},
                              elevation="none"), st, prj, _settings())
    assert _table_names(prj, result.setting.layer_id) == [("SEV1", "acueducto_"),
                                                          ("SEV2", "acueducto_")]


def test_a_file_of_several_soundings_stores_its_names_twice(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    result = run_import(_plan([workbench_xyz(tmp_path / "s.xyz", n_soundings=2,
                                             names=["V1", "V2"])]), st, prj, _settings())
    assert _table_names(prj, result.setting.layer_id) == [("V1", "V1"), ("V2", "V2")]


def _twins(tmp_path):
    """Two one-sounding files named alike in two folders: the same sounding twice."""
    out = []
    for folder in ("one", "two"):
        (tmp_path / folder).mkdir()
        out.append(workbench_xyz(tmp_path / folder / "X.xyz", n_soundings=1))
    return out


def test_repeats_are_a_tick_box_shown_only_when_there_are_some(project_store, tmp_path,
                                                               make_dialog):
    from groundwork_geophysics.ui.soundings_import import SAME_WORDS, run_import
    st, prj = project_store
    plain = make_dialog(prj, st, [workbench_xyz(tmp_path / "s.xyz", n_soundings=2)])
    assert not plain.stored_check.isVisibleTo(plain)
    assert not plain.twice_check.isVisibleTo(plain)
    twins = _twins(tmp_path)
    dlg = make_dialog(prj, st, twins)
    assert dlg.twice_check.isVisibleTo(dlg) and dlg.twice_check.isChecked()
    assert dlg.twice_check.text() == "Leave out 1 sounding that comes twice in these files"
    assert "X" in dlg.twice_check.toolTip() and SAME_WORDS in dlg.twice_check.toolTip()
    assert not dlg.stored_check.isVisibleTo(dlg)
    settings = _settings()
    first = run_import(dlg.plan(), st, prj, settings)                # ticked: as today
    assert first.imported == 1 and first.message.endswith(
        "1 left out: the same sounding twice (X). " + NOWHERE)
    again = make_dialog(prj, st, twins, settings.soundings)
    assert again.stored_check.isVisibleTo(again)
    assert again.stored_check.text() == "Leave out 2 soundings that are already in the project"
    assert again.twice_check.text() == "Leave out 1 sounding that comes twice in these files"
    assert again.summary.text().endswith("0 will be imported, 2 left out as repeats.")
    again.stored_check.setChecked(False)
    again.twice_check.setChecked(False)
    assert again.summary.text().endswith("have a position and will be imported.")


def test_unticked_repeats_are_imported_with_ids_made_unique(project_store, tmp_path,
                                                            make_dialog):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    dlg = make_dialog(prj, st, _twins(tmp_path))
    dlg.twice_check.setChecked(False)
    plan = dlg.plan()
    assert plan.leave_out_twice is False and plan.leave_out_stored is False   # hidden
    result = run_import(plan, st, prj, _settings())
    assert result.imported == 2 and result.left_out == []
    ids = sorted(f["id"] for f in prj.mapLayer(result.setting.layer_id).getFeatures())
    assert ids == ["X", "X (2)"]


@pytest.mark.parametrize("width, height", [(1366, 768), (1280, 690)])
def test_the_dialog_with_repeats_fits_a_laptop(project_store, tmp_path, make_dialog, width,
                                               height):
    from qgis.PyQt.QtCore import QRect
    st, prj = project_store
    dlg = make_dialog(prj, st, _twins(tmp_path))
    dlg.fit_screen(QRect(0, 0, width, height - 40))
    assert dlg.height() <= 580


def test_the_tick_box_counts_what_the_import_leaves_out(project_store, tmp_path, make_dialog):
    # positions from a layer, one sounding without a point, two at one point: the box says
    # one repeat and the import leaves out exactly that one
    from groundwork_geophysics.ui.soundings_import import NO_POINT, TWICE, run_import
    st, prj = project_store
    _points(prj, [("A", 1000.0, 2000.0, 50.0), ("B", 1000.0, 2000.0, 50.0)])
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["A", "B", "C"]))
    dlg.name_combo.setField("site")
    assert dlg.match_status(2) == "No point: left out"
    assert dlg.twice_check.isVisibleTo(dlg) and not dlg.stored_check.isVisibleTo(dlg)
    assert dlg.twice_check.text() == "Leave out 1 sounding that comes twice in these files"
    result = run_import(dlg.plan(), st, prj, _settings())
    assert sorted(result.left_out) == [("B", TWICE), ("C", NO_POINT)]
    assert result.imported == 1


def test_a_repeat_that_is_stored_and_twice_counts_under_both(project_store, tmp_path,
                                                             make_dialog):
    from groundwork_geophysics.ui.soundings_import import TWICE, run_import
    st, prj = project_store
    twins = _twins(tmp_path)
    settings = _settings()
    run_import(_plan(twins[:1]), st, prj, settings)                  # X is in the project
    dlg = make_dialog(prj, st, twins, settings.soundings)
    assert dlg.stored_check.text() == "Leave out 2 soundings that are already in the project"
    assert dlg.twice_check.text() == "Leave out 1 sounding that comes twice in these files"
    dlg.stored_check.setChecked(False)                                # twice stays ticked
    assert dlg.summary.text().endswith("1 will be imported, 1 left out as repeats.")
    result = run_import(dlg.plan(), st, prj, settings)
    assert result.imported == 1 and result.left_out == [("X", TWICE)]


def test_a_hidden_box_leaves_nothing_out(project_store, tmp_path, make_dialog):
    st, prj = project_store
    dlg = make_dialog(prj, st, [workbench_xyz(tmp_path / "s.xyz", n_soundings=2)])
    plan = dlg.plan()
    assert plan.leave_out_stored is False and plan.leave_out_twice is False


def test_any_failure_after_writing_offers_no_retry(project_store, tmp_path, monkeypatch):
    from groundwork_geophysics.ui import soundings_import
    from groundwork_geophysics.ui.soundings_import import WrittenError, run_import
    st, prj = project_store
    settings = _settings()
    first = run_import(_plan([workbench_xyz(tmp_path / "a.xyz", n_soundings=2)]), st, prj,
                       settings)

    def broken(*_a, **_k):
        raise OSError("the disk is full")
    monkeypatch.setattr(soundings_import, "profile_reach", broken)
    with pytest.raises(WrittenError, match="Do not import the files again"):
        run_import(_plan([workbench_xyz(tmp_path / "b.xyz", n_soundings=2, n_layers=5)],
                         append_to=first.entry), st, prj, settings)


# -- polish 2 ---------------------------------------------------------------------------------
def test_the_line_profiles_tooltip_says_the_profile_follows_the_soundings(project_store,
                                                                          tmp_path,
                                                                          make_dialog):
    st, prj = project_store
    dlg = make_dialog(prj, st, [workbench_xyz(tmp_path / "s.xyz")])
    tip = dlg.lines_check.toolTip()
    assert "straight" not in tip.lower()
    assert tip.startswith("For each line, a profile through its soundings in their order")
    assert "Ground elevation" in tip


def test_without_a_profile_the_result_says_where_the_soundings_are(project_store, tmp_path):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    assert not st.profiles()
    result = run_import(_plan([workbench_xyz(tmp_path / "s.xyz", n_soundings=2)]), st, prj,
                        _settings(buffer=25.0))
    assert result.message.endswith(
        "The soundings are on the map; they show on any profile drawn within 25 m of them.")


def test_a_file_line_cuts_the_name_never_the_format_or_the_reason(qgis_app):
    """The name is cut in the middle; the format words and a refused file's reason are
    always readable (the reason may go on to a second line)."""
    from qgis.PyQt.QtGui import QFont, QFontMetricsF

    from groundwork_geophysics.ui.soundings_import_dialog import file_line_rows
    fm = QFontMetricsF(QFont("Segoe UI", 9))
    name = "L2-40-3_Project12_SMOOTH_inv_with_a_long_tail.xyz"
    words = " – Aarhus Workbench / SPIA model"
    tail = ": not read — the row's values do not fit its columns"
    rows = file_line_rows(fm, 300.0, name, words, tail)
    assert len(rows) >= 2 and "…" in rows[0] and rows[0].endswith(words + ":")
    assert rows[0].startswith("L2-") and " ".join(rows[1:]) == tail[2:]
    assert all(fm.horizontalAdvance(r) <= 300.0 for r in rows)
    (one,) = file_line_rows(fm, 300.0, name, words, "")             # read: one line
    assert "…" in one and one.endswith(words) and one.startswith("L2-")
    wide = file_line_rows(fm, 2000.0, name, words, tail)
    assert wide == [name + words + tail]                             # room: as it is


def test_the_dialogs_file_list_draws_the_lines_so(project_store, tmp_path, make_dialog):
    from groundwork_geophysics.ui.soundings_import_dialog import FileLineDelegate
    st, prj = project_store
    bad = workbench_xyz(tmp_path / "L2-40-3_Project12_SMOOTH_inv_long_name.xyz",
                        n_soundings=1, header="spia")
    bad.write_text(bad.read_text(encoding="ascii").replace("  70.0  ", "  seventy  "),
                   encoding="ascii")
    good = workbench_xyz(tmp_path / "L2-40-4_Project13_SMOOTH_inv_long_name.xyz")
    dlg = make_dialog(prj, st, [bad, good])
    assert isinstance(dlg.file_list.itemDelegate(), FileLineDelegate)
    assert dlg.height() <= 580
    dlg.resize(760, dlg.height())
    dlg.show()
    dlg.file_list.doItemsLayout()
    refused, read = (dlg.file_list.visualItemRect(dlg.file_list.item(i)) for i in (0, 1))
    assert refused.height() > read.height()                          # the reason: 2nd line
    assert dlg.file_list.item(0).toolTip() == dlg.file_list.item(0).text()
    assert "not read — " in dlg.file_list.item(0).text()


def test_a_profile_failing_part_way_is_a_sentence_before_the_reach_words(project_store,
                                                                         tmp_path,
                                                                         monkeypatch):
    """Polish 2 review: the failure ends with a full stop; the reach words follow it."""
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    calls = []
    real = st.save_import

    def save(profile, sset, dataset):
        calls.append(profile.name)
        if len(calls) == 2:
            raise OSError("the disk is full")
        return real(profile, sset, dataset)
    monkeypatch.setattr(st, "save_import", save)

    def save_all(*_a, **_k):                    # the one transaction for all fails as well
        raise OSError("the disk is full")
    monkeypatch.setattr(st, "save_imports", save_all)
    files = [workbench_xyz(tmp_path / "a.xyz", n_soundings=3),               # line 100
             workbench_xyz(tmp_path / "b.xyz", n_soundings=3, header="spia",  # line 2
                           x0=600000.0)]
    result = run_import(_plan(files, profiles_per_line=True), st, prj, _settings())
    assert len(result.profiles) == 1
    assert ": the disk is full. 3 of 6 lie within 40 m of a profile." in result.message


def test_tab_follows_the_screen_with_a_point_to_choose(project_store, tmp_path, make_dialog,
                                                       reading_order):
    """The first focus landed on the scroll area's frame; a row's point combo is reached
    where it stands, before Import."""
    st, prj = project_store
    layer = _points(prj, [("SEV 4", 640185.4, 5650035.2, 50.0), ("SEV 4", 640190.0, 5650040.0,
                                                                  51.0)])
    dlg = make_dialog(prj, st, _ves_files(tmp_path, ["SEV4"]))
    dlg.layer_combo.setLayer(layer)
    dlg.name_combo.setField("site")
    chain = reading_order(dlg)
    assert dlg.match_table in chain               # its Point cells open a combo in place
    dlg.close()


def test_a_large_match_table_fills_at_once_and_a_point_is_chosen_in_place(project_store,
                                                                         tmp_path, make_dialog):
    """A thousand soundings against a thousand points: one row each (no combo of every point
    per row), every row offered every point, and a click on a Point cell opens a combo there
    whose choice counts at once."""
    import time

    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QComboBox

    from groundwork_geophysics.ui.soundings_import_dialog import UNMATCHED
    st, prj = project_store
    n = 1000
    names = [f"S{i}" for i in range(n)]
    path = workbench_xyz(tmp_path / "many.xyz", n_soundings=n, n_layers=2, header="spia",
                         names=names)
    layer = _points(prj, [(name, 1000.0 + i, 2000.0, 50.0) for i, name in enumerate(names)])
    dlg = make_dialog(prj, st, [path])
    dlg.from_layer.setChecked(True)
    t0 = time.perf_counter()
    dlg.layer_combo.setLayer(layer)
    dlg.name_combo.setField("site")
    assert time.perf_counter() - t0 < 10           # N combos of N points took minutes here
    table = dlg.match_table
    assert table.rowCount() == n and table.cellWidget(0, 1) is None
    assert len(dlg.point_choices()) == n + 1 and dlg.point_choices()[0] == "Choose a point…"
    assert table.item(5, 1).text() == "S5" and dlg.match_status(5) == "Matched"
    assert sum(fid is not None for fid in dlg.plan().matches.values()) == n

    dlg.show()
    index = table.model().index(5, 1)
    table.scrollTo(index)
    QTest.mousePress(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(index)
                     .center())
    combo = table.viewport().findChild(QComboBox)
    assert combo is not None and combo.count() == n + 1 and combo.currentText() == "S5"
    combo.hidePopup()
    combo.setCurrentIndex(0)                       # "Choose a point…"
    assert dlg.match_status(5) == UNMATCHED and dlg.plan().matches["S5"] is None
    combo.setCurrentIndex(combo.findText("S7"))
    assert dlg.match_status(5) == "Matched" and table.item(5, 1).text() == "S7"
    assert dlg.plan().matches["S5"] == dlg.plan().matches["S7"]
    dlg.set_match(5, None)
    assert table.item(5, 1).text() == "Choose a point…" and dlg.match_status(5) == UNMATCHED
    dlg.close()


def _gpkg_tables(store):
    from osgeo import ogr
    with ogr.ExceptionMgr():
        ds = ogr.Open(str(store.path))
        try:
            return sorted(ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount()))
        finally:
            ds = None


@pytest.mark.parametrize("stop_at", [0, 40])
def test_stopping_the_import_while_the_soundings_are_written_leaves_nothing(project_store,
                                                                           tmp_path, stop_at):
    from groundwork_geophysics.ui.soundings_import import ImportCancelled, run_import
    st, prj = project_store
    files = [workbench_xyz(tmp_path / "a.xyz", n_soundings=450, n_layers=5)]
    tables, layers = _gpkg_tables(st), set(prj.mapLayers())
    settings = _settings()

    def progress(percent, can_stop):
        assert can_stop
        if percent >= stop_at:
            raise ImportCancelled()
    with pytest.raises(ImportCancelled):
        run_import(_plan(files, profiles_per_line=True), st, prj, settings, progress=progress)
    assert _gpkg_tables(st) == tables and set(prj.mapLayers()) == layers
    assert settings.soundings == [] and st.profiles() == []


def test_the_import_tells_its_progress_and_saves_the_profiles_at_once(project_store, tmp_path,
                                                                    monkeypatch):
    from groundwork_geophysics.ui.soundings_import import run_import
    st, prj = project_store
    files = [workbench_xyz(tmp_path / "a.xyz", n_soundings=3),               # line 100
             workbench_xyz(tmp_path / "b.xyz", n_soundings=3, header="spia",  # line 2
                           x0=600000.0)]
    monkeypatch.setattr(st, "save_import", lambda *a: pytest.fail("one by one"))
    told = []
    result = run_import(_plan(files, profiles_per_line=True), st, prj, _settings(),
                        progress=lambda percent, can_stop: told.append((percent, can_stop)))
    assert len(result.profiles) == 2 and len(st.profiles()) == 2
    percents = [p for p, _c in told]
    assert percents == sorted(percents) and percents[0] == 0 and percents[-1] >= 95
    stops = [c for _p, c in told]
    assert stops[0] and not stops[-1] and stops == sorted(stops, reverse=True)


def test_cancel_in_the_progress_box_stops_the_import(project_store, tmp_path, monkeypatch):
    from qgis.PyQt.QtWidgets import QProgressDialog

    from groundwork_geophysics.ui.soundings_import import ImportCancelled
    from groundwork_geophysics.ui.soundings_tab import import_with_progress
    st, prj = project_store
    tables = _gpkg_tables(st)
    monkeypatch.setattr(QProgressDialog, "wasCanceled", lambda self: True)
    with pytest.raises(ImportCancelled):
        import_with_progress(_plan([workbench_xyz(tmp_path / "a.xyz")]), st, prj, _settings())
    assert _gpkg_tables(st) == tables
    monkeypatch.setattr(QProgressDialog, "wasCanceled", lambda self: False)
    result = import_with_progress(_plan([workbench_xyz(tmp_path / "a.xyz")]), st, prj,
                                  _settings())
    assert result.imported == 3


# -- large surveys ----------------------------------------------------------------------------
def test_the_default_style_from_the_values_written_is_the_one_read_back(project_store, tmp_path):
    # the import's style is worked out from the soundings it wrote, not read back from the
    # table: the same classes and colours as reading the table gives
    from groundwork_geophysics.section.borehole_style import STYLE_SCOPE, style_key
    from groundwork_geophysics.ui.soundings_import import default_sounding_style, run_import
    st, prj = project_store
    path = workbench_xyz(tmp_path / "s.xyz", n_soundings=7, n_layers=5, dummy_rows=(2,))
    result = run_import(_plan([path]), st, prj, _settings())
    table = prj.mapLayer(result.setting.log_layer_id)
    import re

    def style():                    # ids of ranges and symbol layers are new each time
        text = prj.readEntry(STYLE_SCOPE, style_key(table.id()), "")[0]
        return re.sub(r'(uu)?id="\{[^}]*\}"', "", text)
    made = style()
    assert "range" in made
    default_sounding_style(table)               # read from the table
    assert style() == made


def test_profile_reach_within_a_distance_is_the_reach_up_to_it(project_store):
    from groundwork_geophysics.core.model import profile_from_polyline
    from groundwork_geophysics.ui.soundings_import import profile_reach
    st, _prj = project_store
    for k in range(5):
        st.save_profile(profile_from_polyline(
            f"L{k}", "EPSG:25832", np.array([[500000.0, 6200000.0 + 50 * k],
                                             [500300.0, 6200000.0 + 50 * k + 20 * k]])))
    rng = np.random.default_rng(1)
    pts = np.column_stack([rng.uniform(499900, 500400, 300), rng.uniform(6199900, 6200400, 300)])
    full = profile_reach(st, pts)
    for within in (0.0, 7.5, 25.0, 1000.0):
        got = profile_reach(st, pts, within=within)
        want = np.where(full <= within, full, np.inf)
        assert np.array_equal(got, want)


def test_the_match_table_is_filled_once_positions_come_from_a_layer(project_store, tmp_path,
                                                                    make_dialog):
    # positions from the files: the hidden match table is not filled (tens of thousands of
    # rows took seconds); chosen "From a layer" it is, with the points proposed as before
    st, prj = project_store
    names = ["P1", "P2", "P3"]
    layer = _points(prj, [(n, 1000.0 + i, 2000.0, 50.0) for i, n in enumerate(names)])
    dlg = make_dialog(prj, st, [workbench_xyz(tmp_path / "s.xyz", header="spia", names=names)])
    assert dlg.from_files.isChecked() and dlg.match_table.rowCount() == 0
    assert dlg.ok_button.isEnabled()
    dlg.layer_combo.setLayer(layer)
    dlg.name_combo.setField("site")
    assert dlg.match_table.rowCount() == 0
    dlg.from_layer.setChecked(True)
    assert dlg.match_table.rowCount() == 3
    assert [dlg.match_status(r) for r in range(3)] == ["Matched"] * 3
    assert dlg.plan().matches == {n: f.id() for n, f in zip(
        names, sorted(layer.getFeatures(), key=lambda f: f["site"]))}
    dlg.set_match(1, None)                      # the user's choice stays over a switch back
    dlg.from_files.setChecked(True)
    dlg.from_layer.setChecked(True)
    assert dlg.match_status(1) != "Matched" and dlg.match_status(0) == "Matched"


def _model_file(path, rows):
    """A small Workbench model file: rows of (record, x, y, rho1, rho2)."""
    head = ("/DATA TYPE\n/DTTTEM\n/COORDINATE SYSTEM\n/WGS 84 UTM zone 32N (epsg:32632)\n"
            "/NUMBER OF LAYERS\n/2\n"
            "/RECORD  LINE_NO  UTMX  UTMY  RHO_I_1  RHO_I_2  DEP_TOP_1  DEP_TOP_2\n")
    body = "".join(f"  {r}  10  {x}  {y}  {a}  {b}  0.0  5.0\n" for r, x, y, a, b in rows)
    path.write_text(head + body, encoding="utf-8")
    return path


def test_only_exact_repeats_are_left_out_by_default(project_store, tmp_path, make_dialog):
    # records at one place whose layers differ by under 1 % are proposed, not left out by
    # default: every record is imported unless the user ticks the box
    from groundwork_geophysics.ui.soundings_import import NEAR_WORDS, run_import
    st, prj = project_store
    near = _model_file(tmp_path / "near.inv", [(1, 500000.0, 6200000.0, 100.0, 20.0),
                                                (2, 500000.0, 6200000.0, 100.5, 20.0),
                                                (3, 500050.0, 6200000.0, 50.0, 20.0)])
    dlg = make_dialog(prj, st, [near])
    assert dlg.twice_check.isVisibleTo(dlg) and not dlg.twice_check.isChecked()
    assert dlg.twice_check.text() == \
        "Leave out 1 sounding nearly the same as another in these files"
    assert NEAR_WORDS in dlg.twice_check.toolTip() and "Tick to leave it out" in \
        dlg.twice_check.toolTip()
    assert dlg.summary.text().startswith("3 of 3 soundings have a position and will be imported")
    settings = _settings()
    first = run_import(dlg.plan(), st, prj, settings)
    assert first.imported == 3 and first.left_out == []
    # the same file again: exact repeats of what is stored, ticked as before
    again = make_dialog(prj, st, [near], settings.soundings)
    assert again.stored_check.isVisibleTo(again) and again.stored_check.isChecked()
    assert again.stored_check.text() == "Leave out 3 soundings that are already in the project"
    # an exact repeat beside a near one in these files: unticked (not every one is exact)
    mixed = _model_file(tmp_path / "mixed.inv", [(1, 1.0, 2.0, 100.0, 20.0),
                                                  (2, 1.0, 2.0, 100.0, 20.0),
                                                  (3, 9.0, 2.0, 100.0, 20.0),
                                                  (4, 9.0, 2.0, 100.4, 20.0)])
    mixed_dlg = make_dialog(prj, st, [mixed])
    assert not mixed_dlg.twice_check.isChecked()
    mixed_dlg.twice_check.setChecked(True)                 # the user's choice counts
    assert "2 left out as repeats" in mixed_dlg.summary.text()


def test_exact_repeats_inside_the_files_stay_ticked(project_store, tmp_path, make_dialog):
    st, prj = project_store
    same = _model_file(tmp_path / "same.inv", [(1, 500000.0, 6200000.0, 100.0, 20.0),
                                                (2, 500000.0, 6200000.0, 100.0, 20.0)])
    dlg = make_dialog(prj, st, [same])
    assert dlg.twice_check.isVisibleTo(dlg) and dlg.twice_check.isChecked()
    assert dlg.twice_check.text() == "Leave out 1 sounding that comes twice in these files"


def test_a_script_import_leaves_out_only_exact_repeats_by_default(project_store, tmp_path):
    # the same rule without the dialog: near-equal records are imported, exactly equal ones
    # left out; True leaves out every repeat, False none
    from groundwork_geophysics.ui.soundings_import import STORED, TWICE, run_import
    st, prj = project_store
    rows = [(1, 500000.0, 6200000.0, 100.0, 20.0), (2, 500000.0, 6200000.0, 100.0, 20.0),
            (3, 500050.0, 6200000.0, 50.0, 20.0), (4, 500050.0, 6200000.0, 50.2, 20.0)]
    path = _model_file(tmp_path / "s.inv", rows)
    assert _plan([path]).leave_out_twice is None and _plan([path]).leave_out_stored is None
    settings = _settings()
    first = run_import(_plan([path]), st, prj, settings)
    assert first.imported == 3 and [why for _n, why in first.left_out] == [TWICE]
    # into the same entry again: every record is an exact repeat of a stored one
    again = run_import(_plan([path], append_to=0), st, prj, settings)
    assert again.imported == 0 and sorted(w for _n, w in again.left_out) == [STORED] * 4
    every = _model_file(tmp_path / "e.inv", rows)
    assert run_import(_plan([every], leave_out_twice=True, leave_out_stored=False),
                      st, prj, _settings()).imported == 2
    assert run_import(_plan([every], leave_out_twice=False, leave_out_stored=False),
                      st, prj, _settings()).imported == 4
