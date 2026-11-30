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
    to_end, shortened = counts.get("notes_to_end", 0), counts.get("notes_shortened", 0)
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
    said = []
    if to_end:
        said.append(_many(to_end, "field note lies", "field notes lie")
                    + " beyond the new line and will be placed at its end")
    if shortened:
        said.append(_many(shortened, "field note reaches", "field notes reach")
                    + " past the new line and will be shortened to it")
    if said:
        paragraphs.append("; ".join(said) + ".")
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
