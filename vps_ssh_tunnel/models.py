from __future__ import annotations

from dataclasses import dataclass

from .constants import DEFAULT_LOCAL_PORT, DEFAULT_SERVER, DEFAULT_SSH_PORT


class SettingsDataError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Settings:
    server: str = DEFAULT_SERVER
    local_port: int = DEFAULT_LOCAL_PORT
    ssh_port: int = DEFAULT_SSH_PORT
    auto_restart: bool = True

    def to_json_dict(self) -> dict[str, object]:
        return {
            "server": self.server,
            "localPort": self.local_port,
            "sshPort": self.ssh_port,
            "autoRestart": self.auto_restart,
        }

    @classmethod
    def from_json_dict(cls, data: object) -> "Settings":
        if not isinstance(data, dict):
            raise SettingsDataError("ожидался JSON-объект")
        required = ("server", "localPort", "sshPort", "autoRestart")
        if any(key not in data for key in required):
            raise SettingsDataError("в конфиге отсутствуют обязательные поля")
        server = data["server"]
        local_port = data["localPort"]
        ssh_port = data["sshPort"]
        auto_restart = data["autoRestart"]
        if not isinstance(server, str) or validate_server(server) is not None:
            raise SettingsDataError("некорректный сервер")
        if not _is_port(local_port):
            raise SettingsDataError("некорректный локальный порт")
        if not _is_port(ssh_port):
            raise SettingsDataError("некорректный SSH-порт")
        if type(auto_restart) is not bool:
            raise SettingsDataError("некорректный флаг автовосстановления")
        return cls(
            server=server.strip(),
            local_port=local_port,
            ssh_port=ssh_port,
            auto_restart=auto_restart,
        )


def _is_port(value: object) -> bool:
    return type(value) is int and 1 <= value <= 65535


def parse_port(text: str) -> int | None:
    try:
        value = int(text.strip(), 10)
    except (TypeError, ValueError):
        return None
    if not 1 <= value <= 65535:
        return None
    return value


def port_or(text: str, fallback: int) -> int:
    value = parse_port(text)
    return value if value is not None else fallback


def validate_server(value: str) -> str | None:
    server = value.strip()
    if not server:
        return "не указан сервер (user@host или алиас из ~/.ssh/config)"
    if len(server) > 512:
        return "имя сервера слишком длинное"
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in server):
        return "имя сервера не должно содержать пробелы или управляющие символы"
    if server.startswith("-"):
        return "имя сервера не может начинаться с символа «-»"
    if server.count("@") > 1:
        return "имя сервера должно быть в формате user@host или алиасом"
    if "@" in server:
        user, host = server.split("@", 1)
        if not user or not host:
            return "имя сервера должно быть в формате user@host или алиасом"
    return None


def validate_action_fields(
    server: str,
    local_port_text: str,
    ssh_port_text: str,
    auto_restart: bool,
    *,
    require_real_server: bool = True,
) -> tuple[Settings | None, str | None]:
    error = validate_server(server)
    if error is not None:
        return None, error
    normalized = server.strip()
    if require_real_server and normalized == DEFAULT_SERVER:
        return None, f"укажите реальный сервер вместо примера {DEFAULT_SERVER}"
    local_port = parse_port(local_port_text)
    if local_port is None:
        return None, "локальный порт должен быть числом от 1 до 65535"
    ssh_port = parse_port(ssh_port_text)
    if ssh_port is None:
        return None, "SSH-порт должен быть числом от 1 до 65535"
    return (
        Settings(
            server=normalized,
            local_port=local_port,
            ssh_port=ssh_port,
            auto_restart=auto_restart,
        ),
        None,
    )


def validate_local_port_text(local_port_text: str) -> tuple[int | None, str | None]:
    port = parse_port(local_port_text)
    if port is None:
        return None, "локальный порт должен быть числом от 1 до 65535"
    return port, None

