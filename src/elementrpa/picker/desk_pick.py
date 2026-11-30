"""Desktop pick helper: countdown, then take the next left click (DESK-03).

Windows-only and deliberately tiny: it only answers "where did the user click?".
Turning that point into a control is :class:`~elementrpa.drivers.desktop.DesktopDriver`'s
job (``window_at`` → ``control_at``).

The decision logic is a pure function (:func:`elementrpa.picker.grab.interpret_click`)
so the state machine is testable without a desktop session.
"""

from __future__ import annotations

import time
import tkinter as tk
from typing import Any

from elementrpa.picker.grab import interpret_click

VK_LBUTTON = 0x01
VK_ESCAPE = 0x1B

_FONT = ("Microsoft YaHei UI", 12, "bold")
_BG = "#1F2430"
_FG = "#FFFFFF"


def _require_windows() -> None:
    import sys

    if sys.platform != "win32":
        raise RuntimeError("桌面抓取需要 Windows（当前平台不支持）")


def _left_clicked() -> bool:
    """True when the left button was pressed since the previous call."""
    import win32api

    return bool(win32api.GetAsyncKeyState(VK_LBUTTON) & 0x0001)


def _esc_down() -> bool:
    import win32api

    return bool(win32api.GetAsyncKeyState(VK_ESCAPE) & 0x8000)


def _cursor() -> tuple[int, int]:
    import win32api

    return win32api.GetCursorPos()


class _Hint(tk.Toplevel):
    """Small always-on-top, borderless countdown window."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        try:
            self.attributes("-alpha", 0.94)
        except tk.TclError:  # pragma: no cover - platform dependent
            pass
        self.configure(bg=_BG)
        self._label = tk.Label(
            self, text="", font=_FONT, fg=_FG, bg=_BG, padx=22, pady=12
        )
        self._label.pack()

    def set_text(self, text: str) -> None:
        """Update the hint and re-centre it horizontally."""
        self._label.configure(text=text)
        self.update_idletasks()
        width = self.winfo_reqwidth()
        screen = self.winfo_screenwidth()
        self.geometry(f"+{(screen - width) // 2}+80")

    def screen_rect(self) -> tuple[int, int, int, int]:
        """Bounding box in screen coordinates."""
        self.update_idletasks()
        left = self.winfo_rootx()
        top = self.winfo_rooty()
        return left, top, left + self.winfo_width(), top + self.winfo_height()


def pick_point(
    root: tk.Misc,
    *,
    countdown: int = 3,
    timeout_s: int = 60,
) -> tuple[int, int] | None:
    """Hide ``root``, count down, and return the first left-click position.

    Args:
        root: Tk root (or the picker window) to hide while picking.
        countdown: Seconds to wait before accepting clicks, so the click that
            raises the target app is not captured.
        timeout_s: Give up after this long.

    Returns:
        ``(x, y)`` in screen coordinates, or ``None`` when cancelled/timed out.
    """
    _require_windows()
    root.withdraw()
    hint = _Hint(root)
    try:
        hint.set_text(f"{countdown} 秒后开始选择…")
        start = time.monotonic()
        deadline = start + timeout_s
        state: dict[str, Any] = {"armed": False, "result": None}
        done = tk.StringVar(master=root, value="")
        hint_rect: tuple[int, int, int, int] | None = None

        def tick() -> None:
            nonlocal hint_rect
            remaining = countdown - (time.monotonic() - start)
            if remaining > 0:
                hint.set_text(f"{max(int(remaining) + 1, 1)} 秒后开始选择…")
                root.after(80, tick)
                return

            if not state["armed"]:
                state["armed"] = True
                hint.set_text("请点击目标控件（Esc 取消）")
                hint_rect = hint.screen_rect()
                _left_clicked()  # 丢弃倒计时期间缓存的点击

            decision, point = interpret_click(
                esc=_esc_down(),
                clicked=_left_clicked(),
                cursor=_cursor(),
                ignore_rect=hint_rect,
                expired=time.monotonic() > deadline,
            )
            if decision in ("click", "cancel", "timeout"):
                state["result"] = point if decision == "click" else None
                done.set("1")
                return
            root.after(35, tick)

        root.after(80, tick)
        root.wait_variable(done)
        return state["result"]
    finally:
        hint.destroy()
        root.deiconify()
        root.lift()
