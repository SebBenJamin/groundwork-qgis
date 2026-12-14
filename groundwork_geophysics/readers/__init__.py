"""Model readers: registry and auto-detection (no QGIS/Qt)."""
from __future__ import annotations

from pathlib import Path

from .base import Reader, ReaderResult

_REGISTRY: dict[str, Reader] = {}
#: the reader for a file no fixed format fits: a text table read with assigned columns
FALLBACK = "text_columns"


def register(reader: Reader) -> None:
    """Register a reader. Registration order is the detection priority (most specific first)."""
    _REGISTRY[reader.name] = reader


def get(name: str) -> Reader:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ValueError(f"Unknown reader {name!r}; available: {', '.join(_REGISTRY)}") from None


def names() -> list[str]:
    return list(_REGISTRY)


def detect(path) -> list[str]:
    """Names of all readers whose sniff accepts the file, most specific first."""
    path = Path(path)
    out = []
    for name, reader in _REGISTRY.items():
        try:
            if reader.sniff(path):
                out.append(name)
        except Exception:                      # sniff must not break detection  # nosec B112
            continue
    return out


def read(path, reader: str | None = None, **options) -> ReaderResult:
    path = Path(path)
    if reader is None:
        found = detect(path)
        if not found:
            raise ValueError(f"{path.name}: could not recognise the file format "
                             f"(readers: {', '.join(_REGISTRY)})")
        reader = found[0]
    return get(reader).read(path, **options)


def default_name(path, reader: str | None = None) -> str:
    """The name a dataset read from ``path`` (by ``reader``, else the detected one) gets
    unless the user types one: ``Reader.default_name``; the file's stem when the format is
    not known or the file cannot be read."""
    path = Path(path)
    try:
        if reader is None:
            found = detect(path)
            reader = found[0] if found else None
        return get(reader).default_name(path) if reader else path.stem
    except Exception:                          # a name must never fail: the read says why
        return path.stem


def companions(path, reader: str | None = None, options: dict | None = None) -> list[Path]:
    """The files beside ``path`` that ``reader`` (else the detected one) reads with it by a
    rule of its own (``Reader.companions``); [] when no reader is known for it."""
    path = Path(path)
    try:
        if not reader:
            found = detect(path)
            reader = found[0] if found else None
        return list(get(reader).companions(path, dict(options or {}))) if reader else []
    except Exception:                          # noqa: BLE001 - an unknown reader reads nothing
        return []


def _register_builtins() -> None:
    from .bert_data import BertDataReader
    from .gssi_dzt import GssiDztReader
    from .gssi_nx import GssiNxReader
    from .ids_dt import IdsDtReader
    from .impulseradar import ImpulseRadarReader
    from .pulseekko import PulseEkkoReader
    from .r2_err import R2ErrReader
    from .r2_res import R2ResReader
    from .refrapy_xzv import RefrapyXzvReader
    from .res2dinv_inv import Res2dinvInvReader
    from .segy import SegyReader
    from .segy_radar import SegyRadarReader
    from .text_columns import TextColumnsReader
    from .vtk_legacy import VtkLegacyReader
    from .zond_z2d import ZondZ2dModelReader, ZondZ2dReader
    from .zondres import ZondResReader
    # most specific first: a SEG-Y file that says it holds radar before any other SEG-Y file
    for cls in (SegyRadarReader, SegyReader, GssiDztReader, GssiNxReader, PulseEkkoReader, ImpulseRadarReader,
                IdsDtReader, RefrapyXzvReader, Res2dinvInvReader, ZondZ2dReader,
                ZondZ2dModelReader, BertDataReader, R2ErrReader, R2ResReader, VtkLegacyReader,
                ZondResReader):
        register(cls())
    register(TextColumnsReader())          # never detected; chosen by the user, so last


_register_builtins()
