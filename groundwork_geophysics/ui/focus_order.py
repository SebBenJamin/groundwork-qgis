"""The Tab order of a dialog as it reads: the fields top to bottom and left to right as their
layouts place them, a table's cell widgets right after the table, the button box last. Scroll
areas take no focus themselves (their fields do), so the first field has it when a dialog
opens."""
from __future__ import annotations

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QAbstractItemView, QFormLayout, QGridLayout, QPushButton,
                                 QScrollArea, QSplitter, QStackedWidget, QTabWidget, QWidget)


def _takes_tab(w: QWidget) -> bool:
    return bool(w.focusPolicy() & Qt.FocusPolicy.TabFocus) and w.focusProxy() is None


def _layout_widgets(layout) -> list:
    """The widgets of ``layout`` (and its sub-layouts) in the order they are placed."""
    items = []
    if isinstance(layout, QFormLayout):
        roles = (QFormLayout.ItemRole.LabelRole, QFormLayout.ItemRole.FieldRole,
                 QFormLayout.ItemRole.SpanningRole)
        items = [layout.itemAt(row, role) for row in range(layout.rowCount())
                 for role in roles]
    elif isinstance(layout, QGridLayout):
        placed = []
        for i in range(layout.count()):
            row, col, _rs, _cs = layout.getItemPosition(i)
            placed.append((row, col, i))
        items = [layout.itemAt(i) for _r, _c, i in sorted(placed)]
    else:
        items = [layout.itemAt(i) for i in range(layout.count())]
    out = []
    for item in items:
        if item is None:
            continue
        if item.widget() is not None:
            out.append(item.widget())
        elif item.layout() is not None:
            out += _layout_widgets(item.layout())
    return _once(out)


def _once(widgets: list) -> list:
    """``widgets`` without repeats (a form's spanning row answers to several roles)."""
    out = []
    seen = set()                    # ids of the kept wrappers (held in ``out``, so stable)
    for w in widgets:
        if id(w) not in seen:
            seen.add(id(w))
            out.append(w)
    return out


def _cell_widgets(view: QAbstractItemView) -> list:
    """A table's or list's cell widgets, row by row."""
    model = view.model()
    if model is None:
        return []
    try:
        columns = model.columnCount()
    except TypeError:                           # a list's model: one column (private in Qt)
        columns = 1
    out = []
    for row in range(model.rowCount()):
        for col in range(columns):
            w = view.indexWidget(model.index(row, col))
            if w is not None:
                out.append(w)
    return out


def reading_order(widget: QWidget) -> list:
    """The widgets under ``widget`` that take Tab focus, in reading order."""
    out = [widget] if _takes_tab(widget) else []
    if isinstance(widget, QScrollArea):
        children = [widget.widget()] if widget.widget() is not None else []
    elif isinstance(widget, QAbstractItemView):
        children = _cell_widgets(widget)
    elif isinstance(widget, QTabWidget):
        children = [widget.tabBar()] + [widget.widget(i) for i in range(widget.count())]
    elif isinstance(widget, (QStackedWidget, QSplitter)):
        children = [widget.widget(i) for i in range(widget.count())]
    elif widget.layout() is not None:
        laid = _layout_widgets(widget.layout())
        laid_ids = {id(w) for w in laid}
        # children outside the layout (a collapsible group's button) come first
        loose = [c for c in widget.findChildren(QWidget, options=Qt.FindChildOption
                                                .FindDirectChildrenOnly)
                 if id(c) not in laid_ids and not c.isWindow() and _has_tab_stop(c)]
        children = loose + laid
    else:
        children = []
    for child in children:
        if child is not None:
            out += reading_order(child)
    return _once(out)


def _has_tab_stop(w: QWidget) -> bool:
    return _takes_tab(w) or any(_takes_tab(c) for c in w.findChildren(QWidget))


def set_reading_order(root: QWidget) -> list:
    """Make the Tab order of ``root`` (a dialog) follow ``reading_order`` (the button box,
    the dialog's last row, comes last); its scroll areas take no focus. Call again after
    rows with cell widgets are made. Returns the order."""
    for scroll in root.findChildren(QScrollArea):
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    order = [w for w in reading_order(root) if w is not root]
    # Qt leaves "second" where it is when only widgets without focus lie between the two:
    # the dialog itself is one, so a button box just after it in the chain would stay first.
    # For the moment of the moves the dialog counts as a stop.
    policy = root.focusPolicy()
    root.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    try:
        for first, second in zip(order, order[1:]):
            QWidget.setTabOrder(first, second)
    finally:
        root.setFocusPolicy(policy)
    return order


def no_auto_default(root: QWidget) -> None:
    """No push button of ``root`` is pressed by Enter in a field (none becomes default)."""
    for button in root.findChildren(QPushButton):
        button.setAutoDefault(False)
        button.setDefault(False)
