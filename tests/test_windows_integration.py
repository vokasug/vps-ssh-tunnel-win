from __future__ import annotations

import os
import socket
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from vps_ssh_tunnel import windows_api
from vps_ssh_tunnel.constants import DEFAULT_SERVER
from vps_ssh_tunnel.models import Settings
from vps_ssh_tunnel.opencode_manager import OpencodeTelegramManager
from vps_ssh_tunnel import power_monitor as power_module
from vps_ssh_tunnel.power_monitor import WindowsPowerMonitor
from vps_ssh_tunnel.tunnel_manager import TunnelManager

try:
    import asyncssh  # noqa: F401
except ImportError:
    asyncssh = None


class WindowsNativeHelpersTests(unittest.TestCase):
    def test_single_instance_mutex(self) -> None:
        name = "Local\\VpsSshTunnelTest_" + uuid.uuid4().hex
        first = windows_api.SingleInstanceMutex(name)
        try:
            self.assertFalse(first.already_exists)
            second = windows_api.SingleInstanceMutex(name)
            try:
                self.assertTrue(second.already_exists)
            finally:
                second.close()
        finally:
            first.close()
        third = windows_api.SingleInstanceMutex(name)
        try:
            self.assertFalse(third.already_exists)
        finally:
            third.close()

    def test_power_monitor_receives_windows_power_broadcast(self) -> None:
        events: list[tuple[str, str]] = []
        monitor = WindowsPowerMonitor(
            lambda reason: events.append(("suspend", reason)),
            lambda reason: events.append(("resume", reason)),
        )
        monitor.start()
        try:
            self.assertIsNotNone(monitor._hwnd)
            power_module.user32.PostMessageW(
                monitor._hwnd, power_module.WM_POWERBROADCAST, power_module.PBT_APMSUSPEND, 0
            )
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and not any(
                kind == "suspend" and "спящий" in reason for kind, reason in events
            ):
                time.sleep(0.02)
            self.assertIn(("suspend", "Система переходит в спящий режим"), events)
        finally:
            monitor.stop()

    def test_tcp_listener_table_tracks_live_socket(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = int(listener.getsockname()[1])
            self.assertTrue(windows_api.is_port_listening(port))
        self.assertFalse(windows_api.is_port_listening(port))

    def test_process_command_line_and_argument_splitting(self) -> None:
        processes = windows_api.iter_processes({"python.exe"})
        own = next(process for process in processes if process.pid == os.getpid())
        self.assertIsNotNone(own.command_line)
        self.assertIn("unittest", own.command_line)
        parts = windows_api.split_command_line(
            '"C:\\Program Files\\OpenSSH\\ssh.exe" -D "1080" -o "BatchMode=yes" -- user@example.net'
        )
        self.assertEqual(
            parts,
            [
                "C:\\Program Files\\OpenSSH\\ssh.exe",
                "-D",
                "1080",
                "-o",
                "BatchMode=yes",
                "--",
                "user@example.net",
            ],
        )

    def test_job_object_kills_child_when_closed(self) -> None:
        import subprocess

        process = subprocess.Popen(
            ["cmd.exe", "/d", "/c", "ping -n 30 127.0.0.1 > NUL"],
            creationflags=0x08000000,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            job = windows_api.assign_new_job(process.pid)
            self.assertIsNotNone(job)
            job.close()
            process.wait(timeout=5)
            self.assertIsNotNone(process.poll())
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)

    def test_resolved_tools_exist(self) -> None:
        from vps_ssh_tunnel.tunnel_manager import (
            resolve_curl_executable,
            resolve_ssh_executable,
        )

        self.assertTrue(Path(resolve_ssh_executable() or "").is_file())
        self.assertTrue(Path(resolve_curl_executable() or "").is_file())

    def test_opencode_bot_manager_launches_and_stops_windows_batch_shim(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            appdata = root / "appdata"
            script = root / "opencode-telegram.cmd"
            bot = root / "fake_bot.py"
            bot.write_text(
                "import os, pathlib, time\n"
                "logs = pathlib.Path(os.environ['APPDATA']) / 'opencode-telegram-bot' / 'logs'\n"
                "logs.mkdir(parents=True, exist_ok=True)\n"
                "(logs / 'bot-2026-01-01.log').write_text('Bot @fake started!\\n', encoding='utf-8')\n"
                "time.sleep(60)\n",
                encoding="utf-8",
            )
            script.write_text(
                f'@echo off\r\n"{sys.executable}" "{bot}"\r\n', encoding="utf-8"
            )
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen(1)
                service_port = int(listener.getsockname()[1])
                env = dict(os.environ)
                env["APPDATA"] = str(appdata)

                def which(name: str, path: str | None = None) -> str | None:
                    return str(script) if name == "opencode-telegram" else None

                manager = OpencodeTelegramManager(
                    env=env,
                    which=which,
                    service_port=service_port,
                    process_lister=windows_api.iter_processes,
                )
                logs: list[str] = []
                try:
                    ok, error = manager.start(logs.append)
                    self.assertTrue(ok, error)
                    self.assertTrue(
                        any("OpenCode V2 service уже работает" in line for line in logs)
                    )
                    self.assertIn("Telegram-бот OpenCode запущен", logs)
                    self.assertTrue(manager.bot_running())
                    self.assertTrue(manager.probe().running)
                    manager.stop(logs.append)
                    self.assertFalse(manager.bot_running())
                    self.assertFalse(manager.probe().running)
                    self.assertTrue(any("остановлен" in line for line in logs))
                finally:
                    manager.shutdown_sync()
            time.sleep(0.3)
            self.assertFalse(manager.bot_running())


@unittest.skipIf(asyncssh is None, "asyncssh не установлен (requirements-test.txt)")
class RealOpenSshTunnelIntegrationTests(unittest.TestCase):
    def test_real_openssh_socks5_tunnel_end_to_end(self) -> None:
        from tests.integration_ssh import LocalHttpTarget, LocalSshServer, free_tcp_port

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            http_target = LocalHttpTarget().start()
            ssh_server = LocalSshServer(root / "ssh").start()
            local_port = free_tcp_port()
            tunnel = TunnelManager(extra_ssh_args=("-F", str(ssh_server.config_path)))
            settings = Settings("tunnel-test", local_port, ssh_server.port, True)
            try:
                start = tunnel.start(settings)
                self.assertTrue(start.success, start)
                self.assertIsNotNone(start.pid)
                self.assertTrue(windows_api.is_port_listening(local_port))
                running = tunnel.running_tunnels(local_port)
                self.assertEqual(len(running), 1)
                self.assertTrue(running[0].matches(settings))
                self.assertEqual(running[0].destination, "tunnel-test")
                self.assertEqual(running[0].ssh_port, ssh_server.port)
                self.assertFalse(
                    running[0].matches(
                        Settings(
                            "tunnel-test",
                            local_port,
                            ssh_server.port + 1,
                            True,
                        )
                    )
                )
                result = tunnel.check_url(http_target.url, local_port)
                self.assertTrue(result.working, result)
                self.assertEqual(result.curl_exit_code, 0)
                telegram_ok, reason = tunnel.check_telegram(
                    local_port, url=http_target.url
                )
                self.assertTrue(telegram_ok, reason)

                unavailable_ok, unavailable_reason = tunnel.check_telegram(
                    local_port, url="http://127.0.0.1:1/unreachable"
                )
                self.assertFalse(unavailable_ok)
                self.assertTrue(unavailable_reason)

                stopped = tunnel.stop(local_port)
                self.assertTrue(stopped.was_running)
                self.assertTrue(stopped.stopped)
                self.assertFalse(stopped.port_listening)
                self.assertEqual(tunnel.running_tunnels(local_port), [])
                self.assertFalse(windows_api.is_port_listening(local_port))

                check_after = tunnel.check_url(http_target.url, local_port)
                self.assertFalse(check_after.working)
                self.assertFalse(check_after.process_running)
                self.assertFalse(check_after.port_listening)
            finally:
                tunnel.shutdown(local_port)
                ssh_server.stop()
                http_target.stop()

    def test_failed_authentication_reports_reason_and_frees_port(self) -> None:
        from tests.integration_ssh import LocalSshServer, free_tcp_port

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ssh_server = LocalSshServer(root / "ssh").start()
            wrong_key = root / "wrong_key"
            wrong_key.write_bytes(ssh_server.host_key.export_private_key("openssh"))
            bad_config = root / "bad_config"
            bad_config.write_text(
                "Host tunnel-test\n"
                "  HostName 127.0.0.1\n"
                "  User tunnel\n"
                f"  IdentityFile {wrong_key}\n"
                "  IdentitiesOnly yes\n"
                "  StrictHostKeyChecking yes\n"
                f"  UserKnownHostsFile {ssh_server.known_hosts_path}\n"
                "  GlobalKnownHostsFile NUL\n"
                "  BatchMode yes\n",
                encoding="utf-8",
            )
            local_port = free_tcp_port()
            tunnel = TunnelManager(extra_ssh_args=("-F", str(bad_config)))
            try:
                start = tunnel.start(
                    Settings("tunnel-test", local_port, ssh_server.port, True)
                )
                self.assertFalse(start.success)
                self.assertIn("Permission denied", start.output)
                self.assertFalse(windows_api.is_port_listening(local_port))
                self.assertEqual(tunnel.running_tunnels(local_port), [])
            finally:
                tunnel.shutdown(local_port)
                ssh_server.stop()

    def test_refuses_start_when_local_port_is_occupied_by_other_program(self) -> None:
        from tests.integration_ssh import LocalSshServer, free_tcp_port

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ssh_server = LocalSshServer(root / "ssh").start()
            tunnel = TunnelManager(extra_ssh_args=("-F", str(ssh_server.config_path)))
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen(1)
                local_port = int(listener.getsockname()[1])
                try:
                    start = tunnel.start(
                        Settings("tunnel-test", local_port, ssh_server.port, True)
                    )
                    self.assertFalse(start.success)
                    self.assertEqual(start.error_message, "локальный порт уже используется")
                finally:
                    tunnel.shutdown(local_port)
            ssh_server.stop()


if __name__ == "__main__":
    unittest.main()
