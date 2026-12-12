"""IP datasets in the section: a linear colour scale, the file's unit in the readout, and
measured IP data hidden behind an IP model like measured ERT data behind an ERT model."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "readers"))


def _ip_file(tmp_path, response=False):
    from test_ip_values import BERT
    data = tmp_path / "line.data"
    data.write_text(BERT.replace("{ip}", "ip/mrad").replace(
        "\n0 10.0\n1 10.1\n2 10.2\n3 10.3\n4 10.4\n5 10.5",
        "\n0 100\n10 100.4\n20 100.8\n30 101.2\n40 101.6\n50 102"))
    if response:
        (tmp_path / "ip.vector").write_text("6\n1\n-2\n6\n12\n")
    return data


def _add(store_with_model, tmp_path, response=False):
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.project_actions import add_model
    st, p, _ = store_with_model
    options = {"response": "ip.vector"} if response else {}
    d = add_model(st, p.id, st.station_sets(p.id)[0].id, _ip_file(tmp_path, response),
                  "bert_data", options, "IP", None, kind="ip_model")
    prov = SectionDataProvider(st)
    return d, next(layer for layer in prov.layers(p.id) if layer.dataset.id == d.id), prov


def test_measured_ip_is_shown_on_a_linear_scale_in_its_unit(qgis_app, store_with_model,
                                                            tmp_path):
    d, layer, prov = _add(store_with_model, tmp_path)
    assert d.kind == "ip_measured" and (d.quantity, d.unit) == ("phase", "mrad")
    assert not layer.error and layer.mesh.readings is not None
    scale = layer.style.scale
    assert scale.log is False and scale.vmin < 0 < scale.vmax       # zero and below are drawn
    assert layer.style.visible                 # the profile's model is an ERT model
    x, z = layer.mesh.vertices[0]
    hit = [h for h in prov.identify(d.profile_id, float(x), float(z))
           if h.get("dataset_id") == d.id]
    assert hit and hit[0]["unit"] == "mrad" and hit[0]["reading"]["unit"] == "mrad"


def test_ip_misfit_is_the_difference_in_the_unit(qgis_app, store_with_model, tmp_path):
    d, layer, _prov = _add(store_with_model, tmp_path, response=True)
    assert d.kind == "ip_misfit" and d.unit == "mrad"
    scale = layer.style.scale
    assert scale.log is False and scale.vmin == -scale.vmax
    assert np.allclose(layer.mesh.readings.misfit(), [1, 1, 0, -2, 0])


def test_measured_ip_starts_hidden_behind_an_ip_model():
    from groundwork_geophysics.section.data import starts_hidden

    class D:
        def __init__(self, kind):
            self.kind = kind
    ip_model, ip, ert_model = D("ip_model"), D("ip_measured"), D("ert_model")
    assert starts_hidden(ip, [ip_model, ip])
    assert not starts_hidden(ip, [ert_model, ip])
