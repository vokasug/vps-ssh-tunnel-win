from __future__ import annotations

import ctypes
import threading
import uuid
from collections.abc import Callable
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_POWERBROADCAST = 0x0218
WM_WTSSESSION_CHANGE = 0x02B1
PBT_APMSUSPEND = 0x0004
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_POWERSETTINGCHANGE = 0x8013
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
NOTIFY_FOR_THIS_SESSION = 0
DEVICE_NOTIFY_WINDOW_HANDLE = 0
GUID_CONSOLE_DISPLAY_STATE = uuid.UUID("6fe69556-704a-47a0-8f24-c28d936fda47")


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_uuid(cls, value: uuid.UUID) -> "GUID":
        return cls.from_buffer_copy(value.bytes_le)

    def as_uuid(self) -> uuid.UUID:
        return uuid.UUID(bytes_le=bytes(self))


class POWERBROADCAST_SETTING(ctypes.Structure):
    _fields_ = [
        ("PowerSetting", GUID),
        ("DataLength", wintypes.DWORD),
        ("Data", ctypes.c_ubyte * 1),
    ]


LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


user32.DefWindowProcW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
user32.UnregisterClassW.restype = wintypes.BOOL
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.GetMessageW.argtypes = [
    ctypes.POINTER(MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.RegisterPowerSettingNotification.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(GUID),
    wintypes.DWORD,
]
user32.RegisterPowerSettingNotification.restype = wintypes.HANDLE
user32.UnregisterPowerSettingNotification.argtypes = [wintypes.HANDLE]
user32.UnregisterPowerSettingNotification.restype = wintypes.BOOL
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
wtsapi32.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
wtsapi32.WTSRegisterSessionNotification.restype = wintypes.BOOL
wtsapi32.WTSUnRegisterSessionNotification.argtypes = [wintypes.HWND]
wtsapi32.WTSUnRegisterSessionNotification.restype = wintypes.BOOL


class WindowsPowerMonitor:
    def __init__(
        self,
        on_suspend: Callable[[str], None],
        on_resume: Callable[[str], None],
    ) -> None:
        self._on_suspend = on_suspend
        self._on_resume = on_resume
        self._class_name = f"VpsSshTunnelPowerWindow_{uuid.uuid4().hex}"
        self._ready = threading.Event()
        self._stop_event = threading.Event()
        self._hwnd: int | None = None
        self._thread = threading.Thread(
            target=self._message_loop, name="vps-power-monitor", daemon=True
        )
        self._wndproc = WNDPROC(self._window_proc)
        self._failed = False

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(timeout=5)
        if self._failed:
            raise OSError("не удалось запустить монитор питания Windows")

    def stop(self) -> None:
        self._stop_event.set()
        hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        if self._thread.is_alive():
            self._thread.join(timeout=3)

    def _window_proc(
        self, hwnd: int, message: int, wparam: int, lparam: int
    ) -> int:
        try:
            if message == WM_POWERBROADCAST:
                self._handle_power(wparam, lparam)
            elif message == WM_WTSSESSION_CHANGE:
                if wparam == WTS_SESSION_LOCK:
                    self._on_suspend("Сеанс Windows заблокирован")
                elif wparam == WTS_SESSION_UNLOCK:
                    self._on_resume("Сеанс Windows разблокирован")
            elif message == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            elif message == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            pass
        return int(user32.DefWindowProcW(hwnd, message, wparam, lparam))

    def _handle_power(self, wparam: int, lparam: int) -> None:
        if wparam == PBT_APMSUSPEND:
            self._on_suspend("Система переходит в спящий режим")
        elif wparam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
            self._on_resume("Система вышла из спящего режима")
        elif wparam == PBT_POWERSETTINGCHANGE and lparam:
            setting = ctypes.cast(
                lparam, ctypes.POINTER(POWERBROADCAST_SETTING)
            ).contents
            if setting.PowerSetting.as_uuid() == GUID_CONSOLE_DISPLAY_STATE:
                if setting.DataLength >= 1 and setting.Data[0] == 0:
                    self._on_suspend("Экран выключен")
                elif setting.DataLength >= 1 and setting.Data[0] == 1:
                    self._on_resume("Экран включён")

    def _message_loop(self) -> None:
        hinstance = kernel32.GetModuleHandleW(None)
        window_class = WNDCLASSEXW()
        window_class.cbSize = ctypes.sizeof(WNDCLASSEXW)
        window_class.lpfnWndProc = self._wndproc
        window_class.hInstance = hinstance
        window_class.lpszClassName = self._class_name
        display_guid = GUID.from_uuid(GUID_CONSOLE_DISPLAY_STATE)
        power_handle = None
        registered_class = False
        session_registered = False
        hwnd = None
        try:
            if not user32.RegisterClassExW(ctypes.byref(window_class)):
                self._failed = True
                return
            registered_class = True
            hwnd = user32.CreateWindowExW(
                0,
                self._class_name,
                "VpsSshTunnelPowerWindow",
                0x80000000,
                0,
                0,
                0,
                0,
                None,
                None,
                hinstance,
                None,
            )
            if not hwnd:
                self._failed = True
                return
            self._hwnd = int(hwnd)
            power_handle = user32.RegisterPowerSettingNotification(
                hwnd, ctypes.byref(display_guid), DEVICE_NOTIFY_WINDOW_HANDLE
            )
            session_registered = bool(
                wtsapi32.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION)
            )
            self._ready.set()
            message = MSG()
            while not self._stop_event.is_set():
                result = user32.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result == 0 or result == -1:
                    break
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))
        finally:
            if power_handle:
                user32.UnregisterPowerSettingNotification(power_handle)
            if hwnd and session_registered:
                wtsapi32.WTSUnRegisterSessionNotification(hwnd)
            if hwnd:
                user32.DestroyWindow(hwnd)
            if registered_class:
                user32.UnregisterClassW(self._class_name, hinstance)
            self._hwnd = None
            self._ready.set()
