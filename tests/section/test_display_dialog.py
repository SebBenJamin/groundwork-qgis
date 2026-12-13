"""Per-layer display settings: mode, contours and coverage, edited in one Display dialog."""
from dataclasses import replace

import numpy as np
import pytest


def _layer(store_with_model, coverage=None):
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    layer = prov.layers(p.id)[0]
    if coverage is not None:
        layer.mesh.coverage = coverage(layer.mesh)
    return prov, layer


def test_style_defaults_and_copy():
    from groundwork_geophysics.section.data import DISPLAY_MODES, LayerStyle, _copy_style
    s = LayerStyle()
    assert (s.mode, s.contour_step, s.grid_cell, s.fade_coverage, s.coverage_threshold,
            s.fade_mode) == ("cells", None, None, False, None, "fade")
    assert DISPLAY_MODES == ("cells", "smooth", "contours", "smooth+contours")
    c = _copy_style(replace(s, mode="smooth", contour_step=0.5))
    assert (c.mode, c.contour_step) == ("smooth", 0.5)


def test_dialog_round_trip(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model)
    dlg = DisplayDialog(None, layer)
    dlg.mode_combo.setCurrentIndex(dlg.mode_combo.findData("smooth+contours"))
    dlg.auto_step.setChecked(False)
    dlg.step_spin.setValue(0.5)
    got = []
    dlg.applied_style.connect(got.append)
    assert dlg.apply()
    s = got[0]
    assert (s.mode, s.contour_step) == ("smooth+contours", 0.5)
    assert s.scale is not None


def test_coverage_group_disabled_without_coverage(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model)
    assert not DisplayDialog(None, layer).coverage_group.isEnabled()
    _prov, layer = _layer(store_with_model, coverage=lambda m: np.linspace(-3, 0, len(m.values)))
    dlg = DisplayDialog(None, layer)
    assert dlg.coverage_group.isEnabled()
    dlg.fade_check.setChecked(True)
    dlg.blank_radio.setChecked(True)
    s = dlg.style()
    assert s.fade_coverage and s.fade_mode == "blank" and s.coverage_threshold is not None


def test_row_menu_has_display(qgis_app, store_with_model):
    from groundwork_geophysics.section.layer_list import LayerList
    prov, layer = _layer(store_with_model)
    ll = LayerList()
    try:
        ll.set_layers(prov, [layer])
        texts = [a.text() for a in ll.row_menu(layer.dataset.id).actions()]
        assert texts[0] == "Display…" and "Remove from Profile…" in texts
        ll.set_display(layer.dataset.id, mode="contours")
        assert prov.style(layer.dataset.id).mode == "contours"
    finally:
        ll.deleteLater()


# -- interpolation of the smooth field ---------------------------------------------------------
def _with(layer, **style):
    return replace(layer, style=replace(layer.style, **style))


def test_interpolation_round_trips_through_the_dialog(qgis_app, store_with_model):
    from groundwork_geophysics.core.interpolators import Interpolation
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model)
    chosen = Interpolation(method="kriging", variogram="exponential", range_m=8.0, sill=0.5,
                           nugget=0.01, neighbours=20, anisotropy=4.0)
    dlg = DisplayDialog(None, _with(layer, mode="smooth", interpolation=chosen))
    assert dlg.method_combo.currentData() == "kriging"
    assert dlg.style().interpolation == chosen
    idw = Interpolation(method="idw", power=3.0, neighbours=8)
    dlg = DisplayDialog(None, _with(layer, mode="smooth", interpolation=idw))
    assert dlg.style().interpolation == idw
    spline = Interpolation(method="spline", kernel="cubic", smoothing=0.5)
    dlg = DisplayDialog(None, _with(layer, mode="smooth", interpolation=spline))
    assert dlg.style().interpolation == spline


def test_auto_fields_read_as_none(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model)
    dlg = DisplayDialog(None, _with(layer, mode="smooth"))
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("kriging"))
    got = dlg.style().interpolation
    assert got.method == "kriging"
    assert (got.range_m, got.sill, got.nugget, got.anisotropy, got.neighbours) == (
        None, None, None, None, None)


def test_fit_now_shows_the_fitted_variogram(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model)
    dlg = DisplayDialog(None, _with(layer, mode="smooth"))
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("kriging"))
    dlg.fit_button.click()
    text = dlg.fit_label.text().lower()
    assert "range" in text and "sill" in text and any(c.isdigit() for c in text)


def test_interpolation_is_off_where_no_smooth_field_is_drawn(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model)
    dlg = DisplayDialog(None, _with(layer, mode="cells"))
    assert not dlg.method_combo.isEnabled() and "smooth" in dlg.method_combo.toolTip().lower()
    dlg.mode_combo.setCurrentIndex(dlg.mode_combo.findData("contours"))
    assert dlg.method_combo.isEnabled()


def test_the_dialog_fits_a_laptop_screen_with_kriging(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model, coverage=lambda m: np.linspace(-3, 0, len(m.values)))
    dlg = DisplayDialog(None, _with(layer, mode="smooth"))
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("kriging"))
    dlg.show()
    qgis_app.processEvents()
    try:
        assert dlg.sizeHint().height() <= 580 and dlg.height() <= 580
        assert dlg.fit_button.isVisibleTo(dlg)              # reachable: the groups scroll
    finally:
        dlg.close()


# -- reflection sections ---------------------------------------------------------------------
def test_a_trace_layer_shows_only_what_applies(qgis_app, trace_layer):
    from qgis.PyQt.QtWidgets import QGroupBox

    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    for name in ("display_group", "contours_group", "coverage_group"):
        assert not dlg.findChild(QGroupBox, name).isVisibleTo(dlg), name
    for widget in (dlg.mode_combo, dlg.method_combo, dlg.cell_spin, dlg.fade_check,
                   dlg.log_check, dlg.auto_button):
        assert not widget.isVisibleTo(dlg)
    assert dlg.amplitudes_group.isVisibleTo(dlg) and dlg.ramp_button.isVisibleTo(dlg)
    assert dlg.clip_check.isChecked() and dlg.clip_spin.value() == 98.0
    assert (dlg.clip_spin.minimum(), dlg.clip_spin.maximum(), dlg.clip_spin.decimals()) == (
        0.1, 100.0, 1)
    assert dlg.clip_spin.suffix() == " %"
    assert dlg.max_spin.suffix() == ""          # the file's unit (none), not Ω·m


def test_a_model_has_no_amplitudes_group(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model)
    dlg = DisplayDialog(None, layer)
    assert dlg.amplitudes_group is None and dlg.clip_check is None
    from qgis.PyQt.QtWidgets import QGroupBox
    assert dlg.findChild(QGroupBox, "contours_group").isVisibleTo(dlg)


def test_the_clip_percent_sets_the_limits(qgis_app, trace_layer):
    from groundwork_geophysics.core.trace_section import color_limits
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    dlg.clip_spin.setValue(90.0)
    lo, hi = color_limits(trace_layer.traces.section, 90.0)
    assert (dlg.min_spin.value(), dlg.max_spin.value()) == (round(lo, 3), round(hi, 3))
    s = dlg.style()
    assert s.clip_percent == 90.0
    assert (s.scale.vmin, s.scale.vmax) == pytest.approx((lo, hi), abs=1e-3)


def test_an_option_on_a_large_section_gains_only_a_part_of_it_for_the_limits(
        qgis_app, make_trace_layer, monkeypatch):
    import numpy as np

    from groundwork_geophysics.section import scale_dialog
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    a = np.random.default_rng(2).standard_normal((3000, 1000)).astype(np.float32)
    layer = make_trace_layer(a)
    dlg = DisplayDialog(None, layer)
    seen = []
    real = scale_dialog.display_values

    def spy(section, gain, **kwargs):
        seen.append(section.n_traces)
        return real(section, gain, **kwargs)
    monkeypatch.setattr(scale_dialog, "display_values", spy)
    dlg.agc_check.setChecked(True)
    assert seen and max(seen) < 3000                 # not the whole section
    assert dlg.max_spin.value() > 0


def test_a_typed_limit_is_mirrored_and_ends_the_clip(qgis_app, trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    dlg.max_spin.setValue(5.0)
    s = dlg.style()
    assert (s.scale.vmin, s.scale.vmax) == (-5.0, 5.0) and s.clip_percent is None
    assert not dlg.clip_check.isChecked()
    dlg.min_spin.setValue(-2.0)
    assert dlg.max_spin.value() == 2.0
    dlg.clip_check.setChecked(True)                     # clipping again gives the clip's limits
    assert dlg.style().clip_percent == 98.0 and dlg.max_spin.value() != 2.0


def test_positive_data_keep_their_zero(qgis_app, make_trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    layer = make_trace_layer(np.abs(np.sin(np.arange(550, dtype=np.float32))).reshape(11, 50))
    dlg = DisplayDialog(None, layer)
    assert dlg.min_spin.value() == 0.0
    dlg.max_spin.setValue(0.5)
    assert dlg.min_spin.value() == 0.0 and dlg.style().clip_percent is None
    assert not dlg.polarity_check.isEnabled()
    assert dlg.polarity_check.toolTip() == "The data are never negative"


def test_the_amplitude_options_round_trip(qgis_app, trace_layer):
    from groundwork_geophysics.core.trace_section import DisplayGain, color_limits, display_values
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    # a quarter of the 49 ms record (at most 200 ms)
    assert not dlg.agc_spin.isEnabled() and dlg.agc_spin.value() == 12.0
    assert dlg.agc_spin.suffix() == " ms" and dlg.time_power_check.text() == "Gain with time"
    assert dlg.time_power_spin.value() == 2.0
    dlg.agc_check.setChecked(True)
    dlg.agc_spin.setValue(10.0)
    dlg.balance_check.setChecked(True)
    dlg.polarity_check.setChecked(True)
    s = dlg.style()
    assert s.gain == DisplayGain(agc_window=0.01, balance_traces=True, reverse_polarity=True)
    # the limits follow what is shown
    lo, hi = color_limits(display_values(trace_layer.traces.section, s.gain), 98.0)
    assert (s.scale.vmin, s.scale.vmax) == pytest.approx((lo, hi), abs=1e-3)
    again = DisplayDialog(None, replace(trace_layer, style=s))
    assert again.agc_check.isChecked() and again.agc_spin.value() == 10.0
    assert again.style().gain == s.gain


def test_a_long_record_starts_with_a_200_ms_window(qgis_app, make_trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    a = np.sin(np.arange(11 * 2000, dtype=np.float32)).reshape(11, 2000)      # 2 s
    assert DisplayDialog(None, make_trace_layer(a)).agc_spin.value() == 200.0


def test_with_a_gain_the_limits_say_they_are_as_shown(qgis_app, trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    form = dlg._scale_form
    label = {s: form.labelForField(s) for s in (dlg.min_spin, dlg.max_spin)}
    assert (label[dlg.min_spin].text(), label[dlg.max_spin].text()) == ("Minimum", "Maximum")
    dlg.time_power_check.setChecked(True)
    assert (label[dlg.min_spin].text(), label[dlg.max_spin].text()) == (
        "Minimum (as shown)", "Maximum (as shown)")
    dlg.time_power_check.setChecked(False)
    assert label[dlg.min_spin].text() == "Minimum"


def _duvensee_like(make_trace_layer, amplitude=3000.0):
    """A radar channel as the owner's: 1024 samples of 0.0967 ns, float amplitudes of some
    thousands fading with time, the start look of a radargram without a known antenna."""
    from groundwork_geophysics.core.trace_section import Velocity, place
    from groundwork_geophysics.section.data import _trace_scale, radar_gain
    rng = np.random.default_rng(3)
    step = 0.0967e-9
    t = np.arange(1024) * step
    a = (rng.normal(0, 1, (120, 1024)) * amplitude * np.exp(-t / 20e-9)).astype(np.float32)
    layer = make_trace_layer(amplitudes=a, x=np.arange(120) * 0.0733)
    sec = replace(layer.traces.section, step=step)
    placed = place(sec, 0.0, Velocity(0.072e9))
    ds = replace(layer.dataset, kind="gpr_section", reader="segy_radar", source_path="a.sgy")
    st = replace(layer.style, gain=radar_gain(None, 1024 * step), clip_percent=98.0)
    st = replace(st, scale=_trace_scale(placed, st))
    return replace(layer, dataset=ds, traces=placed, style=st)


def test_gain_with_time_on_a_radargram_gives_limits_the_dialog_takes(qgis_app,
                                                                     make_trace_layer):
    # the owner's settings: clip 98 %, dewow 5 ns, background whole line, AGC off, gain with
    # time 2. The limits read 0,000000000000 to 0,000000000000 and Apply was refused
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, _duvensee_like(make_trace_layer))
    got = []
    dlg.applied_style.connect(got.append)
    dlg.agc_check.setChecked(False)
    dlg.dewow_check.setChecked(True)
    dlg.dewow_spin.setValue(5.0)
    dlg.background_check.setChecked(True)
    dlg.time_power_check.setChecked(True)
    dlg.time_power_spin.setValue(2.0)
    lo, hi = dlg._limits
    assert hi > 1.0 and lo == -hi                     # t in ns: about the file's size times t²
    assert dlg.max_spin.value() > 0 and dlg.min_spin.value() < 0
    assert dlg.range_problem() == "" and dlg.apply()
    assert (got[-1].scale.vmin, got[-1].scale.vmax) == (lo, hi)
    dlg.time_power_spin.setValue(5.0)                 # the strongest power: the fields hold it
    assert dlg.max_spin.value() == pytest.approx(dlg._limits[1]) and dlg.apply()
    dlg.deleteLater()


def test_the_clip_takes_amplitudes_below_the_fields_decimals(qgis_app, make_trace_layer):
    # a file of tiny amplitudes: the fields round them to 0, the clip's exact limits still hold
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    layer = _duvensee_like(make_trace_layer, amplitude=1e-15)
    dlg = DisplayDialog(None, layer)
    got = []
    dlg.applied_style.connect(got.append)
    dlg.agc_check.setChecked(False)
    lo, hi = dlg._limits
    assert 0 < hi < 1e-13 and dlg.max_spin.value() == 0.0
    assert dlg.apply() and (got[-1].scale.vmin, got[-1].scale.vmax) == (lo, hi)
    dlg.clip_check.setChecked(False)                  # typed limits are read from the fields
    assert "Maximum must be above minimum" in dlg.range_problem()
    dlg.deleteLater()


def test_large_amplitudes_show_no_decimals(qgis_app, make_trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    a = (np.sin(np.arange(550, dtype=np.float32)) * 5000.0).reshape(11, 50)
    dlg = DisplayDialog(None, make_trace_layer(a))
    assert dlg.max_spin.decimals() == 0 and dlg.min_spin.decimals() == 0
    assert DisplayDialog(None, make_trace_layer()).max_spin.decimals() >= 1


def test_paint_muted_zones_is_a_tick_of_its_own(qgis_app, trace_layer, store_with_model):
    from qgis.PyQt.QtWidgets import QCheckBox

    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    tick = dlg.findChild(QCheckBox, "show_muted_check")
    assert tick is dlg.show_muted_check and tick.text() == "Paint muted zones"
    assert tick.toolTip() == ("Samples that are zero at the top or bottom of a trace are left "
                              "transparent unless this is ticked.")
    assert not tick.isChecked() and dlg.style().gain == DisplayGain()
    # last of the options, just before the note
    form = dlg.amplitudes_group.layout()
    widgets = [form.itemAt(i).widget() for i in range(form.count())]
    assert widgets.index(tick) == widgets.index(dlg.amplitudes_note) - 1
    tick.setChecked(True)
    s = dlg.style()
    assert s.gain == DisplayGain(show_muted=True) and not s.gain.active()
    again = DisplayDialog(None, replace(trace_layer, style=s))
    assert again.show_muted_check.isChecked() and again.style().gain == s.gain
    _prov, model = _layer(store_with_model)
    assert DisplayDialog(None, model).show_muted_check is None


def test_paint_muted_zones_keeps_the_limits(qgis_app, trace_layer, monkeypatch):
    from groundwork_geophysics.section import scale_dialog
    dlg = scale_dialog.DisplayDialog(None, trace_layer)
    before = (dlg.min_spin.value(), dlg.max_spin.value())
    calls = []
    monkeypatch.setattr(scale_dialog, "display_values", lambda *a: calls.append(a))
    dlg.show_muted_check.setChecked(True)
    assert (dlg.min_spin.value(), dlg.max_spin.value()) == before and calls == []


def test_a_depth_section_speaks_of_depth(qgis_app, make_trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, make_trace_layer(domain="depth"))
    assert dlg.agc_spin.suffix() == " m" and dlg.agc_spin.value() == pytest.approx(4.9)
    assert dlg.time_power_check.text() == "Gain with depth"
    dlg.agc_check.setChecked(True)
    assert dlg.style().gain.agc_window == pytest.approx(4.9)


def test_the_note_says_the_readout_keeps_the_file(qgis_app, trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    assert dlg.amplitudes_note.text() == ("These change the picture only. The readout shows the "
                                          "file's amplitudes.")


def test_the_dialog_reuses_the_drawings_copy(qgis_app, trace_layer, monkeypatch):
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section import display_render, scale_dialog
    from groundwork_geophysics.section.display_render import build_drawing
    gained = replace(trace_layer, style=replace(trace_layer.style,
                                                gain=DisplayGain(balance_traces=True)))
    display_render.clear_cache()
    build_drawing(gained, None)
    calls = []
    monkeypatch.setattr(scale_dialog, "display_values", lambda *a: calls.append(a))
    dlg = scale_dialog.DisplayDialog(None, gained)
    dlg.clip_spin.setValue(80.0)
    assert calls == []
    display_render.clear_cache()


def test_a_trace_dialog_fits_a_laptop_screen(qgis_app, trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    dlg.show()
    qgis_app.processEvents()
    try:
        assert dlg.height() <= 580
        assert dlg.amplitudes_note.isVisibleTo(dlg)
    finally:
        dlg.close()


def test_the_row_menu_of_a_trace_layer(qgis_app, make_trace_layer):
    from groundwork_geophysics.section.layer_list import (APPLY_ALL_TEXT, DISPLAY_TEXT,
                                                          INFO_TEXT, MISFIT_TEXT, REMOVE_TEXT,
                                                          LayerList)
    layer = make_trace_layer()
    ll = LayerList()
    try:
        ll.set_layers(None, [layer])
        texts = [a.text() for a in ll.row_menu(layer.dataset.id).actions() if a.text()]
        assert texts == [DISPLAY_TEXT, INFO_TEXT, APPLY_ALL_TEXT, REMOVE_TEXT]
        assert MISFIT_TEXT not in texts
        assert "amplitude" in ll._rows[layer.dataset.id].scale_button.toolTip().lower()
    finally:
        ll.deleteLater()


def test_a_trace_row_shows_its_clip(qgis_app, make_trace_layer):
    # a percent the user chose, never numbers from another section or a stale gain
    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section.layer_list import _scale_text, clip_text
    from groundwork_geophysics.section.readout import format_value
    layer = make_trace_layer(scale=ColorScale("gray", -500.0, 500.0, False),
                             gain=DisplayGain(agc_window=0.01))
    assert _scale_text(layer) == "clip 98 % · AGC"
    assert clip_text(97.25) == "clip 97.2 %" or clip_text(97.25) == "clip 97.3 %"
    assert clip_text(0.1) == "clip 0.1 %" and clip_text(100.0) == "clip 100 %"
    typed = replace(layer, style=replace(layer.style, clip_percent=None))
    assert _scale_text(typed) == f"{format_value(-500.0)}–{format_value(500.0)} · AGC"


@pytest.mark.parametrize("gain, text", [
    ({}, "clip 98 %"), ({"agc_window": 0.2, "time_power": 2.0}, "clip 98 % · AGC"),
    ({"time_power": 2.0}, "clip 98 % · gain"), ({"balance_traces": True}, "clip 98 % · gain"),
    ({"reverse_polarity": True}, "clip 98 %")])
def test_a_trace_row_names_its_gain(qgis_app, make_trace_layer, gain, text):
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section.layer_list import _scale_text
    assert _scale_text(make_trace_layer(gain=DisplayGain(**gain))) == text


def test_the_first_scale_never_builds_a_gained_copy(make_trace_layer, monkeypatch):
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section import data
    calls = []
    real = data.display_values
    monkeypatch.setattr(data, "display_values", lambda *a: calls.append(a) or real(*a))
    layer = make_trace_layer(gain=DisplayGain(agc_window=0.01))
    assert layer.style.scale.cmap == "gray" and calls == []


@pytest.mark.parametrize("kind", ["model", "section"])
def test_the_help_button_opens_the_page_for_the_layer(qgis_app, store_with_model, trace_layer,
                                                      monkeypatch, kind):
    from qgis.PyQt.QtGui import QDesktopServices
    from qgis.PyQt.QtWidgets import QDialogButtonBox

    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    from groundwork_geophysics.ui.help import help_url
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl",
                        staticmethod(lambda url: opened.append(url.toString()) or True))
    layer = trace_layer if kind == "section" else _layer(store_with_model)[1]
    dlg = DisplayDialog(None, layer)
    (box,) = dlg.findChildren(QDialogButtonBox)
    box.button(QDialogButtonBox.StandardButton.Help).click()
    assert opened == [help_url("trace_display" if kind == "section" else "display")]


# -- radar filters (dewow, background) and every trace layer ---------------------------------
def _radar_layer(make_trace_layer, **style):
    """The 11 x 50 section as a radargram: 1 ns samples, its dataset a GPR section."""
    from groundwork_geophysics.core.trace_section import place, Velocity
    layer = make_trace_layer(**style)
    sec = replace(layer.traces.section, step=1e-9)
    placed = place(sec, 500.0, Velocity(1.0e8))
    ds = replace(layer.dataset, kind="gpr_section", reader="gssi_dzt", source_path="a.dzt")
    return replace(layer, dataset=ds, traces=placed)


def test_the_help_button_of_a_radargram_opens_the_gpr_page(qgis_app, make_trace_layer,
                                                           monkeypatch):
    from qgis.PyQt.QtGui import QDesktopServices
    from qgis.PyQt.QtWidgets import QDialogButtonBox

    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    from groundwork_geophysics.ui.help import help_url
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl",
                        staticmethod(lambda url: opened.append(url.toString()) or True))
    dlg = DisplayDialog(None, _radar_layer(make_trace_layer))
    (box,) = dlg.findChildren(QDialogButtonBox)
    box.button(QDialogButtonBox.StandardButton.Help).click()
    assert opened == [help_url("gpr_display")]


def test_the_two_filters_come_first_in_processing_order(qgis_app, trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    form = dlg.amplitudes_group.layout()
    widgets = [form.itemAt(i).widget() for i in range(form.count())]
    order = [dlg.dewow_check, dlg.dewow_spin, dlg.background_check, dlg.background_combo,
             dlg.background_spin, dlg.agc_check]
    assert [widgets.index(w) for w in order] == sorted(widgets.index(w) for w in order)
    assert dlg.dewow_check.text() == "Remove drift (dewow)"
    assert dlg.background_check.text() == "Remove background"
    assert [dlg.background_combo.itemText(i) for i in range(dlg.background_combo.count())] == [
        "Whole line", "Moving window"]
    assert form.labelForField(dlg.dewow_spin).text() == "Window"
    assert form.labelForField(dlg.background_spin).text() == "Traces"
    assert not dlg.dewow_check.isChecked() and not dlg.dewow_spin.isEnabled()
    assert not dlg.background_check.isChecked() and not dlg.background_combo.isEnabled()
    assert dlg.style().gain == trace_layer.style.gain


@pytest.mark.parametrize("which, unit", [("seismic", " ms"), ("depth", " m"), ("radar", " ns")])
def test_the_windows_speak_the_layers_unit(qgis_app, make_trace_layer, which, unit):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    layer = (_radar_layer(make_trace_layer) if which == "radar" else
             make_trace_layer(domain="depth" if which == "depth" else "time"))
    dlg = DisplayDialog(None, layer)
    assert dlg.dewow_spin.suffix() == unit and dlg.agc_spin.suffix() == unit


def test_the_filters_round_trip_and_keep_every_field(qgis_app, make_trace_layer):
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    layer = _radar_layer(make_trace_layer)
    dlg = DisplayDialog(None, layer)
    dlg.dewow_check.setChecked(True)
    dlg.dewow_spin.setValue(7.5)
    dlg.background_check.setChecked(True)
    dlg.background_combo.setCurrentIndex(1)
    dlg.background_spin.setValue(5)
    dlg.agc_check.setChecked(True)
    dlg.agc_spin.setValue(20.0)
    g = dlg.style().gain
    assert g.dewow_window == pytest.approx(7.5e-9) and g.agc_window == pytest.approx(20e-9)
    assert (g.background, g.background_traces) == ("window", 5)
    again = DisplayDialog(None, replace(layer, style=dlg.style()))
    assert again.dewow_check.isChecked() and again.dewow_spin.value() == pytest.approx(7.5)
    assert again.background_combo.currentIndex() == 1 and again.background_spin.value() == 5
    assert again.style().gain == g
    whole = DisplayGain(dewow_window=3e-9, background="all", background_traces=9,
                        time_power=1.0, show_muted=True)
    kept = DisplayDialog(None, replace(layer, style=replace(layer.style, gain=whole)))
    assert kept.style().gain == whole                   # nothing it shows is lost


def test_the_band_pass_sits_between_dewow_and_background(qgis_app, trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    form = dlg.amplitudes_group.layout()
    widgets = [form.itemAt(i).widget() for i in range(form.count())]
    order = [dlg.dewow_check, dlg.band_check, dlg.band_row, dlg.background_check]
    assert [widgets.index(w) for w in order] == sorted(widgets.index(w) for w in order)
    assert dlg.band_check.text() == "Band-pass"
    assert form.labelForField(dlg.band_row).text() == "From"
    assert dlg.band_low_spin.suffix() == " Hz" and dlg.band_high_spin.suffix() == " Hz"
    assert not dlg.band_check.isChecked() and not dlg.band_low_spin.isEnabled()
    assert dlg.style().gain == trace_layer.style.gain


def _antenna(layer, mhz):
    return replace(layer, dataset=replace(layer.dataset, provenance={"frequency_mhz": mhz}))


def test_ticking_the_band_pass_of_a_radargram_proposes_the_antennas_band(qgis_app,
                                                                         make_trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, _antenna(_radar_layer(make_trace_layer), 100.0))
    assert dlg.band_low_spin.suffix() == " MHz"
    assert dlg.band_low_spin.value() == 0 and dlg.band_low_spin.text().strip() != "0"
    dlg.band_check.setChecked(True)
    assert (dlg.band_low_spin.value(), dlg.band_high_spin.value()) == (50.0, 200.0)
    g = dlg.style().gain
    assert g.band_low == pytest.approx(50e6) and g.band_high == pytest.approx(200e6)
    again = DisplayDialog(None, replace(_radar_layer(make_trace_layer), style=dlg.style()))
    assert again.band_check.isChecked() and again.band_high_spin.value() == 200.0
    assert again.style().gain == g


def test_a_band_pass_above_half_the_sampling_rate_says_so(qgis_app, trace_layer):
    from groundwork_geophysics.core.numbers import fmt_trim
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)              # 1 ms samples: 500 Hz
    dlg.band_check.setChecked(True)
    dlg.band_low_spin.setValue(600.0)
    dlg.band_high_spin.setValue(900.0)
    assert not dlg.apply()
    assert dlg.message.text() == (f"The band-pass's From must lie below {fmt_trim(500.0, 1)} Hz, "
                                  "half the sampling rate of this section: above it the "
                                  "band-pass does nothing.")
    dlg.band_low_spin.setValue(100.0)
    assert dlg.apply()


def test_a_band_pass_without_both_corners_is_not_applied(qgis_app, trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)              # seismic: no antenna to propose from
    dlg.band_check.setChecked(True)
    assert dlg.band_low_spin.value() == 0 and dlg.band_high_spin.value() == 0
    with pytest.raises(ValueError, match="both"):
        dlg.style()
    assert not dlg.apply() and "both" in dlg.message.text()
    dlg.band_low_spin.setValue(60.0)
    dlg.band_high_spin.setValue(10.0)
    with pytest.raises(ValueError, match="below"):
        dlg.style()
    dlg.band_low_spin.setValue(10.0)
    dlg.band_high_spin.setValue(60.0)
    g = dlg.style().gain
    assert (g.band_low, g.band_high) == (10.0, 60.0)


def test_a_depth_section_offers_no_band_pass(qgis_app, make_trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, make_trace_layer(domain="depth"))
    assert not dlg.band_check.isEnabled() and "depth" in dlg.band_check.toolTip()


def test_show_down_to_is_empty_for_the_whole_record_and_takes_a_depth(qgis_app, trace_layer):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, trace_layer)
    assert dlg.depth_edit.text() == "" and dlg.depth_edit.placeholderText() == "Whole record"
    assert dlg.style().max_depth is None
    dlg.depth_edit.setText("8")
    assert dlg.style().max_depth == 8.0
    again = DisplayDialog(None, replace(trace_layer, style=dlg.style()))
    assert again.depth_edit.text() == "8" and again.style().max_depth == 8.0
    for text in ("0", "-2", "abc"):
        dlg.depth_edit.setText(text)
        with pytest.raises(ValueError, match="greater than 0"):
            dlg.style()
        assert not dlg.apply() and "empty for the whole record" in dlg.message.text()
    dlg.depth_edit.clear()                               # one step back to the whole record
    assert dlg.style().max_depth is None


def test_a_model_has_no_depth_limit(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, _layer(store_with_model)[1])
    assert getattr(dlg, "depth_edit", None) is None


def test_a_model_has_no_filters(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, _layer(store_with_model)[1])
    assert getattr(dlg, "dewow_check", None) is None


@pytest.mark.parametrize("gain, text", [
    ({"dewow_window": 0.002}, "clip 98 % · dewow"),
    ({"dewow_window": 0.002, "background": "all", "agc_window": 0.02},
     "clip 98 % · dewow · background · AGC"),
    ({"band_low": 5.0e7, "band_high": 2.0e8, "background": "all", "agc_window": 0.02},
     "clip 98 % · band-pass · background · AGC"),
    ({"dewow_window": 0.002, "band_low": 10.0}, "clip 98 % · dewow · band-pass"),
    ({"background": "window", "background_traces": 5, "time_power": 1.0},
     "clip 98 % · background · gain")])
def test_a_trace_row_names_its_filters(qgis_app, make_trace_layer, gain, text):
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section.layer_list import _scale_text
    assert _scale_text(make_trace_layer(gain=DisplayGain(**gain))) == text


def test_every_display_setting_reaches_the_layer():
    """Display… OK copies these fields into the layer's style: a setting left out is shown
    in the dialog but never drawn. Only the visibility and opacity are set elsewhere."""
    from dataclasses import fields

    from groundwork_geophysics.section.data import LayerStyle
    from groundwork_geophysics.section.layer_list import DISPLAY_FIELDS
    assert set(DISPLAY_FIELDS) == {f.name for f in fields(LayerStyle)} - {"visible", "opacity"}


def test_a_trace_row_names_its_depth_limit(qgis_app, make_trace_layer):
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section.layer_list import _scale_text
    layer = make_trace_layer(gain=DisplayGain(agc_window=0.02), max_depth=8.0)
    assert _scale_text(layer) == "clip 98 % · AGC · to 8 m"
    assert _scale_text(make_trace_layer(max_depth=2.5)) == "clip 98 % · to 2.5 m"


def test_the_filters_are_kept_in_the_project(qgis_app):
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section.data import LayerStyle
    from groundwork_geophysics.section.style_store import styles_from_json, styles_to_json
    gain = DisplayGain(dewow_window=7e-9, background="window", background_traces=101,
                       agc_window=2e-8)
    back = styles_from_json(styles_to_json({"g1": LayerStyle(gain=gain)}))
    assert back["g1"].gain == gain


def test_the_moving_window_reads_in_metres_with_its_traces(qgis_app, make_trace_layer):
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    gain = DisplayGain(background="window", background_traces=5)
    layer = _radar_layer(make_trace_layer, gain=gain)           # traces 10 m apart
    dlg = DisplayDialog(None, layer)
    dlg.show()
    spin = dlg.background_m_spin
    assert spin.isVisibleTo(dlg) and not dlg.background_spin.isVisibleTo(dlg)
    assert spin.suffix() == " m" and spin.value() == pytest.approx(50.0)
    assert dlg.amplitudes_group.layout().labelForField(dlg.background_row).text() == "Window"
    assert dlg.background_count.text() == "5 traces"
    spin.setValue(30.0)
    assert dlg.style().gain.background_traces == 3 and dlg.background_count.text() == "3 traces"
    spin.setValue(72.0)
    assert dlg.style().gain.background_traces == 7
    dlg.close()


def test_without_a_trace_spacing_the_window_is_in_traces(qgis_app, make_trace_layer):
    import numpy as np

    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    layer = _radar_layer(make_trace_layer)
    layer = replace(layer, traces=replace(layer.traces, section=replace(
        layer.traces.section, x=np.zeros(layer.traces.section.n_traces))))
    dlg = DisplayDialog(None, layer)
    dlg.show()
    assert dlg.background_spin.isVisibleTo(dlg) and not dlg.background_m_spin.isVisibleTo(dlg)
    dlg.close()


def test_grid_cell_note_says_when_a_coarser_cell_is_used(qgis_app, store_with_model):
    from groundwork_geophysics.core.gridding import grid_cell_used
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model)
    dlg = DisplayDialog(None, layer)
    dlg.mode_combo.setCurrentIndex(dlg.mode_combo.findData("smooth"))
    dlg.auto_cell.setChecked(False)
    dlg.cell_spin.setValue(10.0)
    assert dlg.cell_note.text() == "" and dlg.cell_note.isHidden()
    dlg.cell_spin.setValue(0.01)                    # as the user types: no Apply needed
    used = grid_cell_used(layer.mesh, 0.01)
    assert used > 0.01
    from groundwork_geophysics.core.numbers import fmt_trim
    assert dlg.cell_note.text() == (f"Drawn at {fmt_trim(used, 2)} m: the grid is limited "
                                    "to 250 000 points.")
    assert not dlg.cell_note.isHidden()
    dlg.auto_cell.setChecked(True)                  # the automatic cell: no note
    assert dlg.cell_note.isHidden()


def _fill_display_layer(fill=True, coverage=True):
    from groundwork_geophysics.core.dataset_types import FILL_KIND
    from groundwork_geophysics.core.model import Dataset
    from groundwork_geophysics.core.soundings import FillColumn, fill_mesh
    from groundwork_geophysics.section.data import LayerStyle, SectionLayer
    cols = [FillColumn(s, 0.0, 100.0, np.array([0.0, 4.0]), np.array([10.0, 100.0]), 10.0,
                       6.0 if coverage else None) for s in (0.0, 10.0, 20.0)]
    kind = FILL_KIND if fill else "ert_model"
    d = Dataset("f1", "p1", "", kind, "", 0.0, "", "soundings_fill", {"layer_id": "pts"}, {},
                name="TEM soundings, filled")
    return SectionLayer(d, fill_mesh(cols, None), LayerStyle(), None)


def test_a_fill_has_its_gap_row_with_auto_as_the_empty_state(qgis_app, store_with_model):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, _fill_display_layer())
    dlg.show()
    try:
        spin = dlg.gap_spin
        assert spin.isVisibleTo(dlg) and spin.suffix() == " m"
        assert spin.text() == "Auto" and spin.specialValueText() == "Auto"
        assert "three times the usual distance between the soundings" in spin.toolTip()
        assert dlg.style().fill_gap is None
        spin.setValue(12.5)
        assert dlg.style().fill_gap == 12.5
        spin.setValue(0.004)                    # never below a centimetre: a gap of 0 is Auto
        assert dlg.style().fill_gap is None
        spin.setValue(12.5)
        spin.clear()                            # the clear button: back to Auto
        assert spin.value() == spin.clearValue() == 0.0 and dlg.style().fill_gap is None
        assert spin.text() == "Auto"
        cells = dlg.mode_combo.itemText(dlg.mode_combo.findData("cells"))
        assert cells == "Cells"
        assert dlg.fade_check.text() == "Fade below the depth of investigation"
        assert dlg.coverage_group.isEnabled() and not dlg.threshold_spin.isVisibleTo(dlg)
    finally:
        dlg.close()
    _prov, layer = _layer(store_with_model)
    model = DisplayDialog(None, layer)
    model.show()
    try:
        assert not model.gap_spin.isVisibleTo(model)
        assert model.fade_check.text() == "Fade where coverage is low"
        cells = model.mode_combo.itemText(model.mode_combo.findData("cells"))
        assert cells == "Cells (as inverted)"
        assert model.style().fill_gap is None
    finally:
        model.close()


def test_a_fill_without_a_doi_says_why_it_cannot_fade(qgis_app):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, _fill_display_layer(coverage=False))
    assert not dlg.coverage_group.isEnabled()
    assert dlg.coverage_group.toolTip() == ("These soundings have no depth of investigation "
                                            "(DOI)")


def test_a_fill_dialog_fits_a_laptop_screen(qgis_app):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, _fill_display_layer())
    dlg.show()
    qgis_app.processEvents()
    assert dlg.height() <= 580
    dlg.close()


def test_a_fill_reads_linear_and_shows_its_doi_switch_before_the_contours(qgis_app):
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, _fill_display_layer())
    try:
        assert dlg.method_combo.itemText(dlg.method_combo.findData("linear")) == "Linear"
        column = dlg._page.layout()
        order = [column.itemAt(i).widget() for i in range(column.count())]
        assert order.index(dlg.coverage_group) < order.index(dlg.contours_group)
    finally:
        dlg.close()
    model = DisplayDialog(None, _fill_display_layer(fill=False))
    try:
        assert model.method_combo.itemText(model.method_combo.findData("linear")) == \
            "Linear (mesh)"
    finally:
        model.close()


def test_a_fills_interpolation_is_set_up_from_its_soundings(qgis_app):
    """The automatic stretch shown, its tooltip, the neighbours' tooltip and Fit Now all
    speak of the fill's soundings: the methods work on them, not on the fill's blocks."""
    from groundwork_geophysics.section.scale_dialog import (ANISO_AUTO_TIP, DisplayDialog,
                                                            FILL_ANISO_AUTO_TIP,
                                                            FILL_NEIGHBOURS_TIP, NEIGHBOURS_TIP)
    layer = _fill_display_layer()
    dlg = DisplayDialog(None, layer)
    try:
        assert dlg.auto_aniso.isChecked()
        assert dlg.aniso_spin.value() == pytest.approx(layer.mesh.samples.aspect, abs=0.01)
        assert dlg.auto_aniso.toolTip() == FILL_ANISO_AUTO_TIP
        assert dlg.idw_neighbours.toolTip() == FILL_NEIGHBOURS_TIP
        dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("kriging"))
        dlg.fit_variogram_now()
        text = dlg.fit_label.text()
        assert text.startswith("Range ") and "Cannot fit" not in text
        assert f"anisotropy {layer.mesh.samples.aspect:.3g}"[:14] in text
    finally:
        dlg.close()
    from dataclasses import replace
    plain = _fill_display_layer(fill=False)
    plain.mesh = replace(plain.mesh, samples=None)      # a model: cells only
    model = DisplayDialog(None, plain)
    try:
        assert model.auto_aniso.toolTip() == ANISO_AUTO_TIP
        assert model.idw_neighbours.toolTip() == NEIGHBOURS_TIP
    finally:
        model.close()


def test_a_fill_has_the_columns_switch_and_a_model_has_none(qgis_app):
    from dataclasses import replace

    from groundwork_geophysics.section.scale_dialog import COLUMNS_TEXT, DisplayDialog
    layer = _fill_display_layer()
    dlg = DisplayDialog(None, layer)
    try:
        box = dlg.columns_check
        assert box.text() == COLUMNS_TEXT and box.isChecked() and not box.isHidden()
        assert dlg.style().fill_columns
        box.setChecked(False)
        assert not dlg.style().fill_columns
    finally:
        dlg.close()
    layer.style = replace(layer.style, fill_columns=False)
    again = DisplayDialog(None, layer)
    try:
        assert not again.columns_check.isChecked()
    finally:
        again.close()
    model = DisplayDialog(None, _fill_display_layer(fill=False))
    try:
        assert model.columns_check.isHidden() and model.style().fill_columns
    finally:
        model.close()


# -- keyboard order and the range error (usability review of 0.19.0) -----------------------
def test_tab_follows_the_display_dialog_of_a_model(qgis_app, store_with_model, reading_order):
    """It opened on OK and Tab visited the buttons before the fields."""
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    _prov, layer = _layer(store_with_model)
    dlg = DisplayDialog(None, layer)
    reading_order(dlg)
    assert qgis_app.focusWidget() is dlg.ramp_button
    dlg.close()


def test_tab_follows_the_display_dialog_of_a_radargram(qgis_app, make_trace_layer,
                                                       reading_order):
    """"Clip at" (shown above Minimum) was reached after Maximum."""
    from groundwork_geophysics.section.scale_dialog import DisplayDialog
    dlg = DisplayDialog(None, _radar_layer(make_trace_layer))
    chain = reading_order(dlg)
    assert chain.index(dlg.clip_check) < chain.index(dlg.min_spin) < chain.index(dlg.max_spin)
    dlg.close()


def test_a_maximum_below_the_minimum_is_said_in_words_beside_them(qgis_app, store_with_model):
    from qgis.PyQt.QtCore import QLocale

    from groundwork_geophysics.section.scale_dialog import DisplayDialog, RangeError
    QLocale.setDefault(QLocale(QLocale.Language.German, QLocale.Country.Germany))
    try:
        _prov, layer = _layer(store_with_model)
        dlg = DisplayDialog(None, layer)
        dlg.min_spin.setValue(500.0)
        dlg.max_spin.setValue(10.0)
        assert not dlg.apply()
        text = dlg.range_note.text()
        assert text == (f"Maximum must be above minimum ({dlg.max_spin.text()} is not above "
                        f"{dlg.min_spin.text()}).")
        assert "10,000 Ω·m" in text and "500,000 Ω·m" in text and "vmax" not in text
        assert dlg.range_note.isVisibleTo(dlg) and not dlg.message.isVisibleTo(dlg)
        # beside Minimum and Maximum: the row right under Maximum
        form = dlg._scale_form
        assert form.getWidgetPosition(dlg.range_note)[0] == \
            form.getWidgetPosition(dlg.max_spin)[0] + 1
        with pytest.raises(RangeError):
            dlg.scale()
        dlg.max_spin.setValue(1000.0)                     # put right: the note goes at once
        assert not dlg.range_note.isVisibleTo(dlg)
        assert dlg.apply()
    finally:
        QLocale.setDefault(QLocale.c())


def test_the_colour_scale_keeps_its_own_error_for_code():
    from groundwork_geophysics.core.colors import ColorScale
    with pytest.raises(ValueError, match="vmax"):
        ColorScale("gray", 10, 1)
