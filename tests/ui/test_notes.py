"""Notes, warnings and errors read on a light and on a dark theme: the palette's own text
colour with QGIS's icon in front, never a fixed colour; error and warning differ by icon."""
import re
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "groundwork_geophysics"


def _luminance(c) -> float:
    def channel(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(c.red()) + 0.7152 * channel(c.green()) + 0.0722 * channel(c.blue())


def contrast(a, b) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def dark_palette():
    from qgis.PyQt.QtGui import QColor, QPalette
    pal = QPalette()
    role = QPalette.ColorRole
    for r, c in ((role.Window, "#323232"), (role.WindowText, "#dcdcdc"), (role.Base, "#2a2a2a"),
                 (role.Text, "#dcdcdc"), (role.Button, "#3c3c3c"), (role.ButtonText, "#dcdcdc"),
                 (role.PlaceholderText, "#a0a0a0")):
        pal.setColor(r, QColor(c))
    return pal


def test_a_note_label_keeps_plain_text_with_room_for_its_icon(qgis_app):
    from qgis.PyQt.QtCore import Qt

    from groundwork_geophysics.ui.notes import ERROR, WARNING, NoteLabel, icon_size
    label = NoteLabel("Enter the velocity in m/s.\nThen the depth.", WARNING)
    assert label.text() == "Enter the velocity in m/s.\nThen the depth."
    assert label.textFormat() == Qt.TextFormat.PlainText and label.styleSheet() == ""
    assert label.contentsMargins().left() > icon_size(label.font())
    label.set_kind(ERROR)
    label.clear()
    assert label.text() == "" and label.kind() == ERROR
    label.set_kind(None)
    label.setText("a < b")
    assert label.text() == "a < b" and label.contentsMargins().left() == 0


def _icon_area(label):
    """The pixels of the icon place, as bytes."""
    from groundwork_geophysics.ui.notes import icon_size
    label.adjustSize()
    image = label.grab().toImage()
    size = icon_size(label.font())
    return bytes(image.copy(0, 0, size, size).constBits().asarray(size * size * 4))


def test_error_and_warning_differ_by_icon_also_side_by_side(qgis_app):
    """Qt's rich text showed the first icon it loaded for every note: an error looked like
    the warning before it. The icons are painted, each its own."""
    from groundwork_geophysics.ui.notes import ERROR, INFO, WARNING, NoteLabel, note_icon
    labels = {kind: NoteLabel("Something", kind) for kind in (WARNING, ERROR, INFO)}
    areas = {kind: _icon_area(label) for kind, label in labels.items()}
    assert len(set(areas.values())) == 3
    blank = NoteLabel("Something", None)
    assert _icon_area(blank) not in areas.values()
    for kind in labels:
        assert not note_icon(kind).isNull()


@pytest.mark.parametrize("dark", [False, True])
def test_a_note_reads_on_light_and_dark_palettes(qgis_app, dark):
    """The text takes the palette's WindowText; the muted hint its PlaceholderText."""
    from qgis.PyQt.QtGui import QPalette
    from qgis.PyQt.QtWidgets import QLabel

    from groundwork_geophysics.ui.notes import ERROR, NoteLabel, mute
    label = NoteLabel("Failed", ERROR)
    hint = QLabel("No datasets")
    mute(hint)
    if dark:
        for w in (label, hint):
            w.setPalette(dark_palette())
    window = label.palette().color(QPalette.ColorRole.Window)
    text = label.palette().color(label.foregroundRole())
    assert contrast(text, window) >= 4.5
    muted = hint.palette().color(hint.foregroundRole())
    assert hint.foregroundRole() == QPalette.ColorRole.PlaceholderText
    assert muted.isValid()


def test_no_fixed_text_colours_in_the_plugin():
    """No style sheet colour and no colour literal for a note, warning or error."""
    pattern = re.compile(r"(?<![-\w])color\s*:\s*(#|rgb|red|grey|gray|dark)")
    found = [f"{p.name}:{n}" for p in PLUGIN.rglob("*.py")
             for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
             if pattern.search(line)]
    assert found == []
