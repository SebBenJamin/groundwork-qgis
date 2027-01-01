"""A model file's read result kept as an npz file, so the next read of an unchanged file
takes a fraction of a second. The cache is never needed: a file that cannot be read back is
ignored, one that cannot be written is skipped. Results with readings (pseudosections,
misfit files) are not kept: they are small, and more than arrays. Trace sections (seismic
pictures) are kept with their amplitudes in the file's own number type."""
from __future__ import annotations

import json
import os
import threading
import zipfile
from pathlib import Path

import numpy as np

#: the format of a remembered read; it is part of every read's key (``section.data``), so a
#: read made under another number is never used. It MUST be raised whenever what a read file
#: holds changes (the arrays and meta written here) or whenever a reader fills a result
#: differently (a reader fix that changes values, positions, provenance or the trace
#: section): the cache is not tied to the plugin's version, so nothing else makes an update
#: read the files again. ``tests/core/test_read_cache_format.py`` pins the stored layout of
#: this number
READ_FORMAT = 5


def _temporary(path: Path) -> Path:
    """A temporary name beside ``path`` that no other writer (thread, process) uses."""
    return path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.part")


def cacheable(result) -> bool:
    """Trace sections are always kept; cell models only without readings."""
    if getattr(result, "traces", None) is not None:
        return True
    return result.mesh.readings is None


def _trace_arrays(result) -> dict:
    """The arrays of a trace-section result: amplitudes in their own type, positions, trace
    numbers, and the rest in ``meta``."""
    t = result.traces
    meta = {"kind": "traces", "first": t.first, "step": t.step, "domain": t.domain,
            "quantity": t.quantity, "unit": t.unit, "z_kind": result.z_kind,
            "provenance": result.provenance}
    arrays = {"amplitudes": t.amplitudes, "x": t.x, "meta": np.array(json.dumps(meta, default=str))}
    if t.numbers is not None:
        arrays["numbers"] = t.numbers
    if result.positions is not None:
        arrays["positions"] = result.positions
    return arrays


def _mesh_arrays(result) -> dict:
    mesh = result.mesh
    meta = {"quantity": mesh.quantity, "unit": mesh.unit, "coverage_cut": mesh.coverage_cut,
            "z_kind": result.z_kind, "provenance": result.provenance}
    arrays = {"vertices": mesh.vertices, "cells": mesh.cells, "values": mesh.values,
              "meta": np.array(json.dumps(meta, default=str))}
    if mesh.coverage is not None:
        arrays["coverage"] = np.asarray(mesh.coverage, dtype=float)
    return arrays


def save_result(path: Path, result) -> bool:
    """Write ``result`` to ``path`` (whole or not at all); False when not cacheable or not
    written."""
    if not cacheable(result):
        return False
    arrays = _trace_arrays(result) if result.traces is not None else _mesh_arrays(result)
    path = Path(path)
    tmp = _temporary(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "wb") as f:
            np.savez(f, **arrays)
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def load_result(path: Path):
    """The ``ReaderResult`` kept at ``path``, or None (missing or unreadable)."""
    from ..readers.base import ReaderResult
    from .section_mesh import SectionMesh
    from .trace_section import TraceSection
    try:
        with np.load(path, allow_pickle=False) as data:
            meta = json.loads(str(data["meta"]))
            provenance = dict(meta.get("provenance") or {})
            if meta.get("kind") == "traces":
                numbers = data["numbers"] if "numbers" in data.files else None
                traces = TraceSection(data["amplitudes"], data["x"], meta["first"], meta["step"],
                                      meta["domain"], numbers=numbers, quantity=meta["quantity"],
                                      unit=meta["unit"])
                positions = data["positions"] if "positions" in data.files else None
                return ReaderResult(None, meta["z_kind"], provenance, traces=traces,
                                    positions=positions)
            coverage = data["coverage"] if "coverage" in data.files else None
            mesh = SectionMesh(data["vertices"], data["cells"], data["values"],
                               meta["quantity"], meta["unit"], coverage=coverage,
                               coverage_cut=meta.get("coverage_cut"))
            return ReaderResult(mesh, meta["z_kind"], provenance)
    except (OSError, ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile):
        return None


def load_positions(path: Path) -> np.ndarray | None:
    """The trace positions kept with the remembered read at ``path``
    (``ReaderResult.positions``) without its samples; None when there is no such read or it
    keeps none."""
    try:
        with np.load(path, allow_pickle=False) as data:
            return data["positions"] if "positions" in data.files else None
    except (OSError, ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile):
        return None
