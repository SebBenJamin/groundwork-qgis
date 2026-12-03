"""Edwards soundings demo: the committed demo_edwards/ folder (offline checks only, on a copy:
the suite never writes to a committed demo store)."""
import shutil
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
EDWARDS = REPO / "demo_edwards"
TEM = ["TEM line 2", "TEM line 4", "TEM line 5"]
ERT = ["ERT line 2", "ERT line 4", "ERT line 5", "ERT line 6A"]
MAX_BYTES = 9_000_000           # the whole demo folder
#: the soundings within the entry's 50 m of each ERT line (6A has no TEM survey)
ON_ERT = {"ERT line 2": 3, "ERT line 4": 5, "ERT line 5": 10, "ERT line 6A": 0}


@pytest.fixture
def opened(qgis_app, tmp_path):
    """(project, store, provider) of a copy of the demo."""
    from qgis.core import QgsProject

    from groundwork_geophysics.section.context_layers import ContextGatherer
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.ui.project_actions import attach_store

    copy = tmp_path / "demo_edwards"
    shutil.copytree(EDWARDS, copy, ignore=shutil.ignore_patterns("*-wal", "*-shm"))
    prj = QgsProject()
    assert prj.read(str(copy / "edwards_project.qgz"))
    st = attach_store(prj)
    assert st.path.parent == copy
    prov = SectionDataProvider(st)
    prov.context_source = ContextGatherer(prj, st.crs_authid, lambda: None).items_for
    yield prj, st, prov
    prj.clear()


def test_edwards_demo_opens_offline(opened):
    prj, st, prov = opened
    assert sorted(p.name for p in st.profiles()) == sorted(TEM + ERT)
    for p in st.profiles():
        assert all(lyr.error is None for lyr in prov.layers(p.id)), p.name
    offline = [lyr for lyr in prj.mapLayers().values() if lyr.providerType() in ("ogr", "gdal")]
    assert offline and all(lyr.isValid() for lyr in offline)


def test_edwards_ert_lines_carry_the_release_models_and_two_reinversions(opened):
    _prj, st, prov = opened
    for p in st.profiles():
        if p.name not in ERT:
            continue
        names = sorted(d.name for d in st.datasets(p.id))
        assert f"{p.name}: preliminary model (USGS)" in names
        twice = p.name in ("ERT line 2", "ERT line 5")
        assert (f"{p.name}: re-inverted (pyGIMLi, not USGS)" in names) == twice
        assert len(names) == (2 if twice else 1)
        for layer in prov.layers(p.id):
            assert layer.mesh.quantity == "resistivity"
            assert 0.5 < layer.mesh.values.min() and layer.mesh.values.max() < 5000


def test_edwards_tem_lines_have_a_fill(opened):
    _prj, st, _prov = opened
    for p in st.profiles():
        if p.name in TEM:
            assert len(st.datasets(p.id)) == 1, p.name        # the fill between soundings


def test_edwards_soundings_entry_and_layers(opened):
    from groundwork_geophysics.ui.context_dialog import read_settings
    prj, _st, _prov = opened
    [entry] = read_settings(prj).soundings
    assert entry.method == "TEM" and entry.distance == 50.0 and entry.colour == "section"
    points, table = prj.mapLayer(entry.layer_id), prj.mapLayer(entry.log_layer_id)
    assert points.featureCount() == 23                          # one of the 24 files is not read
    assert table.featureCount() == 23 * 20                      # 20 layers each
    names = {f["name"] for f in points.getFeatures()}
    assert "L5-20-1_Project49" in names and len(names) == 23    # every sounding its own name


def test_edwards_soundings_stand_on_the_ert_sections(opened):
    from groundwork_geophysics.section.context_layers import ContextGatherer
    prj, st, _prov = opened
    gatherer = ContextGatherer(prj, st.crs_authid, lambda: None)
    for p in st.profiles():
        if p.name in ON_ERT:
            items = gatherer.items_for(p)
            got = [q for q in items.points if q.kind == "sounding"]
            assert len(got) == ON_ERT[p.name], p.name


def test_edwards_files_are_the_release_s_and_small():
    from scripts.package import files_under
    tem = sorted(p.name for p in (EDWARDS / "data" / "tem").rglob("*.xyz"))
    assert len(tem) == 24 and "L2-40-3_Project59_SMOOTH_inv.xyz" in tem
    ert = sorted(p.name for p in (EDWARDS / "data" / "ert").iterdir())
    assert ert == sorted([f"{s}_Preliminary_processed_ERT.dat"
                          for s in ("L2NS0610", "L4NS0601", "L5NS0604", "6ANS0606")]
                         + ["L2NS0610_pygimli_model.txt", "L5NS0604_pygimli_model.txt"])
    assert sorted(p.name for p in (EDWARDS / "context").iterdir()
                  if not p.name.endswith(".aux.xml")) == ["dem_3dep_5m.tif"]
    assert sum(f.stat().st_size for f in files_under(EDWARDS)) < MAX_BYTES
    # the re-inverted models are the committed results of scripts/invert_edwards.py
    for stem in ("L2NS0610", "L5NS0604"):
        name = f"{stem}_pygimli_model.txt"
        assert (EDWARDS / "data" / "ert" / name).read_bytes() \
            == (REPO / "scripts" / "data" / "edwards" / name).read_bytes()


def test_edwards_attribution_names_sources():
    text = (EDWARDS / "ATTRIBUTION.md").read_text(encoding="utf-8")
    for needed in ("10.5066/P9ZGZTA4", "Public domain", "3DEP", "OpenStreetMap", "pyGIMLi",
                   "not U.S. Geological Survey models", "L5-20-1"):
        assert needed in text, needed


def test_edwards_project_has_no_personal_traces():
    with zipfile.ZipFile(EDWARDS / "edwards_project.qgz") as zf:
        qgs = next(zf.read(n) for n in zf.namelist() if n.endswith(".qgs")).decode("utf-8")
    assert "D:/" not in qgs and "C:/" not in qgs and "D:\\" not in qgs
    assert "saveUser=" not in qgs or 'saveUser=""' in qgs
