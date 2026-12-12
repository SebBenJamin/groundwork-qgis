"""The list dialog of Apply to Other Profiles…: what is given, the profiles it can go to, a
count, what OK will change, and OK only with a profile ticked."""
from qgis.PyQt.QtCore import Qt

from groundwork_geophysics.section.apply_others import MOVES, Plan, Target
from groundwork_geophysics.ui.apply_dialog import ApplyDialog
from groundwork_geophysics.ui.profile_checklist import NO_PROFILE, ProfileChecklist


def _plan(n=133, per=7, drawn=()):
    targets = [Target(f"p{i}", f"LA{i:04d}", [f"d{i}_{k}" for k in range(per)],
                      f"LA{i:04d} ({per} radargrams)") for i in range(n)]
    targets[-1].ticked = False
    return Plan("velocity", "Velocity 0.112 m/ns of “LA010001” (LA0001)",
                "Velocity 0.112 m/ns will be set on {where}.",
                "Velocity 0.112 m/ns set on {where}.", targets, moves=True,
                notes=["2 other radargrams have this velocity already."], drawn=set(drawn))


def _checked(dialog):
    lst = dialog.checklist.list
    return [lst.item(i).checkState() == Qt.CheckState.Checked for i in range(lst.count())]


def test_the_dialog_says_what_ok_will_change_with_counts(qgis_app):
    dlg = ApplyDialog(_plan(drawn={"p3", "p4", "p132"}))
    dlg.show()
    qgis_app.processEvents()
    assert dlg.windowTitle() == "Apply to Other Profiles"
    assert dlg.header.text().startswith("Velocity 0.112 m/ns of ")
    assert _checked(dlg) == [True] * 132 + [False]      # as the plan ticks them
    assert dlg.checklist.count_label.text() == "132 profiles, 924 radargrams"
    assert dlg.will.text() == ("Velocity 0.112 m/ns will be set on 924 radargrams of 132 "
                               "profiles. " + MOVES.format(n=2))
    assert "2 other radargrams have this velocity already." in dlg.notes.text()
    assert "Nothing else is changed." in dlg.notes.text()
    assert dlg.ok_button.isEnabled() and dlg.problem.text() == ""
    dlg.checklist.select_all.click()
    assert dlg.checklist.count_label.text() == "133 profiles, 931 radargrams"
    assert dlg.profile_ids() == [f"p{i}" for i in range(133)]
    dlg.close()


def test_ok_waits_for_a_ticked_profile_and_says_so(qgis_app):
    dlg = ApplyDialog(_plan(3))
    dlg.show()
    qgis_app.processEvents()
    size = dlg.size()
    dlg.checklist.deselect_all.click()
    qgis_app.processEvents()
    assert not dlg.ok_button.isEnabled() and dlg.ok_button.toolTip() == NO_PROFILE
    assert dlg.problem.text() == NO_PROFILE and dlg.will.text() == ""
    dlg.accept()
    assert dlg.result() == 0                            # not accepted with nothing ticked
    assert dlg.size() == size                           # a text never resizes the dialog
    dlg.checklist.list.item(1).setCheckState(Qt.CheckState.Checked)
    assert dlg.ok_button.isEnabled() and dlg.profile_ids() == ["p1"]
    assert dlg.will.text() == "Velocity 0.112 m/ns will be set on 7 radargrams of 1 profile."
    dlg.close()


def test_the_dialog_fits_a_small_screen_whatever_the_count(qgis_app):
    for n in (1, 8, 133):
        dlg = ApplyDialog(_plan(n))
        dlg.show()
        qgis_app.processEvents()
        assert dlg.height() <= 580 and dlg.width() <= 560
        dlg.close()


def test_time_slices_uses_the_same_list(qgis_app):
    from groundwork_geophysics.ui import time_slices_dialog
    assert time_slices_dialog.ProfileChecklist is ProfileChecklist
    box = ProfileChecklist([("a", "A", True), ("b", "B", False)],
                           lambda ids: f"{len(ids)} ticked", "t", "tip")
    seen = []
    box.changed.connect(lambda: seen.append(box.ticked()))
    assert box.ticked() == ["a"] and box.count_label.text() == "1 ticked"
    box.tick_all(True)
    assert box.ticked() == ["a", "b"] and box.count_label.text() == "2 ticked"
    assert seen and seen[-1] == ["a", "b"]
    assert box.select_all.toolTip() and box.deselect_all.toolTip()


def test_tab_follows_the_screen(qgis_app, reading_order):
    dlg = ApplyDialog(_plan(5))
    reading_order(dlg)
    dlg.close()
