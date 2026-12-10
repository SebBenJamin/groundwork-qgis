"""A coordinate file beside each of several trace files (no QGIS/Qt).

Array radars save, next to every channel file, a text table with each trace's position. The
name of that table is made from the name of the channel file by a rule: what is appended to
the file's whole name (``.gps.sav``: ``LA040034.dt`` has ``LA040034.dt.gps.sav``), or, written
with ``{stem}``, what replaces its suffix (``{stem}.csv``: ``LA040034.csv``). ``{name}`` is the
whole name. A coordinate file is found by its name in any case, as Windows would."""
from __future__ import annotations

from pathlib import Path

from .texttable import guess_options, read_table

#: bytes: a file larger than this is not looked at as a table of coordinates
_MAX_TABLE_BYTES = 50_000_000


def file_name(rule: str, path) -> str:
    """The name of the coordinate file the rule gives for the trace file ``path``; "" when
    the rule is empty or cannot be applied."""
    rule, path = str(rule or "").strip(), Path(path)
    if not rule:
        return ""
    if "{" not in rule:
        return path.name + rule
    try:
        return rule.format(name=path.name, stem=path.stem)
    except (KeyError, IndexError, ValueError):
        return ""


def find(rule: str, path) -> Path | None:
    """The coordinate file beside ``path`` that the rule names (found in any case), or None."""
    name = file_name(rule, path)
    if not name or "/" in name or "\\" in name:
        return None
    folder = Path(path).parent
    exact = folder / name
    if exact.is_file():
        return exact
    try:
        for p in folder.iterdir():
            if p.name.lower() == name.lower() and p.is_file():
                return p
    except OSError:
        return None
    return None


def _reads_as_table(path: Path, n_traces: int) -> bool:
    """Whether ``path`` is a text table with one row per trace."""
    try:
        if path.stat().st_size > _MAX_TABLE_BYTES:
            return False
        with path.open("rb") as fh:
            if b"\0" in fh.read(4096):
                return False
        return read_table(path, guess_options(path)).n_rows == n_traces
    except (OSError, ValueError):
        return False


def detect_rule(path, n_traces: int) -> str | None:
    """The rule by which the coordinate file beside ``path`` is named: the first file in the
    folder whose name starts with the trace file's name (then, with its stem) and that reads
    as a table with ``n_traces`` rows gives it. None when there is none."""
    path = Path(path)
    try:
        names = sorted((p for p in path.parent.iterdir() if p.is_file() and p != path),
                       key=lambda p: p.name.lower())
    except OSError:
        return None
    name, stem = path.name.lower(), path.stem.lower()
    for prefix, make in ((name, lambda rest: rest), (stem, lambda rest: "{stem}" + rest)):
        for p in names:
            lower = p.name.lower()
            if lower.startswith(prefix) and len(lower) > len(prefix) and \
                    _reads_as_table(p, n_traces):
                return make(p.name[len(prefix):])
    return None
