"""Package Project…: a copy of the QGIS project, the Groundwork file, the linked model files
and the project's local layers in one folder, with every link pointing inside it, so it opens
on another computer. The user's own project and files are only read.

``make_plan`` (main thread) lists what goes in; ``write_package`` (any thread: file copies,
SQLite, the project file's XML) writes it. No path of the source computer is left in the
copies this module rewrites: links become relative, a path in the project file or the
Groundwork file points to its file's place in the package, and one whose file is not packed
is cut to its file name.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path

DATA_DIR, LAYERS_DIR = "data", "layers"
#: files that belong to a layer's file: beside a shapefile, and beside any raster or vector
SHAPE_PARTS = (".shx", ".dbf", ".prj", ".cpg", ".qix", ".sbn", ".sbx", ".qmd", ".qpj")
ADDED_PARTS = (".aux.xml", ".ovr", ".qmd")
WORLD_PARTS = (".tfw", ".jgw", ".pgw", ".wld", ".prj")
SQLITE_PARTS = (".gpkg", ".sqlite", ".db")
#: a text that is an absolute path of some computer
ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/(?:home|Users|mnt|media|tmp|var|opt|srv|Volumes)/)")

ONLINE = "an online or database layer: it stays a link"
TEMPORARY = "a temporary layer: it is in no file"
MISSING = "its file is not found"
MISSING_MANY = "their files are not found"
#: more files of one profile than this that are not found are counted, not named
NAMED = 3
#: of the files the project file names that are not packed, this many are named
NAMED_FILES = 5
LEFT_OUT = "left out"


@dataclass
class Item:
    """One file (or folder) of the package. ``key``: its source path, normalised;
    ``target``: where it lies in the package (POSIX, relative); ``parts``: the files beside
    it that go with it, as (source, target)."""
    kind: str                           # "project", "store", "data", "layer", "file"
    label: str
    source: Path
    target: str
    size: int = 0
    parts: list = field(default_factory=list)
    layer_ids: list = field(default_factory=list)
    optional: bool = False
    #: for a virtual raster or vector (.vrt): the files it points to, source key -> target
    links: dict = field(default_factory=dict)
    #: the profile whose array radar the file is a channel of ("" for any other file): the
    #: dialog shows a swath's channel files as one row
    swath: str = ""

    @property
    def key(self) -> str:
        return _key(self.source)


@dataclass
class Plan:
    project_file: Path
    store_path: Path
    items: list
    #: (label, reason) of what cannot go in
    skipped: list
    #: dataset id -> (source path in the package, reader options with the files beside it)
    datasets: dict
    #: layer id -> (provider key, source as the project holds it, its file)
    layers: dict
    logo: tuple | None = None           # (the variable's value now, its item) to rewrite
    #: profile name -> the labels in ``skipped`` of its data files that are not found
    missing: dict = field(default_factory=dict)

    def total(self, left_out=frozenset()) -> int:
        return sum(i.size for i in self.items if i.key not in left_out)


@dataclass
class Result:
    folder: Path
    files: int
    size: int
    zip_path: Path | None = None
    #: what the reader of the result should know (left out, not packed, references kept)
    notes: list = field(default_factory=list)


class Cancelled(Exception):
    pass


def _key(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _size(path: Path) -> int:
    if path.is_dir():
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return path.stat().st_size if path.is_file() else 0


def safe_name(text: str) -> str:
    """``text`` as a folder name: letters, digits, dot, dash and underscore kept."""
    out = re.sub(r"[^\w.\-]+", "_", text.strip(), flags=re.UNICODE).strip("._")
    return out or "profile"


class _Names:
    """Hands out target paths, each once: a second file of the same name gets ``_2``…; the
    same file (``key``, its source) asked for again keeps the place it has."""

    def __init__(self):
        #: target, lower case -> the key of the file placed there ("" when not told)
        self.taken: dict = {}

    def free(self, folder: str, name: str, key: str = "") -> bool:
        owner = self.taken.get(f"{folder}/{name}".lower())
        return owner is None or bool(key) and owner == key

    def take(self, folder: str, name: str, key: str = "") -> str:
        stem, suffix = os.path.splitext(name)
        candidate, n = name, 1
        while not self.free(folder, candidate, key):
            n += 1
            candidate = f"{stem}_{n}{suffix}"
        self.taken[f"{folder}/{candidate}".lower()] = key
        return f"{folder}/{candidate}" if folder else candidate


def _beside(path: Path, target: str) -> list:
    """The files that belong to the layer file ``path``, as (source, target beside it)."""
    folder, name = os.path.split(target)
    stem = os.path.splitext(name)[0]
    found = []
    wanted = [(path.name + ext, name + ext) for ext in ADDED_PARTS]
    wanted += [(path.stem + ext, stem + ext) for ext in WORLD_PARTS]
    if path.suffix.lower() == ".shp":
        wanted += [(path.stem + ext, stem + ext) for ext in SHAPE_PARTS]
    try:
        there = {p.name.lower(): p for p in path.parent.iterdir() if p.is_file()}
    except OSError:
        return found
    seen = set()
    for source_name, target_name in wanted:
        hit = there.get(source_name.lower())
        if hit is not None and hit.name.lower() not in seen and hit != path:
            seen.add(hit.name.lower())
            found.append((hit, f"{folder}/{target_name}" if folder else target_name))
    return found


#: the elements of a GDAL or OGR .vrt that name a file
VRT_TAGS = ("SourceFilename", "SrcDataSource")


def _vrt_elements(tree, vrt: Path):
    """(element, the file it names) for every file reference of the .vrt read from ``vrt``:
    relative ones resolved against its folder."""
    for element in tree.iter():
        text = (element.text or "").strip()
        if element.tag not in VRT_TAGS or not text:
            continue
        relative = element.get("relativeToVRT") == "1"
        yield element, (vrt.parent / text if relative else Path(text))


def _vrt_parts(vrt: Path, target: str, names: "_Names", links: dict) -> list:
    """The files a virtual raster or vector points to, as (source, target) in a folder of
    its own beside it; a .vrt among them is followed down. ``links`` collects source key ->
    target for rewriting the copies."""
    import xml.etree.ElementTree as ET  # nosec B405
    try:
        tree = ET.parse(vrt)  # nosec B314
    except (ET.ParseError, OSError):
        return []
    folder = f"{os.path.dirname(target)}/{Path(target).stem}_files"
    parts = []
    for _element, source in _vrt_elements(tree, vrt):
        if not source.is_file() or _key(source) in links:
            continue
        placed = names.take(folder, source.name)
        links[_key(source)] = placed
        parts.append((source, placed))
        parts += _beside(source, placed)
        if source.suffix.lower() == ".vrt":
            parts += _vrt_parts(source, placed, names, links)
    return parts


def _rewrite_vrt(source: Path, copy: Path, folder: Path, links: dict) -> None:
    """Make the copied .vrt ``copy`` (of ``source``) point to the packed copies of its
    files, relative to itself; a file that is not packed is left as its name only."""
    import xml.etree.ElementTree as ET  # nosec B405
    try:
        tree = ET.parse(copy)  # nosec B314
    except (ET.ParseError, OSError):
        return
    for element, named in _vrt_elements(tree, source):
        placed = links.get(_key(named))
        if placed is not None:
            element.text = Path(os.path.relpath(folder / placed, copy.parent)).as_posix()
            element.set("relativeToVRT", "1")
        elif ABSOLUTE.match((element.text or "").strip()):
            element.text = named.name           # not found here: no path of this computer
            element.set("relativeToVRT", "1")
    tree.write(copy, encoding="utf-8")


def _data_folder(names: _Names, folder: str, path: Path, companions: list) -> str:
    """Where in the package the data file ``path`` goes when its reader finds
    ``companions`` beside it by their names: the profile's folder, else (another file of
    one of those names is there already, another run's electrodes.dat, say) a folder of its
    own in it, named after the folder it comes from."""
    files = [path, *companions]
    sub = f"{folder}/{safe_name(path.parent.name)}"
    for n in range(1, 10000):
        here = folder if n == 1 else sub if n == 2 else f"{sub}_{n - 1}"
        if all(names.free(here, f.name, _key(f)) for f in files):
            return here
    return f"{sub}_{_key(path)}"                  # never reached in practice


def _data_parts(path: Path, item: Item, options: dict, names: _Names,
                companions: list) -> tuple[list, dict, list]:
    """The files read along with the data file ``path`` (packed as ``item``) as (source,
    target): those its reader finds beside it by their names (``companions``, under those
    names) and those named in the reader options (``FILE_OPTIONS``, beside it, the options
    then naming them by their name in the package); the options so changed; and the names
    of the files the options name that are not found."""
    from ..readers.base import FILE_OPTIONS
    folder = os.path.dirname(item.target)
    parts, options, missing = [], dict(options or {}), []
    for extra in companions:
        if _key(extra) != item.key:
            parts.append((extra, names.take(folder, extra.name, _key(extra))))
    for key in FILE_OPTIONS:
        value = options.get(key)
        if not value or not isinstance(value, str):
            continue
        full = Path(value) if os.path.isabs(value) else path.parent / value
        if not full.is_file():
            missing.append(full.name)
            options[key] = full.name            # an absolute path never travels
            continue
        target = item.target if _key(full) == item.key else \
            names.take(folder, full.name, _key(full))
        options[key] = os.path.basename(target)
        if _key(full) != item.key and all(t != target for _p, t in parts):
            parts.append((full, target))
    return parts, options, missing


def skipped_lines(plan: Plan) -> list[tuple[str, str]]:
    """``plan.skipped`` for reading: the data files of one profile that are not found, when
    they are more than ``NAMED``, as one line with their count."""
    many = {label: profile for profile, labels in plan.missing.items() if len(labels) > NAMED
            for label in labels}
    out, said = [], set()
    for label, reason in plan.skipped:
        profile = many.get(label) if reason == MISSING else None
        if profile is None:
            out.append((label, reason))
        elif profile not in said:
            said.add(profile)
            out.append((f"{profile}: {len(plan.missing[profile])} data files", MISSING_MANY))
    return out


def _channel_ids(provider, profile_id: str) -> set:
    """The datasets of ``profile_id`` that are the channels of its array radar."""
    channels = getattr(provider, "channels", None)
    group = channels(profile_id) if channels is not None else None
    return set() if group is None else set(group.ids)


def make_plan(project, store, provider) -> Plan:
    """What a package of ``project`` with its Groundwork ``store`` holds. Raises ValueError
    when the QGIS project has no file yet."""
    from qgis.core import QgsProviderRegistry

    from .. import readers
    from ..core.dataset_types import is_fill_kind
    from ..plates.build import plate_logo
    name = project.fileName()
    if not name or not Path(name).is_file():
        raise ValueError("Save the QGIS project first: a package is made from its file.")
    project_file, store_path = Path(name).resolve(), Path(store.path).resolve()
    names = _Names()
    items = [Item("project", project_file.name, project_file, names.take("", project_file.name),
                  _size(project_file)),
             Item("store", store_path.name, store_path, names.take("", store_path.name),
                  _size(store_path))]
    by_key = {items[1].key: items[1]}
    skipped, datasets, layers, missing = [], {}, {}, {}
    from .time_slice_layers import slice_folder
    slices = slice_folder(store).resolve()
    for profile in store.profiles():
        folder = f"{DATA_DIR}/{safe_name(profile.name)}"
        channels = None
        for d in store.datasets(profile.id):
            if is_fill_kind(d.kind) or not d.source_path:
                continue
            path = Path(provider.source_path(d))
            label = f"{profile.name}: {d.name or path.name}"
            if not path.is_file():
                skipped.append((label, MISSING))
                missing.setdefault(profile.name, []).append(label)
                continue
            companions = readers.companions(path, d.reader or None, d.reader_options)
            item = by_key.get(_key(path))
            if item is None:
                if channels is None:
                    channels = _channel_ids(provider, profile.id)
                place = _data_folder(names, folder, path, companions) if companions else folder
                item = Item("data", label, path, names.take(place, path.name, _key(path)),
                            _size(path), swath=profile.name if d.id in channels else "")
                by_key[item.key] = item
                items.append(item)
            parts, options, gone = _data_parts(path, item, d.reader_options, names, companions)
            for part in parts:
                if part not in item.parts:
                    item.parts.append(part)
                    item.size += _size(part[0])
            skipped += [(f"{label}: {name}", MISSING) for name in gone]
            datasets[d.id] = (item.target, options)
    registry = QgsProviderRegistry.instance()
    for layer in project.mapLayers().values():
        provider_key = layer.providerType()
        try:
            parts = registry.decodeUri(provider_key, layer.source())
        except Exception:                       # a provider without a readable source
            parts = {}
        path = parts.get("path") or ""
        if not path or not ABSOLUTE.match(str(path)) and not os.path.exists(path):
            skipped.append((layer.name(), TEMPORARY if provider_key == "memory" else ONLINE))
            continue
        path = Path(path)
        if not path.exists():
            skipped.append((layer.name(), MISSING))
            continue
        item = by_key.get(_key(path))
        if item is None:
            # a time slice keeps its place beside the Groundwork file: Time Slices… run
            # again in the package writes over it
            own = path.resolve().parent == slices
            target = names.take(slices.name if own else LAYERS_DIR, path.name)
            item = Item("layer", layer.name(), path, target, _size(path), optional=True)
            item.parts = [] if path.is_dir() else _beside(path, target)
            if path.suffix.lower() == ".vrt":
                item.parts += _vrt_parts(path, target, names, item.links)
            item.size += sum(_size(p) for p, _t in item.parts)
            by_key[item.key] = item
            items.append(item)
        elif item.kind == "layer" and layer.name() not in item.label.split(", "):
            item.label += ", " + layer.name()
        item.layer_ids.append(layer.id())
        layers[layer.id()] = (provider_key, layer.source(), str(path))
    logo = None
    value = plate_logo(project)
    if value:
        path = Path(value) if os.path.isabs(value) else project_file.parent / value
        if path.is_file():
            item = by_key.get(_key(path))
            if item is None:
                item = Item("file", f"Plates' logo: {path.name}", path,
                            names.take(LAYERS_DIR, path.name), _size(path))
                items.append(item)
            logo = (value, item)
        else:
            skipped.append((f"Plates' logo: {path.name}", MISSING))
    return Plan(project_file, store_path, items, skipped, datasets, layers, logo, missing)


def layer_sources(plan: Plan, folder: Path) -> dict:
    """Layer id -> its source as the packaged project file holds it (relative to the
    package), for every layer with a file: also one that is left out, so that no path of
    this computer stays in the project file and its file can be put there later. Main
    thread: asks the data providers."""
    from qgis.core import QgsPathResolver, QgsProviderRegistry, QgsReadWriteContext
    registry = QgsProviderRegistry.instance()
    context = QgsReadWriteContext()
    context.setPathResolver(QgsPathResolver(str(folder / plan.project_file.name)))
    targets = {i.key: i.target for i in plan.items}
    out = {}
    for layer_id, (provider_key, source, path) in plan.layers.items():
        new_path = (folder / targets[_key(path)]).as_posix()
        if path in source:
            moved = source.replace(path, new_path)
        elif path.replace("\\", "/") in source:
            moved = source.replace(path.replace("\\", "/"), new_path)
        else:
            parts = registry.decodeUri(provider_key, source)
            parts["path"] = new_path
            moved = registry.encodeUri(provider_key, parts)
        out[layer_id] = registry.absoluteToRelativeUri(provider_key, moved, context)
    return out


# -- writing ------------------------------------------------------------------------------------
def _copy_sqlite(source: Path, target: Path) -> None:
    """A consistent copy of an SQLite file (a GeoPackage), also of what still lies in its
    write-ahead log."""
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target)
    elif source.suffix.lower() in SQLITE_PARTS:
        try:
            _copy_sqlite(source, target)
        except sqlite3.Error:                   # not an SQLite file after all
            shutil.copy2(source, target)
    else:
        shutil.copy2(source, target)


def _scrubbed(value, mapped: dict):
    """``value`` with every absolute path replaced: by its place in the package when it is
    packed, else by its file name. (changed, new value)."""
    if isinstance(value, str):
        if ABSOLUTE.match(value):
            return True, mapped.get(_key(value), re.split(r"[\\/]", value.rstrip("\\/"))[-1])
        return False, value
    if isinstance(value, list):
        done = [_scrubbed(v, mapped) for v in value]
        return any(c for c, _v in done), [v for _c, v in done]
    if isinstance(value, dict):
        done = {k: _scrubbed(v, mapped) for k, v in value.items()}
        return any(c for c, _v in done.values()), {k: v for k, (_c, v) in done.items()}
    return False, value


def scrub_store(path: Path, mapped: dict) -> int:
    """Take every absolute path out of the text columns of the Groundwork file ``path`` (a
    copy): plain values and those inside JSON. Returns how many values changed."""
    changed = 0
    con = sqlite3.connect(str(path))
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")]
        for table in tables:
            if table.startswith(("gpkg_", "rtree_", "sqlite_")):
                continue
            columns = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')
                       if "TEXT" in (r[2] or "").upper()]
            for column in columns:
                rows = con.execute(f'SELECT rowid, "{column}" FROM "{table}" '  # nosec B608
                                   f'WHERE "{column}" IS NOT NULL').fetchall()
                for rowid, text in rows:
                    if not isinstance(text, str) or not text:
                        continue
                    new = None
                    if text[0] in "{[":
                        try:
                            hit, value = _scrubbed(json.loads(text), mapped)
                        except ValueError:
                            hit = False
                        if hit:
                            new = json.dumps(value)
                    elif ABSOLUTE.match(text):
                        new = _scrubbed(text, mapped)[1]
                    if new is not None:
                        con.execute(f'UPDATE "{table}" SET "{column}" = ? WHERE rowid = ?',  # nosec B608
                                    (new, rowid))
                        changed += 1
        con.commit()
        con.execute("VACUUM")                   # what was replaced leaves the file
    finally:
        con.close()
        from ..store.gpkg_store import note_written
        note_written(path)                      # a copy; were it ever opened, read afresh
    return changed


def _element(parent, *names):
    for name in names:
        parent = parent.firstChildElement(name)
        if parent.isNull():
            return None
    return parent


def _set_text(doc, element, text: str) -> None:
    while not element.firstChild().isNull():
        element.removeChild(element.firstChild())
    element.appendChild(doc.createTextNode(text))


#: a path of some computer in the project file's text: absolute (a drive, a network share,
#: a home folder; also as a file URL) or relative and leaving the project's folder; it ends
#: where a layer source's options or the XML's quoting begin
PATH_IN_TEXT = re.compile(r"(?<![\w.:/\\])(?:file:///)?(?:[A-Za-z]:[\\/]|\\\\(?=\w)|\.\./|\.\.\\"
                          r"|/(?:home|Users|mnt|media|tmp|var|opt|srv|Volumes)/)"
                          r"(?:(?!&quot;|&apos;|&lt;|&gt;)[^|?\"'<>*\r\n])*")


def _paths_in_text(text: str, home: Path | None, packed: dict, cut: set) -> str:
    """``text`` (the project file's XML) with every path of this computer in it
    (``PATH_IN_TEXT``) replaced: by its place in the package when ``packed`` (key ->
    target) holds it, else by its file name alone (beside the project file), which is
    added to ``cut``. A relative path is read against ``home``, the project's folder."""
    import html

    def one(match) -> str:
        found = match.group(0)
        raw = html.unescape(found[len("file:///"):] if found.startswith("file:///") else found)
        if raw.startswith(".."):
            if home is None:
                return found
            raw = str(home / raw)
        target = packed.get(_key(raw))
        if target is None:
            target = re.split(r"[\\/]", raw.rstrip("\\/ "))[-1]
            if not target:
                return found
            cut.add(target)
        return html.escape("./" + target, quote=True)
    return PATH_IN_TEXT.sub(one, text)


def rewrite_project_xml(xml: bytes, sources: dict, store_target: str,
                        logo: tuple | None = None, home: Path | None = None,
                        packed: dict | None = None) -> tuple[bytes, list]:
    """The project file's XML for the package: the layers' sources as ``sources`` gives
    them, paths saved relative, the Groundwork file's entry, the plates' logo, and without
    the name of who saved it. Any other path of this computer in it (the GPS tools' layer,
    a picture in a layout, …) points to its file's place in the package (``packed``: key ->
    target) or, when that file is not packed, names it without its folder. Returns it with
    the names of those files that are not packed. ``home``: the project's folder, against
    which a relative path is read."""
    from qgis.PyQt.QtXml import QDomDocument

    from .project_actions import SCOPE, STORE_KEY
    doc = QDomDocument()
    if not doc.setContent(xml):
        raise ValueError("The project file could not be read.")
    root = doc.documentElement()
    for attribute in ("saveUser", "saveUserFull"):
        root.removeAttribute(attribute)
    home_path = root.firstChildElement("homePath")
    if not home_path.isNull():
        home_path.setAttribute("path", "")        # the package's folder is its home
    nodes = root.elementsByTagName("maplayer")
    for i in range(nodes.count()):
        layer = nodes.at(i).toElement()
        ident = layer.firstChildElement("id").text()
        if ident in sources:
            _set_text(doc, layer.firstChildElement("datasource"), sources[ident])
    nodes = root.elementsByTagName("layer-tree-layer")
    for i in range(nodes.count()):
        node = nodes.at(i).toElement()
        if node.attribute("id") in sources:
            node.setAttribute("source", sources[node.attribute("id")])
    properties = root.firstChildElement("properties")
    if properties.isNull():
        properties = root.appendChild(doc.createElement("properties")).toElement()
    paths = properties.firstChildElement("Paths")
    if paths.isNull():
        paths = properties.appendChild(doc.createElement("Paths")).toElement()
    absolute = paths.firstChildElement("Absolute")
    if absolute.isNull():
        absolute = paths.appendChild(doc.createElement("Absolute")).toElement()
        absolute.setAttribute("type", "bool")
    _set_text(doc, absolute, "false")
    entry = _element(properties, SCOPE, STORE_KEY)
    if entry is not None:
        _set_text(doc, entry, store_target)
    if logo is not None:
        values = _element(properties, "Variables", "variableValues")
        node = values.firstChildElement("value") if values is not None else None
        while node is not None and not node.isNull():
            if node.text() == logo[0]:
                _set_text(doc, node, logo[1])
            node = node.nextSiblingElement("value")
    cut: set = set()
    text = _paths_in_text(bytes(doc.toByteArray(2)).decode("utf-8"), home, packed or {}, cut)
    return text.encode("utf-8"), sorted(cut, key=str.lower)


def _write_project(plan: Plan, folder: Path, sources: dict) -> list:
    """Write the package's project file; the names of the files it names that are not
    packed (``rewrite_project_xml``)."""
    source = plan.project_file
    target = folder / source.name
    store_target = next(i.target for i in plan.items if i.kind == "store")
    logo = None if plan.logo is None else (plan.logo[0], plan.logo[1].target)
    packed = {}                                 # also a file left out: it keeps its place
    for item in plan.items:
        packed[item.key] = item.target
        packed.update((_key(p), t) for p, t in item.parts)
    args = (sources, store_target, logo, source.parent, packed)
    if source.suffix.lower() != ".qgz":
        xml, left = rewrite_project_xml(source.read_bytes(), *args)
        target.write_bytes(xml)
        return left
    left = []
    with zipfile.ZipFile(source) as zin, \
            zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename.lower().endswith(".qgs"):
                data, left = rewrite_project_xml(data, *args)
            zout.writestr(info, data)
    return left


def _not_packed_note(names: list) -> str:
    """"2 files the project file names are not in the package: a.png, b.svg. …"."""
    shown = ", ".join(names[:NAMED_FILES]) + (f" and {len(names) - NAMED_FILES} more"
                                              if len(names) > NAMED_FILES else "")
    if len(names) == 1:
        return (f"1 file the project file names is not in the package: {shown}. It is named "
                "without its folder now: put it beside the project file to use it.")
    return (f"{len(names)} files the project file names are not in the package: {shown}. "
            "They are named without their folder now: put them beside the project file to "
            "use them.")


def write_package(plan: Plan, folder: Path, sources: dict, left_out=frozenset(),
                  as_zip: bool = False, progress=None, cancelled=None) -> Result:
    """Write the package into ``folder`` (new or empty). ``sources``: ``layer_sources`` for
    this folder; ``left_out``: the keys of optional items the user unticked. ``progress``
    is called with 0..100, ``cancelled()`` is asked between files (then what was written is
    removed again and ``Cancelled`` is raised)."""
    from ..store.gpkg_store import ProjectStore
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"The folder is not empty: {folder}")
    made = not folder.exists()
    folder.mkdir(parents=True, exist_ok=True)
    chosen = [i for i in plan.items if i.key not in left_out]
    total = max(1, sum(i.size for i in chosen))
    done = files = 0
    try:
        for item in chosen:
            if cancelled is not None and cancelled():
                raise Cancelled()
            if item.kind != "project":
                _copy(item.source, folder / item.target)
                for part, target in item.parts:
                    _copy(part, folder / target)
                for part, target in [(item.source, item.target), *item.parts]:
                    if item.links and target.lower().endswith(".vrt"):
                        _rewrite_vrt(part, folder / target, folder, item.links)
                files += 1 + len(item.parts)
            done += item.size
            if progress is not None:
                progress(min(95.0, 95.0 * done / total))
        copy = folder / next(i.target for i in plan.items if i.kind == "store")
        packed = ProjectStore.open(copy)
        for profile in packed.profiles():
            for d in packed.datasets(profile.id):
                if d.id in plan.datasets:
                    source_path, options = plan.datasets[d.id]
                    packed.save_dataset(replace(d, source_path=source_path,
                                                reader_options=options))
        mapped = {i.key: i.target for i in chosen}
        scrub_store(copy, mapped)
        left = _write_project(plan, folder, sources)
        files += 1
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        if not made:
            folder.mkdir(exist_ok=True)         # it was the user's (empty) folder
        raise
    result = Result(folder, files, sum(_size(p) for p in folder.rglob("*") if p.is_file()))
    for item in plan.items:
        if item.key in left_out:
            result.notes.append(f"{item.label}: {LEFT_OUT} (put its file at {item.target})")
    result.notes += [f"{label}: {reason}" for label, reason in skipped_lines(plan)]
    if left:
        result.notes.append(_not_packed_note(left))
    if as_zip:
        result.zip_path = Path(shutil.make_archive(str(folder), "zip", root_dir=folder.parent,
                                                   base_dir=folder.name))
    if progress is not None:
        progress(100.0)
    return result
