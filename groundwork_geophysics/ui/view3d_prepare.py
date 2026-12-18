"""The 3D view's slow part, computed in a QGIS task: the point clouds, contour lines and
section pictures of the chosen models that have no file yet, and the cells of the models
shown as cells that are not built yet (handed to the fill: ``keep_results``). ``pending_3d`` lists them on
the main thread (with plain copies of what they need), ``run_job3d`` computes one anywhere;
filling the 3D layers afterwards (``view3d_layers.sync``) only picks up the files."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from qgis.core import QgsTask

from . import view3d_layers as v3

TASK_TITLE = "Preparing 3D"
#: the memory one cell of "Models in 3D" takes inside QGIS: its feature, geometry and
#: attributes in the memory layer, about 2.8 KB as measured on QGIS 4.2. It is QGIS's own
#: cost per feature, not a property of a survey
CELL_BYTES = 2800
#: ask before building cells that would take more than this share of the memory free now:
#: QGIS itself, the 3D view's scene and other programs need the rest, and free memory
#: shrinks while the cells are made
ASK_SHARE = 0.5
#: ... and never for less than this (about 180,000 cells): a small project is never asked
ASK_FLOOR = 512 * 1024 ** 2


def cells_in(jobs) -> int:
    """How many cells the "cells" jobs make (each model's cells; those the section leaves
    out are counted too: an upper bound, at no cost)."""
    count = 0
    for job in jobs:
        if job.kind == "cells":
            mesh = getattr(job.section_layer, "mesh", None)
            count += 0 if mesh is None else len(mesh.cells)
    return count


def cells_too_big(jobs, free: int | None) -> tuple[int, int] | None:
    """(cells, bytes they need) when building the cells of ``jobs`` would take more than
    ``ASK_SHARE`` of ``free`` bytes (and more than ``ASK_FLOOR``); None otherwise, and when
    the free memory is not known (``free`` None)."""
    if free is None:
        return None
    count = cells_in(jobs)
    need = count * CELL_BYTES
    if need <= ASK_FLOOR or need <= ASK_SHARE * free:
        return None
    return count, need


@dataclass
class Job3D:
    kind: str                       # "cloud", "contours", "picture" or "cells"
    path: Path
    name: str
    crs_authid: str
    profile: object                 # a copy of the Profile
    dataset: object
    section_layer: object           # its mesh (never changed in place) and a copy of its style
    topo: object
    #: a picture's: its layers (copies, in the section's order), interpretation (symbols
    #: cloned), gap, the panel's colour, a copy of the project's transform context and the
    #: transform to the tiles' CRS (made on the main thread, see ``ecef_transform``)
    layers: list = None
    interpretation: object = None
    gap: float = 0.0
    base: object = None
    transform_context: object = None
    to_ecef: object = None
    #: where the picture hangs when not on the profile's line (``view3d_layers.PlaceLine``)
    place: object = None
    #: how coarse the picture is drawn (``view3d_layers.picture_level`` of all shown)
    level: int = 0
    #: cells: the fields of "Models in 3D", what they are made of (``_sync_models``' signature)
    #: and, once made, the features
    fields: object = None
    signature: object = None
    result: object = None


def pending_3d(store, provider, project) -> list[Job3D]:
    """The clouds, contour lines and section pictures the current 3D choice needs and that
    have no file yet (main thread; the chosen models must have been read)."""
    with v3.one_refill(), store.reading():      # one open store, one gather
        return _pending(store, provider, project)


def _pending(store, provider, project) -> list[Job3D]:
    choice = v3.read_choice(project)
    jobs, topos = [], {}
    gathered = v3._gather(store, provider, choice)
    plans = v3.cells_pending(project, provider, gathered, choice)
    fields = v3.model_fields() if plans else None
    for profile, d, la, gap, signature in plans:
        # no file: the path only names the job (the plugin asks for one that failed once)
        path = v3.cloud_folder(store) / f"cells-{d.id}-{v3.short_hash(signature)}"
        mine = replace(profile, xy=profile.xy.copy(), metadata=dict(profile.metadata))
        jobs.append(Job3D("cells", path, d.name or d.id, store.crs_authid, mine, d,
                          replace(la, style=replace(la.style)), None, gap=gap,
                          fields=fields, signature=signature))
    for profile, d, la in gathered:
        if not v3._shown(la):
            continue
        if profile.id not in topos:
            topos[profile.id] = v3._surface_line(provider, profile.id)
        topo = topos[profile.id]
        look = choice.look_for(d)
        copy = replace(la, style=replace(la.style))     # every field, the style a copy
        mine = replace(profile, xy=profile.xy.copy(), metadata=dict(profile.metadata))
        if look == "cloud" or (look == "section" and la.style.mode in v3._SMOOTH):
            path = v3.cloud_path(store, d.id, profile, la, topo)
            if not path.exists():
                jobs.append(Job3D("cloud", path, d.name or d.id, store.crs_authid, mine, d,
                                  copy, topo))
        if look != "picture" and la.style.mode in v3._LINES:
            path = v3.contours_path(store, d.id, v3.contour_signature(profile, d, la, topo))
            if not path.exists():
                jobs.append(Job3D("contours", path, d.name or d.id, store.crs_authid, mine, d,
                                  copy, topo))
    jobs += _pending_pictures(store, provider, project, choice, topos)
    return jobs


def _pending_pictures(store, provider, project, choice, topos: dict) -> list[Job3D]:
    """The section pictures the choice needs that have no file yet, with copies of all
    they paint (the interpretation's symbols cloned: a symbol renders in one thread)."""
    from ..section.picture import panel_colour
    jobs = []
    context = project.transformContext()
    to_ecef = v3.ecef_transform(store.crs_authid, context)
    gathered = v3._gather(store, provider, choice)
    by_profile = v3.pictured_by_profile(provider, gathered, choice)
    level = v3.picture_level(len(by_profile))   # as the fill counts them: the same files
    for pid, (profile, layers, gap) in by_profile.items():
        if pid not in topos:
            topos[pid] = v3._surface_line(provider, pid)
        topo = topos[pid]
        layers, interp, gap, path, place = v3.picture_plan(
            store, provider, profile, layers, topo, choice.interpretation, gap, level)
        if path.exists() and path.with_suffix(".glb").exists():
            continue
        if interp is not None:
            pieces, features, symbols = interp[:3]
            symbols = {k: ((v[0].clone(), v[1]) if isinstance(v, tuple) else v.clone())
                       for k, v in symbols.items()}
            interp = (list(pieces), dict(features), symbols, *interp[3:])
        copies = [replace(la, style=replace(la.style)) for la in layers]
        mine = replace(profile, xy=profile.xy.copy(), metadata=dict(profile.metadata))
        jobs.append(Job3D("picture", path, profile.name, store.crs_authid, mine, None, None,
                          topo, copies, interp, gap, panel_colour(), context, to_ecef,
                          place, level))
    return jobs


def run_job3d(job: Job3D) -> None:
    """Write the job's file (any thread); a cloud with no points writes none."""
    if job.kind == "cloud":
        v3._write_cloud(job.path, job.crs_authid, job.profile, job.section_layer, job.topo)
    elif job.kind == "picture":
        v3._write_picture(job.path, job.crs_authid, job.transform_context, job.profile,
                          job.layers, job.topo, job.interpretation, job.gap, job.base,
                          job.to_ecef, place=job.place, level=job.level)
    elif job.kind == "cells":
        job.result = v3.cell_features(job.fields, job.profile, job.dataset, job.section_layer,
                                      job.gap)
    else:
        v3._contour_rows(job.path, job.profile, job.dataset, job.section_layer, job.topo)


def keep_results(jobs, cells: bool = True) -> list:
    """Hand the cells made by ``jobs`` to the next fill (main thread, after the task); the
    jobs that made nothing (asked for no more). Without ``cells`` (the preparation was
    cancelled: no fill follows) the cells made are let go instead of being kept until
    some later fill, and are made again when asked for."""
    failed = []
    for job in jobs:
        if job.kind != "cells":
            if not job.path.exists():
                failed.append(job)
        elif not cells:
            job.result = None
        elif job.result is None:
            failed.append(job)
        else:
            v3.keep_cells(job.dataset.id, job.signature, job.fields, job.result)
            job.result = None
    return failed


class Prepare3DTask(QgsTask):
    def __init__(self, jobs: list[Job3D]):
        super().__init__(TASK_TITLE, QgsTask.Flag.CanCancel)
        self.jobs = jobs
        self.errors: list[str] = []
        self.ran: list[Job3D] = []              # the jobs tried, with a file or without

    def run(self) -> bool:
        for i, job in enumerate(self.jobs):
            if self.isCanceled():
                return False
            try:
                run_job3d(job)
            except Exception as exc:            # noqa: BLE001 - the fill logs it again
                self.errors.append(f"{job.name}: {exc}")
            self.ran.append(job)
            self.setProgress(100.0 * (i + 1) / len(self.jobs))
        return True
