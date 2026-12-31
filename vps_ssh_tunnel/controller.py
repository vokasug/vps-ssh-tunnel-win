from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .apps import APP_SPECS, AppSpec, ApplicationService
from .constants import MONITOR_INTERVAL_MS, SSH_START_TIMEOUT_SECONDS
from .log_store import LogStore
from .models import (
    Settings,
    parse_port,
    port_or,
    validate_action_fields,
    validate_local_port_text,
)
from .monitor_policy import MonitorPolicy
from .opencode_manager import OpencodeStatus, OpencodeTelegramManager
from .paths import AppPaths
from .runtime import QueueDispatcher, ThreadTaskRunner
from .settings_store import LoadOutcome, SettingsStore
from .ssh_config import SshHost, load_ssh_hosts
from .tunnel_manager import (
    TunnelCheckResult,
    TunnelManager,
    TunnelStopResult,
    describe_start_failure,
)


class MonitorState(str, Enum):
    DISABLED = "disabled"
    WAITING = "waiting"
    ACTIVE = "active"
    PAUSED = "paused"


@dataclass(frozen=True, slots=True)
class TunnelSetupResult:
    working: bool
    error_message: str | None = None


def sentence(text: str) -> str:
    if not text:
        return text
    return text[0].upper() + text[1:]


class AppController:
    def __init__(
        self,
        paths: AppPaths,
        dispatcher: QueueDispatcher,
        scheduler,
        runner: ThreadTaskRunner,
        *,
        tunnel: TunnelManager | None = None,
        apps: ApplicationService | None = None,
        opencode: OpencodeTelegramManager | None = None,
        confirm_restart: Callable[[str, bool], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._paths = paths
        self._dispatcher = dispatcher
        self._scheduler = scheduler
        self._runner = runner
        if tunnel is None:
            ssh_override = os.environ.get("VPS_SSH_TUNNEL_SSH_CONFIG")
            extra_args = (
                ("-F", str(Path(ssh_override).expanduser().resolve()))
                if ssh_override
                else ()
            )
            tunnel = TunnelManager(extra_ssh_args=extra_args)
        self._tunnel = tunnel
        self._apps = apps or ApplicationService()
        self._opencode = opencode or OpencodeTelegramManager(dispatcher=dispatcher)
        self._confirm_restart = confirm_restart or (lambda _name, _telegram: False)
        self._clock = clock

        self.action_busy = False
        self.tunnel_up: bool | None = None
        self.ot_running = False
        self.ot_busy = False
        self.tunnel_busy = False
        self.monitor_state = MonitorState.DISABLED

        self.on_state_changed: Callable[[], None] | None = None
        self._log_listener: Callable[[], None] | None = None
        self._closed = False

        self._monitor_active = False
        self._monitor_busy = False
        self._monitor_handle = None
        self._monitor_seq = 0
        self._monitor_generation = 0
        self._monitor_policy = MonitorPolicy()
        self._monitor_suspended = False
        self._auto_recovery_retrying = False
        self._ot_probe_seq = 0

        self.log = LogStore(
            paths.log_file,
            on_change=lambda: self._dispatcher.post(self._log_changed),
        )
        self.ssh_hosts: list[SshHost] = load_ssh_hosts(paths.ssh_config)
        self._store = SettingsStore(paths.settings_file)
        loaded, outcome = self._store.load()
        self.server = loaded.server
        self.local_port = str(loaded.local_port)
        self.ssh_port = str(loaded.ssh_port)
        self.auto_restart = loaded.auto_restart
        self._last_saved = loaded
        self.monitor_state = (
            MonitorState.WAITING if loaded.auto_restart else MonitorState.DISABLED
        )

        self.log.log("Программа запущена")
        if outcome is LoadOutcome.LOADED:
            self.log.log(
                f"Конфиг загружен: {loaded.server}, порт {loaded.local_port}, "
                f"SSH-порт {loaded.ssh_port}"
            )
        elif outcome is LoadOutcome.CREATED_DEFAULT:
            self.log.log("Конфиг не найден, создан с настройками по умолчанию")
        else:
            self.log.log("Конфиг повреждён, сброшен на настройки по умолчанию")

        self._opencode.set_process_exit_handler(self._on_opencode_process_exit)
        self._check_tunnel_at_startup(loaded)
        self.refresh_opencode_status()

    @property
    def settings(self) -> Settings:
        fallback = self._last_saved
        return Settings(
            server=self.server.strip(),
            local_port=port_or(self.local_port, fallback.local_port),
            ssh_port=port_or(self.ssh_port, fallback.ssh_port),
            auto_restart=self.auto_restart,
        )

    @property
    def blocks_user_actions(self) -> bool:
        return self.action_busy or self.ot_busy or self.tunnel_busy

    @property
    def monitor_status_text(self) -> str | None:
        if self.monitor_state is MonitorState.DISABLED:
            return None
        if self.monitor_state is MonitorState.WAITING:
            return "Ждёт запуска туннеля"
        if self.monitor_state is MonitorState.ACTIVE:
            return "Слежу за туннелем"
        return "Приостановлено: экран выключен"

    def set_state_listener(self, listener: Callable[[], None] | None) -> None:
        self.on_state_changed = listener

    def set_log_listener(self, listener: Callable[[], None] | None) -> None:
        self._log_listener = listener

    def _log_changed(self) -> None:
        if self._log_listener is not None:
            self._log_listener()

    def _emit_state(self) -> None:
        if self.on_state_changed is not None:
            self.on_state_changed()

    def _post(self, callback: Callable[[], None]) -> None:
        self._dispatcher.post(callback)

    def _submit(self, work: Callable[[], None], name: str = "vps-ssh-tunnel-worker") -> None:
        def guarded() -> None:
            try:
                work()
            except Exception as error:
                self.log.log(f"ОШИБКА: непредвиденная ошибка: {error}")
                self._post(self._recover_after_worker_error)

        self._runner.submit(guarded, name)

    def _recover_after_worker_error(self) -> None:
        if self._closed:
            return
        self.action_busy = False
        self.ot_busy = False
        self.tunnel_busy = False
        self._monitor_busy = False
        self._emit_state()

    def _save_settings(self) -> None:
        current = self.settings
        if current == self._last_saved:
            return
        try:
            self._store.save(current)
            self._last_saved = current
        except OSError as error:
            self.log.log(f"ОШИБКА: не удалось сохранить конфиг: {error}")

    def set_server(self, value: str) -> None:
        if self.blocks_user_actions or value == self.server:
            return
        self.server = value
        self._save_settings()
        self._emit_state()

    def set_local_port(self, value: str) -> None:
        if self.blocks_user_actions or value == self.local_port:
            return
        self.local_port = value
        self._save_settings()
        self._emit_state()

    def set_ssh_port(self, value: str) -> None:
        if self.blocks_user_actions or value == self.ssh_port:
            return
        self.ssh_port = value
        self._save_settings()
        self._emit_state()

    def set_auto_restart(self, value: bool) -> None:
        if self.blocks_user_actions or value == self.auto_restart:
            return
        self.auto_restart = value
        self._save_settings()
        if value:
            self._enable_auto_restart()
        else:
            self._disable_auto_restart()
        self._emit_state()

    def _validate_full_settings(self) -> Settings | None:
        settings, error = validate_action_fields(
            self.server,
            self.local_port,
            self.ssh_port,
            self.auto_restart,
            require_real_server=True,
        )
        if error is not None:
            self.log.step(f"ОШИБКА: {error}")
            return None
        return settings

    def _check_tunnel_at_startup(self, settings: Settings) -> None:
        self.action_busy = True
        self.log.begin_operation("Проверка туннеля при запуске")

        def work() -> None:
            result = self._tunnel.check(settings.local_port)
            self._post(lambda: self._finish_startup_check(result))

        self._submit(work)

    def _finish_startup_check(self, result: TunnelCheckResult) -> None:
        if self._closed:
            return
        self.tunnel_up = result.working
        if result.working:
            self.log.step("Туннель работает")
            self._auto_recovery_retrying = False
            self._monitor_policy.reset()
            if self.auto_restart and self._start_monitor_if_needed():
                self.log.step("Мониторинг запущен: проверка каждые 10 секунд")
        else:
            self.log.step(sentence(result.failure_description))
            if self.auto_restart:
                self.log.step("Автовосстановление начнёт работать после запуска туннеля")
        self.action_busy = False
        self._emit_state()

    def _enable_auto_restart(self) -> None:
        self.action_busy = True
        self._invalidate_monitor_check()
        self.monitor_state = MonitorState.WAITING
        self.log.begin_operation("Вы включаете автовосстановление")
        self.log.step("Автовосстановление включено")
        port = self.settings.local_port

        def work() -> None:
            result = self._tunnel.check(port)
            self._post(lambda: self._finish_enable_auto_restart(result))

        self._submit(work)

    def _finish_enable_auto_restart(self, result: TunnelCheckResult) -> None:
        if self._closed:
            return
        if not self.auto_restart:
            self.action_busy = False
            self._emit_state()
            return
        self.tunnel_up = result.working
        if result.working:
            self.log.step("Туннель работает")
            self._auto_recovery_retrying = False
            self._monitor_policy.reset()
            if self._start_monitor_if_needed():
                self.log.step("Мониторинг запущен: проверка каждые 10 секунд")
        else:
            self.monitor_state = MonitorState.WAITING
            self.log.step(sentence(result.failure_description))
            self.log.step("Автовосстановление начнёт работать после запуска туннеля")
        self.action_busy = False
        self._emit_state()

    def _disable_auto_restart(self) -> None:
        self.log.begin_operation("Вы выключаете автовосстановление")
        self.log.step("Автовосстановление выключено")
        if self._stop_monitor_timer():
            self.log.step("Мониторинг остановлен")

    def _can_start_action(self, name: str) -> bool:
        if self.blocks_user_actions:
            reason = (
                "автовосстановление ещё выполняется"
                if self.tunnel_busy
                else "другое действие ещё выполняется"
            )
            self.log.log(f"Действие «{name}» не выполнено: {reason}")
            return False
        return True

    def start_tapped(self) -> None:
        if not self._can_start_action("Запуск туннеля"):
            return
        self.action_busy = True
        self._invalidate_monitor_check()
        self.log.begin_operation("Вы запускаете туннель")
        settings = self._validate_full_settings()
        if settings is None:
            self.action_busy = False
            self._emit_state()
            return

        def work() -> None:
            setup = self._ensure_tunnel(settings)
            self._post(lambda: self._finish_manual_start(setup))

        self._submit(work)
        self._emit_state()

    def _finish_manual_start(self, setup: TunnelSetupResult) -> None:
        if self._closed:
            return
        if setup.working:
            self._apply_tunnel_ready()
        else:
            self.tunnel_up = False
            self.log.step(f"ОШИБКА: {setup.error_message or 'не удалось запустить туннель'}")
        self.action_busy = False
        self._emit_state()

    def check_tapped(self) -> None:
        if not self._can_start_action("Проверка туннеля"):
            return
        self.action_busy = True
        self._invalidate_monitor_check()
        self.log.begin_operation("Вы проверяете туннель")
        self.log.step("Проверяю туннель")
        port, error = validate_local_port_text(self.local_port)
        if error is not None or port is None:
            self.log.step(f"ОШИБКА: {error}")
            self.action_busy = False
            self._emit_state()
            return

        def work() -> None:
            result = self._tunnel.check(port)
            self._post(lambda: self._finish_manual_check(result))

        self._submit(work)
        self._emit_state()

    def _finish_manual_check(self, result: TunnelCheckResult) -> None:
        if self._closed:
            return
        self.tunnel_up = result.working
        if result.working:
            self.log.step("Туннель работает")
            self._auto_recovery_retrying = False
            self._monitor_policy.reset()
            if self._start_monitor_if_needed():
                self.log.step("Мониторинг запущен: проверка каждые 10 секунд")
        else:
            self.log.step(sentence(result.failure_description))
        self.action_busy = False
        self._emit_state()

    def stop_tapped(self) -> None:
        if not self._can_start_action("Остановка туннеля"):
            return
        self.action_busy = True
        self._invalidate_monitor_check()
        self.log.begin_operation("Вы останавливаете туннель")
        port, error = validate_local_port_text(self.local_port)
        if error is not None or port is None:
            self.log.step(f"ОШИБКА: {error}")
            self.action_busy = False
            self._emit_state()
            return

        def work() -> None:
            if not self._tunnel.is_tunnel_process_running(port):
                self._post(lambda: self._finish_manual_stop(port, None))
                return
            self.log.step("Останавливаю SSH-сеанс")
            result = self._tunnel.stop(port)
            self._post(lambda: self._finish_manual_stop(port, result))

        self._submit(work)
        self._emit_state()

    def _finish_manual_stop(
        self, port: int, result: TunnelStopResult | None
    ) -> None:
        if self._closed:
            return
        if result is None:
            self.log.step("Туннель уже не запущен")
            self.tunnel_up = False
            self._finish_monitoring_after_manual_stop()
            self.action_busy = False
            self._emit_state()
            return
        if not result.stopped:
            self.log.step("ОШИБКА: не удалось остановить SSH-сеанс")
            self.action_busy = False
            self._emit_state()
            return
        self.tunnel_up = False
        if result.port_listening:
            self.log.step(
                f"SSH-сеанс остановлен, но порт {port} всё ещё занят другим процессом"
            )
        else:
            self.log.step("Туннель остановлен")
        self._finish_monitoring_after_manual_stop()
        self.action_busy = False
        self._emit_state()

    def _finish_monitoring_after_manual_stop(self) -> None:
        if self._stop_monitor_timer():
            self.log.step("Мониторинг остановлен")
            if self.auto_restart:
                self.log.step("Автовосстановление снова заработает после запуска туннеля")

    def _start_tunnel_sequence(
        self, settings: Settings, *, log_steps: bool = True
    ) -> TunnelSetupResult:
        if log_steps and self._tunnel.is_tunnel_process_running(settings.local_port):
            self.log.step("Останавливаю существующий SSH-сеанс")
        stop_result = self._tunnel.stop(settings.local_port)
        if not stop_result.stopped:
            return TunnelSetupResult(False, "не удалось остановить существующий SSH-сеанс")
        if stop_result.port_listening:
            return TunnelSetupResult(
                False, f"порт {settings.local_port} занят другим процессом"
            )
        if log_steps:
            self.log.step(f"Запускаю SSH-сеанс {settings.server}:{settings.ssh_port}")
        start_result = self._tunnel.start(settings)
        if not start_result.success:
            if start_result.timed_out:
                reason = (
                    f"локальный прокси не открылся за {SSH_START_TIMEOUT_SECONDS} секунд"
                )
            elif start_result.error_message:
                reason = start_result.error_message
            else:
                reason = describe_start_failure(start_result.output)
            return TunnelSetupResult(False, f"SSH-сеанс не запущен: {reason}")
        if log_steps:
            self.log.step("SSH-сеанс запущен, проверяю туннель")
        check_result = self._tunnel.check(settings.local_port)
        if check_result.working:
            return TunnelSetupResult(True)
        return TunnelSetupResult(False, check_result.failure_description)

    def _ensure_tunnel(self, settings: Settings) -> TunnelSetupResult:
        self.log.step("Проверяю туннель")
        check_result = self._tunnel.check(settings.local_port)
        if check_result.working:
            tunnels = self._tunnel.running_tunnels(settings.local_port)
            wrong = next(
                (tunnel for tunnel in tunnels if not tunnel.matches(settings)), None
            )
            if wrong is not None:
                self.log.step(
                    f"Туннель работает через {wrong.target}. "
                    f"Переключаюсь на {settings.server}"
                )
                return self._start_tunnel_sequence(settings, log_steps=True)
            return TunnelSetupResult(True)
        self.log.step(sentence(check_result.failure_description))
        return self._start_tunnel_sequence(settings, log_steps=True)

    def _apply_tunnel_ready(self) -> None:
        self.tunnel_up = True
        self._auto_recovery_retrying = False
        self._monitor_policy.reset()
        self.log.step("Туннель работает")
        if self._start_monitor_if_needed():
            self.log.step("Мониторинг запущен: проверка каждые 10 секунд")

    def _verify_telegram(self, settings: Settings) -> tuple[bool, str | None]:
        self.log.step("Проверяю доступность Telegram через туннель")
        ok, reason = self._tunnel.check_telegram(settings.local_port)
        if ok:
            self.log.step("Telegram доступен через туннель")
            return True, None
        return (
            False,
            f"Telegram недоступен через туннель (сервер {settings.server}): {reason}",
        )

    def launch_application(self, key: str) -> None:
        spec = APP_SPECS[key]
        name = spec.display_name
        if not self._can_start_action(f"Запуск {name}"):
            return
        self.action_busy = True
        self._invalidate_monitor_check()
        self.log.begin_operation(f"Вы запускаете {name}")
        settings = self._validate_full_settings()
        if settings is None:
            self.action_busy = False
            self._emit_state()
            return
        executable = self._apps.find_executable(spec)
        if not executable:
            self.log.step(f"ОШИБКА: приложение {name} не найдено")
            self.action_busy = False
            self._emit_state()
            return
        if self._apps.is_running(spec):
            self.log.step(
                f"{name} уже запущен. Запрашиваю разрешение на перезапуск"
            )
            if not self._confirm_restart(name, spec.key == "telegram"):
                self.log.step(
                    f"Вы отказались перезапускать {name}. {name} оставлен открытым"
                )
                self.action_busy = False
                self._emit_state()
                return
            self.log.step("Вы подтвердили перезапуск")
            self.log.step(f"Закрываю {name}")

            def close_work() -> None:
                closed = self._apps.close(spec)
                self._post(lambda: self._finish_close_for_application(spec, settings, closed))

            self._submit(close_work)
        else:
            self._begin_ensure_for_application(spec, settings)
        self._emit_state()

    def _finish_close_for_application(
        self, spec: AppSpec, settings: Settings, closed: bool
    ) -> None:
        if self._closed:
            return
        if not closed:
            self.log.step(
                f"ОШИБКА: {spec.display_name} не закрылся. "
                "Перезапуск через туннель отменён"
            )
            self.action_busy = False
            self._emit_state()
            return
        self.log.step(f"{spec.display_name} закрыт")
        self._begin_ensure_for_application(spec, settings)

    def _begin_ensure_for_application(
        self, spec: AppSpec, settings: Settings
    ) -> None:
        def work() -> None:
            setup = self._ensure_tunnel(settings)
            self._post(lambda: self._finish_ensure_for_application(spec, settings, setup))

        self._submit(work)

    def _finish_ensure_for_application(
        self, spec: AppSpec, settings: Settings, setup: TunnelSetupResult
    ) -> None:
        if self._closed:
            return
        if not setup.working:
            self.tunnel_up = False
            reason = setup.error_message or "туннель не работает"
            self.log.step(f"ОШИБКА: {reason}. {spec.display_name} не запущен")
            self.action_busy = False
            self._emit_state()
            return
        self._apply_tunnel_ready()
        if spec.key == "telegram":
            def verify_work() -> None:
                available, failure = self._verify_telegram(settings)
                self._post(
                    lambda: self._finish_verify_for_application(
                        spec, settings, available, failure
                    )
                )

            self._submit(verify_work)
        else:
            self._begin_open_application(spec, settings)
        self._emit_state()

    def _finish_verify_for_application(
        self,
        spec: AppSpec,
        settings: Settings,
        available: bool,
        failure: str | None,
    ) -> None:
        if self._closed:
            return
        if not available:
            self.log.step(
                f"ОШИБКА: {failure or 'Telegram недоступен через туннель'}. "
                f"{spec.display_name} не запущен"
            )
            self.action_busy = False
            self._emit_state()
            return
        self._begin_open_application(spec, settings)

    def _begin_open_application(self, spec: AppSpec, settings: Settings) -> None:
        def work() -> None:
            if spec.is_browser:
                self.log.step(
                    f"Запускаю {spec.display_name} с прокси 127.0.0.1:{settings.local_port}"
                )
            else:
                self.log.step(f"Запускаю {spec.display_name}")
            result = self._apps.launch(
                spec, settings.local_port if spec.is_browser else None
            )
            if result.success:
                if spec.is_browser:
                    self.log.step(
                        f"{spec.display_name} запущен с прокси "
                        f"127.0.0.1:{settings.local_port}"
                    )
                else:
                    self.log.step(f"{spec.display_name} запущен")
            else:
                self.log.step(
                    f"ОШИБКА: {result.error_message or f'не удалось запустить {spec.display_name}'}"
                )
            self._post(self._finish_application_action)

        self._submit(work)

    def _finish_application_action(self) -> None:
        if self._closed:
            return
        self.action_busy = False
        self._emit_state()

    def opencode_tapped(self) -> None:
        if not self._can_start_action("Opencode Telegram"):
            return
        self.ot_busy = True
        self._invalidate_monitor_check()
        if self.ot_running:
            self.log.begin_operation("Вы останавливаете Opencode Telegram")

            def stop_work() -> None:
                self._opencode.stop(self.log.step)
                self._post(self._finish_opencode_stop)

            self._submit(stop_work)
        else:
            self.log.begin_operation("Вы запускаете Opencode Telegram")
            preflight = self._opencode.preflight_error()
            if preflight is not None:
                self.log.step(f"ОШИБКА: {preflight}. Opencode Telegram не запущен")
                self.ot_busy = False
                self._emit_state()
                return
            settings = self._validate_full_settings()
            if settings is None:
                self.log.step("Opencode Telegram не запущен")
                self.ot_busy = False
                self._emit_state()
                return

            def ensure_work() -> None:
                setup = self._ensure_tunnel(settings)
                self._post(
                    lambda: self._finish_opencode_ensure(settings, setup)
                )

            self._submit(ensure_work)
        self._emit_state()

    def _finish_opencode_stop(self) -> None:
        if self._closed:
            return
        self.ot_running = False
        self.log.step("Opencode Telegram остановлен")
        self.ot_busy = False
        self._emit_state()

    def _finish_opencode_ensure(
        self, settings: Settings, setup: TunnelSetupResult
    ) -> None:
        if self._closed:
            return
        if not setup.working:
            self.tunnel_up = False
            error = setup.error_message or "туннель не работает"
            self.log.step(f"ОШИБКА: {error}. Opencode Telegram не запущен")
            self.ot_busy = False
            self._emit_state()
            return
        self._apply_tunnel_ready()

        def verify_work() -> None:
            available, failure = self._verify_telegram(settings)
            self._post(
                lambda: self._finish_opencode_verify(available, failure)
            )

        self._submit(verify_work)
        self._emit_state()

    def _finish_opencode_verify(self, available: bool, failure: str | None) -> None:
        if self._closed:
            return
        if not available:
            self.log.step(
                f"ОШИБКА: {failure or 'Telegram недоступен через туннель'}. "
                "Opencode Telegram не запущен"
            )
            self.ot_busy = False
            self._emit_state()
            return

        def start_work() -> None:
            ok, error = self._opencode.start(self.log.step)
            self._post(lambda: self._finish_opencode_start(ok, error))

        self._submit(start_work)

    def _finish_opencode_start(self, ok: bool, failure: str | None) -> None:
        if self._closed:
            return
        self.ot_running = ok
        self.ot_busy = False
        if ok:
            self.log.step("Opencode Telegram работает")
        else:
            self.log.step(
                f"ОШИБКА: {failure or 'не удалось запустить Opencode Telegram'}. "
                "Opencode Telegram не запущен"
            )
        self._emit_state()

    def _on_opencode_process_exit(self, message: str) -> None:
        if self._closed:
            return
        self.log.log(message)
        self.refresh_opencode_status()

    def refresh_opencode_status(self) -> None:
        if self._closed:
            return
        self._ot_probe_seq += 1
        sequence = self._ot_probe_seq

        def work() -> None:
            try:
                status = self._opencode.probe()
            except Exception as error:
                self.log.log(
                    f"ОШИБКА: не удалось проверить состояние Opencode Telegram: {error}"
                )
                return
            self._post(lambda: self._apply_opencode_status(sequence, status))

        self._runner.submit(work, "vps-opencode-probe")

    def _apply_opencode_status(self, sequence: int, status: OpencodeStatus) -> None:
        if self._closed or sequence != self._ot_probe_seq or self.ot_busy:
            return
        self.ot_running = status.running
        self._emit_state()

    def _schedule_next_monitor_tick(self) -> None:
        self._monitor_seq += 1
        sequence = self._monitor_seq

        def deadline() -> None:
            self._on_monitor_timer(sequence)

        self._monitor_handle = self._scheduler.after(MONITOR_INTERVAL_MS, deadline)

    def _on_monitor_timer(self, sequence: int) -> None:
        if self._closed or sequence != self._monitor_seq or not self._monitor_active:
            return
        self._schedule_next_monitor_tick()
        self._monitor_tick()

    def _install_monitor_timer(self) -> None:
        self._cancel_monitor_handle()
        self._monitor_active = True
        self._monitor_busy = False
        self._monitor_policy.reset()
        self._schedule_next_monitor_tick()

    def _cancel_monitor_handle(self) -> None:
        self._monitor_seq += 1
        if self._monitor_handle is not None:
            self._scheduler.cancel(self._monitor_handle)
            self._monitor_handle = None

    def _start_monitor_if_needed(self) -> bool:
        if (
            not self.auto_restart
            or self._monitor_suspended
            or self._monitor_active
        ):
            return False
        self._install_monitor_timer()
        self.monitor_state = MonitorState.ACTIVE
        self._emit_state()
        return True

    def _restart_monitor_timer_after_attempt(self) -> None:
        if not (
            self.auto_restart
            and self._monitor_active
            and not self._monitor_suspended
        ):
            return
        self._install_monitor_timer()
        self.monitor_state = MonitorState.ACTIVE
        self._emit_state()

    def _stop_monitor_timer(self) -> bool:
        self._monitor_generation += 1
        was_active = self._monitor_active
        self._monitor_active = False
        self._cancel_monitor_handle()
        self._monitor_busy = False
        self._monitor_policy.reset()
        self._auto_recovery_retrying = False
        if self.auto_restart:
            self.monitor_state = (
                MonitorState.PAUSED if self._monitor_suspended else MonitorState.WAITING
            )
        else:
            self.monitor_state = MonitorState.DISABLED
        return was_active

    def _invalidate_monitor_check(self) -> None:
        self._monitor_generation += 1

    def _monitor_tick(self) -> None:
        if not (
            self.auto_restart
            and self._monitor_active
            and not self._monitor_busy
            and not self.blocks_user_actions
        ):
            return
        self._monitor_busy = True
        settings = self.settings
        generation = self._monitor_generation

        def work() -> None:
            result = self._tunnel.check(settings.local_port)
            self._post(
                lambda: self._on_monitor_check_result(generation, settings, result)
            )

        self._submit(work, name="vps-ssh-monitor")

    def _on_monitor_check_result(
        self,
        generation: int,
        settings: Settings,
        result: TunnelCheckResult,
    ) -> None:
        if self._closed:
            return
        if generation != self._monitor_generation:
            self._monitor_busy = False
            return
        if not (
            self.auto_restart
            and self._monitor_active
            and not self.blocks_user_actions
        ):
            self._monitor_busy = False
            return
        if result.working:
            if (
                self._monitor_policy.consecutive_failures > 0
                or self._auto_recovery_retrying
            ):
                self.log.log("Туннель снова отвечает")
            self._auto_recovery_retrying = False
            self._monitor_policy.restart_needed(True, True)
            self.tunnel_up = True
            self._monitor_busy = False
            self._emit_state()
            return
        self.tunnel_up = False
        previous_failures = self._monitor_policy.consecutive_failures
        restart_needed = self._monitor_policy.restart_needed(
            False, result.process_running
        )
        if not restart_needed:
            if previous_failures == 0:
                self.log.log(
                    f"{sentence(result.failure_description)}. "
                    "Проверка 1 из 3 — продолжаю наблюдать"
                )
            self._monitor_busy = False
            self._emit_state()
            return
        self._begin_auto_recovery(result, previous_failures, generation, settings)

    def _begin_auto_recovery(
        self,
        result: TunnelCheckResult,
        previous_failures: int,
        generation: int,
        settings: Settings,
    ) -> None:
        retrying = self._auto_recovery_retrying
        if not retrying:
            if result.process_running and previous_failures > 0:
                reason = (
                    "Три проверки подряд не прошли. "
                    + sentence(result.failure_description)
                )
            else:
                reason = sentence(result.failure_description)
            self.log.begin_operation("Автовосстановление: перезапуск туннеля")
            self.log.step(reason)
        self.tunnel_busy = True
        self._emit_state()

        def work() -> None:
            setup = self._start_tunnel_sequence(settings, log_steps=not retrying)
            self._post(lambda: self._finish_auto_recovery(generation, retrying, setup))

        self._submit(work, name="vps-ssh-recovery")

    def _finish_auto_recovery(
        self, generation: int, retrying: bool, setup: TunnelSetupResult
    ) -> None:
        if self._closed:
            return
        if not (
            generation == self._monitor_generation
            and self.auto_restart
            and self._monitor_active
        ):
            self.tunnel_busy = False
            self._monitor_busy = False
            self._emit_state()
            return
        if setup.working:
            self.tunnel_up = True
            if retrying:
                self.log.log("Автовосстановление: туннель восстановлен")
            else:
                self.log.step("Туннель восстановлен")
            self._auto_recovery_retrying = False
        else:
            self.tunnel_up = False
            error = setup.error_message or "туннель не работает"
            if retrying:
                self.log.log(
                    f"ОШИБКА: автовосстановление: {error}. "
                    "Повторю попытку автоматически"
                )
            else:
                self.log.step(f"ОШИБКА: {error}. Повторю попытку автоматически")
            self._auto_recovery_retrying = True
        self.tunnel_busy = False
        self._monitor_busy = False
        self._restart_monitor_timer_after_attempt()
        self._emit_state()

    def notify_monitor_suspended(self, reason: str) -> None:
        if self._closed or not self._monitor_active:
            return
        self._monitor_suspended = True
        self._stop_monitor_timer()
        self.log.log(f"{reason}. Мониторинг приостановлен")
        self._emit_state()

    def notify_monitor_resumed(self, reason: str) -> None:
        if self._closed or not self._monitor_suspended:
            return
        self._monitor_suspended = False
        if not self.auto_restart:
            self.monitor_state = MonitorState.DISABLED
            self.log.log(f"{reason}. Автовосстановление выключено")
            self._emit_state()
            return
        if self._start_monitor_if_needed():
            self.log.log(f"{reason}. Мониторинг возобновлён")
            self._monitor_tick()
        else:
            self.monitor_state = MonitorState.WAITING
            self.log.log(f"{reason}. Мониторинг не возобновлён")
        self._emit_state()

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cancel_monitor_handle()
        self._monitor_active = False
        self._monitor_generation += 1
        try:
            self._opencode.shutdown_sync()
        finally:
            self._tunnel.shutdown(self.settings.local_port)
