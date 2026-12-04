"""The own colour scale of a soundings entry (Colours: Own scale): edited with the section's
colour scale window (QGIS's ramp button, minimum, maximum, logarithmic, Auto)."""
from __future__ import annotations

from dataclasses import asdict
from typing import Callable

UNIT = "Ω·m"
TITLE = "Soundings colour scale"


def start_scale(setting, values):
    """The scale the window opens with: the entry's own, else the default resistivity scale
    over ``values`` (what the columns show until one is set)."""
    from ..core.context_settings import own_scale
    from ..section.sounding_draw import default_scale
    return own_scale(setting) or default_scale(values)


def edit_own_scale(setting, values, save: Callable[[dict], None], parent=None) -> None:
    """Open the colour scale window for ``setting``; every Apply and OK hands the scale (as
    the dict an entry stores) to ``save``."""
    from ..section.scale_dialog import ColorScaleDialog
    dlg = ColorScaleDialog(start_scale(setting, values), values=list(values) or None,
                           unit=UNIT, title=TITLE, parent=parent)
    dlg.auto_button.setToolTip("2nd to 98th percentile of the soundings' resistivities")
    dlg.applied.connect(lambda scale: save(asdict(scale)))
    dlg.exec()
    dlg.deleteLater()
