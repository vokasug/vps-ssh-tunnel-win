from __future__ import annotations

import tkinter as tk
from tkinter import messagebox

from . import windows_api
from .constants import APP_NAME
from .controller import AppController
from .paths import AppPaths
from .power_monitor import WindowsPowerMonitor
from .runtime import QueueDispatcher, ThreadTaskRunner, TkScheduler
from .theme import theme_for_dark
from .ui import AppWindow

MUTEX_NAME = r"Local\VpsSshTunnel.SingleInstance"


def main() -> int:
    windows_api.enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    mutex = windows_api.SingleInstanceMutex(MUTEX_NAME)
    if mutex.already_exists:
        messagebox.showinfo(APP_NAME, "VPS SSH Tunnel уже запущен.")
        mutex.close()
        root.destroy()
        return 0

    window: AppWindow | None = None
    controller: AppController | None = None
    try:
        paths = AppPaths.discover()
        dispatcher = QueueDispatcher()
        scheduler = TkScheduler(root)
        runner = ThreadTaskRunner()
        holder: dict[str, AppWindow] = {}

        def confirm_restart(app_name: str, requires_telegram: bool) -> bool:
            current = holder.get("window")
            if current is None:
                return False
            return current.confirm_restart(app_name, requires_telegram)

        controller = AppController(
            paths,
            dispatcher,
            scheduler,
            runner,
            confirm_restart=confirm_restart,
        )
        theme = theme_for_dark(windows_api.system_prefers_dark_theme())
        window = AppWindow(root, controller, dispatcher, theme=theme)
        holder["window"] = window

        def suspend(reason: str) -> None:
            dispatcher.post(lambda message=reason: controller.notify_monitor_suspended(message))

        def resume(reason: str) -> None:
            dispatcher.post(lambda message=reason: controller.notify_monitor_resumed(message))

        power_monitor = WindowsPowerMonitor(suspend, resume)
        try:
            power_monitor.start()
            window.power_monitor = power_monitor
        except OSError:
            pass
        window.present()
        root.mainloop()
        if not window._closing:
            window.on_close()
        return 0
    except Exception as error:
        try:
            messagebox.showerror(
                APP_NAME,
                f"Не удалось запустить приложение:\n{error}",
                parent=root if root.winfo_exists() else None,
            )
        except tk.TclError:
            pass
        return 1
    finally:
        if window is not None and not window._closing:
            try:
                window.on_close()
            except Exception:
                pass
        if controller is not None and not controller._closed:
            try:
                controller.shutdown()
            except Exception:
                pass
        try:
            if root.winfo_exists():
                root.destroy()
        except tk.TclError:
            pass
        mutex.close()
