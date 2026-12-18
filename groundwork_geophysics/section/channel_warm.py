"""Section pictures made in a QGIS task: those of the channels next to the one an array radar
shows, made while the user looks at the shown one (the next step through the channels then has
nothing to work out), and the picture about to be shown after a display change, made while the
section still shows the old one. Only the last request counts; a task that runs finishes the
picture it is at."""
from __future__ import annotations

from qgis.core import QgsApplication, QgsTask

from .display_render import preload

TASK_TITLE = "Preparing radar channels"


def _flags():
    """Cancellable; where QGIS knows them, not listed in the task button and without a
    notice when done (the task takes a fraction of a second)."""
    flags = QgsTask.Flag.CanCancel
    for name in ("Hidden", "Silent"):
        extra = getattr(QgsTask.Flag, name, None)
        if extra is not None:
            flags = flags | extra
    return flags


class PicturesTask(QgsTask):
    """Makes the pictures of ``layers`` (trace layers as they would be drawn) in order."""

    def __init__(self, layers: list):
        super().__init__(TASK_TITLE, _flags())
        self.layers = layers
        self.made = 0

    def run(self) -> bool:
        for layer in self.layers:
            if self.isCanceled():
                return False
            if preload(layer):
                self.made += 1
        return True


class ChannelWarmer:
    """Runs one ``PicturesTask`` at a time for the section panel."""

    def __init__(self):
        self._task: PicturesTask | None = None
        self._wanted: list = []
        self._then = None

    @property
    def busy(self) -> bool:
        return self._task is not None

    def request(self, layers: list, then=None) -> None:
        """Make the pictures of ``layers``; an earlier request not yet started is dropped.
        ``then()`` is called on the main thread once they are made (or could not be), unless
        another request or ``cancel`` came first."""
        self._wanted = list(layers)
        self._then = then
        if self._task is None:
            self._start()

    def cancel(self) -> None:
        """Nothing more is wanted (another profile, another project)."""
        self._wanted = []
        self._then = None
        if self._task is not None:
            try:
                self._task.cancel()
            except RuntimeError:                # QGIS has deleted the finished task
                pass

    def _start(self) -> None:
        if not self._wanted:
            then, self._then = self._then, None
            if then is not None:                # nothing to make: done at once
                then()
            return
        layers, self._wanted = self._wanted, []
        task = self._task = PicturesTask(layers)
        task.taskCompleted.connect(lambda: self._finished(task))
        task.taskTerminated.connect(lambda: self._finished(task))
        QgsApplication.taskManager().addTask(task)

    def _finished(self, task) -> None:
        if self._task is task:
            self._task = None
            self._start()
