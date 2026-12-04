import json

from groundwork_geophysics.core.context_settings import (BandSetting, BoreholeSetting,
                                                        ContextSettings, CurveField,
                                                        CurveTableSetting, LineLayerSetting,
                                                        PointLayerSetting, curve_key)


def test_settings_json_roundtrip():
    s = ContextSettings(
        line_layers=[LineLayerSetting("l1", "name", "#ff0000", True, True), LineLayerSetting("l2")],
        point_layers=[PointLayerSetting("p1", "label")],
        boreholes=[BoreholeSetting("b", "bid", "elev", "log", "lid", "top", "bot", "lith")],
        bands=[BandSetting("g", "unit")], dem_layer_id="dem",
        buffer=40.0, near_miss=12.5, dem_tolerance=2.5)
    text = s.to_json()
    assert json.loads(text)["version"] == 5
    assert ContextSettings.from_json(text) == s


def test_settings_from_bad_json_gives_defaults():
    for text in ("", "{", '{"buffer": "x"}', "[]", "null"):
        got = ContextSettings.from_json(text)
        assert got.buffer == 25.0 and got.line_layers == [] and got.boreholes == []
    got = ContextSettings.from_json('{"line_layers": 3, "borehole": 5, "extra": 1, "near_miss": 7}')
    assert got.line_layers == [] and got.boreholes == [] and got.near_miss == 7.0


def test_distances_beyond_the_dialog_range_fall_back():
    got = ContextSettings.from_json('{"buffer": 1e9, "near_miss": Infinity, "dem_tolerance": 999999}')
    assert got.buffer == 25.0 and got.near_miss == 10.0 and got.dem_tolerance == 999999.0


def test_line_setting_v2_round_trip():
    import json
    s = ContextSettings(line_layers=[LineLayerSetting("a", "name", "#12ab34", True, False),
                                     LineLayerSetting("b")])
    text = s.to_json()
    assert json.loads(text)["version"] == 5
    assert ContextSettings.from_json(text) == s


def test_v1_line_entries_load_ticked():
    want = [LineLayerSetting("a", "voltage", "", False, True)]
    old = {"line_layers": [{"layer_id": "a", "label_field": "voltage", "powerline": True}]}
    assert ContextSettings.from_json(json.dumps({"version": 1, **old})).line_layers == want
    assert ContextSettings.from_json(json.dumps(old)).line_layers == want


def test_bad_line_fields_fall_back():
    def load(**kw):
        d = {"version": 2, "line_layers": [{"layer_id": "a", **kw}]}
        return ContextSettings.from_json(json.dumps(d)).line_layers[0]
    for bad in ("red", "#12345", 5):
        assert load(colour=bad).colour == ""
    assert load(checked="yes").checked is None
    assert load(checked=None).checked is None
    assert load(selected_only="1").selected_only is False
    assert load(checked=False).checked is False


def test_point_setting_depth_roundtrip_and_old_json():
    import json

    from groundwork_geophysics.core.context_settings import ContextSettings, PointLayerSetting
    s = ContextSettings(point_layers=[PointLayerSetting("p", "name", "Teufe_in_m")])
    assert ContextSettings.from_json(s.to_json()).point_layers == s.point_layers
    old = json.dumps({"version": 2, "point_layers": [{"layer_id": "p", "label_field": "n"}]})
    assert ContextSettings.from_json(old).point_layers[0].depth_field == ""


def test_v2_single_borehole_becomes_one_entry():
    v2 = json.dumps({"version": 2, "borehole": {"layer_id": "pts", "id_field": "id",
                     "elevation_field": "z", "log_layer_id": "logs", "log_id_field": "core_id",
                     "top_field": "top", "bottom_field": "bottom", "lithology_field": "lithology"}})
    s = ContextSettings.from_json(v2)
    assert len(s.boreholes) == 1 and s.boreholes[0].log_layer_id == "logs"
    assert s.boreholes[0].column_px == 16 and s.boreholes[0].curve_tables == []


def test_v3_round_trip_with_curves_and_section_options():
    b = BoreholeSetting("pts", "id", total_depth_field="td", column_px=20, opacity=0.6,
                        layer_text=True, section_curves=["gam:gr"],
                        curve_tables=[CurveTableSetting("gam", "bh", "depth",
                                                        [CurveField("gr", "API")])])
    s = ContextSettings(boreholes=[b, BoreholeSetting("pts2", "name")])
    back = ContextSettings.from_json(s.to_json())
    assert back.boreholes == s.boreholes


def test_v3_also_writes_first_entry_as_legacy_borehole_key():
    s = ContextSettings(boreholes=[BoreholeSetting("pts", "id"), BoreholeSetting("b", "id")])
    data = json.loads(s.to_json())
    assert data["version"] == 5 and data["borehole"]["layer_id"] == "pts"
    assert json.loads(ContextSettings().to_json())["borehole"] is None


def test_bad_section_options_fall_back_to_defaults():
    data = {"version": 3, "boreholes": [{"layer_id": "p", "id_field": "id", "column_px": 500,
            "opacity": "x", "layer_text": "yes", "section_curves": ["a:b", 3],
            "curve_tables": [{"layer_id": ""}, "junk",
                             {"layer_id": "c", "id_field": "i", "depth_field": "d",
                              "curves": [{"field": "gr", "unit": "API"}, {"unit": "x"}]}]}]}
    b = ContextSettings.from_json(json.dumps(data)).boreholes[0]
    assert b.column_px == 16 and b.opacity == 1.0 and b.layer_text is False
    assert b.section_curves == ["a:b"]
    assert b.curve_tables == [CurveTableSetting("c", "i", "d", [CurveField("gr", "API")])]


def test_curve_key():
    assert curve_key("lay", "gr") == "lay:gr"


def test_old_single_band_loads_as_one_strip():
    s = ContextSettings.from_json('{"version": 3, "band": {"layer_id": "g", "label_field": "unit"}}')
    assert [(b.layer_id, b.label_field, b.title, b.shown) for b in s.bands] == [("g", "unit", "", True)]


def test_strips_round_trip():
    s = ContextSettings(bands=[BandSetting("a", "x", "GK 25"), BandSetting("b", "y", "GÜK 300", shown=False)])
    back = ContextSettings.from_json(s.to_json())
    assert back.bands == s.bands and [b.layer_id for b in back.shown_bands()] == ["a"]


def test_older_plugin_still_finds_one_band():
    data = json.loads(ContextSettings(bands=[BandSetting("a", "x", shown=False), BandSetting("b", "y")]).to_json())
    assert data["band"]["layer_id"] == "b" and data["version"] == 5


def test_rows_without_a_layer_are_dropped():
    assert ContextSettings.from_json('{"version": 4, "bands": [{"label_field": "x"}, 5]}').bands == []


def test_sounding_entry_round_trip_with_every_field():
    from groundwork_geophysics.core.context_settings import SoundingSetting
    t = SoundingSetting("pts", "id", "name", "elevation", "doi", "residual", "lay", "id", "top",
                        "bottom", "resistivity", method="ves", distance=40.5, column_px=24,
                        opacity=0.5, layer_text=True, colour="style", draw_to="depth",
                        draw_depth=120.0, curve=True)
    s = ContextSettings(boreholes=[BoreholeSetting("b", "bid")],
                        soundings=[t, SoundingSetting("pts2")])
    text = s.to_json()
    assert json.loads(text)["version"] == 5
    back = ContextSettings.from_json(text)
    assert back.soundings == [t, SoundingSetting("pts2")] and back == s


def test_version_4_json_has_no_soundings():
    v4 = json.dumps({"version": 4, "boreholes": [{"layer_id": "b", "id_field": "bid"}]})
    s = ContextSettings.from_json(v4)
    assert s.soundings == [] and s.boreholes == [BoreholeSetting("b", "bid")]


def test_bad_sounding_options_fall_back_to_defaults():
    from groundwork_geophysics.core.context_settings import SoundingSetting
    data = {"version": 5,
            "boreholes": [{"layer_id": "b", "id_field": "bid", "column_px": 30}],
            "soundings": [{"layer_id": "s", "distance": -1, "colour": "pink", "draw_to": 7,
                           "draw_depth": -3, "curve": "yes", "method": 5},
                          {"layer_id": "t", "distance": 1e9, "colour": "#ff0000",
                           "draw_to": "auto", "draw_depth": 12},
                          {"layer_id": ""}, "junk"]}
    s = ContextSettings.from_json(json.dumps(data))
    assert s.soundings == [SoundingSetting("s"),
                           SoundingSetting("t", draw_to="auto", draw_depth=12.0)]
    assert s.boreholes == [BoreholeSetting("b", "bid", column_px=30)]


def test_sounding_entries_leave_the_legacy_borehole_keys_alone():
    from groundwork_geophysics.core.context_settings import SoundingSetting
    data = json.loads(ContextSettings(soundings=[SoundingSetting("s")]).to_json())
    assert data["borehole"] is None and data["band"] is None
    assert data["soundings"][0]["layer_id"] == "s"


def test_sounding_curve_key():
    from groundwork_geophysics.core.context_settings import SoundingSetting, sounding_curve_key
    t = SoundingSetting("pts", log_layer_id="lay", value_field="resistivity")
    assert sounding_curve_key(t) == curve_key("lay", "resistivity") == "lay:resistivity"


# -- labels, curve track and the own colour scale -------------------------------------------
def test_labels_track_and_own_scale_round_trip():
    from groundwork_geophysics.core.context_settings import SoundingSetting, own_scale
    scale = {"cmap": "viridis", "vmin": 5.0, "vmax": 500.0, "log": True, "ramp": "",
             "lut": None}
    t = SoundingSetting("pts", colour="own", scale=scale, labels=["name", "distance"],
                        track_px=90)
    b = BoreholeSetting("b", "bid", labels=[], track_px=60)
    back = ContextSettings.from_json(ContextSettings(boreholes=[b], soundings=[t]).to_json())
    assert back.soundings == [t] and back.boreholes == [b]
    assert back.boreholes[0].labels == []                    # no label at all is kept
    got = own_scale(back.soundings[0])
    assert (got.cmap, got.vmin, got.vmax, got.log) == ("viridis", 5.0, 500.0, True)


def test_older_entries_label_with_the_name_and_bad_values_fall_back():
    from groundwork_geophysics.core.context_settings import SoundingSetting, own_scale
    data = {"version": 5,
            "boreholes": [{"layer_id": "b", "id_field": "bid"}],
            "soundings": [{"layer_id": "s", "labels": ["distance", "x", "name"],
                           "track_px": 5000, "colour": "own", "scale": "blue"},
                          {"layer_id": "t", "labels": "name", "colour": "own",
                           "scale": {"cmap": "nope", "vmin": 1, "vmax": 2, "log": True}}]}
    s = ContextSettings.from_json(json.dumps(data))
    assert s.boreholes[0].labels == ["name"] and s.boreholes[0].track_px == 30
    first, second = s.soundings
    assert first.labels == ["name", "distance"] and first.track_px == 30   # order, range
    assert first.scale is None and own_scale(first) is None
    assert second.labels == ["name"] and own_scale(second) is None         # unusable scale


def test_label_lines_say_the_chosen_parts():
    from groundwork_geophysics.core.context import ProjectedPoint, label_lines
    p = ProjectedPoint(287.6, -8.8, "L5-40-4", "sounding")
    assert label_lines(p, ("name",), 730.2) == ["L5-40-4"]
    lines = label_lines(p, ("name", "elevation", "distance"), 730.24)
    assert lines[0] == "L5-40-4" and lines[1].endswith(" m") and "730" in lines[1]
    assert lines[2].startswith("288 m, ") and lines[2].endswith("9 m")
    assert label_lines(p, ("elevation", "distance"), None) == [lines[2]]   # height unknown
    assert label_lines(p, (), 730.2) == []
