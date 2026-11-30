"""On-screen element highlighter using Tkinter overlays (DESIGN.md §10.4).

Draws four thin always-on-top border strips plus one translucent fill over the
target rectangle. Zero third-party dependencies — used by the desktop picker to
show *where* a located control actually is.

Three details matter for a 2-second non-intrusive flash:

* **click-through** — the strips carry ``WS_EX_TRANSPARENT``, so the mouse goes
  to the window underneath instead of hitting our overlay;
* **no focus stealing** — ``WS_EX_NOACTIVATE`` keeps the currently focused
  application active (DESK-04 acceptance);
* **DPI** — UIA reports *physical* pixels while Tk geometry is *logical*, so
  coordinates are divided by the screen scale before drawing (125% / 150%).
"""

from __future__ import annotations

import tkinter as tk

HIGHLIGHT_COLOR = "#ff3b30"
BORDER_ALPHA = 0.95
FILL_ALPHA = 0.12
TABLE_COLOR = "#ff9f0a"

#: Colour for "this is where it was grabbed, and it did not match" (DESIGN §15.6).
MISS_COLOR = "#ff9f0a"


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


def scale_factor(logical_size: int, physical_size: int) -> float:
    """Screen scale as ``physical / logical`` (1.0 when unknown).

    A DPI-unaware process sees a virtualised (logical) screen size from Tk while
    ``EnumDisplaySettings`` reports real pixels; at 125% that ratio is 1.25.
    """
    if logical_size <= 0 or physical_size <= 0:
        return 1.0
    return physical_size / logical_size


def to_logical_box(
    x: int, y: int, w: int, h: int, scale: float
) -> tuple[int, int, int, int]:
    """Convert a physical-pixel box (UIA) to Tk's logical coordinates."""
    if scale <= 0:
        scale = 1.0
    return (
        round(x / scale),
        round(y / scale),
        max(1, round(w / scale)),
        max(1, round(h / scale)),
    )


def to_physical_box(
    x: int, y: int, w: int, h: int, scale: float
) -> tuple[int, int, int, int]:
    """Convert a Tk logical box into physical pixels (``to_logical_box`` inverse).

    Needed when the *user* draws something: the drag happens in Tk's logical
    coordinates while screenshots and clicks live in physical pixels
    (DESIGN.md §15.2).
    """
    if scale <= 0:
        scale = 1.0
    return (
        round(x * scale),
        round(y * scale),
        max(1, round(w * scale)),
        max(1, round(h * scale)),
    )


def screen_scale(root: tk.Misc) -> float:
    """Screen scale for ``root``'s display (``1.0`` when it cannot be measured)."""
    logical = root.winfo_screenwidth()
    physical, _ = _physical_screen_size()
    return scale_factor(logical, physical)


def _physical_screen_size() -> tuple[int, int]:
    """Real screen size in pixels (not virtualised by DPI awareness)."""
    try:
        import win32api
        import win32con

        dev = win32api.EnumDisplaySettings(None, win32con.ENUM_CURRENT_SETTINGS)
        return int(dev.PelsWidth), int(dev.PelsHeight)
    except Exception:  # noqa: BLE001 - best effort, 1.0 fallback
        return (0, 0)


def _click_through(win: tk.Toplevel) -> None:
    """Make an overlay invisible to the mouse and to focus changes."""
    try:
        import win32con
        import win32gui

        win.update_idletasks()
        hwnd = win32gui.GetAncestor(win.winfo_id(), win32con.GA_ROOT)
        if not hwnd:
            return
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        win32gui.SetWindowLong(
            hwnd,
            win32con.GWL_EXSTYLE,
            style
            | win32con.WS_EX_TRANSPARENT
            | win32con.WS_EX_NOACTIVATE
            | win32con.WS_EX_TOOLWINDOW,
        )
    except Exception:  # noqa: BLE001, S110 - older Windows: overlay just stays clickable
        pass


def _place_no_activate(win: tk.Toplevel, x: int, y: int, w: int, h: int) -> None:
    """Position *and* map an overlay without giving it the foreground.

    Both ``geometry()`` and ``deiconify()`` make the window foreground on
    Windows, which would yank focus away from the app being verified.
    ``SetWindowPos`` with ``SWP_NOACTIVATE`` moves and shows it silently.
    """
    try:
        import win32con
        import win32gui

        win.update_idletasks()
        hwnd = win32gui.GetAncestor(win.winfo_id(), win32con.GA_ROOT)
        win32gui.SetWindowPos(
            hwnd,
            win32con.HWND_TOPMOST,
            x,
            y,
            max(1, w),
            max(1, h),
            win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW,
        )
    except Exception:  # noqa: BLE001 - fall back to Tk's own mapping
        win.geometry(f"{max(1, w)}x{max(1, h)}+{x}+{y}")
        win.deiconify()


def _foreground() -> int:
    """Current foreground window handle (0 when unavailable)."""
    try:
        import win32gui

        return int(win32gui.GetForegroundWindow() or 0)
    except Exception:  # noqa: BLE001 - best effort
        return 0


def _restore_foreground(hwnd: int) -> bool:
    """Give the foreground back to ``hwnd`` (returns True when it worked).

    Tk maps a brand-new toplevel as foreground; there is no portable way to
    prevent that first activation. Restoring immediately keeps the window the
    user is working in focused, which is what "does not steal focus" means for
    a 2-second flash.
    """
    if not hwnd:
        return False
    try:
        import win32api
        import win32gui
        import win32process

        if win32gui.GetForegroundWindow() == hwnd:
            return True
        current = win32gui.GetForegroundWindow()
        tid_me = win32api.GetCurrentThreadId()
        threads = {
            win32process.GetWindowThreadProcessId(win)[0]
            for win in (current, hwnd)
            if win
        }
        attached: list[int] = []
        try:
            for tid in threads:
                if tid and tid != tid_me:
                    win32process.AttachThreadInput(tid_me, tid, True)
                    attached.append(tid)
            win32gui.SetForegroundWindow(hwnd)
        finally:
            for tid in attached:
                win32process.AttachThreadInput(tid_me, tid, False)
        return win32gui.GetForegroundWindow() == hwnd
    except Exception:  # noqa: BLE001 - focus stays where Tk put it
        return False


class ScreenHighlighter:
    """Flashes a temporary highlight box over screen coordinates.

    Args:
        root: Any Tk widget used as the parent of the overlay windows.
    """

    def __init__(self, root: tk.Misc) -> None:
        self._root = root
        self._windows: list[tk.Toplevel] = []
        self._job: str | None = None

    def scale(self) -> float:
        """Screen scale (physical / logical) for the current display."""
        try:
            logical = int(self._root.winfo_screenwidth())
        except tk.TclError:  # pragma: no cover - window already destroyed
            return 1.0
        physical, _ = _physical_screen_size()
        return scale_factor(logical, physical)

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
        physical: bool = True,
    ) -> None:
        """Flash a highlight box at ``(x, y, w, h)`` for ``duration_ms``.

        Args:
            x: Left edge.
            y: Top edge.
            w: Width.
            h: Height.
            duration_ms: How long the box stays on screen.
            border: Border thickness in logical pixels.
            fill: Draw a translucent fill inside the border.
            color: Border and fill colour.
            physical: Coordinates come from UIA (physical pixels) and must be
                scaled to Tk's logical space; pass ``False`` for CSS pixels.
        """
        self.clear()
        if w <= 0 or h <= 0:
            return

        if physical:
            x, y, w, h = to_logical_box(int(x), int(y), int(w), int(h), self.scale())
        else:
            x, y, w, h = int(x), int(y), int(w), int(h)

        previous = _foreground()
        for sx, sy, sw, sh in rect_strips(x, y, w, h, border):
            self._windows.append(self._spawn(sx, sy, sw, sh, color, BORDER_ALPHA))

        inset = min(border, max(1, w // 2), max(1, h // 2))
        if fill and w - 2 * inset > 0 and h - 2 * inset > 0:
            self._windows.append(
                self._spawn(
                    x + inset, y + inset, w - 2 * inset, h - 2 * inset, color, FILL_ALPHA
                )
            )

        _restore_foreground(previous)
        self._job = self._root.after(duration_ms, self.clear)

    def _spawn(
        self, x: int, y: int, w: int, h: int, color: str, alpha: float
    ) -> tk.Toplevel:
        """Create one borderless always-on-top, click-through strip window.

        The window is withdrawn while its extended styles are applied and only
        then mapped: an overlay that maps before ``WS_EX_NOACTIVATE`` is set
        still steals the foreground once.
        """
        win = tk.Toplevel(self._root)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=color)
        try:
            win.attributes("-topmost", True)
            win.attributes("-alpha", alpha)
            win.attributes("-toolwindow", True)
        except tk.TclError:  # pragma: no cover - platform specific
            pass
        win.update_idletasks()
        _click_through(win)
        _place_no_activate(win, x, y, w, h)
        return win

    def clear(self) -> None:
        """Destroy all overlay windows immediately."""
        if self._job is not None:
            try:
                self._root.after_cancel(self._job)
            except (tk.TclError, ValueError):  # pragma: no cover - already fired
                pass
            self._job = None
        for win in self._windows:
            try:
                win.destroy()
            except tk.TclError:  # pragma: no cover - already destroyed
                pass
        self._windows.clear()

    def shown_boxes(self) -> list[tuple[int, int, int, int]]:
        """Current overlay rectangles as ``(x, y, w, h)`` (for tests/diagnostics)."""
        boxes: list[tuple[int, int, int, int]] = []
        for win in self._windows:
            try:
                import win32con
                import win32gui

                hwnd = win32gui.GetAncestor(win.winfo_id(), win32con.GA_ROOT)
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                boxes.append((left, top, right - left, bottom - top))
            except Exception:  # noqa: BLE001 - non-Windows / native lookup failed
                try:
                    boxes.append(
                        (
                            win.winfo_x(),
                            win.winfo_y(),
                            win.winfo_width(),
                            win.winfo_height(),
                        )
                    )
                except tk.TclError:  # pragma: no cover
                    continue
        return boxes
