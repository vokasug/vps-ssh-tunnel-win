from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from . import windows_api
from .constants import APP_CLOSE_WAIT_SECONDS, APP_VERIFY_TIMEOUT_SECONDS


@dataclass(frozen=True, slots=True)
class AppSpec:
    key: str
    display_name: str
    exe_name: str
    process_names: tuple[str, ...]
    is_browser: bool
    path_must_contain: str | None = None
    verify_path: bool = True


APP_SPECS: dict[str, AppSpec] = {
    "telegram": AppSpec(
        key="telegram",
        display_name="Telegram",
        exe_name="Telegram.exe",
        process_names=("Telegram.exe",),
        is_browser=False,
        verify_path=False,
    ),
    "chrome": AppSpec(
        key="chrome",
        display_name="Chrome",
        exe_name="chrome.exe",
        process_names=("chrome.exe",),
        is_browser=True,
    ),
    "brave": AppSpec(
        key="brave",
        display_name="Brave",
        exe_name="brave.exe",
        process_names=("brave.exe",),
        is_browser=True,
    ),
    "yandex": AppSpec(
        key="yandex",
        display_name="Yandex",
        exe_name="browser.exe",
        process_names=("browser.exe",),
        is_browser=True,
        path_must_contain="yandexbrowser",
    ),
}


@dataclass(frozen=True, slots=True)
class AppLaunchResult:
    success: bool
    error_message: str | None = None


def _env_path(env: Mapping[str, str], key: str, *parts: str) -> Path | None:
    root = env.get(key)
    if not root:
        return None
    return Path(root).joinpath(*parts)


def _known_candidates(spec: AppSpec, env: Mapping[str, str]) -> list[Path]:
    candidates: list[Path | None] = []
    if spec.key == "chrome":
        relative = ("Google", "Chrome", "Application", "chrome.exe")
        candidates = [
            _env_path(env, "ProgramFiles", *relative),
            _env_path(env, "ProgramFiles(x86)", *relative),
            _env_path(env, "LOCALAPPDATA", *relative),
        ]
    elif spec.key == "brave":
        relative = ("BraveSoftware", "Brave-Browser", "Application", "brave.exe")
        candidates = [
            _env_path(env, "ProgramFiles", *relative),
            _env_path(env, "ProgramFiles(x86)", *relative),
            _env_path(env, "LOCALAPPDATA", *relative),
        ]
    elif spec.key == "yandex":
        relative = ("Yandex", "YandexBrowser", "Application", "browser.exe")
        candidates = [
            _env_path(env, "LOCALAPPDATA", *relative),
            _env_path(env, "ProgramFiles", *relative),
            _env_path(env, "ProgramFiles(x86)", *relative),
        ]
    elif spec.key == "telegram":
        telegram_desktop = ("Telegram Desktop", "Telegram.exe")
        candidates = [
            _env_path(env, "APPDATA", *telegram_desktop),
            _env_path(env, "LOCALAPPDATA", "Programs", *telegram_desktop),
            _env_path(env, "LOCALAPPDATA", *telegram_desktop),
            _env_path(env, "ProgramFiles", *telegram_desktop),
            _env_path(env, "ProgramFiles(x86)", *telegram_desktop),
            _env_path(env, "LOCALAPPDATA", "Microsoft", "WindowsApps", "Telegram.exe"),
        ]
    return [candidate for candidate in candidates if candidate is not None]


def _registry_candidates(exe_name: str) -> list[Path]:
    try:
        import winreg
    except ImportError:
        return []
    paths: list[Path] = []
    subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view_flag in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(
                    root,
                    subkey,
                    0,
                    winreg.KEY_READ | view_flag,
                ) as key:
                    value, _kind = winreg.QueryValueEx(key, "")
            except OSError:
                continue
            if isinstance(value, str) and value.strip():
                paths.append(Path(value.strip().strip('"')))
    return paths


def _candidate_is_valid(spec: AppSpec, path: Path) -> bool:
    try:
        if not path.is_file():
            return False
    except OSError:
        return False
    if path.name.casefold() != spec.exe_name.casefold():
        return False
    if spec.path_must_contain:
        normalized = os.path.normcase(str(path)).replace("/", "\\")
        if spec.path_must_contain.casefold() not in normalized:
            return False
    return True


def _match_process(
    spec: AppSpec,
    process: windows_api.ProcessInfo,
    executable: str | None,
) -> bool:
    if process.name.casefold() not in {name.casefold() for name in spec.process_names}:
        return False
    if spec.key == "telegram":
        return True
    if process.image_path and executable:
        if os.path.normcase(os.path.abspath(process.image_path)) != os.path.normcase(
            os.path.abspath(executable)
        ):
            return False
    if spec.path_must_contain:
        if process.image_path:
            normalized = os.path.normcase(process.image_path).replace("/", "\\")
            if spec.path_must_contain.casefold() not in normalized:
                return False
        elif not executable:
            return False
    return True


class ApplicationService:
    def __init__(
        self,
        *,
        env: Mapping[str, str] | None = None,
        popen: Callable[..., subprocess.Popen] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
        close_sender: Callable[[list[int]], bool] = windows_api.post_close_to_windows,
        process_lister: Callable[..., list[windows_api.ProcessInfo]] = windows_api.iter_processes,
        registry_lookup: Callable[[str], list[Path]] = _registry_candidates,
    ) -> None:
        self._env = dict(os.environ if env is None else env)
        self._popen = popen or subprocess.Popen
        self._clock = clock
        self._sleep = sleeper
        self._close_sender = close_sender
        self._process_lister = process_lister
        self._registry_lookup = registry_lookup
        self._launched: list[subprocess.Popen] = []

    def find_executable(self, spec: AppSpec) -> str | None:
        candidates: list[Path] = []
        candidates.extend(_known_candidates(spec, self._env))
        candidates.extend(self._registry_lookup(spec.exe_name))
        seen: set[str] = set()
        for candidate in candidates:
            key = os.path.normcase(os.path.abspath(str(candidate)))
            if key in seen:
                continue
            seen.add(key)
            if _candidate_is_valid(spec, candidate):
                return os.path.abspath(str(candidate))
        return None

    def running_processes(
        self, spec: AppSpec, executable: str | None = None
    ) -> list[windows_api.ProcessInfo]:
        if executable is None:
            executable = self.find_executable(spec)
        return [
            process
            for process in self._process_lister(spec.process_names)
            if _match_process(spec, process, executable)
        ]

    def is_running(self, spec: AppSpec) -> bool:
        return bool(self.running_processes(spec))

    def launch(self, spec: AppSpec, local_port: int | None = None) -> AppLaunchResult:
        executable = self.find_executable(spec)
        if not executable:
            return AppLaunchResult(False, f"приложение {spec.display_name} не найдено")
        arguments = [executable]
        required_argument: str | None = None
        if spec.is_browser:
            if local_port is None:
                return AppLaunchResult(False, f"не удалось открыть {spec.display_name}")
            required_argument = f"--proxy-server=socks5://127.0.0.1:{local_port}"
            arguments.append(required_argument)
        try:
            process = self._popen(
                arguments,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=0x00000200,
                close_fds=True,
            )
            self._launched.append(process)
        except OSError:
            return AppLaunchResult(False, f"не удалось открыть {spec.display_name}")

        deadline = self._clock() + APP_VERIFY_TIMEOUT_SECONDS
        while True:
            running = self.running_processes(spec, executable)
            if required_argument is None:
                if running:
                    return AppLaunchResult(True)
            elif any(
                required_argument in (process.command_line or "")
                for process in running
            ):
                return AppLaunchResult(True)
            if self._clock() >= deadline:
                if not running:
                    message = f"{spec.display_name} не появился после запуска"
                elif required_argument is not None:
                    message = (
                        f"{spec.display_name} запущен, но без прокси "
                        f"127.0.0.1:{local_port}"
                    )
                else:
                    message = f"{spec.display_name} не завершил запуск"
                return AppLaunchResult(False, message)
            self._sleep(0.2)

    def close(self, spec: AppSpec) -> bool:
        executable = self.find_executable(spec)
        running = self.running_processes(spec, executable)
        if not running:
            return True
        self._close_sender([process.pid for process in running])
        deadline = self._clock() + APP_CLOSE_WAIT_SECONDS
        while True:
            if not self.running_processes(spec, executable):
                return True
            if self._clock() >= deadline:
                return False
            self._sleep(0.1)
