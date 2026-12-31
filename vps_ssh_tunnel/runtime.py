from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from typing import Any


def _noop() -> None:
    return None


class QueueDispatcher:
    def __init__(self) -> None:
        self._queue: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()

    def post(self, callback: Callable[[], None]) -> None:
        self._queue.put(callback)

    def drain(self) -> None:
        while True:
            try:
                callback = self._queue.get_nowait()
            except queue.Empty:
                return
            callback()


class InlineDispatcher:
    def post(self, callback: Callable[[], None]) -> None:
        callback()


class ThreadTaskRunner:
    def submit(self, task: Callable[[], None], name: str = "vps-ssh-tunnel-worker") -> None:
        thread = threading.Thread(target=task, name=name, daemon=True)
        thread.start()


class InlineTaskRunner:
    def submit(self, task: Callable[[], None], name: str = "inline") -> None:
        task()


class TkScheduler:
    def __init__(self, root: Any) -> None:
        self._root = root

    def after(self, delay_ms: int, callback: Callable[[], None]) -> str:
        return self._root.after(delay_ms, callback)

    def cancel(self, handle: Any) -> None:
        if handle is None:
            return
        try:
            self._root.after_cancel(handle)
        except Exception:
            pass
