"""IP as a method in the Add dialog: the file's IP values in place of its resistivity, and
ZondRes2D data files."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "readers"))


def _bert_ip(tmp_path, response=False):
    from test_ip_values import BERT
    data = tmp_path / "line.data"
    data.write_text(BERT.replace("{ip}", "ip/mrad").replace(
        "\n0 10.0\n1 10.1\n2 10.2\n3 10.3\n4 10.4\n5 10.5",
        "\n0 100\n10 100.4\n20 100.8\n30 101.2\n40 101.6\n50 102"))
    if response:
        (tmp_path / "ip.vector").write_text("6\n1\n-2\n6\n12\n")
    return data


def _dialog(fake_iface, store_with_model, path, method=None):
    from groundwork_geophysics.ui.add_data_dialog import AddDataDialog
    st, p, _ = store_with_model
    dlg = AddDataDialog(fake_iface, st, p.id)
    dlg.set_file(path)
    if method:
        dlg.method_combo.setCurrentIndex(dlg.method_combo.findData(method))
    return dlg


def test_a_file_with_ip_values_leaves_the_method_open(qgis_app, fake_iface, store_with_model,
                                                      tmp_path, warnings_shown):
    dlg = _dialog(fake_iface, store_with_model, _bert_ip(tmp_path))
    assert dlg.method_combo.isEnabled() and dlg.method_combo.currentData() == "ert"
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert dlg.dataset.kind == "ert_measured" and dlg.dataset.quantity == "resistivity"


def test_method_ip_saves_the_ip_values(qgis_app, fake_iface, store_with_model, tmp_path,
                                       warnings_shown):
    dlg = _dialog(fake_iface, store_with_model, _bert_ip(tmp_path), "ip")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    ds = dlg.dataset
    assert ds.kind == "ip_measured" and (ds.quantity, ds.unit) == ("phase", "mrad")
    assert ds.reader_options["value"] == "ip"


def test_ip_response_gives_an_ip_misfit(qgis_app, fake_iface, store_with_model, tmp_path,
                                        warnings_shown):
    dlg = _dialog(fake_iface, store_with_model, _bert_ip(tmp_path, response=True), "ip")
    dlg.response_edit.setText(str(tmp_path / "ip.vector"))
    dlg._refresh()
    assert "mrad" in dlg.summary_label.text()
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert dlg.dataset.kind == "ip_misfit" and dlg.dataset.unit == "mrad"


def test_a_file_without_ip_values_is_not_added_as_ip(qgis_app, fake_iface, store_with_model,
                                                     warnings_shown):
    st, p, src = store_with_model
    before = len(st.datasets(p.id))
    dlg = _dialog(fake_iface, store_with_model, src, "ip")
    assert "no IP values" in dlg.summary_label.text()
    dlg.accept()
    assert dlg.result() != 1 and len(st.datasets(p.id)) == before


def test_add_model_refuses_a_resistivity_under_ip(qgis_app, store_with_model):
    from groundwork_geophysics.ui.project_actions import add_model
    st, p, src = store_with_model
    sets = st.station_sets(p.id)
    with pytest.raises(ValueError, match="no IP values"):
        add_model(st, p.id, sets[0].id if sets else None, src, None, {}, "ip", None,
                  kind="ip_model")


ZOND = "C1  C2  P1  P2 ro_a res eta_a weight\n" + "".join(
    f"{a} {b} {m} {n} {v} 1 {eta} 1\n" for a, b, m, n, v, eta in
    ((0, 15, 5, 10, 100, 0.5), (5, 20, 10, 15, 110, 0.0), (10, 25, 15, 20, 120, 1.5),
     (0, 30, 10, 20, 130, 2.5), (0, 25, 5, 20, 140, 4.0), (5, 30, 10, 25, 150, 1.0)))


def test_zond_data_file_as_measured_data_and_as_ip(qgis_app, fake_iface, store_with_model,
                                                   tmp_path, warnings_shown):
    path = tmp_path / "line.z2d"
    path.write_text(ZOND)
    dlg = _dialog(fake_iface, store_with_model, path)
    assert dlg.format_combo.currentData() == "zond_z2d"
    assert "6 readings" in dlg.summary_label.text()
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert dlg.dataset.kind == "ert_measured"
    dlg = _dialog(fake_iface, store_with_model, path, "ip")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert dlg.dataset.kind == "ip_measured"
    assert (dlg.dataset.quantity, dlg.dataset.unit) == ("polarizability", "%")


def test_the_guessed_response_follows_the_method(qgis_app, fake_iface, store_with_model,
                                                 tmp_path, warnings_shown):
    data = _bert_ip(tmp_path)
    (tmp_path / "line_response.vector").write_text("110\n121\n108\n143\n140\n")
    (tmp_path / "line_ip_response.vector").write_text("6\n1\n-2\n6\n12\n")
    dlg = _dialog(fake_iface, store_with_model, data)
    assert Path(dlg.response_edit.text()).name == "line_response.vector"
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("ip"))
    assert Path(dlg.response_edit.text()).name == "line_ip_response.vector"
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert dlg.dataset.kind == "ip_misfit"
    assert dlg.dataset.reader_options["response"] == "line_ip_response.vector"


def test_no_ip_response_means_measured_ip_not_the_resistivity_response(qgis_app, fake_iface,
                                                                       store_with_model,
                                                                       tmp_path):
    data = _bert_ip(tmp_path)
    (tmp_path / "response.vector").write_text("110\n121\n108\n143\n140\n")
    dlg = _dialog(fake_iface, store_with_model, data, "ip")
    assert dlg.response_edit.text() == ""


def test_readings_with_ip_offer_ert_ip_or_both_only(qgis_app, fake_iface, store_with_model,
                                                    tmp_path):
    dlg = _dialog(fake_iface, store_with_model, _bert_ip(tmp_path))
    combo = dlg.method_combo
    allowed = {combo.itemData(i) for i in range(combo.count()) if combo.model().item(i).isEnabled()}
    assert allowed == {"ert", "ip", "ert+ip"}
    _st, _p, src = store_with_model
    dlg.set_file(src)                               # a model: every method again
    assert all(combo.model().item(i).isEnabled() for i in range(combo.count()))


def test_a_text_table_set_to_chargeability_is_added_as_ip(qgis_app, store_with_model,
                                                          tmp_path):
    from groundwork_geophysics.core.roles import ModelColumns
    from groundwork_geophysics.readers.texttable import TableOptions, guess_options
    from groundwork_geophysics.ui.project_actions import add_model
    st, p, _ = store_with_model
    path = tmp_path / "ip.csv"
    path.write_text("x,z,m\n" + "".join(f"{x},{z},{x + z}\n" for z in (99, 97, 95)
                                        for x in (5, 15, 25, 35, 45)))
    table = TableOptions.from_dict(guess_options(path).to_dict()).to_dict()
    columns = ModelColumns(position="distance", distance=0, vertical=1,
                           vertical_kind="elevation", value=2, quantity="chargeability",
                           unit="mV/V").to_dict()
    d = add_model(st, p.id, st.station_sets(p.id)[0].id, path, "text_columns",
                  {"table": table, "columns": columns}, "IP table", None, kind="ip_model")
    assert d.kind == "ip_model" and (d.quantity, d.unit) == ("chargeability", "mV/V")
    assert "value" not in d.reader_options


def test_ert_plus_ip_adds_both_datasets_in_one_go(qgis_app, fake_iface, store_with_model,
                                                  tmp_path, warnings_shown):
    data = _bert_ip(tmp_path)
    (tmp_path / "line_response.vector").write_text("110\n121\n108\n143\n140\n")
    (tmp_path / "line_ip_response.vector").write_text("6\n1\n-2\n6\n12\n")
    st, p, _ = store_with_model
    before = len(st.datasets(p.id))
    dlg = _dialog(fake_iface, store_with_model, data, "ert+ip")
    assert Path(dlg.response_edit.text()).name == "line_response.vector"
    text = dlg.summary_label.text()
    assert "line IP" in text and "line_ip_response.vector" in text
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert len(st.datasets(p.id)) == before + 2
    ert, ip = dlg.dataset, dlg.ip_dataset
    assert ert.kind == "ert_misfit" and ert.reader_options["response"] == "line_response.vector"
    assert "value" not in ert.reader_options and ert.name == "line"
    assert ip.kind == "ip_misfit" and ip.name == "line IP" and ip.unit == "mrad"
    assert ip.reader_options["value"] == "ip"
    assert ip.reader_options["response"] == "line_ip_response.vector"
    assert ip.station_set_id == ert.station_set_id


def test_ert_plus_ip_without_responses_gives_two_measured_datasets(qgis_app, fake_iface,
                                                                   store_with_model, tmp_path,
                                                                   warnings_shown):
    dlg = _dialog(fake_iface, store_with_model, _bert_ip(tmp_path), "ert+ip")
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    assert (dlg.dataset.kind, dlg.ip_dataset.kind) == ("ert_measured", "ip_measured")


def test_ert_plus_ip_on_a_file_without_ip_adds_nothing(qgis_app, fake_iface, store_with_model,
                                                       warnings_shown):
    st, p, src = store_with_model
    before = len(st.datasets(p.id))
    dlg = _dialog(fake_iface, store_with_model, src, "ert+ip")
    assert "no IP values" in dlg.summary_label.text()
    dlg.accept()
    assert dlg.result() != 1 and len(st.datasets(p.id)) == before


def _several(fake_iface, store_with_model, tmp_path, n=6):
    """The dialog with ``n`` IP files for the store's profile, Method ERT + IP; every other
    file has its own IP response beside it."""
    from groundwork_geophysics.ui.add_data_dialog import AddDataDialog
    from groundwork_geophysics.ui.add_data_files import READY
    st, p, _ = store_with_model
    files = []
    for k in range(n):
        folder = tmp_path / f"survey{k}"
        folder.mkdir()
        files.append(_bert_ip(folder).rename(folder / f"line{k}.data"))
        if k % 2:
            (folder / f"line{k}_response.vector").write_text("110\n121\n108\n143\n140\n")
            (folder / f"line{k}_ip_response.vector").write_text("6\n1\n-2\n6\n12\n")
    dlg = AddDataDialog(fake_iface, st, p.id)
    dlg.set_files([str(f) for f in files])
    dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("ert+ip"))
    for i in range(n):
        dlg.files_box.set_target(i, p.id)
    dlg._refresh()
    assert [dlg.files_box.status(i) for i in range(n)] == [READY] * n
    return dlg


def _stored(st):
    """Everything in the store, and every other file beside it (the cache)."""
    folder = Path(st.path).parent
    beside = sorted(str(f.relative_to(folder)) for f in folder.rglob("*")
                    if f.is_file() and not f.name.startswith(Path(st.path).name))
    return [(repr(p), repr(st.station_sets(p.id)), repr(st.datasets(p.id)))
            for p in st.profiles()], beside


def test_several_files_as_ert_plus_ip_add_each_pair_in_order(qgis_app, fake_iface,
                                                             store_with_model, tmp_path,
                                                             warnings_shown):
    st, p, _ = store_with_model
    before = len(st.datasets(p.id))
    dlg = _several(fake_iface, store_with_model, tmp_path)
    dlg.accept()
    assert dlg.result() == 1, warnings_shown
    new = st.datasets(p.id)[before:]
    assert [d.name for d in new] == [n for k in range(6) for n in (f"line{k}", f"line{k} IP")]
    assert [d.kind for d in new] == ["ert_measured", "ip_measured",
                                     "ert_misfit", "ip_misfit"] * 3
    assert [d.reader_options.get("response") for d in new[:4]] == [
        None, None, "line1_response.vector", "line1_ip_response.vector"]
    assert dlg.ip_dataset.id == new[-1].id
    assert [d.id for _p, d in dlg.added] == [d.id for d in new[::2]]


def test_cancel_while_adding_several_as_ert_plus_ip_adds_nothing(
        qgis_app, fake_iface, store_with_model, tmp_path, warnings_shown, monkeypatch):
    from qgis.PyQt.QtWidgets import QProgressDialog
    st, _p, _ = store_with_model
    dlg = _several(fake_iface, store_with_model, tmp_path)
    before, asked = _stored(st), []

    def cancelled(self):
        asked.append(self.labelText())
        return len(asked) > 3
    monkeypatch.setattr(QProgressDialog, "wasCanceled", cancelled)
    dlg.accept()
    assert len(asked) == 4                          # three files were read before the Cancel
    assert _stored(st) == before
    assert dlg.result() == 0 and dlg.ip_dataset is None and not dlg.added
    assert not warnings_shown and not dlg.last_warning      # as for every other method
    monkeypatch.setattr(QProgressDialog, "wasCanceled", lambda self: False)
    dlg.accept()                                    # the dialog stayed as it was
    assert dlg.result() == 1, warnings_shown


def test_a_failed_write_of_several_as_ert_plus_ip_adds_nothing(
        qgis_app, fake_iface, store_with_model, tmp_path, warnings_shown, monkeypatch):
    st, _p, _ = store_with_model
    dlg = _several(fake_iface, store_with_model, tmp_path)
    before, written = _stored(st), []
    real = type(st)._write_dataset

    def write(self, ds, dataset):
        written.append(dataset.name)
        if len(written) == 4:                       # the IP values of the second file
            raise RuntimeError("disk full")
        real(self, ds, dataset)
    monkeypatch.setattr(type(st), "_write_dataset", write)
    dlg.accept()
    assert written[3] == "line1 IP"
    assert _stored(st) == before
    assert dlg.result() == 0 and dlg.ip_dataset is None and not dlg.added
    assert "disk full" in dlg.last_error
