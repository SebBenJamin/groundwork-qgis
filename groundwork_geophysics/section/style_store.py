"""The section styles of the models (colour scale, display mode, contours, interpolation,
coverage fade, opacity, shown or not; for reflection sections the clip and the display
options; for a soundings fill its gap), the drawing order of each profile's layers and the
channel each array radar shows, kept in the QGIS project so they survive saving and
reopening; a style copied from one model to every model of the same method."""
from __future__ import annotations

import json
from dataclasses import asdict, replace

from ..core.colors import ColorScale
from ..core.interpolators import Interpolation
from ..core.plates import ModelLook, model_look_from_dict
from ..core.trace_section import DisplayGain
from ..ids import LEGACY_ID

SCOPE = LEGACY_ID
STYLES_KEY = "section_styles"
#: profile id -> its dataset ids in drawing order, bottom first (JSON object)
ORDER_KEY = "section_layer_order"
#: profile id -> the channel its array radar shows and whether the channels are separate
#: layers (JSON object; ``channels_to_json``)
CHANNELS_KEY = "section_channels"


def look_of(dataset_id: str, style) -> ModelLook:
    """``style`` (a ``LayerStyle``) as a ``ModelLook`` (plain data, as plates keep it)."""
    return ModelLook(dataset_id, style.visible, style.opacity,
                     asdict(style.scale) if style.scale is not None else None,
                     style.mode, style.contour_step, style.grid_cell,
                     style.fade_coverage, style.coverage_threshold, style.fade_mode,
                     style.shown, list(style.contour_major), list(style.contour_minor),
                     None if style.interpolation.is_linear else style.interpolation.to_dict(),
                     style.clip_percent,
                     style.gain.to_dict() if style.gain.active() or style.gain.show_muted
                     else None, style.contour_colour, style.contour_width,
                     getattr(style, "max_depth", None), getattr(style, "fill_gap", None),
                     getattr(style, "fill_columns", True))


def styled(style, look: ModelLook):
    """``style`` with what ``look`` says (a stored scale that is no longer valid: the
    style's own)."""
    scale = style.scale
    if look.scale:
        try:
            scale = ColorScale(**look.scale)
        except (TypeError, ValueError):
            pass
    return replace(style, visible=look.visible, opacity=look.opacity, mode=look.mode,
                   scale=scale, contour_step=look.contour_step,
                   contour_major=tuple(look.contour_major),
                   contour_minor=tuple(look.contour_minor), grid_cell=look.grid_cell,
                   interpolation=Interpolation.from_dict(look.interpolation),
                   fade_coverage=look.fade_coverage,
                   coverage_threshold=look.coverage_threshold, fade_mode=look.fade_mode,
                   shown=look.shown if look.shown is not None else style.shown,
                   clip_percent=look.clip_percent, gain=DisplayGain.from_dict(look.gain),
                   contour_colour=look.contour_colour, contour_width=look.contour_width,
                   max_depth=look.max_depth, fill_gap=look.fill_gap,
                   fill_columns=look.fill_columns)


def styles_to_json(styles: dict) -> str:
    return json.dumps([asdict(look_of(i, s)) for i, s in sorted(styles.items())])


def styles_from_json(text: str) -> dict:
    """dataset id -> ``LayerStyle``; anything unusable is left out (never raises)."""
    from .data import LayerStyle
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    out = {}
    for d in data if isinstance(data, list) else []:
        look = model_look_from_dict(d)
        if look is not None:
            out[look.dataset_id] = styled(LayerStyle(), look)
    return out


def save_styles(project, styles: dict) -> None:
    """Write ``styles`` into ``project`` (marks it changed only when they changed)."""
    text = styles_to_json(styles)
    if project.readEntry(SCOPE, STYLES_KEY, "")[0] != text:
        project.writeEntry(SCOPE, STYLES_KEY, text)


def load_styles(project) -> dict:
    return styles_from_json(project.readEntry(SCOPE, STYLES_KEY, "")[0])


def layer_orders_to_json(orders: dict) -> str:
    """profile id -> dataset ids in drawing order, bottom first (profiles without one left
    out)."""
    return json.dumps({k: list(v) for k, v in sorted(orders.items()) if v})


def layer_orders_from_json(text: str) -> dict:
    """profile id -> dataset ids, bottom first; anything unusable is left out (never
    raises). An older project has no entry: no order, layers drawn as they were added."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: list(v) for k, v in data.items()
            if isinstance(k, str) and isinstance(v, list) and v
            and all(isinstance(i, str) for i in v)}


def save_layer_orders(project, orders: dict) -> None:
    """Write the layer orders into ``project`` beside the styles (marks it changed only when
    they changed)."""
    text = layer_orders_to_json(orders)
    if project.readEntry(SCOPE, ORDER_KEY, "{}")[0] != text:
        project.writeEntry(SCOPE, ORDER_KEY, text)


def load_layer_orders(project) -> dict:
    return layer_orders_from_json(project.readEntry(SCOPE, ORDER_KEY, "")[0])


def channels_to_json(settings: dict) -> str:
    """profile id -> {"shown": dataset id, "separate": true}, each only when set (profiles
    with neither left out)."""
    out = {}
    for pid, kept in sorted(settings.items()):
        entry = {}
        if kept.get("shown"):
            entry["shown"] = kept["shown"]
        if kept.get("separate"):
            entry["separate"] = True
        if entry:
            out[pid] = entry
    return json.dumps(out)


def channels_from_json(text: str) -> dict:
    """profile id -> {"shown": dataset id, "separate": True}; anything unusable is left out
    (never raises). An older project has no entry: every channel group shows its middle
    channel, as one layer."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    out = {}
    for pid, kept in (data.items() if isinstance(data, dict) else ()):
        if not isinstance(pid, str) or not isinstance(kept, dict):
            continue
        entry = {}
        if isinstance(kept.get("shown"), str) and kept["shown"]:
            entry["shown"] = kept["shown"]
        if kept.get("separate") is True:
            entry["separate"] = True
        if entry:
            out[pid] = entry
    return out


def save_channels(project, settings: dict) -> None:
    """Write which channel each array profile shows, and whether its channels are separate
    layers, into ``project`` beside the styles (marks it changed only when they changed)."""
    text = channels_to_json(settings)
    if project.readEntry(SCOPE, CHANNELS_KEY, "{}")[0] != text:
        project.writeEntry(SCOPE, CHANNELS_KEY, text)


def load_channels(project) -> dict:
    return channels_from_json(project.readEntry(SCOPE, CHANNELS_KEY, "")[0])


def same_method(store, dataset_id: str) -> list:
    """The other datasets, on every profile, of the same method (dataset type) and the same
    quantity and unit as ``dataset_id``: an ERT model's style never goes to a refraction
    model."""
    datasets = [d for p in store.profiles() for d in store.datasets(p.id)]
    source = next((d for d in datasets if d.id == dataset_id), None)
    if source is None:
        return []
    return [d for d in datasets if d.id != dataset_id and d.kind == source.kind
            and d.quantity == source.quantity and d.unit == source.unit]


def antenna_ratio(source_dataset, target_dataset) -> float | None:
    """f2 / f1 when both datasets are radargrams with known, different antenna frequencies
    (provenance ``frequency_mhz``), else None: the look is copied as it is."""
    from ..core.dataset_types import is_radar_kind

    def mhz(d):
        try:
            f = float((d.provenance or {}).get("frequency_mhz"))
        except (TypeError, ValueError):
            return None
        return f if f == f and 0 < f < float("inf") else None

    if not (is_radar_kind(source_dataset.kind) and is_radar_kind(target_dataset.kind)):
        return None
    f1, f2 = mhz(source_dataset), mhz(target_dataset)
    if f1 is None or f2 is None or f1 == f2:
        return None
    return f2 / f1


def follow_antenna(gain: DisplayGain | None, ratio: float | None) -> DisplayGain | None:
    """``gain`` for an antenna ``ratio`` times the frequency: the band-pass corners times
    ``ratio``, the dewow and AGC windows divided by it (they span periods of the antenna's
    frequency). The background window, in metres or traces, stays."""
    if gain is None or ratio is None:
        return gain

    def scaled(value, factor):
        return value * factor if value is not None and value > 0 else value

    return replace(gain, band_low=scaled(gain.band_low, ratio),
                   band_high=scaled(gain.band_high, ratio),
                   dewow_window=scaled(gain.dewow_window, 1 / ratio),
                   agc_window=scaled(gain.agc_window, 1 / ratio))


def applied(source, target, ratio: float | None = None):
    """``target`` (a ``LayerStyle``) with ``source``'s look; whether it is shown stays. With
    an antenna ``ratio`` (``antenna_ratio``) the frequency-bound display options follow the
    target's antenna (``follow_antenna``). A fill's gap stays the target's (a gap that suits
    one set of soundings fills nothing on another spaced wider)."""
    copy = replace(source, scale=None if source.scale is None else replace(source.scale),
                   gain=follow_antenna(source.gain, ratio))
    return replace(copy, visible=target.visible,
                   fill_gap=getattr(target, "fill_gap", None))
