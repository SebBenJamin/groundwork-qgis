"""Profile Properties and delete profile: the small dialogs (the plugin does the work and the refresh)."""
from __future__ import annotations

from qgis.PyQt.QtWidgets import QMessageBox

RENAME_TEXT = "Profile Properties…"
DELETE_TEXT = "Delete Profile…"


def _many(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _slices_old() -> str:
    from .time_slice_layers import SLICES_OLD
    return SLICES_OLD


def move_message(name: str, counts: dict) -> str:
    """The move-line question: what moves with the line and, only when the new line does not
    reach everything on it, what happens to what lies beyond (``ProjectStore.line_cut_counts``).
    ``counts["slices"]``: the profile has radargrams and the project time slices, which will
    show the old state."""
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
    if counts.get("slices"):
        paragraphs.append(_slices_old())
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
    ``notes_beyond`` of the question before it): shown in a box and kept in the log. Only
    what there is is named (a profile without stations has no "0 stations").
    ``counts["channels"]``: the radar channels whose distance beside the line was measured
    again; ``counts["slices"]``: time slices made before show the old state."""
    removed, cut = counts.get("removed", 0), counts.get("cut", 0)
    beyond = counts.get("notes_beyond", 0)
    paragraphs = [f"The line of profile “{name}” was moved to the surveyed points."]
    with_it = [_many(counts.get(key, 0), one, many) for key, one, many in (
        ("pieces", "interpretation piece", "interpretation pieces"),
        ("notes", "field note", "field notes"), ("stations", "station", "stations"))
        if counts.get(key, 0)]
    if with_it:
        paragraphs.append("Moved with it: " + ", ".join(with_it) + ".")
    channels = counts.get("channels", 0)
    if channels:
        paragraphs.append(
            _many(channels, "radar channel stays where it was recorded; its",
                  "radar channels stay where they were recorded; their")
            + " distance beside the new line was measured again.")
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
    if counts.get("slices"):
        paragraphs.append(_slices_old())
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
    """The delete-profile question: what goes with the profile (only what there is), and,
    with ``counts["slices"]``, that time slices made before still show its radargrams.
    ``counts["channels"]``: how many of its datasets are the channels of its swath, named
    so ("7 channels (one swath)")."""
    channels = min(counts.get("channels", 0), counts.get("datasets", 0))
    rest = dict(counts, datasets=counts.get("datasets", 0) - channels)
    goes = [_many(channels, "channel", "channels") + " (one swath)"] if channels else []
    goes += [_many(rest.get(key, 0), one, many) for key, one, many in (
        ("stations", "station", "stations"),
        ("datasets", "other dataset" if channels else "dataset",
         "other datasets" if channels else "datasets"),
        ("pieces", "interpretation piece", "interpretation pieces"),
        ("notes", "field note", "field notes")) if rest.get(key, 0)]
    text = f"Delete profile “{name}”? "
    text += ("Also removed from the Groundwork project: " + ", ".join(goes) + ". " if goes
             else "Nothing else in the Groundwork project belongs to it. ")
    if counts.get("slices"):
        text += _slices_old() + " "
    return text + "Your data files and layers are not touched."


def confirm_delete(parent, name: str, counts: dict) -> bool:
    box = QMessageBox(QMessageBox.Icon.Warning, "Delete Profile", delete_message(name, counts),
                      QMessageBox.StandardButton.Cancel, parent)
    delete = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is delete
