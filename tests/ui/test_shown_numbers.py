"""Numbers the user reads are in QGIS's locale, as the fields beside them show theirs; counts
are grouped like every other count (usability review of 0.19.0)."""
from types import SimpleNamespace

import numpy as np
import pytest

G = "\u202f"                  # the counts' group separator (`numbers.COUNT_GROUP`)


@pytest.fixture
def german(qgis_app):
    from qgis.PyQt.QtCore import QLocale
    QLocale.setDefault(QLocale(QLocale.Language.German, QLocale.Country.Germany))
    yield
    QLocale.setDefault(QLocale.c())


def _dataset(provenance=None, options=None, kind="ert_model"):
    return SimpleNamespace(provenance=provenance or {}, reader_options=options or {}, kind=kind,
                           source_path="", name="d")


def test_cell_sizes_and_velocities_use_the_locale(german):
    from groundwork_geophysics.core.dataset_info import averaged_from_text, cells_text, depth_text
    from groundwork_geophysics.core.trace_section import Velocity
    d = _dataset({"cell": [1.0, 0.5], "cell_file": [0.25, 0.1], "n_points_file": 623241})
    assert cells_text(d) == "1 × 0,5 m"
    assert averaged_from_text(d) == f"averaged from 623{G}241 cells of 0,25 × 0,1 m to 1 × 0,5 m"
    assert Velocity(1500.5).text() == "v = 1500,5 m/s"
    assert Velocity(1500.0).text() == "v = 1500 m/s"
    section = _dataset(options={"velocity": 1500.5, "zero": "datum", "datum": 372.5},
                       kind="refl_section")
    assert depth_text(section) == "depth from v = 1500,5 m/s below 372,5 m"


def test_a_radargrams_velocity_is_said_as_its_field_shows_it(german):
    """The parked fix: 0.112 m/ns, not rounded to 0.11 (done in 3a7a070; kept here)."""
    from groundwork_geophysics.core.dataset_info import depth_text
    radar = _dataset(options={"velocity": 1.12e8}, kind="gpr_section")
    assert depth_text(radar).startswith("depth from v = 0,112 m/ns")


def test_dataset_infos_detected_line_uses_the_locale(german):
    from groundwork_geophysics.ui.dataset_info_dialog import _detected
    d = _dataset({"chi2": 1.234, "n_readings": 1575})
    assert _detected(d) == f"χ² 1,23 · 1{G}575 readings"


def test_the_add_data_summary_counts_readings_like_cells(german):
    from groundwork_geophysics.ui.add_data_dialog import describe

    class Readings:
        a = np.arange(1575.0)
        b, m, n = a + 1, a + 2, a + 3
        has_calculated = False

        def __len__(self):
            return 1575
    result = SimpleNamespace(traces=None, mesh=SimpleNamespace(readings=Readings()))
    assert describe(result, None).startswith(f"1{G}575 readings, electrodes x 0,0 – 1577,0 m")


def test_the_misfit_summary_uses_the_locale(german, qgis_app):
    from groundwork_geophysics.ui.misfit_panel import MisfitSummary

    class Readings:
        misfit_unit, relative, stated_rms = "%", True, 3.25

        def __len__(self):
            return 1575

        def misfit(self):
            return np.linspace(-5.0, 5.0, 1575)

        def rms(self):
            return 2.345

        def chi2(self):
            return 1.234
    layer = SimpleNamespace(mesh=SimpleNamespace(readings=Readings()), dataset=SimpleNamespace(
        name="P1 data", kind="ert_measured", reader_options={}, source_path="a.dat",
        version=1))
    w = MisfitSummary(None)
    w.show_layer(layer)
    text = w.numbers.text()
    assert f"1{G}575 readings, 1{G}575 with a misfit" in text
    assert "RMS misfit: 2,3 %" in text and "χ²: 1,23 (" in text
    assert "RMS stated by the file: 3,3 %" in text or "RMS stated by the file: 3,2 %" in text
    w.deleteLater()
