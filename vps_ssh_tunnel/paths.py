from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def default_data_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "VpsSshTunnel"
    return Path.home() / ".config" / "vps-ssh-tunnel"


def data_dir() -> Path:
    override = os.environ.get("VPS_SSH_TUNNEL_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return default_data_dir()


def ssh_config_path() -> Path:
    override = os.environ.get("VPS_SSH_TUNNEL_SSH_CONFIG")
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / ".ssh" / "config"


@dataclass(frozen=True, slots=True)
class AppPaths:
    data_dir: Path
    settings_file: Path
    log_file: Path
    ssh_config: Path

    @classmethod
    def discover(cls) -> "AppPaths":
        directory = data_dir()
        return cls(
            data_dir=directory,
            settings_file=directory / "settings.json",
            log_file=directory / "vps-ssh-tunnel.log",
            ssh_config=ssh_config_path(),
        )

