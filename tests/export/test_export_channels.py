"""The exports of a project with an array radar: the interpretation's tables name the channel
a piece was drawn on, what is left out is said in counts, and nothing is read that is not
exported."""
import csv

import numpy as np
import pytest
from osgeo import ogr

from groundwork_geophysics.core.context import ContextItems
from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
from groundwork_geophysics.core.model import profile_from_polyline
from groundwork_geophysics.section import display_render
from groundwork_geophysics.section.data import SectionDataProvider
from swath_store import make_ids_swath

Z = 499.5


@pytest.fixture
def site(qgis_app, tmp_path):
    """(store, provider, swath profile, piece on channel 5, piece without a channel): five
    IDS channels on a profile with heights."""
    display_render.clear_cache()
    store, p = make_ids_swath(tmp_path)
    store.ensure_interpretation()
    version = store.current_version()
    feat = InterpFeature(new_id(), version.id, type="pipe", name="Apex")
    store.save_feature(feat)
    on = store.save_piece(InterpPiece(new_id(), version.id, feat.id, p.id, "point",
                                      [(1.0, Z)], channel_dataset="c5"))
    off = store.save_piece(InterpPiece(new_id(), version.id, feat.id, p.id, "line",
                                       [(0.5, Z), (1.5, Z)]))
    provider = SectionDataProvider(store)
    provider.context_source = lambda profile: ContextItems()
    return store, provider, p, on, off


def _gather(site, **kwargs):
    from groundwork_geophysics.export.gather import gather
    return gather(site[0], site[1], "Site", "", "Groundwork 0.0", **kwargs)


def test_the_interpretation_tables_name_the_channel(site):
    from groundwork_geophysics.export import gather as g
    scene = _gather(site)
    interp = {e.name: e for e in scene.elements if e.group == g.INTERPRETATION}
    points, lines = interp["Apex - pipe (points)"], interp["Apex - pipe"]
    assert points.table.columns["channel"] == ["Channel 5, LA050030"]
    assert set(lines.table.columns["channel"]) == {""}      # drawn on no channel
    assert next(v for v in points.values if v.name == "channel").texts == ["Channel 5, LA050030"]
    assert next(v for v in lines.values if v.name == "channel").texts == [""]
    # the piece stands where channel 5 ran (0.24 m left of the line), not on the line
    assert points.vertices[0, :2].tolist() == pytest.approx([1.0, 0.24], abs=0.011)
    for element in scene.elements:
        element.check()


def test_the_csv_has_the_channel_column(site, tmp_path):
    from groundwork_geophysics.export.files import CSV
    from groundwork_geophysics.ui.export_dialog import export_project
    from qgis.core import QgsProject
    store, provider, *_ = site
    result = export_project(store, provider, tmp_path / "out", (CSV,), QgsProject())
    table = next(f for f in result.files if f.name == "Interpretation.csv")
    rows = list(csv.DictReader(open(table, encoding="utf-8-sig")))
    assert "channel" in rows[0]
    assert sorted({r["channel"] for r in rows}) == ["", "Channel 5, LA050030"]


def test_radargrams_are_counted_and_not_read(site, monkeypatch):
    store, provider, p, *_ = site
    monkeypatch.setattr(provider, "layers", lambda pid: pytest.fail("the radargrams are read"))
    scene = _gather(site)
    assert scene.notes == ["5 radargrams on 1 profile are not exported: trace sections are "
                           "not in this export yet."]


def test_profiles_without_heights_say_how_many_pieces_stay_behind(site):
    store, provider, p, on, off = site
    version = store.current_version()
    flat = profile_from_polyline("Flat", store.crs_authid, np.array([[0.0, 9.0], [5.0, 9.0]]))
    store.save_profile(flat)
    for s in (1.0, 2.0):
        store.save_piece(InterpPiece(new_id(), version.id, on.feature_id, flat.id, "point",
                                     [(s, -1.0)]))
    assert provider.is_local(flat.id)
    notes = _gather(site).notes
    assert notes[0] == ("Profile Flat has no heights yet and is left out, with 2 "
                        "interpretation pieces on it: its section is drawn in depth. Choose "
                        "an elevation model in Groundwork › Context Layers…, or set Reference "
                        "Height… in the section panel to export it.")
    # many such profiles: one note with the counts, not one per profile
    for k in range(6):
        store.save_profile(profile_from_polyline(f"F{k}", store.crs_authid,
                                                 np.array([[0.0, 20.0 + k], [5.0, 20.0 + k]])))
    provider.notify_changed()
    notes = [n for n in _gather(site).notes if "heights" in n]
    assert notes == ["7 profiles have no heights yet and are left out, with 2 interpretation "
                     "pieces on them: their sections are drawn in depth. Choose an elevation "
                     "model in Groundwork › Context Layers…, or set Reference Height… in the "
                     "section panel to export them (F0, F1, F2, F3, F4 and 2 more)."]
    # said before the export runs, in the words Show in 3D… uses
    from groundwork_geophysics.ui.export_dialog import before_notes
    assert before_notes(store, provider) == [
        "Radargrams are not part of this export (5 radargrams on 1 profile).",
        "7 profiles have no heights, so they cannot be exported: choose an elevation model in "
        "Groundwork › Context Layers…, or set Reference Height… in the section panel."]


def _flat_profiles_with_radargrams(store, n: int) -> None:
    """``n`` profiles without heights, each with one radargram (a channel file of the
    swath again)."""
    from dataclasses import replace
    channel = next(d for d in store.datasets() if d.id == "c1")
    for k in range(n):
        flat = profile_from_polyline(f"F{k}", store.crs_authid,
                                     np.array([[0.0, 20.0 + k], [5.0, 20.0 + k]]))
        store.save_profile(flat)
        store.save_dataset(replace(channel, id=f"r{k}", profile_id=flat.id, station_set_id=""))


def test_the_notes_before_and_after_count_the_radargrams_alike(site):
    """Radargrams on profiles without heights count too, before the export and after it:
    the two notes never read as a contradiction."""
    from groundwork_geophysics.ui.export_dialog import before_notes
    store, provider, *_ = site
    _flat_profiles_with_radargrams(store, 2)
    provider.notify_changed()
    before = before_notes(store, provider)
    after = _gather(site).notes
    assert before[0] == "Radargrams are not part of this export (7 radargrams on 3 profiles)."
    assert "7 radargrams on 3 profiles are not exported: trace sections are not in this " \
           "export yet." in after


def test_the_export_opens_the_project_file_once_per_profile_and_builds_no_ties(
        site, monkeypatch):
    """Each profile's questions (its heights, stations, datasets, context) share one open
    project file, and the ties of the sections (models of crossing profiles) are not
    built: on a survey of many lines every profile asked again about all the others."""
    from groundwork_geophysics.store import gpkg_store
    from groundwork_geophysics.ui.export_dialog import before_notes
    store, provider, *_ = site
    _flat_profiles_with_radargrams(store, 4)
    provider.notify_changed()
    monkeypatch.setattr(provider, "ties", lambda *a, **k: pytest.fail("ties are built"))
    opened = []
    real = gpkg_store.ogr.Open

    def counting(path, *args):
        opened.append(path)
        return real(path, *args)
    monkeypatch.setattr(gpkg_store.ogr, "Open", counting)
    scene = _gather(site)
    profiles = len(store.profiles())
    assert any(e.group == "Models" or e.group == "Interpretation" for e in scene.elements)
    assert len(opened) <= 2 * profiles + 6, len(opened)
    opened.clear()
    before_notes(store, provider)
    assert len(opened) <= 3, len(opened)


def test_the_export_dialog_says_before_exporting_what_it_leaves_out(site, tmp_path):
    from groundwork_geophysics.ui.export_dialog import ExportDialog, before_notes
    store, provider, *_ = site
    assert before_notes(store, provider) == [
        "Radargrams are not part of this export (5 radargrams on 1 profile)."]
    (tmp_path / "p_slices").mkdir()
    (tmp_path / "p_slices" / "slice_20-32ns.tif").write_bytes(b"")
    notes = before_notes(store, provider)
    assert notes == ["Radargrams and time slices are not part of this export (5 radargrams on 1 "
                     "profile)."]
    dialog = ExportDialog(tmp_path / "out", notes=notes)
    assert dialog.notes.text() == notes[0] and not dialog.notes.isHidden()
    # every text gets the height it needs at the dialog's width: none is clipped
    for label in (dialog.notes, dialog.findChildren(type(dialog.notes))[0]):
        assert label.minimumHeight() >= label.heightForWidth(600)
    assert dialog.height() <= 580
    dialog.deleteLater()


def test_nothing_exportable_answers_without_reading_anything(site, monkeypatch, tmp_path):
    from groundwork_geophysics.ui import export_dialog
    store, provider, p, *_ = site
    monkeypatch.setattr(provider, "is_local", lambda pid: True)
    monkeypatch.setattr(provider, "layers", lambda pid: pytest.fail("layers are built"))
    monkeypatch.setattr(provider, "channel_places",
                        lambda *a, **k: pytest.fail("the channels' tracks are read"))
    result, message = export_dialog.run_export(store, provider, tmp_path / "none", ("csv",))
    assert result is None and message == export_dialog.NOTHING


def test_time_slices_are_named_as_not_exported(site, tmp_path):
    from groundwork_geophysics.export.gather import slices_note
    from groundwork_geophysics.ui.export_dialog import done_message, export_project
    from groundwork_geophysics.ui.time_slice_layers import slice_folder
    from qgis.core import QgsProject
    store, provider, *_ = site
    assert slices_note(store) == ""
    folder = slice_folder(store)
    folder.mkdir()
    for name in ("slice_5-10ns.tif", "slice_10-15ns.tif"):
        (folder / name).write_bytes(b"II*\0")
    note = slices_note(store)
    assert note == ("2 time slices are not exported: they are GeoTIFF files in the folder "
                    "p_slices beside the project.")
    result = export_project(store, provider, tmp_path / "out", ("csv",), QgsProject())
    assert note in result.notes and note in done_message(result)


def test_the_interpretation_export_names_the_channel(site, tmp_path):
    from groundwork_geophysics.ui.interp_export import export_pieces
    store, provider, p, on, off = site
    version = store.current_version().id
    out = tmp_path / "interp.gpkg"
    assert export_pieces(store, version, None, str(out),
                         places=provider.channel_places(version)) == 2
    ds = ogr.Open(str(out))
    found = {}
    for i in range(ds.GetLayerCount()):
        layer = ds.GetLayer(i)
        assert "channel" in [f.GetName() for f in layer.schema]
        found.update({layer.GetName(): [f["channel"] for f in layer]})
    ds = None
    assert found == {"points_3d": ["Channel 5, LA050030"], "lines_3d": [None]} or \
        found == {"points_3d": ["Channel 5, LA050030"], "lines_3d": [""]}


def test_the_interpretation_export_says_how_many_pieces_it_holds_back(site):
    from groundwork_geophysics.ui.interp_export import held_back_lines
    store, provider, p, on, off = site
    lines = held_back_lines(store, store.current_version().id, None, {p.id})
    assert len(lines) == 1 and lines[0].endswith("2 interpretation pieces on it are left out.")
    assert "P1 has no heights yet" in lines[0]


def test_the_plugins_own_map_layers_name_the_channel(site):
    store, provider, p, on, off = site
    provider.rebuild_interpretation()
    ds = ogr.Open(str(store.path))
    try:
        points = {f["piece_id"]: f["channel"] for f in ds.GetLayerByName("interp_points_3d")}
        lines = {f["piece_id"]: f["channel"] for f in ds.GetLayerByName("interp_lines_3d")}
    finally:
        ds = None
    assert points == {on.id: "Channel 5, LA050030"} and lines[off.id] in ("", None)
