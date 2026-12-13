"""Tolerant text tables: any columns, text columns kept, unusable rows counted (no QGIS/Qt).

Unlike ``textcols`` (strictly numeric), a table here keeps every cell as text and pads short
rows with empty cells; numbers are read per column on demand. Lines starting with ``#`` or
``//`` and blank lines are dropped.

With ``delimiter="detect"`` the delimiter is the one ``textcols._delimiter`` picks for most
lines, and decimal commas follow the ``textcols`` rule (read as a point unless the delimiter
is a comma). With an explicit delimiter a comma is a decimal point only when
``decimal_comma`` is set.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .textcols import _delimiter, _split, decode_bytes

DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t", "space": " "}
_VOTE_LINES = 200


@dataclass(frozen=True)
class TableOptions:
    delimiter: str = "detect"           # "detect" or a key of DELIMITERS
    skip: int = 0                       # file lines dropped before anything else
    header: bool = True                 # the first remaining line holds the column names
    decimal_comma: bool = False

    def __post_init__(self):
        if self.delimiter != "detect" and self.delimiter not in DELIMITERS:
            raise ValueError(f"unknown delimiter {self.delimiter!r}")
        if self.skip < 0:
            raise ValueError("skip must not be negative")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "TableOptions":
        return cls(delimiter=str(d.get("delimiter", "detect")), skip=int(d.get("skip", 0)),
                   header=bool(d.get("header", True)),
                   decimal_comma=bool(d.get("decimal_comma", False)))


def _number(cell: str, decimal_comma: bool) -> float:
    """The cell as a finite float, NaN when it is empty or not a number."""
    if decimal_comma:
        cell = cell.replace(",", ".")
    try:
        v = float(cell)
    except ValueError:
        return float("nan")
    return v if np.isfinite(v) else float("nan")


@dataclass
class TextTable:
    names: list[str]
    cells: list[list[str]]              # one list per row, every row n_columns long
    line_numbers: list[int]             # file line number (1-based) of each row
    decimal_comma: bool = False

    @property
    def n_columns(self) -> int:
        return len(self.names)

    @property
    def n_rows(self) -> int:
        return len(self.cells)

    def numeric(self, col: int) -> np.ndarray:
        """Column ``col`` as floats, NaN where the cell is not a number or missing."""
        return np.array([_number(row[col], self.decimal_comma) for row in self.cells],
                        dtype=float)

    def is_numeric(self, col: int) -> bool:
        """More than half of the rows hold a number in ``col``."""
        return bool(self.n_rows) and int(np.isfinite(self.numeric(col)).sum()) * 2 > self.n_rows

    def has_text(self, col: int) -> bool:
        """Some filled cell of ``col`` is not a number (``Base`` among point numbers)."""
        values = self.numeric(col)
        return any(row[col].strip() and not np.isfinite(v) for row, v in zip(self.cells, values))


    def raw(self, col: int) -> np.ndarray:
        """Column ``col`` as floats with -inf and inf kept (coverage: no ray), NaN where the
        cell is not a number."""
        return np.array([_raw_number(row[col], self.decimal_comma) for row in self.cells],
                        dtype=float)


def _raw_number(cell: str, decimal_comma: bool) -> float:
    """A cell as a float, -inf kept (coverage: no ray); NaN when empty or not a number."""
    try:
        return float(cell.replace(",", ".") if decimal_comma else cell)
    except ValueError:
        return float("nan")


@dataclass
class NumericTable:
    """A table of numbers alone (``read_numbers``): what the column checks and the model
    readers ask of a ``TextTable``, without a text cell per value."""
    names: list[str]
    values: np.ndarray                  # (rows, columns), -inf/inf as in the file
    decimal_comma: bool = False

    @property
    def n_columns(self) -> int:
        return len(self.names)

    @property
    def n_rows(self) -> int:
        return len(self.values)

    def numeric(self, col: int) -> np.ndarray:
        v = self.values[:, col]
        return np.where(np.isfinite(v), v, np.nan)

    def raw(self, col: int) -> np.ndarray:
        return self.values[:, col].copy()

    def is_numeric(self, col: int) -> bool:
        return bool(self.n_rows) and int(np.isfinite(self.numeric(col)).sum()) * 2 > self.n_rows

    def has_text(self, col: int) -> bool:
        return False


def _first_lines(text: str, n: int) -> str:
    """The first ``n`` lines of ``text`` (split at \\n), without splitting the rest."""
    pos = -1
    for _ in range(n):
        pos = text.find("\n", pos + 1)
        if pos < 0:
            return text
    return text[:pos]


def _line_start(text: str, line_no: int) -> int:
    """Index in ``text`` where file line ``line_no`` (1-based, split at \\n) begins."""
    pos = -1
    for _ in range(line_no - 1):
        pos = text.find("\n", pos + 1)
        if pos < 0:
            return len(text)
    return pos + 1


def _lines_from(text: str, start: int, decimal_comma: bool):
    """The lines of ``text`` from index ``start`` on, one at a time (commas as points when
    ``decimal_comma``)."""
    pos, end = start, len(text)
    while pos < end:
        nl = text.find("\n", pos)
        line = text[pos:] if nl < 0 else text[pos:nl]
        yield line.replace(",", ".") if decimal_comma else line
        if nl < 0:
            return
        pos = nl + 1


def read_numbers(path, options: TableOptions = TableOptions()) -> NumericTable | None:
    """The whole table as numbers alone, with numpy's own parser: fast and lean for a big
    model export. None when the table holds anything else (a text cell, a short row, a
    decimal comma, a comment inside a row): ``read_table`` reads those."""
    import warnings
    import re
    text = decode_bytes(Path(path).read_bytes())
    if re.search("[\x0b\x0c\x1c-\x1e\x85  ]|\r(?!\n)", text):
        return None             # line breaks other than \n: the line numbers below could slip
    # only the first lines are split (splitting a 2-million-line file ran out of memory)
    head = _content_lines(_first_lines(text, options.skip + _VOTE_LINES), options.skip)
    if not head:
        return None
    delim, decimal = _resolve(options, head)
    names: list[str] = []
    first = head[0][0]                                  # file line of the first table line
    if options.header:
        names = _split(head[0][1], delim)
        if len(head) < 2:
            return None
        first = head[1][0]
    start = _line_start(text, first)
    if text.find("#", start) >= 0 or text.find("//", start) >= 0:
        return None
    # the parser takes the table's lines one by one from the text read: no copy of a big
    # file is made (decimal commas, which are never the delimiter here, become points per line)
    lines = _lines_from(text, start, decimal)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")              # an empty table: not for us
            values = np.loadtxt(lines, delimiter=None if delim == " " else delim,
                                dtype=float, ndmin=2, comments=None)
    except (ValueError, UserWarning):
        return None
    if not len(values):
        return None
    width = max(len(names), values.shape[1])
    if len(names) > values.shape[1]:
        return None                                     # named columns with no cells
    names = [n or f"column {i}" for i, n in enumerate(names + [""] * (width - len(names)), 1)]
    return NumericTable(names, values, decimal)


#: what ``is_text_table`` looks at: the start of the file
_SNIFF_BYTES = 256 * 1024
_NUMBER_SEPARATORS = re.compile(r"[\s,;]+")


def is_text_table(path) -> bool:
    """Whether ``path`` can be a text table of numbers, by its content (never its name): text
    (no NUL byte, hardly any control characters) with at least two lines that hold two or
    more numbers each, however they are separated (blanks, tabs, commas, semicolons; a
    decimal comma splits a number in two, which still counts). A picture, a binary file or
    prose is not; every table a section can be read from is (its rows hold a distance, a
    height and a value)."""
    try:
        with open(path, "rb") as f:
            raw = f.read(_SNIFF_BYTES)
    except OSError:
        return False
    if not raw or b"\x00" in raw:
        return False
    text = decode_bytes(raw)
    control = sum(1 for c in text if (ord(c) < 32 and c not in "\t\n\r\f\v\x1a")
                  or 127 <= ord(c) < 160)
    if control * 100 > len(text):              # binary bytes read as Latin-1
        return False
    rows = 0
    for line in text.splitlines():
        numbers = 0
        for token in _NUMBER_SEPARATORS.split(line.strip()):
            if token and np.isfinite(_number(token, False)):
                numbers += 1
                if numbers >= 2:
                    rows += 1
                    break
        if rows >= 2:
            return True
    return False


def _content_lines(text: str, skip: int) -> list[tuple[int, str]]:
    out = []
    for no, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if no > skip and s and not s.startswith(("#", "//")):
            out.append((no, s))
    return out


def _detect(lines: list[tuple[int, str]]) -> str:
    votes = Counter(_delimiter(s) for _, s in lines[:_VOTE_LINES])
    return votes.most_common(1)[0][0] if votes else " "


def _resolve(options: TableOptions, lines) -> tuple[str, bool]:
    """(delimiter character, whether commas inside cells are decimal points)."""
    if options.delimiter == "detect":
        delim = _detect(lines)
        return delim, delim != ","
    delim = DELIMITERS[options.delimiter]
    return delim, options.decimal_comma and delim != ","


def guess_options(path) -> TableOptions:
    """Skip the leading lines before the first line with the most common column count; that
    line is a header when most of its cells are not numbers. The delimiter stays "detect"."""
    lines = _content_lines(decode_bytes(Path(path).read_bytes()), 0)
    if not lines:
        return TableOptions()
    delimiter = "detect"
    delim, decimal = _resolve(TableOptions(), lines)
    if delim == " " and _comma_and_blank(lines):
        delimiter, delim, decimal = "comma", ",", False   # "1.5, 2.5, 3,0": a list with commas
    # raw field counts: a trailing delimiter (``1;2;3;`` with an empty comment) still counts
    counts = [len(s.split()) if delim == " " else len(s.split(delim)) for _, s in lines]
    tally = Counter(counts)
    common = max(tally, key=lambda n: (tally[n], n))
    no, first = lines[counts.index(common)]
    cells = [c for c in _split(first, delim) if c]
    numbers = sum(np.isfinite(_number(c, decimal)) for c in cells)
    # a first line that is all numbers is data, not column names
    return TableOptions(delimiter=delimiter, skip=no - 1, header=bool(numbers * 2 <= len(cells)))


def _comma_and_blank(lines: list[tuple[int, str]]) -> bool:
    """Whether most lines separate their cells with a comma followed by a blank (a decimal
    comma is never followed by one): such a line is a comma list, whatever else it holds."""
    sample = lines[:_VOTE_LINES]
    return sum(", " in s for _, s in sample) * 2 > len(sample)


def read_table(path, options: TableOptions = TableOptions(),
               max_rows: int | None = None) -> TextTable:
    """Read ``path`` as text cells (see module docstring); ``max_rows`` limits the data rows
    read, for a preview. ValueError when nothing is left after the skipped lines."""
    path = Path(path)
    lines = _content_lines(decode_bytes(path.read_bytes()), options.skip)
    if not lines:
        raise ValueError(f"{path.name}: no table rows found")
    delim, decimal = _resolve(options, lines)
    names: list[str] = []
    if options.header:
        names, lines = _split(lines[0][1], delim), lines[1:]
    if max_rows is not None:
        lines = lines[:max_rows]
    rows = [_split(s, delim) for _, s in lines]
    width = max([len(names)] + [len(r) for r in rows])
    names = [n or f"column {i}" for i, n in enumerate(names + [""] * (width - len(names)), 1)]
    cells = [r + [""] * (width - len(r)) for r in rows]
    return TextTable(names, cells, [no for no, _ in lines], decimal)


def select_rows(table: TextTable, cols: list[int]) -> tuple[np.ndarray, int, int | None]:
    """The rows with a number in every column of ``cols`` as a float array (rows, len(cols)),
    the count of rows skipped, and the file line number of the first skipped row (or None).
    ValueError when no row is usable."""
    arr = np.column_stack([table.numeric(c) for c in cols])
    ok = np.isfinite(arr).all(axis=1)
    if not ok.any():
        chosen = ", ".join(table.names[c] for c in cols)
        raise ValueError(f"no usable rows: no row has a number in every chosen column ({chosen})")
    bad = np.flatnonzero(~ok)
    first = table.line_numbers[int(bad[0])] if bad.size else None
    return arr[ok], int(bad.size), first
