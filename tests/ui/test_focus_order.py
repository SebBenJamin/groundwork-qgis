"""The Tab-order helper drops repeats in one pass and keeps the first place of each widget."""
from __future__ import annotations

import time

from qgis.PyQt.QtWidgets import QComboBox, QDialog, QTableWidget, QVBoxLayout

from groundwork_geophysics.ui import focus_order


def test_once_keeps_first_places_and_drops_repeats(qgis_app):
    a, b, c = QComboBox(), QComboBox(), QComboBox()
    assert focus_order._once([a, b, a, c, b, a]) == [a, b, c]
    assert all(x is y for x, y in zip(focus_order._once([c, a, c, b]), [c, a, b]))


def test_many_cell_widgets_are_ordered_quickly_and_row_by_row(qgis_app):
    dlg = QDialog()
    table = QTableWidget(2000, 1, dlg)
    QVBoxLayout(dlg).addWidget(table)
    combos = []
    for row in range(2000):
        combo = QComboBox()
        table.setCellWidget(row, 0, combo)
        combos.append(combo)
    t0 = time.perf_counter()
    order = focus_order.reading_order(dlg)
    assert time.perf_counter() - t0 < 2.0          # was minutes-scale quadratic before
    cells = [w for w in order if isinstance(w, QComboBox)]
    assert cells == combos
    assert order[0] is table
