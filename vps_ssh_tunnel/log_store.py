from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path


class LogStore:
    def __init__(self, path: Path, on_change: Callable[[], None] | None = None):
        self.path = Path(path)
        self._on_change = on_change
        self._lock = threading.RLock()
        self._text = ""
        self._has_content = False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8", newline="\n")

    @property
    def text(self) -> str:
        with self._lock:
            return self._text

    def log(self, message: str) -> None:
        self._append(message, indented=False, separated=False)

    def begin_operation(self, title: str) -> None:
        self._append(title, indented=False, separated=True)

    def step(self, message: str) -> None:
        self._append(message, indented=True, separated=False)

    def _append(self, message: str, *, indented: bool, separated: bool) -> None:
        now = datetime.now()
        timestamp = f"{now.hour:02d}:{now.minute:02d}:{now.second:02d}"
        line = f"{'  ' if indented else ''}[{timestamp}] {message}"
        with self._lock:
            prefix = "\n" if separated and self._has_content else ""
            file_chunk = prefix + line + "\n"
            try:
                with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write(file_chunk)
            except OSError:
                pass
            if self._has_content:
                self._text += "\n" + prefix + line
            else:
                self._text = line
            self._has_content = True
            callback = self._on_change
        if callback is not None:
            callback()
