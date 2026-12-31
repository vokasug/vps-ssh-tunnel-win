from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from .constants import (
    CURL_MAX_TIME_SECONDS,
    HEALTH_URL,
    SSH_START_TIMEOUT_SECONDS,
    STOP_WAIT_SECONDS,
    TELEGRAM_URL,
)
from .models import Settings
from . import windows_api

CREATE_NO_WINDOW = 0x08000000
_SSH_OPTIONS_WITH_ARGUMENT = frozenset("BbcDEeFIiJLlmOopQRSWw")


@dataclass(frozen=True, slots=True)
class TunnelProcessInfo:
    pid: int
    arguments: tuple[str, ...]
    destination: str
    dynamic_port: int
    ssh_port: int

    @property
    def target(self) -> str:
        return self.destination

    def matches(self, settings: Settings) -> bool:
        return (
            self.dynamic_port == settings.local_port
            and self.ssh_port == settings.ssh_port
            and self.destination.casefold() == settings.server.strip().casefold()
        )


def _dynamic_port(specification: str) -> int | None:
    candidate = specification
    if not candidate.isdigit():
        if ":" not in candidate:
            return None
        candidate = candidate.rsplit(":", 1)[-1]
        if not candidate.isdigit():
            return None
    try:
        value = int(candidate, 10)
    except ValueError:
        return None
    return value if 1 <= value <= 65535 else None


def parse_ssh_tunnel_arguments(arguments: tuple[str, ...] | list[str]) -> TunnelProcessInfo | None:
    if not arguments:
        return None
    executable = PureWindowsPath(arguments[0]).name.casefold()
    if executable not in ("ssh.exe", "ssh"):
        return None
    args = list(arguments[1:])
    index = 0
    dynamic_spec: str | None = None
    ssh_port = 22
    target: str | None = None
    end_of_options = False
    while index < len(args):
        argument = args[index]
        if end_of_options:
            target = argument
            break
        if argument == "--":
            end_of_options = True
            index += 1
            continue
        if argument.startswith("--"):
            index += 1
            continue
        if argument.startswith("-") and len(argument) > 1:
            cursor = 1
            while cursor < len(argument):
                option = argument[cursor]
                if option in _SSH_OPTIONS_WITH_ARGUMENT:
                    if cursor + 1 < len(argument):
                        value = argument[cursor + 1 :]
                    else:
                        if index + 1 >= len(args):
                            return None
                        value = args[index + 1]
                        index += 1
                    if option == "D":
                        dynamic_spec = value
                    elif option == "p":
                        try:
                            ssh_port = int(value, 10)
                        except ValueError:
                            return None
                    break
                cursor += 1
            index += 1
            continue
        target = argument
        break
    if dynamic_spec is None or target is None:
        return None
    dynamic_port = _dynamic_port(dynamic_spec)
    if dynamic_port is None or not 1 <= ssh_port <= 65535:
        return None
    return TunnelProcessInfo(
        pid=0,
        arguments=tuple(arguments),
        destination=target,
        dynamic_port=dynamic_port,
        ssh_port=ssh_port,
    )


@dataclass(frozen=True, slots=True)
class TunnelCheckResult:
    working: bool
    process_running: bool
    port_listening: bool
    curl_exit_code: int
    local_port: int

    @property
    def failure_description(self) -> str:
        if self.working:
            return "туннель работает"
        if not self.process_running:
            if self.port_listening:
                return f"туннель не запущен: локальный порт {self.local_port} занят другим процессом"
            return f"туннель не запущен: локальный порт {self.local_port} не принимает подключения"
        reason = proxy_failure_reason(self.curl_exit_code)
        return f"туннель не отвечает: {reason}"


def proxy_failure_reason(status: int) -> str:
    if status == 0:
        return "сервер вернул некорректный HTTP-ответ"
    reasons = {
        -1: "не удалось запустить curl.exe для проверки",
        5: "локальный прокси не смог подключиться",
        6: "не удалось определить адрес проверочного сервера",
        7: "локальный прокси не отвечает",
        28: f"проверка через туннель не завершилась за {CURL_MAX_TIME_SECONDS} секунд",
        35: "соединение через туннель оборвалось",
        52: "соединение через туннель оборвалось",
        56: "соединение через туннель оборвалось",
    }
    return reasons.get(status, f"проверка через прокси не прошла (код curl {status})")


@dataclass(frozen=True, slots=True)
class TunnelStopResult:
    was_running: bool
    stopped: bool
    port_listening: bool


@dataclass(frozen=True, slots=True)
class TunnelStartResult:
    success: bool
    output: str = ""
    pid: int | None = None
    timed_out: bool = False
    error_message: str | None = None


def _system32() -> Path:
    return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"


def resolve_ssh_executable() -> str | None:
    candidates = [
        _system32() / "OpenSSH" / "ssh.exe",
        shutil.which("ssh.exe"),
        shutil.which("ssh"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def resolve_curl_executable() -> str | None:
    candidates = [shutil.which("curl.exe"), _system32() / "curl.exe"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def describe_start_failure(output: str) -> str:
    lower = output.casefold()
    mappings = [
        (
            ("permission denied", "no supported authentication methods", "too many authentication failures"),
            "SSH-сервер отклонил подключение: проверьте ключ и имя пользователя",
        ),
        (
            ("host key verification failed", "remote host identification has changed"),
            "SSH-сервер не прошёл проверку ключа",
        ),
        (("could not resolve hostname",), "не удалось определить адрес SSH-сервера"),
        (
            ("connection timed out", "operation timed out"),
            "SSH-сервер не ответил вовремя",
        ),
        (("connection refused",), "SSH-сервер отклонил подключение"),
        (
            ("no route to host", "network is unreachable"),
            "SSH-сервер недоступен по сети",
        ),
        (
            ("address already in use", "cannot listen to port", "bind to port"),
            "локальный порт уже используется",
        ),
        (
            ("connection closed", "connection reset"),
            "SSH-сервер закрыл подключение",
        ),
    ]
    for needles, message in mappings:
        if any(needle in lower for needle in needles):
            return message
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    compact = re.sub(r"\s+", " ", lines[-1] if lines else "").strip()
    if not compact:
        return "SSH-сервер не сообщил причину"
    return f"SSH-сервер вернул ошибку: {compact[:240]}"


class _OwnedProcess:
    def __init__(
        self,
        process: subprocess.Popen[bytes],
        job: windows_api.JobObject | None,
        reader: threading.Thread | None,
        output: bytearray,
    ) -> None:
        self.process = process
        self.job = job
        self.reader = reader
        self.output = output


class TunnelManager:
    def __init__(
        self,
        *,
        ssh_executable: str | None = None,
        curl_executable: str | None = None,
        extra_ssh_args: tuple[str, ...] | list[str] | None = None,
    ) -> None:
        self.ssh_executable = ssh_executable or resolve_ssh_executable()
        self.curl_executable = curl_executable or resolve_curl_executable()
        self.extra_ssh_args = tuple(extra_ssh_args or ())
        self._owned: dict[int, _OwnedProcess] = {}
        self._lock = threading.RLock()
        self._closing = False

    def _build_start_arguments(self, settings: Settings) -> list[str]:
        return [
            self.ssh_executable or "ssh.exe",
            "-D",
            str(settings.local_port),
            "-N",
            "-p",
            str(settings.ssh_port),
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            "TCPKeepAlive=no",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=2",
            *self.extra_ssh_args,
            "--",
            settings.server.strip(),
        ]

    def running_tunnels(self, local_port: int) -> list[TunnelProcessInfo]:
        self._reap_children()
        result: list[TunnelProcessInfo] = []
        for process in windows_api.iter_processes({"ssh.exe", "ssh"}):
            if not process.command_line:
                continue
            info = parse_ssh_tunnel_arguments(
                windows_api.split_command_line(process.command_line)
            )
            if info is None or info.dynamic_port != local_port:
                continue
            result.append(
                TunnelProcessInfo(
                    pid=process.pid,
                    arguments=info.arguments,
                    destination=info.destination,
                    dynamic_port=info.dynamic_port,
                    ssh_port=info.ssh_port,
                )
            )
        return result

    def is_tunnel_process_running(self, local_port: int) -> bool:
        return bool(self.running_tunnels(local_port))

    def is_port_listening(self, local_port: int) -> bool:
        return windows_api.is_port_listening(local_port)

    def _run_curl(self, url: str, local_port: int) -> tuple[int, str]:
        if not self.curl_executable:
            return -1, ""
        arguments = [
            self.curl_executable,
            "-4",
            "--socks5",
            f"127.0.0.1:{local_port}",
            "-sS",
            "-o",
            "NUL",
            "-w",
            "%{http_code}",
            "--max-time",
            str(CURL_MAX_TIME_SECONDS),
            url,
        ]
        try:
            completed = subprocess.run(
                arguments,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=CURL_MAX_TIME_SECONDS + 2,
                creationflags=CREATE_NO_WINDOW,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return 28, ""
        except OSError:
            return -1, ""
        output = completed.stdout.decode("utf-8", errors="replace").strip()
        return int(completed.returncode), output

    def check_url(self, url: str, local_port: int) -> TunnelCheckResult:
        status, output = self._run_curl(url, local_port)
        http_code = 0
        try:
            http_code = int(output.strip())
        except ValueError:
            pass
        working = status == 0 and 100 <= http_code <= 599
        if working:
            return TunnelCheckResult(True, True, True, status, local_port)
        process_running = self.is_tunnel_process_running(local_port)
        port_listening = True if process_running else self.is_port_listening(local_port)
        return TunnelCheckResult(
            False, process_running, port_listening, status, local_port
        )

    def check(self, local_port: int) -> TunnelCheckResult:
        return self.check_url(HEALTH_URL, local_port)

    def check_telegram(
        self, local_port: int, url: str = TELEGRAM_URL
    ) -> tuple[bool, str]:
        status, output = self._run_curl(url, local_port)
        http_code = 0
        try:
            http_code = int(output.strip())
        except ValueError:
            pass
        if status == 0 and 100 <= http_code <= 599:
            return True, ""
        return False, proxy_failure_reason(status)

    def start(self, settings: Settings) -> TunnelStartResult:
        if self._closing:
            return TunnelStartResult(False, error_message="приложение завершает работу")
        if not self.ssh_executable:
            return TunnelStartResult(
                False,
                error_message="SSH-клиент OpenSSH не найден. Установите компонент Windows «Клиент OpenSSH»",
            )
        if self.is_port_listening(settings.local_port):
            return TunnelStartResult(False, error_message="локальный порт уже используется")

        arguments = self._build_start_arguments(settings)
        try:
            process = subprocess.Popen(
                arguments,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as error:
            message = error.strerror or str(error)
            return TunnelStartResult(
                False, error_message=f"не удалось запустить SSH-клиент: {message}"
            )

        job = windows_api.assign_new_job(process.pid)
        output = bytearray()

        def drain_stderr() -> None:
            stream = process.stderr
            if stream is None:
                return
            try:
                while True:
                    chunk = stream.read(1024)
                    if not chunk:
                        break
                    output.extend(chunk)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    stream.close()
                except OSError:
                    pass

        reader = threading.Thread(
            target=drain_stderr, name="vps-ssh-stderr", daemon=True
        )
        reader.start()
        deadline = time.monotonic() + SSH_START_TIMEOUT_SECONDS

        def decoded_output() -> str:
            return bytes(output).decode("utf-8", errors="replace")

        while time.monotonic() < deadline:
            returncode = process.poll()
            if returncode is not None:
                reader.join(timeout=0.5)
                text = decoded_output()
                if job is not None:
                    job.close()
                return TunnelStartResult(False, output=text)
            if self.is_port_listening(settings.local_port):
                with self._lock:
                    self._owned[process.pid] = _OwnedProcess(
                        process, job, reader, output
                    )
                return TunnelStartResult(True, pid=process.pid)
            time.sleep(0.1)

        self._terminate_process(process, job)
        reader.join(timeout=0.5)
        return TunnelStartResult(False, output=decoded_output(), timed_out=True)

    @staticmethod
    def _terminate_process(
        process: subprocess.Popen[bytes], job: windows_api.JobObject | None
    ) -> None:
        if job is not None:
            job.terminate()
        elif process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
        if job is not None:
            job.close()

    def _reap_children(self) -> None:
        with self._lock:
            dead: list[int] = []
            for pid, owned in self._owned.items():
                if owned.process.poll() is not None:
                    if owned.reader is not None:
                        owned.reader.join(timeout=0.1)
                    if owned.job is not None:
                        owned.job.close()
                    dead.append(pid)
            for pid in dead:
                self._owned.pop(pid, None)

    def stop(self, local_port: int) -> TunnelStopResult:
        tunnels = self.running_tunnels(local_port)
        was_running = bool(tunnels)
        for tunnel in tunnels:
            windows_api.terminate_pid(tunnel.pid)
        if was_running:
            windows_api.wait_until(
                lambda: not self.is_tunnel_process_running(local_port),
                STOP_WAIT_SECONDS,
                0.1,
            )
            self._reap_children()
        process_running = self.is_tunnel_process_running(local_port)
        stopped = not process_running
        port_listening = self.is_port_listening(local_port) if stopped else True
        return TunnelStopResult(was_running, stopped, port_listening)

    def shutdown(self, local_port: int) -> None:
        self._closing = True
        try:
            self.stop(local_port)
        finally:
            with self._lock:
                owned_values = list(self._owned.values())
                self._owned.clear()
            for owned in owned_values:
                if owned.process.poll() is None:
                    self._terminate_process(owned.process, owned.job)
                elif owned.job is not None:
                    owned.job.close()
                if owned.reader is not None:
                    owned.reader.join(timeout=0.2)
