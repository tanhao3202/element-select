"""Full-screen rubber-band selection for image grabbing (DESIGN.md §15).

The desktop grab picks a *point* and lets UIA tell us the control; an image
template has no such oracle, so the user draws the rectangle. This module owns
the overlay and the coordinate maths, and nothing else — the picker decides what
to do with the rectangle.

The overlay works in Tk's logical pixels and converts the result to physical
pixels on the way out, so the rectangle matches what ``mss`` will capture at
125% / 150% scaling (see :func:`elementrpa.picker.highlight.to_physical_box`).
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

from elementrpa.picker.highlight import screen_scale, to_physical_box

FONT_HINT = ("Microsoft YaHei UI", 13)
HINT_BG = "#111418"
HINT_FG = "#f5f7fa"
BAND_COLOR = "#ff3b30"

#: Drags smaller than this are treated as a stray click, not a selection.
MIN_SIZE = 4

#: Give up after this long so a forgotten overlay cannot hold the GUI hostage.
DEFAULT_TIMEOUT_S = 120


def normalise_drag(
    start: tuple[int, int], end: tuple[int, int]
) -> tuple[int, int, int, int]:
    """Turn a drag (any direction) into a positive ``(left, top, right, bottom)``.

    Args:
        start: Press position.
        end: Release position.

    Returns:
        The rectangle, ordered so that ``right >= left`` and ``bottom >= top``.
    """
    left, right = sorted((int(start[0]), int(end[0])))
    top, bottom = sorted((int(start[1]), int(end[1])))
    return left, top, right, bottom


class ScreenSelector(tk.Toplevel):
    """Translucent overlay that returns the rectangle the user drags.

    Attributes:
        result: ``(left, top, right, bottom)`` in **physical** pixels once a
            usable rectangle was drawn; ``None`` while waiting or on cancel.
        scale: Screen scale used for the conversion (mostly for the hint text).
    """

    def __init__(self, parent: tk.Misc, *, min_size: int = MIN_SIZE) -> None:
        super().__init__(parent)
        self.min_size = min_size
        self.result: tuple[int, int, int, int] | None = None
        self.scale = screen_scale(parent)

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        try:
            self.attributes("-alpha", 0.35)
        except tk.TclError:  # pragma: no cover - platform dependent
            pass
        self.configure(bg="#000000", cursor="crosshair")
        width = self.winfo_screenwidth()
        height = self.winfo_screenheight()
        self.geometry(f"{width}x{height}+0+0")

        self._canvas = tk.Canvas(
            self, bg="#000000", highlightthickness=0, width=width, height=height
        )
        self._canvas.pack(fill="both", expand=True)
        self._band = self._canvas.create_rectangle(
            0, 0, 0, 0, outline=BAND_COLOR, width=2
        )
        self._hint = self._canvas.create_text(
            width // 2,
            26,
            text="拖拽框选要抓成模板的区域 · Esc / 右键取消",
            font=FONT_HINT,
            fill=HINT_FG,
        )
        self._label = self._canvas.create_text(
            width // 2, 52, text="", font=FONT_HINT, fill=BAND_COLOR
        )

        self._start: tuple[int, int] | None = None
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_motion)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", lambda _event: self.cancel())
        self.bind("<Button-3>", lambda _event: self.cancel())
        self.focus_force()
        self.grab_set()

    # ---------------------------------------------------------- interaction

    def _on_press(self, event: Any) -> None:
        self.start(event.x, event.y)

    def _on_motion(self, event: Any) -> None:
        self.update_to(event.x, event.y)

    def _on_release(self, event: Any) -> None:
        self.finish(event.x, event.y)

    def start(self, x: int, y: int) -> None:
        """Begin a new selection at logical ``(x, y)``."""
        self._start = (int(x), int(y))
        self._canvas.coords(self._band, x, y, x, y)
        self._canvas.itemconfigure(self._label, text="")

    def update_to(self, x: int, y: int) -> None:
        """Extend the rubber band to logical ``(x, y)``."""
        if self._start is None:
            return
        left, top, right, bottom = normalise_drag(self._start, (x, y))
        self._canvas.coords(self._band, left, top, right, bottom)
        width, height = right - left, bottom - top
        text = f"{width} × {height}"
        if self.scale != 1.0:
            physical = to_physical_box(left, top, width, height, self.scale)
            text += f"  （物理 {physical[2]} × {physical[3]}）"
        self._canvas.itemconfigure(self._label, text=text)

    def finish(self, x: int, y: int) -> None:
        """Complete the selection; too-small drags restart instead of closing."""
        if self._start is None:
            return
        left, top, right, bottom = normalise_drag(self._start, (x, y))
        width, height = right - left, bottom - top
        if width < self.min_size or height < self.min_size:
            self._start = None
            self._canvas.coords(self._band, 0, 0, 0, 0)
            self._canvas.itemconfigure(
                self._label, text=f"区域太小（至少 {self.min_size}×{self.min_size}），请重画"
            )
            return
        physical_left, physical_top, physical_width, physical_height = to_physical_box(
            left, top, width, height, self.scale
        )
        self.result = (
            physical_left,
            physical_top,
            physical_left + physical_width,
            physical_top + physical_height,
        )
        self._close()

    def cancel(self) -> None:
        """Abandon the selection (result stays ``None``)."""
        self.result = None
        self._close()

    def _close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:  # pragma: no cover - already gone
            pass
        self.destroy()


def pick_rect(
    root: tk.Misc,
    *,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    min_size: int = MIN_SIZE,
    snapshot: Callable[[tuple[int, int, int, int]], None] | None = None,
) -> tuple[int, int, int, int] | None:
    """Hide ``root``, let the user drag a rectangle, and return it.

    Args:
        root: Picker window (hidden while selecting, restored afterwards).
        timeout_s: Safety net; the overlay closes itself after this long.
        min_size: Smallest accepted drag, in logical pixels.
        snapshot: Called with the rectangle while ``root`` is **still hidden**,
            so whatever the caller captures cannot contain the picker window
            itself (DESIGN.md §15.6). Exceptions propagate to the caller.

    Returns:
        ``(left, top, right, bottom)`` in **physical** pixels, or ``None`` when
        the user cancelled or the overlay timed out.
    """
    root.withdraw()
    try:
        selector = ScreenSelector(root, min_size=min_size)
        root.after(timeout_s * 1000, selector.cancel)
        selector.wait_window()
        result = selector.result
        if result is not None and snapshot is not None:
            snapshot(result)
        return result
    finally:
        root.deiconify()
        root.lift()
