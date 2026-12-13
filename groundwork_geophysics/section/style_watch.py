"""Redraw the section when the user restyles one of the workbench's own QGIS layers (the
interpretation and field-note layers). Third-party context layers are watched by the context
gatherer; these are left out there (they are the plugin's own), so without this watch a new
style showed only after the profile was reopened.

Ticking or unticking an interpretation layer, a group above it or one of its legend entries
in QGIS's Layers panel is no restyle: only ``on_shown`` is told (the section draws the
interpretation again, lightly), at once.

Store writes reload these layers (``dataChanged``): not watched, the writer redraws anyway."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Callable

from qgis.PyQt.QtCore import QTimer

DEBOUNCE_MS = 300
_SIGNALS = ("rendererChanged", "styleChanged", "repaintRequested")
#: how many ``own_change`` blocks are open: their signals are not the user's restyling
_OWN = [0]


@contextmanager
def own_change():
    """The plugin itself reloads and re-categorizes its layers after an edit and redraws
    the section anyway: what the layers signal meanwhile is no restyle (it would draw the
    section, and fill the 3D layers, a second time)."""
    _OWN[0] += 1
    try:
        yield
    finally:
        _OWN[0] -= 1


def switched_off(layers, root) -> frozenset:
    """What of ``layers`` is switched off in QGIS's Layers panel (``root``, its layer tree):
    the ids of those not shown (their own tick or a group's off) and (layer id, legend key)
    of their unticked legend entries."""
    out = set()
    for layer in layers:
        try:
            node = root.findLayer(layer.id())
            if node is not None and not node.isVisible():
                out.add(layer.id())
            renderer = layer.renderer()
            if renderer is None:
                continue
            for item in renderer.legendSymbolItems():
                if item.isCheckable() and not renderer.legendSymbolItemChecked(item.ruleKey()):
                    out.add((layer.id(), item.ruleKey()))
        except RuntimeError:                    # a layer QGIS deleted meanwhile
            continue
    return frozenset(out)


class StyleWatch:
    def __init__(self, project, layers: Callable[[], list], on_change: Callable[[], None],
                 on_shown: Callable[[], None] | None = None,
                 shown_layers: Callable[[], list] | None = None):
        """``on_shown``: told instead of ``on_change`` when only what of ``shown_layers``
        (default: ``layers``) is ticked in the Layers panel changed; None: ``on_change``."""
        self.project, self._layers, self._on_change = project, layers, on_change
        self._on_shown = on_shown
        self._shown_layers = shown_layers or layers
        self._watched: list = []
        self._restyled = False                  # a renderer was set: a restyle, never a tick
        self._styled = False                    # a style or repaint signal of a watched layer
        self._off = self._switched_off()
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self._fire)
        project.layersAdded.connect(self._rewatch)
        project.layersRemoved.connect(self._rewatch)
        self._root = project.layerTreeRoot()
        self._root.visibilityChanged.connect(self._ticked)
        self._rewatch()

    def _switched_off(self) -> frozenset:
        try:
            return switched_off(list(self._shown_layers()), self.project.layerTreeRoot())
        except Exception:                       # store gone, project closing
            return frozenset()

    def _fire(self) -> None:
        off = self._switched_off()
        ticked, self._off = off != self._off, off
        restyled, styled = self._restyled, self._styled
        self._restyled = self._styled = False
        if restyled or (styled and not ticked):
            self._on_change()
        elif ticked:
            (self._on_shown or self._on_change)()

    def _changed(self, *_args) -> None:
        if not _OWN[0]:
            self._styled = True
            self._timer.start(0 if self._switched_off() != self._off else DEBOUNCE_MS)

    def _renderer_set(self, *_args) -> None:
        if not _OWN[0]:
            self._restyled = True
            self._changed()

    def _ticked(self, *_args) -> None:
        """A tick in the layer tree (any layer's or group's): the section follows when one
        of the interpretation layers came on or went off."""
        if not _OWN[0] and self._switched_off() != self._off:
            self._timer.start(0)

    def _slot(self, name: str):
        return self._renderer_set if name == "rendererChanged" else self._changed

    def _disconnect(self) -> None:
        for layer in self._watched:
            for name in _SIGNALS:
                try:
                    getattr(layer, name).disconnect(self._slot(name))
                except (TypeError, RuntimeError):     # already gone or not connected
                    pass
        self._watched = []

    def _rewatch(self, *_args) -> None:
        self._disconnect()
        try:
            layers = list(self._layers())
        except Exception:                             # store gone, project closing
            layers = []
        for layer in layers:
            for name in _SIGNALS:
                getattr(layer, name).connect(self._slot(name))
        self._watched = layers
        self._off = self._switched_off()

    def unload(self) -> None:
        for signal in (self.project.layersAdded, self.project.layersRemoved):
            try:
                signal.disconnect(self._rewatch)
            except (TypeError, RuntimeError):
                pass
        try:
            self._root.visibilityChanged.disconnect(self._ticked)
        except (TypeError, RuntimeError):
            pass
        self._disconnect()
        self._timer.stop()
