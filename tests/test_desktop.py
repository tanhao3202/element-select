"""Desktop driver tests (ROADMAP DESK-01).

Pure-data tests run everywhere; UIA integration tests are Windows-only and
marked ``desktop`` (CI on Linux deselects them).
"""

from __future__ import annotations

import sys

import pytest

from elementrpa.core.errors import DesktopUnavailable, WindowMinimized, WindowNotFound
from elementrpa.drivers.desktop import (
    ControlNode,
    DesktopDriver,
    Rect,
    WindowInfo,
    format_tree,
)

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32", reason="UIA backend is Windows-only"
)


def _attachable_window() -> WindowInfo:
    """First reasonably sized window that is **not** minimized.

    最小化的窗口拿不到控件矩形（驱动会抛 ``WindowMinimized``），而窗口枚举顺序
    取决于当时桌面上的东西——直接取 ``windows[0]`` 会让用例随环境随机失败
    （实测：桌面上有最小化的 GameViewer 时必挂）。这里逐个试挂，都挂不上才 skip。

    Raises:
        pytest.skip: Every candidate window is minimized.
    """
    candidates = DesktopDriver.windows(min_width=200, min_height=200)
    assert candidates, "expected at least one reasonably sized window"
    for window in candidates:
        try:
            with DesktopDriver.attach(handle=window.handle):
                return window
        except WindowMinimized:
            continue
    pytest.skip("所有候选窗口都已最小化，无法 dump")


def _node(**overrides: object) -> ControlNode:
    """Build a ControlNode with sensible defaults for formatting tests."""
    base: dict[str, object] = {
        "depth": 1,
        "index": 0,
        "control_type": "Button",
        "name": "",
        "automation_id": "",
        "class_name": "",
        "rect": None,
        "path": "Window[0]/Button[0]",
        "children_count": 0,
    }
    base.update(overrides)
    return ControlNode(**base)  # type: ignore[arg-type]


def test_rect_geometry_and_inclusive_bounds() -> None:
    """Rect reports size correctly and treats edges as inside."""
    rect = Rect(10, 20, 110, 220)
    assert (rect.width, rect.height) == (100, 200)
    assert rect.contains(10, 20)
    assert rect.contains(110, 220)
    assert not rect.contains(9, 20)
    assert rect.as_tuple() == (10, 20, 110, 220)


def test_window_info_serialisation() -> None:
    """WindowInfo.as_dict exposes hex handle and pixel size."""
    info = WindowInfo(
        handle=0x10,
        pid=42,
        title="影刀",
        class_name="HwndWrapper[ShadowBot.Shell]",
        rect=Rect(0, 0, 100, 50),
    )
    payload = info.as_dict()
    assert payload["handle"] == 16
    assert payload["handle_hex"] == "0x10"
    assert payload["size"] == [100, 50]
    assert payload["title"] == "影刀"


def test_control_label_priority() -> None:
    """Label prefers name, then automation id, then class, then control type."""
    assert _node(name="确定", automation_id="ok").label == "确定"
    assert _node(automation_id="ok").label == "ok"
    assert _node(class_name="Button").label == "Button"
    assert _node(control_type="Edit").label == "Edit"


def test_format_tree_indents_and_shows_automation_id() -> None:
    """Tree rendering indents by depth and annotates automation ids."""
    root = _node(
        depth=0,
        control_type="Window",
        name="影刀",
        path="Window[0]",
        children_count=1,
    )
    child = _node(depth=1, automation_id="OkBtn", path="Window[0]/Button[0]")
    lines = list(format_tree([root, child]))
    assert lines[0].startswith("Window")
    assert lines[1].startswith("  Button")
    assert "#OkBtn" in lines[1]


def test_backend_unavailable_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-Windows platforms fail fast with an actionable error."""
    monkeypatch.setattr("elementrpa.drivers.desktop._IS_WINDOWS", False)
    with pytest.raises(DesktopUnavailable, match="requires Windows"):
        DesktopDriver.windows()


@WINDOWS_ONLY
@pytest.mark.desktop
def test_enumerate_visible_windows() -> None:
    """Real enumeration returns at least one window with a positive handle."""
    windows = DesktopDriver.windows()
    assert windows, "expected at least one visible top-level window"
    assert all(win.handle > 0 for win in windows)
    assert all(win.pid > 0 for win in windows)


@WINDOWS_ONLY
@pytest.mark.desktop
def test_attach_dump_and_paths_are_stable() -> None:
    """Dump yields a rooted tree whose paths are reproducible across runs."""
    target = _attachable_window()

    with DesktopDriver.attach(handle=target.handle) as drv:
        first, elapsed = drv.dump(max_depth=2)
        second, _ = drv.dump(max_depth=2)

    assert first, "dump returned no nodes"
    assert first[0].depth == 0
    assert first[0].path == f"{first[0].control_type}[0]"
    assert [n.path for n in first] == [n.path for n in second]
    assert elapsed < 5.0


@WINDOWS_ONLY
@pytest.mark.desktop
def test_limit_caps_node_count() -> None:
    """--limit stops the walk early."""
    target = _attachable_window()
    with DesktopDriver.attach(handle=target.handle) as drv:
        nodes, _ = drv.dump(max_depth=3, limit=5)
    assert len(nodes) <= 5


@WINDOWS_ONLY
@pytest.mark.desktop
def test_unknown_window_raises() -> None:
    """A title that matches nothing raises WindowNotFound with a hint."""
    with pytest.raises(WindowNotFound, match="desk windows"):
        DesktopDriver.attach(title="__elementrpa_no_such_window__")
