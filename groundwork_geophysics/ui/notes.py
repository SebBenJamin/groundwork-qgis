"""Notes, warnings and errors in the dialogs and the panel: the text in the palette's own text
colour with QGIS's info, warning or critical icon in front, so that it reads on a light and on
a dark QGIS theme and the kind is never told by a colour alone; muted hints in the palette's
placeholder colour. No colour is fixed here.

The icon is painted beside the text, not put into it as rich text: Qt's rich text keeps the
first icon it loaded and shows it for the others too."""
from __future__ import annotations

from qgis.PyQt.QtCore import QRect, Qt
from qgis.PyQt.QtGui import QFontMetrics, QPainter, QPalette
from qgis.PyQt.QtWidgets import QApplication, QLabel

INFO, WARNING, ERROR = "info", "warning", "error"
#: QGIS's own icons (theme "default") per kind
ICONS = {INFO: "mIconInfo.svg", WARNING: "mIconWarning.svg", ERROR: "mIconCritical.svg"}
GAP = 4                         # px between the icon and the text


def icon_size(font=None) -> int:
    """The icon's side in pixels: a little under the line height of ``font`` (the
    application's font), so it follows QGIS's font size."""
    return max(12, QFontMetrics(font or QApplication.font()).height() - 2)


def note_icon(kind: str):
    """QGIS's icon of ``kind`` as a ``QIcon``."""
    from qgis.core import QgsApplication
    return QgsApplication.getThemeIcon("/" + ICONS[kind])


def mute(label) -> None:
    """A hint drawn in the palette's placeholder colour (the theme's muted text)."""
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)


class NoteLabel(QLabel):
    """A plain-text label for a note, warning or error: drawn in the palette's text colour
    with QGIS's icon of ``kind`` before its first line (``None``: no icon)."""

    def __init__(self, text: str = "", kind: str | None = WARNING, parent=None):
        super().__init__(text, parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._kind = None
        self.set_kind(kind)

    def kind(self) -> str | None:
        return self._kind

    def set_kind(self, kind: str | None) -> None:
        """Another kind (or none): the room for the icon follows."""
        self._kind = kind
        margins = self.contentsMargins()
        room = icon_size(self.font()) + GAP if kind else 0
        self.setContentsMargins(room, margins.top(), margins.right(), margins.bottom())
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt's name)
        super().paintEvent(event)
        if not self._kind or not self.text():
            return
        size = icon_size(self.font())
        top = self.contentsRect().top() + max(0, (self.fontMetrics().height() - size) // 2)
        painter = QPainter(self)
        try:
            note_icon(self._kind).paint(painter, QRect(0, top, size, size))
        finally:
            painter.end()
