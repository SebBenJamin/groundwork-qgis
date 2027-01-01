"""A project gathered into a scene and written for other programs: nothing thinned or
dropped, every file readable by the program it is for."""
import csv
from types import SimpleNamespace

import numpy as np
import pytest


@pytest.fixture
def site(qgis_app, store_with_model):
    """The model fixture with an interpretation (a line, an area, a point), a sounding and
    a borehole beside the profile. Returns (store, provider, profile)."""
    from groundwork_geophysics.core.context import LogInterval, ProjectedPoint
    from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
    from groundwork_geophysics.section.data import SectionDataProvider
    store, profile, _src = store_with_model
    store.ensure_interpretation()
    version = store.current_version()
    feat = InterpFeature(new_id(), version.id, type="horizon", name="Top/clay")
    store.save_feature(feat)
    for kind, verts in (("line", [(5, 98), (20, 96), (40, 97)]),
                        ("polygon", [(10, 95), (20, 95), (20, 92), (10, 92)]),
                        ("point", [(30, 94)])):
        store.save_piece(InterpPiece(new_id(), version.id, feat.id, profile.id, kind, verts))
    provider = SectionDataProvider(store)
    points = [ProjectedPoint(10.0, 2.0, "BH 1", "borehole", z_top=101.0, x=10.0, y=2.0,
                             log=[LogInterval(0, 3, "Sand"), LogInterval(3, 8, "Clay")],
                             bid="1", layer_id="L"),
              ProjectedPoint(30.0, -1.0, "TEM 4", "sounding", x=30.0, y=-1.0,
                             tops=np.array([0.0, 4.0, 12.0]),
                             values=np.array([40.0, 15.0, 300.0]), bottom=30.0,
                             bid="4", layer_id="S"),
              ProjectedPoint(12.0, 0.0, "a stone", "point")]
    provider.drawn_context = lambda pid, include_hidden=False, ties=True: \
        SimpleNamespace(points=points)
    return store, provider, profile


def _scene(site, **kwargs):
    from groundwork_geophysics.export.gather import gather
    store, provider, _profile = site
    return gather(store, provider, "Site", "ETRS89 / UTM zone 32N", "Groundwork 0.0",
                  layer_name={"L": "State boreholes", "S": "TEM"}.get, **kwargs)


def test_every_cell_and_record_is_in_the_scene(site):
    from groundwork_geophysics.export import gather as g
    store, provider, profile = site
    scene = _scene(site)
    assert scene.groups() == [g.PROFILES, g.STATIONS, g.MODELS, g.BOREHOLES, g.SOUNDINGS,
                              g.INTERPRETATION]
    for element in scene.elements:
        element.check()
    by = {e.group: e for e in scene.elements if "(points)" not in e.name}
    mesh = provider.layers(profile.id)[0].mesh
    model = by[g.MODELS]
    assert len(model.table) == len(mesh.cells)                  # one row per cell: all
    assert np.allclose(model.table.columns["resistivity_ohm.m"], mesh.values, equal_nan=True)
    quads = int((np.asarray(mesh.cells)[:, 3] >= 0).sum())
    assert len(model.cells) == len(mesh.cells) + quads
    assert model.values[0].unit == "ohm.m" and model.values[0].colours.shape == (128, 3)
    assert np.allclose(model.vertices[:, 2], np.asarray(mesh.vertices)[:, 1])
    line = by[g.PROFILES]
    assert line.vertices[0, 2] == pytest.approx(100.0)
    assert line.vertices[-1, 2] == pytest.approx(102.0)
    assert list(by[g.STATIONS].table.columns["station"]) == ["1", "2"]
    bore = by[g.BOREHOLES]
    assert bore.name == "BH 1" and "State boreholes" in bore.description
    assert bore.vertices[:, 2].tolist() == [101.0, 98.0, 98.0, 93.0]
    assert bore.values[0].texts == ["Sand", "Clay"]
    sounding = by[g.SOUNDINGS]
    top = float(np.interp(30.0, [0, 50], [100, 102]))           # no height of its own
    assert sounding.vertices[0, 2] == pytest.approx(top)
    assert sounding.vertices[-1, 2] == pytest.approx(top - 30.0)
    assert sounding.values[0].values.tolist() == [40.0, 15.0, 300.0]
    interp = by[g.INTERPRETATION]
    assert interp.name == "Top/clay - horizon"
    assert set(interp.values[1].texts) == {"line", "outline"}
    assert not scene.notes


def test_a_profile_without_heights_is_left_out_and_named(site, monkeypatch):
    store, provider, profile = site
    monkeypatch.setattr(provider, "is_local", lambda pid: True)
    scene = _scene(site)
    assert scene.elements == []
    assert len(scene.notes) == 1 and "P1" in scene.notes[0] and "heights" in scene.notes[0]


def test_gathering_can_be_stopped(site):
    from groundwork_geophysics.export.gather import Cancelled
    with pytest.raises(Cancelled):
        _scene(site, cancelled=lambda: True)


def test_all_formats_are_written_with_a_readme(site, tmp_path):
    from groundwork_geophysics.export.files import README, export_scene
    scene = _scene(site)
    result = export_scene(scene, tmp_path / "out")
    names = {p.relative_to(result.folder).as_posix() for p in result.files}
    assert {"Site.omf", "Site.dxf", "vtk/Site.vtm", "csv/Profiles.csv", "csv/Stations.csv",
            "csv/Boreholes.csv", "csv/Soundings.csv", "csv/Interpretation.csv",
            "csv/models/P1 model.csv", README} <= names
    assert result.size > 0
    text = (result.folder / README).read_text(encoding="utf-8")
    assert "EPSG:25832 (ETRS89 / UTM zone 32N)" in text and "Site.omf" in text
    assert str(tmp_path) not in text                            # no folder of this computer
    with open(result.folder / "csv" / "Boreholes.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["description"] for r in rows] == ["Sand", "Clay"]
    assert rows[1]["z_bottom"] == "93.00" and rows[0]["name"] == "BH 1"
    with open(result.folder / "csv" / "models" / "P1 model.csv", encoding="utf-8-sig",
              newline="") as f:
        cells = list(csv.DictReader(f))
    assert len(cells) == len(scene.elements[2].table)
    assert set(cells[0]) >= {"x", "y", "z", "distance_m", "resistivity_ohm.m"}


def test_only_the_formats_asked_for(site, tmp_path):
    from groundwork_geophysics.export.files import CSV, README, export_scene
    result = export_scene(_scene(site), tmp_path / "out", formats=(CSV,))
    assert not list(result.folder.glob("*.omf")) and not (result.folder / "vtk").exists()
    assert (result.folder / README).exists()


def test_the_omf_file_holds_the_whole_scene(site, tmp_path):
    omf = pytest.importorskip("omf")
    from groundwork_geophysics.export.files import OMF, export_scene
    scene = _scene(site)
    export_scene(scene, tmp_path, formats=(OMF,))
    project = omf.OMFReader(str(tmp_path / "Site.omf")).get_project()
    assert project.validate()
    assert [e.name for e in project.elements] == [e.name for e in scene.elements]
    assert "EPSG:25832" in project.description


def test_pyvista_reads_the_vtk_files(site, tmp_path):
    pv = pytest.importorskip("pyvista")
    from groundwork_geophysics.export.files import VTK, export_scene
    scene = _scene(site)
    export_scene(scene, tmp_path, formats=(VTK,))
    blocks = pv.read(str(tmp_path / "vtk" / "Site.vtm"))
    assert blocks.keys() == scene.groups()
    model = blocks["Models"][0]
    source = scene.elements[2]
    assert model.n_cells == len(source.cells) and model.n_points == len(source.vertices)
    assert np.allclose(model.cell_data["Resistivity (ohm.m)"], source.values[0].values,
                       equal_nan=True)
    assert model.cell_data["colour"].shape == (model.n_cells, 3)
    assert np.allclose(model.points, source.vertices)
    bore = blocks["Boreholes"][0]
    assert bore.n_cells == 2 and list(bore.cell_data["description"]) == ["Sand", "Clay"]
    assert blocks["Stations"][0].n_points == 2


def test_the_drawing_has_a_layer_per_thing_and_3d_lines(site, tmp_path):
    from osgeo import ogr

    from groundwork_geophysics.export.files import DXF, export_scene
    export_scene(_scene(site), tmp_path, formats=(DXF,))
    ds = ogr.Open(str(tmp_path / "Site.dxf"))
    feats = list(ds.GetLayer(0))
    layers = {f.GetField("Layer") for f in feats}
    assert {"Profiles - P1", "Boreholes - BH 1", "Soundings - TEM 4",
            "Interpretation - Top_clay - horizon"} <= layers
    texts = {f.GetField("Text") for f in feats if f.GetField("Text")}
    assert {"BH 1", "Sand", "Clay", "TEM 4", "1", "2"} <= texts
    profile = next(f for f in feats if f.GetField("Layer") == "Profiles - P1")
    zs = [p[2] for p in profile.GetGeometryRef().GetPoints()]
    assert zs[0] == pytest.approx(100.0) and zs[-1] == pytest.approx(102.0)


def test_contour_lines_of_a_model_that_shows_them_go_into_the_drawing(site, tmp_path):
    from dataclasses import replace

    from osgeo import ogr

    from groundwork_geophysics.export.files import DXF, export_scene
    store, provider, profile = site
    layer = provider.layers(profile.id)[0]
    provider.set_style("d1", replace(layer.style, mode="smooth+contours"))
    scene = _scene(site)
    assert scene.elements[2].contours
    assert not _scene(site, contours=False).elements[2].contours
    export_scene(scene, tmp_path, formats=(DXF,))
    ds = ogr.Open(str(tmp_path / "Site.dxf"))
    layers = {f.GetField("Layer") for f in ds.GetLayer(0)}
    assert any(name.startswith("Contours - P1 model - ") and name.endswith("ohm.m")
               for name in layers)


def test_the_dialog_asks_for_a_folder_and_a_format(qgis_app, tmp_path):
    from groundwork_geophysics.export.files import CSV, DXF, OMF, VTK
    from groundwork_geophysics.ui.export_dialog import NO_FORMAT, ExportDialog
    dialog = ExportDialog(tmp_path / "out")
    assert dialog.target() == tmp_path / "out"
    assert dialog.formats() == (OMF, DXF, VTK, CSV) and dialog.problem() is None
    for box in dialog.checks.values():
        box.setChecked(False)
    assert dialog.problem() == NO_FORMAT and dialog.message.text() == NO_FORMAT
    dialog.checks[CSV].setChecked(True)
    assert dialog.formats() == (CSV,) and dialog.problem() is None
    dialog.folder.setFilePath("")
    assert dialog.problem() is not None


def test_the_run_says_what_was_written_and_what_was_not(site, tmp_path, monkeypatch):
    from groundwork_geophysics.export.files import CSV
    from groundwork_geophysics.ui import export_dialog
    store, provider, _profile = site
    result, message = export_dialog.run_export(store, provider, tmp_path / "out", (CSV,))
    assert result is not None and message.startswith("The export is written:")
    assert (tmp_path / "out" / "csv" / "Stations.csv").exists()
    monkeypatch.setattr(provider, "is_local", lambda pid: True)
    result, message = export_dialog.run_export(store, provider, tmp_path / "none", (CSV,))
    assert result is None and message == export_dialog.NOTHING
    assert not (tmp_path / "none").exists()


def test_the_menu_entry_exports_the_open_project(qgis_app, fake_iface, site, tmp_path,
                                                 monkeypatch):
    from qgis.core import QgsProject
    from qgis.PyQt.QtWidgets import QDialog, QMessageBox

    from groundwork_geophysics.export.files import OMF
    from groundwork_geophysics.plugin import WorkbenchPlugin
    from groundwork_geophysics.ui import export_dialog
    from groundwork_geophysics.ui.project_actions import use_store
    store, _provider, _profile = site
    prj = QgsProject.instance()
    prj.clear()
    plugin = WorkbenchPlugin(fake_iface)
    plugin.initGui()
    try:
        assert not plugin.export_action.isEnabled()
        prj.setFileName(str(tmp_path / "site.qgz"))
        use_store(store, prj)
        plugin.set_store(store)
        assert plugin.export_action.isEnabled()
        shown = []
        monkeypatch.setattr(export_dialog.ExportDialog, "exec",
                            lambda self: QDialog.DialogCode.Accepted)
        monkeypatch.setattr(export_dialog.ExportDialog, "target",
                            lambda self: tmp_path / "from_menu")
        monkeypatch.setattr(export_dialog.ExportDialog, "formats", lambda self: (OMF,))
        monkeypatch.setattr(QMessageBox, "information", staticmethod(
            lambda parent, title, text: shown.append(text)))
        plugin.export_action.trigger()
        assert len(shown) == 1 and shown[0].startswith("The export is written:")
        assert (tmp_path / "from_menu" / "site.omf").exists()
    finally:
        plugin.unload()
        prj.clear()


def test_table_columns_are_written_as_value_by_value_was():
    """The columns of floats are formatted in one pass: the text of every cell is what it
    was value by value (metres to the centimetre, others to 6 digits, nothing for nan)."""
    from groundwork_geophysics.export.files import _cell, _column
    floats = np.array([1.0, -0.0, 1e-9, 123456789.0, np.nan, np.inf, -np.inf, 2.675, 0.125])
    columns = [("x", floats), ("resistivity_ohm.m", floats),
               ("z", floats.astype(np.float32)), ("value", floats.tolist()),
               ("depth_top_m", [0.5, float("nan"), 3.0]), ("station", np.array([1, 2, 30])),
               ("name", ["A", "", "B"]), ("mixed", [1, 2.5, "c", None, np.float64(7.0)]),
               ("empty", [])]
    for column, values in columns:
        assert _column(column, values) == [_cell(column, v) for v in values], column


def _dxf_scene(names):
    from groundwork_geophysics.export.scene import LINES, POINTS, Element, Scene
    scene = Scene("Drawing", "EPSG:25832")
    for i, name in enumerate(names):
        z = np.array([[100.0 + i, 200.0, 50.0], [100.0 + i, 200.0, 40.0],
                      [100.0 + i, 200.0, 30.0]])
        scene.elements.append(Element(LINES, name, "Soundings", z, np.array([[0, 1], [1, 2]])))
    scene.elements.append(Element(POINTS, "S", "Stations", np.array([[1.0, 2.0, 3.0]])))
    return scene


def test_the_drawing_names_its_layers_in_its_header_once_each(tmp_path):
    """The drawing's layers are in the header OGR starts from (it then need not look each
    entity's layer up in a list): every layer once, in the order of the entities, a name
    that differs from another only in case left to OGR as before; the entities and their
    layers read back as written."""
    import re

    from osgeo import ogr

    from groundwork_geophysics.export.files import write_dxf
    names = ["A1", "B 2", "a1", "Café", "C3"]
    path = tmp_path / "d.dxf"
    count = write_dxf(_dxf_scene(names), path)
    text = path.read_bytes().decode("ascii")
    table = re.findall(r"  0\nLAYER\n  5\n[0-9A-F]+\n330\n2\n100\nAcDbSymbolTableRecord\n100\n"
                       r"AcDbLayerTableRecord\n  2\n(.*)\n", text.replace("\r\n", "\n"))
    assert table == ["0", "Soundings - B 2", "Soundings - Caf_", "Soundings - C3",
                     "Stations - S", "Soundings - A1"]
    with ogr.ExceptionMgr():
        ds = ogr.Open(str(path))
        feats = list(ds.GetLayer(0))
    assert len(feats) == count == 2 * len(names) + 1
    assert [f.GetField("Layer") for f in feats][::2][:5] == [
        "Soundings - A1", "Soundings - B 2", "Soundings - a1", "Soundings - Caf_",
        "Soundings - C3"]
    assert feats[0].GetGeometryRef().GetPoints() == [(100.0, 200.0, 50.0), (100.0, 200.0, 40.0),
                                                     (100.0, 200.0, 30.0)]
    assert feats[-1].GetGeometryRef().GetPoint() == (1.0, 2.0, 3.0)


def test_a_stopped_export_leaves_none_of_its_files(site, tmp_path):
    from groundwork_geophysics.export.files import Stopped, export_scene
    scene = _scene(site)
    asks = []
    export_scene(scene, tmp_path / "whole", cancelled=lambda: asks.append(1) and False)
    assert len(asks) > 5
    for asked_until_stop in range(1, len(asks) + 1):
        asked = []

        def cancelled():
            asked.append(1)
            return len(asked) >= asked_until_stop
        out = tmp_path / f"out{asked_until_stop}"
        with pytest.raises(Stopped):
            export_scene(scene, out, cancelled=cancelled)
        assert [p for p in out.rglob("*") if p.is_file()] == [], asked_until_stop


def test_the_files_are_written_beside_the_box_and_cancel_stops_them(site, tmp_path,
                                                                    monkeypatch):
    import threading

    from qgis.PyQt.QtWidgets import QProgressDialog

    from groundwork_geophysics.export import files
    from groundwork_geophysics.ui import export_dialog
    store, provider, _profile = site
    threads = []
    real = files.write_csv

    def write_csv(*a, **k):
        threads.append(threading.current_thread() is threading.main_thread())
        return real(*a, **k)
    monkeypatch.setattr(files, "write_csv", write_csv)
    result, message = export_dialog.run_export(store, provider, tmp_path / "out",
                                               ("csv", "dxf"))
    assert result is not None and threads == [False]
    assert len(list((tmp_path / "out").glob("*.dxf"))) == 1
    # Cancel pressed while the drawing is written (after the tables)
    stop_writing = {"on": False}
    monkeypatch.setattr(QProgressDialog, "wasCanceled", lambda self: stop_writing["on"])
    real_dxf = files.write_dxf

    def write_dxf(*a, **k):
        stop_writing["on"] = True
        import time
        time.sleep(0.3)                         # the box sees Cancel meanwhile
        return real_dxf(*a, **k)
    monkeypatch.setattr(files, "write_dxf", write_dxf)
    result, message = export_dialog.run_export(store, provider, tmp_path / "stopped",
                                               ("csv", "dxf"))
    assert result is None and message == export_dialog.CANCELLED
    assert [p for p in (tmp_path / "stopped").rglob("*") if p.is_file()] == []


@pytest.mark.parametrize("names", [["A1", "B 2", "Café", "C3"], ["A1", "a1", "B"]])
def test_a_large_drawing_is_written_in_pieces_and_is_the_same_file(tmp_path, monkeypatch,
                                                                    names):
    """A drawing too large to hold twice in memory is written in pieces, put together into
    the same file as one written in one go (handles, layers, extents); with a layer the
    header cannot name (a1 beside A1) it is written in one go. Stopped, it leaves no file
    (nor the pieces' file beside it)."""
    from groundwork_geophysics.export import files
    scene = _dxf_scene(names)
    scene.elements[0].vertices[:, 0] -= 500.0               # the extents not from one piece
    scene.elements[-2].vertices[:, 1] += 900.0
    out = tmp_path / "out"
    out.mkdir()
    count = files.write_dxf(scene, out / "one.dxf")
    pieces = []
    real = files._write_piece
    monkeypatch.setattr(files, "_write_piece", lambda *a: pieces.append(a[3]) or real(*a))
    monkeypatch.setattr(files, "_DXF_PIECE", 3)
    assert files.write_dxf(scene, out / "pieces.dxf") == count
    assert (out / "pieces.dxf").read_bytes() == (out / "one.dxf").read_bytes()
    assert len(pieces) == (1 if "a1" in names else 1 + -(-count // 3))
    assert sorted(p.name for p in out.iterdir()) == ["one.dxf", "pieces.dxf"]
    asked = []
    monkeypatch.setattr(files, "_ASK_EVERY", 1)            # stopped in the second piece
    with pytest.raises(files.Stopped):
        files.write_dxf(scene, out / "stopped.dxf",
                        cancelled=lambda: asked.append(1) or len(asked) > 4)
    assert sorted(p.name for p in out.iterdir()) == ["one.dxf", "pieces.dxf"]


def test_the_drawings_layers_and_size_are_planned_as_they_come(site, tmp_path, monkeypatch):
    """The layers named in the drawing's header and its number of entities are worked out
    without making the entities, as the entities then come; a plan that is wrong (a layer
    left out, or in another order) is found while writing and the drawing written as the
    layers come, the same file."""
    from groundwork_geophysics.export import files
    for scene in (_scene(site), _dxf_scene(["A1", "B 2", "a1", "Café"])):
        drawn = list(files._drawing(scene))
        assert files._drawing_plan(scene) == (list(dict.fromkeys(d[0] for d in drawn)),
                                              len(drawn))
    scene = _scene(site)
    files.write_dxf(scene, tmp_path / "right.dxf")
    names, total = files._drawing_plan(scene)
    for wrong in (names[1:], names[::-1], names + ["Other"]):
        monkeypatch.setattr(files, "_drawing_plan", lambda s, wrong=wrong: (wrong, total))
        assert files.write_dxf(scene, tmp_path / "again.dxf") == total
        assert (tmp_path / "again.dxf").read_bytes() == (tmp_path / "right.dxf").read_bytes()


def _everything(folder):
    """{path below ``folder``: its bytes, None for a folder} of all there is in it."""
    return {p.relative_to(folder).as_posix(): None if p.is_dir() else p.read_bytes()
            for p in folder.rglob("*")}


def _earlier_export(scene, folder, formats, own=False):
    """An export of ``scene`` in ``folder`` whose files hold other content than a new one
    would, with a file of the user's own beside them (``own``: in every folder of it too):
    what ``_everything`` says of it."""
    from groundwork_geophysics.export.files import export_scene
    for i, path in enumerate(export_scene(scene, folder, formats).files):
        path.write_bytes(b"earlier %d" % i)
    folders = [p for p in folder.rglob("*") if p.is_dir()] if own else []
    for place in [folder, *folders]:
        (place / "my notes.txt").write_bytes(b"mine")
    return _everything(folder)


FORMAT_SETS = [("omf",), ("dxf",), ("vtk",), ("csv",), ("omf", "dxf", "vtk", "csv")]


@pytest.mark.parametrize("own", [False, True])
@pytest.mark.parametrize("formats", FORMAT_SETS, ids="+".join)
def test_a_cancelled_export_leaves_an_earlier_one_as_it_was(site, tmp_path, formats, own):
    """Cancelled wherever it asks, also while the files are put in their place."""
    from groundwork_geophysics.export.files import Stopped, export_scene
    scene = _scene(site)
    out = tmp_path / "out"
    before = _earlier_export(scene, out, formats, own)
    asks = []
    export_scene(scene, tmp_path / "whole", formats, cancelled=lambda: asks.append(1) and False)
    for stop_at in range(1, len(asks) + 1):
        asked = []
        with pytest.raises(Stopped):
            export_scene(scene, out, formats,
                         cancelled=lambda: asked.append(1) or len(asked) >= stop_at)
        assert _everything(out) == before, stop_at


@pytest.mark.parametrize("formats", FORMAT_SETS, ids="+".join)
def test_a_failed_export_leaves_an_earlier_one_as_it_was(site, tmp_path, monkeypatch, formats):
    """Failed after the files are written, in the middle of one, and in a new folder."""
    from groundwork_geophysics.export import files, omf
    scene = _scene(site)
    out = tmp_path / "out"
    before = _earlier_export(scene, out, formats)

    def full(*_a, **_k):
        raise OSError("disk full")
    inside = {"omf": (omf, "_element"), "dxf": (files, "_from_memory"),
              "vtk": (files, "vtp_text"), "csv": (files, "_write_table")}
    for where in [(files, "readme_text"), *(inside[f] for f in formats)]:
        with monkeypatch.context() as patch:
            patch.setattr(*where, full)
            with pytest.raises(OSError, match="disk full"):
                files.export_scene(scene, out, formats)
            assert _everything(out) == before, where
            with pytest.raises(OSError, match="disk full"):
                files.export_scene(scene, tmp_path / "new" / "deeper", formats)
            assert not (tmp_path / "new").exists(), where


@pytest.mark.parametrize("own", [False, True])
@pytest.mark.parametrize("formats", FORMAT_SETS, ids="+".join)
def test_a_finished_export_replaces_an_earlier_one(site, tmp_path, formats, own):
    from groundwork_geophysics.export.files import export_scene
    scene = _scene(site)
    out = tmp_path / "out"
    before = _earlier_export(scene, out, formats, own)
    result = export_scene(scene, out, formats)
    after = _everything(out)
    assert after.keys() == before.keys()                        # nothing beside them
    mine = [n for n in after if n.endswith("my notes.txt")]
    assert all(after.pop(n) == b"mine" for n in mine) and (len(mine) > 1) == (
        own and formats not in (("omf",), ("dxf",)))
    assert not [n for n, data in after.items() if data and data.startswith(b"earlier")]
    assert {p.relative_to(out).as_posix() for p in result.files} == {
        n for n, data in after.items() if data is not None}


@pytest.mark.parametrize("hindrance", ["open", "read-only", "a folder"])
def test_a_file_that_cannot_be_replaced_stops_the_export_and_keeps_all(site, tmp_path,
                                                                       hindrance):
    """A table open in another program, one the user made read-only, or a folder of the
    file's name: the export says so and every earlier file is there as it was."""
    import os
    import stat

    from groundwork_geophysics.ui import export_dialog
    store, provider, _profile = site
    out = tmp_path / "out"
    result, _message = export_dialog.run_export(store, provider, out, ("omf", "csv"))
    for path in result.files:
        path.write_bytes(b"earlier")
    table = out / "csv" / "Stations.csv"
    handle = None
    if hindrance == "open":
        if os.name != "nt":
            pytest.skip("an open file can be replaced here")
        handle = open(table, "rb")
    elif hindrance == "read-only":
        table.chmod(stat.S_IREAD)
    else:
        table.unlink()
        table.mkdir()
        (table / "inside.txt").write_bytes(b"mine")
    try:
        before = _everything(out)
        result, message = export_dialog.run_export(store, provider, out, ("omf", "csv"))
        assert result is None and "Stations.csv" in message
        assert message.startswith(export_dialog.FAILED.format(error=""))
        assert _everything(out) == before
    finally:
        if handle is not None:
            handle.close()
        if table.is_file():
            table.chmod(stat.S_IREAD | stat.S_IWRITE)


@pytest.mark.parametrize("own, moves", [(False, 3), (True, 4)])
def test_an_earlier_file_that_cannot_be_put_back_is_kept_and_named(site, tmp_path,
                                                                   monkeypatch, own, moves):
    """Nothing can be moved any more after some moves (of a whole folder, of files)."""
    from groundwork_geophysics.export import files
    scene = _scene(site)
    out = tmp_path / "out"
    before = _earlier_export(scene, out, ("csv",), own)
    real, moved = files._move, []

    def move(source, target):
        moved.append(target)
        if len(moved) > moves:
            raise PermissionError("held")
        real(source, target)
    monkeypatch.setattr(files, "_move", move)
    with pytest.raises(OSError, match="~gw") as said:
        files.export_scene(scene, out, ("csv",))
    assert str(next(out.glob("~gw*"))) in str(said.value)
    held = {p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert {data for data in before.values() if data is not None} <= held


def test_a_folder_that_cannot_be_moved_is_filled_file_by_file(site, tmp_path, monkeypatch):
    """A scanner holds a file of the new folder: the files are moved one by one."""
    from groundwork_geophysics.export import files
    scene = _scene(site)
    for earlier in (False, True):
        out = tmp_path / f"out{earlier}"
        before = _earlier_export(scene, out, ("vtk", "csv")) if earlier else None
        real = files._move

        def move(source, target):
            if source.is_dir() and source.parent.name == "n":
                raise PermissionError("held")
            real(source, target)
        with monkeypatch.context() as patch:
            patch.setattr(files, "_move", move)
            result = files.export_scene(scene, out, ("vtk", "csv"))
        assert all(p.is_file() for p in result.files) and not list(out.glob("~gw*"))
        if earlier:
            assert _everything(out).keys() == before.keys()
            assert not [p for p in result.files if p.read_bytes().startswith(b"earlier")]
