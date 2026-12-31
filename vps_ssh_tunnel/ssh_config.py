from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SshHost:
    alias: str
    hostname: str


def parse_ssh_config(text: str) -> list[SshHost]:
    hosts: list[SshHost] = []
    aliases: list[str] = []
    hostname: str | None = None

    def flush() -> None:
        nonlocal aliases, hostname
        if hostname:
            for alias in aliases:
                hosts.append(SshHost(alias=alias, hostname=hostname))
        aliases = []
        hostname = None

    for raw_line in text.splitlines():
        line = raw_line.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        parts = [part for part in re.split(r"[ \t=]+", line) if part]
        if not parts:
            continue
        key = parts[0].lower()
        if key == "host":
            flush()
            aliases = [
                token
                for token in parts[1:]
                if not any(marker in token for marker in ("*", "?", "!"))
            ]
        elif key == "match":
            flush()
        elif key == "hostname" and len(parts) > 1:
            hostname = parts[1]
    flush()

    unique: dict[str, SshHost] = {}
    for host in hosts:
        unique.setdefault(host.alias.casefold(), host)
    return sorted(unique.values(), key=lambda host: host.alias.casefold())


def load_ssh_hosts(path: Path) -> list[SshHost]:
    try:
        text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    return parse_ssh_config(text)

