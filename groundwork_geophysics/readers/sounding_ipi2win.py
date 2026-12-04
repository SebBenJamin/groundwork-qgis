"""IPI2Win ``.res`` results: one VES sounding's layered model (no QGIS/Qt).

Covers the layout IPI2Win writes for one sounding and refuses the rest: a title line, the
array line, a count line (1), the point name, a line starting with the layer count n and the
fit error in %, a line of n resistivities followed by text (``0000fix   Ro``) and a line of
the n - 1 thicknesses of the closed layers followed by text (``000fix   h``). Numbers end where
the first token that is not a number starts. An empty point name gives the file's name. The
file gives no position.
"""
from __future__ import annotations

from pathlib import Path

from ..core.soundings import from_thicknesses
from .sounding_types import SoundingFile, SoundingReader
from .textcols import decode_bytes

_SNIFF_BYTES = 4096


def _leading_numbers(line: str) -> tuple[list[float], bool]:
    """The numbers a line starts with, and whether text follows them."""
    out = []
    tokens = line.split()
    for tok in tokens:
        try:
            out.append(float(tok))
        except ValueError:
            break
    return out, len(out) < len(tokens)


def _parse(text: str):
    """``(name, values, thicknesses, error)`` of a result in the layout above, else None."""
    lines = [ln.strip() for ln in text.splitlines()]    # by position: the name may be empty
    if len(lines) < 7 or lines[2].split() != ["1"]:
        return None
    head, _ = _leading_numbers(lines[4])
    if not head or not head[0].is_integer() or head[0] < 1:
        return None
    n = int(head[0])
    values, text_after_values = _leading_numbers(lines[5])
    thicknesses, text_after_thicknesses = _leading_numbers(lines[6])
    if (len(values) != n or len(thicknesses) != n - 1 or not text_after_values
            or not text_after_thicknesses):
        return None
    error = head[1] if len(head) > 1 else None
    return lines[3], values, thicknesses, error


class Ipi2WinResReader(SoundingReader):
    name = "ipi2win_res"
    label = "IPI2Win result"

    def sniff(self, path: Path) -> bool:
        try:
            with open(path, "rb") as fh:
                head = fh.read(_SNIFF_BYTES)
        except OSError:
            return False
        if not head or b"\0" in head:
            return False
        return _parse(decode_bytes(head)) is not None

    def read(self, path: Path, **options) -> SoundingFile:
        path = Path(path)
        fname = path.name
        try:
            text = decode_bytes(path.read_bytes())
        except OSError as exc:
            raise ValueError(f"{fname}: could not be opened ({exc.strerror or exc})") from None
        parsed = _parse(text)
        if parsed is None:
            raise ValueError(f"{fname}: not an IPI2Win result this reader knows")
        name, values, thicknesses, error = parsed
        s = from_thicknesses(name or path.stem, values, thicknesses, residual=error,
                             source=fname, name_in_file=name or "")
        return SoundingFile([s], method="ves")
