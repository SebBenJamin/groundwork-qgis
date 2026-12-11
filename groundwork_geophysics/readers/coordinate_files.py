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


#: folder -> (its modification time, {lower-case name: path}) of the files in it: a folder of
#: thousands of channel files is listed once, not once per file looked for
_LISTINGS: dict = {}


def listing(folder: Path) -> dict:
    """{lower-case name: path} of the files in ``folder`` (kept while it does not change)."""
    try:
        mtime = folder.stat().st_mtime
    except OSError:
        return {}
    known = _LISTINGS.get(str(folder))
    if known is None or known[0] != mtime:
        try:
            names = {}
            for p in sorted(folder.iterdir(), key=lambda q: q.name):
                names.setdefault(p.name.lower(), p)
        except OSError:
            return {}
        known = _LISTINGS[str(folder)] = (mtime, names)
    return known[1]


def find(rule: str, path) -> Path | None:
    """The coordinate file beside ``path`` that the rule names (found in any case), or None."""
    name = file_name(rule, path)
    if not name or "/" in name or "\\" in name:
        return None
    folder = Path(path).parent
    exact = folder / name
    if exact.is_file():
        return exact
    found = listing(folder).get(name.lower())
    return found if found is not None and found.is_file() else None


def holds_numbers(path, rows: int = 5) -> bool:
    """Whether ``path`` reads as a table of numbers: its first ``rows`` lines of data (a line
    of column names before them may stand) each hold at least two numbers, split by tabs,
    semicolons, commas or blanks. A log of NMEA sentences ($GPGGA,…) or a binary file is
    not such a table."""
    try:
        path = Path(path)
        if path.stat().st_size > _MAX_TABLE_BYTES:
            return False
        with path.open("rb") as fh:
            head = fh.read(8192)
    except OSError:
        return False
    if b"\0" in head:
        return False
    lines = [ln for ln in head.decode("latin-1").splitlines() if ln.strip()]
    if len(lines) > 1 and not head.endswith((b"\n", b"\r")):
        lines = lines[:-1]                          # the last line may be cut off
    good = 0
    for i, line in enumerate(lines[:rows + 1]):
        for sep in ("\t", ";", ","):
            if sep in line:
                cells = [c.strip() for c in line.split(sep)]
                break
        else:
            sep, cells = " ", line.split()
        if sep != ",":                              # a decimal comma
            cells = [c.replace(",", ".") for c in cells]
        try:
            values = [float(c) for c in cells if c]
        except ValueError:
            if i == 0:
                continue                            # a line of column names
            return False
        if len(values) < 2:
            return False
        good += 1
    return good > 0


def candidate_rules(path) -> list[str]:
    """The rules that name a file beside ``path``: for every file in its folder whose name
    starts with the trace file's whole name, what follows it (``.gps.sav``); then for those
    starting with its stem, ``{stem}`` and what follows (``{stem}.csv``). In the order the
    names sort, each rule once."""
    path = Path(path)
    folder = listing(path.parent)
    name, stem = path.name.lower(), path.stem.lower()
    out: list[str] = []
    for prefix, make in ((name, lambda rest: rest), (stem, lambda rest: "{stem}" + rest)):
        for lower, p in sorted(folder.items()):
            if lower.startswith(prefix) and len(lower) > len(prefix) and lower != name:
                rule = make(p.name[len(prefix):])
                if rule.lower() not in (r.lower() for r in out):
                    out.append(rule)
    return out


def best_rule(paths, first: int = 3) -> tuple[str | None, int]:
    """The rule that finds a table of numbers (``holds_numbers``) beside the most of
    ``paths``, and for how many: the rules are those the files beside the ``first`` paths
    suggest (``candidate_rules``). A rule that finds files which are no table of numbers
    (an NMEA log) counts only the tables. On a tie the rule found first wins. (None, 0) when
    no rule finds a table."""
    paths = [Path(p) for p in paths]
    rules: list[str] = []
    for p in paths[:first]:
        for rule in candidate_rules(p):
            if rule.lower() not in (r.lower() for r in rules):
                rules.append(rule)
    best, count = None, 0
    checked: dict = {}
    for rule in rules:
        n = 0
        for p in paths:
            table = find(rule, p)
            if table is None:
                continue
            ok = checked.get(table)
            if ok is None:
                ok = checked[table] = holds_numbers(table)
            n += ok
        if n > count:
            best, count = rule, n
    return best, count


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
