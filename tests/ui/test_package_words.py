"""Counts of files in Package Project and Export for Other Programs read as words."""


def test_files_are_counted_in_words(qgis_app):
    from groundwork_geophysics.ui.package_dialog import TOTAL, files_text
    assert files_text(1) == "1 file"
    assert files_text(2) == "2 files"
    assert "(s)" not in TOTAL.format(size="3 MB", files=files_text(200))
