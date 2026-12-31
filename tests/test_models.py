from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from vps_ssh_tunnel.constants import DEFAULT_SERVER
from vps_ssh_tunnel.log_store import LogStore
from vps_ssh_tunnel.models import (
    Settings,
    SettingsDataError,
    port_or,
    validate_action_fields,
    validate_local_port_text,
    validate_server,
)
from vps_ssh_tunnel.settings_store import LoadOutcome, SettingsStore


class SettingsModelTests(unittest.TestCase):
    def test_defaults_are_neutral(self) -> None:
        settings = Settings()
        self.assertEqual(settings.server, DEFAULT_SERVER)
        self.assertEqual(settings.server, "user@vps.example")
        self.assertEqual(settings.local_port, 1080)
        self.assertEqual(settings.ssh_port, 22)
        self.assertTrue(settings.auto_restart)

    def test_json_round_trip(self) -> None:
        settings = Settings("alice@example.net", 1081, 2222, False)
        self.assertEqual(Settings.from_json_dict(settings.to_json_dict()), settings)

    def test_json_rejects_wrong_shapes_and_types(self) -> None:
        valid = Settings().to_json_dict()
        for bad in (
            None,
            [],
            {},
            "text",
            {**valid, "localPort": True},
            {**valid, "localPort": "1080"},
            {**valid, "localPort": 70000},
            {**valid, "sshPort": 0},
            {**valid, "autoRestart": 1},
            {**valid, "server": 42},
            {**valid, "server": "user @host"},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(SettingsDataError):
                    Settings.from_json_dict(bad)

    def test_server_validation(self) -> None:
        self.assertIsNone(validate_server("user@example.com"))
        self.assertIsNone(validate_server("my-vps"))
        self.assertIsNotNone(validate_server(""))
        self.assertIsNotNone(validate_server("-oProxyCommand=bad"))
        self.assertIsNotNone(validate_server("user name@example.com"))
        self.assertIsNotNone(validate_server("user\n@example.com"))
        self.assertIsNotNone(validate_server("a@b@c"))
        self.assertIsNotNone(validate_server("@host"))
        self.assertIsNotNone(validate_server("user@"))

    def test_action_fields(self) -> None:
        settings, error = validate_action_fields(" x@y.example ", "1081", "2222", False)
        self.assertIsNone(error)
        self.assertEqual(settings, Settings("x@y.example", 1081, 2222, False))
        _, error = validate_action_fields(DEFAULT_SERVER, "1080", "22", True)
        self.assertIn("укажите реальный сервер", error)
        _, error = validate_action_fields("x@y.example", "0", "22", True)
        self.assertIn("локальный порт", error)
        _, error = validate_action_fields("x@y.example", "1080", "abc", True)
        self.assertIn("SSH-порт", error)
        self.assertEqual(port_or("70000", 1080), 1080)
        self.assertEqual(port_or("9999x", 1080), 1080)
        self.assertEqual(validate_local_port_text("443")[0], 443)
        self.assertIsNotNone(validate_local_port_text("x")[1])


class SettingsStoreTests(unittest.TestCase):
    def test_missing_file_creates_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "settings.json"
            store = SettingsStore(path)
            settings, outcome = store.load()
            self.assertIs(outcome, LoadOutcome.CREATED_DEFAULT)
            self.assertEqual(settings, Settings())
            self.assertTrue(path.exists())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), settings.to_json_dict())

    def test_save_and_load(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            store = SettingsStore(path)
            expected = Settings("tunnel@example.net", 1085, 2200, False)
            store.save(expected)
            loaded, outcome = store.load()
            self.assertIs(outcome, LoadOutcome.LOADED)
            self.assertEqual(loaded, expected)
            self.assertEqual(list(path.parent.glob(".settings-*.tmp")), [])
            self.assertIn('"autoRestart": false', path.read_text(encoding="utf-8"))

    def test_corrupted_file_is_reset(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text("{broken", encoding="utf-8")
            store = SettingsStore(path)
            settings, outcome = store.load()
            self.assertIs(outcome, LoadOutcome.CORRUPTED_DEFAULT)
            self.assertEqual(settings, Settings())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), settings.to_json_dict())


class LogStoreTests(unittest.TestCase):
    def test_log_file_resets_and_mirrors_text(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "logs" / "run.log"
            path.parent.mkdir()
            path.write_text("old data", encoding="utf-8")
            changes = []
            store = LogStore(path, on_change=lambda: changes.append(True))
            store.log("Старт")
            store.begin_operation("Операция")
            store.step("Шаг")
            lines = store.text.splitlines()
            self.assertEqual(len(lines), 4)
            self.assertEqual(lines[1], "")
            self.assertRegex(lines[0], r"^\[\d\d:\d\d:\d\d\] Старт$")
            self.assertRegex(lines[2], r"^\[\d\d:\d\d:\d\d\] Операция$")
            self.assertRegex(lines[3], r"^  \[\d\d:\d\d:\d\d\] Шаг$")
            content = path.read_text(encoding="utf-8")
            self.assertNotIn("old data", content)
            self.assertEqual(content.splitlines(), lines)
            self.assertEqual(len(changes), 3)
            again = LogStore(path)
            self.assertEqual(again.text, "")
            self.assertEqual(path.read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()

