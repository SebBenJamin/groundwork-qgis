"""A synthetic time-domain IP line for the pictures of scripts/render_ip_pictures.py: a
chargeable, conductive body and a resistive dyke in a two-layer ground, forward modelled
and inverted with pyGIMLi's ERTIPManager. Not field data.

Runs in an environment with pyGIMLi (1.6), never inside QGIS:

    python scripts/invert_synthetic_ip.py [out_dir]

Writes to ``out_dir`` (default scripts/data/synthetic_ip): ``synthetic.data`` (readings with
rhoa and ip in mV/V), ``synthetic_response.vector`` and ``synthetic_ip_response.vector`` (the
two model responses) and ``synthetic_model.vtk`` (pyGIMLi's result: Resistivity and ip).
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import pygimli.meshtools as mt  # noqa: E402
from pygimli.physics import ert  # noqa: E402

out = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    Path(__file__).resolve().parent / "data" / "synthetic_ip"
out.mkdir(parents=True, exist_ok=True)
np.random.seed(7)
scheme = ert.createData(elecs=np.linspace(0, 94, 48), schemeName="dd")
world = mt.createWorld(start=[-60, 0], end=[154, -50], layers=[-6], worldMarker=True)
body = mt.createPolygon([[30, -9], [46, -7], [52, -18], [36, -22]], isClosed=True, marker=3)
dyke = mt.createPolygon([[66, -6.5], [71, -6.5], [78, -30], [73, -30]], isClosed=True, marker=4)
geom = world + body + dyke
for p in scheme.sensors():
    geom.createNode(p); geom.createNode(p - [0, 0.2])
mesh = mt.createMesh(geom, quality=34, area=4)
rho = {1: 180.0, 2: 60.0, 3: 15.0, 4: 400.0}
m = {1: 0.005, 2: 0.01, 3: 0.12, 4: 0.03}                # chargeability (V/V)
res = np.array([rho[k] for k in mesh.cellMarkers()])
cha = np.array([m[k] for k in mesh.cellMarkers()])
d0 = ert.simulate(mesh, scheme=scheme, res=res, noiseLevel=0, noiseAbs=0)
d1 = ert.simulate(mesh, scheme=scheme, res=res / (1 - cha), noiseLevel=0, noiseAbs=0)
ma = 1 - np.asarray(d0["rhoa"]) / np.asarray(d1["rhoa"])  # apparent chargeability (Seigel)
data = scheme.copy()
data["rhoa"] = np.asarray(d1["rhoa"]) * (1 + 0.02 * np.random.randn(data.size()))
data["ip"] = (ma + 0.002 * np.random.randn(data.size())) * 1000   # mV/V
data["k"] = ert.createGeometricFactors(data)
data["err"] = np.full(data.size(), 0.03)
mgr = ert.ERTIPManager(data, verbose=False)
mgr.invert(verbose=False, lam=20, paraMaxCellSize=3, paraDepth=32, quality=34)
mgr.invertTDIP(verbose=False)
work = Path(tempfile.mkdtemp(prefix="synthetic_ip_"))
mgr.saveResult(str(work))                       # pyGIMLi's own files
shutil.copy(work / "ERTIPManager" / "resistivity.vtk", out / "synthetic_model.vtk")
shutil.rmtree(work, ignore_errors=True)
np.savetxt(out / "synthetic_ip_response.vector", np.asarray(mgr.invIP.response) * 1000, fmt="%.6e")
np.savetxt(out / "synthetic_response.vector", np.asarray(mgr.inv.response), fmt="%.6e")
data.save(str(out / "synthetic.data"), "a b m n rhoa ip err k")
print(json.dumps(dict(n=int(data.size()), chi2=float(mgr.inv.chi2()), chi2_ip=float(mgr.invIP.chi2()),
                      ip=[float(min(mgr.modelIP)) * 1000, float(max(mgr.modelIP)) * 1000],
                      rho=[float(min(mgr.model)), float(max(mgr.model))])))
