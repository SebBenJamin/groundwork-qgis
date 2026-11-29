"""Sounding readers: the result type, the reader interface and their own registry (no
QGIS/Qt). Separate from the model readers in ``readers/__init__.py``."""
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


_REGISTRY: dict[str, SoundingReader] = {}


def register_sounding_reader(reader: SoundingReader) -> None:
    """Register a reader. Registration order is the detection priority (most specific first)."""
    _REGISTRY[reader.name] = reader


def sounding_reader(name: str) -> SoundingReader:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ValueError(f"Unknown sounding reader {name!r}; available: "
                         f"{', '.join(_REGISTRY)}") from None


def detect_soundings(path) -> list[str]:
    """Names of all sounding readers whose sniff accepts the file, most specific first."""
    path = Path(path)
    out = []
    for name, reader in _REGISTRY.items():
        try:
            if reader.sniff(path):
                out.append(name)
        except Exception:                      # sniff must not break detection
            continue
    return out


def read_soundings(path, reader: str | None = None, **options) -> SoundingFile:
    """Read ``path`` with ``reader`` (else the first detected one) and leave out the
    soundings that cannot be used (``checked``)."""
    path = Path(path)
    if reader is None:
        found = detect_soundings(path)
        if not found:
            raise ValueError(f"{path.name}: could not recognise the file as sounding models")
        reader = found[0]
    return checked(sounding_reader(reader).read(path, **options), path)


def _register_builtins() -> None:
    from .sounding_xyz import WorkbenchXyzReader
    for cls in (WorkbenchXyzReader,):          # most specific first
        register_sounding_reader(cls())


_register_builtins()
