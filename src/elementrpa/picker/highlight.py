"""On-screen element highlighter using Tkinter overlays (DESIGN.md §10.4).

Draws four thin always-on-top border strips plus one translucent fill over the
target rectangle. Zero third-party dependencies — works for browser elements
(screen coordinates of the page element) and, later, desktop controls.
"""

from __future__ import annotations

import tkinter as tk

HIGHLIGHT_COLOR = "#ff3b30"
BORDER_ALPHA = 0.95
FILL_ALPHA = 0.12
TABLE_COLOR = "#ff9f0a"


def rect_strips(
    x: int, y: int, w: int, h: int, border: int = 3
) -> list[tuple[int, int, int, int]]:
    """Return the four border strips ``(x, y, w, h)`` of a rectangle.

    Args:
        x: Left coordinate.
        y: Top coordinate.
        w: Rectangle width.
        h: Rectangle height.
        border: Border thickness in pixels (clamped to half the size).

    Returns:
        Four rectangles: top, bottom, left, right.
    """
    border = max(1, min(border, max(1, w // 2), max(1, h // 2)))
    return [
        (x, y, w, border),
        (x, y + h - border, w, border),
        (x, y, border, h),
        (x + w - border, y, border, h),
    ]


class ScreenHighlighter:
    """Flashes a temporary highlight box over screen coordinates.

    Args:
        root: Any Tk widget used as the parent of the overlay windows.
    """

    def __init__(self, root: tk.Misc) -> None:
        self._root = root
        self._windows: list[tk.Toplevel] = []

    def highlight(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        *,
        duration_ms: int = 2000,
        border: int = 3,
        fill: bool = True,
        color: str = HIGHLIGHT_COLOR,
    ) -> None:
        """Flash a highlight box at ``(x, y, w, h)`` for ``duration_ms``."""
        self.clear()
        if w <= 0 or h <= 0:
            return

        for sx, sy, sw, sh in rect_strips(int(x), int(y), int(w), int(h), border):
            self._windows.append(
                self._spawn(sx, sy, sw, sh, color, BORDER_ALPHA)
            )

        inset = min(border, max(1, w // 2), max(1, h // 2))
        if fill and w - 2 * inset > 0 and h - 2 * inset > 0:
            self._windows.append(
                self._spawn(
                    x + inset, y + inset, w - 2 * inset, h - 2 * inset, color, FILL_ALPHA
                )
            )

        self._root.after(duration_ms, self.clear)

    def _spawn(
        self, x: int, y: int, w: int, h: int, color: str, alpha: float
    ) -> tk.Toplevel:
        """Create one borderless always-on-top strip window."""
        win = tk.Toplevel(self._root)
        win.overrideredirect(True)
        win.configure(bg=color)
        try:
            win.attributes("-topmost", True)
            win.attributes("-alpha", alpha)
            win.attributes("-toolwindow", True)
        except tk.TclError:  # pragma: no cover - platform specific
            pass
        win.geometry(f"{max(1, w)}x{max(1, h)}+{x}+{y}")
        return win

    def clear(self) -> None:
        """Destroy all overlay windows immediately."""
        for win in self._windows:
            try:
                win.destroy()
            except tk.TclError:  # pragma: no cover - already destroyed
                pass
        self._windows.clear()
