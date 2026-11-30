"""Highlight overlay tests (DESK-04).

Pure geometry runs everywhere; the overlay behaviour (click-through, no focus
stealing) needs a desktop session and is marked ``gui``.
"""

from __future__ import annotations

import sys

import pytest

from elementrpa.picker.highlight import scale_factor, to_logical_box

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32", reason="overlay uses Win32 extended styles"
)


# --------------------------------------------------------------------- scale


def test_scale_factor_reports_dpi_ratio() -> None:
    """125% / 150% scaling shows up as physical/logical > 1."""
    assert scale_factor(1536, 1920) == 1.25
    assert scale_factor(1280, 1920) == 1.5
    assert scale_factor(1920, 1920) == 1.0


def test_scale_factor_falls_back_to_one() -> None:
    """Unknown screen sizes must not distort coordinates."""
    assert scale_factor(0, 1920) == 1.0
    assert scale_factor(1920, 0) == 1.0


def test_to_logical_box_divides_by_scale() -> None:
    """UIA physical pixels → Tk logical coordinates."""
    assert to_logical_box(192, 240, 125, 50, 1.25) == (154, 192, 100, 40)
    assert to_logical_box(192, 240, 125, 50, 1.0) == (192, 240, 125, 50)


def test_to_logical_box_keeps_a_visible_size() -> None:
    """A 1px border at 200% must still be drawable (never 0)."""
    assert to_logical_box(0, 0, 1, 1, 2.0) == (0, 0, 1, 1)


def test_to_logical_box_guards_against_zero_scale() -> None:
    """A broken scale reading degrades to 1:1 instead of dividing by zero."""
    assert to_logical_box(10, 10, 10, 10, 0) == (10, 10, 10, 10)


# ------------------------------------------------------------------- overlay


@WINDOWS_ONLY
@pytest.mark.gui
def test_overlay_is_click_through_and_does_not_steal_focus() -> None:
    """DESK-04 acceptance: verify must not swallow clicks or move focus."""
    tk = pytest.importorskip("tkinter")
    import win32con
    import win32gui

    from elementrpa.picker.highlight import ScreenHighlighter

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    root.withdraw()
    try:
        highlighter = ScreenHighlighter(root)
        focus_before = win32gui.GetForegroundWindow()
        highlighter.highlight(200, 200, 160, 40, duration_ms=5000, physical=False)
        root.update()
        assert len(highlighter.shown_boxes()) == 5, "4 borders + 1 fill"

        overlay_roots = set()
        for window in highlighter._windows:
            hwnd = win32gui.GetAncestor(window.winfo_id(), win32con.GA_ROOT)
            overlay_roots.add(hwnd)
            style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            assert style & win32con.WS_EX_TRANSPARENT, "鼠标必须穿透"
            assert style & win32con.WS_EX_NOACTIVATE, "不得抢焦点"

        assert win32gui.GetForegroundWindow() == focus_before, "验证后焦点必须回到原窗口"
        assert win32gui.GetForegroundWindow() not in overlay_roots

        boxes = highlighter.shown_boxes()
        assert boxes[0] == (200, 200, 160, 3), "边框贴住矩形边缘"

        highlighter.clear()
        assert highlighter.shown_boxes() == []
    finally:
        root.destroy()


@WINDOWS_ONLY
@pytest.mark.gui
def test_highlight_replaces_the_previous_box() -> None:
    """Two quick verifies must not leave the first frame behind."""
    tk = pytest.importorskip("tkinter")
    from elementrpa.picker.highlight import ScreenHighlighter

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    root.withdraw()
    try:
        highlighter = ScreenHighlighter(root)
        highlighter.highlight(10, 10, 100, 20, duration_ms=5000, physical=False)
        root.update()
        highlighter.highlight(300, 300, 80, 30, duration_ms=5000, physical=False)
        root.update()

        boxes = highlighter.shown_boxes()
        assert len(boxes) == 5, "旧框必须被清掉"
        assert boxes[0][:2] == (300, 300)
    finally:
        root.destroy()
