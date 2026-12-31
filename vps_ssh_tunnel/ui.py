from __future__ import annotations

import os
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk

from . import windows_api
from .constants import APP_NAME
from .theme import LIGHT_THEME, Theme

ICON_PLAY = "\uE768"
ICON_CHECK = "\uE73E"
ICON_STOP = "\uE71A"
ICON_COPY = "\uE8C8"
ICON_CHEVRON = "\uE70D"
ICON_NETWORK = "\uE968"
ICON_BOLT = "\uE945"
ICON_TERMINAL = "\uE756"
ICON_SEND = "\uE724"
ICON_GLOBE = "\uE774"
ICON_SHIELD = "\uE83D"
ICON_LOCK = "\uE72E"


def rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    *,
    fill: str | None = None,
    outline: str | None = None,
    width: float = 1,
    tags: tuple[str, ...] = (),
) -> None:
    radius = min(radius, max(0.0, (x2 - x1) / 2), max(0.0, (y2 - y1) / 2))
    if fill is not None:
        canvas.create_rectangle(x1 + radius, y1, x2 - radius, y2, fill=fill, outline="", tags=tags)
        canvas.create_rectangle(x1, y1 + radius, x2, y2 - radius, fill=fill, outline="", tags=tags)
        for box in (
            (x1, y1, x1 + 2 * radius, y1 + 2 * radius),
            (x2 - 2 * radius, y1, x2, y1 + 2 * radius),
            (x2 - 2 * radius, y2 - 2 * radius, x2, y2),
            (x1, y2 - 2 * radius, x1 + 2 * radius, y2),
        ):
            canvas.create_oval(*box, fill=fill, outline="", tags=tags)
    if outline is not None and width > 0:
        for box, start in (
            ((x1, y1, x1 + 2 * radius, y1 + 2 * radius), 90),
            ((x2 - 2 * radius, y1, x2, y1 + 2 * radius), 0),
            ((x2 - 2 * radius, y2 - 2 * radius, x2, y2), 270),
            ((x1, y2 - 2 * radius, x1 + 2 * radius, y2), 180),
        ):
            canvas.create_arc(
                *box,
                start=start,
                extent=90,
                style="arc",
                outline=outline,
                width=width,
                tags=tags,
            )
        canvas.create_line(x1 + radius, y1, x2 - radius, y1, fill=outline, width=width, tags=tags)
        canvas.create_line(x2, y1 + radius, x2, y2 - radius, fill=outline, width=width, tags=tags)
        canvas.create_line(x1 + radius, y2, x2 - radius, y2, fill=outline, width=width, tags=tags)
        canvas.create_line(x1, y1 + radius, x1, y2 - radius, fill=outline, width=width, tags=tags)


def _assets_dir() -> Path:
    return Path(__file__).with_name("assets")


def _icon_font() -> str:
    font_file = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "segmdl2.ttf"
    return "Segoe MDL2 Assets" if font_file.is_file() else "Segoe UI Symbol"


class RoundedCard(tk.Canvas):
    def __init__(
        self,
        master: tk.Misc,
        *,
        p,
        theme: Theme,
        bg: str | None = None,
        border: str | None = None,
        radius: int = 14,
        inset: int = 15,
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            bg=master.cget("bg"),
            highlightthickness=0,
            bd=0,
            **kwargs,
        )
        self._p = p
        self._theme = theme
        self._bg = bg or theme.surface
        self._border = border or theme.card_border
        self._radius = radius
        self._inset = inset
        self.inner = tk.Frame(self, bg=self._bg)
        self._window = self.create_window(
            p(inset), p(inset), anchor="nw", window=self.inner
        )
        self.bind("<Configure>", self._draw)

    def _draw(self, event) -> None:
        p = self._p
        width = max(1, event.width)
        height = max(1, event.height)
        bottom = p(2)
        self.delete("shape")
        rounded_rect(
            self,
            p(0.5),
            p(0.5) + bottom,
            width - p(0.5) - 1,
            height - p(0.5),
            p(self._radius),
            fill=self._theme.card_shadow,
            tags=("shape",),
        )
        rounded_rect(
            self,
            p(0.5),
            p(0.5),
            width - p(0.5) - 1,
            height - bottom - p(0.5),
            p(self._radius),
            fill=self._bg,
            outline=self._border,
            width=max(1, p(0.75)),
            tags=("shape",),
        )
        self.tag_lower("shape")
        self.coords(self._window, p(self._inset), p(self._inset))
        self.itemconfigure(
            self._window,
            width=max(1, width - 2 * p(self._inset)),
            height=max(1, height - bottom - 2 * p(self._inset)),
        )


class CanvasButton(tk.Canvas):
    def __init__(
        self,
        master: tk.Misc,
        *,
        p,
        theme: Theme,
        text: str,
        command,
        bg: str | None = None,
        height: int = 40,
        width: int = 118,
        icon: str | None = None,
        hint: str | None = None,
        prominent: bool = False,
        font_size: int = 10,
        radius: int = 10,
        compact: bool = False,
    ) -> None:
        self._p = p
        self._theme = theme
        self._height = p(height)
        self._font_family = "Segoe UI"
        self._icon_font = _icon_font()
        super().__init__(
            master,
            width=p(width),
            height=self._height,
            bg=bg or theme.surface,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self._text = text
        self._command = command
        self._icon = icon
        self._hint = hint
        self._prominent = prominent
        self._font_size = font_size
        self._radius = radius
        self._compact = compact
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._focused = False
        self.bind("<Configure>", lambda _event: self._draw())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Return>", lambda _event: self._keyboard_invoke())
        self.bind("<space>", lambda _event: self._keyboard_invoke())
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self._draw()

    def set_enabled(self, enabled: bool) -> None:
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if not enabled:
            self._hover = False
            self._pressed = False
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def invoke(self) -> bool:
        if not self._enabled:
            return False
        self._command()
        return True

    def _keyboard_invoke(self) -> str:
        self.invoke()
        return "break"

    def _enter(self, _event) -> None:
        if self._enabled:
            self._hover = True
            self._draw()

    def _leave(self, _event) -> None:
        if self._hover or self._pressed:
            self._hover = False
            self._pressed = False
            self._draw()

    def _press(self, _event) -> None:
        if self._enabled:
            self.focus_set()
            self._pressed = True
            self._draw()

    def _release(self, event) -> None:
        if not self._enabled:
            return
        was_pressed = self._pressed
        self._pressed = False
        self._hover = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        self._draw()
        if was_pressed and self._hover:
            self._command()

    def _focus_in(self, _event) -> None:
        self._focused = True
        self._draw()

    def _focus_out(self, _event) -> None:
        self._focused = False
        self._draw()

    def _draw(self) -> None:
        p = self._p
        width = max(self.winfo_width(), self._p(40))
        height = max(self.winfo_height(), self._height)
        self.delete("all")
        theme = self._theme
        if self._prominent and self._enabled:
            fill = theme.primary_hover if self._hover else theme.primary_bg
            if self._pressed:
                fill = theme.primary_pressed
            outline = theme.primary_outline_hover if self._hover else theme.primary_outline
            foreground = theme.primary_text
            icon_color = theme.primary_icon
            hint_color = theme.primary_hint
        elif self._enabled:
            fill = theme.button_hover if self._hover else theme.button_bg
            if self._pressed:
                fill = theme.button_pressed
            outline = theme.button_outline_hover if self._hover else theme.button_outline
            foreground = theme.button_text
            icon_color = theme.button_icon
            hint_color = theme.button_hint
        else:
            fill = theme.button_disabled_bg
            outline = theme.button_disabled_outline
            foreground = theme.button_disabled_text
            icon_color = theme.button_disabled_icon
            hint_color = theme.button_disabled_hint
        if self._focused and self._enabled:
            outline = theme.focus_border
        rounded_rect(
            self,
            p(0.5),
            p(0.5),
            width - p(0.5) - 1,
            height - p(0.5) - 1,
            p(self._radius),
            fill=fill,
            outline=outline,
            width=max(1, p(0.8)),
        )
        mid = height / 2
        text_x = p(11)
        if self._icon:
            self.create_text(
                p(11),
                mid,
                text=self._icon,
                anchor="w",
                font=(self._icon_font, max(8, self._font_size - 1)),
                fill=icon_color,
            )
            text_x = p(30 if not self._compact else 27)
        self.create_text(
            text_x,
            mid,
            text=self._text,
            anchor="w",
            font=(self._font_family, self._font_size, "bold" if self._prominent else "normal"),
            fill=foreground,
        )
        if self._hint:
            self.create_text(
                width - p(10),
                mid,
                text=self._hint,
                anchor="e",
                font=(self._font_family, max(7, self._font_size - 2)),
                fill=hint_color,
            )


class ServiceButton(tk.Canvas):
    def __init__(
        self,
        master: tk.Misc,
        *,
        p,
        theme: Theme,
        text: str,
        hint: str,
        command,
        icon: str | None = None,
        dot: bool = False,
        letter: str | None = None,
    ) -> None:
        self._p = p
        self._theme = theme
        self._height = p(38)
        self._icon_font = _icon_font()
        super().__init__(
            master,
            height=self._height,
            width=p(200),
            bg=theme.surface,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self._text = text
        self._hint = hint
        self._command = command
        self._icon = icon
        self._dot = dot
        self._letter = letter
        self._enabled = True
        self._active = False
        self._busy = False
        self._hover = False
        self._pressed = False
        self._focused = False
        self._spin_angle = 0
        self._spin_job = None
        self.bind("<Configure>", lambda _event: self._draw())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Return>", lambda _event: self._keyboard_invoke())
        self.bind("<space>", lambda _event: self._keyboard_invoke())
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        self.bind("<Destroy>", self._on_destroy)

    def set_state(self, *, enabled: bool, active: bool, busy: bool) -> None:
        if (enabled, active, busy) == (self._enabled, self._active, self._busy):
            return
        self._enabled, self._active, self._busy = enabled, active, busy
        if not enabled:
            self._hover = False
            self._pressed = False
        self.configure(cursor="hand2" if enabled else "arrow")
        self._sync_spinner()
        self._draw()

    def invoke(self) -> bool:
        if not self._enabled:
            return False
        self._command()
        return True

    def _keyboard_invoke(self) -> str:
        self.invoke()
        return "break"

    def _sync_spinner(self) -> None:
        if self._busy and self._spin_job is None:
            self._spin_job = self.after(90, self._animate)
        elif not self._busy and self._spin_job is not None:
            try:
                self.after_cancel(self._spin_job)
            except tk.TclError:
                pass
            self._spin_job = None

    def _animate(self) -> None:
        self._spin_job = None
        if not self._busy:
            return
        self._spin_angle = (self._spin_angle + 30) % 360
        self._draw()
        try:
            self._spin_job = self.after(90, self._animate)
        except tk.TclError:
            self._spin_job = None

    def _on_destroy(self, _event) -> None:
        if self._spin_job is not None:
            try:
                self.after_cancel(self._spin_job)
            except tk.TclError:
                pass
            self._spin_job = None

    def _enter(self, _event) -> None:
        if self._enabled:
            self._hover = True
            self._draw()

    def _leave(self, _event) -> None:
        if self._hover or self._pressed:
            self._hover = False
            self._pressed = False
            self._draw()

    def _press(self, _event) -> None:
        if self._enabled:
            self.focus_set()
            self._pressed = True
            self._draw()

    def _release(self, event) -> None:
        if not self._enabled:
            return
        was_pressed = self._pressed
        self._pressed = False
        self._hover = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        self._draw()
        if was_pressed and self._hover:
            self._command()

    def _focus_in(self, _event) -> None:
        self._focused = True
        self._draw()

    def _focus_out(self, _event) -> None:
        self._focused = False
        self._draw()

    def _draw(self) -> None:
        p = self._p
        width = max(self.winfo_width(), p(100))
        height = max(self.winfo_height(), self._height)
        self.delete("all")
        theme = self._theme
        icon_color = (
            theme.icon_neutral
            if self._enabled or self._active
            else theme.button_disabled_icon
        )
        if self._active:
            fill = (
                theme.service_active_hover
                if self._hover and self._enabled
                else theme.service_active_bg
            )
            outline = theme.service_active_outline
            foreground = theme.service_active_text
            hint_color = (
                theme.service_active_hint
                if self._enabled
                else theme.service_active_hint_disabled
            )
        elif not self._enabled:
            fill = theme.button_disabled_bg
            outline = theme.button_disabled_outline
            foreground = theme.button_disabled_text
            hint_color = theme.button_disabled_hint
        else:
            fill = theme.button_hover if self._hover else theme.button_bg
            if self._pressed:
                fill = theme.button_pressed
            outline = theme.button_outline_hover if self._hover else theme.button_outline
            foreground = theme.button_text
            hint_color = theme.button_hint
        if self._focused and self._enabled:
            outline = theme.focus_border
        rounded_rect(
            self,
            p(0.5),
            p(0.5),
            width - p(0.5) - 1,
            height - p(0.5) - 1,
            p(10),
            fill=fill,
            outline=outline,
            width=max(1, p(0.8)),
        )
        mid = height / 2
        if self._dot:
            radius = p(4.1)
            cx = p(14)
            if self._active:
                self.create_oval(
                    cx - radius - p(2.5),
                    mid - radius - p(2.5),
                    cx + radius + p(2.5),
                    mid + radius + p(2.5),
                    fill=theme.dot_halo,
                    outline="",
                )
            self.create_oval(
                cx - radius,
                mid - radius,
                cx + radius,
                mid + radius,
                fill=theme.dot_active if self._active else theme.dot_inactive,
                outline="",
            )
            text_x = p(27)
        elif self._icon:
            self.create_text(
                p(13),
                mid,
                text=self._icon,
                anchor="w",
                font=(self._icon_font, 11),
                fill=icon_color,
            )
            text_x = p(35)
        elif self._letter:
            self.create_text(
                p(15),
                mid,
                text=self._letter,
                anchor="w",
                font=("Segoe UI", 11, "bold"),
                fill=icon_color,
            )
            text_x = p(35)
        else:
            text_x = p(12)
        self.create_text(
            text_x,
            mid,
            text=self._text,
            anchor="w",
            font=("Segoe UI", 10),
            fill=foreground,
        )
        if self._busy:
            radius = p(5.2)
            cx = width - p(15)
            self.create_arc(
                cx - radius,
                mid - radius,
                cx + radius,
                mid + radius,
                start=self._spin_angle,
                extent=100,
                style="arc",
                outline=theme.accent,
                width=max(1, p(1.7)),
            )
        else:
            self.create_text(
                width - p(10),
                mid,
                text=self._hint,
                anchor="e",
                font=("Segoe UI", 8),
                fill=hint_color,
            )


class ToggleSwitch(tk.Canvas):
    def __init__(self, master: tk.Misc, *, p, theme: Theme, command, bg: str | None = None) -> None:
        self._p = p
        self._theme = theme
        super().__init__(
            master,
            width=p(37),
            height=p(21),
            bg=bg or theme.surface,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self._command = command
        self._checked = False
        self._enabled = True
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Return>", self._click)
        self.bind("<space>", self._click)
        self.bind("<Configure>", lambda _event: self._draw())

    def set_state(self, checked: bool, enabled: bool) -> None:
        if (checked, enabled) == (self._checked, self._enabled):
            return
        self._checked, self._enabled = checked, enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def _click(self, _event=None) -> str:
        if self._enabled:
            self._command()
        return "break"

    def _draw(self) -> None:
        p = self._p
        width = max(self.winfo_width(), p(37))
        height = max(self.winfo_height(), p(21))
        self.delete("all")
        theme = self._theme
        if self._enabled:
            track = theme.toggle_on if self._checked else theme.toggle_off
        else:
            track = theme.toggle_on_disabled if self._checked else theme.toggle_off_disabled
        rounded_rect(
            self,
            p(0.75),
            p(0.75),
            width - p(0.75) - 1,
            height - p(0.75) - 1,
            (height - p(1.5)) / 2,
            fill=track,
            outline="",
        )
        radius = (height - p(1.5)) / 2 - p(2.2)
        center_y = height / 2
        center_x = (width - radius - p(3)) if self._checked else (radius + p(3))
        self.create_oval(
            center_x - radius,
            center_y - radius,
            center_x + radius,
            center_y + radius,
            fill=theme.toggle_knob,
            outline=theme.toggle_knob_outline,
            width=max(1, p(0.5)),
        )


class StatusPill(tk.Canvas):
    def __init__(self, master: tk.Misc, *, p, theme: Theme) -> None:
        self._p = p
        self._theme = theme
        self._status: bool | None = object()  # type: ignore[assignment]
        self._font = tkfont.Font(family="Segoe UI", size=10, weight="bold")
        super().__init__(
            master,
            width=p(150),
            height=p(31),
            bg=theme.window_bg,
            highlightthickness=0,
            bd=0,
        )
        self.bind("<Configure>", self._on_configure)
        self._width = p(150)
        self._height = p(31)

    def set_status(self, status: bool | None) -> None:
        if status is self._status or status == self._status:
            return
        self._status = status
        text = self._text()
        self._width = max(self._p(130), self._font.measure(text) + self._p(38))
        self._height = self._p(31)
        self.configure(width=self._width, height=self._height)
        self._draw(self._width, self._height)

    def _text(self) -> str:
        if self._status is True:
            return "Туннель работает"
        if self._status is False:
            return "Туннель не работает"
        return "Статус неизвестен"

    def _on_configure(self, event) -> None:
        self._width = event.width
        self._height = event.height
        self._draw(event.width, event.height)

    def _draw(self, width: int, height: int) -> None:
        p = self._p
        self.delete("all")
        theme = self._theme
        if self._status is True:
            fill, dot, color = theme.pill_ok_bg, theme.pill_ok_dot, theme.pill_ok_text
        elif self._status is False:
            fill, dot, color = theme.pill_bad_bg, theme.pill_bad_dot, theme.pill_bad_text
        else:
            fill, dot, color = (
                theme.pill_unknown_bg,
                theme.pill_unknown_dot,
                theme.pill_unknown_text,
            )
        rounded_rect(
            self,
            p(0.5),
            p(0.5),
            width - p(0.5) - 1,
            height - p(0.5) - 1,
            height / 2,
            fill=fill,
            outline="",
        )
        radius = p(3.6)
        self.create_oval(
            p(13),
            height / 2 - radius,
            p(13) + 2 * radius,
            height / 2 + radius,
            fill=dot,
            outline="",
        )
        self.create_text(
            p(25),
            height / 2,
            text=self._text(),
            anchor="w",
            font=self._font,
            fill=color,
        )


class AppWindow:
    def __init__(
        self,
        root: tk.Tk,
        controller,
        dispatcher,
        *,
        theme: Theme | None = None,
    ) -> None:
        self.root = root
        self.controller = controller
        self.dispatcher = dispatcher
        self.theme = theme or LIGHT_THEME
        self.scale = max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
        self._closing = False
        self._syncing = False
        self._shown_log = ""
        self._poll_job = None
        self._copy_job = None
        self.power_monitor = None
        self._icon_font = _icon_font()
        self._header_image = None
        self._dropdown_enabled = True

        self.root.withdraw()
        self.root.title(APP_NAME)
        self.root.configure(bg=self.theme.window_bg)
        self._apply_window_icon()
        self._configure_style()

        self.server_var = tk.StringVar(value=controller.server)
        self.local_port_var = tk.StringVar(value=controller.local_port)
        self.ssh_port_var = tk.StringVar(value=controller.ssh_port)

        self._build_ui()
        self._install_field_traces()
        self._bind_shortcuts()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.controller.set_state_listener(self.render_state)
        self.controller.set_log_listener(self.refresh_log)
        self.render_state()
        self.refresh_log()
        self._poll_job = self.root.after(20, self._poll)

    def p(self, value: float) -> int:
        return max(1, int(round(value * self.scale)))

    def _apply_window_icon(self) -> None:
        icon = _assets_dir() / "app.ico"
        if icon.is_file():
            try:
                self.root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass

    def _configure_style(self) -> None:
        theme = self.theme
        self._style = ttk.Style(self.root)
        try:
            self._style.theme_use("clam")
        except tk.TclError:
            pass
        self._style.configure(
            "Vps.Vertical.TScrollbar",
            troughcolor=theme.scroll_trough,
            background=theme.scroll_thumb,
            bordercolor=theme.scroll_trough,
            lightcolor=theme.scroll_thumb,
            darkcolor=theme.scroll_thumb,
            arrowcolor=theme.scroll_arrow,
            relief="flat",
            gripcount=0,
            arrowsize=self.p(11),
            width=self.p(12),
        )
        self._style.map(
            "Vps.Vertical.TScrollbar",
            background=[("active", theme.scroll_thumb_hover)],
        )

    def _build_ui(self) -> None:
        p = self.p
        self.outer = tk.Frame(self.root, bg=self.theme.window_bg)
        self.outer.pack(fill="both", expand=True, padx=p(18), pady=p(15))
        self.outer.grid_columnconfigure(0, weight=1)
        self.outer.grid_rowconfigure(2, weight=1)

        self._build_header()
        self._build_top_cards()
        self._build_log_card()

    def _build_header(self) -> None:
        p = self.p
        theme = self.theme
        header = tk.Frame(self.outer, bg=theme.window_bg)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)
        self.header_icon = self._make_header_icon(header)
        self.header_icon.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, p(11)))
        title = tk.Label(
            header,
            text=APP_NAME,
            bg=theme.window_bg,
            fg=theme.text,
            font=("Segoe UI", 16, "bold"),
            anchor="w",
        )
        title.grid(row=0, column=1, sticky="sw")
        self.header_subtitle = tk.Label(
            header,
            text=self.controller.server,
            bg=theme.window_bg,
            fg=theme.muted,
            font=("Segoe UI", 9),
            anchor="w",
        )
        self.header_subtitle.grid(row=1, column=1, sticky="nw", pady=(p(1), 0))
        self.status_pill = StatusPill(header, p=p, theme=theme)
        self.status_pill.grid(row=0, column=2, rowspan=2, sticky="e", padx=(p(12), 0))

    def _make_header_icon(self, parent: tk.Misc) -> tk.Widget:
        p = self.p
        target = p(44)
        assets = []
        for path in _assets_dir().glob("app_*.png"):
            try:
                assets.append((abs(int(path.stem.split("_")[-1]) - target), path))
            except ValueError:
                continue
        if assets:
            assets.sort(key=lambda item: item[0])
            for _distance, path in assets:
                try:
                    image = tk.PhotoImage(file=str(path))
                    self._header_image = image
                    return tk.Label(parent, image=image, bg=self.theme.window_bg, bd=0)
                except tk.TclError:
                    continue
        canvas = tk.Canvas(
            parent,
            width=p(44),
            height=p(44),
            bg=self.theme.window_bg,
            highlightthickness=0,
            bd=0,
        )
        rounded_rect(canvas, 0, 0, p(44), p(44), p(11), fill="#315AF2")
        canvas.create_text(
            p(22),
            p(22),
            text=ICON_LOCK,
            font=(self._icon_font, 23),
            fill="#FFFFFF",
        )
        return canvas

    def _section_header(self, parent: tk.Misc, icon: str, text: str) -> tk.Frame:
        p = self.p
        theme = self.theme
        frame = tk.Frame(parent, bg=theme.surface)
        icon_canvas = tk.Canvas(
            frame,
            width=p(18),
            height=p(18),
            bg=theme.surface,
            highlightthickness=0,
            bd=0,
        )
        icon_canvas.pack(side="left")
        icon_canvas.create_text(
            p(9),
            p(9),
            text=icon,
            font=(self._icon_font, 10),
            fill=theme.icon_neutral,
        )
        tk.Label(
            frame,
            text=text,
            bg=theme.surface,
            fg=theme.text,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left", padx=(p(6), 0))
        return frame

    def _make_field(
        self,
        parent: tk.Misc,
        *,
        title: str,
        variable: tk.StringVar,
        width_chars: int | None,
        server: bool = False,
    ) -> tk.Entry:
        p = self.p
        theme = self.theme
        container = tk.Frame(parent, bg=theme.surface)
        self._last_field_container = container
        tk.Label(
            container,
            text=title,
            bg=theme.surface,
            fg=theme.muted,
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(anchor="w")
        wrapper = tk.Frame(container, bg=theme.field_border, padx=1, pady=1)
        wrapper.pack(fill="x", anchor="w", pady=(p(4), 0))
        inner = tk.Frame(wrapper, bg=theme.entry_bg)
        inner.pack(fill="x")
        entry = tk.Entry(
            inner,
            textvariable=variable,
            bg=theme.entry_bg,
            fg=theme.text,
            disabledbackground=theme.entry_bg,
            disabledforeground=theme.disabled_fg,
            font=("Segoe UI", 10),
            relief="flat",
            bd=0,
            highlightthickness=0,
            insertbackground=theme.accent,
            selectbackground=theme.select_bg,
            selectforeground=theme.select_fg,
            width=width_chars,
        )
        entry.pack(
            side="left",
            fill="x",
            expand=True,
            padx=(p(7), p(2)),
            pady=p(5),
        )
        if server:
            self.server_container = container
            self.server_wrapper = wrapper
            self.server_inner = inner
            self.server_entry = entry
            self.server_dropdown = None
            if self.controller.ssh_hosts:
                self.server_dropdown = tk.Canvas(
                    inner,
                    width=p(23),
                    height=p(25),
                    bg=theme.entry_bg,
                    highlightthickness=0,
                    bd=0,
                    cursor="hand2",
                )
                self.server_dropdown.pack(side="right", padx=(0, p(3)))
                self.server_dropdown.bind("<ButtonRelease-1>", self._show_host_menu)
                self.server_dropdown.bind("<Configure>", lambda _event: self._draw_dropdown())
        entry.bind(
            "<FocusIn>",
            lambda _event, w=wrapper: self._field_focus(w, True),
        )
        entry.bind(
            "<FocusOut>",
            lambda _event, w=wrapper: self._field_focus(w, False),
        )
        self._fields = getattr(self, "_fields", [])
        self._fields.append(entry)
        self._field_wrappers = getattr(self, "_field_wrappers", [])
        self._field_wrappers.append(wrapper)
        return entry

    def _field_focus(self, wrapper: tk.Frame, focused: bool) -> None:
        theme = self.theme
        if str(self.server_entry.cget("state")) == "disabled":
            wrapper.configure(bg=theme.field_border)
            return
        wrapper.configure(bg=theme.focus_border if focused else theme.field_border)

    def _draw_dropdown(self) -> None:
        dropdown = self.server_dropdown
        if dropdown is None:
            return
        p = self.p
        dropdown.delete("all")
        color = (
            self.theme.muted
            if self._dropdown_enabled
            else self.theme.button_disabled_icon
        )
        dropdown.create_text(
            p(11),
            p(12),
            text=ICON_CHEVRON,
            font=(self._icon_font, 8),
            fill=color,
        )

    def _show_host_menu(self, _event) -> None:
        if not self._dropdown_enabled or not self.controller.ssh_hosts:
            return
        theme = self.theme
        menu = tk.Menu(
            self.root,
            tearoff=0,
            font=("Segoe UI", 10),
            bg=theme.surface,
            fg=theme.text,
            activebackground=theme.select_bg,
            activeforeground=theme.select_fg,
            bd=0,
            relief="flat",
        )
        for host in self.controller.ssh_hosts:
            menu.add_command(
                label=f"{host.alias} — {host.hostname}",
                command=lambda alias=host.alias: self.server_var.set(alias),
            )
        try:
            menu.tk_popup(
                self.server_dropdown.winfo_rootx(),
                self.server_dropdown.winfo_rooty() + self.server_dropdown.winfo_height(),
            )
        finally:
            menu.grab_release()

    def _build_top_cards(self) -> None:
        p = self.p
        theme = self.theme
        self.top = tk.Frame(self.outer, bg=theme.window_bg, height=p(288))
        self.top.grid(row=1, column=0, sticky="ew", pady=(p(12), 0))
        self.top.grid_propagate(False)
        self.top.grid_rowconfigure(0, weight=1)
        self.top.grid_columnconfigure(0, weight=1)
        self.top.grid_columnconfigure(1, minsize=p(310))

        connection_card = RoundedCard(self.top, p=p, theme=theme, inset=15)
        connection_card.grid(row=0, column=0, sticky="nsew")
        inner = connection_card.inner
        inner.grid_columnconfigure(0, weight=1)
        self._section_header(inner, ICON_NETWORK, "Подключение").grid(
            row=0, column=0, sticky="w"
        )
        fields = tk.Frame(inner, bg=theme.surface)
        fields.grid(row=1, column=0, sticky="ew", pady=(p(10), 0))
        self._make_field(
            fields,
            title="Сервер (user@host или алиас)",
            variable=self.server_var,
            width_chars=30,
            server=True,
        )
        self.server_container.pack(side="left", fill="x", expand=True)
        port_gap = tk.Frame(fields, bg=theme.surface, width=p(10))
        port_gap.pack(side="left")
        self.local_entry = self._make_field(
            fields,
            title="Локальный порт",
            variable=self.local_port_var,
            width_chars=8,
        )
        self._last_field_container.pack(side="left")
        gap2 = tk.Frame(fields, bg=theme.surface, width=p(10))
        gap2.pack(side="left")
        self.ssh_entry = self._make_field(
            fields,
            title="SSH порт",
            variable=self.ssh_port_var,
            width_chars=6,
        )
        self._last_field_container.pack(side="left")
        self._fields_frame = fields

        buttons = tk.Frame(inner, bg=theme.surface)
        buttons.grid(row=2, column=0, sticky="ew", pady=(p(12), 0))
        for column in range(3):
            buttons.grid_columnconfigure(column, weight=1, uniform="controls")
        self.start_button = CanvasButton(
            buttons,
            p=p,
            theme=theme,
            text="Старт",
            icon=ICON_PLAY,
            hint="Ctrl+T",
            prominent=True,
            command=self.controller.start_tapped,
        )
        self.start_button.grid(row=0, column=0, sticky="ew", padx=(0, p(4)))
        self.check_button = CanvasButton(
            buttons,
            p=p,
            theme=theme,
            text="Проверка",
            icon=ICON_CHECK,
            command=self.controller.check_tapped,
        )
        self.check_button.grid(row=0, column=1, sticky="ew", padx=p(4))
        self.stop_button = CanvasButton(
            buttons,
            p=p,
            theme=theme,
            text="Стоп",
            icon=ICON_STOP,
            command=self.controller.stop_tapped,
        )
        self.stop_button.grid(row=0, column=2, sticky="ew", padx=(p(4), 0))

        auto_row = tk.Frame(inner, bg=theme.surface)
        auto_row.grid(row=3, column=0, sticky="w", pady=(p(11), 0))
        self.auto_switch = ToggleSwitch(
            auto_row, p=p, theme=theme, command=self._toggle_auto_restart
        )
        self.auto_switch.pack(side="left")
        self.auto_label = tk.Label(
            auto_row,
            text="Восстанавливать туннель при обрыве",
            bg=theme.surface,
            fg=theme.text,
            font=("Segoe UI", 10),
            cursor="hand2",
        )
        self.auto_label.pack(side="left", padx=(p(8), 0))
        self.auto_label.bind("<ButtonRelease-1>", lambda _event: self._toggle_auto_restart())
        self.monitor_label = tk.Label(
            inner,
            text="",
            bg=theme.surface,
            fg=theme.muted,
            font=("Segoe UI", 8),
            anchor="w",
        )
        self.monitor_label.grid(row=4, column=0, sticky="w", pady=(p(5), 0))

        services_card = RoundedCard(self.top, p=p, theme=theme, inset=13)
        services_card.grid(row=0, column=1, sticky="nsew", padx=(p(14), 0))
        services_inner = services_card.inner
        services_inner.grid_columnconfigure(0, weight=1)
        self._section_header(services_inner, ICON_BOLT, "Сервисы").grid(
            row=0, column=0, sticky="w", padx=(p(2), 0)
        )
        service_defs = [
            ("telegram", "Telegram", "Ctrl+G", ICON_SEND, False, None),
            ("chrome", "Chrome", "Ctrl+B", ICON_GLOBE, False, None),
            ("brave", "Brave", "Ctrl+R", ICON_SHIELD, False, None),
            ("yandex", "Yandex", "Ctrl+Y", None, False, "Я"),
            ("opencode", "Opencode Telegram", "Ctrl+O", None, True, None),
        ]
        self.service_buttons: dict[str, ServiceButton] = {}
        for row, (key, title, hint, icon, dot, letter) in enumerate(service_defs):
            if key == "opencode":
                command = self.controller.opencode_tapped
            else:
                command = lambda app_key=key: self.controller.launch_application(app_key)
            button = ServiceButton(
                services_inner,
                p=p,
                theme=theme,
                text=title,
                hint=hint,
                command=command,
                icon=icon,
                dot=dot,
                letter=letter,
            )
            button.grid(
                row=row + 1,
                column=0,
                sticky="ew",
                pady=(p(8) if row == 0 else p(7), 0),
            )
            self.service_buttons[key] = button

    def _build_log_card(self) -> None:
        p = self.p
        theme = self.theme
        card = RoundedCard(self.outer, p=p, theme=theme, inset=15)
        card.grid(row=2, column=0, sticky="nsew", pady=(p(11), 0))
        inner = card.inner
        inner.grid_columnconfigure(0, weight=1)
        inner.grid_rowconfigure(1, weight=1)
        header = tk.Frame(inner, bg=theme.surface)
        header.grid(row=0, column=0, sticky="ew")
        self._section_header(header, ICON_TERMINAL, "Журнал").pack(side="left")
        self.copy_button = CanvasButton(
            header,
            p=p,
            theme=theme,
            text="Копировать",
            icon=ICON_COPY,
            command=self._copy_log,
            height=27,
            width=114,
            font_size=9,
            radius=8,
            compact=True,
        )
        self.copy_button.pack(side="right")
        body = tk.Frame(
            inner,
            bg=theme.log_bg,
            highlightthickness=1,
            highlightbackground=theme.log_border,
            highlightcolor=theme.log_border,
        )
        body.grid(row=1, column=0, sticky="nsew", pady=(p(8), 0))
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self.log_text = tk.Text(
            body,
            wrap="word",
            bg=theme.log_bg,
            fg=theme.log_text,
            insertbackground=theme.accent,
            selectbackground=theme.select_bg,
            selectforeground=theme.select_fg,
            font=("Consolas", 9),
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=p(10),
            pady=p(8),
            spacing1=p(1),
            spacing3=p(1),
            state="disabled",
            takefocus=1,
            inactiveselectbackground=theme.select_bg,
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(
            body,
            orient="vertical",
            command=self.log_text.yview,
            style="Vps.Vertical.TScrollbar",
        )
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, p(2)), pady=p(2))
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.bind("<Button-1>", lambda _event: self.log_text.focus_set())
        self.log_text.bind("<Control-c>", self._copy_selected)
        self.log_text.bind("<Control-a>", self._select_all_log)
        self.log_text.bind("<MouseWheel>", self._scroll_log)
        self.log_scrollbar = scrollbar

    def _install_field_traces(self) -> None:
        self.server_var.trace_add(
            "write", lambda *_args: self._field_changed(self.server_var, self.controller.set_server)
        )
        self.local_port_var.trace_add(
            "write",
            lambda *_args: self._field_changed(self.local_port_var, self.controller.set_local_port),
        )
        self.ssh_port_var.trace_add(
            "write",
            lambda *_args: self._field_changed(self.ssh_port_var, self.controller.set_ssh_port),
        )

    def _field_changed(self, variable: tk.StringVar, setter) -> None:
        if self._syncing:
            return
        setter(variable.get())

    def _bind_shortcuts(self) -> None:
        for key, button in (
            ("t", self.start_button),
            ("g", self.service_buttons["telegram"]),
            ("b", self.service_buttons["chrome"]),
            ("r", self.service_buttons["brave"]),
            ("y", self.service_buttons["yandex"]),
            ("o", self.service_buttons["opencode"]),
        ):
            self.root.bind(f"<Control-{key}>", lambda _event, b=button: self._shortcut(b))

    @staticmethod
    def _shortcut(button) -> str:
        button.invoke()
        return "break"

    def _toggle_auto_restart(self) -> None:
        if self.controller.blocks_user_actions:
            return
        self.controller.set_auto_restart(not self.controller.auto_restart)

    def _scroll_log(self, event) -> str:
        if event.delta:
            self.log_text.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _select_all_log(self, _event) -> str:
        self.log_text.tag_add("sel", "1.0", "end-1c")
        return "break"

    def _selected_log_text(self) -> str:
        try:
            return self.log_text.get("sel.first", "sel.last")
        except tk.TclError:
            return ""

    def _copy_selected(self, _event=None) -> str:
        selected = self._selected_log_text()
        if selected:
            self._write_clipboard(selected)
        return "break"

    def _write_clipboard(self, text: str) -> None:
        if not windows_api.copy_text_to_clipboard(text):
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(text)
                self.root.update_idletasks()
            except tk.TclError:
                pass

    def _copy_log(self) -> None:
        self._write_clipboard(self.controller.log.text)
        self.copy_button.set_text("Скопировано")
        if self._copy_job is not None:
            try:
                self.root.after_cancel(self._copy_job)
            except tk.TclError:
                pass
        self._copy_job = self.root.after(1600, self._reset_copy_button)

    def _reset_copy_button(self) -> None:
        self._copy_job = None
        try:
            self.copy_button.set_text("Копировать")
        except tk.TclError:
            pass

    def refresh_log(self) -> None:
        text = self.controller.log.text
        if text == self._shown_log:
            return
        try:
            view = self.log_text.yview()
            at_bottom = not view or view[1] >= 0.999
            top_fraction = view[0] if view else 0.0
        except tk.TclError:
            at_bottom = True
            top_fraction = 0.0
        self._shown_log = text
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("1.0", text)
        self.log_text.configure(state="disabled")
        if at_bottom:
            self.log_text.see("end")
        else:
            self.log_text.yview_moveto(top_fraction)

    def render_state(self) -> None:
        controller = self.controller
        p = self.p
        self._syncing = True
        try:
            if self.server_var.get() != controller.server:
                self.server_var.set(controller.server)
            if self.local_port_var.get() != controller.local_port:
                self.local_port_var.set(controller.local_port)
            if self.ssh_port_var.get() != controller.ssh_port:
                self.ssh_port_var.set(controller.ssh_port)
        finally:
            self._syncing = False
        busy = controller.blocks_user_actions
        self.header_subtitle.configure(
            text=controller.server.strip() or "Сервер не указан"
        )
        for entry in self._fields:
            desired = "disabled" if busy else "normal"
            if str(entry.cget("state")) != desired:
                entry.configure(state=desired)
        self._dropdown_enabled = not busy
        if self.server_dropdown is not None:
            self.server_dropdown.configure(cursor="arrow" if busy else "hand2")
        self._draw_dropdown()
        self.start_button.set_enabled(not busy)
        self.check_button.set_enabled(not busy)
        self.stop_button.set_enabled(not busy)
        self.auto_switch.set_state(controller.auto_restart, not busy)
        self.auto_label.configure(
            fg=self.theme.text if not busy else self.theme.auto_disabled,
            cursor="hand2" if not busy else "arrow",
        )
        self.monitor_label.configure(text=controller.monitor_status_text or "")
        self.status_pill.set_status(controller.tunnel_up)
        for key, button in self.service_buttons.items():
            if key == "opencode":
                button.set_state(
                    enabled=not busy,
                    active=controller.ot_running,
                    busy=controller.ot_busy,
                )
            else:
                button.set_state(enabled=not busy, active=False, busy=False)

    def _poll(self) -> None:
        if self._closing:
            return
        self._poll_job = self.root.after(20, self._poll)
        self.dispatcher.drain()

    def confirm_restart(self, app_name: str, requires_telegram: bool) -> bool:
        p = self.p
        theme = self.theme
        result = {"value": False}
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title(f"{app_name} уже запущен")
        dialog.configure(bg=theme.surface)
        dialog.transient(self.root)
        dialog.resizable(False, False)
        frame = tk.Frame(dialog, bg=theme.surface, padx=p(22), pady=p(19))
        frame.pack(fill="both", expand=True)
        tk.Label(
            frame,
            text=f"{app_name} уже запущен",
            bg=theme.surface,
            fg=theme.text,
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w")
        message = (
            f"Закрыть текущий {app_name} и запустить заново?"
            if requires_telegram
            else f"Закрыть текущий {app_name} и запустить заново через туннель?"
        )
        tk.Label(
            frame,
            text=message,
            bg=theme.surface,
            fg=theme.dialog_body,
            font=("Segoe UI", 10),
            justify="left",
            wraplength=p(330),
        ).pack(anchor="w", pady=(p(8), p(17)))
        buttons = tk.Frame(frame, bg=theme.surface)
        buttons.pack(fill="x")

        def choose(value: bool) -> None:
            result["value"] = value
            dialog.destroy()

        no_button = CanvasButton(
            buttons,
            p=p,
            theme=theme,
            text="Нет",
            command=lambda: choose(False),
            width=88,
            height=34,
            font_size=9,
        )
        no_button.pack(side="right")
        yes_button = CanvasButton(
            buttons,
            p=p,
            theme=theme,
            text="Да",
            command=lambda: choose(True),
            width=88,
            height=34,
            font_size=9,
            prominent=True,
        )
        yes_button.pack(side="right", padx=(0, p(8)))
        dialog.bind("<Escape>", lambda _event: choose(False))
        dialog.bind("<Return>", lambda _event: choose(True))
        dialog.protocol("WM_DELETE_WINDOW", lambda: choose(False))
        dialog.update_idletasks()
        width = dialog.winfo_reqwidth()
        height = dialog.winfo_reqheight()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
        dialog.deiconify()
        dialog.lift()
        dialog.grab_set()
        yield_button = self.root.after(p(60), yes_button.focus_set)
        self.root.wait_window(dialog)
        try:
            self.root.after_cancel(yield_button)
        except tk.TclError:
            pass
        return result["value"]

    def present(self) -> None:
        p = self.p
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = min(p(960), max(p(900), screen_width - p(48)))
        height = min(p(760), max(p(680), screen_height - p(80)))
        x = max(0, (screen_width - width) // 2)
        y = max(0, (screen_height - height) // 2)
        self.root.minsize(p(900), p(680))
        self.root.update_idletasks()
        title_bar_hwnd = windows_api.top_level_window_handle(self.root.winfo_id())
        windows_api.set_dark_title_bar(title_bar_hwnd, self.theme.name == "dark")
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.deiconify()
        self.root.lift()
        self.root.update_idletasks()
        self.refresh_log()
        self.render_state()

    def on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        try:
            if self.power_monitor is not None:
                self.power_monitor.stop()
        finally:
            try:
                self.controller.shutdown()
            finally:
                try:
                    self.root.destroy()
                except tk.TclError:
                    pass
