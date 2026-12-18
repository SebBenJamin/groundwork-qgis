"""The stored layout of a remembered read is pinned to its format number: a change to what a
read file holds that forgets to raise ``READ_FORMAT`` fails here (old files would be taken
for new ones after an update)."""
import json

import numpy as np

from groundwork_geophysics.core import read_cache
from groundwork_geophysics.core.trace_section import TraceSection
from groundwork_geophysics.readers.base import ReaderResult
from tests.core.test_read_cache import _result

#: READ_FORMAT -> the layout its files have: (array name, dtype kind, dimensions) of each
#: array, and the keys of ``meta``, for a trace section (with numbers and positions) and for
#: a cell model (with coverage). Raise READ_FORMAT and pin its layout here when it changes.
PINNED = {
    5: {
        "traces": ([("amplitudes", "i", 2), ("meta", "U", 0), ("numbers", "i", 1),
                    ("positions", "f", 2), ("x", "f", 1)],
                   ["domain", "first", "kind", "provenance", "quantity", "step", "unit",
                    "z_kind"]),
        "mesh": ([("cells", "i", 2), ("coverage", "f", 1), ("meta", "U", 0), ("values", "f", 1),
                  ("vertices", "f", 2)],
                 ["coverage_cut", "provenance", "quantity", "unit", "z_kind"]),
    },
}


def _layout(path):
    with np.load(path, allow_pickle=False) as data:
        arrays = sorted((name, data[name].dtype.kind, data[name].ndim) for name in data.files)
        meta = sorted(json.loads(str(data["meta"])))
    return arrays, meta


def _traces():
    s = TraceSection(np.arange(6, dtype=np.int16).reshape(2, 3), np.array([0.0, 2.0]), 0.0,
                     1e-10, "time", numbers=np.array([7, 8]))
    return ReaderResult(None, "depth", {"k": 1}, traces=s,
                        positions=np.array([[1.0, 2.0], [3.0, 4.0]]))


def test_the_stored_layout_is_the_one_pinned_to_the_read_format(tmp_path):
    assert read_cache.READ_FORMAT in PINNED, "pin the layout of the new READ_FORMAT here"
    pinned = PINNED[read_cache.READ_FORMAT]
    for kind, result in (("traces", _traces()), ("mesh", _result())):
        path = tmp_path / f"{kind}.npz"
        assert read_cache.save_result(path, result)
        arrays, meta = _layout(path)
        assert (arrays, meta) == (sorted(pinned[kind][0]), sorted(pinned[kind][1])), (
            f"what a remembered {kind} read holds changed: raise READ_FORMAT "
            "(core/read_cache.py) and pin the new layout")
