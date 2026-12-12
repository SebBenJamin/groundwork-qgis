"""A small project of radargrams for the time-slice tests: two profiles with channel files of
known amplitudes (written by ``gpr_files.write_ids_dt``)."""
from __future__ import annotations

import numpy as np

from gpr_files import write_ids_dt

NS = 1e-9
WINDOW = 90 * NS                        # the recorded time of every file
STEP = WINDOW / 512
TIME_ZERO = 10 * NS
N_TRACES = 10
CRS = "EPSG:25832"


def amplitudes(strength: int, n: int = N_TRACES) -> np.ndarray:
    """``n`` traces that are 0 but for ``strength`` between 28 and 42 ns of the record, which
    is 18 to 32 ns after ``TIME_ZERO``."""
    a = np.zeros((n, 512), np.int16)
    a[:, int(28 * NS / STEP):int(42 * NS / STEP)] = strength
    return a


def add_radargram(store, folder, profile, name: str, strength: int, offset: float = 0.0,
                  **options):
    """Write a channel file of 1 m trace spacing and add it to ``profile``; its first trace
    lies at the line's start. Returns the dataset."""
    from groundwork_geophysics import readers
    from groundwork_geophysics.core.model import Dataset, file_fingerprint
    path = write_ids_dt(folder / f"{name}.dt", amplitudes(strength), window_s=WINDOW,
                        spacing=1.0)
    provenance = readers.read(path, reader="ids_dt").provenance
    opts = {"position": "file", "velocity": 1.0e8, "time_zero": TIME_ZERO, "zero": "ground",
            "placement": {"zero": 0.0, "direction": 1}, **options}
    if offset:
        opts["lateral_offset"] = offset
    mtime, sha = file_fingerprint(path)
    dataset = Dataset(name, profile.id, "", "gpr_section", str(path), mtime, sha, "ids_dt",
                      opts, provenance, name=name)
    store.save_dataset(dataset)
    return dataset


def make_store(folder):
    """(store, profile A, profile B): A runs east from (0.5, 0.5) and holds the radargrams
    ``a1`` (strength 100) and ``a2`` (300, 2 m to the left: north); B runs north from
    (20.5, 0.5) and holds ``b1`` (50). Each has 10 traces, 1 m apart."""
    from groundwork_geophysics.core.model import Profile
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    store = ProjectStore.create(folder / "p.gpkg", CRS)
    a = Profile("pa", "A", np.array([[0.5, 0.5], [10.5, 0.5]]), CRS)
    b = Profile("pb", "B", np.array([[20.5, 0.5], [20.5, 10.5]]), CRS)
    store.save_profile(a)
    store.save_profile(b)
    add_radargram(store, folder, a, "a1", 100)
    add_radargram(store, folder, a, "a2", 300, offset=2.0)
    add_radargram(store, folder, b, "b1", 50)
    return store, a, b


def cell(grid, x: float, y: float) -> float:
    """The grid's value in the cell that holds the map point (x, y)."""
    return float(grid.values[int((grid.y_top - y) / grid.cell), int((x - grid.x0) / grid.cell)])
