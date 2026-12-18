"""Sounding readers: the result type, the reader interface and their own registry (no
QGIS/Qt). Separate from the model readers in ``readers/__init__.py``. The types live in
``sounding_types`` and are exported from here."""
from __future__ import annotations

from pathlib import Path

from .sounding_types import SoundingFile, SoundingReader, checked

__all__ = ["SoundingFile", "SoundingReader", "checked", "register_sounding_reader",
           "sounding_reader", "detect_soundings", "read_soundings"]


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
        except Exception:                      # sniff must not break detection  # nosec B112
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
    from .sounding_ipi2win import Ipi2WinResReader
    from .sounding_ix1d import Ix1dMdlReader
    from .sounding_table import SoundingTableReader
    from .sounding_xyz import WorkbenchXyzReader
    # most specific first; the table reader last (never detected, chosen by the user)
    for cls in (Ipi2WinResReader, Ix1dMdlReader, WorkbenchXyzReader, SoundingTableReader):
        register_sounding_reader(cls())


_register_builtins()
