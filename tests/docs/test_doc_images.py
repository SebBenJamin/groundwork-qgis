"""The annotated dialog pictures of the docs (scripts/render_doc_images.py): every widget a
picture marks is named in the plugin, a widget that cannot be marked stops the script, the
markers sit in a gutter beside the grab, and no private path can reach a picture."""
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "scripts"))


def test_every_marked_widget_is_named_in_the_plugin():
    import render_doc_images as r
    plugin = REPO / "groundwork_geophysics"
    source = "\n".join(p.read_text(encoding="utf-8")
                       for d in ("ui", "section") for p in (plugin / d).glob("*.py"))
    names = set(re.findall(r'setObjectName\("(\w+)"\)', source))
    assert r.PICTURES, "no pictures"
    for picture in r.PICTURES:
        assert picture.targets, picture.name
        for target in picture.targets:
            assert target in names, (picture.name, target)


def test_add_data_picture_targets():
    import render_doc_images as r
    (picture,) = [p for p in r.PICTURES if p.name == "add-data"]
    assert picture.targets == ("table_options", "columns_group", "placement",
                               "preview_group", "status_block")


def _dialog(qgis_app):
    from qgis.PyQt.QtWidgets import QDialog, QLabel, QVBoxLayout
    dialog = QDialog()
    layout = QVBoxLayout(dialog)
    for name in ("a", "b"):
        label = QLabel(name)
        label.setObjectName(name)
        label.setMinimumHeight(60)
        layout.addWidget(label)
    dialog.resize(300, 200)
    dialog.show()
    qgis_app.processEvents()
    return dialog


def test_marker_tops_in_order(qgis_app):
    import render_doc_images as r
    dialog = _dialog(qgis_app)
    tops = r.marker_tops(dialog, ("a", "b"))
    assert len(tops) == 2 and 0 <= tops[0] < tops[1] < dialog.height()


@pytest.mark.parametrize("state", ["missing", "hidden"])
def test_marker_tops_names_the_widget_it_cannot_mark(qgis_app, state):
    import render_doc_images as r
    dialog = _dialog(qgis_app)
    if state == "hidden":
        from qgis.PyQt.QtWidgets import QLabel
        dialog.findChild(QLabel, "b").hide()
        qgis_app.processEvents()
    with pytest.raises(RuntimeError, match="'b' is hidden" if state == "hidden" else "'nope'"):
        r.marker_tops(dialog, ("a", "b" if state == "hidden" else "nope"))


def test_annotate_adds_gutter_with_markers(qgis_app):
    from qgis.PyQt.QtGui import QColor, QImage

    import render_doc_images as r
    image = QImage(200, 300, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    out = r.annotate(image, [10, 150])
    assert (out.width(), out.height()) == (200 + r.GUTTER, 300)
    cx = r.GUTTER // 2
    for top in (10, 150):                        # just inside the circle's left edge
        assert out.pixelColor(cx - r.MARK_D // 2 + 2, top + r.MARK_D // 2) == QColor(r.MARK_COLOR)
    assert out.pixelColor(r.GUTTER + 5, 5) == QColor("white")        # the grab is untouched
    assert out.pixelColor(cx, 290) != QColor(r.MARK_COLOR)           # gutter is empty elsewhere


def test_annotate_keeps_close_markers_apart(qgis_app):
    from qgis.PyQt.QtGui import QColor, QImage

    import render_doc_images as r
    image = QImage(200, 300, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    out = r.annotate(image, [10, 14])
    x = r.GUTTER // 2 - r.MARK_D // 2 + 2
    assert out.pixelColor(x, 10 + r.MARK_D // 2) == QColor(r.MARK_COLOR)
    assert out.pixelColor(x, 10 + r.MARK_D + 2 + r.MARK_D // 2) == QColor(r.MARK_COLOR)
    assert out.pixelColor(x, 10 + r.MARK_D + 1) != QColor(r.MARK_COLOR)     # a gap between


def test_no_private_path_passes_and_fails(qgis_app, tmp_path):
    from qgis.PyQt.QtWidgets import QLineEdit

    import render_doc_images as r
    dialog = _dialog(qgis_app)
    r.check_no_private_path(dialog, [str(tmp_path)])
    edit = QLineEdit(str(tmp_path / "x.csv").replace("\\", "/").upper(), dialog)
    edit.show()
    with pytest.raises(RuntimeError, match="path"):
        r.check_no_private_path(dialog, [str(tmp_path)])


def test_committed_demo_is_the_demo_at_git_head(tmp_path):
    """Every file of the picture's demo comes from git HEAD, so no local edit can show."""
    import subprocess

    import render_doc_images as r
    from render_readme_images import GIT
    demo = r.committed_demo(tmp_path)
    assert demo == tmp_path / "demo"
    tracked = subprocess.run([GIT, "ls-files", "demo"], cwd=REPO, capture_output=True,
                             check=True, text=True).stdout.split("\n")
    have = {p.relative_to(tmp_path).as_posix() for p in demo.rglob("*") if p.is_file()}
    assert have == {t for t in tracked if t}
    head = subprocess.run([GIT, "show", "HEAD:demo/demo_groundwork.gpkg"], cwd=REPO,
                          capture_output=True, check=True).stdout
    assert (demo / "demo_groundwork.gpkg").read_bytes() == head


def test_annotate_corners_marks_on_the_parts(qgis_app):
    """For dialogs with parts side by side: the markers sit at the parts' top-left corners, just outside them,
    inside the picture, which keeps its size."""
    from qgis.PyQt.QtCore import QPoint
    from qgis.PyQt.QtGui import QColor, QImage

    import render_doc_images as r
    image = QImage(200, 300, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    out = r.annotate_corners(image, [QPoint(100, 150), QPoint(0, 0)])
    assert (out.width(), out.height()) == (200, 300)
    half = r.MARK_D // 2
    assert out.pixelColor(100 - half + 2, 150) == QColor(r.MARK_COLOR)
    assert out.pixelColor(2, half) == QColor(r.MARK_COLOR)       # pushed inside the picture
    assert out.pixelColor(100, 150 + half + 3) == QColor("white")
    assert out.pixelColor(108, 158) == QColor("white")           # the part's own text stays clear


def test_marker_points_are_the_parts_corners(qgis_app):
    import render_doc_images as r
    dialog = _dialog(qgis_app)
    a, b = r.marker_points(dialog, ("a", "b"))
    assert a.x() == b.x() > 0 and a.y() < b.y()
    assert [p.y() for p in (a, b)] == r.marker_tops(dialog, ("a", "b"))


def test_every_picture_has_a_page_with_its_legend():
    """Each picture is shown on its page, followed by a legend row for each marker."""
    import render_doc_images as r
    docs = REPO / "docs"
    for picture in r.PICTURES:
        page = docs / picture.page
        text = page.read_text(encoding="utf-8")
        link = f"](../../images/howto/{picture.name}.png)"
        assert link in text, picture.name
        after = text[text.index(link):]
        for mark in "①②③④⑤⑥⑦⑧⑨⑩⑪⑫"[:len(picture.targets)]:
            assert f"\n| {mark} " in after, (picture.name, mark)
        extra = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫"[len(picture.targets):][:1]
        assert not extra or f"\n| {extra} " not in after.split("\n## ")[0], picture.name


def test_pictures_cover_the_dialog_pages():
    import render_doc_images as r
    assert {p.name: p.page for p in r.PICTURES} == {
        "add-data": "user/howto/add-data.md",
        "profile-properties": "user/howto/placement.md",
        "context-layers-boreholes": "user/howto/boreholes.md",
        "plates": "user/howto/plates.md",
        "electrode-names": "user/howto/placement.md",
        "show-in-3d": "user/howto/3d-view.md",
        "new-profile": "user/howto/projects-and-profiles.md",
        "context-layers-lines": "user/howto/context.md",
        "context-layers-band": "user/howto/context.md",
        "profile-ties": "user/howto/context.md",
    }


def test_reflection_pictures_are_shown_with_their_legends():
    """The pictures of scripts/render_reflection_pictures.py: each is on the reflection page,
    and the numbered ones are followed by a legend row per marker, and no more."""
    import render_reflection_pictures as r
    text = (REPO / "docs" / "user" / "howto" / "reflection-sections.md").read_text(encoding="utf-8")
    marks = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫"
    for name, parts in (("reflection-add-data.png", r.ADD_DATA_PARTS),
                        ("reflection-display.png", r.DISPLAY_PARTS),
                        ("reflection-section.jpg", ()), ("reflection-horizon.jpg", ())):
        link = f"](../../images/howto/{name})"
        assert link in text, name
        assert (REPO / "docs" / "images" / "howto" / name).is_file(), name
        after = text[text.index(link):].split("\n## ")[0]
        for mark in marks[:len(parts)]:
            assert f"\n| {mark} " in after, (name, mark)
        assert f"\n| {marks[len(parts)]} " not in after, name


GPR_PAGE = REPO / "docs" / "user" / "howto" / "gpr.md"
GPR_CREDIT = "Data: Grützner et al. 2020, PANGAEA, CC BY 4.0"


def _gpr_pictures():
    import render_gpr_pictures as r
    return (("gpr-add-data.png", r.ADD_DATA_PARTS), ("gpr-display.png", r.DISPLAY_PARTS),
            ("gpr-section.jpg", ()), ("gpr-look-before.jpg", ()), ("gpr-look-after.jpg", ()),
            ("gpr-antenna-100.jpg", ()), ("gpr-antenna-270.jpg", ()))


def test_gpr_pictures_are_shown_with_their_legends():
    """The pictures of scripts/render_gpr_pictures.py: each is on the GPR page, small, and the
    numbered ones are followed by a legend row per marker, and no more."""
    text = GPR_PAGE.read_text(encoding="utf-8")
    marks = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫"
    for name, parts in _gpr_pictures():
        link = f"](../../images/howto/{name})"
        assert link in text, name
        picture = REPO / "docs" / "images" / "howto" / name
        assert picture.is_file() and picture.stat().st_size < 400_000, name
        after = text[text.index(link):].split("\n## ")[0]
        for mark in marks[:len(parts)]:
            assert f"\n| {mark} " in after, (name, mark)
        assert f"\n| {marks[len(parts)]} " not in after, name


def test_gpr_pictures_credit_the_data():
    """Each picture of the radar data has the dataset's credit right after it (its legend
    table may come between); the script says the data must be downloaded."""
    text = GPR_PAGE.read_text(encoding="utf-8")
    for name, _parts in _gpr_pictures():
        after = text[text.index(f"](../../images/howto/{name})"):].split("\n## ")[0]
        assert GPR_CREDIT in after, name
    script = (REPO / "scripts" / "render_gpr_pictures.py").read_text(encoding="utf-8")
    assert "10.1594/PANGAEA.922902" in script and "downloaded" in script


ARRAY_PAGE = REPO / "docs" / "user" / "howto" / "array-radar.md"
ARRAY_CREDIT = "Data: Santoro et al. 2026, Archaeological"
#: picture -> its page: the Time Slices dialog is on the radar page its Help button opens
ARRAY_PICTURES = {"array-section.jpg": ARRAY_PAGE, "array-add-data.png": ARRAY_PAGE,
                  "array-map.jpg": ARRAY_PAGE, "array-linked.jpg": ARRAY_PAGE,
                  "array-channels.jpg": ARRAY_PAGE,
                  "array-dataset-info.png": ARRAY_PAGE, "array-apply.png": ARRAY_PAGE,
                  "array-time-slices.png": GPR_PAGE}


def test_array_pictures_are_shown_small_and_credit_the_data():
    """The pictures of scripts/render_array_pictures.py: each is on its page, small, with the
    survey's credit right after it; the script names the data's source and holds no folder
    of the user's computer."""
    for name, page in ARRAY_PICTURES.items():
        text = page.read_text(encoding="utf-8")
        link = f"](../../images/howto/{name})"
        assert link in text, name
        picture = REPO / "docs" / "images" / "howto" / name
        assert picture.is_file() and picture.stat().st_size < 400_000, name
        after = text[text.index(link):].split("\n## ")[0]
        assert ARRAY_CREDIT in after, name
    script = (REPO / "scripts" / "render_array_pictures.py").read_text(encoding="utf-8")
    assert "10.1002/arp.70066" in script and "zenodo.20817026" in script
    assert "Users" not in script


def test_reflection_pictures_credit_swisstopo():
    """Each picture that shows the demo's data has the swisstopo credit right after it (its
    legend table may come between)."""
    text = (REPO / "docs" / "user" / "howto" / "reflection-sections.md").read_text(encoding="utf-8")
    for name in ("reflection-section.jpg", "reflection-add-data.png", "reflection-horizon.jpg"):
        after = text[text.index(f"](../../images/howto/{name})"):].split("\n## ")[0]
        assert "Data: Federal Office of Topography swisstopo." in after, name


SOUNDINGS_PAGE = REPO / "docs" / "user" / "howto" / "soundings.md"
SOUNDINGS_CREDIT = "https://doi.org/10.5066/P9ZGZTA4, public domain"


def _sounding_pictures():
    import render_sounding_pictures as r
    return (("soundings-fill.jpg", ()), ("soundings-import.png", ()),
            ("context-layers-soundings.png", r.ENTRY_PARTS), ("soundings-section.jpg", ()),
            ("soundings-ground.jpg", ()), ("soundings-viewer.png", ()))


def test_sounding_pictures_are_shown_with_their_legends():
    """The pictures of scripts/render_sounding_pictures.py: each is on the soundings page,
    small, and the numbered one is followed by a legend row per marker, and no more."""
    text = SOUNDINGS_PAGE.read_text(encoding="utf-8")
    marks = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫"
    for name, parts in _sounding_pictures():
        link = f"](../../images/howto/{name})"
        assert link in text, name
        picture = REPO / "docs" / "images" / "howto" / name
        assert picture.is_file() and picture.stat().st_size < 400_000, name
        after = text[text.index(link):].split("\n## ")[0]
        for mark in marks[:len(parts)]:
            assert f"\n| {mark} " in after, (name, mark)
        assert f"\n| {marks[len(parts)]} " not in after, name


def test_sounding_pictures_credit_the_data():
    """Each picture of the Edwards soundings has the data release's credit right after it
    (its legend table may come between); the script says the data must be downloaded."""
    text = SOUNDINGS_PAGE.read_text(encoding="utf-8")
    for name, _parts in _sounding_pictures():
        after = text[text.index(f"](../../images/howto/{name})"):].split("\n## ")[0]
        assert SOUNDINGS_CREDIT in after, name
    script = (REPO / "scripts" / "render_sounding_pictures.py").read_text(encoding="utf-8")
    assert "10.5066/P9ZGZTA4" in script and "downloaded" in script
