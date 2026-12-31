from __future__ import annotations

import json
import os
import tempfile
from enum import Enum
from pathlib import Path

from .models import Settings, SettingsDataError


class LoadOutcome(Enum):
    LOADED = "loaded"
    CREATED_DEFAULT = "created_default"
    CORRUPTED_DEFAULT = "corrupted_default"


class SettingsStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> tuple[Settings, LoadOutcome]:
        if not self.path.exists():
            settings = Settings()
            try:
                self.save(settings)
            except OSError:
                pass
            return settings, LoadOutcome.CREATED_DEFAULT
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            settings = Settings.from_json_dict(data)
            return settings, LoadOutcome.LOADED
        except (OSError, UnicodeError, json.JSONDecodeError, SettingsDataError):
            settings = Settings()
            try:
                self.save(settings)
            except OSError:
                pass
            return settings, LoadOutcome.CORRUPTED_DEFAULT

    def save(self, settings: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            settings.to_json_dict(),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ) + "\n"
        handle = None
        temp_name = None
        try:
            handle = tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=self.path.parent,
                prefix=".settings-",
                suffix=".tmp",
                delete=False,
            )
            temp_name = handle.name
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            handle = None
            os.replace(temp_name, self.path)
            temp_name = None
        finally:
            if handle is not None:
                handle.close()
            if temp_name is not None:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass

