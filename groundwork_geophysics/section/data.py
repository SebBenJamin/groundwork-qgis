"""Per-profile section data: meshes in chainage/elevation, styles, topography, stations,
context items and profile ties.

QGIS-free except for the coordinate transform of map-coordinate files (imported when one is
read). ``SectionDataProvider`` reads the project store and model files on the main thread
and places each dataset on its profile (``placement_resolve``) once, until the profile's
line, station sets, datasets, files or metadata change; ``SectionSnapshot`` is the
plain-data copy handed to profile-generator threads.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
import zipfile
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import numpy as np

from .. import readers
from ..readers.base import FILE_OPTIONS
from ..readers.errors import plain_error
from ..readers.radar_info import (ARRAY_PLACE, GPS_CRS, array_place, has_array_place,
                                  radar_source)
from ..core.channel_group import Channel, ChannelGroup, group_of, lateral_offset
from ..core.channel_place import ChannelLine, ChannelTrack
from ..core.colors import ColorScale
from ..core.context import ContextItems, borehole_key, is_column
from ..core.coverage import station_coverage
from ..core.dataset_types import (FILL_KIND, is_fill_kind, is_radar_kind, is_trace_kind,
                                  method_of, station_words)
from ..core.field_notes import on_profile
from ..core.interpolators import Interpolation
from ..core.layout import Electrodes, derived_electrodes, model_stations
from ..core.model import Dataset, Profile, StationSet
from ..core.placement import DistanceMap, FitReport
from ..core.cache_use import note_use
from ..core.read_cache import READ_FORMAT, load_positions, load_result, save_result
from ..core.section_mesh import SectionMesh
from ..core.ties import Tie
from ..core.trace_section import (BAD_RADAR_VELOCITY, BEYOND_RECORD, C_M_PER_NS,
                                  NO_DEPTH_TIME_ZERO, NO_VELOCITY, NOT_A_TIME_ZERO,
                                  TIMES_DO_NOT_INCREASE, TURNS_BACK, DisplayGain, PlacedTraces,
                                  TraceSection, Velocity, color_limits, depth_at, display_values,
                                  ground_time, in_order, place, shown_down_to,
                                  smoothed_ground)
from ..store.gpkg_store import ProjectStore
from .context_cache import GatheredContext
from .placement_resolve import (NO_STATIONS_NOTE, ProfileLayout, Resolution, by_stations,
                                resolve)
from .topography import (FROZEN_GROUNDS, GROUND_CHANGE_M, INTERP_GROUND, KEPT_LOCAL,
                         LEGACY_LOCAL, LOCAL_PIECE_IDS, REAL_KINDS, TOPOGRAPHY_SOURCES,
                         Surface, agreed_ground, dem_line, flat_line, ground_record,
                         ground_state, hung_stretch, largest_change, local_surface,
                         marked_ids, put_ground_state, remembered_ground, sounding_line,
                         station_line, station_marks, topo_set, waits_to_settle)

#: reader_options keys applied by the provider, not passed to the reader as such: the
#: placement, and how a trace section is hung (velocity, the height of time zero)
WORKBENCH_KEYS = ("z_kind", "chainage_offset", "placement", "velocity", "velocity_table",
                  "velocity_kind", "zero", "datum", "replacement_velocity", "time_zero",
                  "time_zero_from", "ground_smoothing", "lateral_offset")
#: those only used to hang a trace section once read: not in the read key, so trying another
#: velocity or time zero never reads the file again; ``time_zero`` (s) is the time that lies
#: on the ground, and ``time_zero_from`` where a radargram's comes from ("file": the value its
#: file states, "first_arrival": measured in its traces, "user": typed; missing in datasets
#: added before the choice was kept); ``ground_smoothing`` (m) the length the ground
#: is averaged over for hanging a section on it (0 or missing: as sampled); ``lateral_offset``
#: (m) how far a radargram's antenna ran beside the profile line, positive to the left of the
#: line's direction (the channels of an array): the section draws the same with any value,
#: only a time slice (``time_slices``) puts the traces there
HANG_KEYS = ("velocity", "velocity_table", "velocity_kind", "zero", "datum",
             "replacement_velocity", "time_zero", "time_zero_from", "ground_smoothing",
             "lateral_offset")
#: z kind of a placed trace section in ``SectionDataProvider._placed`` (never a model's)
TRACES = "traces"
#: the next step a hanging error ends with
SET_IN_INFO = "Set it in Dataset Info."
#: a time section without a velocity, and one hung from a datum without a height
NO_VELOCITY_TEXT = NO_VELOCITY + " Set it in Dataset Info."
NO_DATUM_TEXT = "The height of time zero is missing. Set it in Dataset Info."
#: a section corrected to the ground (``zero`` "datum_ground") without a usable replacement
#: velocity, and one on a profile without real heights
NO_REPLACEMENT_TEXT = ("The replacement velocity must be greater than 0 m/s. "
                       "Set it in Dataset Info.")
NO_GROUND_TEXT = "This section is corrected to the ground, and the profile has no heights yet."
#: a sounding entry's fill: one per profile; fewer than two soundings on the profile; its
#: soundings removed from the project (or from the context layers)
FILL_EXISTS = "This profile already has the fill of these soundings."
FILL_TOO_FEW = ("Fewer than two soundings of this set are on this profile (within {distance} m "
                "of the line, not hidden).")
FILL_GONE = "The soundings this fill was made from are no longer in the project."
FILL_NO_LAYERS = "The soundings of this set on this profile have no usable layers."
FILL_UNREADABLE = "The soundings of this set could not be read (see the message log)."
#: ``Dataset.reader`` of a fill (nothing is read: the provider builds it)
FILL_READER = "soundings_fill"


def read_options(reader_options: dict) -> dict:
    """Options for ``readers.read``: the reader's own options plus the user's ``z_kind``
    choice, which decides where a cell-centre model's top edge goes (depth 0 or not)."""
    options = {k: v for k, v in reader_options.items() if k not in WORKBENCH_KEYS}
    if reader_options.get("z_kind"):
        options["z_kind"] = reader_options["z_kind"]
    return options


def is_map_options(options: dict) -> bool:
    """True for reader options that position the data by map coordinates (easting,
    northing): a free-text table with map columns, or a section placed from its headers or a
    coordinate file."""
    columns = options.get("columns")
    if isinstance(columns, dict) and columns.get("position") == "map":
        return True
    return options.get("position") in ("map", "table", "gps")


def map_crs_of(options: dict) -> str:
    """The CRS of map-positioned reader options' coordinates ("" = the store's): the GPS
    positions a radar file holds are WGS84 longitude and latitude, unless the options name
    the CRS of the file's own positions (a SEG-Y radargram's trace headers)."""
    columns = options.get("columns")
    if isinstance(columns, dict) and columns.get("position") == "map":
        return str(columns.get("crs") or "")
    if options.get("position") == "gps":
        return str(options.get("crs") or GPS_CRS)
    return str(options.get("crs") or "")


def is_map_dataset(d: Dataset) -> bool:
    """True for a dataset positioned by map coordinates (``is_map_options``)."""
    return is_map_options(d.reader_options)


def _map_crs(d: Dataset) -> str:
    """The CRS of a map dataset's coordinates ("" = the store's)."""
    return map_crs_of(d.reader_options)


def _own_placed(d: Dataset) -> bool:
    """Whether the radargram ``d`` is placed by positions of its own (a coordinate file or
    the file's GPS)."""
    return (d.reader_options or {}).get("position") in ("table", "gps")


def file_positions(options: dict, path: str, reader: str | None, n_traces: int):
    """The positions of a radargram placed by coordinates (``position`` "table" or "gps") as
    the coordinate file or the file's own GPS gives them, (n, 2) in their own CRS (any
    thread); None when they cannot be read, and for a radargram placed otherwise."""
    position = options.get("position")
    try:
        if position == "gps":
            from ..readers.radar_info import module_of
            return module_of(reader or "pulseekko").gps_positions(
                radar_source(path, options))[0]
        if position == "table":
            from ..readers.segy import table_positions
            table = Path(str(options.get("positions_file") or ""))
            if not table.is_absolute():
                table = Path(path).parent / table
            return table_positions(table, options.get("positions_table") or {},
                                   options.get("positions_columns") or {},
                                   np.arange(1, n_traces + 1))
    except (OSError, ValueError, AttributeError):
        pass
    return None


def kept_positions(options: dict, path: str, reader: str | None, n_traces: int):
    """``file_positions`` as a read keeps them (``ReaderResult.positions``): float (n, 2),
    empty when they cannot be read."""
    xy = file_positions(options, path, reader, n_traces)
    if xy is None:
        return np.empty((0, 2))
    try:
        return np.asarray(xy, dtype=np.float64).reshape(-1, 2)
    except (TypeError, ValueError):
        return np.empty((0, 2))


def own_positions(options: dict, path: str, reader: str | None, store_crs: str):
    """``positions(n_traces, kept=None) -> (n, 2) or None`` for a radargram placed by
    coordinates (``position`` "table" or "gps"): the map position of each of its traces, in the
    store's CRS, as the coordinate file or the file's own GPS gives it; the function is made
    here (on the main thread) and may be called from any. ``kept``: the positions kept with
    the radargram's read (``ReaderResult.positions``), used in place of reading them again
    (empty: they could not be read). None for a radargram placed otherwise. It returns None,
    not an error, when the positions cannot be read: the slice then uses the profile's line
    and the sideways offset."""
    position = options.get("position")
    if position not in ("table", "gps"):
        return None
    transform = None
    file_crs = map_crs_of(options)
    if file_crs and file_crs != store_crs:
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProject
        source = QgsCoordinateReferenceSystem(file_crs)
        if not source.isValid():
            return None
        transform = QgsCoordinateTransform(source, QgsCoordinateReferenceSystem(store_crs),
                                           QgsProject.instance())

    def positions(n_traces: int, kept=None):
        if kept is not None:
            xy = kept if len(kept) else None
        else:
            xy = file_positions(options, path, reader, n_traces)
        if xy is None or len(xy) != n_traces:
            return None
        if transform is not None:
            from qgis.core import QgsPointXY
            xy = np.array([[q.x(), q.y()] for q in
                           (transform.transform(QgsPointXY(e, n)) for e, n in xy)],
                          dtype=float).reshape(-1, 2)
        return xy

    return positions


#: m: a point is at an end of the line when its place on the line is this near to the end,
#: and past it when it lies further than ``_PAST`` out along the end's stretch
_AT_END = 1e-9
_PAST = 1e-6


def _extend_past_ends(xy: np.ndarray, line: np.ndarray, length: float, s: np.ndarray,
                      offset: np.ndarray) -> np.ndarray:
    """For the points lying past the line's ends: chainage and offset along the first/last
    segment extended (negative before the start, beyond ``length`` after the end), in place;
    returns which points those are. An end is asked only about the points whose place on the
    line (``s``) is that end: a line whose last stretch points back (a hook, a loop, a pass
    that turns back) has its start lying ahead of its end, and a point put at the start is
    never one past the end, nor the other way round."""
    beyond = np.zeros(len(xy), dtype=bool)
    ends = ((line[0], line[1], 0.0, s <= _AT_END),
            (line[-1], line[-2], length, s >= length - _AT_END))
    for end, inner, start, here in ends:
        u = (end - inner) / np.hypot(*(end - inner))     # pointing out of the line
        rel = xy - end
        along = rel @ u
        take = here & (along > _PAST)
        if not take.any():
            continue
        forward = -u if start == 0.0 else u              # the line's own direction there
        cross = forward[0] * rel[take, 1] - forward[1] * rel[take, 0]
        s[take] = start - along[take] if start == 0.0 else start + along[take]
        offset[take] = cross
        beyond |= take
    return beyond


def xy_to_distance_on(profile: Profile, file_crs: str, store_crs: str) -> Callable:
    """``xy_to_distance(easting, northing) -> (chainage, offset, beyond)`` for the free-text
    reader: map coordinates in ``file_crs`` ("" = the store's) projected onto ``profile``'s
    line in ``store_crs``; points past the line's ends are placed along its first/last
    segment extended (``beyond`` marks them). Never stored. The function's ``in_order`` is the
    same for the traces of a radargram or section, which are in the order they were recorded:
    each is placed on the line next to the one before (``Chainage.project_in_order``), so a
    line that comes back beside itself does not take a trace for one of the other stretch."""
    chainage = profile.chainage
    line = chainage.xy
    transform = None
    if file_crs and file_crs != store_crs:
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProject
        source = QgsCoordinateReferenceSystem(file_crs)
        if not source.isValid():
            raise ValueError(f"unknown coordinate reference system {file_crs!r}")
        transform = QgsCoordinateTransform(source, QgsCoordinateReferenceSystem(store_crs),
                                           QgsProject.instance())

    def xy_to_distance(easting, northing):
        # exports repeat each position for every depth row (2 million rows, 2 600 places):
        # each place is transformed and projected once
        e, n = np.asarray(easting, float).ravel(), np.asarray(northing, float).ravel()
        places, inverse = np.unique(e + 1j * n, return_inverse=True)
        inverse = inverse.ravel()
        if len(places) < len(e):
            s, offset, beyond = _place(np.column_stack([places.real, places.imag]))
            return s[inverse], offset[inverse], beyond[inverse]
        return _place(np.column_stack([e, n]))

    def in_order(easting, northing):
        e, n = np.asarray(easting, float).ravel(), np.asarray(northing, float).ravel()
        return _place(np.column_stack([e, n]), True)

    def _place(xy, ordered=False):
        if transform is not None:
            from qgis.core import QgsPointXY
            xy = np.array([[q.x(), q.y()] for q in
                           (transform.transform(QgsPointXY(e, n)) for e, n in xy)],
                          dtype=float).reshape(-1, 2)
        s, offset = chainage.project_in_order(xy) if ordered else chainage.project(xy)
        beyond = _extend_past_ends(xy, line, chainage.length, s, offset)
        return s, offset, beyond

    xy_to_distance.in_order = in_order
    return xy_to_distance


#: why a local section leaves out context (shown when something was left out)
LOCAL_REASON = "No heights on this profile yet: the DEM line and boreholes are not drawn"
#: the line under the section while the ground comes from the soundings' elevations
SOUNDINGS_GROUND = ("Ground line from the elevations of {n} soundings (no elevation model or "
                    "station heights).")
SOUNDING_GROUND = ("Ground line from the elevation of 1 sounding (no elevation model or "
                   "station heights).")
#: under the section while the ground is the DEM and the station heights disagree with it
STATIONS_OFF_DEM = ("Station heights differ from the DEM by up to {x} m, more than the {tol} m "
                    "set in Context Layers…")
#: under the section for elevation models whose heights do not meet the ground line
#: (``core.gridding.meets_ground``): drawn where their heights put them
MODEL_OWN_HEIGHTS = "{name} is drawn at its own heights, which do not meet the ground line"
MODELS_OWN_HEIGHTS = ("{n} models are drawn at their own heights, which do not meet the "
                      "ground line")
#: what the ties panel and the interpretation export say for a profile left out
NO_HEIGHTS = ("Profile {name} has no heights yet: set a reference height to compare and "
              "export it.")
#: one QPainterPath element as serialised by QDataStream: int32 type, double x, double y
PATH_ELEMENT = np.dtype([("t", ">i4"), ("x", ">f8"), ("y", ">f8")])
_RING = [0, 1, 2, 3, 0]                     # closed cell outline; triangles repeat vertex 0
_RING_TYPES = [0, 1, 1, 1, 1]               # MoveTo, LineTo x 4


DISPLAY_MODES = ("cells", "smooth", "contours", "smooth+contours")
#: readings layers (measured / misfit pseudosections) also draw one marker per reading
READINGS_MODES = ("points",) + DISPLAY_MODES
#: misfit colour map: diverging, centred on 0 (from the existing COLORMAPS)
MISFIT_CMAP = "RdYlBu_r"


@dataclass
class LayerStyle:
    visible: bool = True
    opacity: float = 1.0
    scale: ColorScale | None = None         # None = auto on first successful load
    #: how the model is drawn: one of DISPLAY_MODES (a display choice; readouts use the mesh)
    mode: str = "cells"
    #: contour spacing: decades on a log scale (0.25 = 4 per decade), units otherwise;
    #: None = automatic (1-2-5 per decade / nice steps)
    contour_step: float | None = None
    #: typed contour levels in the model's unit; both empty = automatic (``contour_step``).
    #: Major levels are labelled, minor ones drawn thinner without a label
    contour_major: tuple = ()
    contour_minor: tuple = ()
    #: contour line colour as QGIS names it ("#rrggbb"); None = a darker shade of the colour
    #: scale at each level
    contour_colour: str | None = None
    #: contour line width in mm (minor levels thinner by the usual ratio); None = the
    #: standard widths
    contour_width: float | None = None
    #: grid cell of the smooth field in metres; None = automatic
    grid_cell: float | None = None
    #: how the smooth field is gridded (``core.interpolators``); the default is linear
    interpolation: Interpolation = Interpolation()
    #: fade (or blank) the model where its coverage is below ``coverage_threshold``
    fade_coverage: bool = False
    coverage_threshold: float | None = None     # None = 10th percentile of the coverage
    fade_mode: str = "fade"                     # "fade" or "blank"
    #: readings layers: "misfit", "measured" or "calculated"; None = misfit when the file
    #: has calculated values, else measured
    shown: str | None = None
    #: trace sections: the colour limits clip at this percentile of the absolute values;
    #: None: the user typed the limits
    clip_percent: float | None = 98.0
    #: trace sections: how they are shown (display only; the samples stay as read)
    gain: DisplayGain = DisplayGain()
    #: trace sections: shown down to this depth (m) below their top (time zero / the ground);
    #: None = the whole record
    max_depth: float | None = None
    #: a soundings fill: neighbours up to this far apart (m) are joined; None = Auto
    #: (``core.soundings.auto_gap``)
    fill_gap: float | None = None
    #: a soundings fill: its soundings are drawn as columns over it; False: the fill alone
    #: while it is shown (the soundings still make it)
    fill_columns: bool = True


@dataclass
class SectionLayer:
    dataset: Dataset
    #: chainage/elevation; None when error is set, and for a trace section
    mesh: SectionMesh | None
    style: LayerStyle
    error: str | None
    #: a trace section hung in the profile (then ``mesh`` is None)
    traces: PlacedTraces | None = None
    #: where a trace section's picture levels may be remembered: (folder, read key text);
    #: None: not on disk (``display_render``)
    level_cache: tuple | None = None
    #: the optional library (``libs``) whose absence is the ``error``; None for any other
    missing_library: str | None = None
    #: a trace section shown down to a depth (``LayerStyle.max_depth``): the whole hung
    #: section, of which ``traces`` is the part shown; None when ``traces`` is the whole
    whole_traces: PlacedTraces | None = None
    #: a channel of an array radar shown in its group: the swath whose clip it shares
    #: (``Swath``); None for any other layer, which is clipped by its own values
    swath: "Swath | None" = None


@dataclass(frozen=True, eq=False)
class SwathChannel:
    """One channel of a ``Swath``: its dataset id, its section as shown (hung, cut to the
    depth shown), the display options it is drawn with, the key of its read (None: not
    known, its samples say which it is) and its antenna's frequency over that of the channel
    the look belongs to (None: the same, or not known)."""
    dataset_id: str
    traces: PlacedTraces
    gain: DisplayGain
    read: str | None = None
    ratio: float | None = None


@dataclass(frozen=True, eq=False)
class Swath:
    """The channels of an array radar on one profile that are shown as one group, as they
    are drawn: their clip in percent is worked out once, from the values shown of all of
    them (``display_render.swath_limits``), so that the same amplitude has the same colour
    on every channel and stepping through them shows their true differences. A channel that
    could not be read is not among them.

    On a profile not open in the section only the channel shown is kept: its swath is
    "settled", without channels, known by ``key`` and holding the colour limits worked out
    from all its channels at the clip percents in ``limits``
    (``SectionDataProvider._settle_clip``)."""
    channels: tuple
    #: a settled swath: what it is known by (``display_render._swath_key``); None otherwise
    key: tuple | None = None
    #: a settled swath: clip percent -> (lo, hi); None for a swath that holds its channels
    limits: dict | None = None


def shown_layer(layer: SectionLayer) -> SectionLayer:
    """``layer`` with its trace section cut to the depth its style shows (``shown_down_to``
    of the whole hung section); any other layer as it is."""
    base = layer.whole_traces if layer.whole_traces is not None else layer.traces
    if base is None:
        return layer
    shown = shown_down_to(base, layer.style.max_depth)
    return replace(layer, traces=shown, whole_traces=None if shown is base else base)


#: a colour limit not worked out yet (``_settle_clip``; None: the swath has none)
_NOT_KNOWN = object()


def _swath_of_layers(group, datasets: dict, made: dict) -> tuple:
    """(the ``Swath`` of ``group``'s channels among ``made`` (layers by dataset id) that were
    read, in the group's order, each as it is drawn, or None when fewer than two were; those
    layers)."""
    from .style_store import antenna_ratio
    shown = datasets[group.current.dataset_id]
    members = [made[c.dataset_id] for c in group.channels if c.dataset_id in made]
    members = [la for la in members if la.error is None and la.traces is not None]
    if len(members) < 2:
        return None, members
    swath = Swath(tuple(
        SwathChannel(la.dataset.id, la.traces, la.style.gain,
                     None if la.level_cache is None else la.level_cache[1],
                     antenna_ratio(shown, la.dataset)) for la in members))
    return swath, members


def _missing_library(exc: BaseException) -> str | None:
    from ..libs import MissingLibrary
    return exc.name if isinstance(exc, MissingLibrary) else None


def layer_bounds(layer: SectionLayer) -> tuple[float, float, float, float] | None:
    """(smin, smax, zmin, zmax) of the layer's mesh or trace section; None for a layer that
    failed (or holds neither)."""
    if layer.error is not None:
        return None
    if layer.mesh is not None:
        return tuple(float(v) for v in layer.mesh.bounds())
    if layer.traces is not None:
        return layer.traces.bounds()
    return None


def trace_limits(layer_or_placed, style: LayerStyle, values=None) -> tuple[float, float]:
    """Colour limits of a trace layer (or a ``PlacedTraces``) as it is drawn: the typed limits
    of ``style.scale`` when ``clip_percent`` is None, else the values shown clipped at that
    percentile. The values shown are ``values`` when given (the drawing's gained copy, or a
    sample of it), else ``display_values`` of the hung section: the file's own numbers
    without a display option, a gained copy with one. The leading samples that are not data
    (``PlacedTraces.data_start``) never count."""
    if style.clip_percent is None and style.scale is not None:
        return float(style.scale.vmin), float(style.scale.vmax)
    placed = getattr(layer_or_placed, "traces", layer_or_placed)
    if values is None:
        values = display_values(placed.section, style.gain, time_zero=placed.time_zero,
                                skip=placed.data_start)
    percent = style.clip_percent if style.clip_percent is not None else 98.0
    return color_limits(values, percent, skip=placed.data_start)   # not the counter samples


def _trace_scale(placed: PlacedTraces, style: LayerStyle) -> ColorScale:
    """Automatic scale of a trace layer: grey, symmetric for signed data; reversed grey from 0
    for data that are never negative (strong is dark either way). Taken from the file's own
    values, never a gained copy (main thread): it fixes the ramp and a first guess; the
    drawing works out the limits as drawn."""
    lo, hi = trace_limits(placed, style, values=placed.section.amplitudes)
    return ColorScale("gray" if lo < 0 else "gray_r", lo, hi, False)


#: m: the moving window offered for removing a radargram's background (the Display dialog)
BACKGROUND_WINDOW_M = 10.0


#: a new radargram's band-pass: from this share of the antenna's frequency to this one
RADAR_BAND = (0.5, 2.0)


def _antenna_mhz(frequency_mhz) -> float | None:
    try:
        f = float(frequency_mhz)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) and f > 0 else None


def radar_dewow_window(frequency_mhz, window: float) -> float:
    """The dewow window offered for a radargram (s): two periods of the antenna's centre
    frequency, without a known one a twentieth of the recorded ``window`` (s)."""
    f = _antenna_mhz(frequency_mhz)
    return 2e-6 / f if f is not None else window / 20


def radar_gain(frequency_mhz, window: float) -> DisplayGain:
    """The look a new radargram starts with: a band-pass from half to twice the antenna's
    centre frequency, the background (the mean trace of the whole line) removed and AGC over
    five periods; without a known frequency dewow over a twentieth and AGC over an eighth of
    the recorded ``window`` (s) instead of the band-pass and the five periods. No gain with
    time.

    Chosen by looking at real lines (100, 270 and 400 MHz GSSI files recorded with the
    instrument's own range gain, a 250 MHz pulseEKKO line without one). The 100 MHz files
    carry strong noise far below the antenna's band (a period of about 50 ns) that switches
    on and off along the line; a running-mean dewow left a quarter of it and AGC lifted it to
    flat bands or a checkerboard. The band-pass removes it, and makes the 270 MHz, 400 MHz
    and pulseEKKO lines cleaner too. With it, the whole line's background keeps the long flat
    reflectors that a moving window of 10 m broke into dashes; that window still takes out
    more of the deep ringing that changes along a 100 MHz line, and the Display dialog
    offers it. AGC over 10 or 20 periods quietened the deep noise on the 100 MHz lines but
    let the strong reflectors near the top darken the weaker ones below them on the others."""
    f = _antenna_mhz(frequency_mhz)
    if f is not None:
        lo, hi = RADAR_BAND
        return DisplayGain(band_low=lo * f * 1e6, band_high=hi * f * 1e6,
                           agc_window=5e-6 / f, background="all")
    return DisplayGain(dewow_window=radar_dewow_window(None, window), agc_window=window / 8,
                       background="all")


def _mirrored_traces(placed: PlacedTraces, length: float) -> PlacedTraces:
    """``placed`` with chainage s -> length - s, traces still in increasing order (views of
    the same samples)."""
    sec = placed.section
    flipped = replace(sec, amplitudes=sec.amplitudes[::-1], x=length - sec.x[::-1],
                      numbers=None if sec.numbers is None else sec.numbers[::-1])
    live_from = None if placed.live_from is None else np.ascontiguousarray(placed.live_from[::-1])
    return replace(placed, section=flipped, z_top=np.ascontiguousarray(placed.z_top[::-1]),
                   live_from=live_from)


@dataclass
class SectionSnapshot:
    profile_id: str
    layers: list[SectionLayer]
    topo: tuple[np.ndarray, np.ndarray] | None
    stations: list[tuple[float, str]]       # (chainage, label); label "" = tick only
    #: (min, max) station chainage over all station sets; None without stations
    coverage: tuple[float, float] | None = None
    #: gathered context with the profile ties merged in; mirrored with the rest
    context: ContextItems | None = None
    #: measured station elevations aligned with ``stations`` (nan where missing)
    station_heights: np.ndarray | None = None
    #: True when ``topo`` is the DEM line, not the station elevations
    dem_topo: bool = False
    #: interpretation pieces of the shown version on this profile (mirrored with the rest),
    #: their features by id and their cloned layer symbols by piece id
    interpretation: list = field(default_factory=list)
    interp_features: dict = field(default_factory=dict)
    interp_symbols: dict = field(default_factory=dict)
    #: (tie chainage, [CrossMark]) where a crossing profile carries interpretation; the
    #: marks' symbols and features are in ``interp_symbols`` / ``interp_features``
    interp_crossings: list = field(default_factory=list)
    #: pieces of a frozen version drawn faintly behind, for comparison (mirrored too)
    interp_compare: list = field(default_factory=list)
    #: piece id -> the dataset id of the channel of this profile's array radar the piece was
    #: drawn on (only pieces that belong to one of its channels); ``pale_pieces`` says which
    #: of them are drawn paler
    interp_channels: dict = field(default_factory=dict)
    #: piece id -> why it is not drawn in the panel: switched off in QGIS's Layers panel
    #: (``interp_render.hidden_reasons``; the panel's snapshot only, current version only)
    interp_hidden: dict = field(default_factory=dict)
    #: the channel the profile's group shows (None: no group, or separate layers)
    channel_shown: str | None = None
    #: where ``stations`` come from: "imported" (a station set), "readings", "spacing",
    #: "guessed" (derived, never stored) or "none"
    electrode_kind: str = "imported"
    #: no real heights (``topography.Surface.local``): drawn in depth below ``topo``, without
    #: the DEM line and the boreholes; ``local_reason`` says so when either was left out
    local: bool = False
    #: what ``topo`` comes from, one of ``topography.SURFACE_KINDS``
    surface_kind: str = "stations"
    local_reason: str = ""
    #: says where the ground line comes from when it is the soundings' (``ground_note``)
    ground_note: str = ""

    def pale_pieces(self) -> set:
        """The ids of the pieces drawn paler: those drawn on a channel of the profile's
        array radar that is not the one shown (channels as separate layers: whose layer is
        not drawn). A piece without a channel is never among them."""
        if not self.interp_channels:
            return set()
        if self.channel_shown is not None:
            full = {self.channel_shown}
        else:
            full = {la.dataset.id for la in self.layers if la.style.visible}
        return {pid for pid, channel in self.interp_channels.items() if channel not in full}


def starts_hidden(d, datasets) -> bool:
    """Measured data start hidden when the profile has a model: the readings' dots would
    cover the model (a misfit layer is added on purpose and shows)."""
    return any(d.kind == f"{m}_measured" and any(o.kind == f"{m}_model" for o in datasets)
               for m in ("ert", "ip"))


def _copy_style(style: LayerStyle) -> LayerStyle:
    return replace(style, scale=None if style.scale is None else replace(style.scale))


def without_fill_columns(context, layers):
    """``context`` without the soundings whose fill among ``layers`` is shown, was made and
    says its soundings are not drawn as columns (``LayerStyle.fill_columns``). They are
    only not drawn: the fill is still made from them, and the viewer still lists them."""
    off = {(la.dataset.reader_options or {}).get("layer_id") for la in layers
           if is_fill_kind(la.dataset.kind) and la.mesh is not None and la.style.visible
           and not getattr(la.style, "fill_columns", True)}
    if not off:
        return context
    return replace(context, points=[p for p in context.points
                                    if not (p.kind == "sounding" and p.layer_id in off)])


def _layers_for_look(layers: list, look) -> list:
    """The frame's models only, styled as the frame says (a bad stored scale: the layer's)."""
    by_id = {m.dataset_id: m for m in look.models}
    out = []
    for la in layers:
        m = by_id.get(la.dataset.id)
        if m is None or not m.visible:
            continue
        from .style_store import styled
        out.append(shown_layer(replace(la, style=styled(_copy_style(la.style), m))))
    return out


def _context_for_look(context, look):
    points = [p for p in context.points
              if (is_column(p) and look.boreholes) or (not is_column(p) and look.context)]
    if not look.context:
        context = replace(context, crossings=[], band=[], ties=[])
    return replace(context, points=points,
                   field_notes=context.field_notes if look.field_notes else [])


def has_own_heights(store, profile_id: str) -> bool:
    """Whether the profile has heights of its own in the store: stations with heights, or a
    model stored as an elevation model (not readings, a reflection section or a fill)."""
    sets = store.station_sets(profile_id)
    if station_line(sets) is not None:
        return True
    return _own_heights(sets, store.datasets(profile_id))


def _own_heights(sets: list[StationSet], datasets: list[Dataset]) -> bool:
    """``has_own_heights`` of a profile with these station sets and datasets."""
    from ..core.dataset_types import READINGS_KINDS
    if station_line(sets) is not None:
        return True
    return any(d.kind not in READINGS_KINDS and not is_trace_kind(d.kind)
               and not is_fill_kind(d.kind)
               and (d.reader_options or {}).get("z_kind") == "elevation"
               for d in datasets)


def without_heights(context: ContextItems) -> tuple[ContextItems, bool]:
    """``context`` without what needs real elevations (the DEM line, the boreholes) for a
    local section, and whether anything drawable was left out. Soundings stay, without
    their heights: they hang from the drawn line by depth."""
    boreholes = any(p.kind == "borehole" for p in context.points)
    dem = context.dem is not None and bool(np.isfinite(np.asarray(context.dem[1], float)).any())
    points = [without_height(p) if p.kind == "sounding" else p
              for p in context.points if p.kind != "borehole"]
    return replace(context, dem=None, points=points), boreholes or dem


def without_height(p, z_top: float | None = None):
    """Sounding ``p`` on a local section: its own height means nothing there; it hangs
    from ``z_top`` (the drawn line under it; None: from the drawn line by depth)."""
    return replace(p, z_top=z_top, z_source="" if z_top is None else "surface", z_dem=None,
                   flagged=False)


def _polyline_length(xy: np.ndarray) -> float:
    return float(np.hypot(*np.diff(xy, axis=0).T).sum()) if len(xy) > 1 else 0.0


def layer_name(dataset: Dataset) -> str:
    return dataset.name or os.path.basename(dataset.source_path)


def _companion_mtime(path: str, options: dict):
    """Modification time of a file read together with the data file (a model response, a
    section's coordinate file, the header file of a pulseEKKO line): re-inverting rewrites a
    response, and the misfit must follow; -1.0 for a missing one, None without any, a tuple
    when there are several."""
    times = []
    for key in FILE_OPTIONS:
        companion = (options or {}).get(key)
        if not companion:
            continue
        full = companion if os.path.isabs(companion) else os.path.join(os.path.dirname(path),
                                                                       companion)
        times.append(os.stat(full).st_mtime if os.path.isfile(full) else -1.0)
    if not times:
        return None
    return times[0] if len(times) == 1 else tuple(times)


def _auto_scale(mesh: SectionMesh, d: Dataset) -> ColorScale:
    """Misfit: diverging, symmetric about 0 (98th percentile of |misfit|); readings'
    resistivities: log; models: as before."""
    if mesh.readings is not None:
        v = np.asarray(mesh.point_values, float)
        v = v[np.isfinite(v)]
        if mesh.quantity == "misfit":
            m = float(np.percentile(np.abs(v), 98)) if v.size else 1.0
            m = m if m > 0 else 1.0
            return ColorScale(MISFIT_CMAP, -m, m, False)
        if not mesh.readings.relative:              # IP values: linear, zero and below too
            return ColorScale.auto(v if v.size else np.array([0.0, 1.0]), log=False)
        return ColorScale.auto(v[v > 0] if v.size else np.array([1.0, 10.0]), log=True)
    return ColorScale.auto(mesh.values, log=(d.quantity == "resistivity"))


def _reading_hit(layer: SectionLayer, s: float, z: float) -> dict | None:
    """The reading nearest to (s, z) when the point lies on the pseudosection or close to a
    reading (1.5 x the median distance between readings)."""
    mesh = layer.mesh
    pts = mesh.vertices
    d2 = (pts[:, 0] - s) ** 2 + (pts[:, 1] - z) ** 2
    i = int(np.argmin(d2))
    tri = mesh.cells[:, :3]
    edges = np.hypot(*(pts[tri[:, 0]] - pts[tri[:, 1]]).T)
    near = np.sqrt(d2[i]) <= 1.5 * float(np.median(edges)) if len(edges) else False
    if not near and not np.isfinite(mesh.value_at(s, z)):
        return None
    r = mesh.readings
    value = float(mesh.point_values[i])
    if not np.isfinite(value):
        return None
    mis = r.misfit()
    d = layer.dataset
    return {"name": layer_name(d), "value": value, "unit": mesh.unit, "version": d.version,
            "quantity": mesh.quantity, "dataset_id": d.id, "s": float(s), "z": float(z),
            "reading": {k: float(np.asarray(getattr(r, k))[i]) for k in
                        ("a", "b", "m", "n", "measured", "calculated")}
            | {"misfit": float(mis[i]), "unit": r.unit,
               "error": None if r.error is None else float(r.error[i])}}


def _trace_hit(layer: SectionLayer, s: float, z: float) -> dict | None:
    """The sample of ``layer``'s trace section under (s, z), as an identify dict."""
    hit = layer.traces.hit(s, z)
    if hit is None or not np.isfinite(hit["amplitude"]):
        return None
    d, sec = layer.dataset, layer.traces.section
    number = hit["number"] if hit["number"] is not None else hit["trace"] + 1
    trace = {"number": int(number), "time": hit["time"], "depth": hit["depth"]}
    if is_radar_kind(d.kind):                   # read in ns after time zero, below the ground
        trace.update(radar=True, time_zero=layer.traces.time_zero,
                     ground=(d.reader_options or {}).get("zero") not in ("datum", "datum_ground"))
    return {"name": layer_name(d), "value": hit["amplitude"], "unit": sec.unit,
            "version": d.version, "quantity": sec.quantity, "dataset_id": d.id,
            "s": float(s), "z": float(z), "trace": trace}


def identify_layers(layers: list[SectionLayer], s: float, z: float) -> list[dict]:
    """Values under (s, z), topmost (last drawn) layer first. Hidden layers, layers
    with errors and cells without a value are skipped. A trace section's hit also gives
    ``"trace"``: its number, the sample's two-way time (s, as the file counts it; None for a
    depth section) and its depth below time zero (m); a radargram's also ``radar`` (True),
    its ``time_zero`` (s) and ``ground`` (hung on the ground, not at a datum)."""
    out = []
    for layer in reversed(layers):
        if not layer.style.visible or layer.error is not None:
            continue
        if layer.traces is not None:
            hit = _trace_hit(layer, s, z)
            if hit is not None:
                out.append(hit)
            continue
        if layer.mesh is None:
            continue
        if layer.mesh.readings is not None:
            hit = _reading_hit(layer, s, z)
            if hit is not None:
                out.append(hit)
            continue
        value = layer.mesh.value_at(s, z)
        if not np.isfinite(value):
            continue
        d = layer.dataset
        out.append({"name": layer_name(d), "value": value, "unit": d.unit, "version": d.version,
                    "quantity": d.quantity, "dataset_id": d.id, "s": float(s), "z": float(z)})
    return out


def cell_path_groups(mesh: SectionMesh, scale: ColorScale,
                     alpha: np.ndarray | None = None) -> list[tuple[np.ndarray, np.ndarray]]:
    """Cells grouped by colour as ``[(rgba uint8 (4,), PATH_ELEMENT array), ...]``.

    Each cell becomes a closed ring of 5 path elements (MoveTo + 4 LineTo), so a group's
    array serialises straight into one QPainterPath. Transparent (nan) cells are dropped.
    Fully vectorised: the only Python loop is over the (<= ~256) distinct colours."""
    rgba = scale.rgba(mesh.values)
    if alpha is not None:                       # coverage fade: per-cell alpha factor
        rgba[:, 3] = (rgba[:, 3] * np.asarray(alpha, float)).astype(np.uint8)
    keep = rgba[:, 3] > 0
    if not keep.any():
        return []
    rgba = rgba[keep]
    cells = mesh.cells[keep]
    cells = np.where(cells >= 0, cells, cells[:, :1])
    pts = mesh.vertices[cells[:, _RING]]                        # (k, 5, 2)
    elems = np.empty(pts.shape[:2], PATH_ELEMENT)
    elems["t"] = _RING_TYPES
    elems["x"] = pts[..., 0]
    elems["y"] = pts[..., 1]
    packed = rgba.astype(np.uint64) @ np.array([1 << 24, 1 << 16, 1 << 8, 1], dtype=np.uint64)
    colours, inverse = np.unique(packed, return_inverse=True)
    inverse = inverse.ravel()
    elems = elems[np.argsort(inverse, kind="stable")]
    splits = np.cumsum(np.bincount(inverse, minlength=len(colours)))[:-1]
    rgba_u = ((colours[:, None] >> np.array([24, 16, 8, 0], dtype=np.uint64)) & 255).astype(np.uint8)
    return [(c, g.reshape(-1)) for c, g in zip(rgba_u, np.split(elems, splits))]


class _Plain(ValueError):
    """A message for the user that already names its next step: shown as it is, after the
    file's name."""


@dataclass(frozen=True)
class _Failed:
    """A dataset that could not be read or placed: the message its layer shows.
    ``transient``: an OSError (e.g. a file another program holds for a moment), so the
    build that holds it is not kept (the next build reads the file again). A missing file
    is not: the build key changes when it appears."""
    message: str
    transient: bool = False
    #: the optional library whose absence is the message (``SectionLayer.missing_library``)
    missing: str | None = None


@dataclass
class _Built:
    """A profile's placement and surface, kept while ``key`` (``_inputs_key``) still
    matches the store; each is worked out when first needed. ``profile``, ``sets`` and
    ``datasets`` are the copies last read from the store (same content as ``key``)."""
    key: tuple
    profile: Profile | None = None
    sets: list = field(default_factory=list)
    datasets: list = field(default_factory=list)
    placed: dict | None = None
    surface: Surface | None = None
    has_surface: bool = False
    #: the soundings fills placed (as ``placed``), worked out after the surface
    fills: dict | None = None

    def transient(self) -> bool:
        """True when a dataset failed in a way that may pass (see ``_Failed``)."""
        return self.placed is not None and any(
            isinstance(v, _Failed) and v.transient for v in self.placed.values())


def _number_or_nan(v) -> float:
    """``v`` as a float; NaN when it is missing or not a number."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def _reserved(provenance: dict) -> int:
    """How many leading samples of every trace are not data, as the reader recorded
    (``reserved_samples``: GSSI's scan counter and marks); 0 when it says nothing."""
    n = (provenance or {}).get("reserved_samples")
    return int(n) if isinstance(n, (int, float)) and not isinstance(n, bool) and n > 0 else 0


def _transient(exc: BaseException) -> bool:
    return isinstance(exc, OSError) and not isinstance(exc, FileNotFoundError)


def _array_key(a) -> bytes | None:
    return None if a is None else np.ascontiguousarray(a).tobytes()


@dataclass
class _LayoutSources:
    """A profile's layout and the datasets it came from: the readings dataset that gave
    ``readings_x`` and the model that gave the guess, with that model's upper file x."""
    layout: ProfileLayout
    readings: Dataset | None = None
    model: Dataset | None = None
    model_x_max: float | None = None


def _coverage(sets: list[StationSet], electrodes: Electrodes | None
              ) -> tuple[float, float] | None:
    """Station coverage; for derived electrodes their span, None when they are guessed."""
    if sets:
        return station_coverage(sets)
    if electrodes is None or electrodes.kind == "guessed":
        return None
    s = np.asarray(electrodes.chainage, dtype=float)
    s = s[np.isfinite(s)]
    return (float(s.min()), float(s.max())) if s.size else None


def matching_profiles(profiles: list[Profile], xy: np.ndarray,
                      tol: float = 1.0) -> list[tuple[float, Profile, bool]]:
    """``[(error, profile, reversed), ...]``, best first, of the profiles whose end points
    and length match the polyline ``xy`` within ``tol`` (either direction)."""
    xy = np.asarray(xy, dtype=float)[:, :2]
    if len(xy) < 2:
        return []
    length = _polyline_length(xy)
    out = []
    for p in profiles:
        pxy = np.asarray(p.xy, dtype=float)
        if len(pxy) < 2 or abs(_polyline_length(pxy) - length) > tol:
            continue
        best = None
        for rev, (a, b) in ((False, (pxy[0], pxy[-1])), (True, (pxy[-1], pxy[0]))):
            err = max(np.hypot(*(xy[0] - a)), np.hypot(*(xy[-1] - b)))
            if err <= tol and (best is None or err < best[0]):
                best = (float(err), p, rev)
        if best is not None:
            out.append(best)
    out.sort(key=lambda m: m[0])                # stable: (name, id) order on ties
    return out


def _valued_cells(mesh: SectionMesh) -> SectionMesh:
    """``mesh`` with only its cells that have a value (``mesh`` itself when all have)."""
    keep = np.isfinite(mesh.values)
    if keep.all() or not keep.any():
        return mesh
    return replace(mesh, cells=mesh.cells[keep], values=mesh.values[keep],
                   coverage=None if mesh.coverage is None else mesh.coverage[keep])


def _largest_difference(stations, dem) -> float | None:
    """The largest |station height - DEM| over the stations (s, z), the DEM taken as the
    section's station marks take it (``context_render.dem_at``: none off the DEM or next to
    a gap); None without a station on the DEM."""
    if dem is None:
        return None
    from .context_render import dem_at
    s, z = (np.asarray(a, float) for a in stations)
    with np.errstate(invalid="ignore"):
        off = np.abs(z - dem_at(dem, s))
    off = off[np.isfinite(off)]
    return float(off.max()) if len(off) else None


def _may_have_top(d: Dataset) -> bool:
    """Whether ``d`` can be a model with a top edge (``_first_top``): a trace section and a
    fill between soundings never are."""
    return not (is_trace_kind(d.kind) or is_fill_kind(d.kind))


def _first_top(datasets: list[Dataset], placed: dict, z_kind: str
               ) -> tuple[np.ndarray, np.ndarray] | None:
    """Top edge ``(s, z)`` of the first model of ``z_kind`` placed in ``placed``
    (``SectionDataProvider._placed``); None when there is none. A dataset that could not be
    read, a readings dataset, a trace section and a mesh without a usable top are skipped.
    Only cells with a value count: exports fill their rectangle above the terrain with
    -9999, and those empty cells are no ground."""
    for d in datasets:
        item = placed.get(d.id)
        if (not isinstance(item, tuple) or item[1] != z_kind
                or not isinstance(item[0], SectionMesh) or item[0].readings is not None):
            continue
        try:
            s, z = _valued_cells(item[0]).top_edge()
        except Exception:                       # an odd mesh just gives no surface  # nosec B112
            continue
        if len(s) >= 2:
            return s, z
    return None


#: the format of the pick ways kept in the cache folder (``track_ways.npz``, see
#: ``SectionDataProvider._pick_way``); a file of another format is not used. It MUST be raised
#: whenever what that file holds changes or a channel's way is found differently
#: (``core.channel_place.ChannelTrack``, ``own_positions``)
TRACKS_FORMAT = 1


def cache_folder(store) -> Path:
    """Where the models read for ``store`` are remembered: ``<store stem>_cache`` beside it."""
    path = Path(store.path)
    return path.with_name(path.stem + "_cache")


def _cache_file(store, dataset_id: str, key: tuple) -> Path:
    digest = hashlib.sha1(repr(key).encode("utf-8", "replace"), usedforsecurity=False).hexdigest()[:12]
    return cache_folder(store) / f"{dataset_id}-{digest}.npz"


def _source_path(store, d: Dataset) -> str:
    """``SectionDataProvider.source_path`` (any thread: only the store's path is used)."""
    if os.path.isabs(d.source_path):
        return d.source_path
    return os.path.normpath(os.path.join(str(store.path.parent), d.source_path))


def _read_key(store, d: Dataset, profile: Profile | None) -> tuple[str, tuple]:
    """(the file, the key of its remembered read) of ``d`` as ``SectionDataProvider._job``
    reads it; any thread (only the store's path and CRS are used, and the file is looked
    at). Raises FileNotFoundError / ValueError / OSError."""
    if is_fill_kind(d.kind):
        raise ValueError("a soundings fill has no file to read")
    path = _source_path(store, d)
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    on_map = is_map_dataset(d)
    if on_map and profile is None:
        raise ValueError("a file with map coordinates needs its profile line")
    line = (np.asarray(profile.xy, float).tobytes(), store.crs_authid) if on_map else None
    st = os.stat(path)
    read_part = {k: v for k, v in d.reader_options.items() if k not in HANG_KEYS}
    # the file as the dataset names it (a path relative to the project stays relative):
    # a project folder moved or copied as a whole finds its remembered reads; the size
    # and modification time tell a changed file, READ_FORMAT a changed reader
    key = (READ_FORMAT, d.id, st.st_mtime, st.st_size, json.dumps(read_part, sort_keys=True),
           d.source_path, d.reader, _companion_mtime(path, d.reader_options), line)
    return path, key


def current_read_file(store, d: Dataset, profile: Profile | None) -> Path | None:
    """The file of ``d``'s remembered read as the current code names it (whether it exists
    or not); None when ``d`` has no file to read now (a fill, a file not found). Any
    thread (``core.cache_files`` tells a current read from one left over with it)."""
    try:
        _path, key = _read_key(store, d, profile)
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return _cache_file(store, d.id, key)


def _forget_others(kept: Path, dataset_id: str) -> None:
    """Delete the dataset's remembered reads other than ``kept`` (an older file or line)."""
    try:
        for old in kept.parent.glob(f"{dataset_id}-*.npz"):
            if old != kept and old.stem.count("-") == kept.stem.count("-"):
                old.unlink(missing_ok=True)
    except OSError:
        pass


def _forget_files(store, dataset_id: str) -> None:
    """Delete everything remembered for ``dataset_id`` in the cache folder: its reads
    (``<id>-<digest>.npz``) and its picture levels (``<id>.<digest>.levels.npz``). A folder
    that cannot be read or written is left as it is."""
    try:
        folder = cache_folder(store)
        for old in folder.glob(f"{dataset_id}-*.npz"):
            if "-" not in old.stem[len(dataset_id) + 1:]:
                old.unlink(missing_ok=True)
        for old in folder.glob(f"{dataset_id}.*.levels.npz"):
            if "." not in old.name[len(dataset_id) + 1:-len(".levels.npz")]:
                old.unlink(missing_ok=True)
    except (OSError, TypeError, ValueError, AttributeError):
        pass


@dataclass
class ReadJob:
    """One model read, prepared on the main thread so that any thread can run it."""
    dataset_id: str
    name: str
    profile_name: str
    path: str
    reader: str | None
    options: dict
    key: tuple
    cache_file: Path
    #: the profile of the dataset ("" when not known): the reads of the profile open in the
    #: section are never let go (``READS_BUDGET``)
    profile_id: str = ""
    #: the dataset's reader options when the radargram is placed by positions of its own:
    #: those are read along with the traces and kept with the read (``ReaderResult.positions``)
    own: dict | None = None


#: the reads kept in memory beyond those of the profile open in the section take together no
#: more than this many bytes; those used longest ago are let go first (read again from the
#: remembered read when needed). Sized for a laptop of 8 to 16 GB: half a gigabyte holds a
#: few hundred radargrams, dozens of models or a large seismic section, so moving between
#: profiles and through dialogs over the whole project rarely reads a file twice, while a
#: project of a thousand radargrams no longer stays in memory as a whole
READS_BUDGET = 512 * 1024 * 1024


def _result_bytes(result) -> int:
    """About what a read result holds in memory: its samples, or its mesh's arrays."""
    total = 0
    traces = getattr(result, "traces", None)
    if traces is not None:
        total += int(traces.amplitudes.nbytes) + int(np.asarray(traces.x).nbytes)
    mesh = getattr(result, "mesh", None)
    if mesh is not None:
        for name in ("vertices", "cells", "values", "coverage"):
            a = getattr(mesh, name, None)
            if isinstance(a, np.ndarray):
                total += int(a.nbytes)
    return total


@dataclass
class RadarRead:
    """A radargram prepared for reading off the main thread (``radar_reads``): ``job`` reads
    it (``run_job``) unless ``result`` already holds the current read; ``dmap`` maps the
    file's distances to distances along the profile (None: they are already those).
    ``error``: why it cannot be read (then ``job`` is None)."""
    dataset: Dataset
    job: ReadJob | None
    result: object = None
    dmap: object = None
    error: str = ""
    #: ``positions(n_traces)``: where each trace was recorded, (n, 2) in the store's CRS, for a
    #: radargram placed by coordinates (None otherwise): the slices use them in place of the
    #: profile's line and the sideways offset
    positions: object = None


def run_job(job: ReadJob) -> readers.ReaderResult:
    """Read ``job`` (any thread): from the remembered read when there is one, else from the
    file, which is then remembered."""
    result = load_result(job.cache_file)
    if result is None:
        result = readers.read(job.path, reader=job.reader, **job.options)
        _keep_positions(job, result)
        if save_result(job.cache_file, result):
            _forget_others(job.cache_file, job.dataset_id)
        return result
    note_use(job.cache_file)                    # for a cache limit: used just now
    if result.positions is None:
        _keep_positions(job, result)
    return result


def _keep_positions(job: ReadJob, result) -> None:
    """For a radargram placed by positions of its own: its positions with the read (the file
    headers were just read: they cost little now and nothing later)."""
    if job.own is not None and result.traces is not None:
        result.positions = kept_positions(job.own, job.path, job.reader,
                                          result.traces.n_traces)


class SectionDataProvider:
    """Assembles the section layers of each profile from a ``ProjectStore``."""

    def __init__(self, store: ProjectStore, styles: dict | None = None,
                 orders: dict | None = None, channels: dict | None = None):
        """``styles``: dataset id -> ``LayerStyle`` kept from before (the project's);
        ``orders``: profile id -> its dataset ids in drawing order, bottom first (the
        project's; see ``ordered``); ``channels``: profile id -> what is kept for its
        array channels (the project's; see ``channel_settings``)."""
        self.store = store
        self._orders: dict[str, list[str]] = {k: list(v) for k, v in (orders or {}).items()}
        #: profile id -> the dataset id of the channel shown (``set_shown_channel``)
        self._channels: dict[str, str] = {}
        #: the profiles whose channels are shown as separate layers
        self._separate: set[str] = set()
        for pid, kept in (channels or {}).items():
            if kept.get("shown"):
                self._channels[pid] = kept["shown"]
            if kept.get("separate"):
                self._separate.add(pid)
        #: called as (profile id, dataset id) after another channel of a profile is shown
        #: (``set_shown_channel``); the dataset id is None when the profile's channels are
        #: shown as separate layers or form a group again (``set_channels_separate``)
        self.on_channel: list[Callable[[str, str | None], None]] = []
        #: called after the interpretation's map and 3D shapes were written anew because a
        #: channel was removed or moved beside the line (the map's layers read them again)
        self.on_interp_rebuilt: list[Callable[[], None]] = []
        #: told by ``notify_interp``: only the interpretation changed (an edit in the panel)
        self.on_interp_change: list[Callable[[], None]] = []
        #: counts the change notices (``notify_changed``, ``notify_redraw``): what is
        #: remembered for stepping through channels holds only while it stands
        self._epoch = 0
        self._held: dict | None = None          # the notices held back inside ``held``
        self._groups: dict[str, tuple] = {}     # profile id -> (epoch, channels, datasets)
        self._numbers: dict[str, tuple] = {}    # dataset id -> (file, its swath, its number)
        #: dataset id -> what its file said about its place in an array, to keep with the
        #: dataset (``_keep_array_places``)
        self._unkept: dict[str, dict] = {}
        self._drawn: tuple | None = None        # the panel's last snapshot (``snapshot_for``)
        self._tracks: dict[str, tuple] = {}     # dataset id -> (read key, ``ChannelTrack``)
        #: dataset id -> (what it was made of, its way or None): where a radargram with
        #: coordinates of its own ran, from those alone, for a click on the map (``_pick_way``)
        self._pick_ways: dict[str, tuple] = {}
        #: dataset id -> (what it was made of, (xmin, ymin, xmax, ymax)): where the traces of
        #: a radargram with coordinates of its own lie on the map, kept in the cache folder
        #: so that a click on the map need not read every file (``channel_at``)
        self._extents: dict[str, tuple] | None = None
        self._extents_new = False
        #: dataset id -> (key text, (s, xy), box): the pick ways (``_pick_way``) kept in the
        #: cache folder, so that a click on the map in the next session reads no file
        self._ways: dict[str, tuple] | None = None
        self._ways_new = False
        self._stepped: set[str] = set()         # profiles whose channel changed since it
        self.on_change: list[Callable[[], None]] = []
        #: called after the user changed a style (to keep the styles in the project)
        self.on_style: list[Callable[[], None]] = []
        #: forget the remembered strips from web layers and fetch them again; None: the
        #: context has no web layers to refresh (``has_web_layers`` says whether it has now)
        self.refresh_web_layers: Callable[[], None] | None = None
        #: when set, ties never wait for a crossing profile's models: one not read yet is
        #: tied without columns and its id passed here (to read it in the background)
        self.on_unread_ties: Callable[[list], None] | None = None
        #: finish the context fetches still running (web strips) and say whether any were:
        #: a plate waits for them, the panel does not
        self.finish_context_fetches: Callable[[], bool] | None = None
        self.has_web_layers: Callable[[], bool] | None = None
        self.on_data_change: list[Callable[[], None]] = []   # notify_changed only
        #: profile shown in the section panel; wins when several profiles share a curve.
        #: Set and read on the main thread only (snapshots stay plain data).
        self.active_profile_id: str | None = None
        #: profiles -> {profile id: ``borehole_key`` of each borehole near it (None without
        #: an id)}, read from the borehole layers alone (``ContextGatherer.borehole_keys``);
        #: None: the whole context is gathered instead
        self.borehole_source: Callable[[list], dict] | None = None
        #: the same for soundings, from the point layers alone (``sounding_keys``)
        self.sounding_source: Callable[[list], dict] | None = None
        #: (profiles, point layer id) -> {profile id: ids of the layer's soundings its
        #: section shows, before hiding} (``ContextGatherer.shown_sounding_ids``)
        self.shown_soundings_source: Callable[[list, str], dict] | None = None
        #: the ids of the layers the last context gather skipped (``ContextGatherer.skipped``)
        self.skipped_layers: Callable[[], set] | None = None
        #: the ids of the project's layers a profile may take heights from: the elevation
        #: model, the soundings with elevations and their layer tables (``height_layer_ids``)
        self.height_layers: Callable[[], list] | None = None
        self._styles: dict[str, LayerStyle] = dict(styles or {})
        self._failed: set[tuple] = set()        # (dataset id, key) of failed background reads
        self._shown_meshes: dict = {}      # (dataset, read, shown) -> (read mesh, shown mesh)
        self._readings_seen: set[str] = set()
        #: dataset id -> (read key, read result), the one used last at the end; those of
        #: profiles not open in the section within ``READS_BUDGET`` (``_trim_reads``)
        self._cache: OrderedDict[str, tuple[tuple, readers.ReaderResult]] = OrderedDict()
        self._read_of: dict[str, str] = {}      # dataset id -> its profile id, of those read
        #: the colour limits of the swaths of profiles not open in the section (their
        #: channels are not kept), by what they are worked out from (``_settle_clip``)
        self._swath_clips: OrderedDict = OrderedDict()
        self._guesses: dict[str, tuple] = {}   # dataset -> (read result, z_kind, guess)
        self._gathered = GatheredContext()
        self._ties: dict[str, tuple[float, list[Tie]]] = {}     # id -> (near_miss, ties)
        self._builds: dict[str, _Built] = {}    # profile id -> its placement and surface
        #: profile id -> what ``_build_inputs`` read from the store and worked out from it
        self._build_reads: dict[str, tuple] = {}
        #: profile id -> whether a sounding near it has an elevation of its own, from the
        #: point layers alone (``sounding_source``); dropped with the gathered context
        self._elevated: dict[str, bool] = {}
        #: without a true crossing, profiles closer than this (metres) still tie
        self.near_miss: float = 10.0
        #: profile id -> last ``context_source`` error ("Type: message"); cleared on success
        self.context_errors: dict[str, str] = self._gathered.errors
        #: called as (profile_id, message) when ``context_source`` raises
        self.on_context_error: Callable[[str, str], None] | None = None
        #: interpretation version shown on the section; None = the current one
        self.interp_version_id: str | None = None
        #: draw the profiles' field notes (the section's "Show Field Notes" switch)
        self.show_field_notes: bool = True
        #: frozen version drawn faintly behind the shown one; None = no comparison
        self.interp_compare_version_id: str | None = None
        #: returns the derived interpretation layers (name -> layer) whose styles are used
        self.interp_layers: Callable[[], dict] | None = None
        #: profile id -> {piece id: why} of its pieces the panel leaves out as last drawn,
        #: switched off in QGIS's Layers panel (``SectionSnapshot.interp_hidden``)
        self._interp_hidden: dict[str, dict] = {}
        #: called as (profile id) when what of a profile's interpretation is left out changed
        self.on_interp_hidden: list[Callable[[str], None]] = []
        #: told when only the Layers panel's ticks of the interpretation layers changed: the
        #: section draws the interpretation again, nothing else follows
        self.on_interp_shown: list[Callable[[], None]] = []
        #: note id -> NoteLook from the field-note layers (main thread); None: default look
        self.note_looks: Callable[[], dict] | None = None
        #: whether a layer is in the project (a fill's soundings); None: taken as there
        self.layer_exists: Callable[[str], bool] | None = None

    @property
    def context_source(self) -> Callable[[Profile], ContextItems] | None:
        """Gathers a profile's context in forward chainage; called on the main thread.
        Setting it drops the cached context and its errors."""
        return self._gathered.source

    @context_source.setter
    def context_source(self, source: Callable[[Profile], ContextItems] | None) -> None:
        self._epoch += 1                        # a change: what was answered may differ
        self._gathered.source = source
        self._gathered.clear()
        self._gathered.errors.clear()
        self._ties.clear()
        self._builds.clear()                    # a surface may come from the DEM or soundings
        self._elevated.clear()

    @contextmanager
    def held(self):
        """Many changes as one: the change notices asked for inside (``notify_changed``,
        ``notify_redraw``) are told once when the block ends, and the interpretation's map
        and 3D shapes are written anew once (``rebuild_interpretation``). What is remembered
        is still dropped at each change, so everything read inside is fresh. Nested blocks
        are one block. Main thread only."""
        if self._held is not None:
            yield
            return
        held = self._held = {"changed": False, "redraw": False, "ties": False,
                             "rebuild": []}
        try:
            yield
        finally:
            self._held = None
            for version in dict.fromkeys(held["rebuild"]):
                self.rebuild_interpretation(version)
            if held["changed"]:
                self.notify_changed()
            elif held["redraw"]:
                self.notify_redraw(held["ties"])

    def notify_changed(self) -> None:
        """Store, styles or context layers changed: drop the cached context, ties, placements
        and surfaces (they depend on all three, and on the topography choice), then tell
        the listeners."""
        self._epoch += 1
        self._gathered.clear()
        self._ties.clear()
        self._builds.clear()
        self._elevated.clear()
        if self._held is not None:
            self._held["changed"] = True
            return
        for callback in list(self.on_change):
            callback()
        for callback in list(self.on_data_change):
            callback()

    def notify_strips(self) -> None:
        """Strips from web layers arrived: they are part of the gathered context, which is
        dropped and drawn again (``notify_redraw``); nothing else depends on them."""
        self._gathered.clear()
        self.notify_redraw()

    def notify_interp(self) -> None:
        """Only the interpretation changed (pieces or their features): the next snapshot
        reads it afresh, and only the listeners that draw it are told (``on_interp_change``:
        the section, the 3D pictures), not those of ``on_change`` (ties, boreholes, the
        map's track, the profile list), which nothing of it changes. Inside ``held``: one
        ``notify_redraw`` when the block ends."""
        self._epoch += 1
        if self._held is not None:
            self._held["redraw"] = True
            return
        for callback in list(self.on_interp_change):
            callback()

    def notify_interp_shown(self) -> None:
        """An interpretation layer, a group above it or one of its legend entries was ticked
        or unticked in QGIS's Layers panel: only the section draws the interpretation again
        (``on_interp_shown``); a view state, nothing stored changes."""
        self._epoch += 1
        for callback in list(self.on_interp_shown):
            callback()

    def hidden_pieces(self, profile_id: str | None) -> dict:
        """piece id -> why, of ``profile_id``'s pieces the section leaves out as last drawn
        (switched off in QGIS's Layers panel)."""
        return dict(self._interp_hidden.get(profile_id, {}))

    def _note_hidden(self, profile_id: str, hidden: dict) -> None:
        if self._interp_hidden.get(profile_id, {}) == hidden:
            return
        self._interp_hidden[profile_id] = hidden
        for callback in list(self.on_interp_hidden):
            callback(profile_id)

    def set_borehole_views(self, views: dict) -> None:
        """Only the boreholes' look changed (the viewer): patch the cached context and
        redraw, without gathering every profile again."""
        self._gathered.set_borehole_views(views)
        self.notify_redraw()

    def set_sounding_views(self, views: dict, redraw: bool = True) -> None:
        """Only the soundings' look changed (the viewer's column, opacity, layer text or a
        curve ticked onto the section): patch the cached context and (``redraw``) redraw."""
        self._gathered.set_sounding_views(views)
        if redraw:
            self.notify_redraw()

    def notify_redraw(self, ties: bool = False) -> None:
        """Only what is drawn changed (a style, the interpretation): keep the gathered
        context (DEM, boreholes, crossings), drop the ties only when ``ties`` (they depend
        on visible layers), then tell the listeners."""
        self._epoch += 1
        if ties:
            self._ties.clear()
        if self._held is not None:
            self._held["redraw"] = True
            self._held["ties"] = self._held["ties"] or ties
            return
        for callback in list(self.on_change):
            callback()

    # -- profiles --------------------------------------------------------------------------
    def match_curve(self, xy: np.ndarray, tol: float = 1.0) -> tuple[Profile, bool] | None:
        """(profile, reversed) whose end points and length match ``xy`` within ``tol``.
        When several profiles match (e.g. two profiles on the same line), the active
        profile wins; otherwise the closest match."""
        if self.active_profile_id is not None:  # the usual case: the open profile, read alone
            here = self._profile(self.active_profile_id)
            hit = matching_profiles([here], xy, tol) if here is not None else []
            if hit:
                return hit[0][1], hit[0][2]
        matches = matching_profiles(self.store.profiles(), xy, tol)
        if not matches:
            return None
        active = [m for m in matches if m[1].id == self.active_profile_id]
        _err, profile, rev = (active or matches)[0]
        return profile, rev

    def profile_for_curve(self, xy: np.ndarray, tol: float = 1.0) -> Profile | None:
        match = self.match_curve(xy, tol)
        return None if match is None else match[0]

    # -- styles ----------------------------------------------------------------------------
    def style(self, dataset_id: str) -> LayerStyle:
        return self._styles.setdefault(dataset_id, LayerStyle())

    def styles(self) -> dict[str, LayerStyle]:
        """dataset id -> style, of the models drawn or styled so far (a copy)."""
        return dict(self._styles)

    def set_style(self, dataset_id: str, style: LayerStyle) -> None:
        self.set_styles({dataset_id: style})

    def set_styles(self, styles: dict[str, LayerStyle]) -> None:
        """Several models' styles at once: one redraw."""
        self._styles.update(styles)
        self.notify_redraw(ties=True)
        self._told_style()

    def _told_style(self) -> None:
        for callback in list(self.on_style):
            callback()

    # -- the drawing order of a profile's layers ----------------------------------------------
    def layer_orders(self) -> dict[str, list[str]]:
        """profile id -> dataset ids in the drawing order the user set, bottom first (a
        copy)."""
        return {k: list(v) for k, v in self._orders.items()}

    def set_layer_order(self, profile_id: str, dataset_ids: list[str]) -> None:
        """Draw ``profile_id``'s layers in this order (bottom first), wherever they are
        drawn; kept like a style. The ties are dropped: their strip shows the top model."""
        self._orders[profile_id] = list(dataset_ids)
        self.notify_redraw(ties=True)
        self._told_style()

    def ordered(self, profile_id: str, datasets: list[Dataset]) -> list[Dataset]:
        """``datasets`` in the profile's drawing order, bottom first: those in the stored
        order as it says (ids no longer in the profile ignored), then the others on top in
        the order they were added."""
        order = self._orders.get(profile_id)
        if not order:
            return list(datasets)
        by_id = {d.id: d for d in datasets}
        listed = [by_id[i] for i in dict.fromkeys(order) if i in by_id]
        seen = {d.id for d in listed}
        return listed + [d for d in datasets if d.id not in seen]

    # -- the channels of an array radar on a profile ---------------------------------------------
    def _channel_info(self, profile_id: str, datasets: list[Dataset] | None = None,
                      keep: bool = True) -> tuple:
        """(the profile's channels as a ``ChannelGroup`` or None, its datasets by id), whether
        they are shown as one row or as separate layers. Read from the store (or taken from
        ``datasets``, the store's) once per change notice. What the files said about their
        place in the array for the first time is kept with their datasets (``keep``; a
        caller that asks about many profiles keeps them once at its end)."""
        kept = self._groups.get(profile_id)
        if datasets is None and kept is not None and kept[0] == self._epoch:
            return kept[1], kept[2]
        if datasets is None:
            datasets = self.store.datasets(profile_id)
        shown = self._channels.get(profile_id)
        radar = [d for d in datasets if is_radar_kind(d.kind)]
        group = None
        # only the files of a profile with radargrams beside its line are asked
        if len(radar) > 1 and any(lateral_offset(d.reader_options) for d in radar):
            places = {d.id: self._array_place(d) for d in radar}
            group = group_of(datasets, shown, {i: p[1] for i, p in places.items()},
                             {i: p[0] for i, p in places.items()})
        by_id = {d.id: d for d in datasets}
        self._groups[profile_id] = (self._epoch, group, by_id)
        if keep:
            self._keep_array_places()
        return group, by_id

    def _array_place(self, d: Dataset) -> tuple:
        """(the pass ``d``'s file says it is a channel of, its channel number there): what
        ``radar_info.array_place`` reads from the file (an IDS file's header, the end of an
        ImpulseRadar file's name, a pulseEKKO array's trace headers). The pass is "" for a
        file that is no channel of an array and None when that is not known (the file is
        not there or cannot be read, and nothing was kept); the number is 0 when the file
        states none or it is not known.

        What a file says is kept with its dataset the first time it is read (provenance
        ``array_place``, written by ``_keep_array_places``), so the order of a swath's
        channels does not depend on whether a file can be read just now; a dataset from
        before this was kept is asked once, when its file is there."""
        said = (d.provenance or {}).get(ARRAY_PLACE)
        if isinstance(said, dict):
            try:
                return str(said.get("swath") or ""), max(int(said.get("channel") or 0), 0)
            except (TypeError, ValueError):
                pass
        if not has_array_place(d.reader):
            return "", 0                        # a format that never states one
        path = self.source_path(d) if d.source_path else ""
        kept = self._numbers.get(d.id)
        if kept is not None and kept[0] == path:
            return kept[1], kept[2]
        if not path or not os.path.exists(path):
            return None, 0
        try:
            place = array_place(d.reader, radar_source(path, d.reader_options),
                                strict=True)
        except Exception:                       # the file cannot be read: not known
            return None, 0
        swath = "" if place is None else place.group
        number = 0 if place is None else max(int(place.channel), 0)
        self._numbers[d.id] = (path, swath, number)
        self._unkept[d.id] = {ARRAY_PLACE: {"swath": swath, "channel": number}}
        return swath, number

    def _keep_array_places(self) -> None:
        """Write what files said about their place in an array for the first time into
        their datasets' provenance (one write for all; main thread only). A store that
        cannot be written keeps them for this session."""
        if not self._unkept or threading.current_thread() is not threading.main_thread():
            return
        facts, self._unkept = self._unkept, {}
        try:
            self.store.remember_facts(facts)
        except Exception:                       # noqa: BLE001 - a read-only project file  # nosec B110
            pass

    def _unread_channels(self, profile_id: str, group: ChannelGroup | None = None) -> set[str]:
        """The dataset ids of the channels of ``profile_id``'s array radar that are neither
        read nor placed for it: all but the one shown while they are one row and the profile
        is not open in the section (``active_profile_id``). Their samples are not needed:
        the section, a plate or the 3D view draws the shown channel alone, and the clip the
        channels share is worked out once and remembered (``_settle_clip``). Opening the
        profile reads them all, so that stepping through them is quick."""
        if profile_id == self.active_profile_id or profile_id in self._separate:
            return set()
        if group is None:
            group = self._channel_info(profile_id)[0]
        if group is None:
            return set()
        shown = group.current.dataset_id
        return {c.dataset_id for c in group.channels if c.dataset_id != shown}

    def channels(self, profile_id: str) -> ChannelGroup | None:
        """The channels of an array radar on ``profile_id`` (``core.channel_group``), in the
        order of the channel numbers their files state (from the left of the line to the
        right where they state none), with the one shown; also while they are shown as
        separate layers. None when the profile's radargrams form no group."""
        return self._channel_info(profile_id)[0]

    def channel_group(self, profile_id: str) -> ChannelGroup | None:
        """``channels`` while they are shown as one layer, one channel at a time; None while
        they are separate layers (and when there is no group)."""
        return None if profile_id in self._separate else self.channels(profile_id)

    def shown_channel(self, profile_id: str) -> Channel | None:
        """The channel of ``profile_id`` the section shows (its ``dataset_id`` and its
        ``offset`` beside the line in m, positive to the left of the line's direction); None
        for a profile without a channel group, and while its channels are separate layers.
        ``on_channel`` tells when it changes."""
        group = self.channel_group(profile_id)
        return None if group is None else group.current

    def channels_separate(self, profile_id: str) -> bool:
        """Whether ``profile_id``'s channels are shown as separate layers."""
        return profile_id in self._separate

    def channel_settings(self) -> dict[str, dict]:
        """profile id -> {"shown": the dataset id of the channel shown, "separate": True when
        the channels are separate layers}, each only when set: what the project keeps."""
        out: dict[str, dict] = {pid: {"shown": did} for pid, did in self._channels.items()}
        for pid in self._separate:
            out.setdefault(pid, {})["separate"] = True
        return out

    def _member_style(self, group: ChannelGroup, datasets: dict, d: Dataset,
                      look: LayerStyle | None = None, shown_id: str | None = None) -> LayerStyle:
        """How ``d``, a channel of ``group``, is drawn: the group has one look, that of the
        channel shown (``look``: another one), and only the channel shown (``shown_id``:
        another one) is drawn. A channel of another known antenna frequency gets the
        frequency-bound options scaled to its antenna, as Apply Style to All does."""
        from .style_store import antenna_ratio, applied
        current = group.current.dataset_id
        own = self.style(current)
        look = own if look is None else look
        shown_id = current if shown_id is None else shown_id
        if d.id == current and look is own and shown_id == current:
            return own                          # the object kept: its first look is set in it
        style = applied(look, look, antenna_ratio(datasets[current], d))
        return replace(style, visible=bool(look.visible) and d.id == shown_id)

    def drawn_style(self, d: Dataset) -> LayerStyle:
        """The style ``d`` is drawn with in the section: its own, or for a channel of a
        group the group's look (hidden unless it is the channel shown)."""
        group, datasets = self._channel_info(d.profile_id)
        if group is None or d.profile_id in self._separate or d.id not in datasets \
                or group.index_of(d.id) is None:
            return self.style(d.id)
        return self._member_style(group, datasets, d)

    def set_group_style(self, profile_id: str, style: LayerStyle) -> None:
        """Give the channel group of ``profile_id`` this look (the style of the channel
        shown, with whether the group is shown and its opacity): every channel takes it, the
        others hidden. One redraw."""
        group, datasets = self._channel_info(profile_id)
        if group is None:
            return
        self.set_styles({c.dataset_id: self._member_style(group, datasets,
                                                          datasets[c.dataset_id], style)
                         for c in group.channels})

    def set_shown_channel(self, profile_id: str, dataset_id: str) -> bool:
        """Show another channel of ``profile_id``'s group: it takes the group's look and is
        the only one drawn. Only styles change (and which channel is remembered), nothing in
        the store. The listeners of ``on_channel`` are told, not those of ``on_change``: the
        section panel draws the channel from what it last drew (``snapshot_for``). False
        when there is nothing to do (no group, not one of its channels, shown already)."""
        group, datasets = self._channel_info(profile_id)
        if group is None or profile_id in self._separate or \
                group.index_of(dataset_id) is None or group.current.dataset_id == dataset_id:
            return False
        look = self.style(group.current.dataset_id)
        styles = {c.dataset_id: self._member_style(group, datasets, datasets[c.dataset_id],
                                                   look, dataset_id)
                  for c in group.channels}
        self._styles.update(styles)
        self._channels[profile_id] = dataset_id
        self._groups[profile_id] = (self._epoch, group.showing(dataset_id), datasets)
        self._stepped.add(profile_id)
        self._told_style()
        for callback in list(self.on_channel):
            callback(profile_id, dataset_id)
        return True

    def set_shown_channels(self, wanted: dict[str, str]) -> list[str]:
        """``set_shown_channel`` for many profiles at once (profile id -> the dataset id of
        the channel to show): what the project keeps is written once at the end. The ids of
        the profiles that show another channel now."""
        done = []
        for profile_id, dataset_id in wanted.items():
            group, datasets = self._channel_info(profile_id, keep=False)
            if group is None or profile_id in self._separate or \
                    group.index_of(dataset_id) is None or \
                    group.current.dataset_id == dataset_id:
                continue
            look = self.style(group.current.dataset_id)
            self._styles.update({
                c.dataset_id: self._member_style(group, datasets, datasets[c.dataset_id],
                                                 look, dataset_id) for c in group.channels})
            self._channels[profile_id] = dataset_id
            self._groups[profile_id] = (self._epoch, group.showing(dataset_id), datasets)
            self._stepped.add(profile_id)
            done.append(profile_id)
        self._keep_array_places()
        if done:
            self._told_style()
            for profile_id in done:
                for callback in list(self.on_channel):
                    callback(profile_id, wanted[profile_id])
        return done

    def set_options(self, changes: dict[str, dict]) -> int:
        """Set reader options of many datasets at once (dataset id -> {key: value}, None
        taking a key away; ``ProjectStore.set_options``): one write, one change notice. How
        many datasets changed."""
        done = self.store.set_options(changes)
        if done:
            self.notify_changed()
        return done

    def set_profile_metadata(self, changes: dict[str, dict]) -> int:
        """The same for the metadata of many profiles (profile id -> {key: value})."""
        done = self.store.set_profile_metadata(changes)
        if done:
            self.notify_changed()
        return done

    def step_channel(self, profile_id: str, step: int) -> bool:
        """Show the channel ``step`` places from the shown one (negative: towards the left
        of the line); stops at the first and the last channel of the swath (False)."""
        group = self.channel_group(profile_id)
        target = None if group is None else group.stepped(step)
        return target is not None and self.set_shown_channel(profile_id, target.dataset_id)

    def set_channels_separate(self, profile_id: str, separate: bool) -> None:
        """Show ``profile_id``'s channels as separate layers, each with its own style as it
        is kept (``separate``), or as one layer again, one channel at a time."""
        if (profile_id in self._separate) == bool(separate):
            return
        if separate:
            self._separate.add(profile_id)
        else:
            self._separate.discard(profile_id)
        self.notify_redraw()
        self._told_style()
        for callback in list(self.on_channel):
            callback(profile_id, None)

    def restyle_channels(self, profile_id: str, layers: list) -> None:
        """Give the channels among ``layers`` (the profile's, as ``layers`` made them) the
        styles they are drawn with now, after another channel was shown."""
        group, datasets = self._channel_info(profile_id)
        if group is None or profile_id in self._separate:
            return
        for la in layers:
            if group.index_of(la.dataset.id) is not None and la.dataset.id in datasets:
                la.style = self._member_style(group, datasets, datasets[la.dataset.id])

    # -- the interpretation on the channels of an array radar ------------------------------------
    def drawing_channel(self, profile_id: str) -> str:
        """The dataset id of the channel a piece drawn on ``profile_id`` now belongs to: the
        channel its group shows; with the channels as separate layers the one drawn, when
        exactly one is. "" otherwise (no channels, none or several drawn): the piece then
        belongs to no channel."""
        group = self.channels(profile_id)
        if group is None:
            return ""
        if profile_id not in self._separate:
            return group.current.dataset_id
        drawn = [c.dataset_id for c in group.channels if self.style(c.dataset_id).visible]
        return drawn[0] if len(drawn) == 1 else ""

    def piece_channels(self, profile_id: str, pieces) -> dict[str, str]:
        """piece id -> the dataset id of its channel, for those of ``pieces`` drawn on a
        channel the array radar of ``profile_id`` still has. A piece whose channel was
        removed, or whose profile has no channels any more, is not among them: it counts as
        one without a channel (its record keeps what it says)."""
        if not any(p.channel_dataset for p in pieces):
            return {}
        group = self.channels(profile_id)
        if group is None:
            return {}
        return {p.id: p.channel_dataset for p in pieces
                if p.channel_dataset and group.index_of(p.channel_dataset) is not None}

    def _channel_place(self, d: Dataset, profile: Profile):
        """Where the channel ``d`` ran on the map, by distance along ``profile``
        (``core.channel_place``): the positions of its own traces when the radargram is
        placed by coordinates (kept until its file, options or line change), else the line
        moved sideways by the channel's distance beside it; that also when the positions
        cannot be read."""
        try:
            job = self._job(d, profile)
            own = own_positions(d.reader_options or {}, job.path, d.reader,
                                self.store.crs_authid) if is_map_dataset(d) else None
            if own is not None:
                kept = self._tracks.get(d.id)
                if kept is not None and kept[0] == job.key:
                    return kept[1]
                result = self._read(d, profile)
                section = result.traces
                xy = None if section is None else own(section.n_traces, result.positions)
                if xy is not None:
                    track = ChannelTrack(section.x, xy)
                    self._tracks[d.id] = (job.key, track)
                    self._keep_extent(d, track.xy)
                    return track
        except Exception:                       # noqa: BLE001 - the file is gone or unreadable  # nosec B110
            pass
        return ChannelLine(profile.chainage, lateral_offset(d.reader_options))

    def channel_place(self, profile: Profile, dataset_id: str | None = None):
        """Where the channel ``dataset_id`` of ``profile`` ran on the map
        (``core.channel_place``: its own track, or the line moved sideways); without
        ``dataset_id`` the channel the section shows. None when the profile has no channels,
        ``dataset_id`` is none of them, or no channel is named while they are separate
        layers. Nothing is read from the store for a profile whose channels are known."""
        group, datasets = self._channel_info(profile.id)
        if group is None:
            return None
        if dataset_id is None:
            if profile.id in self._separate:
                return None
            dataset_id = group.current.dataset_id
        if group.index_of(dataset_id) is None or dataset_id not in datasets:
            return None
        return self._channel_place(datasets[dataset_id], profile)

    # -- where the radargrams with coordinates of their own lie ----------------------------------
    @staticmethod
    def _extent_key(d: Dataset) -> str:
        """What the map extent of ``d``'s own trace positions depends on: its file and how
        it is read (not its profile's line, nor its distance beside it)."""
        read_part = {k: v for k, v in (d.reader_options or {}).items() if k not in HANG_KEYS}
        text = repr((d.source_path, d.source_sha1, round(float(d.source_mtime or 0.0), 3),
                     d.reader, json.dumps(read_part, sort_keys=True, default=str)))
        return hashlib.sha1(text.encode("utf-8", "replace"), usedforsecurity=False).hexdigest()[:16]

    def _extents_file(self) -> Path:
        return cache_folder(self.store) / "track_extents.json"

    def _known_extents(self) -> dict:
        if self._extents is None:
            self._extents = {}
            try:
                kept = json.loads(self._extents_file().read_text(encoding="utf-8"))
                for dataset_id, (key, box) in kept.items():
                    if len(box) == 4 and all(np.isfinite(float(v)) for v in box):
                        self._extents[str(dataset_id)] = (str(key), tuple(map(float, box)))
            except (OSError, ValueError, TypeError, AttributeError):
                self._extents = {}              # none kept, or not readable: found again
        return self._extents

    def _keep_extent(self, d: Dataset, xy) -> tuple | None:
        """Remember where the positions ``xy`` of ``d``'s traces lie (their box on the map);
        None when they are no positions."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        xy = xy[np.isfinite(xy).all(axis=1)]
        if not len(xy):
            return None
        box = (float(xy[:, 0].min()), float(xy[:, 1].min()),
               float(xy[:, 0].max()), float(xy[:, 1].max()))
        key = self._extent_key(d)
        if self._known_extents().get(d.id) != (key, box):
            self._known_extents()[d.id] = (key, box)
            self._extents_new = True
        return box

    def _save_extents(self) -> None:
        """Write the extents learnt since the last time into the cache folder (a folder
        that cannot be written: they are found again next session)."""
        if not self._extents_new or self._extents is None:
            return
        self._extents_new = False
        try:
            target = self._extents_file()
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + ".part")
            part.write_text(json.dumps({k: [key, list(box)]
                                        for k, (key, box) in self._extents.items()}),
                            encoding="utf-8")
            part.replace(target)
        except OSError:
            pass

    def _track_extent(self, d: Dataset) -> tuple | None:
        """The box on the map of ``d``'s own trace positions when it is known (from this
        session or the cache folder; ``_pick_way`` finds it from the positions alone); None
        when it is not, and for a radargram not placed by positions of its own."""
        kept = self._known_extents().get(d.id)
        if kept is not None and kept[0] == self._extent_key(d):
            return kept[1]
        return None

    def _ways_file(self) -> Path:
        return cache_folder(self.store) / "track_ways.npz"

    def _known_ways(self) -> dict:
        """dataset id -> (way key text, kept places (s, xy), box) of the pick ways kept in
        the cache folder (``_pick_way``); read once per session."""
        if self._ways is None:
            self._ways = {}
            try:
                with np.load(self._ways_file(), allow_pickle=False) as f:
                    if int(f["format"]) != TRACKS_FORMAT:
                        return self._ways
                    starts, s, xy = f["starts"], f["s"], f["xy"]
                    for i, (dataset_id, key) in enumerate(zip(f["ids"], f["keys"])):
                        a, b = int(starts[i]), int(starts[i + 1])
                        self._ways[str(dataset_id)] = (str(key), (s[a:b], xy[a:b]),
                                                       tuple(map(float, f["boxes"][i])))
            except (OSError, ValueError, KeyError, TypeError, IndexError, EOFError,
                    zipfile.BadZipFile):
                self._ways = {}                 # none kept, or not readable: found again
        return self._ways

    def _keep_way(self, d: Dataset, key: str, way: ChannelTrack, box: tuple | None) -> None:
        """Remember ``d``'s pick way for the next session (``_save_ways``)."""
        if box is None:
            return
        self._known_ways()[d.id] = (key, (way.knots, way.xy), box)
        self._ways_new = True

    def _save_ways(self) -> None:
        """Write the pick ways learnt since the last time into the cache folder (whole or
        not at all; a folder that cannot be written: they are found again next session)."""
        if not self._ways_new or self._ways is None:
            return
        self._ways_new = False
        ids = list(self._ways)
        if not ids:
            return
        parts = [self._ways[k][1] for k in ids]
        starts = np.r_[0, np.cumsum([len(s) for s, _xy in parts])].astype(np.int64)
        try:
            target = self._ways_file()
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + ".part")
            with open(part, "wb") as f:
                np.savez(f, format=np.int64(TRACKS_FORMAT), ids=np.array(ids),
                         keys=np.array([self._ways[k][0] for k in ids]), starts=starts,
                         s=np.concatenate([s for s, _xy in parts]),
                         xy=np.concatenate([xy for _s, xy in parts]).reshape(-1, 2),
                         boxes=np.array([self._ways[k][2] for k in ids], dtype=float))
            part.replace(target)
        except (OSError, ValueError):
            pass

    def _kept_positions(self, d: Dataset, profile: Profile | None):
        """The positions kept with ``d``'s current read (``ReaderResult.positions``: the one
        held in memory, else the remembered one in the cache folder; its samples are not
        read); None when there is none."""
        if profile is None:
            profile = self._profile(d.profile_id)
        if profile is None:
            return None
        job = self._job(d, profile)
        hit = self._cache.get(d.id)
        if hit is not None and hit[0] == job.key and hit[1].positions is not None:
            return hit[1].positions
        return load_positions(job.cache_file)

    def _own_xy(self, d: Dataset, profile: Profile | None = None):
        """The map positions of ``d``'s traces (the store's CRS) when the radargram is placed
        by positions of its own and they can be read; else None. They are taken from its
        read when it was read before (``_kept_positions``); no samples are read when the
        dataset says how many traces it has."""
        if not _own_placed(d):
            return None
        try:
            path = self.source_path(d)
            own = own_positions(d.reader_options or {}, path, d.reader, self.store.crs_authid)
            if own is None:
                return None
            n = int((d.provenance or {}).get("n_traces") or 0)
            xy = None
            if n > 0:
                kept = self._kept_positions(d, profile)
                xy = own(n, kept) if kept is not None and len(kept) in (0, n) else own(n)
            if xy is None:                      # the count is not kept, or another one now
                profile = profile if profile is not None else self._profile(d.profile_id)
                result = None if profile is None else self._read(d, profile)
                section = None if result is None else result.traces
                xy = None if section is None else own(section.n_traces, result.positions)
            return xy
        except Exception:                       # noqa: BLE001 - the file is gone or unreadable
            return None

    def remeasure_channels(self, profile_id: str) -> int:
        """Measure again how far each radargram of ``profile_id`` that has positions of its
        own runs beside the profile's line, as Add Data measured it (the middle of its
        traces' distances, to 1 cm), and keep it where it differs: after the line was moved
        the distances said in the row and in Dataset info are true again. Nothing else of
        the datasets changes, and their tracks stay where they were recorded. Returns how
        many distances changed."""
        from ..core.array_swaths import measured_offset
        profile = self._profile(profile_id)
        if profile is None:
            return 0
        changed = 0
        for d in self.store.datasets(profile_id):
            if not is_radar_kind(d.kind):
                continue
            xy = self._own_xy(d)
            if xy is None:
                continue
            try:
                offset = float(measured_offset(profile.chainage.xy, xy))
            except ValueError:                  # no trace has a position beside the line
                continue
            if abs(offset - lateral_offset(d.reader_options)) < 0.005:
                continue
            options = {k: v for k, v in (d.reader_options or {}).items()
                       if k != "lateral_offset"}
            if offset:
                options["lateral_offset"] = offset
            self.store.save_dataset(replace(d, reader_options=options))
            changed += 1
        if changed:
            self._groups.clear()
        return changed

    def channel_at(self, xy, tolerance: float) -> tuple[str, str, float] | None:
        """(profile id, dataset id, distance in m) of the channel of an array radar that ran
        nearest to the map position ``xy`` (the store's CRS), no farther from it than
        ``tolerance`` (m); None when no channel ran that near. Swaths whose channels are
        shown as separate layers are left out (none of their channels is the one shown).

        Only the swaths the position can lie in are asked for their channels' ways: a
        channel with positions of its own by where those lie on the map (its track need not
        keep to the line, least of all after the line was moved), kept from one session to
        the next; a channel placed by the line by its distance beside it. Where a track's
        extent is not known yet, the swath is looked at when the position lies within its
        channels' distances from the line, and, only if nothing is found at all, the
        extents still missing are read once (the positions alone) and those swaths asked.
        A channel's way is that of its positions alone (``_pick_way``): no radargram is read,
        and the project file is opened once."""
        with self.store.reading():
            return self._channel_at(np.asarray(xy, dtype=float).reshape(2), tolerance)

    def _pick_way(self, d: Dataset, profile: Profile):
        """Where the channel ``d`` of ``profile`` ran, for finding the channel nearest to a
        click (``channel_at``): for a radargram with coordinates of its own the way through
        them as recorded (the coordinate file or the file's GPS: its samples are not read
        when the dataset says how many traces it has), kept while its file and options stay;
        else, as ``_channel_place``, the line moved sideways by its distance beside it."""
        if _own_placed(d):
            try:
                path = self.source_path(d)
                key = (self._extent_key(d), _companion_mtime(path, d.reader_options or {}))
                st = os.stat(path)
                # kept from one session to the next: also by the file as it is now and the
                # CRS the way is in
                stored_key = repr((key, st.st_size, st.st_mtime, self.store.crs_authid))
            except OSError:
                key = stored_key = None
            kept = self._pick_ways.get(d.id)
            stored = way = None
            if key is not None and kept is not None and kept[0] == key:
                way = kept[1]
            elif key is not None:
                stored = self._known_ways().get(d.id)
                if stored is not None and stored[0] == stored_key:
                    try:
                        way = ChannelTrack.of_kept(*stored[1])    # as found before
                    except ValueError:
                        stored = None
                else:
                    stored = None
            if stored is not None:
                if self._track_extent(d) is None:
                    self._known_extents()[d.id] = (self._extent_key(d), stored[2])
                    self._extents_new = True
                self._pick_ways[d.id] = (key, way)
            elif way is None and (kept is None or kept[0] != key):
                way, box, xy = None, None, self._own_xy(d, profile)
                if xy is not None:
                    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
                    xy = xy[np.isfinite(xy).all(axis=1)]
                    if len(xy):
                        box = self._keep_extent(d, xy)
                    if len(xy) > 1:
                        along = np.r_[0.0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
                        try:
                            way = ChannelTrack(along, xy)    # as few points, to 1 cm
                        except ValueError:      # all at one place
                            way = None
                if key is not None:
                    self._pick_ways[d.id] = (key, way)
                    if way is not None:
                        self._keep_way(d, stored_key, way, box)
            if way is not None:
                return way
        return ChannelLine(profile.chainage, lateral_offset(d.reader_options))

    def _channel_at(self, xy: np.ndarray, tolerance: float) -> tuple[str, str, float] | None:
        best, later = None, []
        of_profile: dict[str, list[Dataset]] = {}
        for d in self.store.datasets():
            of_profile.setdefault(d.profile_id, []).append(d)

        def inside(box) -> bool:
            return box[0] - tolerance <= xy[0] <= box[2] + tolerance \
                and box[1] - tolerance <= xy[1] <= box[3] + tolerance

        def ask(profile, datasets) -> None:
            nonlocal best
            group, by_id = self._channel_info(profile.id, datasets, keep=False)
            for channel in (group.channels if group is not None else ()):
                dist = self._pick_way(by_id[channel.dataset_id], profile).distance(xy)
                if dist <= tolerance and (best is None or dist < best[2]):
                    best = (profile.id, channel.dataset_id, dist)

        for profile in self.store.profiles():
            datasets = of_profile.get(profile.id) or []
            radar = [d for d in datasets if is_radar_kind(d.kind)]
            if len(radar) < 2 or profile.id in self._separate:
                continue
            reach = max(abs(lateral_offset(d.reader_options)) for d in radar)
            if not reach:
                continue                        # no radargram beside the line: no swath
            own = [d for d in radar if _own_placed(d)]
            boxes = {d.id: self._track_extent(d) for d in own}
            unknown = [d for d in own if boxes[d.id] is None]
            near = any(box is not None and inside(box) for box in boxes.values())
            if not near and (unknown or len(own) < len(radar)):
                try:
                    away = abs(float(profile.chainage.project(xy)[1][0]))
                except ValueError:              # a line without length
                    away = np.inf
                near = away <= 2.0 * reach + tolerance
            if near:
                ask(profile, datasets)
            elif unknown:
                later.append((profile, datasets, unknown))
        if best is None:
            for profile, datasets, unknown in later:
                for d in unknown:
                    self._pick_way(d, profile)      # its positions read once: extent kept
                found = [self._track_extent(d) for d in unknown]
                if any(box is not None and inside(box) for box in found):
                    ask(profile, datasets)
        self._save_extents()
        self._save_ways()
        self._keep_array_places()
        return best

    def channel_places(self, version_id: str | None = None, profile_ids=None,
                       pieces=None) -> dict:
        """channel dataset id -> where that channel ran on the map, for the channels the
        pieces of ``version_id`` (None: the current version) were drawn on (``profile_ids``:
        only those on these profiles; ``pieces``: only these pieces). A channel is one while
        its radargram is on the piece's profile and the profile has channels; a piece of any
        other dataset lies on its profile's line as before. Each place carries the channel's
        ``label`` ("Channel 4, LA040034") for tables and attribute columns."""
        from ..core.channel_group import channel_label
        if version_id is None:
            version_id = self._current_version()
        if version_id is None:
            return {}
        wanted: dict[str, set] = {}
        for piece in self.store.pieces(version_id) if pieces is None else pieces:
            if piece.channel_dataset and (profile_ids is None
                                          or piece.profile_id in profile_ids):
                wanted.setdefault(piece.profile_id, set()).add(piece.channel_dataset)
        places = {}
        for pid, ids in wanted.items():
            group, datasets = self._channel_info(pid)
            profile = self._profile(pid)
            if group is None or profile is None:
                continue
            for dataset_id in ids:
                if group.index_of(dataset_id) is not None and dataset_id in datasets:
                    place = self._channel_place(datasets[dataset_id], profile)
                    place.label = channel_label(group, dataset_id)
                    places[dataset_id] = place
        return places

    def rebuild_interpretation(self, version_id: str | None = None) -> None:
        """Write the map and 3D layers of the interpretation anew from the pieces of
        ``version_id`` (None: the current version), each piece of a channel beside the line
        where its channel ran."""
        if version_id is None:
            version_id = self._current_version()
        if version_id is not None and self._held is not None:
            self._held["rebuild"].append(version_id)    # once, when the block ends
            return
        if version_id is not None:
            self.store.rebuild_derived(version_id, self._chainages(),
                                       self.channel_places(version_id))

    def update_interpretation(self, piece_ids, feature_ids=(),
                              version_id: str | None = None) -> None:
        """``rebuild_interpretation`` for an edit: only the map and 3D shapes of the pieces
        ``piece_ids`` and of every piece of the features ``feature_ids`` are written anew
        (``ProjectStore.update_derived``), so that one edit reads neither every profile nor
        the radargram of every channel something was drawn on. Inside ``held`` the whole
        version is rebuilt once when the block ends."""
        if version_id is None:
            version_id = self._current_version()
        if version_id is None:
            return
        if self._held is not None:
            self._held["rebuild"].append(version_id)
            return
        piece_ids, feature_ids = set(piece_ids), set(feature_ids)
        if not piece_ids and not feature_ids:
            return
        with self.store.reading():
            inputs = self.derived_inputs(
                self.store.pieces_of(version_id, piece_ids, feature_ids), (), version_id)
        self.store.update_derived(version_id, piece_ids, feature_ids, *inputs)

    def derived_inputs(self, pieces, feature_ids=(), version_id: str | None = None) -> tuple:
        """(chainage by profile id, channel places) that writing the map and 3D shapes of
        ``pieces`` and of every stored piece of the features ``feature_ids`` needs
        (``ProjectStore.update_derived``, ``write_interp``): only their profiles are read,
        only their channels placed."""
        if version_id is None:
            version_id = self._current_version()
        pieces = [p for p in pieces if p is not None]
        if feature_ids and version_id is not None:
            pieces += self.store.pieces_of(version_id, (), feature_ids)
        chainages = {}
        for pid in {p.profile_id for p in pieces}:
            profile = self._profile(pid)
            if profile is not None:
                chainages[pid] = profile.chainage
        places = self.channel_places(version_id, pieces=pieces) if version_id else {}
        return chainages, places

    def _rebuild_and_tell(self) -> None:
        self.rebuild_interpretation()
        for callback in list(self.on_interp_rebuilt):
            callback()

    def channel_moved(self, dataset_id: str) -> None:
        """The channel ``dataset_id`` runs elsewhere beside the line now (its sideways
        distance was changed): what was drawn on it follows on the map and in 3D."""
        self._tracks.pop(dataset_id, None)
        self._groups.clear()
        if self.channel_pieces(dataset_id):
            self._rebuild_and_tell()

    def channel_pieces(self, dataset_id: str) -> int:
        """How many pieces of the current interpretation were drawn on the channel
        ``dataset_id``."""
        version = self._current_version()
        if version is None:
            return 0
        return sum(1 for p in self.store.pieces(version) if p.channel_dataset == dataset_id)

    def snapshot_for(self, xy: np.ndarray, tol: float = 1.0) -> SectionSnapshot | None:
        """The snapshot for the curve ``xy`` (the store's CRS) as the section panel draws it;
        None when no profile matches the curve. After another channel was shown
        (``set_shown_channel``) and nothing else changed, it is the last snapshot of that
        curve with the channels' styles as they are now: stepping through channels reads
        nothing from the store again."""
        key = np.ascontiguousarray(xy, float).tobytes()
        drawn = self._drawn
        if drawn is not None and drawn[0] == (self._epoch, key, tol) \
                and drawn[1] in self._stepped:
            self._stepped.discard(drawn[1])
            snap = drawn[2]
            group, datasets = self._channel_info(drawn[1])
            if group is not None and drawn[1] not in self._separate:
                layers = [la if group.index_of(la.dataset.id) is None
                          or la.dataset.id not in datasets else
                          replace(la, style=_copy_style(self._member_style(
                              group, datasets, datasets[la.dataset.id])))
                          for la in snap.layers]
                snap = replace(snap, layers=layers, channel_shown=group.current.dataset_id)
                self._drawn = (drawn[0], drawn[1], snap)
            return snap
        with self.store.reading():              # one open file for all its questions
            match = self.match_curve(xy, tol)
            if match is None:
                return None
            profile, reverse = match
            self._stepped.discard(profile.id)
            snap = self.snapshot(profile.id, reverse=reverse)
        self._drawn = ((self._epoch, key, tol), profile.id, snap)
        return snap

    def forget_profile(self, profile_id: str) -> None:
        """``profile_id`` was deleted: what the project keeps for it (the channel shown,
        channels as separate layers, the drawing order of its layers) goes with it."""
        dropped = self._channels.pop(profile_id, None) is not None
        dropped = (profile_id in self._separate) or dropped
        self._separate.discard(profile_id)
        dropped = self._orders.pop(profile_id, None) is not None or dropped
        self._groups.pop(profile_id, None)
        if dropped:
            self._told_style()

    def set_source(self, dataset_id: str, source_path: str, mtime: float, sha1: str) -> None:
        """Point ``dataset_id`` at its file where it lies now (Locate File…): the link and
        the file's fingerprint change, everything else of the dataset stays; its cached
        read is dropped and the listeners are told."""
        if not self.set_sources({dataset_id: (source_path, mtime, sha1)}):
            raise KeyError(dataset_id)

    def set_sources(self, sources: dict[str, tuple[str, float, str]]) -> int:
        """``set_source`` for several datasets at once (dataset id -> (path as saved, mtime,
        sha1)); the listeners are told once. How many datasets were found and changed."""
        done = 0
        for profile in self.store.profiles() if sources else []:
            for d in self.store.datasets(profile.id):
                if d.id in sources:
                    path, mtime, sha1 = sources[d.id]
                    self.store.save_dataset(replace(d, source_path=path, source_mtime=mtime,
                                                    source_sha1=sha1))
                    self._cache.pop(d.id, None)
                    done += 1
        if done:
            self.notify_changed()
        return done

    def missing_files(self) -> list[Dataset]:
        """The datasets of the project whose file is not found now (fills between soundings
        have no file of their own)."""
        return [d for profile in self.store.profiles() for d in self.store.datasets(profile.id)
                if d.source_path and not is_fill_kind(d.kind)
                and not os.path.isfile(self.source_path(d))]

    def remove_dataset(self, dataset_id: str) -> None:
        """Delete ``dataset_id`` from the store (the model file stays), forget its style,
        its cached read and what is remembered for it in the cache folder (reads, picture
        levels), and tell the listeners."""
        on_channel = self.channel_pieces(dataset_id)
        self.store.delete_dataset(dataset_id)
        _forget_files(self.store, dataset_id)
        self._tracks.pop(dataset_id, None)
        self._pick_ways.pop(dataset_id, None)
        self._groups.clear()
        if on_channel:      # its pieces stay, as pieces without a channel: back on the line
            self._rebuild_and_tell()
        dropped = self._styles.pop(dataset_id, None) is not None
        for pid in [p for p, shown in self._channels.items() if shown == dataset_id]:
            del self._channels[pid]             # the group shows its middle channel again
            dropped = True
        for ids in self._orders.values():
            if dataset_id in ids:
                ids.remove(dataset_id)
                dropped = True
        if dropped:
            self._told_style()
        self._cache.pop(dataset_id, None)
        self._guesses.pop(dataset_id, None)
        self.notify_changed()

    # -- topography and stations -----------------------------------------------------------
    def _profile(self, profile_id: str) -> Profile | None:
        try:
            return self.store.profile(profile_id)
        except KeyError:
            return None

    def _chosen_topography(self, profile: Profile | None, sets: list[StationSet]):
        """(surface line or None, True when that line is the DEM)."""
        stations = station_line(sets)
        if profile is not None and (stations is None
                                    or profile.metadata.get("topography") == "dem"):
            # the chosen DEM, or the only surface there is when the stations have no heights
            line = dem_line(self._items(profile).dem, stations)
            if line is not None:
                return line, True
        return stations, False

    def _surface(self, profile: Profile | None, sets: list[StationSet],
                 datasets: list[Dataset], place: Callable[[], dict]) -> Surface | None:
        """The profile's one surface: station elevations or the DEM as chosen; else, from
        the datasets placed in chainage (``place()`` gives ``_placed``'s result, asked for
        only here), the top edge of the first elevation model; else the line through the
        elevations of its soundings (``sounding_line``); else the top edge of the first
        local-height model, its highest point at 0; else a flat line at 0 over the profile.
        A dataset that could not be read is skipped. None for an unknown profile."""
        if profile is None:
            return None
        line, is_dem = self._chosen_topography(profile, sets)
        if line is not None:
            return Surface(line, "dem" if is_dem else "stations")
        # only a model has a top edge: a profile of radargrams or reflection sections alone
        # is not read to learn that it has none (a survey of many swaths is asked at once)
        placed = place() if any(_may_have_top(d) for d in datasets) else {}
        top = _first_top(datasets, placed, "elevation")
        if top is not None:
            return Surface(top, "model")
        line = sounding_line([(p.s, p.z_top) for p in self._ground_soundings(profile)],
                             profile.chainage.length)
        if line is not None:
            return Surface(line, "soundings")
        return self._local_kind_surface(profile, datasets, placed)

    def _ground_soundings(self, profile: Profile) -> list:
        """The soundings gathered for ``profile`` (every entry, hidden ones too: hiding one
        does not move the ground) whose top is their own elevation (the file's or the
        layer field's)."""
        return [p for p in self._items(profile).points
                if p.kind == "sounding" and p.z_source == "field"
                and np.isfinite(_number_or_nan(p.z_top))]

    def ground_note(self, profile_id: str) -> str:
        """The line under the section while the profile's ground comes from its soundings'
        elevations, naming how many; "" otherwise."""
        built = self._build(profile_id)
        surface = self._surface_of(built)
        if surface is None or surface.kind != "soundings":
            return ""
        n = len(self._ground_soundings(built.profile))
        from ..core.numbers import fmt_count
        return SOUNDING_GROUND if n == 1 else SOUNDINGS_GROUND.format(n=fmt_count(n))

    def height_notes(self, profile_id: str) -> list[str]:
        """What under the section says when heights disagree: the station heights and the
        DEM, by more than the tolerance of Context Layers… (whichever the profile hangs
        from: the station marks are drawn red at their heights in both cases); the
        elevation models (read already) whose heights do not meet the ground line, which are
        drawn where their heights put them. Empty when all agree."""
        from ..core.gridding import meets_ground
        from ..core.numbers import fmt_count, fmt_trim
        built = self._build(profile_id)
        surface = self._surface_of(built)
        if surface is None or built.profile is None:
            return []
        notes = []
        stations = station_line(built.sets)
        if stations is not None:                # as the station marks turn red, either way
            items = self._items(built.profile)
            off = _largest_difference(stations, items.dem)
            if off is not None and off > items.dem_tolerance:
                notes.append(STATIONS_OFF_DEM.format(x=fmt_trim(off, 2),
                                                     tol=fmt_trim(items.dem_tolerance, 2)))
        placed = built.placed or {}
        apart = [d for d in built.datasets
                 if isinstance(placed.get(d.id), tuple) and placed[d.id][1] == "elevation"
                 and isinstance(placed[d.id][0], SectionMesh)
                 and placed[d.id][0].readings is None
                 and not meets_ground(placed[d.id][0], surface.line)]
        if len(apart) == 1:
            notes.append(MODEL_OWN_HEIGHTS.format(name=layer_name(apart[0])))
        elif apart:
            notes.append(MODELS_OWN_HEIGHTS.format(n=fmt_count(len(apart))))
        return notes

    @staticmethod
    def _local_kind_surface(profile: Profile, datasets: list[Dataset],
                            placed: dict) -> Surface:
        """The surface ``profile`` has without real heights: the top edge of its first
        local-height model, its highest point at 0, else a flat line at 0; shifted to the
        reference height when it has one."""
        top = _first_top(datasets, placed, "local")
        if top is not None:
            s, z = top
            return local_surface((s, z - z.max()), "local_model", profile.metadata)
        return local_surface(flat_line(profile.chainage.length), "flat", profile.metadata)

    # -- the placement and surface of a profile, worked out once ------------------------------
    def _file_times(self, d: Dataset) -> tuple:
        if is_fill_kind(d.kind):                # no file: its soundings are in the key
            return None, None
        path = self.source_path(d)
        try:
            return os.stat(path).st_mtime, _companion_mtime(path, d.reader_options)
        except OSError:
            return None, None

    def _inputs_key(self, profile: Profile | None, sets: list[StationSet],
                    datasets: list[Dataset]) -> tuple:
        """What a profile's placement and surface depend on in the store and on disk: its
        line and metadata, its station sets, its datasets with their files' times and the
        value a readings layer shows, a fill's soundings and gap (``_fill_token``), and,
        without station heights, the soundings' elevations a ground line may come from.
        (The DEM is the gathered context's: dropped with it.)"""
        if profile is None:
            return (None,)
        ground = None
        if station_line(sets) is None:          # gathered anyway: the DEM is looked for
            ground = tuple((float(p.s), float(p.z_top)) for p in self._ground_soundings(profile))
        return (ground, _array_key(np.asarray(profile.xy, float)),
                # the remembered ground of the interpretation changes no placement
                json.dumps({k: v for k, v in profile.metadata.items()
                            if k not in (INTERP_GROUND, LOCAL_PIECE_IDS, KEPT_LOCAL,
                                         LEGACY_LOCAL, FROZEN_GROUNDS)},
                           sort_keys=True, default=str),
                tuple((s.id, _array_key(s.numbers), _array_key(s.xyz), _array_key(s.chainage),
                       _array_key(s.offset), _array_key(s.inline), float(s.metre0))
                      for s in sets),
                tuple((d.id, d.station_set_id, d.kind, d.source_path, d.reader,
                       json.dumps(d.reader_options, sort_keys=True, default=str),
                       self._file_times(d), getattr(self._styles.get(d.id), "shown", None),
                       self._fill_token(profile, d) if is_fill_kind(d.kind) else None)
                      for d in datasets))

    def _build_inputs(self, profile_id: str) -> tuple:
        """(profile, station sets, datasets, ``_inputs_key``) of ``profile_id`` for ``_build``.
        What the store says is remembered while no change notice came (``_epoch``) and the
        store's file is unchanged (``change_mark``); the key while, in addition, the same
        store pass goes on (``pass_mark``: within one pass the files on disk are taken as
        they were, as the store takes its own). Drawing a section asks for this dozens of
        times, for a profile tied to many others hundreds. Each caller gets a profile of its
        own (it may change it); the station sets and datasets are shared (nothing changes
        them)."""
        profile, sets, datasets, keyed, sig = self._reads(profile_id)
        here = getattr(self.store, "pass_mark", lambda: None)()
        shown = self._shown_of(datasets)
        if keyed is not None and here is not None and keyed[0] == here and keyed[1] == shown:
            key = keyed[2]
        else:
            key = self._inputs_key(profile, sets, datasets)
        if sig is not None:
            self._build_reads[profile_id] = (sig, profile, sets, datasets, (here, shown, key))
        return (None if profile is None else copy.deepcopy(profile)), sets, datasets, key

    def _reads(self, profile_id: str) -> tuple:
        """(profile, station sets, datasets, the key kept with them or None, what they are
        kept under or None) of ``profile_id``, from the store or as last read while no change
        notice came and the store's file is unchanged (``_build_inputs``). Shared, not
        copied: for who only looks at them."""
        store = self.store
        mark = getattr(store, "change_mark", lambda: None)()
        sig = None if mark is None else (self._epoch, mark)
        kept = self._build_reads.get(profile_id) if sig is not None else None
        if kept is not None and kept[0] == sig:
            return kept[1], kept[2], kept[3], kept[4], sig
        profile = self._profile(profile_id)
        sets = store.station_sets(profile_id)
        datasets = store.datasets(profile_id)
        if sig is not None:
            self._build_reads[profile_id] = (sig, profile, sets, datasets, None)
        return profile, sets, datasets, None, sig

    def _shown_of(self, datasets: list[Dataset]) -> tuple:
        """The value each dataset's readings layer shows (part of ``_inputs_key``; a style
        may change it without a change notice)."""
        return tuple(getattr(self._styles.get(d.id), "shown", None) for d in datasets)

    def _build(self, profile_id: str) -> _Built:
        """The profile's ``_Built``, its inputs read from the store; the placement and
        surface worked out before are kept only while those inputs are unchanged, and not
        after a dataset failed with an OSError (it may read next time)."""
        profile, sets, datasets, key = self._build_inputs(profile_id)
        built = self._builds.get(profile_id)
        if built is None or built.key != key or built.transient():
            built = self._builds[profile_id] = _Built(key)
        built.profile, built.sets, built.datasets = profile, sets, datasets
        return built

    def _placed_of(self, built: _Built) -> dict:
        """The profile's datasets placed (``_placed``), each once: all of them but the
        channels of an array radar that are not read for it (``_unread_channels``). Holds
        more when they were placed before (the profile was open); a dataset whose read was
        let go (``_let_go_read``) is placed again."""
        if built.placed is None:
            built.placed = {}
        left = set() if built.profile is None else self._unread_channels(built.profile.id)
        missing = [d for d in built.datasets if not is_fill_kind(d.kind)
                   and d.id not in left and d.id not in built.placed]
        if missing:
            built.placed.update(self._placed(built.profile, built.sets, built.datasets,
                                             missing))
        return built.placed

    def _fills_of(self, built: _Built) -> dict:
        """The profile's soundings fills placed (``_place_fill``), after its surface."""
        if built.fills is None:
            surface = self._surface_of(built)
            built.fills = {d.id: self._place_fill(built.profile, d, surface)
                           for d in built.datasets if is_fill_kind(d.kind)}
        return built.fills

    def _surface_of(self, built: _Built) -> Surface | None:
        if not built.has_surface:
            built.surface = self._surface(built.profile, built.sets, built.datasets,
                                          lambda: self._placed_of(built))
            built.has_surface = True
        return built.surface

    def surface(self, profile_id: str) -> Surface | None:
        """The surface the profile's depth and local-height models hang from (see
        ``_surface``); None only for an unknown profile. Worked out once while the
        profile's line, station sets, datasets and metadata stay as they are."""
        return self._surface_of(self._build(profile_id))

    def is_local(self, profile_id: str) -> bool:
        """True when the profile has no real heights: its section is drawn in depth. Known
        without reading a model when the stations have heights, a model is stored as an
        elevation model or a sounding near it has an elevation of its own (Show in 3D… asks
        every profile; reading each model took a minute on a big project)."""
        if self._has_heights(profile_id):
            return False
        surface = self.surface(profile_id)
        return surface is not None and surface.local

    def answers_key(self, profile_id: str) -> tuple:
        """What ``is_local`` and ``layers`` of the profile depend on besides the store: the
        change notices told so far and whether its context is gathered. Within one store
        ``reading`` pass, equal keys give equal answers (the 3D refill asks once)."""
        return self._epoch, self._gathered.has(profile_id)

    def _has_heights(self, profile_id: str) -> bool:
        """Stations with heights, a model stored as an elevation model (not readings), or a
        sounding with an elevation of its own (``_has_elevated_soundings``)."""
        profile, sets, datasets = self._reads(profile_id)[:3]
        if profile is None:
            return False
        if _own_heights(sets, datasets):
            return True
        return self._has_elevated_soundings(profile)

    def _has_elevated_soundings(self, profile: Profile) -> bool:
        """Whether a sounding near ``profile`` has an elevation of its own: from its
        gathered context once there is one, else from the point layers alone
        (``sounding_source``), asked once for every profile not known yet and kept until
        the context is dropped."""
        if self.sounding_source is None or self._gathered.has(profile.id):
            return bool(self._ground_soundings(profile))
        if profile.id not in self._elevated:
            wanted = [q for q in self.store.profiles() if q.id not in self._elevated]
            if profile.id not in {q.id for q in wanted}:
                wanted.append(profile)
            keys = self.sounding_source(wanted, elevated=True)
            for q in wanted:
                self._elevated[q.id] = bool(keys.get(q.id))
        return self._elevated[profile.id]

    def topography(self, profile_id: str) -> tuple[np.ndarray, np.ndarray] | None:
        """The line of ``surface(profile_id)``; None only for an unknown profile."""
        surface = self.surface(profile_id)
        return None if surface is None else surface.line

    def set_topography_source(self, profile_id: str, source: str) -> None:
        if source not in TOPOGRAPHY_SOURCES:
            raise ValueError(f"topography source must be one of {TOPOGRAPHY_SOURCES}, "
                             f"got {source!r}")
        profile = self.store.profile(profile_id)
        profile.metadata["topography"] = source
        self.store.save_profile(profile)
        self.notify_changed()

    # -- reference height and the interpretation on a local section ------------------------
    def _current_version(self) -> str | None:
        return self.store.current_version().id if self.store.has_interpretation() else None

    def _chainages(self) -> dict:
        return {p.id: p.chainage for p in self.store.profiles()}

    def set_reference_height(self, profile_id: str, s: float | None,
                             z: float | None) -> float:
        """Save the profile's reference height (chainage ``s``, height ``z``) or, with
        ``None``, clear it; the editable version's pieces drawn without heights (listed in
        ``LOCAL_PIECE_IDS``) move by the change of the local surface's shift, so they stay
        where they were drawn relative to it. A piece stored at elevations and the remembered
        ground never move. Returns that change (0 when the surface did not move)."""
        built = self._build(profile_id)
        profile = built.profile
        if profile is None:
            raise KeyError(profile_id)
        old = self._surface_of(built)
        if s is None or z is None:
            profile.metadata.pop("reference_height", None)
        else:
            profile.metadata["reference_height"] = {"s": float(s), "z": float(z)}
        new = self._surface(profile, built.sets, built.datasets,
                            lambda: self._placed_of(built))
        dz = float(new.shift - old.shift)
        version = self._current_version()
        state = self._state_of(profile, version)
        put_ground_state(profile.metadata, state)       # an older store's flag: as the list
        ids = marked_ids(state)
        if dz != 0.0 and version is not None and ids:
            if self.store.shift_pieces(version, profile_id, dz, profile=profile, ids=ids):
                self.rebuild_interpretation(version)
        else:
            self.store.save_profile(profile)
        self.notify_changed()
        return dz

    def write_interp_snapshot(self, profile_id: str, reference, pieces: list,
                              state: dict) -> None:
        """Put back the profile's reference height (``reference``: {"s", "z"} or None), the
        editable version's ``pieces`` on it and its remembered ``state`` exactly as they
        were (an undo or redo of Reference Height…), in one transaction."""
        profile = self.store.profile(profile_id)
        if reference is None:
            profile.metadata.pop("reference_height", None)
        else:
            profile.metadata["reference_height"] = dict(reference)
        put_ground_state(profile.metadata, state)
        self.store.save_pieces(copy.deepcopy(pieces), profile)
        version = self._current_version()
        if pieces and version is not None:
            self.rebuild_interpretation(version)
        self.notify_changed()

    def settle_local_interpretation(self, profile_id: str) -> int:
        """Pieces drawn while the profile had no real heights (``LOCAL_PIECE_IDS``) are
        re-hung once, keeping their depth, from the local surface the profile would have
        without real heights (with its reference shift) onto real ground, now that it has
        station, DEM, model or soundings heights: onto the remembered real ground where
        pieces stored at elevations hang on it (a difference to the current ground there is
        the user's to decide, ``ground_change``), onto the current ground elsewhere; that
        line is remembered (``topography.agreed_ground``). Their marks
        and a Keep made while the profile had no heights go in the same transaction. The
        only automatic move; each piece moves once. Returns how many pieces moved (0 also
        when only the remembered state changed). Not undoable."""
        built = self._build(profile_id)
        profile = built.profile
        if profile is None or not waits_to_settle(profile.metadata):
            return 0
        real = self._surface_of(built)
        if real is None or real.kind not in REAL_KINDS:
            return 0
        version = self._current_version()
        state = self._state_of(profile, version)
        ids = marked_ids(state)
        # the remembered line only where pieces at elevations hang on it, the ground the
        # profile has now elsewhere: a piece drawn in depth never inherits a difference
        # it was not drawn on
        hung = (hung_stretch(self.store.pieces(version, profile_id), state)
                if version is not None else None)
        state[INTERP_GROUND] = agreed_ground(state[INTERP_GROUND], real.line, hung)
        onto = remembered_ground(state)
        state[LOCAL_PIECE_IDS] = state[KEPT_LOCAL] = None
        put_ground_state(profile.metadata, state)
        moved = 0
        if version is None or not ids:
            self.store.save_profile(profile)
        else:
            old = self._local_kind_surface(profile, built.datasets, self._placed_of(built))
            moved = self.store.rehang_pieces(version, profile_id, old.line, onto,
                                             profile=profile, ids=ids)
            if moved:
                self.rebuild_interpretation(version)
        self.notify_redraw()
        return moved

    # -- the ground line the interpretation hangs on -----------------------------------------
    def _state_of(self, profile: Profile, version: str | None) -> dict:
        """``topography.ground_state`` of ``profile`` (the pieces of the editable version
        read only for an older store's flag)."""
        ids = ()
        if profile.metadata.get(LEGACY_LOCAL) and version is not None:
            ids = [p.id for p in self.store.pieces(version, profile.id)]
        return ground_state(profile.metadata, ids)

    def interp_state(self, profile_id: str) -> dict:
        """What is remembered about how the profile's interpretation hangs on the ground
        (``topography.ground_state``); KeyError for an unknown profile."""
        return self._state_of(self.store.profile(profile_id), self._current_version())

    def convert_legacy_marks(self, profile_id: str) -> bool:
        """An older store's profile-wide flag ("every piece was drawn without heights")
        becomes the list of those pieces, once. True when it was converted."""
        profile = self._profile(profile_id)
        if profile is None or not profile.metadata.get(LEGACY_LOCAL):
            return False
        put_ground_state(profile.metadata, self._state_of(profile, self._current_version()))
        self.store.save_profile(profile)
        return True

    def interp_ground(self, profile_id: str):
        """The real ground line the profile's interpretation was last drawn on, settled or
        confirmed on (``topography.remembered_ground``); None when none is remembered."""
        profile = self._profile(profile_id)
        return None if profile is None else remembered_ground(profile.metadata)

    def freeze_interpretation(self, name: str):
        """Freeze the editable version as ``name`` (``store.freeze_current``) with, for each
        profile it has pieces on, the remembered state of its own copies, in one
        transaction. Returns the frozen version."""
        version = self._current_version()
        grounds = {}
        for profile in self.store.profiles():
            state = self._state_of(profile, version)
            grounds[profile.id] = {"ground": state[INTERP_GROUND],
                                   "marked": state[LOCAL_PIECE_IDS] or [],
                                   "kept": bool(state[KEPT_LOCAL]),
                                   "shift": self._local_shift(profile.id)
                                   if state[LOCAL_PIECE_IDS] else None}
        return self.store.freeze_current(name, grounds=grounds)

    def unshifted_local_line(self, profile: Profile, sets: list, datasets: list):
        """The surface ``profile`` (with these station sets and datasets, stored or about to
        be) has without real heights, before its reference shift: the line a reference
        height is measured against (for a moved line, ``ProjectStore.move_profile_line``)."""
        surface = self._local_kind_surface(profile, datasets,
                                           self._placed(profile, sets, datasets))
        s, z = surface.line
        return np.asarray(s, float), np.asarray(z, float) - float(surface.shift)

    def _local_shift(self, profile_id: str) -> float:
        """The shift of the local surface the profile's pieces drawn without heights hang
        below (its reference height)."""
        built = self._build(profile_id)
        return float(self._local_kind_surface(built.profile, built.datasets,
                                              self._placed_of(built)).shift)

    def restore_interpretation(self, frozen_id: str) -> list[str]:
        """Start from the frozen version ``frozen_id`` (``store.restore_from``): its pieces
        replace the editable ones and each profile's remembered state becomes the one kept
        with it, in one transaction; its pieces drawn without heights keep their depth below
        the local surface (moved by a reference height changed since).

        A version frozen before this build kept none. Then the profile's present remembered
        ground stays, and a restored piece counts as drawn without heights exactly when the
        profile carries an older store's flag, or has no remembered ground and no heights
        now; never a piece with a point above the local surface (it cannot have been drawn
        in depth), and none while a layer or file that may give the profile heights is
        missing (no heights may only mean that). Returns the names of the profiles kept at
        elevations for that reason, for the message bar."""
        profiles = self.store.profiles()
        kept = self.store.frozen_grounds(frozen_id)
        frozen = self.store.pieces(frozen_id)
        fallback = {p.id: (p.metadata.get(INTERP_GROUND), set()) for p in profiles}
        unsure = []
        for profile in profiles:
            mine = [q for q in frozen if q.profile_id == profile.id]
            if profile.id in kept or not mine:
                continue                        # kept with it, or nothing restored there
            meta = profile.metadata
            old = (meta.get(FROZEN_GROUNDS) or {}).get(frozen_id)
            if isinstance(old, dict):           # kept by a development build
                fallback[profile.id] = (old.get("ground"), {q.id for q in mine}
                                        if old.get("local") else set())
                continue
            surface = self.surface(profile.id)
            local = surface is not None and surface.kind not in REAL_KINDS
            if not (meta.get(LEGACY_LOCAL) or (INTERP_GROUND not in meta and local)):
                continue
            if self._heights_maybe_missing(profile.id):
                unsure.append(profile.name or profile.id)
                continue
            line = self._local_line(profile.id)
            below = {q.id for q in mine
                     if all(z <= np.interp(s, *line) + 0.01 for s, z in q.vertices)}
            fallback[profile.id] = (meta.get(INTERP_GROUND), below)

        def states(records: dict, copies: dict) -> tuple[list, dict]:
            """The profiles with their remembered state for the restored pieces, and how
            far each restored piece drawn without heights moves to stay at its depth below
            the local surface if the reference height changed since (``records``: profile
            id -> kept state, ids mapped; ``copies``: profile id -> {frozen id: copy id})."""
            moves = {}
            for profile in profiles:
                rec = records.get(profile.id)
                if rec is not None:
                    state = {INTERP_GROUND: rec["ground"], LOCAL_PIECE_IDS: rec["marked"],
                             KEPT_LOCAL: rec["kept"]}
                    dz = (shifts.get(profile.id, 0.0) - rec["shift"]
                          if rec["marked"] and rec.get("shift") is not None else 0.0)
                    if dz:
                        moves.update({i: dz for i in rec["marked"]})
                else:
                    ground, marked = fallback[profile.id]
                    mine = copies.get(profile.id, {})
                    state = {INTERP_GROUND: ground,
                             LOCAL_PIECE_IDS: [mine[i] for i in marked if i in mine]}
                put_ground_state(profile.metadata, ground_state(state))
            return profiles, moves
        shifts = {pid: self._local_shift(pid) for pid, rec in kept.items()
                  if rec["marked"] and pid in fallback}
        self.store.restore_from(frozen_id, grounds=states, kept=kept)
        self.notify_changed()
        return unsure

    def _local_line(self, profile_id: str):
        """The line of the profile's surface without real heights (``_local_kind_surface``)."""
        built = self._build(profile_id)
        return self._local_kind_surface(built.profile, built.datasets,
                                        self._placed_of(built)).line

    def _heights_maybe_missing(self, profile_id: str) -> bool:
        """Whether something this profile may take its heights from is missing just now: a
        model file of its own, or a project layer that gives heights (the elevation model,
        soundings with elevations, their layer tables) that is not in the project or that
        the last gather skipped. Then "no heights" may only mean that. Other layers (lines,
        geology, boreholes) never count."""
        for d in self.store.datasets(profile_id):
            if not is_fill_kind(d.kind) and d.source_path and (
                    not os.path.exists(self.source_path(d))):
                return True
        ids = [i for i in (self.height_layers() if self.height_layers is not None else [])
               if i]
        skipped = self.skipped_layers() if self.skipped_layers is not None else set()
        return any(i in skipped or (self.layer_exists is not None and not self.layer_exists(i))
                   for i in ids)

    def remember_ground_if_missing(self, profile_id: str) -> bool:
        """An older project (or a profile drawn on before this was kept): when the profile
        has real heights, pieces in the editable version stored at elevations and no
        remembered ground, its current ground is remembered silently. True when it was."""
        profile = self._profile(profile_id)
        version = self._current_version()
        if profile is None or version is None or INTERP_GROUND in profile.metadata:
            return False
        surface = self.surface(profile_id)
        if surface is None or surface.kind not in REAL_KINDS:
            return False
        state = self._state_of(profile, version)
        if hung_stretch(self.store.pieces(version, profile_id), state) is None:
            return False
        state[INTERP_GROUND] = ground_record(surface.line)
        put_ground_state(profile.metadata, state)
        self.store.save_profile(profile)
        return True

    def ground_change(self, profile_id: str) -> float | None:
        """By how much (metres) the profile's current ground differs from the remembered
        real one, at most, over the stretch the editable version's pieces hung on it cover
        (not those drawn without heights, which settle onto it); None when it does not
        differ by more than 5 cm, nothing is remembered or drawn, or the user kept the
        elevations while the profile has no heights."""
        profile = self._profile(profile_id)
        version = self._current_version()
        if profile is None or version is None:
            return None
        old = remembered_ground(profile.metadata)
        if old is None:
            return None
        surface = self.surface(profile_id)
        if surface is None or (surface.kind not in REAL_KINDS
                               and profile.metadata.get(KEPT_LOCAL)):
            return None
        state = self._state_of(profile, version)
        stretch = hung_stretch(self.store.pieces(version, profile_id), state)
        if stretch is None:
            return None
        change = largest_change(old, surface.line, *stretch)
        return change if change > GROUND_CHANGE_M + 1e-9 else None    # not on rounding

    def coverage(self, profile_id: str) -> tuple[float, float] | None:
        """(min, max) station chainage over the profile's station sets; beyond it a
        model has no stations (and a depth model no measured surface). Without a station
        set, the span of the derived electrodes; None when they are guessed."""
        sets = self.store.station_sets(profile_id)
        return _coverage(sets, None if sets else self.electrodes(profile_id))

    # -- placement -------------------------------------------------------------------------
    def _model_guess(self, d: Dataset, result: readers.ReaderResult, z_kind: str) -> np.ndarray:
        """``model_stations`` of a read, cached with it (the top edge walk is not free)."""
        hit = self._guesses.get(d.id)
        if hit is None or hit[0] is not result or hit[1] != z_kind:
            hit = self._guesses[d.id] = (result, z_kind,
                                         model_stations(result.mesh, result.provenance, z_kind))
        return hit[2]

    def _layout_sources(self, profile: Profile | None, datasets: list[Dataset]
                        ) -> _LayoutSources:
        """The readings x from the first readings dataset that reads and has an electrode
        block, the guess from the first distance-based model that gives one (a model of
        rows or columns of cells; one without a guess, e.g. triangulated, is skipped), the
        spacing from the profile's metadata. ``model`` is the model that gave the guess, else
        the first model that reads (its extent serves a stated spacing). Datasets that
        cannot be read, or whose electrode block or mesh gives nothing usable, are skipped.
        The Add Data preview follows the same rule (``AddDataDialog._layout``)."""
        out = _LayoutSources(ProfileLayout())
        first = None                            # (dataset, x max) of the first model
        spacing = (profile.metadata.get("electrode_spacing") if profile is not None else None)
        try:
            out.layout.spacing = None if spacing is None else float(spacing)
        except (TypeError, ValueError):
            pass
        for d in datasets:
            if out.readings is not None and out.layout.guess is not None:
                break
            if is_map_dataset(d) or is_trace_kind(d.kind) or is_fill_kind(d.kind):
                continue                        # a trace section or a fill gives no electrodes
            try:                                # one odd dataset just gives no layout
                result = self._read(d)
                if result.mesh is None:         # a trace section stored under another kind
                    continue
                if result.mesh.readings is not None:
                    electrode_x = result.provenance.get("electrode_x")
                    if out.readings is None and electrode_x is not None:
                        readings_x = np.array(
                            [np.nan if v is None else v for v in electrode_x], dtype=float)
                        out.readings, out.layout.readings_x = d, readings_x
                elif out.layout.guess is None:
                    guess = self._model_guess(d, result,
                                              d.reader_options.get("z_kind") or result.z_kind)
                    x_max = float(result.mesh.bounds()[1])
                    if first is None:
                        first = (d, x_max)
                    if guess.size >= 2:
                        out.model, out.model_x_max = d, x_max
                        out.layout.guess = guess
                        out.layout.guessed_spacing = float(np.median(np.diff(guess)))
            except Exception:  # nosec B112
                continue
        if out.model is None and first is not None:
            out.model, out.model_x_max = first
        return out

    def _resolved(self, profile: Profile, sets: list[StationSet], datasets: list[Dataset],
                  sources: _LayoutSources | None = None) -> dict[str, Resolution]:
        """Resolution of every distance-based dataset by id (one that cannot be resolved is
        left out; its layer shows the error)."""
        if sources is None:
            sources = self._layout_sources(profile, datasets)
        out = {}
        for d in datasets:
            if is_map_dataset(d) or is_fill_kind(d.kind):
                continue
            try:
                out[d.id] = resolve(profile, sets, d, sources.layout)
            except Exception:  # nosec B112
                continue
        return out

    def layout(self, profile_id: str) -> ProfileLayout:
        """What the profile's in-line layout is resolved from (see ``ProfileLayout``)."""
        return self._layout_sources(self._profile(profile_id),
                                    self.store.datasets(profile_id)).layout

    def station_method(self, profile_id: str) -> str:
        """The profile's method code ("ert", "srt"), for the words its stations get."""
        return method_of([d.kind for d in self.store.datasets(profile_id)],
                         [s.method for s in self.store.station_sets(profile_id)])

    def electrodes(self, profile_id: str) -> Electrodes | None:
        """The profile's first station set ("imported"); without one, electrodes derived
        from the readings file, the typed spacing or the model's top (never stored); None
        when there is nothing to go on."""
        sets = self.store.station_sets(profile_id)
        if sets:
            first = topo_set(sets) or sets[0]        # the set the section's ticks use
            return Electrodes(np.asarray(first.numbers), np.asarray(first.chainage, float),
                              "imported")
        profile = self._profile(profile_id)
        if profile is None:
            return None
        datasets = self.store.datasets(profile_id)
        src = self._layout_sources(profile, datasets)
        lay = src.layout
        if src.readings is not None:
            dmap = resolve(profile, sets, src.readings, lay).map
            found = derived_electrodes(dmap, (0.0, 0.0), readings_x=lay.readings_x)
            if found is not None:
                return found
        if src.model is None:
            return None
        # a stated spacing starts at file distance 0, where inline_distances puts station 1
        return derived_electrodes(resolve(profile, sets, src.model, lay).map,
                                  (0.0, src.model_x_max), spacing=lay.spacing, guess=lay.guess)

    def fit(self, profile_id: str, dataset_id: str) -> FitReport | None:
        """How the pins of ``dataset_id`` fit (station numbers as labels); None when that
        dataset is not pinned."""
        profile = self._profile(profile_id)
        if profile is None:
            return None
        datasets = self.store.datasets(profile_id)
        d = next((d for d in datasets if d.id == dataset_id), None)
        if d is None or is_map_dataset(d) or is_fill_kind(d.kind):
            return None
        return resolve(profile, self.store.station_sets(profile_id), d,
                       self._layout_sources(profile, datasets).layout).fit

    def placement_note(self, profile_id: str) -> str:
        """Why the profile's known points are not used, or that it has no electrode
        positions at all; "" normally."""
        profile = self._profile(profile_id)
        datasets = self.store.datasets(profile_id)
        if profile is None or not datasets:
            return ""
        sets = self.store.station_sets(profile_id)
        for r in self._resolved(profile, sets, datasets).values():
            if r.note:
                return r.note
        if all(is_trace_kind(d.kind) or is_fill_kind(d.kind) for d in datasets):
            return ""                       # a processed section or a fill lacks nothing
        if not sets and self.electrodes(profile_id) is None:
            return NO_STATIONS_NOTE.format(word=station_words(self.station_method(profile_id))[0])
        return ""

    # -- the fill between a sounding entry's columns -----------------------------------------
    def fill_of(self, profile_id: str, layer_id: str) -> Dataset | None:
        """The profile's fill of the soundings of point layer ``layer_id``; None without."""
        return next((d for d in self.store.datasets(profile_id) if is_fill_kind(d.kind)
                     and (d.reader_options or {}).get("layer_id") == layer_id), None)

    def add_fill(self, profile_id: str, layer_id: str) -> Dataset:
        """Add the fill between the soundings of point layer ``layer_id`` to the profile as a
        model layer ("TEM soundings, filled"): saved in the store, drawn as cells, faded below
        the depth of investigation when a sounding has one. Raises ValueError when the profile
        has it already or the soundings are not among the context layers."""
        d = self._new_fill(profile_id, layer_id)
        self._told_style()
        self.notify_changed()
        return d

    def _new_fill(self, profile_id: str, layer_id: str) -> Dataset:
        """``add_fill`` without telling anyone (several are added in one go)."""
        import uuid

        from ..core.soundings import method_label
        if self.fill_of(profile_id, layer_id) is not None:
            raise ValueError(FILL_EXISTS)
        profile = self.store.profile(profile_id)
        setting, points = self._fill_soundings(profile, layer_id)
        if setting is None:
            raise ValueError(FILL_GONE)
        d = Dataset(uuid.uuid4().hex, profile_id, "", FILL_KIND, "", 0.0, "", FILL_READER,
                    {"layer_id": layer_id}, {}, quantity="resistivity", unit="ohm.m",
                    name=f"{method_label(setting.method)} soundings, filled")
        self.store.save_dataset(d)
        doi = any(p.doi is not None and np.isfinite(p.doi) for p in points)
        self._styles[d.id] = LayerStyle(mode="cells", fade_coverage=doi)
        return d

    def profiles_without_fill(self, layer_id: str) -> list[str]:
        """The profiles that show two or more soundings of point layer ``layer_id`` and have
        no fill of them yet (where Fill Between Soundings would offer it), in the store's
        order. A profile whose context cannot be gathered is left out. A profile whose
        context is not gathered yet is answered from the soundings alone
        (``shown_soundings_source``), all such profiles in one go."""
        out = []
        with self.store.reading():              # one open file for every profile's questions
            todo = [p for p in self.store.profiles() if self.fill_of(p.id, layer_id) is None]
            light: dict[str, list] = {}
            if self.shown_soundings_source is not None:
                try:
                    light = self.shown_soundings_source(
                        [p for p in todo if not self._gathered.has(p.id)], layer_id)
                except Exception:               # gathered one by one instead  # nosec B110
                    light = {}
            for profile in todo:
                if profile.id in light:
                    hidden = self.hidden_keys(profile.id)
                    if sum(1 for sid in light[profile.id]
                           if (layer_id, sid) not in hidden) >= 2:
                        out.append(profile.id)
                    continue
                try:
                    sets = self.sounding_sets(profile.id)
                except Exception:  # nosec B112
                    continue
                if any(lid == layer_id and n >= 2 for lid, _label, n, _d in sets):
                    out.append(profile.id)
        return out

    def add_fills(self, profile_ids, layer_id: str) -> list[Dataset]:
        """``add_fill`` on each of ``profile_ids`` (those that have it already or cannot
        get it are passed over), told once. The fills added."""
        added = []
        for pid in profile_ids:
            try:
                added.append(self._new_fill(pid, layer_id))
            except ValueError:
                continue
        if added:
            self._told_style()
            self.notify_changed()
        return added

    def sounding_sets(self, profile_id: str) -> list[tuple[str, str, int, float]]:
        """(point layer id, method label, soundings shown, search distance) of each sounding
        set the profile's section shows, in the order of the context layers; hidden
        soundings are not counted (as the fill counts them)."""
        from ..core.soundings import method_label
        profile = self._profile(profile_id)
        if profile is None:
            return []
        items = self._items(profile)
        hidden = self.hidden_keys(profile_id)
        out: dict[str, list] = {}
        for _entry, setting in sorted(items.sounding_views.items(), key=lambda kv: kv[0]):
            out.setdefault(setting.layer_id, [method_label(setting.method), 0,
                                              float(setting.distance)])
        for p in items.points:
            if p.kind == "sounding" and p.layer_id in out and borehole_key(p) not in hidden:
                out[p.layer_id][1] += 1
        return [(layer_id, label, n, distance)
                for layer_id, (label, n, distance) in out.items() if n > 0]

    def _fill_soundings(self, profile: Profile | None, layer_id: str) -> tuple:
        """(the entry's ``SoundingSetting``, its gathered soundings on ``profile`` that are not
        hidden there); (None, []) when the entry or its point layer is gone."""
        if profile is None:
            return None, []
        items = self._items(profile)
        setting = next((v for v in items.sounding_views.values() if v.layer_id == layer_id),
                       None)
        if setting is None or (self.layer_exists is not None and not self.layer_exists(layer_id)):
            return None, []
        hidden = self.hidden_keys(profile.id)
        return setting, [p for p in items.points if p.kind == "sounding"
                         and p.layer_id == layer_id and borehole_key(p) not in hidden]

    def _fill_token(self, profile: Profile | None, d: Dataset) -> tuple:
        """What a fill is built from, for the profile's build key: its soundings (count and
        a digest of where they are and their layers), the search distance and the gap."""
        setting, points = self._fill_soundings(profile, (d.reader_options or {}).get("layer_id"))
        gap = getattr(self._styles.get(d.id), "fill_gap", None)
        if setting is None:
            return None, gap
        digest = hashlib.sha1(usedforsecurity=False)
        for p in points:
            digest.update(np.array([p.s, p.offset, _number_or_nan(p.z_top),
                                    _number_or_nan(p.bottom), _number_or_nan(p.doi)]).tobytes())
            for a in (p.tops, p.values):
                digest.update(np.asarray(a if a is not None else [], dtype=float).tobytes())
                digest.update(b"|")
        return len(points), digest.hexdigest(), setting.distance, gap

    def _place_fill(self, profile: Profile | None, d: Dataset, surface: Surface | None):
        """(the fill's mesh, its z kind), or ``_Failed`` with why it is empty. Each sounding
        hangs from its own top, else from the profile's surface at its chainage; on a profile
        without heights every top is 0 and the mesh hangs from the drawn line by depth."""
        from ..core.numbers import fmt_trim
        from ..core.soundings import FillColumn, fill_mesh
        setting, points = self._fill_soundings(profile, (d.reader_options or {}).get("layer_id"))
        if setting is None:
            return _Failed(FILL_GONE)
        local = surface is None or surface.local
        columns = []
        for p in points:
            z = _number_or_nan(p.z_top)
            if local:
                z = 0.0
            elif not np.isfinite(z):
                z = float(np.interp(p.s, *surface.line))
            columns.append(FillColumn(p.s, p.offset, z,
                                      np.asarray(p.tops if p.tops is not None else [], float),
                                      np.asarray(p.values if p.values is not None else [], float),
                                      _number_or_nan(p.bottom), p.doi))
        mesh = fill_mesh(columns, self.style(d.id).fill_gap, d.quantity or "resistivity",
                         d.unit or "ohm.m")
        if mesh is None:
            # a removed layer table gives no soundings at all (the gatherer logs why)
            table = setting.log_layer_id
            if table and self.layer_exists is not None and not self.layer_exists(table):
                return _Failed(FILL_NO_LAYERS)
            # the gatherer skipped the entry (a renamed field, a broken layer) and logged why
            if not points and self.skipped_layers is not None and \
                    setting.layer_id in self.skipped_layers():
                return _Failed(FILL_UNREADABLE)
            return _Failed(FILL_TOO_FEW.format(distance=fmt_trim(setting.distance, 2)))
        return mesh, "depth" if local else "elevation"

    def fill_facts(self, d: Dataset):
        """What Dataset Info says of a fill (``core.dataset_info.FillFacts``); None when its
        soundings are gone."""
        from ..core.dataset_info import FillFacts
        from ..core.soundings import auto_gap, method_label
        layer_id = (d.reader_options or {}).get("layer_id", "")
        setting, points = self._fill_soundings(self._profile(d.profile_id), layer_id)
        if setting is None:
            return None
        typed = self.style(d.id).fill_gap
        if typed is not None:
            gap = typed
        elif len(points) >= 2:
            gap = auto_gap(np.array([p.s for p in points]))
        else:
            gap = None
        return FillFacts(layer_id, method_label(setting.method), len(points),
                         None if gap is None else float(gap), typed is not None)

    # -- layers ----------------------------------------------------------------------------
    def source_path(self, d: Dataset) -> str:
        """Absolute path of ``d``'s model file; a relative ``source_path`` is resolved
        against the store's folder, so a project folder can be moved as a whole."""
        return _source_path(self.store, d)

    def _read(self, d: Dataset, profile: Profile | None = None) -> readers.ReaderResult:
        """Reader result in data coordinates (map-coordinate files: in ``profile``'s
        chainage), cached per dataset until the file, the options or, for a map file, the
        profile's line change. Raises FileNotFoundError / ValueError / OSError."""
        job = self._job(d, profile)
        hit = self._cache.get(d.id)
        if hit is not None and hit[0] == job.key:
            self._cache.move_to_end(d.id)
            return hit[1]
        result = run_job(job)
        self.take(job, result)
        return result

    def _job(self, d: Dataset, profile: Profile | None) -> "ReadJob":
        """What reading ``d`` needs, worked out on the main thread (the distance function of
        a map file is made here). Raises FileNotFoundError / ValueError / OSError."""
        path, key = _read_key(self.store, d, profile)
        on_map = is_map_dataset(d)
        options = read_options(d.reader_options)
        if on_map:
            options["xy_to_distance"] = xy_to_distance_on(profile, _map_crs(d),
                                                          self.store.crs_authid)
        return ReadJob(d.id, d.name or d.id, "" if profile is None else (profile.name or ""),
                       path, d.reader or None, options, key,
                       _cache_file(self.store, d.id, key), d.profile_id or "",
                       dict(d.reader_options) if _own_placed(d) else None)

    def radar_reads(self, profile_id: str) -> tuple[Profile | None, list["RadarRead"]]:
        """The profile and what reading each of its radargrams needs (``RadarRead``), worked
        out on the main thread for a time slice, which reads them off it one by one and
        keeps none: the read as the section makes it (the same remembered read), the read
        held in memory when it is current, and the map from the file's distances to
        distances along the profile. One that cannot be prepared carries the reason."""
        profile = self._profile(profile_id)
        sets = self.store.station_sets(profile_id)
        datasets = self.store.datasets(profile_id)
        layout = None
        out = []
        for d in datasets:
            if not is_radar_kind(d.kind):
                continue
            try:
                job = self._job(d, profile)
                dmap = None
                if profile is not None and not is_map_dataset(d):
                    if layout is None:          # only models are read for it, and kept
                        layout = self._layout_sources(profile, datasets).layout \
                            if by_stations(d) else ProfileLayout()
                    dmap = resolve(profile, sets, d, layout).map
                hit = self._cache.get(d.id)
                held = hit[1] if hit is not None and hit[0] == job.key else None
                out.append(RadarRead(d, job, held, dmap, positions=own_positions(
                    d.reader_options or {}, job.path, d.reader, self.store.crs_authid)))
            except Exception as exc:            # named in the slice's report
                out.append(RadarRead(d, None, None, None, self._error_text(d, exc)))
        return profile, out

    def unread(self, profile_ids, every_channel: bool = False) -> list["ReadJob"]:
        """The reads ``profile_ids``' datasets still need (their current file, options and
        line are not in memory). A dataset that cannot be read is left out: drawing the
        section reports it. Of an array radar on a profile not open in the section only the
        channel shown is read (``_unread_channels``), unless ``every_channel`` (a profile
        about to be opened)."""
        out = []
        for pid in profile_ids:
            profile = self._profile(pid)
            left = set() if every_channel else self._unread_channels(pid)
            for d in self.store.datasets(pid):
                if is_fill_kind(d.kind) or d.id in left:    # a fill: from the soundings
                    continue
                try:
                    job = self._job(d, profile)
                except Exception:               # noqa: BLE001 - reported when drawn  # nosec B112
                    continue
                hit = self._cache.get(d.id)
                if (hit is None or hit[0] != job.key) and \
                        (job.dataset_id, job.key) not in self._failed:
                    out.append(job)
        return out

    def mark_failed(self, job: "ReadJob") -> None:
        """A background read of ``job`` failed: it is not offered again (the section reads
        it on the main thread, where the error is shown) until the file or options change."""
        self._failed.add((job.dataset_id, job.key))

    def take(self, job: "ReadJob", result: readers.ReaderResult) -> None:
        """Keep a read made elsewhere (a reading task) as ``job``'s result; reads used
        longest ago are let go beyond ``READS_BUDGET`` (``_trim_reads``)."""
        self._cache[job.dataset_id] = (job.key, result)
        self._cache.move_to_end(job.dataset_id)
        if job.profile_id:
            self._read_of[job.dataset_id] = job.profile_id
        self._trim_reads(keep=job.dataset_id)

    def _trim_reads(self, keep: str | None = None) -> None:
        """Let go of the reads used longest ago while those of profiles not open in the
        section take more than ``READS_BUDGET`` together: the read, its placement in its
        profile and what was worked out from it. The reads of the open profile (and
        ``keep``, the one just taken) stay. A read let go is read again (from the remembered
        read) when it is needed."""
        sizes = {did: _result_bytes(hit[1]) for did, hit in self._cache.items()
                 if not self._is_open_read(did)}
        total = sum(sizes.values())
        if total <= READS_BUDGET:
            return
        for did in list(sizes):                 # oldest first
            if total <= READS_BUDGET:
                break
            if did == keep:
                continue
            total -= sizes[did]
            self._let_go_read(did)

    def _is_open_read(self, dataset_id: str) -> bool:
        open_id = self.active_profile_id
        return open_id is not None and self._read_of.get(dataset_id) == open_id

    def _let_go_read(self, dataset_id: str) -> None:
        """Forget ``dataset_id``'s read and what holds its samples: its placement in its
        profile (placed again when needed), its pseudosection and model guess."""
        self._cache.pop(dataset_id, None)
        self._read_of.pop(dataset_id, None)
        self._guesses.pop(dataset_id, None)
        for k in [k for k in self._shown_meshes if k[0] == dataset_id]:
            del self._shown_meshes[k]
        for built in self._builds.values():
            if built.placed is not None:
                built.placed.pop(dataset_id, None)

    def _place(self, d: Dataset, dmap: DistanceMap | None,
               profile: Profile | None = None) -> tuple:
        """(``d``'s mesh in chainage, its z kind): file x through ``dmap`` (None for a
        map-coordinate file, whose x is already chainage), z as read. A trace section gives
        (its ``TraceSection`` in chainage with its traces in order, ``TRACES``; sorted here,
        once per placement, so that hanging it in ``_layer`` shares the samples)."""
        result = self._read(d, profile)
        if result.traces is not None:
            traces = result.traces
            return in_order(traces if dmap is None else traces.with_x(dmap)), TRACES
        base = result.mesh
        if base.readings is not None:
            base = self._shown_mesh(d, base)
        mesh = base if dmap is None else base.with_x(dmap)
        return mesh, d.reader_options.get("z_kind") or result.z_kind

    def _placed(self, profile: Profile | None, sets: list[StationSet],
                datasets: list[Dataset], only: list[Dataset] | None = None) -> dict:
        """Every dataset (of ``only`` when given) placed in chainage by id: ``_place``'s
        (mesh, z kind), or a ``_Failed`` with the message of what reading or placing it
        raised (that layer's error). The layout comes from all ``datasets``. A soundings fill
        is not among them (``_fills_of``)."""
        layout = None
        out = {}
        for d in datasets if only is None else only:
            if is_fill_kind(d.kind):
                continue
            if layout is None and profile is not None and not is_map_dataset(d):
                layout = self._layout_sources(profile, datasets).layout
            try:
                dmap = None
                if profile is not None and not is_map_dataset(d):
                    dmap = resolve(profile, sets, d, layout).map
                out[d.id] = self._place(d, dmap, profile)
            except Exception as exc:            # shown as the layer's error
                # only the message: the exception (its traceback, or a chained one's) holds
                # this frame and so ``out``, a cycle that keeps the meshes alive until the
                # garbage collector runs
                out[d.id] = _Failed(self._error_text(d, exc), _transient(exc),
                                    _missing_library(exc))
        return out

    def _load_mesh(self, d: Dataset, placed: tuple[SectionMesh, str],
                   surface: Surface | None) -> SectionMesh:
        """``d``'s placed mesh hung from ``surface``: a depth model directly, a local-height
        model as its depth below its own top; an elevation model is drawn as it is."""
        mesh, z_kind = placed
        if surface is None or z_kind not in ("depth", "local"):
            return mesh
        if z_kind == "local":
            mesh = mesh.below_top()
        return mesh.depth_to_elevation(*surface.line)

    def shown_value(self, d: Dataset, readings) -> str:
        """What a readings layer shows: the style's choice when the file has it, else misfit
        when it has calculated values, else measured."""
        wanted = self.style(d.id).shown
        if wanted in ("misfit", "calculated") and not readings.has_calculated:
            wanted = None
        if wanted in ("misfit", "measured", "calculated"):
            return wanted
        return "misfit" if readings.has_calculated else "measured"

    def _shown_mesh(self, d: Dataset, base: SectionMesh) -> SectionMesh:
        """The readings' pseudosection with the chosen value (cached per read result)."""
        from ..core.readings import readings_mesh
        shown = self.shown_value(d, base.readings)
        key = (d.id, id(base), shown)
        hit = self._shown_meshes.get(key)
        if hit is None:
            for k in [k for k in self._shown_meshes if k[0] == d.id and k[1] != id(base)]:
                del self._shown_meshes[k]              # an older read of this dataset
            hit = self._shown_meshes[key] = (base, readings_mesh(base.readings, shown))
        return hit[1]

    def _layer(self, d: Dataset, placed, surface: Surface | None,
               style: LayerStyle | None = None) -> SectionLayer:
        """``d``'s layer from its ``_placed`` entry (a placed mesh, or ``_Failed``), drawn
        with its own style, or with ``style`` (a channel of a group: the group's look)."""
        style = self.style(d.id) if style is None else style
        if isinstance(placed, _Failed):
            return SectionLayer(d, None, style, placed.message, missing_library=placed.missing)
        if placed[1] == TRACES:
            return self._trace_layer(d, placed[0], surface, style)
        try:
            mesh = self._load_mesh(d, placed, surface)
            if mesh.readings is not None and d.id not in self._readings_seen:
                self._readings_seen.add(d.id)
                style.mode = "points"              # a pseudosection: one marker per reading
                if starts_hidden(d, self.store.datasets(d.profile_id)):
                    style.visible = False          # don't cover the model; tick to show
            if style.scale is None:
                style.scale = _auto_scale(mesh, d)
        except Exception as exc:                # never raise from layers()
            return SectionLayer(d, None, style, self._error_text(d, exc),
                                missing_library=_missing_library(exc))
        return SectionLayer(d, mesh, style, None)

    def _trace_layer(self, d: Dataset, section: TraceSection, surface: Surface | None,
                     style: LayerStyle) -> SectionLayer:
        """``d``'s trace section (in chainage) hung in the profile: time zero (or depth zero)
        at the stored datum (``zero`` "datum"), else on the profile's surface at each trace
        (0 on an unknown profile), with sample depths from the stored velocity.

        ``zero`` "datum_ground": the section was moved to the datum with a replacement
        velocity; each trace is hung so that its ground time (``ground_time``) lies on the
        profile's surface at the trace. A profile without real heights (no surface, or a
        local one, as ``is_local`` reads it) has no ground to correct to.

        On the ground (``zero`` "ground" or "datum_ground") the ground at the traces is
        averaged over the stored ``ground_smoothing`` metres of chainage (missing: 0, as
        sampled); the ground line drawn is never smoothed.

        The sample at the stored ``time_zero`` (s; a radargram without one: the time zero its
        file states, else 0) is the one hung on the top; the samples before it are not drawn,
        nor are the leading samples the reader says are not data (``reserved_samples``). A
        radargram's velocity cannot be above the speed of light."""
        options = d.reader_options or {}
        zero = options.get("zero")
        velocity = Velocity.from_options(options)
        try:
            time_zero = self._time_zero(d)
            if is_radar_kind(d.kind) and velocity.value is not None and \
                    velocity.value > C_M_PER_NS * 1e9:
                raise _Plain(f"{BAD_RADAR_VELOCITY} {SET_IN_INFO}")
            if zero in ("datum", "datum_ground"):
                datum = _number_or_nan(options.get("datum"))
                if not np.isfinite(datum):
                    raise _Plain(NO_DATUM_TEXT)
                z_top = datum
            elif surface is None:
                z_top = 0.0
            else:
                z_top = smoothed_ground(section.x, np.interp(section.x, *surface.line),
                                        options.get("ground_smoothing") or 0.0)
            live_from = None
            try:
                if zero == "datum_ground":
                    z_top, live_from = self._ground_top(section, surface, datum, velocity,
                                                        options.get("replacement_velocity"),
                                                        options.get("ground_smoothing") or 0.0)
                placed = place(section, z_top, velocity, live_from, time_zero=time_zero,
                               data_start=_reserved(self._read_provenance(d)))
            except ValueError as exc:
                if str(exc) == NO_VELOCITY:
                    raise _Plain(NO_VELOCITY_TEXT) from None
                if str(exc) in (TIMES_DO_NOT_INCREASE, TURNS_BACK, BEYOND_RECORD,
                                NO_DEPTH_TIME_ZERO):
                    raise _Plain(f"{exc} {SET_IN_INFO}") from None
                raise
            if style.scale is None:             # the layer's first look
                if is_radar_kind(d.kind) and not style.gain.active():
                    prov = self._read_provenance(d)
                    window = _number_or_nan(prov.get("window"))
                    if not np.isfinite(window):
                        window = section.n_samples * section.step
                    style.gain = replace(radar_gain(prov.get("frequency_mhz"), window),
                                         show_muted=style.gain.show_muted)
                style.scale = _trace_scale(placed, style)
        except Exception as exc:                # never raise from layers()
            return SectionLayer(d, None, style, self._error_text(d, exc),
                                missing_library=_missing_library(exc))
        return shown_layer(SectionLayer(d, None, style, None, placed,
                                        level_cache=self._level_cache(d)))

    def _read_provenance(self, d: Dataset) -> dict:
        """What the reader recorded for ``d``: the read held in memory (it is current), else
        what was stored when the dataset was added."""
        hit = self._cache.get(d.id)
        provenance = getattr(hit[1], "provenance", None) if hit is not None else None
        return provenance if isinstance(provenance, dict) else (d.provenance or {})

    def _time_zero(self, d: Dataset) -> float:
        """``d``'s time zero (s): the stored ``time_zero``; a radargram without one takes the
        time zero its file states (``time_zero_file``), else 0. Never estimated here (the
        estimate is offered in the dialogs)."""
        value = (d.reader_options or {}).get("time_zero")
        if value is None and is_radar_kind(d.kind):
            value = self._read_provenance(d).get("time_zero_file")
        if value is None:
            return 0.0
        tz = _number_or_nan(value)
        if not np.isfinite(tz):
            raise _Plain(f"{NOT_A_TIME_ZERO} {SET_IN_INFO}")
        return tz

    @staticmethod
    def _ground_top(section: TraceSection, surface: Surface | None, datum: float,
                    velocity: Velocity, replacement,
                    smoothing: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """(time zero, first sample of the earth) of each trace of a section corrected to the
        ground: the ground at the trace (the surface sampled as a "ground" section samples
        it, averaged over ``smoothing`` m) plus the depth that the trace's ground time reaches
        with ``velocity``; and the first sample at or after that ground time (the samples
        before it lie above the ground line and are not drawn)."""
        if surface is None or surface.local:
            raise _Plain(NO_GROUND_TEXT)
        replacement = _number_or_nan(replacement)
        if not (np.isfinite(replacement) and replacement > 0):
            raise _Plain(NO_REPLACEMENT_TEXT)
        if section.domain != "time":
            raise _Plain("A depth section cannot be corrected to the ground. Hang it at a "
                         "fixed height or on the ground.")
        ground = smoothed_ground(section.x, np.interp(section.x, *surface.line), smoothing)
        t = ground_time(datum, ground, replacement)
        # a sample exactly at the ground time is earth (a hair of tolerance for rounding)
        first = np.ceil((t - section.first) / section.step - 1e-6)
        live_from = np.clip(first, 0, section.n_samples).astype(np.int64)
        return ground + depth_at(section, velocity, t), live_from

    def _level_cache(self, d: Dataset) -> tuple | None:
        """(folder, read key text) for ``d``'s picture levels: beside the remembered reads,
        keyed by the read held in memory; None without one."""
        hit = self._cache.get(d.id)
        if hit is None:
            return None
        try:
            return cache_folder(self.store), repr(hit[0])
        except (TypeError, ValueError, AttributeError):
            return None

    def _error_text(self, d: Dataset, exc: BaseException) -> str:
        """The plain message a layer shows for what reading, placing or hanging raised."""
        from ..libs import MissingLibrary
        if isinstance(exc, MissingLibrary) or is_fill_kind(d.kind):
            return str(exc)
        src = self.source_path(d)
        if isinstance(exc, _Plain):
            return f"{os.path.basename(src)}: {exc}"
        if isinstance(exc, FileNotFoundError):
            return plain_error(FileNotFoundError(2, "No such file", src), src)
        if isinstance(exc, OSError) and not isinstance(exc, ValueError):
            return plain_error(OSError(f"cannot read the file ({exc.strerror or exc})"), src)
        return plain_error(exc, src)

    def _assemble(self, profile_id: str, settle: bool = True):
        """(layers, station sets, surface): every dataset placed in chainage first, then the
        surface worked out from the placed meshes, then depth and local models hung from it.
        The placement and the surface are the profile's cached ones (``_build``); the layers
        come in the user's drawing order (``ordered``), which never changes the surface.
        Without ``settle`` the shown channel of an array whose other channels are not read
        gets no colour limits of its swath (``_settle_clip`` reads them all): for the ties,
        which take no picture of a radargram."""
        built = self._build(profile_id)
        placed = {**self._placed_of(built), **self._fills_of(built)}
        surface = self._surface_of(built)
        group, by_id = self._channel_info(profile_id, built.datasets)
        if group is None or profile_id in self._separate:
            layers = [self._layer(d, placed[d.id], surface)
                      for d in self.ordered(profile_id, built.datasets)]
            return layers, built.sets, surface
        # the channels of an array: one look, the shown channel's, and only that one drawn.
        # Its layer is made first, so that a first look (the automatic scale and gain) is
        # set in its style before the others take it
        shown = by_id[group.current.dataset_id]
        made = {shown.id: self._layer(shown, placed[shown.id], surface)}
        layers = []
        unread = False
        for d in self.ordered(profile_id, built.datasets):
            if d.id not in made and group.index_of(d.id) is not None:
                style = self._member_style(group, by_id, d)
                if d.id in placed:
                    made[d.id] = self._layer(d, placed[d.id], surface, style)
                else:                           # not read for a profile that is not open
                    made[d.id] = SectionLayer(d, None, style, None)
                    unread = True
            layers.append(made[d.id] if d.id in made
                          else self._layer(d, placed[d.id], surface))
        if unread:
            if settle:
                self._settle_clip(built, group, by_id, made, surface)
        else:
            self._share_clip(group, by_id, made)
        return layers, built.sets, surface

    @staticmethod
    def _share_clip(group: ChannelGroup, datasets: dict, made: dict) -> None:
        """Give the layers of ``group``'s channels (``made``, by dataset id) their ``Swath``:
        those that were read, in the group's order, each as it is drawn."""
        swath, members = _swath_of_layers(group, datasets, made)
        for la in members if swath is not None else ():
            la.swath = swath

    def _settle_clip(self, built: _Built, group: ChannelGroup, datasets: dict, made: dict,
                     surface: Surface | None) -> None:
        """Give the shown channel's layer (in ``made``) of a profile whose other channels are
        not read (``_unread_channels``) a settled ``Swath``: the colour limits at its clip
        percent that the swath of all its channels has (``_share_clip``), worked out once
        and remembered by what they depend on (``_clip_key``), so that the channels' samples
        need not be kept."""
        from .display_render import _values_key
        la = made[group.current.dataset_id]
        percent = la.style.clip_percent
        if percent is None or la.error is not None or la.traces is None:
            return                              # no clip: the swath is not asked
        key = self._clip_key(built, group, datasets, surface)
        hit = self._swath_clips.get((key, percent), _NOT_KNOWN)
        if hit is _NOT_KNOWN:
            hit = self._work_out_clip(built, group, datasets, made, surface, percent)
            self._swath_clips[(key, percent)] = hit
            while len(self._swath_clips) > 4096:
                self._swath_clips.popitem(last=False)
        else:
            self._swath_clips.move_to_end((key, percent))
        if hit:
            la.swath = Swath((), key=(("settled", key), _values_key(la)),
                             limits={percent: hit})

    def _clipped_at(self, profile_id: str, la: SectionLayer) -> SectionLayer:
        """``la`` (a plate frame's layer, styled by its look) with a settled swath that also
        holds the colour limits at the look's clip percent, as the swath of all channels
        gives them at any percent; any other layer as it is."""
        swath, percent = la.swath, la.style.clip_percent
        if swath is None or swath.limits is None or percent is None or \
                percent in swath.limits or la.traces is None:
            return la
        built = self._build(profile_id)
        group, by_id = self._channel_info(profile_id, built.datasets)
        if group is None or group.current.dataset_id != la.dataset.id:
            return la
        surface = self._surface_of(built)
        key = self._clip_key(built, group, by_id, surface)
        hit = self._swath_clips.get((key, percent), _NOT_KNOWN)
        if hit is _NOT_KNOWN:
            hit = self._work_out_clip(built, group, by_id, {la.dataset.id: la}, surface,
                                      percent)
            self._swath_clips[(key, percent)] = hit
        if not hit:
            return la
        return replace(la, swath=Swath((), key=swath.key, limits={**swath.limits,
                                                                    percent: hit}))

    def _clip_key(self, built: _Built, group: ChannelGroup, datasets: dict,
                  surface: Surface | None) -> str:
        """What the colour limits of a swath depend on besides the clip percent, without
        reading its channels: the profile's line, station sets and datasets with their files
        and options (``_inputs_key``), the channels in order with the display options each
        is drawn with, the surface the channels hang from and the read format."""
        looks = []
        for c in group.channels:
            if c.dataset_id in datasets:
                style = self._member_style(group, datasets, datasets[c.dataset_id])
                looks.append((c.dataset_id, repr(style.gain), repr(style.max_depth)))
        ground = None if surface is None else (
            surface.kind, bool(surface.local), _array_key(np.asarray(surface.line[0], float)),
            _array_key(np.asarray(surface.line[1], float)))
        text = repr((built.key, group.current.dataset_id, looks, ground, READ_FORMAT))
        return hashlib.sha1(text.encode("utf-8", "replace"), usedforsecurity=False).hexdigest()

    def _work_out_clip(self, built: _Built, group: ChannelGroup, datasets: dict, made: dict,
                       surface: Surface | None, percent: float) -> tuple | None:
        """The colour limits at ``percent`` of the swath of ``group``'s channels as
        ``_share_clip`` makes it: the channels not read are read and placed (held only while
        the limits are worked out: their reads are let go and their placements never kept),
        drawn as the section would draw them, and their values sampled as for any swath (``display_render.
        swath_limits``: of each a bounded selection of its traces). None when fewer than two
        channels could be read."""
        from .display_render import swath_limits
        profile = built.profile
        held = set(self._cache)
        layers = dict(made)
        layout = None
        try:
            for c in group.channels:
                d = datasets.get(c.dataset_id)
                had = layers.get(c.dataset_id)
                if d is None or (had is not None and (had.traces is not None
                                                      or had.error is not None)):
                    continue                    # drawn already, or failed as drawn
                try:
                    dmap = None
                    if profile is not None and not is_map_dataset(d):
                        if layout is None:
                            layout = self._layout_sources(profile, built.datasets).layout
                        dmap = resolve(profile, built.sets, d, layout).map
                    placed = self._place(d, dmap, profile)
                except Exception as exc:        # left out of the swath, as when drawn
                    placed = _Failed(self._error_text(d, exc))
                layers[d.id] = self._layer(d, placed, surface,
                                           self._member_style(group, datasets, d))
            swath, _members = _swath_of_layers(group, datasets, layers)
            return None if swath is None else swath_limits(swath, percent)
        finally:
            for did in [i for i in self._cache if i not in held]:
                self._cache.pop(did, None)
                self._read_of.pop(did, None)

    def layers(self, profile_id: str) -> list[SectionLayer]:
        return self._assemble(profile_id)[0]

    # -- context and ties ------------------------------------------------------------------
    def _items(self, profile: Profile) -> ContextItems:
        """What ``context_source`` gathers for ``profile`` (no ties); cached until
        ``notify_changed()``, failures recorded in ``context_errors``."""
        return self._gathered.items(profile, self.on_context_error)

    def ties(self, profile_id: str, defer: bool | None = None) -> list[Tie]:
        """Ties with every other profile in the store, columns from that profile's visible
        layers. Cached until ``notify_changed()`` or a new ``near_miss``."""
        from .ties_data import build_ties       # ties_data imports this module
        hit = self._ties.get(profile_id)
        if hit is not None and hit[0] == self.near_miss:
            return hit[1]
        defer = self.on_unread_ties is not None if defer is None else defer
        waiting: list[str] = []

        def layers_of(pid: str) -> list:
            # a radargram or reflection section gives no ground column (``build_ties`` takes
            # meshes only): a profile with nothing else is neither read nor assembled
            if all(is_trace_kind(d.kind) for d in self.store.datasets(pid)):
                return []
            if defer and self.unread([pid]):
                waiting.append(pid)
                return []
            return self._assemble(pid, settle=False)[0]
        # a profile without heights is not compared: its z means nothing next to another's
        ties = [] if self.is_local(profile_id) else [
            t for t in build_ties(profile_id, self.store.profile_lines(), self.near_miss,
                              layers_of)
            if not self.is_local(t.other_id)]
        if waiting:                             # partial: asked again once those are read
            self.on_unread_ties(waiting)
            return ties
        self._ties[profile_id] = (self.near_miss, ties)
        return ties

    def has_dem(self, profile_id: str) -> bool:
        """True when the gathered context has a DEM; cheap (cached, no ties)."""
        profile = self._profile(profile_id)
        return profile is not None and self._items(profile).dem is not None

    def context(self, profile_id: str, include_hidden: bool = False,
                defer: bool | None = None, ties: bool = True) -> ContextItems | None:
        """Gathered context with the ties, in forward chainage; None for an unknown
        profile. Boreholes hidden in this profile are left out unless ``include_hidden``
        (the borehole viewer shows them faded). Without ``ties`` the ties are not built
        (they read the models of every crossing profile). Shares the cached data:
        read-only."""
        profile = self._profile(profile_id)
        if profile is None:
            return None
        # the part on the profile: a note kept beyond its ends is not drawn
        notes = on_profile([n for n in self.store.field_notes(profile_id) if n.shown],
                           profile.chainage.length) if self.show_field_notes else []
        items = replace(self._items(profile), ties=self.ties(profile_id, defer) if ties else [],
                        field_notes=notes)
        if self.note_looks is not None and notes:
            try:
                items = replace(items, note_looks=self.note_looks())
            except Exception:                   # a broken layer: the default look  # nosec B110
                pass
        hidden = set() if include_hidden else self.hidden_keys(profile_id)
        if hidden:
            items = replace(items, points=[p for p in items.points
                                           if borehole_key(p) not in hidden])
        return items

    def profiles_showing_boreholes(self, profile_ids) -> set[str]:
        """Those of ``profile_ids`` whose section draws a borehole: near the line, not
        hidden there, not a local section. The ties are not built (they read the crossing
        profiles' models); a profile whose context is not gathered yet is answered from the
        borehole layers alone (``borehole_source``), all such profiles in one go: gathering
        whole contexts read live geology strips and the DEM too, a minute on a big project."""
        out, light = set(), []
        for pid in profile_ids:
            profile = self._profile(pid)
            if profile is None or self.is_local(pid):
                continue
            if self.borehole_source is not None and not self._gathered.has(pid):
                light.append(profile)
                continue
            hidden = self.hidden_keys(pid)
            if any(p.kind == "borehole" and borehole_key(p) not in hidden
                   for p in self._items(profile).points):
                out.add(pid)
        if light:
            keys = self.borehole_source(light)
            for profile in light:
                hidden = self.hidden_keys(profile.id)
                if any(k is None or k not in hidden for k in keys.get(profile.id, [])):
                    out.add(profile.id)
        return out

    def profiles_showing_soundings(self, profile_ids) -> set[str]:
        """Those of ``profile_ids`` whose section draws a sounding: near the line and not
        hidden there (a local section draws them too). A profile whose context is not
        gathered yet is answered from the point layers alone (``sounding_source``), all such
        profiles in one go, as ``profiles_showing_boreholes`` does."""
        out, light = set(), []
        for pid in profile_ids:
            profile = self._profile(pid)
            if profile is None:
                continue
            if self.sounding_source is not None and not self._gathered.has(pid):
                light.append(profile)
                continue
            hidden = self.hidden_keys(pid)
            if any(p.kind == "sounding" and borehole_key(p) not in hidden
                   for p in self._items(profile).points):
                out.add(pid)
        if light:
            keys = self.sounding_source(light)
            for profile in light:
                hidden = self.hidden_keys(profile.id)
                if any(k is None or k not in hidden for k in keys.get(profile.id, [])):
                    out.add(profile.id)
        return out

    def drawn_context(self, profile_id: str, include_hidden: bool = False,
                      ties: bool = True) -> ContextItems | None:
        """``context`` as the section draws it: a local section (``is_local``) leaves out
        the DEM line and the boreholes (``without_heights``), and soundings whose shown fill
        is drawn without their columns are left out (``without_fill_columns``); otherwise
        unchanged. Used wherever the context is hovered, snapped to, picked or listed;
        without ``ties`` by the export, which has no use for them."""
        items = self.context(profile_id, include_hidden, ties=ties)
        if items is not None and any(p.kind == "sounding" for p in items.points):
            try:
                items = without_fill_columns(items, self.layers(profile_id))
            except Exception:                   # a broken layer must not hide the context  # nosec B110
                pass
        if items is not None and self.is_local(profile_id):
            items = without_heights(items)[0]
        return items

    def hidden_keys(self, profile_id: str) -> set[tuple[str, str]]:
        """(layer id, id) of the boreholes and soundings hidden in ``profile_id``'s
        section."""
        return self.store.hidden_boreholes(profile_id)

    def set_boreholes_hidden(self, profile_id: str, keys, hidden: bool) -> None:
        """Hide or show boreholes in one profile's section (and its plates), then redraw."""
        self.store.set_boreholes_hidden(profile_id, keys, hidden)
        self.notify_redraw()

    def snapshot(self, profile_id: str, reverse: bool = False, look=None) -> SectionSnapshot:
        """Detached plain-data copy for a generator thread. ``reverse`` mirrors chainage
        (s -> length - s) for a profile curve drawn end-to-start. ``look`` (a plate frame's
        ``core.plates.FrameLook``) replaces the panel's look: only its models, with its scale,
        mode and opacity; its interpretation version; boreholes, notes, context as it says.
        The store is asked in one pass (``ProjectStore.reading``)."""
        with self.store.reading():
            return self._snapshot(profile_id, reverse, look)

    def _snapshot(self, profile_id: str, reverse: bool, look) -> SectionSnapshot:
        layers, sets, surface = self._assemble(profile_id)
        if look is not None and self.finish_context_fetches is not None:
            profile = self._profile(profile_id)
            if profile is not None:
                self._items(profile)            # starts the strip fetches it needs
                if self.finish_context_fetches():
                    self._gathered.clear()      # gathered again, with the strips now in
        topo = None if surface is None else surface.line
        local = surface is not None and surface.local
        if look is not None:
            layers = [self._clipped_at(profile_id, la)
                      for la in _layers_for_look(layers, look)]
        electrodes = self.electrodes(profile_id)
        # heights: plain z, unchanged by mirroring; NaN for derived electrodes
        stations, heights = station_marks(sets, electrodes)
        if topo is not None:
            topo = (topo[0].copy(), topo[1].copy())
        layers = [replace(la, style=_copy_style(la.style)) for la in layers]
        coverage = _coverage(sets, electrodes)
        # a plate waits for every crossing profile; the panel does not
        context = copy.deepcopy(self.context(profile_id,
                                             defer=False if look is not None else None))
        if look is not None and context is not None:
            # the plate's own notes switch, not the panel's
            notes = on_profile([n for n in self.store.field_notes(profile_id) if n.shown],
                               self.store.profile(profile_id).chainage.length)
            context = _context_for_look(replace(context, field_notes=notes), look)
            if context.field_notes and not context.note_looks and self.note_looks:
                try:                            # the panel's notes are off: no looks yet
                    context = replace(context, note_looks=self.note_looks())
                except Exception:  # nosec B110
                    pass
        if context is not None:
            context = without_fill_columns(context, layers)
        local_reason = ""
        if local and context is not None:
            context, left_out = without_heights(context)
            local_reason = LOCAL_REASON if left_out else ""
        if reverse:
            length = self.store.profile(profile_id).chainage.length
            for la in layers:
                if la.mesh is not None:
                    la.mesh = la.mesh.with_x(lambda x: length - x)
                if la.traces is not None:
                    la.traces = _mirrored_traces(la.traces, length)
                    la.whole_traces = None      # the shown part is mirrored; the rest unused
            if topo is not None:
                topo = (length - topo[0][::-1], topo[1][::-1].copy())
            stations = [(length - s, label) for s, label in stations]
            if coverage is not None:
                coverage = (length - coverage[1], length - coverage[0])
            if context is not None:
                context = context.mirrored(length)
        snap = SectionSnapshot(profile_id, layers, topo, stations, coverage, context, heights,
                               surface is not None and surface.kind == "dem",
                               electrode_kind="none" if electrodes is None else electrodes.kind,
                               local=local,
                               surface_kind="stations" if surface is None else surface.kind,
                               local_reason=local_reason,
                               ground_note=self.ground_note(profile_id))
        version = None if look is None else (look.interp_version or self._latest_version())
        self._add_interpretation(snap, profile_id, reverse, version, compare=look is None)
        return snap

    def _latest_version(self) -> str | None:
        return self.store.current_version().id if self.store.has_interpretation() else None

    def store_has_profile(self, profile_id: str) -> bool:
        return self._profile(profile_id) is not None

    def shown_interp_version(self) -> str | None:
        if not self.store.has_interpretation():
            return None
        return self.interp_version_id or self.store.current_version().id

    def _add_interpretation(self, snap: SectionSnapshot, profile_id: str, reverse: bool,
                            version: str | None = None, compare: bool = True) -> None:
        """``compare``: the panel's snapshot (with its compared version); False for a plate
        frame's, which draws the models its look names."""
        panel = compare
        version = version or self.shown_interp_version()
        if version is None:
            if panel:
                self._note_hidden(profile_id, {})
            return
        from ..core.interp_cross import crossing_marks
        pieces = self.store.pieces(version, profile_id)
        crossings, others = [], {}
        try:
            ties = self.ties(profile_id)
        except Exception:                       # ties must never block the section
            ties = []
        if ties:                                # the crossing profiles' pieces in one question
            others = {tie.other_id: [] for tie in ties}
            for p in self.store.pieces_on(version, others):
                others[p.profile_id].append(p)
        for tie in ties:
            marks = crossing_marks(others[tie.other_id], tie.s_other, self.near_miss)
            if marks:
                crossings.append((tie.s, marks))
        compare_id = self.interp_compare_version_id if compare else None
        compare = []
        if compare_id and compare_id != version and any(
                v.id == compare_id for v in self.store.versions()):
            compare = self.store.pieces(compare_id, profile_id)
        if not pieces and not crossings and not compare:
            if panel:
                self._note_hidden(profile_id, {})
            return
        marked = {m.piece_id for _s, marks in crossings for m in marks}
        other_pieces = [p for ps in others.values() for p in ps if p.id in marked]
        from .interp_render import hidden_reasons, piece_symbols, twin_features
        features = {f.id: f for f in self.store.features(version)}
        if compare:
            features.update({f.id: f for f in self.store.features(compare_id)})
        layers = self.interp_layers() if self.interp_layers is not None else {}
        current_id = self.store.current_version().id
        if panel:
            # the panel leaves out what is switched off in QGIS's Layers panel: the layers
            # hold the current version only, so a frozen one shows as it is
            hidden = {}
            if version == current_id and layers:
                try:
                    hidden = hidden_reasons(pieces + other_pieces, features, layers)
                except Exception:               # never blocks the section: all drawn
                    hidden = {}
            snap.interp_hidden = hidden
            own = {p.id for p in pieces}
            self._note_hidden(profile_id, {k: v for k, v in hidden.items() if k in own})
        frozen = [f for f in features.values() if f.version_id != current_id]
        twins = twin_features(frozen, self.store.features(current_id)) if frozen else {}
        snap.interp_symbols = piece_symbols(pieces + other_pieces + compare, features, layers,
                                            twins)
        if reverse:
            length = self.store.profile(profile_id).chainage.length
            for p in pieces + compare:
                p.vertices = [(length - s, z) for s, z in p.vertices]
            crossings = [(length - s, marks) for s, marks in crossings]
        snap.interpretation, snap.interp_features = pieces, features
        snap.interp_crossings, snap.interp_compare = crossings, compare
        snap.interp_channels = self.piece_channels(profile_id, pieces)
        if snap.interp_channels:
            shown = self.shown_channel(profile_id)
            snap.channel_shown = None if shown is None or not panel else shown.dataset_id
            if not panel and not set(self.channels(profile_id).ids) & {
                    la.dataset.id for la in snap.layers if la.style.visible}:
                snap.interp_channels = {}       # a plate without any channel: none is paler

    def identify(self, profile_id: str, s: float, z: float) -> list[dict]:
        """Values at forward profile chainage ``s`` (0 at the profile's first vertex) and
        elevation ``z``. The profile source's ``results.identify`` takes *canvas*
        distance instead, which is mirrored (length - s) for a reversed curve."""
        return identify_layers(self.layers(profile_id), s, z)
