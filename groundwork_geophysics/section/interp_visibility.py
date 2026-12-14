"""A piece drawn while its interpretation layer, a group above it or its symbol is switched off
in QGIS's Layers panel is saved as always but not drawn: one line says so and how to show it.
Nothing is switched on by itself (the Layers panel is the user's)."""
from __future__ import annotations

#: the panel's readout and QGIS's message bar; ``why`` from ``interp_render.hidden_reasons``
SAVED_HIDDEN = "Saved, but hidden: {why}."


def hidden_text(provider, piece, feature) -> str | None:
    """``SAVED_HIDDEN`` for ``piece`` (of ``feature``) when the Layers panel switches it
    off, else None. Asks only the layers, not the store."""
    from .interp_render import hidden_reasons
    layers = provider.interp_layers() if provider.interp_layers is not None else {}
    if not layers:
        return None
    why = hidden_reasons([piece], {feature.id: feature}, layers).get(piece.id)
    return SAVED_HIDDEN.format(why=why) if why else None


def say_if_hidden(ctl, piece, feature) -> None:
    """After a new piece: the line in the panel's readout and in QGIS's message bar (as
    information) when it was saved but is switched off. Never raises."""
    try:
        dock = ctl.dock
        text = hidden_text(dock.provider, piece, feature)
        if text is None or not any(p.id == piece.id for p in ctl.current_pieces()):
            return                              # drawn, or not saved (said already)
    except Exception:                           # noqa: BLE001 - only a message
        return
    dock.readout.setText(text)
    try:
        from qgis.utils import iface

        from ..ids import NAME
        if iface is not None:
            iface.messageBar().pushInfo(NAME, text)
    except Exception:                           # no QGIS window (tests, a closed bar)  # nosec B110
        pass
