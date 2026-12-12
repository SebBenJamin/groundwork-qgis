"""A Groundwork project gathered into a ``Scene``: every profile with real heights as its
ground line, stations, models (every cell, with its value and coverage), the soundings and
boreholes its section shows, and the current interpretation. Nothing is thinned, averaged
or renamed; what cannot be given a place in 3D is named in the scene's notes.

Runs on the main thread (the context is read from QGIS layers)."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..core.colors import ColorScale
from ..core.context import is_column
from ..core.dataset_types import FILL_KIND, is_radar_kind, is_trace_kind, quantity_label
from ..core.interpretation import channel_of, place_of, to_3d
from .scene import LINES, ON_VERTICES, POINTS, SURFACE, Element, Scene, Table, Values

PROFILES, STATIONS, MODELS = "Profiles", "Stations", "Models"
SOUNDINGS, BOREHOLES, INTERPRETATION = "Soundings", "Boreholes", "Interpretation"
NO_HEIGHTS = ("Profile {name} has no heights yet and is left out{pieces}: its section is "
              "drawn in depth. Choose an elevation model in Groundwork › Context Layers…, or "
              "set Reference Height… in the section panel to export it.")
#: several profiles without heights are named in one note (the first ``NAMED`` by name)
NO_HEIGHTS_MANY = ("{n} profiles have no heights yet and are left out{pieces}: their "
                   "sections are drawn in depth. Choose an elevation model in Groundwork › "
                   "Context Layers…, or set Reference Height… in the section panel to export "
                   "them ({names}).")
NAMED = 5
NOT_READ = "{name} could not be read and is left out: {error}"
#: "7 radargrams on 1 profile and 2 seismic sections on 2 profiles are not exported"
NO_TRACES = "{what} not exported: trace sections are not in this export yet."
NO_SLICES = ("{n} time {slices} not exported: {they} in the folder {folder} "
             "beside the project.")
NO_READINGS = "Measured data and misfit (pseudosections) are not in this export: {names}."
NO_PLACE = "{name} has no map position or height and is left out."
#: colours a colour scale is handed over with
RAMP = 128


class Cancelled(Exception):
    """The user stopped the gathering."""


def gather(store, provider, name: str, crs_name: str = "", source: str = "",
           layer_name=None, contours: bool = True, progress=None, cancelled=None) -> Scene:
    """The store's project as a scene. ``layer_name(layer id)`` gives a QGIS layer's name
    (for the source of a borehole); ``contours``: also grid the models whose section shows
    contour lines, for their lines in a drawing; ``progress(0..100)`` and ``cancelled()``
    are called between profiles."""
    scene = Scene(name, store.crs_authid, crs_name, source=source)
    with store.reading():
        profiles = store.profiles()
        datasets = store.datasets()                 # asked once, not per profile
    readings, seen, local = [], set(), []
    traces = trace_counts(datasets)                 # radar or not -> {profile id: how many}
    of_profile: dict = {}
    for d in datasets:
        of_profile.setdefault(d.profile_id, []).append(d)
    for i, profile in enumerate(profiles):
        if cancelled is not None and cancelled():
            raise Cancelled()
        if progress is not None:
            progress(100.0 * i / max(1, len(profiles)))
        # one open project file for the profile's questions (its heights, stations,
        # datasets, context); the progress above may let the dialog's events run between
        with store.reading():
            if provider.is_local(profile.id):
                local.append(profile)
                continue
            _gather_profile(scene, store, provider, profile, of_profile.get(profile.id, []),
                            (readings, seen, traces), layer_name, contours)
    left_out = _pieces_on(store, {p.id for p in local})
    if scene.elements:                              # with nothing to export, nothing is read
        with store.reading():
            scene.elements += _interpretation(store, provider,
                                              [p for p in profiles if p not in local])
    scene.notes[:0] = _no_heights(local, left_out)
    if traces:
        scene.notes.append(NO_TRACES.format(what=_trace_counts(traces)))
    if readings:
        scene.notes.append(NO_READINGS.format(names=", ".join(readings)))
    if progress is not None:
        progress(100.0)
    return scene


def _gather_profile(scene, store, provider, profile, datasets: list, found: tuple,
                    layer_name, contours: bool) -> None:
    """Add the profile with heights to ``scene``: its line, stations, models and the
    columns its section shows. ``found``: (readings, columns seen, trace sections) of all
    profiles, added to."""
    readings, seen, traces = found
    label = profile.name or profile.id
    surface = provider.surface(profile.id)
    ground = None if surface is None else surface.line
    if ground is None:
        return
    scene.elements.append(_profile_line(profile, label, ground))
    scene.elements += _stations(store, profile, label, ground)
    # a profile with nothing but trace sections is not built: nothing of it is exported
    built = provider.layers(profile.id) if any(
        not is_trace_kind(d.kind) for d in datasets) else []
    for layer in built:
        d = layer.dataset
        title = _titled(label, d.name or d.id)
        if d.kind == FILL_KIND or is_trace_kind(d.kind):
            continue                                # drawn from the soundings, which follow
        if layer.error:
            scene.notes.append(NOT_READ.format(name=title, error=layer.error))
        elif layer.traces is not None or layer.mesh is None:
            count = traces.setdefault(False, {})
            count[profile.id] = count.get(profile.id, 0) + 1
        elif layer.mesh.readings is not None:
            readings.append(title)
        else:
            scene.elements.append(_model(profile, title, layer, ground, contours))
    scene.elements += _columns(provider, profile, ground, layer_name, seen, scene.notes)


def trace_counts(datasets) -> dict:
    """radar or not -> {profile id: how many trace sections}, counted from what the project
    says (a trace section is not read for it), on every profile: with heights or not, they
    are not exported."""
    traces: dict = {}
    for d in datasets:
        if is_trace_kind(d.kind):
            count = traces.setdefault(is_radar_kind(d.kind), {})
            count[d.profile_id] = count.get(d.profile_id, 0) + 1
    return traces


def trace_text(traces: dict) -> str:
    """"7 radargrams on 1 profile and 2 seismic sections on 2 profiles"."""
    parts = []
    for radar, one, many in ((True, "radargram", "radargrams"),
                             (False, "seismic section", "seismic sections")):
        counts = traces.get(radar)
        if counts:
            parts.append(_many(sum(counts.values()), one, many) + " on "
                         + _many(len(counts), "profile", "profiles"))
    return " and ".join(parts)


def _many(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _trace_counts(traces: dict) -> str:
    """"7 radargrams on 1 profile and 2 seismic sections on 2 profiles are"."""
    total = sum(sum(c.values()) for c in traces.values())
    return trace_text(traces) + (" is" if total == 1 else " are")


def _pieces_on(store, profile_ids: set) -> dict:
    """profile id -> how many pieces of the current interpretation lie on it, for
    ``profile_ids``."""
    if not profile_ids:
        return {}
    try:
        pieces = store.pieces(store.current_version().id)
    except Exception:                       # noqa: BLE001 - a store without interpretation
        return {}
    out: dict = {}
    for piece in pieces:
        if piece.profile_id in profile_ids:
            out[piece.profile_id] = out.get(piece.profile_id, 0) + 1
    return out


def _no_heights(local: list, pieces: dict) -> list:
    """The notes for the profiles left out for lack of heights, with how many
    interpretation pieces are left out with them; many profiles in one note."""
    def with_pieces(n: int, on: str) -> str:
        return "" if not n else (", with " + _many(n, "interpretation piece",
                                                   "interpretation pieces") + f" on {on}")
    if len(local) <= NAMED:
        return [NO_HEIGHTS.format(name=p.name or p.id,
                                  pieces=with_pieces(pieces.get(p.id, 0), "it"))
                for p in local]
    names = ", ".join(p.name or p.id for p in local[:NAMED]) + f" and {len(local) - NAMED} more"
    return [NO_HEIGHTS_MANY.format(n=len(local), names=names,
                                   pieces=with_pieces(sum(pieces.values()), "them"))]


def slices_note(store) -> str:
    """The note that names the project's time slices, which no export holds: "" when it has
    none (they are GeoTIFF files in the store's slice folder)."""
    from pathlib import Path
    path = Path(store.path)
    folder = path.with_name(path.stem + "_slices")
    try:
        n = sum(1 for f in folder.iterdir() if f.suffix.lower() in (".tif", ".tiff"))
    except OSError:
        return ""
    if not n:
        return ""
    return NO_SLICES.format(n=n, slices="slice is" if n == 1 else "slices are",
                            they="it is a GeoTIFF file" if n == 1 else "they are GeoTIFF files",
                            folder=folder.name)


def _titled(profile: str, name: str) -> str:
    """"<profile>: <name>", or the name alone when it already starts with the profile's."""
    return name if name.startswith(profile) else f"{profile}: {name}"


# -- profiles and stations ------------------------------------------------------------------
def _knots(chainage) -> np.ndarray:
    xy = np.asarray(chainage.xy, dtype=float)
    return np.cumsum(np.r_[0.0, np.hypot(*np.diff(xy, axis=0).T)])


def _profile_line(profile, label: str, ground) -> Element:
    """The profile's line on the ground: its own vertices and every point of the section's
    ground line between them."""
    chainage = profile.chainage
    knots = _knots(chainage)
    gs = np.asarray(ground[0], dtype=float)
    s = np.unique(np.r_[knots, gs[(gs > 0) & (gs < knots[-1])]])
    z = np.interp(s, gs, np.asarray(ground[1], dtype=float))
    xy = np.atleast_2d(chainage.to_xy(s))
    n = len(s)
    table = Table(label, {"distance_m": s, "x": xy[:, 0], "y": xy[:, 1], "z": z},
                  "One row per point of the profile's ground line.")
    return Element(LINES, label, PROFILES, np.c_[xy, z],
                   np.c_[np.arange(n - 1), np.arange(1, n)],
                   [Values("distance along the profile", s, ON_VERTICES, "m")],
                   "The profile's line on the ground.", table=table)


def _stations(store, profile, label: str, ground) -> list:
    out = []
    for st in store.station_sets(profile.id):
        xyz = np.array(st.xyz, dtype=float).reshape(-1, 3)
        if not len(xyz):
            continue
        s = np.asarray(st.chainage, dtype=float)
        gone = ~np.isfinite(xyz[:, 2])
        xyz[gone, 2] = np.interp(s[gone], ground[0], ground[1])     # the drawn ground
        numbers = [str(n) for n in st.numbers]
        names = list(st.names) if st.names else [""] * len(numbers)
        title = _titled(label, st.name) if st.name and st.name != label else label
        table = Table(title, {"station": numbers, "name": names, "x": xyz[:, 0],
                              "y": xyz[:, 1], "z": xyz[:, 2], "distance_m": s},
                      "One row per station (electrode, geophone).")
        out.append(Element(POINTS, title, STATIONS, xyz, None,
                           [Values("station", texts=numbers, on=ON_VERTICES),
                            Values("distance along the profile", s, ON_VERTICES, "m")],
                           f"Stations of {label} ({st.method}).", table=table))
    return out


# -- models ---------------------------------------------------------------------------------
def _threshold(layer) -> float | None:
    from ..core.gridding import default_threshold
    style, mesh = layer.style, layer.mesh
    if not style.fade_coverage or mesh.coverage is None:
        return None
    if style.coverage_threshold is not None:
        return float(style.coverage_threshold)
    return default_threshold(mesh.coverage, getattr(mesh, "coverage_cut", None))


def _model(profile, title: str, layer, ground, contours: bool) -> Element:
    """A model as a surface standing under its profile: every cell (a four-sided cell as
    two triangles), its value and coverage on the triangles."""
    mesh, d = layer.mesh, layer.dataset
    verts = np.asarray(mesh.vertices, dtype=float)
    xy = np.atleast_2d(profile.chainage.to_xy(verts[:, 0]))
    cells = np.asarray(mesh.cells, dtype=np.int64)
    quad = cells[:, 3] >= 0
    triangles = np.r_[cells[:, :3], cells[quad][:, [0, 2, 3]]]
    cell_of = np.r_[np.arange(len(cells)), np.flatnonzero(quad)]
    values = np.asarray(mesh.values, dtype=float)
    scale = layer.style.scale or ColorScale.auto(values)
    stops = (np.geomspace(scale.vmin, scale.vmax, RAMP) if scale.log
             else np.linspace(scale.vmin, scale.vmax, RAMP))
    quantity = quantity_label(mesh.quantity or d.quantity)
    unit = mesh.unit or d.unit
    attrs = [Values(quantity, values[cell_of], unit=unit,
                    colours=np.asarray(scale.rgba(stops))[:, :3].astype(np.uint8),
                    limits=(float(scale.vmin), float(scale.vmax)), log=bool(scale.log))]
    corner = np.where(quad[:, None], cells, cells[:, [0, 1, 2, 2]])
    weight = np.where(quad[:, None], 0.25, np.array([1 / 3, 1 / 3, 1 / 6, 1 / 6]))
    s = (verts[corner, 0] * weight).sum(axis=1)
    z = (verts[corner, 1] * weight).sum(axis=1)
    centre = np.atleast_2d(profile.chainage.to_xy(s))
    columns = {"x": centre[:, 0], "y": centre[:, 1], "z": z, "distance_m": s,
               _column(quantity, unit): values}
    if mesh.coverage is not None:
        coverage = np.asarray(mesh.coverage, dtype=float)
        attrs.append(Values("coverage", coverage[cell_of]))
        columns["coverage"] = coverage
    element = Element(SURFACE, title, MODELS, np.c_[xy, verts[:, 1]], triangles, attrs,
                      f"{d.kind} of {profile.name or profile.id}; {quantity} in {unit}.",
                      table=Table(title, columns, "One row per model cell, at its centre."))
    if contours and "contours" in layer.style.mode:
        element.contours = _contours(profile, layer, scale, ground)
    return element


def _column(quantity: str, unit: str) -> str:
    return f"{quantity.lower().replace(' ', '_')}_{unit}" if unit else quantity.lower()


def _contours(profile, layer, scale, ground) -> list:
    """The contour lines the section draws, in 3D: [(level text, (k, 3) x/y/z)]."""
    from ..core.gridding import contour_levels
    from ..core.view3d import field_contours, field_grid
    style = layer.style
    try:
        grid = field_grid(layer.mesh, ground, replace(style, scale=scale), _threshold(layer))
        levels = [v for v, _major in contour_levels(scale, style.contour_step,
                                                    style.contour_major, style.contour_minor)]
        return [(f"{level:.6g}", np.asarray(xyz, dtype=float))
                for level, xyz in field_contours(grid, profile.chainage, scale, levels)]
    except Exception:                       # noqa: BLE001 - the cells are exported all the same
        return []


# -- soundings and boreholes ----------------------------------------------------------------
def _key(point) -> tuple:
    from ..core.context import column_key
    return (point.kind, column_key(point)
            or (round(point.x or 0, 2), round(point.y or 0, 2), point.label))


def _columns(provider, profile, ground, layer_name, seen: set, notes: list) -> list:
    """The boreholes and soundings the profile's section shows, each once (a column near
    two profiles is the same column), as vertical segments at their map position."""
    try:                                    # the ties (other profiles' models) are not needed
        items = provider.drawn_context(profile.id, ties=False)
    except Exception as exc:                # noqa: BLE001 - said, the rest is exported
        notes.append(NOT_READ.format(name=f"Boreholes and soundings of {profile.name}",
                                     error=exc))
        return []
    out = []
    for point in [] if items is None else items.points:
        if not is_column(point) or _key(point) in seen:
            continue
        seen.add(_key(point))
        top = point.z_top
        if top is None or not np.isfinite(top):
            top = float(np.interp(point.s, ground[0], ground[1]))
        source = layer_name(point.layer_id) if layer_name and point.layer_id else ""
        made = (_sounding if point.kind == "sounding" else _borehole)(point, top, source)
        if made is None:
            notes.append(NO_PLACE.format(name=point.label or point.kind))
        else:
            out.append(made)
    return out


def _segments(point, top: float, rows: list):
    """Vertices and segments of ``rows`` [(depth top, depth bottom), ...] below ``top``."""
    n = len(rows)
    depths = np.asarray(rows, dtype=float).reshape(-1)
    vertices = np.c_[np.full(2 * n, float(point.x)), np.full(2 * n, float(point.y)),
                     top - depths]
    return vertices, np.arange(2 * n).reshape(-1, 2)


def _column_table(title, point, top, rows, extra: dict) -> Table:
    a = np.asarray(rows, dtype=float).reshape(-1, 2)
    n = len(a)
    return Table(title, {"x": [float(point.x)] * n,
                         "y": [float(point.y)] * n, "z_top": top - a[:, 0],
                         "z_bottom": top - a[:, 1], "depth_top_m": a[:, 0],
                         "depth_bottom_m": a[:, 1], **extra},
                 "One row per interval, from the top down.")


def _borehole(point, top: float, source: str) -> Element | None:
    if point.x is None or point.y is None:
        return None
    rows = [(iv.top, iv.bottom, iv.text) for iv in point.log if iv.bottom > iv.top]
    if not rows and point.total_depth:
        rows = [(0.0, float(point.total_depth), "")]
    if not rows:
        return None
    spans = [r[:2] for r in rows]
    texts = [str(r[2] or "") for r in rows]
    vertices, cells = _segments(point, top, spans)
    title = point.label or "Borehole"
    about = f"Borehole {title}" + (f" from {source}" if source else "") + "."
    return Element(LINES, title, BOREHOLES, vertices, cells,
                   [Values("description", texts=texts)], about,
                   table=_column_table(title, point, top, spans, {"description": texts}))


def _sounding(point, top: float, source: str) -> Element | None:
    if point.x is None or point.y is None or point.tops is None or point.values is None \
            or point.bottom is None:
        return None
    tops = [float(t) for t in point.tops]
    values = [float(v) for v in point.values]
    below = tops[1:] + [max(float(point.bottom), tops[-1])] if tops else []
    keep = [i for i, (a, b) in enumerate(zip(tops, below)) if b > a]
    if not keep:
        return None
    spans = [(tops[i], below[i]) for i in keep]
    shown = np.array([values[i] for i in keep])
    vertices, cells = _segments(point, top, spans)
    title = point.label or "Sounding"
    about = (f"Sounding {title}" + (f" from {source}" if source else "")
             + "; the last layer has no bottom of its own and ends where the section "
               "draws it to.")
    return Element(LINES, title, SOUNDINGS, vertices, cells,
                   [Values("Resistivity", shown, unit="ohm.m")], about,
                   table=_column_table(title, point, top, spans, {"resistivity_ohm.m": shown}))


# -- interpretation -------------------------------------------------------------------------
def _interpretation(store, provider, profiles) -> list:
    """The current interpretation: per feature its lines and outlines (a polygon is its
    closed outline) and its points, standing under their profiles; a piece drawn on a
    channel of an array radar stands beside the line, where that channel ran."""
    try:
        version = store.current_version()
        features = {f.id: f for f in store.features(version.id)}
        pieces = store.pieces(version.id)
    except Exception:                       # noqa: BLE001 - a store without interpretation
        return []
    chainage = {p.id: p.chainage for p in profiles}     # those with heights
    try:
        places = provider.channel_places(version.id, set(chainage))
    except Exception:                       # noqa: BLE001 - then on the line, as without
        places = {}
    names = {p.id: p.name or p.id for p in profiles}
    lines: dict = {}
    points: dict = {}
    for piece in pieces:
        if piece.profile_id not in chainage:
            continue                                # the profile is left out and named
        xyz = to_3d(piece, place_of(piece, chainage, places))
        (points if piece.kind == "point" else lines).setdefault(piece.feature_id, []).append(
            (names[piece.profile_id], piece.kind, xyz, channel_of(piece, places)))
    out = []
    for fid, feat in features.items():
        title = " - ".join(x for x in (feat.name, feat.type) if x) or "unnamed"
        about = "; ".join(x for x in (f"confidence: {feat.confidence}" if feat.confidence
                                      else "", feat.note) if x)
        if fid in lines:
            vertices, cells, where, kinds, channels = [], [], [], [], []
            for profile_name, kind, xyz, channel in lines[fid]:
                start = len(vertices)
                vertices += xyz
                k = len(xyz) - 1
                cells += [(start + j, start + j + 1) for j in range(k)]
                where += [profile_name] * k
                kinds += ["outline" if kind == "polygon" else "line"] * k
                channels += [channel] * k
            if cells:
                out.append(Element(LINES, title, INTERPRETATION, np.array(vertices), cells,
                                   [Values("profile", texts=where),
                                    Values("drawn as", texts=kinds),
                                    Values("channel", texts=channels)], about,
                                   table=_piece_table(title, feat, lines[fid])))
        if fid in points:
            rows = points[fid]
            out.append(Element(POINTS, f"{title} (points)" if fid in lines else title,
                               INTERPRETATION, np.array([r[2][0] for r in rows]),
                               None, [Values("profile", texts=[r[0] for r in rows],
                                             on=ON_VERTICES),
                                      Values("channel", texts=[r[3] for r in rows],
                                             on=ON_VERTICES)], about,
                               table=_piece_table(title, feat, rows)))
    return out


def _piece_table(title: str, feat, rows) -> Table:
    cols: dict = {k: [] for k in ("name", "type", "confidence", "profile", "channel",
                                  "drawn_as", "piece", "x", "y", "z")}
    for number, (profile_name, kind, xyz, channel) in enumerate(rows, 1):
        for x, y, z in xyz:
            for key, value in (("name", feat.name), ("type", feat.type),
                               ("confidence", feat.confidence), ("profile", profile_name),
                               ("channel", channel), ("drawn_as", kind), ("piece", number),
                               ("x", x), ("y", y), ("z", z)):
                cols[key].append(value)
    return Table(title, cols, "One row per vertex; rows with the same piece number are one "
                              "line, outline or point. channel: the channel of an array "
                              "radar the piece was drawn on (empty without one).")
