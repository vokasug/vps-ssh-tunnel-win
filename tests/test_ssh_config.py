from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vps_ssh_tunnel.ssh_config import SshHost, load_ssh_hosts, parse_ssh_config


class SshConfigTests(unittest.TestCase):
    def test_parses_hosts_and_aliases(self) -> None:
        text = """
# comment
Host beta alpha
    HostName 203.0.113.5
    User example

Host=gamma
  HostName=example.test
Host *
  HostName 192.0.2.99
Host wildcard-* literal
  HostName 192.0.2.50
Host !blocked good
  HostName 198.51.100.7
Match host example
  HostName 203.0.113.99
Host delta
  User someone
  HostName 203.0.113.8
Host alpha
  HostName 203.0.113.100
"""
        self.assertEqual(
            parse_ssh_config(text),
            [
                SshHost("alpha", "203.0.113.5"),
                SshHost("beta", "203.0.113.5"),
                SshHost("delta", "203.0.113.8"),
                SshHost("gamma", "example.test"),
                SshHost("good", "198.51.100.7"),
                SshHost("literal", "192.0.2.50"),
            ],
        )

    def test_ignores_hosts_without_hostname_and_case_sorts(self) -> None:
        text = "Host zeta\n HostName host.z\nHost Alpha\n HostName host.a\nHost nameless\n"
        self.assertEqual(
            parse_ssh_config(text),
            [SshHost("Alpha", "host.a"), SshHost("zeta", "host.z")],
        )

    def test_load_handles_missing_and_bom(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(load_ssh_hosts(root / "missing"), [])
            path = root / "config"
            path.write_text("\ufeffHost one\n HostName one.example\n", encoding="utf-8")
            self.assertEqual(load_ssh_hosts(path), [SshHost("one", "one.example")])


if __name__ == "__main__":
    unittest.main()
