from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from vps_ssh_tunnel.constants import DEFAULT_SERVER
from vps_ssh_tunnel.controller import MonitorState
from vps_ssh_tunnel.models import Settings
from vps_ssh_tunnel.opencode_manager import OpencodeStatus
from vps_ssh_tunnel.tunnel_manager import TunnelProcessInfo, TunnelStartResult

from tests.fakes import (
    FAILED_LIVE,
    FAILED_MISSING,
    WORKING,
    DeferredRunner,
    FakeApps,
    FakeOpencode,
    FakeScheduler,
    FakeTunnel,
    build_controller,
    check_result,
)


def tunnel_info(server: str, port: int = 1080, ssh_port: int = 22) -> TunnelProcessInfo:
    return TunnelProcessInfo(
        pid=4321,
        arguments=(),
        destination=server,
        dynamic_port=port,
        ssh_port=ssh_port,
    )


class ControllerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.directory = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def build(self, checks=None, **kwargs):
        return build_controller(self.directory, checks=checks, **kwargs)


class StartupAndManualActionTests(ControllerTestCase):
    def test_startup_check_failure_waits_without_starting_monitor(self) -> None:
        controller, tunnel, _apps, _opencode, scheduler = self.build([FAILED_MISSING])
        self.assertFalse(controller.action_busy)
        self.assertIs(controller.tunnel_up, False)
        self.assertIs(controller.monitor_state, MonitorState.WAITING)
        self.assertEqual(controller.monitor_status_text, "Ждёт запуска туннеля")
        self.assertEqual(scheduler.pending_delays(), [])
        self.assertEqual(tunnel.check_calls, [1080])
        self.assertEqual(tunnel.start_calls, [])
        text = controller.log.text
        self.assertIn("Проверка туннеля при запуске", text)
        self.assertIn("Туннель не запущен: локальный порт 1080 не принимает подключения", text)
        self.assertIn("Автовосстановление начнёт работать после запуска туннеля", text)

    def test_startup_success_starts_monitor(self) -> None:
        controller, _tunnel, _apps, _opencode, scheduler = self.build([WORKING])
        self.assertIs(controller.tunnel_up, True)
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        self.assertEqual(controller.monitor_status_text, "Слежу за туннелем")
        self.assertEqual(scheduler.pending_delays(), [10000])
        self.assertIn("Мониторинг запущен: проверка каждые 10 секунд", controller.log.text)
        self.assertEqual(controller.ssh_hosts[0].alias, "test-vps")

    def test_startup_without_auto_restart_does_not_schedule(self) -> None:
        controller, _tunnel, _apps, _opencode, scheduler = self.build(
            [WORKING], auto_restart=False
        )
        self.assertIs(controller.tunnel_up, True)
        self.assertIs(controller.monitor_state, MonitorState.DISABLED)
        self.assertIsNone(controller.monitor_status_text)
        self.assertEqual(scheduler.pending_delays(), [])

    def test_manual_start_brings_tunnel_up_and_starts_monitor(self) -> None:
        controller, tunnel, _apps, _opencode, scheduler = self.build(
            [FAILED_MISSING, FAILED_MISSING, WORKING]
        )
        controller.start_tapped()
        self.assertFalse(controller.action_busy)
        self.assertIs(controller.tunnel_up, True)
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        self.assertEqual(scheduler.pending_delays(), [10000])
        self.assertEqual(len(tunnel.start_calls), 1)
        self.assertEqual(tunnel.stop_calls, [1080])
        self.assertEqual(tunnel.check_calls, [1080, 1080, 1080])
        text = controller.log.text
        self.assertIn("Вы запускаете туннель", text)
        self.assertIn("Запускаю SSH-сеанс tunnel@test-vps:22", text)
        self.assertIn("SSH-сеанс запущен, проверяю туннель", text)
        self.assertIn("Туннель работает", text)
        self.assertEqual(tunnel.running[0].destination, "tunnel@test-vps")

    def test_start_switches_existing_tunnel_connected_to_another_server(self) -> None:
        tunnel = FakeTunnel([WORKING, WORKING, WORKING])
        tunnel.running = [tunnel_info("other@example.net")]
        controller, _tunnel, _apps, _opencode, _scheduler = self.build(
            tunnel=tunnel
        )
        self.assertIs(controller.tunnel_up, True)
        controller.start_tapped()
        self.assertIs(controller.tunnel_up, True)
        self.assertEqual(len(tunnel.start_calls), 1)
        self.assertEqual(tunnel.running[0].destination, "tunnel@test-vps")
        text = controller.log.text
        self.assertIn(
            "Туннель работает через other@example.net. Переключаюсь на tunnel@test-vps",
            text,
        )
        self.assertIn("Останавливаю существующий SSH-сеанс", text)

    def test_start_keeps_matching_tunnel_without_restart(self) -> None:
        tunnel = FakeTunnel([WORKING, WORKING])
        tunnel.running = [tunnel_info("tunnel@test-vps")]
        controller, _tunnel, _apps, _opencode, scheduler = self.build(tunnel=tunnel)
        controller.start_tapped()
        self.assertIs(controller.tunnel_up, True)
        self.assertEqual(tunnel.start_calls, [])
        self.assertEqual(tunnel.stop_calls, [])
        self.assertEqual(tunnel.check_calls, [1080, 1080])
        self.assertEqual(scheduler.pending_delays(), [10000])

    def test_start_reports_port_occupied_by_foreign_process(self) -> None:
        tunnel = FakeTunnel([FAILED_MISSING, FAILED_MISSING])
        tunnel.stop_after_clear_port_listening = True
        controller, _tunnel, _apps, _opencode, scheduler = self.build(tunnel=tunnel)
        controller.start_tapped()
        self.assertFalse(controller.action_busy)
        self.assertIs(controller.tunnel_up, False)
        self.assertEqual(tunnel.start_calls, [])
        self.assertIn("ОШИБКА: порт 1080 занят другим процессом", controller.log.text)
        self.assertEqual(scheduler.pending_delays(), [])

    def test_start_reports_ssh_failure_with_reason(self) -> None:
        tunnel = FakeTunnel([FAILED_MISSING, FAILED_MISSING])
        tunnel.enqueue_starts(
            TunnelStartResult(False, output="Permission denied (publickey).")
        )
        controller, _tunnel, _apps, _opencode, _scheduler = self.build(tunnel=tunnel)
        controller.start_tapped()
        self.assertIs(controller.tunnel_up, False)
        self.assertFalse(controller.action_busy)
        self.assertIn(
            "ОШИБКА: SSH-сеанс не запущен: SSH-сервер отклонил подключение: проверьте ключ и имя пользователя",
            controller.log.text,
        )

    def test_manual_check_success_and_failure(self) -> None:
        controller, tunnel, _apps, _opencode, scheduler = self.build(
            [FAILED_MISSING, FAILED_LIVE, WORKING]
        )
        controller.check_tapped()
        self.assertIs(controller.tunnel_up, False)
        self.assertFalse(controller.action_busy)
        self.assertIn("Туннель не отвечает: локальный прокси не отвечает", controller.log.text)
        self.assertEqual(scheduler.pending_delays(), [])
        controller.check_tapped()
        self.assertIs(controller.tunnel_up, True)
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        self.assertEqual(scheduler.pending_delays(), [10000])
        self.assertEqual(tunnel.check_calls, [1080, 1080, 1080])

    def test_manual_stop_stops_monitor_and_leaves_auto_restart_enabled(self) -> None:
        tunnel = FakeTunnel([WORKING])
        tunnel.running = [tunnel_info("tunnel@test-vps")]
        controller, _tunnel, _apps, _opencode, scheduler = self.build(tunnel=tunnel)
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        controller.stop_tapped()
        self.assertIs(controller.tunnel_up, False)
        self.assertFalse(controller.action_busy)
        self.assertTrue(controller.auto_restart)
        self.assertIs(controller.monitor_state, MonitorState.WAITING)
        self.assertEqual(scheduler.pending_delays(), [])
        self.assertEqual(tunnel.running, [])
        text = controller.log.text
        self.assertIn("Останавливаю SSH-сеанс", text)
        self.assertIn("Туннель остановлен", text)
        self.assertIn("Мониторинг остановлен", text)
        self.assertIn("Автовосстановление снова заработает после запуска туннеля", text)

    def test_stop_when_no_tunnel_reports_and_resets_status(self) -> None:
        controller, tunnel, _apps, _opencode, scheduler = self.build([WORKING])
        self.assertIs(controller.tunnel_up, True)
        controller.stop_tapped()
        self.assertIs(controller.tunnel_up, False)
        self.assertIs(controller.monitor_state, MonitorState.WAITING)
        self.assertEqual(scheduler.pending_delays(), [])
        self.assertEqual(tunnel.stop_calls, [])
        self.assertIn("Туннель уже не запущен", controller.log.text)

    def test_stop_failure_is_reported_and_tunnel_kept_up(self) -> None:
        class FailingStopTunnel(FakeTunnel):
            def stop(self, port):
                self.stop_calls.append(port)
                from vps_ssh_tunnel.tunnel_manager import TunnelStopResult
                return TunnelStopResult(True, False, True)

        tunnel = FailingStopTunnel([WORKING])
        tunnel.running = [tunnel_info("tunnel@test-vps")]
        controller, _tunnel, _apps, _opencode, scheduler = self.build(tunnel=tunnel)
        controller.stop_tapped()
        self.assertIs(controller.tunnel_up, True)
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        self.assertEqual(scheduler.pending_delays(), [10000])
        self.assertIn("ОШИБКА: не удалось остановить SSH-сеанс", controller.log.text)


class SettingsAndValidationTests(ControllerTestCase):
    def test_placeholder_server_is_rejected_before_launch(self) -> None:
        controller, tunnel, apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING], server=DEFAULT_SERVER
        )
        controller.start_tapped()
        self.assertEqual(tunnel.start_calls, [])
        self.assertFalse(controller.action_busy)
        self.assertIn("укажите реальный сервер вместо примера user@vps.example", controller.log.text)
        controller.launch_application("chrome")
        self.assertEqual(apps.launch_calls, [])
        self.assertIn("укажите реальный сервер вместо примера user@vps.example", controller.log.text)

    def test_invalid_ports_are_not_saved_and_actions_are_rejected(self) -> None:
        controller, tunnel, _apps, _opencode, _scheduler = self.build([FAILED_MISSING])
        saved = json.loads((self.directory / "settings.json").read_text(encoding="utf-8"))
        controller.set_local_port("99999")
        after_bad = json.loads((self.directory / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(after_bad, saved)
        controller.start_tapped()
        self.assertEqual(tunnel.start_calls, [])
        self.assertIn(
            "ОШИБКА: локальный порт должен быть числом от 1 до 65535",
            controller.log.text,
        )
        controller.set_local_port("1081")
        controller.set_ssh_port("2222")
        controller.set_server("new@test-vps")
        updated = json.loads((self.directory / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(
            updated,
            {
                "autoRestart": True,
                "localPort": 1081,
                "server": "new@test-vps",
                "sshPort": 2222,
            },
        )
        self.assertEqual(
            controller.settings,
            Settings("new@test-vps", 1081, 2222, True),
        )

    def test_check_and_stop_only_require_local_port(self) -> None:
        controller, tunnel, _apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING, FAILED_MISSING], server=DEFAULT_SERVER
        )
        controller.check_tapped()
        self.assertEqual(len(tunnel.check_calls), 2)
        controller.stop_tapped()
        self.assertIn("Туннель уже не запущен", controller.log.text)


class AutoRestartToggleTests(ControllerTestCase):
    def test_toggle_off_saves_and_stops_monitor(self) -> None:
        controller, _tunnel, _apps, _opencode, scheduler = self.build([WORKING])
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        controller.set_auto_restart(False)
        self.assertFalse(controller.auto_restart)
        self.assertIs(controller.monitor_state, MonitorState.DISABLED)
        self.assertIsNone(controller.monitor_status_text)
        self.assertEqual(scheduler.pending_delays(), [])
        saved = json.loads((self.directory / "settings.json").read_text(encoding="utf-8"))
        self.assertFalse(saved["autoRestart"])
        self.assertIn("Вы выключаете автовосстановление", controller.log.text)
        self.assertIn("Мониторинг остановлен", controller.log.text)

    def test_toggle_on_checks_and_starts_monitor_only_when_tunnel_works(self) -> None:
        controller, tunnel, _apps, _opencode, scheduler = self.build([WORKING])
        controller.set_auto_restart(False)
        tunnel.enqueue_checks(WORKING)
        controller.set_auto_restart(True)
        self.assertTrue(controller.auto_restart)
        self.assertIs(controller.tunnel_up, True)
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        self.assertEqual(scheduler.pending_delays(), [10000])
        self.assertIn("Вы включаете автовосстановление", controller.log.text)
        self.assertIn("Автовосстановление включено", controller.log.text)

        controller.set_auto_restart(False)
        tunnel.enqueue_checks(FAILED_MISSING)
        controller.set_auto_restart(True)
        self.assertIs(controller.tunnel_up, False)
        self.assertIs(controller.monitor_state, MonitorState.WAITING)
        self.assertEqual(scheduler.pending_delays(), [])
        self.assertIn("Автовосстановление начнёт работать после запуска туннеля", controller.log.text)


class MonitorRecoveryTests(ControllerTestCase):
    def test_three_failed_checks_with_live_process_restart_tunnel_once(self) -> None:
        tunnel = FakeTunnel([WORKING, FAILED_LIVE, FAILED_LIVE, FAILED_LIVE, WORKING])
        tunnel.running = [tunnel_info("tunnel@test-vps")]
        controller, _tunnel, _apps, _opencode, scheduler = self.build(tunnel=tunnel)
        startup_text = controller.log.text

        scheduler.advance(10000)
        self.assertIs(controller.tunnel_up, False)
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        self.assertEqual(scheduler.pending_delays(), [10000])
        self.assertEqual(tunnel.start_calls, [])
        self.assertEqual(controller.log.text.count("Проверка 1 из 3"), 1)
        self.assertIn("Проверка 1 из 3 — продолжаю наблюдать", controller.log.text)

        after_first = controller.log.text
        scheduler.advance(10000)
        self.assertEqual(controller.log.text, after_first)
        self.assertEqual(controller._monitor_policy.consecutive_failures, 2)
        self.assertEqual(tunnel.start_calls, [])

        scheduler.advance(10000)
        self.assertIs(controller.tunnel_up, True)
        self.assertEqual(len(tunnel.start_calls), 1)
        self.assertEqual(tunnel.check_calls, [1080] * 5)
        self.assertEqual(scheduler.pending_delays(), [10000])
        self.assertIn("Три проверки подряд не прошли", controller.log.text)
        self.assertIn("Туннель восстановлен", controller.log.text)
        self.assertNotIn("Три проверки подряд не прошли", startup_text)
        self.assertIs(controller._auto_recovery_retrying, False)
        self.assertFalse(controller.tunnel_busy)
        self.assertFalse(controller._monitor_busy)

    def test_missing_process_restarts_immediately_without_three_strikes(self) -> None:
        tunnel = FakeTunnel([WORKING, FAILED_MISSING, WORKING])
        controller, _tunnel, _apps, _opencode, scheduler = self.build(tunnel=tunnel)
        scheduler.advance(10000)
        self.assertEqual(len(tunnel.start_calls), 1)
        self.assertIs(controller.tunnel_up, True)
        self.assertNotIn("Проверка 1 из 3", controller.log.text)
        self.assertIn("Автовосстановление: перезапуск туннеля", controller.log.text)
        self.assertIn("Туннель восстановлен", controller.log.text)
        self.assertEqual(scheduler.pending_delays(), [10000])

    def test_failed_recovery_retries_with_one_line_per_attempt(self) -> None:
        tunnel = FakeTunnel([WORKING, FAILED_MISSING, FAILED_MISSING, WORKING])
        tunnel.enqueue_starts(
            TunnelStartResult(False, error_message="SSH-клиент OpenSSH не найден"),
            TunnelStartResult(True, pid=5001),
        )
        controller, _tunnel, _apps, _opencode, scheduler = self.build(tunnel=tunnel)
        scheduler.advance(10000)
        self.assertIs(controller.tunnel_up, False)
        self.assertEqual(controller.log.text.count("Автовосстановление: перезапуск туннеля"), 1)
        self.assertIn(
            "ОШИБКА: SSH-сеанс не запущен: SSH-клиент OpenSSH не найден. Повторю попытку автоматически",
            controller.log.text,
        )
        self.assertIs(controller._auto_recovery_retrying, True)
        self.assertEqual(scheduler.pending_delays(), [10000])
        self.assertEqual(len(tunnel.start_calls), 1)

        scheduler.advance(10000)
        self.assertIs(controller.tunnel_up, True)
        self.assertEqual(len(tunnel.start_calls), 2)
        self.assertEqual(controller.log.text.count("Автовосстановление: перезапуск туннеля"), 1)
        self.assertIn("Автовосстановление: туннель восстановлен", controller.log.text)
        self.assertIs(controller._auto_recovery_retrying, False)
        self.assertEqual(scheduler.pending_delays(), [10000])

    def test_manual_stop_invalidates_inflight_monitor_check(self) -> None:
        runner = DeferredRunner()
        tunnel = FakeTunnel([WORKING, FAILED_LIVE, WORKING])
        tunnel.running = [tunnel_info("tunnel@test-vps")]
        controller, _tunnel, _apps, _opencode, scheduler = self.build(
            tunnel=tunnel, runner=runner
        )
        runner.run_all()
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        scheduler.advance(10000)
        self.assertEqual(len(runner.tasks), 1)
        controller.stop_tapped()
        self.assertTrue(controller.action_busy)
        self.assertEqual(len(runner.tasks), 2)
        runner.run_next()
        self.assertEqual(tunnel.start_calls, [])
        self.assertNotIn("Проверка 1 из 3", controller.log.text)
        self.assertIs(controller.tunnel_up, True)
        runner.run_all()
        self.assertIs(controller.monitor_state, MonitorState.WAITING)
        self.assertIs(controller.tunnel_up, False)
        self.assertFalse(controller.action_busy)
        self.assertEqual(tunnel.start_calls, [])
        self.assertEqual(tunnel.stop_calls, [1080])
        self.assertEqual(scheduler.pending_delays(), [])

    def test_resume_from_suspend_checks_immediately(self) -> None:
        controller, tunnel, _apps, _opencode, scheduler = self.build(
            [WORKING, WORKING, WORKING]
        )
        controller.notify_monitor_suspended("Экран выключен")
        self.assertIs(controller.monitor_state, MonitorState.PAUSED)
        self.assertEqual(controller.monitor_status_text, "Приостановлено: экран выключен")
        self.assertEqual(scheduler.pending_delays(), [])
        self.assertIn("Экран выключен. Мониторинг приостановлен", controller.log.text)
        controller.notify_monitor_resumed("Экран включён")
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        self.assertEqual(len(tunnel.check_calls), 2)
        self.assertIn("Экран включён. Мониторинг возобновлён", controller.log.text)
        self.assertEqual(scheduler.pending_delays(), [10000])

    def test_resume_when_auto_restart_disabled_does_not_restart_monitor(self) -> None:
        controller, _tunnel, _apps, _opencode, scheduler = self.build([WORKING])
        controller.notify_monitor_suspended("Сеанс Windows заблокирован")
        controller.auto_restart = False
        controller.notify_monitor_resumed("Сеанс Windows разблокирован")
        self.assertIs(controller.monitor_state, MonitorState.DISABLED)
        self.assertEqual(scheduler.pending_delays(), [])
        self.assertIn(
            "Сеанс Windows разблокирован. Автовосстановление выключено",
            controller.log.text,
        )


class ApplicationLaunchTests(ControllerTestCase):
    def test_browser_launch_uses_tunnel_and_proxy_port(self) -> None:
        controller, tunnel, apps, _opencode, scheduler = self.build(
            [FAILED_MISSING, FAILED_MISSING, WORKING]
        )
        controller.launch_application("chrome")
        self.assertEqual(apps.launch_calls, [("chrome", 1080)])
        self.assertIn("chrome", apps.running)
        self.assertIn("Запускаю Chrome с прокси 127.0.0.1:1080", controller.log.text)
        self.assertIn("Chrome запущен с прокси 127.0.0.1:1080", controller.log.text)
        self.assertEqual(tunnel.check_telegram_calls, [])
        self.assertIs(controller.tunnel_up, True)
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        self.assertFalse(controller.action_busy)
        self.assertEqual(scheduler.pending_delays(), [10000])

    def test_missing_browser_is_reported_without_starting_tunnel(self) -> None:
        apps = FakeApps()
        apps.executables.discard("brave")
        controller, tunnel, _apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING], apps=apps
        )
        controller.launch_application("brave")
        self.assertFalse(controller.action_busy)
        self.assertIn("ОШИБКА: приложение Brave не найдено", controller.log.text)
        self.assertEqual(tunnel.start_calls, [])
        self.assertEqual(apps.launch_calls, [])
        self.assertEqual(len(tunnel.check_calls), 1)

    def test_running_browser_decline_keeps_it_open(self) -> None:
        apps = FakeApps()
        apps.running.add("chrome")
        confirmed: list[tuple[str, bool]] = []
        controller, tunnel, _apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING], apps=apps, confirm=lambda name, telegram: confirmed.append((name, telegram)) or False
        )
        controller.launch_application("chrome")
        self.assertEqual(confirmed, [("Chrome", False)])
        self.assertIn("chrome", apps.running)
        self.assertEqual(apps.close_calls, [])
        self.assertEqual(apps.launch_calls, [])
        self.assertEqual(tunnel.start_calls, [])
        self.assertFalse(controller.action_busy)
        self.assertIn("Вы отказались перезапускать Chrome. Chrome оставлен открытым", controller.log.text)

    def test_running_browser_confirmed_is_closed_then_relaunched(self) -> None:
        apps = FakeApps()
        apps.running.add("chrome")
        outcome = {"confirmed": True}
        controller, tunnel, _apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING, FAILED_MISSING, WORKING],
            apps=apps,
            confirm=lambda _name, _telegram: outcome["confirmed"],
        )
        controller.launch_application("chrome")
        self.assertEqual(apps.close_calls, ["chrome"])
        self.assertEqual(apps.launch_calls, [("chrome", 1080)])
        self.assertIn("Вы подтвердили перезапуск", controller.log.text)
        self.assertIn("Chrome закрыт", controller.log.text)
        self.assertIn("Chrome запущен с прокси 127.0.0.1:1080", controller.log.text)
        self.assertEqual(len(tunnel.start_calls), 1)
        self.assertFalse(controller.action_busy)

    def test_browser_that_does_not_close_cancels_relaunch(self) -> None:
        apps = FakeApps()
        apps.running.add("brave")
        apps.close_result = False
        controller, tunnel, _apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING],
            apps=apps,
            confirm=lambda _name, _telegram: True,
        )
        controller.launch_application("brave")
        self.assertIn("ОШИБКА: Brave не закрылся. Перезапуск через туннель отменён", controller.log.text)
        self.assertEqual(tunnel.start_calls, [])
        self.assertEqual(apps.launch_calls, [])
        self.assertFalse(controller.action_busy)

    def test_browser_launch_failure_is_logged(self) -> None:
        apps = FakeApps()
        from vps_ssh_tunnel.apps import AppLaunchResult
        apps.launch_result = AppLaunchResult(False, "Chrome запущен, но без прокси 127.0.0.1:1080")
        controller, _tunnel, _apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING, FAILED_MISSING, WORKING], apps=apps
        )
        controller.launch_application("chrome")
        self.assertIn(
            "ОШИБКА: Chrome запущен, но без прокси 127.0.0.1:1080",
            controller.log.text,
        )
        self.assertFalse(controller.action_busy)

    def test_telegram_checks_telegram_api_before_launch(self) -> None:
        tunnel = FakeTunnel([FAILED_MISSING, FAILED_MISSING, WORKING])
        tunnel.check_telegram_result = (False, "локальный прокси не отвечает")
        controller, _tunnel, apps, _opencode, _scheduler = self.build(
            tunnel=tunnel
        )
        controller.launch_application("telegram")
        self.assertEqual(tunnel.check_telegram_calls, [1080])
        self.assertEqual(apps.launch_calls, [])
        self.assertFalse(controller.action_busy)
        self.assertIs(controller.tunnel_up, True)
        self.assertIn(
            "ОШИБКА: Telegram недоступен через туннель (сервер tunnel@test-vps): локальный прокси не отвечает. Telegram не запущен",
            controller.log.text,
        )

    def test_telegram_launches_after_api_check_passes_and_uses_confirmation(self) -> None:
        tunnel = FakeTunnel([FAILED_MISSING, FAILED_MISSING, WORKING])
        tunnel.check_telegram_result = (True, "")
        apps = FakeApps()
        confirmed: list[tuple[str, bool]] = []
        controller, _tunnel, _apps, _opencode, _scheduler = self.build(
            tunnel=tunnel,
            apps=apps,
            confirm=lambda name, telegram: confirmed.append((name, telegram)) or True,
        )
        controller.launch_application("telegram")
        self.assertEqual(tunnel.check_telegram_calls, [1080])
        self.assertIn("Telegram доступен через туннель", controller.log.text)
        self.assertEqual(apps.launch_calls, [("telegram", None)])
        self.assertIn("Telegram запущен", controller.log.text)
        apps.running.add("telegram")
        controller.launch_application("telegram")
        self.assertEqual(confirmed, [("Telegram", True)])


class OpencodeTelegramTests(ControllerTestCase):
    def test_missing_bot_aborts_before_touching_tunnel(self) -> None:
        opencode = FakeOpencode()
        opencode.preflight_problem = "opencode-telegram не найден в PATH"
        controller, tunnel, _apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING], opencode=opencode
        )
        controller.opencode_tapped()
        self.assertFalse(controller.ot_running)
        self.assertFalse(controller.ot_busy)
        self.assertEqual(tunnel.start_calls, [])
        self.assertEqual(len(tunnel.check_calls), 1)
        self.assertEqual(opencode.start_calls, 0)
        self.assertIn(
            "ОШИБКА: opencode-telegram не найден в PATH. Opencode Telegram не запущен",
            controller.log.text,
        )

    def test_opencode_start_checks_telegram_then_starts_and_stop_toggles(self) -> None:
        opencode = FakeOpencode()
        controller, tunnel, _apps, _opencode, scheduler = self.build(
            [FAILED_MISSING, FAILED_MISSING, WORKING], opencode=opencode
        )
        controller.opencode_tapped()
        self.assertTrue(controller.ot_running)
        self.assertFalse(controller.ot_busy)
        self.assertFalse(controller.action_busy)
        self.assertEqual(tunnel.check_telegram_calls, [1080])
        self.assertEqual(opencode.start_calls, 1)
        self.assertIs(controller.tunnel_up, True)
        self.assertIs(controller.monitor_state, MonitorState.ACTIVE)
        self.assertEqual(scheduler.pending_delays(), [10000])
        text = controller.log.text
        self.assertIn("Telegram доступен через туннель", text)
        self.assertIn("OpenCode V2 service запущен", text)
        self.assertIn("Telegram-бот OpenCode запущен", text)
        self.assertIn("Opencode Telegram работает", text)

        controller.opencode_tapped()
        self.assertFalse(controller.ot_running)
        self.assertFalse(controller.ot_busy)
        self.assertEqual(opencode.stop_calls, 1)
        self.assertIn("Opencode Telegram остановлен", controller.log.text)

    def test_opencode_start_failure_clears_busy(self) -> None:
        opencode = FakeOpencode()
        opencode.start_result = (False, "Telegram-бот OpenCode не подтвердил запуск")
        controller, _tunnel, _apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING, FAILED_MISSING, WORKING], opencode=opencode
        )
        controller.opencode_tapped()
        self.assertFalse(controller.ot_running)
        self.assertFalse(controller.ot_busy)
        self.assertIn(
            "ОШИБКА: Telegram-бот OpenCode не подтвердил запуск. Opencode Telegram не запущен",
            controller.log.text,
        )

    def test_opencode_telegram_unavailable_does_not_start_services(self) -> None:
        opencode = FakeOpencode()
        tunnel = FakeTunnel([FAILED_MISSING, FAILED_MISSING, WORKING])
        tunnel.check_telegram_result = (False, "проверка через туннель не завершилась за 10 секунд")
        controller, _tunnel, _apps, _opencode, _scheduler = self.build(
            tunnel=tunnel, opencode=opencode
        )
        controller.opencode_tapped()
        self.assertEqual(opencode.start_calls, 0)
        self.assertFalse(controller.ot_running)
        self.assertFalse(controller.ot_busy)
        self.assertIn(
            "Telegram недоступен через туннель (сервер tunnel@test-vps)", controller.log.text
        )
        self.assertIn(". Opencode Telegram не запущен", controller.log.text)

    def test_initial_probe_and_unexpected_exit_handler_refresh_status(self) -> None:
        opencode = FakeOpencode()
        opencode.probe_status = OpencodeStatus(serve=True, bot=True)
        controller, _tunnel, _apps, _opencode, _scheduler = self.build(
            [FAILED_MISSING], opencode=opencode
        )
        self.assertTrue(controller.ot_running)
        opencode.probe_status = OpencodeStatus(serve=True, bot=False)
        opencode.exit_handler("Telegram-бот OpenCode: неожиданно завершился (код 1)")
        self.assertIn("Telegram-бот OpenCode: неожиданно завершился (код 1)", controller.log.text)
        self.assertFalse(controller.ot_running)


class ShutdownTests(ControllerTestCase):
    def test_shutdown_stops_monitor_opencode_and_tunnel(self) -> None:
        tunnel = FakeTunnel([WORKING])
        tunnel.running = [tunnel_info("tunnel@test-vps")]
        controller, _tunnel, _apps, opencode, scheduler = self.build(tunnel=tunnel)
        before = controller.log.text
        controller.shutdown()
        self.assertEqual(opencode.shutdown_calls, 1)
        self.assertEqual(tunnel.shutdown_calls, [1080])
        self.assertEqual(scheduler.pending_delays(), [])
        self.assertEqual(controller.log.text, before)
        controller.shutdown()
        self.assertEqual(opencode.shutdown_calls, 1)
        self.assertEqual(tunnel.shutdown_calls, [1080])

    def test_callbacks_after_shutdown_are_ignored(self) -> None:
        runner = DeferredRunner()
        controller, tunnel, _apps, _opencode, scheduler = self.build(
            [WORKING], runner=runner
        )
        self.assertTrue(controller.action_busy)
        controller.shutdown()
        before = controller.log.text
        runner.run_all()
        self.assertIsNone(controller.tunnel_up)
        self.assertTrue(controller.action_busy)
        self.assertEqual(controller.log.text, before)
        self.assertEqual(scheduler.pending_delays(), [])


if __name__ == "__main__":
    unittest.main()
