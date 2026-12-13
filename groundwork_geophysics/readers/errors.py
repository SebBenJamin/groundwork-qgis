"""Reader errors as the user reads them: the file named, plain words (no internal option or
parameter names), and the next step at the end."""
from __future__ import annotations

from pathlib import Path

NEXT_STEP = "Check that the file is a section model or data file, and its format."
#: the next step for a missing file whose layer is in the section (Add Data passes its own):
#: the entry of the layer's right-click menu (``section.layer_list.LOCATE_TEXT``)
MISSING_STEP = "Right-click the layer in the section panel and choose Locate File…"
#: internal phrasings -> plain words (applied to the message text)
_PLAIN = (
    ("All triangles were filtered out; increase max_edge or check the points",
     "no section could be built from its points (they are too far apart, or the file is not "
     "a model)"),
    ("z_kind must be one of", "unknown height meaning; expected one of"),
)
_STEPS = ("Check", "Choose", "Open", "Remove", "Pick", "Select", "Right-click")


def plain_error(exc: BaseException, path=None, next_step: str = NEXT_STEP,
                missing_step: str = MISSING_STEP) -> str:
    """One line for the user about ``exc`` while reading ``path``; ``missing_step`` ends the
    line of a missing file, ``next_step`` any other. A radar source naming one channel of a
    file ("…004.sgy|channel=3") is named by that file."""
    from .radar_info import file_of
    path = file_of(path) if path else path
    name = Path(path).name if path else ""
    if isinstance(exc, FileNotFoundError):
        where = getattr(exc, "filename", None) or (str(path) if path else "")
        missing = Path(where).name if where else name
        text = f"{missing}: file not found"
        if where:
            text += f" ({where})"
        if missing != name and name:
            text = f"{name}: {text}"
        return f"{text}. {missing_step}"
    text = str(exc).strip() or type(exc).__name__
    for internal, plain in _PLAIN:
        text = text.replace(internal, plain)
    text = text.replace("z_kind", "height meaning")
    if name and name not in text:
        text = f"{name}: {text}"
    text = text.rstrip(".") + "."
    last = text.rstrip(".").split(". ")[-1]
    if not last.startswith(_STEPS):
        text += f" {next_step}"
    return text
