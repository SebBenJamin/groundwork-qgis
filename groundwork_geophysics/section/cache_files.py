"""The files the plugin keeps beside a project so that it opens fast, counted by kind, and
deleted on request or to keep them under a limit (the Cache window, ``ui.cache_dialog``).

Where they are, for ``<project>_groundwork.gpkg``:

- ``<project>_groundwork_cache``: the remembered reads of data files
  (``<dataset id>-<12 hex>.npz``, ``section.data``), the radargram picture levels
  (``<dataset id>.<16 hex>.levels.npz``, ``section.display_render``), the strips from web
  layers (``strip-<12 hex>.json``, ``section.context_layers``), and where radar tracks lie on
  the map and their measured frequencies (``track_extents.json``, ``track_ways.npz``,
  ``dewow_frequencies.json``). All of it is made again when needed.
- ``<project>_groundwork_3d``: the 3D view's contour lines (``<id>-<10 hex>.contours.npz``,
  made again when needed) and the point clouds and section pictures the 3D layers show
  (``.las`` with QGIS's ``.copc.laz``, ``.json`` with its ``.glb``). Those a layer of the
  project shows are part of the project and never offered; those no layer shows are left
  over (the 3D fill deletes such pictures by itself, ``view3d_layers._sweep_pictures``).
- ``<project>_groundwork_slices``: the time slices, layers of the project: never offered.

Left over (nothing the current code reads): a read whose dataset is gone or whose key is
not the one the current code makes for the dataset's file (another read format
``READ_FORMAT``, a changed file or option); picture levels and contour lines of a dataset
that is gone; a track or frequency file of another format number; an unfinished write
(``*.part``) older than an hour; any other file in the cache folder (the plugin writes no
other names there). Nothing outside these folders is ever deleted, nor anything reached
through a link or junction."""
from __future__ import annotations

import json
import os
import re
import stat
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

READS, PICTURES, HELPERS, STRIPS, CONTOURS, LEFTOVERS, VIEW3D, SLICES = (
    "reads", "pictures", "helpers", "strips", "contours", "leftovers", "view3d", "slices")


@dataclass(frozen=True)
class Kind:
    key: str
    title: str
    #: what the files are and what deleting them costs, in one line
    what: str
    #: False: part of the project, shown but never deleted here
    deletable: bool = True


KINDS = (
    Kind(READS, "Radargram and model reads",
         "Data files as read. Read again from the data files when a profile is next opened."),
    Kind(PICTURES, "Radargram pictures",
         "Drawn again from the reads when a radargram is next shown."),
    Kind(STRIPS, "Web layer strips",
         "Strips from web layers in the sections. Fetched again when a section is next drawn."),
    Kind(HELPERS, "Radar tracks and frequencies",
         "Where radar tracks lie on the map and their measured frequencies. Worked out again "
         "when needed."),
    Kind(CONTOURS, "3D contour lines",
         "Worked out again from the models when the 3D view next shows them."),
    Kind(LEFTOVERS, "Left over from earlier versions",
         "Reads of changed or removed data, files of earlier plugin versions, 3D files no "
         "layer shows and unfinished writes. Nothing uses them."),
    Kind(VIEW3D, "3D view layers",
         "Point clouds and section pictures that layers of the project show. Kept.",
         deletable=False),
    Kind(SLICES, "Time slices",
         "The time slice layers of the project. Kept.", deletable=False),
)
KIND_OF = {k.key: k for k in KINDS}
#: kinds the limit and Delete All may take
DELETABLE = tuple(k.key for k in KINDS if k.deletable)

#: an unfinished write younger than this (seconds) may be being written now: never touched
PART_AGE = 3600.0

_READ = re.compile(r"(.+)-[0-9a-f]{12}\.npz")
_LEVELS = re.compile(r"(.+)\.[0-9a-f]{16}\.levels\.npz")
_STRIP = re.compile(r"strip-[0-9a-f]{12}\.json")
_CONTOURS = re.compile(r"(.+)-[0-9a-f]{10}\.contours\.npz")
#: a 3D point cloud (with QGIS's index) or section picture (with its glTF) the plugin wrote
_CURTAIN = re.compile(r".+-[0-9a-f]{10}\.(las|copc\.laz|json|glb)")


@dataclass(frozen=True)
class Folders:
    cache: Path
    view3d: Path
    slices: Path

    def roots(self) -> tuple:
        """The folders files may be deleted from."""
        return (self.cache, self.view3d)


def folders_of(store) -> Folders:
    path = Path(store.path)
    return Folders(path.with_name(path.stem + "_cache"), path.with_name(path.stem + "_3d"),
                   path.with_name(path.stem + "_slices"))


@dataclass
class Facts:
    """What the survey needs to know of the project, gathered on the main thread."""
    folders: Folders
    #: the store (only its path and CRS are used, in any thread) and (dataset, its profile)
    #: of every dataset with a file, to name its current read; None: not known (every read of
    #: a dataset that is there counts as in use)
    store: object = None
    datasets: list = field(default_factory=list)
    dataset_ids: frozenset = frozenset()
    #: the files the project's layers show (``same_path`` form)
    layer_files: frozenset = frozenset()
    #: datasets of the profile open in the section: their files are never taken by the limit
    open_ids: frozenset = frozenset()


@dataclass
class Entry:
    path: str
    kind: str
    size: int
    #: when it was last used as far as can be told (seconds since the epoch)
    used: float
    dataset: str = ""
    #: a 3D file: deleted on the main thread only (a 3D fill may take it up meanwhile)
    curtain: bool = False


@dataclass
class Survey:
    entries: list = field(default_factory=list)
    #: plain sentences: folders left alone (links), files that could not be looked at
    notes: list = field(default_factory=list)
    done: bool = False

    def counts(self) -> dict:
        """kind -> (files, bytes) of every kind (0, 0 for one with no files)."""
        out = {k.key: [0, 0] for k in KINDS}
        for e in list(self.entries):
            out[e.kind][0] += 1
            out[e.kind][1] += e.size
        return {k: tuple(v) for k, v in out.items()}

    def total(self) -> int:
        """Bytes of the deletable kinds (the cache)."""
        return sum(e.size for e in list(self.entries) if e.kind in DELETABLE)


def same_path(path) -> str:
    """``path`` absolute, in the form two names of one file compare equal (no link is
    resolved: the files counted here are never reached through one)."""
    return os.path.normcase(os.path.abspath(str(path)))


def is_link(path) -> bool:
    """A symbolic link or a junction (or another reparse point) — never followed here."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return _links(st)


_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_NAME_SURROGATE = 0x20000000        # reparse tags of links and junctions (not of cloud files)


def _links(st) -> bool:
    """Whether a stat result (not followed) is a link or junction: a reparse point that
    names another place. A cloud placeholder (OneDrive) is a reparse point too, but no link."""
    if stat.S_ISLNK(st.st_mode):
        return True
    if not getattr(st, "st_file_attributes", 0) & _REPARSE:
        return False
    tag = getattr(st, "st_reparse_tag", None)
    return tag is None or bool(tag & _NAME_SURROGATE)


def gather_facts(store, project=None, provider=None) -> Facts:
    """The facts for ``survey`` (main thread: the store and the project's layers are read)."""
    folders = folders_of(store)
    datasets, ids = [], set()
    with store.reading():
        profiles = {p.id: p for p in store.profiles()}
        for d in store.datasets():
            ids.add(d.id)
            datasets.append((d, profiles.get(d.profile_id)))
    layer_files = set()
    if project is not None:
        for layer in project.mapLayers().values():
            for path in _layer_paths(layer):
                layer_files.add(same_path(path))
    open_ids = set()
    pid = getattr(provider, "active_profile_id", None)
    if pid:
        open_ids = {d.id for d, _p in datasets if d.profile_id == pid}
    return Facts(folders, store, datasets, frozenset(ids), frozenset(layer_files),
                 frozenset(open_ids))


def _layer_paths(layer) -> list:
    """The local files a layer shows (none for a web or memory layer)."""
    try:
        from qgis.core import QgsProviderRegistry
        source = layer.source()
        parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), source)
        path = parts.get("path") or ""
        if not path and source.startswith("url="):
            from qgis.PyQt.QtCore import QUrl
            path = QUrl(source[4:]).toLocalFile()
        if not path:
            path = source.split("|")[0]
        return [path] if path and os.path.isabs(path) else []
    except Exception:                           # noqa: BLE001 - an odd layer shows no file
        return []


def _current_reads(facts: Facts) -> dict | None:
    """dataset id -> the file name of its current read (None: no file to read now)."""
    if facts.store is None:
        return None
    from .data import current_read_file
    out = {}
    for d, profile in facts.datasets:
        f = current_read_file(facts.store, d, profile)
        out[d.id] = None if f is None else f.name
    return out


def _format_of(path: str, kind: str) -> int | None:
    try:
        if kind == "ways":
            with np.load(path, allow_pickle=False) as f:
                return int(f["format"])
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("format")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError,
            zipfile.BadZipFile):
        return None


def _files(folder: Path, notes: list, recursive: bool = False):
    """(DirEntry, its stat) of the plain files in ``folder``; links and junctions are skipped,
    and a folder that is one is left alone (said in ``notes``)."""
    if not folder.is_dir():
        return
    if is_link(folder):
        notes.append(f"{folder.name} is a link to another place: it is left alone here.")
        return
    stack = [str(folder)]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for entry in it:
                    try:
                        # (on Windows the folder listing holds all of it: no file is opened)
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if _links(st):
                        continue                # a link or junction: never followed
                    if stat.S_ISDIR(st.st_mode):
                        if recursive:
                            stack.append(entry.path)
                    elif stat.S_ISREG(st.st_mode):
                        yield entry, st
        except OSError:
            notes.append(f"{folder.name} could not be read completely.")


def survey(facts: Facts, into: Survey | None = None, cancelled=None) -> Survey:
    """Count the files of ``facts``' folders by kind (any thread). Entries are appended to
    ``into`` as they are found, so another thread can show them growing."""
    out = into if into is not None else Survey()
    current = _current_reads(facts)
    now = time.time()
    ids = facts.dataset_ids

    def add(entry, st, kind, dataset="", curtain=False):
        out.entries.append(Entry(entry.path, kind, int(st.st_size),
                                 max(float(st.st_mtime), float(st.st_atime)), dataset, curtain))

    def part(entry, st) -> bool:
        if not entry.name.endswith(".part"):
            return False
        if now - st.st_mtime > PART_AGE:
            add(entry, st, LEFTOVERS)
        return True                             # a young one may be written now: not counted

    from .data import TRACKS_FORMAT
    from .time_slices import FREQUENCIES_FILE, FREQUENCY_FORMAT
    for entry, st in _files(facts.folders.cache, out.notes):
        if cancelled is not None and cancelled():
            return out
        name = entry.name
        if part(entry, st):
            continue
        m = _READ.fullmatch(name)
        if m:
            did = m.group(1)
            stale = did not in ids or (current is not None and current.get(did) is not None
                                       and current[did] != name)
            add(entry, st, LEFTOVERS if stale else READS, did)
            continue
        m = _LEVELS.fullmatch(name)
        if m:
            add(entry, st, PICTURES if m.group(1) in ids else LEFTOVERS, m.group(1))
        elif _STRIP.fullmatch(name):
            add(entry, st, STRIPS)
        elif name == "track_extents.json":
            add(entry, st, HELPERS)
        elif name == "track_ways.npz":
            add(entry, st, HELPERS if _format_of(entry.path, "ways") == TRACKS_FORMAT
                else LEFTOVERS)
        elif name == FREQUENCIES_FILE:
            add(entry, st, HELPERS if _format_of(entry.path, "json") == FREQUENCY_FORMAT
                else LEFTOVERS)
        else:
            add(entry, st, LEFTOVERS)
    for entry, st in _files(facts.folders.view3d, out.notes):
        if cancelled is not None and cancelled():
            return out
        name = entry.name
        if part(entry, st):
            continue
        m = _CONTOURS.fullmatch(name)
        if m:
            add(entry, st, CONTOURS if m.group(1) in ids else LEFTOVERS, m.group(1))
        elif _CURTAIN.fullmatch(name):
            shown = any(same_path(p) in facts.layer_files for p in _companions(entry.path))
            add(entry, st, VIEW3D if shown else LEFTOVERS, curtain=not shown)
        else:
            add(entry, st, VIEW3D)              # not the plugin's name: kept
    for entry, st in _files(facts.folders.slices, out.notes, recursive=True):
        if cancelled is not None and cancelled():
            return out
        add(entry, st, SLICES)
    out.done = True
    return out


def _companions(path: str) -> tuple:
    """A 3D file with the one it belongs to: a cloud's index belongs to its ``.las``, a
    picture's glTF to its ``.json`` (the file a layer shows)."""
    if path.endswith(".copc.laz"):
        return (path, path[:-len(".copc.laz")] + ".las")
    if path.endswith(".glb"):
        return (path, path[:-4] + ".json")
    return (path,)


def inside(path: str, roots) -> bool:
    """Whether ``path`` is a plain file (no link) right inside one of ``roots``, a root that
    is no link or junction itself."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or is_link(path):
        return False
    parent = same_path(os.path.dirname(os.path.abspath(path)))
    return any(parent == same_path(root) and os.path.isdir(root) and not is_link(root)
               for root in roots)


@dataclass
class Deleted:
    files: int = 0
    size: int = 0
    #: files that could not be deleted (held open, refused)
    failed: int = 0


def delete(entries, folders: Folders, cancelled=None) -> Deleted:
    """Delete ``entries`` (deletable kinds only, plain files right inside the cache
    folders); one that is held open or is not such a file is left. Any thread, but 3D files
    (``Entry.curtain``) only on the main thread."""
    out = Deleted()
    roots = folders.roots()
    for e in entries:
        if cancelled is not None and cancelled():
            break
        if e.kind not in DELETABLE or not inside(e.path, roots):
            out.failed += 1
            continue
        try:
            os.unlink(e.path)
        except FileNotFoundError:
            continue
        except OSError:
            out.failed += 1
            continue
        out.files += 1
        out.size += e.size
    return out


def limit_plan(entries, limit: int | None, open_ids=frozenset()) -> list:
    """What to delete to bring the cache under ``limit`` bytes (None: no limit, nothing):
    left-overs first, then the files used longest ago; never a file of a dataset open in
    the section (``open_ids``) and never a 3D file (a 3D fill may take one up meanwhile)."""
    if limit is None:
        return []
    cache = [e for e in entries if e.kind in DELETABLE]
    total = sum(e.size for e in cache)
    if total <= limit:
        return []
    takeable = [e for e in cache if not e.curtain and not (e.dataset and e.dataset in open_ids)]
    takeable.sort(key=lambda e: (e.kind != LEFTOVERS, e.used))
    out = []
    for e in takeable:
        if total <= limit:
            break
        out.append(e)
        total -= e.size
    return out


# -- the limit: one setting for this computer -------------------------------------------------
def _limit_key() -> str:
    from ..ids import LEGACY_ID
    return f"{LEGACY_ID}/cache/limit_gb"


def _read_limit():
    from qgis.core import QgsSettings
    return QgsSettings().value(_limit_key(), 0)


def _write_limit(value: float) -> None:
    from qgis.core import QgsSettings
    QgsSettings().setValue(_limit_key(), value)


def limit_gb() -> float | None:
    """The limit set on this computer in GB (10^9 bytes); None: no limit (the default)."""
    try:
        value = float(_read_limit() or 0)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def limit_bytes() -> int | None:
    gb = limit_gb()
    return None if gb is None else int(gb * 1000 ** 3)


def set_limit_gb(gb: float | None) -> None:
    from ..core.cache_use import set_limited
    _write_limit(float(gb) if gb else 0.0)
    set_limited(bool(gb))
