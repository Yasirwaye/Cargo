"""Runs a sync cycle on a background thread, so the screen never freezes (the same idea as Laundry POS's licence check)."""
from PySide6.QtCore import QObject, QThread, QTimer, Signal

import config
from sync.cycle import run_cycle


class SyncThread(QThread):
    cycle_done = Signal(object)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx

    def run(self) -> None:
        self.cycle_done.emit(run_cycle(self.ctx))


class SyncController(QObject):
    """Starts a cycle every minute (and on request), never two at once."""
    cycle_done = Signal(object)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.thread = SyncThread(ctx, self)
        self.thread.cycle_done.connect(self.cycle_done)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.trigger)

    def start(self) -> None:
        self.timer.start(config.SYNC_EVERY_SECONDS * 1000)
        self.trigger()

    def trigger(self) -> None:
        if self.ctx.enrolled and not self.thread.isRunning():
            self.thread.start()

    def stop(self) -> None:
        self.timer.stop()
        self.thread.wait(15000)
