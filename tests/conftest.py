import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

import shutil

import numpy as np
import pytest

# Make the repo root importable so `import groundwork_geophysics` works.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def store_with_model(tmp_path):
    """Store with one profile (0,0,100) -> (50,0,102), its station set and one R2 model
    dataset (a copy of f001_res.dat in tmp_path). Returns (store, profile, source_path)."""
    from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations
    from groundwork_geophysics.store.gpkg_store import ProjectStore

    src = tmp_path / "f001_res.dat"
    shutil.copy(FIXTURES / "ert" / "f001_res.dat", src)
    st = ProjectStore.create(tmp_path / "p.gpkg", "EPSG:25832")
    p, s = profile_from_stations("P1", "EPSG:25832", np.array([[0, 0, 100], [50, 0, 102.0]]))
    st.save_profile(p); st.save_station_set(s)
    mt, sha = file_fingerprint(src)
    st.save_dataset(Dataset("d1", p.id, s.id, "ert_model", str(src), mt, sha, "r2_res_dat",
                            {"z_kind": "elevation"}, {}, name="P1 model"))
    return st, p, src


_BOXES = ("warning", "question", "information", "critical")
#: Qt's static pickers run their own event loop in C++, past a patched ``exec``
_PICKERS = {"QFileDialog": ("getOpenFileName", "getOpenFileNames", "getSaveFileName",
                            "getExistingDirectory"),
            "QInputDialog": ("getText", "getItem", "getInt", "getDouble", "getMultiLineText"),
            "QColorDialog": ("getColor",), "QFontDialog": ("getFont",)}


@pytest.fixture(autouse=True)
def no_modal_boxes():
    """Fail the test at once when it would open a real modal box (a static
    QMessageBox.warning/question/information/critical, QMessageBox.exec, QDialog.exec, or a
    static file, input, colour or font picker) that the test did not stub: offscreen, such a
    box blocks the whole suite. Autouse
    fixtures run first, so a test's own stubs (``warnings_shown``, monkeypatches of a
    dialog's ``exec``) replace these; the guard has its own MonkeyPatch, so a test's
    ``monkeypatch.undo()`` does not lift it. Unstubbed calls are also failed at teardown,
    in case a slot swallowed the first failure. Yields the list of boxes refused."""
    from qgis.PyQt import QtWidgets
    from qgis.PyQt.QtWidgets import QDialog, QMessageBox

    opened = []

    def refuse(what):
        def call(*args, **kwargs):
            opened.append(what)
            pytest.fail(f"a real modal {what} would open: stub it in the test "
                        f"(warnings_shown, or monkeypatch)", pytrace=False)
        return call

    with pytest.MonkeyPatch.context() as guard:
        for name in _BOXES:
            guard.setattr(QMessageBox, name, staticmethod(refuse(f"QMessageBox.{name}")))
        guard.setattr(QMessageBox, "exec", refuse("QMessageBox.exec"))
        guard.setattr(QDialog, "exec", refuse("QDialog.exec"))
        for owner, names in _PICKERS.items():
            cls = getattr(QtWidgets, owner)
            for name in names:
                guard.setattr(cls, name, staticmethod(refuse(f"{owner}.{name}")))
        yield opened
    if opened:
        pytest.fail(f"real modal boxes were opened: {opened}", pytrace=False)


@pytest.fixture(autouse=True)
def models_read_at_once(request, monkeypatch):
    """The plugin reads models in a QGIS task; a test about something else gets them at
    once (as if the task had finished). Tests marked ``background_reads`` use the task."""
    if request.node.get_closest_marker("background_reads"):
        yield
        return
    from groundwork_geophysics.section.data import run_job
    from groundwork_geophysics.section.model_reading import ModelReader

    def at_once(self, profile_ids, done, every_channel=False):
        jobs = self.provider.unread(profile_ids, every_channel=every_channel)
        if not jobs:
            return False
        for job in jobs:
            try:
                self.provider.take(job, run_job(job))
            except Exception:
                self.provider.mark_failed(job)
        done(True)
        return True
    monkeypatch.setattr(ModelReader, "request", at_once)
    from groundwork_geophysics.ui import view3d_prepare
    real_pending = view3d_prepare.pending_3d

    def prepared_at_once(*args):
        jobs = real_pending(*args)
        for job in jobs:
            view3d_prepare.run_job3d(job)
        view3d_prepare.keep_results(jobs)       # cells made: taken by the fill
        return []
    monkeypatch.setattr(view3d_prepare, "pending_3d", prepared_at_once)
    yield


@pytest.fixture(autouse=True)
def channels_hint_said(monkeypatch):
    """The hint how to step through a swath's channels is said once a session: as if it had
    been said already, so that no test depends on which one opens a swath first (the test of
    the hint sets it back)."""
    from groundwork_geophysics.section import dock
    monkeypatch.setattr(dock, "_CHANNELS_HINT_SHOWN", True)
    yield


@pytest.fixture(scope="session")
def qgis_app():
    from qgis.core import QgsApplication

    app = QgsApplication([], True)
    app.initQgis()
    from qgis.PyQt.QtCore import QLocale
    QLocale.setDefault(QLocale.c())     # numbers as "24.5" whatever the machine's locale
    import qgis.testing
    qgis.testing.QGISAPP = app          # so qgis.testing helpers never build a second app
    yield app
    app.exitQgis()


class FakeIface:
    """Just enough of QgisInterface for the section dock, map link, dialogs and plugin."""

    def __init__(self):
        from qgis.gui import QgsMapCanvas, QgsMessageBar
        from qgis.PyQt.QtWidgets import QMainWindow

        self._window = QMainWindow()
        self._window.resize(1200, 800)
        self._canvas = QgsMapCanvas(self._window)
        self._window.setCentralWidget(self._canvas)
        self._bar = QgsMessageBar(self._window)
        self._active_layer = None
        self._window.show()

    def mainWindow(self):
        return self._window

    def mapCanvas(self):
        return self._canvas

    def messageBar(self):
        return self._bar

    def activeLayer(self):
        return self._active_layer

    def setActiveLayer(self, layer):
        self._active_layer = layer

    def addDockWidget(self, area, dock):
        self._window.addDockWidget(area, dock)

    def removeDockWidget(self, dock):
        self._window.removeDockWidget(dock)


@pytest.fixture
def fake_iface(qgis_app):
    iface = FakeIface()
    yield iface
    iface.mainWindow().close()
    iface.mainWindow().deleteLater()
    qgis_app.processEvents()


def _tab_stop(w, dialog) -> bool:
    from qgis.PyQt.QtCore import Qt
    return (bool(w.focusPolicy() & Qt.FocusPolicy.TabFocus) and w.focusProxy() is None
            and w.isVisibleTo(dialog) and w.isEnabled() and w.window() is dialog)


def tab_chain(dialog) -> list:
    """The widgets Tab visits in ``dialog``, from its start."""
    out, seen, kept, w = [], set(), [], dialog.nextInFocusChain()
    while w is not None and w is not dialog and id(w) not in seen:
        seen.add(id(w))
        kept.append(w)                  # alive, so that no other wrapper gets its id
        if _tab_stop(w, dialog):
            out.append(w)
        w = w.nextInFocusChain()
    return out


def screen_order(dialog) -> list:
    """The visible widgets that take Tab focus as one reads the dialog: the children of each
    widget in rows top to bottom (widgets beside each other share a row), left to right in a
    row, a widget before what lies inside it (a table before its cell widgets)."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QWidget

    def walk(parent):
        kids = [c for c in parent.findChildren(QWidget, options=Qt.FindChildOption
                                               .FindDirectChildrenOnly)
                if not c.isWindow() and c.isVisibleTo(dialog)]
        kids.sort(key=lambda c: (c.geometry().top(), c.geometry().left()))
        rows, bottom = [], None
        for c in kids:
            g = c.geometry()
            if bottom is None or g.center().y() > bottom:
                rows.append([c])
                bottom = g.bottom()
            else:
                rows[-1].append(c)
                bottom = max(bottom, g.bottom())
        out = []
        for row in rows:
            for c in sorted(row, key=lambda c: c.geometry().left()):
                if _tab_stop(c, dialog):
                    out.append(c)
                out += walk(c)
        return out
    return walk(dialog)


def _name(w) -> str:
    text = getattr(w, "text", None)
    text = text() if callable(text) else ""
    return f"{type(w).__name__}({w.objectName() or text or ''})"


def check_reading_order(dialog, app) -> list:
    """Tab in ``dialog`` follows the screen: the chain matches ``screen_order``, the dialog
    opens with the first of it focused, and the buttons of a button box at the bottom come
    last. Returns the chain."""
    from qgis.PyQt.QtWidgets import QApplication, QDialogButtonBox
    dialog.show()
    dialog.activateWindow()
    app.processEvents()
    chain, screen = tab_chain(dialog), screen_order(dialog)
    names = [_name(w) for w in chain], [_name(w) for w in screen]
    assert names[0] == names[1], "\nTab:    " + " ".join(names[0]) + "\nScreen: " + \
        " ".join(names[1])
    assert chain == screen
    from qgis.PyQt.QtWidgets import QScrollArea
    assert not [w for w in chain if isinstance(w, QScrollArea)], "a scroll area takes focus"
    if chain:                           # a window without fields (a plot) has nothing to focus
        assert QApplication.focusWidget() is chain[0], _name(QApplication.focusWidget())
    layout = dialog.layout()
    last = layout.itemAt(layout.count() - 1).widget() if layout is not None else None
    if isinstance(last, QDialogButtonBox) and last.isVisibleTo(dialog):
        buttons = [w for w in chain if w.parentWidget() is last]
        assert buttons and chain[-len(buttons):] == buttons
    return chain


@pytest.fixture
def reading_order(qgis_app):
    """``reading_order(dialog)``: assert that Tab in ``dialog`` follows the screen
    (``check_reading_order``)."""
    return lambda dialog: check_reading_order(dialog, qgis_app)
