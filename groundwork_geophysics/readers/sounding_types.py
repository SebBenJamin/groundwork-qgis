"""Sounding readers' result type and interface, and ``checked`` (no QGIS/Qt). No registry
here, so a reader module can import these whichever module is imported first."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..core.soundings import Sounding, problem


@dataclass
class SoundingFile:
    """What a sounding reader gives: the soundings, the method ("tem", "ves" or "" when the
    file does not say), the file's CRS authid ("" when unknown), the soundings left out with
    their reason, and plain sentences for the import result."""
    soundings: list[Sounding]
    method: str = ""
    crs: str = ""
    skipped: list[tuple[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class SoundingReader:
    """Turns a sounding program's model file into ``Sounding`` records."""

    name: str = ""
    label: str = ""

    def sniff(self, path: Path) -> bool:
        """Cheap check (reads at most a few KB) whether this reader likely handles the file.
        Must never raise."""
        raise NotImplementedError

    def read(self, path: Path, **options) -> SoundingFile:
        """Read the file. Raises ValueError with a plain message starting with the file's
        name for content it does not cover."""
        raise NotImplementedError


def checked(file: SoundingFile, path) -> SoundingFile:
    """``file`` with every sounding that has a ``problem`` moved to ``skipped``. Raises
    ValueError naming the file when no sounding is left."""
    keep = []
    for s in file.soundings:
        reason = problem(s)
        if reason is None:
            keep.append(s)
        else:
            file.skipped.append((s.name, reason))
    file.soundings = keep
    if not keep:
        first = file.skipped[0][1] if file.skipped else "the file has no rows of data"
        raise ValueError(f"{Path(path).name}: no usable sounding ({first})")
    return file
