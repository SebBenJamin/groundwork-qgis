"""A made-up array radar for tests: one profile with a radargram per channel beside its line
(GSSI files given their sideways distances by hand, or IDS files that state their channel
number)."""
import numpy as np

from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations
from groundwork_geophysics.store.gpkg_store import ProjectStore
from gpr_files import write_dzt, write_ids_dt

NS = 1e-9
CRS = "EPSG:25832"
#: dataset id -> how far the channel ran beside the line (m, + to the left); c3 on the line
OFFSETS = {"c1": -0.24, "c2": -0.12, "c3": None, "c4": 0.12, "c5": 0.24}


def samples(k: int, n: int = 40, ns: int = 64) -> np.ndarray:
    """Quiet traces with a direct wave and a reflector whose time differs with ``k``."""
    a = np.random.default_rng(k).integers(-3, 4, (n, ns)).astype(np.int16)
    a[:, 4:7] = [400, -600, 300]
    a[:, 15 + 5 * (k % 8):17 + 5 * (k % 8)] = [300, -300]
    return a


def add_profile(store, name: str, xy=((0.0, 0.0), (0.8, 0.0)), z: float = 500.0):
    """A profile with heights along ``xy``; (profile, its station set)."""
    xyz = np.array([[x, y, z] for x, y in xy], dtype=float)
    p, s = profile_from_stations(name, store.crs_authid, xyz)
    store.save_profile(p)
    store.save_station_set(s)
    return p, s


def add_dzt(store, folder, p, s, did: str, k: int, offset=None, name: str | None = None,
            file: str | None = None) -> Dataset:
    """A GSSI radargram on ``p`` (40 traces, 64 ns), ``offset`` m beside the line."""
    from groundwork_geophysics import readers
    path = write_dzt(folder / (file or f"{p.name}_CH{k:02d}.DZT"), samples(k), 64.0)
    options = {"velocity": 1.0e8, "time_zero": 4 * NS}
    if offset is not None:
        options["lateral_offset"] = offset
    mt, sha = file_fingerprint(path)
    d = Dataset(did, p.id, s.id, "gpr_section", str(path), mt, sha, "gssi_dzt", options,
                readers.read(path, reader="gssi_dzt").provenance, name=name or f"Channel {k}")
    store.save_dataset(d)
    return d


def add_ids(store, folder, p, s, did: str, k: int, offset: float, swath: str = "0030",
            name: str | None = None) -> Dataset:
    """An IDS radargram on ``p`` whose file states channel ``k`` of the swath ``swath``."""
    from groundwork_geophysics import readers
    a = np.random.default_rng(k).integers(-300, 300, (40, 512)).astype(np.int16)
    path = write_ids_dt(folder / f"LA{k:02d}{swath}.DT", a, channel=k, offset=offset)
    mt, sha = file_fingerprint(path)
    options = {"velocity": 1.0e8}
    if offset:
        options["lateral_offset"] = offset
    d = Dataset(did, p.id, s.id, "gpr_section", str(path), mt, sha, "ids_dt", options,
                readers.read(path, reader="ids_dt").provenance, name=name or path.stem)
    store.save_dataset(d)
    return d


def make_swath(folder, offsets=OFFSETS, name: str = "P1", store=None):
    """(store, profile): a profile of 0.8 m with one GSSI radargram per entry of
    ``offsets``."""
    if store is None:
        store = ProjectStore.create(folder / "p.gpkg", CRS)
    p, s = add_profile(store, name)
    for k, (did, offset) in enumerate(offsets.items(), start=1):
        add_dzt(store, folder, p, s, did, k, offset)
    return store, p


def make_ids_swath(folder, n: int = 5, name: str = "P1", store=None, prefix: str = "c"):
    """(store, profile): ``n`` IDS channels, channel 1 on the right, 12 cm apart, the middle
    one on the line (its dataset has no sideways distance)."""
    if store is None:
        store = ProjectStore.create(folder / "p.gpkg", CRS)
    p, s = add_profile(store, name, xy=((0.0, 0.0), (2.0, 0.0)))
    for k in range(1, n + 1):
        add_ids(store, folder, p, s, f"{prefix}{k}", k, round(0.12 * (k - (n + 1) // 2), 2))
    return store, p
