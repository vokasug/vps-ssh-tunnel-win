from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from . import windows_api
from .constants import (
    OPENCODE_BOT_START_TIMEOUT_SECONDS,
    OPENCODE_SERVICE_PORT,
    OPENCODE_START_TIMEOUT_SECONDS,
    STOP_WAIT_SECONDS,
)
from .runtime import InlineDispatcher

CREATE_NO_WINDOW = 0x08000000
_BOT_PROCESS_NAMES = {
    "node.exe",
    "cmd.exe",
    "bun.exe",
    "opencode-telegram.exe",
    "opencode-telegram-bot.exe",
}


def display_name(name: str) -> str:
    if name == "serve":
        return "OpenCode V2 service"
    if name == "bot":
        return "Telegram-бот OpenCode"
    return name


@dataclass(frozen=True, slots=True)
class OpencodeStatus:
    serve: bool
    bot: bool

    @property
    def running(self) -> bool:
        return self.serve and self.bot


class _OwnedProcess:
    def __init__(
        self,
        name: str,
        process: subprocess.Popen[bytes],
        job: windows_api.JobObject | None,
    ) -> None:
        self.name = name
        self.process = process
        self.job = job
        self.expected = False
        self.confirmed = False


class OpencodeTelegramManager:
    def __init__(
        self,
        *,
        dispatcher=None,
        env: Mapping[str, str] | None = None,
        process_lister: Callable[..., list[windows_api.ProcessInfo]] = windows_api.iter_processes,
        which: Callable[..., str | None] = shutil.which,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        service_port: int = OPENCODE_SERVICE_PORT,
    ) -> None:
        self._dispatcher = dispatcher or InlineDispatcher()
        self._env = dict(os.environ if env is None else env)
        self._process_lister = process_lister
        self._which = which
        self._sleep = sleeper
        self._clock = clock
        self.service_port = service_port
        self._lock = threading.RLock()
        self._owned: dict[str, _OwnedProcess] = {}
        self._exit_handler: Callable[[str], None] | None = None
        appdata = self._env.get("APPDATA")
        self.bot_home = (
            Path(appdata) / "opencode-telegram-bot"
            if appdata
            else Path.home() / "AppData" / "Roaming" / "opencode-telegram-bot"
        )

    def set_process_exit_handler(self, handler: Callable[[str], None] | None) -> None:
        self._exit_handler = handler

    def _path_from_env(self, key: str, *parts: str) -> str | None:
        root = self._env.get(key)
        if not root:
            return None
        candidate = Path(root).joinpath(*parts)
        return str(candidate) if candidate.is_file() else None

    def find_opencode(self) -> str | None:
        for candidate in (self._which("opencode", path=self._env.get("PATH")),):
            if candidate:
                return candidate
        for key, parts in (
            ("USERPROFILE", (".opencode", "bin", "opencode.exe")),
            ("USERPROFILE", (".opencode", "bin", "opencode.cmd")),
            ("APPDATA", ("npm", "opencode.cmd")),
            ("APPDATA", ("npm", "opencode.exe")),
        ):
            candidate = self._path_from_env(key, *parts)
            if candidate:
                return candidate
        return None

    def find_bot(self) -> str | None:
        candidate = self._which("opencode-telegram", path=self._env.get("PATH"))
        if candidate:
            return candidate
        for key, parts in (
            ("APPDATA", ("npm", "opencode-telegram.cmd")),
            ("APPDATA", ("npm", "opencode-telegram.exe")),
        ):
            candidate = self._path_from_env(key, *parts)
            if candidate:
                return candidate
        return None

    def preflight_error(self) -> str | None:
        if not self.find_opencode():
            return "opencode не найден в PATH (требуется OpenCode V2)"
        if not self.find_bot():
            return (
                "opencode-telegram не найден в PATH. "
                "Установите @grinev/opencode-telegram-bot"
            )
        return None

    def _bot_patterns(self) -> tuple[str, ...]:
        patterns = ["opencode-telegram-bot", "opencode-telegram.cmd", "opencode-telegram.exe"]
        bot = self.find_bot()
        if bot:
            patterns.append(os.path.normcase(bot).replace("/", "\\"))
        return tuple(patterns)

    def _is_bot_process(self, process: windows_api.ProcessInfo) -> bool:
        if process.pid == os.getpid() or not process.command_line:
            return False
        if process.name.casefold() not in _BOT_PROCESS_NAMES:
            return False
        command_line = os.path.normcase(process.command_line).replace("/", "\\")
        return any(pattern in command_line for pattern in self._bot_patterns())

    def bot_running(self) -> bool:
        return any(self._is_bot_process(process) for process in self._process_lister())

    def port_open(self) -> bool:
        return windows_api.is_port_listening(self.service_port)

    def probe(self) -> OpencodeStatus:
        return OpencodeStatus(serve=self.port_open(), bot=self.bot_running())

    def _compose_command(self, executable: str, arguments: list[str]) -> tuple[object, str | None]:
        path = Path(executable)
        if path.suffix.casefold() in (".cmd", ".bat"):
            comspec = self._env.get("COMSPEC") or str(
                Path(os.environ.get("SystemRoot", r"C:\Windows"))
                / "System32"
                / "cmd.exe"
            )
            suffix = (" " + " ".join(arguments)) if arguments else ""
            command_line = f'"{comspec}" /d /s /c ""{executable}"{suffix}"'
            return command_line, comspec
        return [executable, *arguments], None

    def _spawn(
        self,
        name: str,
        executable: str,
        arguments: list[str],
        log: Callable[[str], None],
    ) -> _OwnedProcess | None:
        command, comspec = self._compose_command(executable, arguments)
        try:
            if comspec is not None:
                process = subprocess.Popen(
                    command,
                    executable=comspec,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                    env=self._env,
                )
            else:
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                    env=self._env,
                )
        except OSError as error:
            log(f"{display_name(name)}: не удалось запустить процесс: {error.strerror or error}")
            return None
        owned = _OwnedProcess(name, process, windows_api.assign_new_job(process.pid))
        with self._lock:
            self._owned[name] = owned
        watcher = threading.Thread(
            target=self._watch_process,
            args=(owned,),
            name=f"vps-opencode-{name}",
            daemon=True,
        )
        watcher.start()
        return owned

    def _watch_process(self, owned: _OwnedProcess) -> None:
        returncode = owned.process.wait()
        unexpected = False
        with self._lock:
            if self._owned.get(owned.name) is not owned:
                return
            self._owned.pop(owned.name, None)
            unexpected = owned.confirmed and not owned.expected
        if owned.job is not None:
            owned.job.close()
        if unexpected:
            handler = self._exit_handler
            if handler is not None:
                message = (
                    f"{display_name(owned.name)}: неожиданно завершился "
                    f"(код {returncode})"
                )
                self._dispatcher.post(lambda: handler(message))

    def _terminate_owned(self, owned: _OwnedProcess) -> bool:
        with self._lock:
            owned.expected = True
            was_running = owned.process.poll() is None
            if self._owned.get(owned.name) is owned:
                self._owned.pop(owned.name, None)
        if owned.job is not None:
            owned.job.terminate()
        elif owned.process.poll() is None:
            try:
                owned.process.kill()
            except OSError:
                pass
        try:
            owned.process.wait(timeout=STOP_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            try:
                owned.process.kill()
            except OSError:
                pass
        if owned.job is not None:
            owned.job.close()
        return was_running

    def _stop_owned(self, name: str, log: Callable[[str], None]) -> None:
        with self._lock:
            owned = self._owned.get(name)
        if owned is None:
            return
        if self._terminate_owned(owned):
            log(f"{display_name(name)}: остановлен")

    def _abort_startup(self, owned: _OwnedProcess) -> None:
        self._terminate_owned(owned)

    def _bot_log_files(self) -> list[Path]:
        logs_dir = self.bot_home / "logs"
        try:
            return list(logs_dir.glob("bot-*.log"))
        except OSError:
            return []

    def _bot_log_offsets(self) -> dict[Path, int]:
        offsets: dict[Path, int] = {}
        for path in self._bot_log_files():
            try:
                offsets[path] = path.stat().st_size
            except OSError:
                offsets[path] = 0
        return offsets

    def _bot_log_has_started(self, offsets: dict[Path, int]) -> bool:
        for path in self._bot_log_files():
            try:
                size = path.stat().st_size
                start = offsets.get(path, 0)
                if size <= start:
                    continue
                with path.open("rb") as handle:
                    handle.seek(start)
                    chunk = handle.read(min(size - start, 512 * 1024))
                if b"started!" in chunk:
                    return True
            except OSError:
                continue
        return False

    def start(self, log: Callable[[str], None]) -> tuple[bool, str | None]:
        if self.port_open():
            log(f"OpenCode V2 service уже работает (порт {self.service_port})")
        else:
            log("Запускаю OpenCode V2 service")
            executable = self.find_opencode()
            if not executable:
                log("OpenCode V2 service: opencode не найден в PATH")
                return False, "не удалось запустить OpenCode V2 service"
            owned = self._spawn(
                "serve",
                executable,
                ["serve", "--service", "--port", str(self.service_port)],
                log,
            )
            if owned is None:
                return False, "не удалось запустить OpenCode V2 service"
            up = False
            deadline = self._clock() + OPENCODE_START_TIMEOUT_SECONDS
            while self._clock() < deadline:
                if self.port_open():
                    up = True
                    break
                if owned.process.poll() is not None:
                    break
                self._sleep(0.5)
            if not up:
                self._abort_startup(owned)
                return False, f"OpenCode V2 service не открыл порт {self.service_port}"
            owned.confirmed = True
            log("OpenCode V2 service запущен")

        if self.bot_running():
            log("Telegram-бот OpenCode уже работает")
        else:
            executable = self.find_bot()
            if not executable:
                log("Telegram-бот OpenCode: opencode-telegram не найден в PATH")
                return False, "не удалось запустить Telegram-бота OpenCode"
            offsets = self._bot_log_offsets()
            log("Запускаю Telegram-бота OpenCode")
            owned = self._spawn("bot", executable, [], log)
            if owned is None:
                return False, "не удалось запустить Telegram-бота OpenCode"
            started = False
            deadline = self._clock() + OPENCODE_BOT_START_TIMEOUT_SECONDS
            while self._clock() < deadline:
                if self._bot_log_has_started(offsets):
                    started = True
                    break
                if owned.process.poll() is not None:
                    break
                self._sleep(0.5)
            if not started:
                self._abort_startup(owned)
                return False, "Telegram-бот OpenCode не подтвердил запуск"
            owned.confirmed = True
            log("Telegram-бот OpenCode запущен")
        return True, None

    def _kill_external_bot(self, log: Callable[[str], None]) -> None:
        label = display_name("bot")
        pids = [
            process.pid
            for process in self._process_lister()
            if self._is_bot_process(process)
        ]
        for pid in pids:
            windows_api.terminate_pid(pid)
        deadline = self._clock() + STOP_WAIT_SECONDS
        while self._clock() < deadline:
            if not self.bot_running():
                break
            self._sleep(0.2)
        if self.bot_running():
            log(f"{label}: не отвечает, завершаю принудительно")
            for process in self._process_lister():
                if self._is_bot_process(process):
                    self._taskkill(process.pid)
            self._sleep(0.3)
        log(f"{label}: остановлен")

    @staticmethod
    def _taskkill(pid: int) -> None:
        taskkill = str(
            Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        )
        try:
            subprocess.run(
                [taskkill, "/PID", str(pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=6,
                creationflags=CREATE_NO_WINDOW,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass

    def stop(self, log: Callable[[str], None]) -> None:
        for name in ("bot", "serve"):
            self._stop_owned(name, log)
        if self.bot_running():
            self._kill_external_bot(log)

    def shutdown_sync(self) -> None:
        with self._lock:
            owned_values = list(self._owned.values())
            self._owned.clear()
        for owned in owned_values:
            self._terminate_owned(owned)
