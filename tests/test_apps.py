from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vps_ssh_tunnel import windows_api
from vps_ssh_tunnel.apps import APP_SPECS, ApplicationService


class ApplicationLocatorTests(unittest.TestCase):
    def test_known_browser_and_telegram_locations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chrome = root / "ProgramFiles" / "Google" / "Chrome" / "Application" / "chrome.exe"
            chrome.parent.mkdir(parents=True)
            chrome.write_bytes(b"fake")
            yandex = root / "LocalAppData" / "Yandex" / "YandexBrowser" / "Application" / "browser.exe"
            yandex.parent.mkdir(parents=True)
            yandex.write_bytes(b"fake")
            telegram = root / "Roaming" / "Telegram Desktop" / "Telegram.exe"
            telegram.parent.mkdir(parents=True)
            telegram.write_bytes(b"fake")
            env = {
                "ProgramFiles": str(root / "ProgramFiles"),
                "LOCALAPPDATA": str(root / "LocalAppData"),
                "APPDATA": str(root / "Roaming"),
            }
            service = ApplicationService(env=env, registry_lookup=lambda _name: [])
            self.assertEqual(service.find_executable(APP_SPECS["chrome"]), str(chrome))
            self.assertEqual(service.find_executable(APP_SPECS["yandex"]), str(yandex))
            self.assertEqual(service.find_executable(APP_SPECS["telegram"]), str(telegram))
            self.assertIsNone(service.find_executable(APP_SPECS["brave"]))

    def test_yandex_rejects_an_unrelated_browser_exe(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unrelated = root / "OtherApp" / "browser.exe"
            unrelated.parent.mkdir(parents=True)
            unrelated.write_bytes(b"fake")
            env = {"LOCALAPPDATA": str(root), "ProgramFiles": str(root), "ProgramFiles(x86)": str(root)}
            service = ApplicationService(env=env, registry_lookup=lambda _name: [unrelated])
            self.assertIsNone(service.find_executable(APP_SPECS["yandex"]))


class ApplicationServiceTests(unittest.TestCase):
    def _fake_install(self, directory: str) -> tuple[ApplicationService, Path, str]:
        root = Path(directory)
        exe = root / "Google" / "Chrome" / "Application" / "chrome.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"fake")
        env = {"ProgramFiles": str(root)}
        return ApplicationService(env=env, registry_lookup=lambda _name: []), exe, str(exe)

    def test_launch_serializes_socks5_flag_and_verifies_command_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            service, exe, exe_path = self._fake_install(directory)
            state = {"now": 0.0, "calls": 0}
            command = f'"{exe_path}" --proxy-server=socks5://127.0.0.1:1080'

            def fake_popen(*args, **kwargs):
                state["popen"] = (args, kwargs)
                return object()

            def process_lister(names):
                state["calls"] += 1
                if state["calls"] < 2:
                    return []
                return [
                    windows_api.ProcessInfo(99, "chrome.exe", exe_path, command)
                ]

            def sleeper(seconds):
                state["now"] += seconds

            service._popen = fake_popen
            service._process_lister = process_lister
            service._clock = lambda: state["now"]
            service._sleep = sleeper
            result = service.launch(APP_SPECS["chrome"], 1080)
            self.assertTrue(result.success)
            call_args, call_kwargs = state["popen"]
            self.assertEqual(
                call_args[0],
                [exe_path, "--proxy-server=socks5://127.0.0.1:1080"],
            )
            self.assertIn("creationflags", call_kwargs)

    def test_launch_reports_missing_proxy_when_process_has_no_flag(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            service, exe, exe_path = self._fake_install(directory)
            state = {"now": 0.0}

            def fake_popen(*args, **kwargs):
                return object()

            def process_lister(names):
                return [
                    windows_api.ProcessInfo(99, "chrome.exe", exe_path, f'"{exe_path}"')
                ]

            def sleeper(seconds):
                state["now"] += seconds

            service._popen = fake_popen
            service._process_lister = process_lister
            service._clock = lambda: state["now"]
            service._sleep = sleeper
            result = service.launch(APP_SPECS["chrome"], 1081)
            self.assertFalse(result.success)
            self.assertEqual(
                result.error_message,
                "Chrome запущен, но без прокси 127.0.0.1:1081",
            )
            self.assertGreaterEqual(state["now"], 10.0)

    def test_close_requests_graceful_close_and_waits(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            service, exe, exe_path = self._fake_install(directory)
            state = {"now": 0.0, "running": True, "sent": []}

            def process_lister(names):
                if not state["running"]:
                    return []
                command = f'"{exe_path}" --proxy-server=socks5://127.0.0.1:1080'
                return [windows_api.ProcessInfo(99, "chrome.exe", exe_path, command)]

            def sender(pids):
                state["sent"].extend(pids)
                state["running"] = False
                return True

            def sleeper(seconds):
                state["now"] += seconds

            service._process_lister = process_lister
            service._close_sender = sender
            service._clock = lambda: state["now"]
            service._sleep = sleeper
            self.assertTrue(service.close(APP_SPECS["chrome"]))
            self.assertEqual(state["sent"], [99])
            self.assertFalse(service.is_running(APP_SPECS["chrome"]))

    def test_app_paths_do_not_escape_the_selected_executable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            service, _exe, exe_path = self._fake_install(directory)
            same_name_elsewhere = str(Path(directory) / "Other" / "chrome.exe")
            processes = [
                windows_api.ProcessInfo(1, "chrome.exe", same_name_elsewhere, '"chrome.exe"'),
                windows_api.ProcessInfo(2, "chrome.exe", exe_path, '"chrome.exe"'),
            ]
            service._process_lister = lambda names: processes
            running = service.running_processes(APP_SPECS["chrome"], exe_path)
            self.assertEqual([process.pid for process in running], [2])


if __name__ == "__main__":
    unittest.main()

