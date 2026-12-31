from __future__ import annotations

import unittest

from vps_ssh_tunnel.models import Settings
from vps_ssh_tunnel.tunnel_manager import (
    TunnelCheckResult,
    describe_start_failure,
    parse_ssh_tunnel_arguments,
    proxy_failure_reason,
)


class TunnelArgumentParserTests(unittest.TestCase):
    def test_parses_app_arguments(self) -> None:
        argv = [
            r"C:\Windows\System32\OpenSSH\ssh.exe",
            "-D", "1080", "-N", "-p", "2222",
            "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
            "--", "user@example.net",
        ]
        parsed = parse_ssh_tunnel_arguments(argv)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.dynamic_port, 1080)
        self.assertEqual(parsed.ssh_port, 2222)
        self.assertEqual(parsed.destination, "user@example.net")
        self.assertEqual(parsed.target, "user@example.net")

    def test_parses_attached_options_and_default_port(self) -> None:
        parsed = parse_ssh_tunnel_arguments(["ssh", "-ND1080", "my-vps"])
        self.assertIsNotNone(parsed)
        self.assertEqual((parsed.dynamic_port, parsed.ssh_port, parsed.destination), (1080, 22, "my-vps"))
        parsed = parse_ssh_tunnel_arguments(["ssh", "-D127.0.0.1:1081", "-p2200", "-F", "a path", "alias"])
        self.assertIsNotNone(parsed)
        self.assertEqual((parsed.dynamic_port, parsed.ssh_port, parsed.destination), (1081, 2200, "alias"))
        parsed = parse_ssh_tunnel_arguments(["ssh", "-D", "[::1]:1082", "-o", "User=someone", "alias"])
        self.assertEqual((parsed.dynamic_port, parsed.destination), (1082, "alias"))

    def test_rejects_non_tunnels(self) -> None:
        self.assertIsNone(parse_ssh_tunnel_arguments(["ssh", "host", "echo", "-D", "1080"]))
        self.assertIsNone(parse_ssh_tunnel_arguments(["ssh", "-D", "1080"]))
        self.assertIsNone(parse_ssh_tunnel_arguments(["curl.exe", "-D", "1080", "host"]))
        self.assertIsNone(parse_ssh_tunnel_arguments(["ssh", "-D", "notaport", "host"]))

    def test_matches_settings(self) -> None:
        parsed = parse_ssh_tunnel_arguments(["ssh.exe", "-D", "1080", "-p", "22", "--", "Tunnel@Host"])
        self.assertTrue(parsed.matches(Settings("tunnel@host", 1080, 22, True)))
        self.assertFalse(parsed.matches(Settings("tunnel@host", 1081, 22, True)))
        self.assertFalse(parsed.matches(Settings("tunnel@host", 1080, 2222, True)))
        self.assertFalse(parsed.matches(Settings("other@host", 1080, 22, True)))


class TunnelFailureDescriptionTests(unittest.TestCase):
    def test_check_result_wording(self) -> None:
        self.assertEqual(TunnelCheckResult(True, True, True, 0, 1080).failure_description, "туннель работает")
        busy = TunnelCheckResult(False, False, True, 7, 1080)
        self.assertEqual(busy.failure_description, "туннель не запущен: локальный порт 1080 занят другим процессом")
        missing = TunnelCheckResult(False, False, False, 7, 1080)
        self.assertEqual(missing.failure_description, "туннель не запущен: локальный порт 1080 не принимает подключения")
        live = TunnelCheckResult(False, True, True, 28, 1080)
        self.assertEqual(live.failure_description, "туннель не отвечает: проверка через туннель не завершилась за 10 секунд")
        self.assertEqual(proxy_failure_reason(7), "локальный прокси не отвечает")
        self.assertEqual(proxy_failure_reason(0), "сервер вернул некорректный HTTP-ответ")
        self.assertIn("код curl 42", proxy_failure_reason(42))

    def test_describes_start_failures(self) -> None:
        cases = {
            "Permission denied (publickey).": "SSH-сервер отклонил подключение: проверьте ключ и имя пользователя",
            "Host key verification failed.": "SSH-сервер не прошёл проверку ключа",
            "ssh: Could not resolve hostname vps: Name or service not known": "не удалось определить адрес SSH-сервера",
            "ssh: connect to host vps port 22: Connection timed out": "SSH-сервер не ответил вовремя",
            "ssh: connect to host vps port 22: Connection refused": "SSH-сервер отклонил подключение",
            "ssh: connect to host vps port 22: No route to host": "SSH-сервер недоступен по сети",
            "bind [127.0.0.1]:1080: Address already in use": "локальный порт уже используется",
            "Connection reset by 203.0.113.4 port 22": "SSH-сервер закрыл подключение",
        }
        for output, expected in cases.items():
            with self.subTest(output=output):
                self.assertEqual(describe_start_failure(output), expected)

    def test_describe_unrecognized_and_empty(self) -> None:
        self.assertEqual(describe_start_failure(""), "SSH-сервер не сообщил причину")
        self.assertEqual(describe_start_failure(" \n \n"), "SSH-сервер не сообщил причину")
        self.assertEqual(
            describe_start_failure("first line\n  something   unusual  happened  \n"),
            "SSH-сервер вернул ошибку: something unusual happened",
        )
        long_line = "x" * 300
        self.assertEqual(len(describe_start_failure(long_line)), len("SSH-сервер вернул ошибку: ") + 240)


if __name__ == "__main__":
    unittest.main()
