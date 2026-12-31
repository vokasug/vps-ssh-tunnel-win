from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from vps_ssh_tunnel.apps import APP_SPECS, AppLaunchResult
from vps_ssh_tunnel.controller import AppController
from vps_ssh_tunnel.opencode_manager import OpencodeStatus
from vps_ssh_tunnel.paths import AppPaths
from vps_ssh_tunnel.runtime import InlineDispatcher, InlineTaskRunner
from vps_ssh_tunnel.tunnel_manager import (
    TunnelCheckResult,
    TunnelProcessInfo,
    TunnelStartResult,
    TunnelStopResult,
)


def check_result(
    working: bool = False,
    *,
    process_running: bool = False,
    port_listening: bool = False,
    port: int = 1080,
    code: int | None = None,
) -> TunnelCheckResult:
    if working:
        return TunnelCheckResult(True, True, True, 0, port)
    if code is None:
        code = 7 if process_running else 7
    return TunnelCheckResult(
        False,
        process_running,
        port_listening,
        code,
        port,
    )


WORKING = check_result(True)
FAILED_MISSING = check_result(False)
FAILED_LIVE = check_result(False, process_running=True)


class FakeScheduler:
    def __init__(self) -> None:
        self.now = 0
        self._sequence = 0
        self._tasks: dict[int, tuple[int, object]] = {}

    def after(self, delay_ms: int, callback) -> int:
        self._sequence += 1
        handle = self._sequence
        self._tasks[handle] = (self.now + delay_ms, callback)
        return handle

    def cancel(self, handle: int) -> None:
        self._tasks.pop(handle, None)

    def pending_delays(self) -> list[int]:
        return sorted(due - self.now for due, _ in self._tasks.values())

    def advance(self, milliseconds: int) -> None:
        target = self.now + milliseconds
        while True:
            due_items = [
                (due, handle, callback)
                for handle, (due, callback) in self._tasks.items()
                if due <= target
            ]
            if not due_items:
                break
            due, handle, callback = min(due_items, key=lambda item: (item[0], item[1]))
            self._tasks.pop(handle, None)
            self.now = due
            callback()
        self.now = target


class DeferredRunner:
    def __init__(self) -> None:
        self.tasks: deque = deque()

    def submit(self, task, name: str = "") -> None:
        self.tasks.append(task)

    def run_next(self) -> None:
        if not self.tasks:
            raise AssertionError("нет отложенных задач")
        self.tasks.popleft()()

    def run_all(self) -> None:
        while self.tasks:
            self.run_next()


class ImmediateRunner:
    def submit(self, task, name: str = "") -> None:
        task()


class FakeTunnel:
    def __init__(self, checks: list[TunnelCheckResult] | None = None) -> None:
        self.check_script: deque[TunnelCheckResult] = deque(checks or [])
        self.default_check = FAILED_MISSING
        self.check_calls: list[int] = []
        self.start_calls: list[object] = []
        self.stop_calls: list[int] = []
        self.check_telegram_calls: list[int] = []
        self.shutdown_calls: list[int] = []
        self.running: list[TunnelProcessInfo] = []
        self.port_listening = False
        self.start_script: deque[TunnelStartResult] = deque()
        self.default_start = TunnelStartResult(True, pid=5000)
        self.check_telegram_result = (True, "")
        self.populate_on_start = True
        self.stop_after_clear_port_listening = False

    def enqueue_checks(self, *results: TunnelCheckResult) -> None:
        self.check_script.extend(results)

    def enqueue_starts(self, *results: TunnelStartResult) -> None:
        self.start_script.extend(results)

    def _next_check(self, port: int) -> TunnelCheckResult:
        self.check_calls.append(port)
        if self.check_script:
            return self.check_script.popleft()
        return self.default_check

    def check(self, port: int) -> TunnelCheckResult:
        return self._next_check(port)

    def check_url(self, url: str, port: int) -> TunnelCheckResult:
        return self._next_check(port)

    def check_telegram(self, port: int) -> tuple[bool, str]:
        self.check_telegram_calls.append(port)
        return self.check_telegram_result

    def running_tunnels(self, port: int) -> list[TunnelProcessInfo]:
        return [tunnel for tunnel in self.running if tunnel.dynamic_port == port]

    def is_tunnel_process_running(self, port: int) -> bool:
        return bool(self.running_tunnels(port))

    def is_port_listening(self, port: int) -> bool:
        return self.port_listening

    def start(self, settings) -> TunnelStartResult:
        self.start_calls.append(settings)
        result = self.start_script.popleft() if self.start_script else self.default_start
        if result.success and self.populate_on_start:
            self.running = [
                TunnelProcessInfo(
                    pid=result.pid or 5000,
                    arguments=(),
                    destination=settings.server,
                    dynamic_port=settings.local_port,
                    ssh_port=settings.ssh_port,
                )
            ]
        return result

    def stop(self, port: int) -> TunnelStopResult:
        self.stop_calls.append(port)
        matching = [tunnel for tunnel in self.running if tunnel.dynamic_port == port]
        self.running = [tunnel for tunnel in self.running if tunnel.dynamic_port != port]
        return TunnelStopResult(
            bool(matching), True, self.stop_after_clear_port_listening
        )

    def shutdown(self, port: int) -> None:
        self.shutdown_calls.append(port)
        self.running.clear()


class FakeApps:
    def __init__(self) -> None:
        self.executables: set[str] = {"chrome", "brave", "yandex", "telegram"}
        self.running: set[str] = set()
        self.close_result = True
        self.launch_result = AppLaunchResult(True)
        self.close_calls: list[str] = []
        self.launch_calls: list[tuple[str, int | None]] = []
        self.find_calls: list[str] = []

    def find_executable(self, spec) -> str | None:
        self.find_calls.append(spec.key)
        return f"fake-{spec.key}.exe" if spec.key in self.executables else None

    def is_running(self, spec) -> bool:
        return spec.key in self.running

    def close(self, spec) -> bool:
        self.close_calls.append(spec.key)
        if self.close_result:
            self.running.discard(spec.key)
        return self.close_result

    def launch(self, spec, local_port=None) -> AppLaunchResult:
        self.launch_calls.append((spec.key, local_port))
        if self.launch_result.success:
            self.running.add(spec.key)
        return self.launch_result


class FakeOpencode:
    def __init__(self) -> None:
        self.preflight_problem: str | None = None
        self.start_result = (True, None)
        self.start_log: tuple[str, ...] = ("OpenCode V2 service запущен", "Telegram-бот OpenCode запущен")
        self.probe_status = OpencodeStatus(serve=False, bot=False)
        self.start_calls = 0
        self.stop_calls = 0
        self.shutdown_calls = 0
        self.exit_handler = None

    def set_process_exit_handler(self, handler) -> None:
        self.exit_handler = handler

    def preflight_error(self) -> str | None:
        return self.preflight_problem

    def probe(self) -> OpencodeStatus:
        return self.probe_status

    def start(self, log) -> tuple[bool, str | None]:
        self.start_calls += 1
        for line in self.start_log:
            log(line)
        ok, error = self.start_result
        self.probe_status = OpencodeStatus(serve=ok or self.probe_status.serve, bot=ok)
        return ok, error

    def stop(self, log) -> None:
        self.stop_calls += 1
        log("Telegram-бот OpenCode: остановлен")
        log("OpenCode V2 service: остановлен")
        self.probe_status = OpencodeStatus(serve=False, bot=False)

    def shutdown_sync(self) -> None:
        self.shutdown_calls += 1
        self.probe_status = OpencodeStatus(serve=False, bot=False)


def write_settings(path: Path, *, server: str = "tunnel@test-vps", local_port: int = 1080,
                   ssh_port: int = 22, auto_restart: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "{\n"
        f'  "autoRestart": {str(auto_restart).lower()},\n'
        f'  "localPort": {local_port},\n'
        f'  "server": {server!r},\n'
        f'  "sshPort": {ssh_port}\n'
        "}\n".replace("'", '"'),
        encoding="utf-8",
    )


def build_controller(
    directory: Path,
    *,
    checks: list[TunnelCheckResult] | None = None,
    server: str = "tunnel@test-vps",
    local_port: int = 1080,
    ssh_port: int = 22,
    auto_restart: bool = True,
    tunnel: FakeTunnel | None = None,
    apps: FakeApps | None = None,
    opencode: FakeOpencode | None = None,
    runner=None,
    scheduler: FakeScheduler | None = None,
    confirm=None,
) -> tuple[AppController, FakeTunnel, FakeApps, FakeOpencode, FakeScheduler]:
    directory.mkdir(parents=True, exist_ok=True)
    ssh_config = directory / "ssh_config"
    ssh_config.write_text(
        "Host test-vps\n  HostName 203.0.113.20\n  User tunnel\n",
        encoding="utf-8",
    )
    settings_file = directory / "settings.json"
    write_settings(
        settings_file,
        server=server,
        local_port=local_port,
        ssh_port=ssh_port,
        auto_restart=auto_restart,
    )
    paths = AppPaths(
        data_dir=directory,
        settings_file=settings_file,
        log_file=directory / "vps-ssh-tunnel.log",
        ssh_config=ssh_config,
    )
    tunnel = tunnel or FakeTunnel(checks)
    if checks is not None and not tunnel.check_script and not tunnel.check_calls:
        tunnel.check_script.extend(checks)
    apps = apps or FakeApps()
    opencode = opencode or FakeOpencode()
    scheduler = scheduler or FakeScheduler()
    runner = runner or ImmediateRunner()
    controller = AppController(
        paths,
        InlineDispatcher(),
        scheduler,
        runner,
        tunnel=tunnel,
        apps=apps,
        opencode=opencode,
        confirm_restart=confirm or (lambda _name, _telegram: False),
    )
    return controller, tunnel, apps, opencode, scheduler
