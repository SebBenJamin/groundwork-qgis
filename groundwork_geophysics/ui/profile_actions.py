"""Profile Properties and delete profile: the small dialogs (the plugin does the work and the refresh)."""
from __future__ import annotations

from qgis.PyQt.QtWidgets import QMessageBox

RENAME_TEXT = "Profile Properties…"
DELETE_TEXT = "Delete Profile…"


def _many(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def move_message(name: str, counts: dict) -> str:
    """The move-line question: what moves with the line and, only when the new line does not
    reach everything on it, what happens to what lies beyond (``ProjectStore.line_cut_counts``)."""
    removed, cut = counts.get("removed", 0), counts.get("cut", 0)
    beyond = counts.get("notes_beyond", 0)
    text = (f"Move the line of profile “{name}” to the surveyed points? Moved with it: "
            + _many(counts.get("pieces", 0) - removed, "interpretation piece",
                    "interpretation pieces") + ", "
            + _many(counts.get("notes", 0), "field note", "field notes") + ".")
    said = []
    if removed:
        said.append(_many(removed, "interpretation piece does", "interpretation pieces do")
                    + " not lie along the new line and will be deleted")
    if cut:
        said.append(_many(cut, "piece reaches", "pieces reach")
                    + " past the new line and will be cut to it")
    paragraphs = ["; ".join(said) + "."] if said else []
    if beyond:
        paragraphs.append(_many(beyond, "field note lies", "field notes lie")
                          + " beyond the new line; "
                          + ("it stays" if beyond == 1 else "they stay")
                          + " in the field notes list and "
                          + ("is" if beyond == 1 else "are")
                          + " not drawn on this profile.")
    last = "Delivered interpretation versions keep their old positions."
    if not paragraphs:
        return text + " " + last
    return "\n\n".join([text, *paragraphs, last])


def confirm_move(parent, name: str, counts: dict) -> bool:
    box = QMessageBox(QMessageBox.Icon.Question, "Profile Properties",
                      move_message(name, counts), QMessageBox.StandardButton.Cancel, parent)
    move = box.addButton("Move Line", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is move


def moved_message(name: str, counts: dict) -> str:
    """What a line move did (``ProjectStore.move_profile_line``'s counts, with the
    ``notes_beyond`` of the question before it): shown in a box and kept in the log."""
    removed, cut = counts.get("removed", 0), counts.get("cut", 0)
    beyond = counts.get("notes_beyond", 0)
    paragraphs = [f"The line of profile “{name}” was moved to the surveyed points.",
                  "Moved with it: "
                  + _many(counts.get("pieces", 0), "interpretation piece",
                          "interpretation pieces") + ", "
                  + _many(counts.get("notes", 0), "field note", "field notes") + ", "
                  + _many(counts.get("stations", 0), "station", "stations") + "."]
    said = []
    if removed:
        said.append(_many(removed, "interpretation piece was", "interpretation pieces were")
                    + " deleted")
    if cut:
        said.append(_many(cut, "piece was", "pieces were") + " cut to the new line")
    if said:
        paragraphs.append("; ".join(said) + ".")
    if beyond:
        paragraphs.append(_many(beyond, "field note lies", "field notes lie")
                          + " beyond the new line; "
                          + ("it stays" if beyond == 1 else "they stay")
                          + " in the field notes list and "
                          + ("is" if beyond == 1 else "are")
                          + " not drawn on this profile.")
    return "\n\n".join(paragraphs)


def report_move(parent, name: str, counts: dict) -> None:
    """Say what the move did in a box the user sees, and keep it in the log (book-keeping)."""
    from qgis.core import Qgis, QgsMessageLog
    text = moved_message(name, counts)
    QgsMessageLog.logMessage(text.replace("\n\n", " "), "Groundwork", Qgis.MessageLevel.Info)
    QMessageBox.information(parent, "Profile Properties", text)


def confirm_off_line(parent, warnings: list[str]) -> bool:
    """Some surveyed points lie far from the kept line: list them, ask whether to save."""
    shown = warnings[:8] + ([f"… and {len(warnings) - 8} more"] if len(warnings) > 8 else [])
    box = QMessageBox(QMessageBox.Icon.Question, "Profile Properties",
                      "These positions lie far from the profile's line and are projected "
                      "onto it:\n" + "\n".join(shown) + "\nSave them anyway?",
                      QMessageBox.StandardButton.Cancel, parent)
    save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is save


def delete_message(name: str, counts: dict) -> str:
    return (f"Delete profile “{name}”? Also removed from the Groundwork project: "
            f"{counts.get('stations', 0)} station(s), "
            f"{counts.get('datasets', 0)} model link(s), "
            f"{counts.get('pieces', 0)} interpretation piece(s), "
            f"{counts.get('notes', 0)} field note(s). "
            "Your data files and layers are not touched.")


def confirm_delete(parent, name: str, counts: dict) -> bool:
    box = QMessageBox(QMessageBox.Icon.Warning, "Delete Profile", delete_message(name, counts),
                      QMessageBox.StandardButton.Cancel, parent)
    delete = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is delete
