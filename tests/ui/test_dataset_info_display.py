"""Dataset info… of a radargram names the display steps its picture is shown with, in the
words of the Layers list and the Display dialog, and says that the file's traces are
unchanged; for a channel of an array radar, that the look is the swath's."""
from dataclasses import replace

import numpy as np
import pytest

from groundwork_geophysics.core.colors import ColorScale
from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations
from groundwork_geophysics.core.trace_section import DisplayGain
from groundwork_geophysics.section.data import LayerStyle, SectionDataProvider
from groundwork_geophysics.section.layer_list import (DISPLAY_ONLY, DISPLAY_SWATH,
                                                      display_steps, trace_look_text)
from groundwork_geophysics.store.gpkg_store import ProjectStore
from gpr_files import write_dzt

NS = 1e-9
GREY = ColorScale("gray", -500.0, 500.0, False)


def _style(**kw) -> LayerStyle:
    return LayerStyle(scale=GREY, **kw)


# -- the words -------------------------------------------------------------------------------
def test_the_steps_are_named_in_processing_order_with_their_settings(qgis_app):
    gain = DisplayGain(dewow_window=7.4 * NS, band_low=135e6, band_high=540e6,
                       background="all", agc_window=18.5 * NS)
    text = display_steps(_style(gain=gain), time_zero=3.7 * NS)
    assert text == ("time zero 3.7 ns, dewow 7.4 ns, band-pass 135–540 MHz, "
                    "background (whole line), AGC 18.5 ns; clip 98 %")


def test_the_words_are_those_of_the_layers_list(qgis_app):
    """Every word of the row's summary ("clip 98 % · band-pass · background · AGC") is in
    the line, so the two are read as the same thing."""
    for gain in (DisplayGain(band_low=50e6, band_high=200e6, background="window",
                             background_traces=21, agc_window=40 * NS),
                 DisplayGain(dewow_window=10 * NS, time_power=1.5),
                 DisplayGain(balance_traces=True), DisplayGain()):
        style = _style(gain=gain, clip_percent=97.5)
        line = display_steps(style, time_zero=0.0)
        for word in trace_look_text(style.clip_percent, style.gain, style.scale).split(" · "):
            assert word in line, (word, line)


def test_each_setting_is_said_as_the_display_dialog_shows_it(qgis_app):
    window = DisplayGain(background="window", background_traces=21)
    assert "background (moving window, 21 traces)" in display_steps(_style(gain=window))
    assert "gain with time (power 1.5)" in display_steps(_style(gain=DisplayGain(time_power=1.5)))
    assert "gain with depth (power 2)" in display_steps(
        _style(gain=DisplayGain(time_power=2.0)), depth=True)
    both = DisplayGain(balance_traces=True, reverse_polarity=True)
    assert display_steps(_style(gain=both)) == (
        "gain (traces balanced against each other), polarity swapped; clip 98 %")
    assert "(power 2), traces balanced against each other" in display_steps(
        _style(gain=DisplayGain(time_power=2.0, balance_traces=True)))
    assert display_steps(_style(gain=DisplayGain(band_low=100e6))).startswith(
        "band-pass from 100 MHz")
    assert display_steps(_style(gain=DisplayGain(band_high=800e6))).startswith(
        "band-pass up to 800 MHz")
    # a seismic section: milliseconds and hertz
    seismic = DisplayGain(band_low=20.0, band_high=80.0, agc_window=0.2)
    assert display_steps(_style(gain=seismic), radar=False) == (
        "band-pass 20–80 Hz, AGC 200 ms; clip 98 %")
    assert display_steps(_style(gain=DisplayGain(agc_window=12.5)), radar=False,
                         depth=True) == "AGC 12.5 m; clip 98 %"


def test_typed_limits_and_the_depth_shown_are_said(qgis_app):
    typed = _style(clip_percent=None, max_depth=2.5)
    assert display_steps(typed, time_zero=4 * NS) == (
        "time zero 4 ns; limits -500 to 500, shown down to 2.5 m")
    assert display_steps(_style()) == "clip 98 %"       # nothing on: the clip alone


def test_numbers_follow_the_qgis_locale(qgis_app):
    from qgis.PyQt.QtCore import QLocale
    before = QLocale()
    QLocale.setDefault(QLocale("de_DE"))
    try:
        text = display_steps(_style(gain=DisplayGain(agc_window=18.5 * NS), clip_percent=97.5),
                             time_zero=3.7 * NS)
    finally:
        QLocale.setDefault(before)
    assert text == "time zero 3,7 ns, AGC 18,5 ns; clip 97,5 %"


# -- the dialog ------------------------------------------------------------------------------
def _samples(k: int, n=40, ns=64):
    a = np.random.default_rng(k).integers(-3, 4, (n, ns)).astype(np.int16)
    a[:, 4:7] = [400, -600, 300]
    a[:, 20 + 3 * k:22 + 3 * k] = [300, -300]
    return a


def _store(tmp_path, offsets):
    from groundwork_geophysics import readers
    store = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    p, s = profile_from_stations("P1", "EPSG:25832", np.array([[0, 0, 500.0], [0.8, 0, 500.0]]))
    store.save_profile(p)
    store.save_station_set(s)
    for k, (did, offset) in enumerate(offsets.items()):
        path = write_dzt(tmp_path / f"CH{k + 1:02d}.DZT", _samples(k), 64.0)
        options = {"velocity": 1.0e8, "time_zero": 3.7 * NS}
        if offset is not None:
            options["lateral_offset"] = offset
        mt, sha = file_fingerprint(path)
        store.save_dataset(Dataset(did, p.id, s.id, "gpr_section", str(path), mt, sha, "gssi_dzt",
                                   options, readers.read(path, reader="gssi_dzt").provenance,
                                   name=f"Channel {k + 1}"))
    return store, p


@pytest.fixture
def swath(qgis_app, tmp_path):
    store, p = _store(tmp_path, {"c1": -0.12, "c2": None, "c3": 0.12})
    prov = SectionDataProvider(store)
    prov.layers(p.id)                                   # drawn once: the first look is set
    return store, prov, p


def _dialog(store, prov, dataset_id):
    from groundwork_geophysics.ui.dataset_info_dialog import DatasetInfoDialog
    return DatasetInfoDialog(store, dataset_id, provider=prov)


def test_a_radargrams_details_name_its_display_steps(qgis_app, tmp_path):
    store, p = _store(tmp_path, {"only": None})
    prov = SectionDataProvider(store)
    prov.layers(p.id)
    prov.set_style("only", replace(prov.style("only"), clip_percent=97.0, gain=DisplayGain(
        dewow_window=7.4 * NS, background="all", agc_window=18.5 * NS)))
    dlg = _dialog(store, prov, "only")
    text = dlg.display_label.text()
    assert text == ("Display: time zero 3.7 ns, dewow 7.4 ns, background (whole line), "
                    f"AGC 18.5 ns; clip 97 %. {DISPLAY_ONLY}")
    assert "unchanged" in DISPLAY_ONLY and "swath" not in text
    assert dlg.display_label.wordWrap()


def test_a_channels_details_say_that_the_swath_shares_the_look(swath):
    store, prov, p = swath
    shown = prov.channel_group(p.id).current.dataset_id
    look = replace(prov.style(shown), gain=DisplayGain(background="all"), clip_percent=95.0)
    prov.set_group_style(p.id, look)
    for did in ("c1", "c2", "c3"):                      # the shown channel and the others
        dlg = _dialog(store, prov, did)
        text = dlg.display_label.text()
        assert text == ("Display: time zero 3.7 ns, background (whole line); clip 95 %. "
                        f"{DISPLAY_ONLY} {DISPLAY_SWATH.format(n=3)}")
    prov.set_channels_separate(p.id, True)              # each channel its own look again
    apart = _dialog(store, prov, "c1")
    assert "swath" not in apart.display_label.text()


def test_the_line_follows_the_time_zero_typed_in_the_dialog(swath):
    store, prov, _p = swath
    dlg = _dialog(store, prov, "c2")
    assert "time zero 3.7 ns" in dlg.display_label.text()
    dlg.radar_box.time_zero_edit.setText("5.2")
    dlg.radar_box.time_zero_edit.editingFinished.emit()
    assert "time zero 5.2 ns" in dlg.display_label.text()


def test_the_line_never_widens_the_dialog(qgis_app, swath):
    """A look with every step on gives a long line: it wraps inside the dialog."""
    store, prov, p = swath
    shown = prov.channel_group(p.id).current.dataset_id
    plain = _dialog(store, prov, "c2")
    plain.show()
    qgis_app.processEvents()
    width = plain.width()
    plain.close()
    prov.set_group_style(p.id, replace(prov.style(shown), max_depth=2.5, gain=DisplayGain(
        dewow_window=7.4 * NS, band_low=135e6, band_high=540e6, background="window",
        background_traces=21, time_power=1.5, agc_window=18.5 * NS, balance_traces=True,
        reverse_polarity=True)))
    dlg = _dialog(store, prov, "c2")
    dlg.show()
    qgis_app.processEvents()
    assert len(dlg.display_label.text()) > 250
    assert dlg.width() == width and dlg.width() <= 1000
    assert dlg.display_label.width() <= dlg.width()
    assert dlg.display_label.height() > 2 * dlg.display_label.fontMetrics().height()
    dlg.close()


def test_a_model_and_a_dataset_never_drawn_have_no_display_line(qgis_app, tmp_path,
                                                                 store_with_model):
    from groundwork_geophysics.ui.dataset_info_dialog import DatasetInfoDialog
    st, p, _src = store_with_model
    model = DatasetInfoDialog(st, st.datasets(p.id)[0].id, provider=SectionDataProvider(st))
    assert model.display_label is None
    folder = tmp_path / "radar"
    folder.mkdir()
    store, _q = _store(folder, {"only": None})
    without_provider = DatasetInfoDialog(store, "only")
    assert without_provider.display_label is None
    never_drawn = DatasetInfoDialog(store, "only", provider=SectionDataProvider(store))
    assert never_drawn.display_label is None
