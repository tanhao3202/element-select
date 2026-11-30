"""DESK-03 tests: point → window → control → candidates → library record.

The pure tests run everywhere (they feed fake nodes into the geometry rules).
The last test attaches to a real window and is marked ``desktop``.
"""

from __future__ import annotations

import sys

import pytest

from elementrpa.core.errors import WindowMinimized, WindowNotFound
from elementrpa.core.models import Engine, Kind, Strategy
from elementrpa.drivers.desktop import (
    ControlNode,
    DesktopDriver,
    Rect,
    WindowInfo,
    _criteria,
    _nodes_at,
)
from elementrpa.picker.grab import (
    desktop_app,
    desktop_target,
    interpret_click,
    suggest_desktop_name,
)

APP = "影刀应用设计器"


def _node(
    *,
    depth: int = 1,
    index: int = 0,
    control_type: str = "Button",
    name: str = "",
    automation_id: str = "",
    class_name: str = "",
    rect: Rect | None = None,
    path: str | None = None,
) -> ControlNode:
    """Build a ControlNode with sensible defaults for geometry tests."""
    return ControlNode(
        depth=depth,
        index=index,
        control_type=control_type,
        name=name,
        automation_id=automation_id,
        class_name=class_name,
        rect=rect,
        path=(path if path is not None else f"Window[0]/{control_type}[{index}]"),
        children_count=0,
    )


# ------------------------------------------------------------------ geometry


def test_nodes_at_prefers_the_smallest_containing_rect() -> None:
    """The innermost control wins — that is what "clicked that button" means."""
    window = _node(control_type="Window", rect=Rect(0, 0, 800, 600), path="Window[0]")
    pane = _node(depth=1, control_type="Pane", rect=Rect(10, 10, 400, 300))
    button = _node(depth=2, control_type="Button", rect=Rect(20, 20, 120, 60))
    label = _node(depth=3, control_type="Text", rect=Rect(30, 30, 60, 50))

    hits = _nodes_at([window, pane, button, label], 40, 40)

    assert [n.control_type for n in hits] == ["Text", "Button", "Pane", "Window"]


def test_nodes_at_breaks_ties_by_depth() -> None:
    """Equal rectangles: the deeper node is the more specific one."""
    shallow = _node(depth=1, control_type="Pane", rect=Rect(0, 0, 100, 100))
    deep = _node(depth=4, control_type="Button", rect=Rect(0, 0, 100, 100))

    hits = _nodes_at([shallow, deep], 50, 50)

    assert [n.control_type for n in hits] == ["Button", "Pane"]


def test_nodes_at_ignores_the_point_outside_every_rect() -> None:
    """Clicking blank space yields nothing (the picker then reports it)."""
    window = _node(control_type="Window", rect=Rect(0, 0, 100, 100))

    assert _nodes_at([window], 500, 500) == []


def test_nodes_at_skips_nodes_without_rect() -> None:
    """A node without geometry can never be hit."""
    without = _node(control_type="Pane", rect=None)
    with_rect = _node(control_type="Button", rect=Rect(0, 0, 50, 50))

    assert [n.control_type for n in _nodes_at([without, with_rect], 10, 10)] == ["Button"]


# ------------------------------------------------------------------ criteria


def test_every_uia_engine_accepts_a_dict_value() -> None:
    """DESK-03 extends dict (AND) payloads from automation_id to every engine."""
    strategy = Strategy(
        engine=Engine.CONTROL_TYPE, value={"control_type": "Button", "class_name": "X"}
    )

    assert _criteria(strategy) == {"control_type": "Button", "class_name": "X"}


def test_dict_value_ignores_unknown_keys() -> None:
    """Unknown keys are dropped instead of being passed to pywinauto."""
    strategy = Strategy(
        engine=Engine.UIA_NAME, value={"name": "确定", "bogus": "x", "text": "y"}
    )

    assert _criteria(strategy) == {"name": "确定"}


# ---------------------------------------------------------------- candidates


def _driver_with_counts(counts: dict[str, int], nodes: list[ControlNode]) -> DesktopDriver:
    """A DesktopDriver whose strategy filtering is replaced by fixed counts."""
    driver = DesktopDriver.__new__(DesktopDriver)
    driver.nodes = nodes
    driver._path_cache = {}

    def fake_filter(strategy: Strategy) -> list[object]:
        return [object()] * counts.get(repr(strategy.value), 0)

    driver._filter = fake_filter  # type: ignore[method-assign]
    return driver


def test_build_candidates_ranks_the_unique_automation_id_first() -> None:
    """Unique strategies come first; ambiguous ones sink to the bottom."""
    node = _node(
        control_type="Button",
        name="新建应用",
        automation_id="Application_Create_Btn",
        class_name="Button",
    )
    driver = _driver_with_counts(
        {
            repr("Application_Create_Btn"): 1,
            repr({"automation_id": "Application_Create_Btn", "control_type": "Button"}): 1,
            repr("新建应用"): 0,
            repr({"control_type": "Button", "class_name": "Button"}): 19,
            repr("Button"): 19,
            repr(node.path): 1,
        },
        [node],
    )

    candidates = driver.build_candidates(node)

    assert candidates[0]["engine"] == "uia_automation_id"
    assert candidates[0]["value"] == "Application_Create_Btn"
    assert candidates[0]["matched"] == 1
    # Uniqueness beats engine order: the unique path ranks above "Button" (19).
    engines = [item["engine"] for item in candidates]
    assert "uia_path" in engines
    assert engines.index("uia_path") < engines.index("uia_control_type")
    assert candidates[-1]["matched"] > 1
    assert all("matched" in item and "note" in item for item in candidates)


def test_build_candidates_offers_disambiguation_for_reused_ids() -> None:
    """An id used by 5 controls still yields an id+type combination."""
    node = _node(
        control_type="Button", automation_id="IconStudioButton", class_name="Button"
    )
    driver = _driver_with_counts(
        {
            repr("IconStudioButton"): 5,
            repr({"automation_id": "IconStudioButton", "control_type": "Button"}): 5,
            repr({"control_type": "Button", "class_name": "Button"}): 19,
            repr("Button"): 19,
            repr(node.path): 1,
        },
        [node],
    )

    candidates = driver.build_candidates(node)

    values = [item["value"] for item in candidates]
    assert {"automation_id": "IconStudioButton", "control_type": "Button"} in values
    # The path is unique, so it is not ranked last despite being the fallback.
    assert candidates[0]["engine"] == "uia_path"


def test_build_candidates_returns_empty_for_a_faceless_node() -> None:
    """Nothing identifiable → no candidates rather than useless ones."""
    node = _node(control_type="", name="", automation_id="", class_name="", path="")

    driver = _driver_with_counts({}, [node])

    assert driver.build_candidates(node) == []


# ------------------------------------------------------------- target record


def _window(process_name: str = "ShadowBot.exe") -> WindowInfo:
    return WindowInfo(
        handle=1234,
        pid=8124,
        title="影刀应用设计器 (PC自动化)",
        class_name="HwndWrapper[ShadowBot.Shell]",
        rect=Rect(52, 52, 1492, 964),
        process_name=process_name,
    )


def test_desktop_target_records_window_and_capture() -> None:
    """The YAML shape produced by a desktop grab (DESIGN.md §12.5)."""
    node = _node(
        control_type="Button",
        name="新建应用",
        automation_id="Application_Create_Btn",
        rect=Rect(700, 200, 900, 240),
    )

    target = desktop_target(
        name="新建应用按钮",
        expect="one",
        strategies=[{"engine": "uia_automation_id", "value": "Application_Create_Btn"}],
        window=_window(),
        control=node,
        params=[{"name": "order_no", "example": "8823"}],
    )

    assert target.kind is Kind.DESKTOP
    assert target.expect.value == "one"
    assert target.tags == ["grab"]
    assert target.app == {
        "window_title": "影刀应用设计器 (PC自动化)",
        "process_name": "ShadowBot.exe",
    }
    assert target.context is None, "url_pattern does not apply to desktop"
    assert [p.name for p in target.params] == ["order_no"]
    assert target.capture is not None
    assert target.capture.app_version == "ShadowBot.exe"
    assert "pid 8124" in (target.capture.note or "")
    assert target.capture.captured_at is not None
    assert target.capture.screenshot is None


def test_desktop_app_falls_back_when_process_name_is_unknown() -> None:
    """A denied OpenProcess must not invent a process name."""
    assert desktop_app(_window(process_name="")) == {
        "window_title": "影刀应用设计器 (PC自动化)"
    }


def test_suggest_desktop_name_appends_control_suffix() -> None:
    """``Button`` + name → ``…按钮``, keeping the name readable."""
    assert (
        suggest_desktop_name(_node(control_type="Button", name="新建应用"))
        == "新建应用按钮"
    )
    assert suggest_desktop_name(_node(control_type="Button", name="")) == "Button-0按钮"
    assert suggest_desktop_name(_node(control_type="Edit", name="a/b:c")) == "a-b-c输入框"


# ------------------------------------------------------------ click decision


def test_interpret_click_accepts_a_click_outside_the_hint() -> None:
    assert interpret_click(
        esc=False, clicked=True, cursor=(500, 400), ignore_rect=(0, 0, 300, 80), expired=False
    ) == ("click", (500, 400))


def test_interpret_click_ignores_clicks_on_the_hint_window() -> None:
    """Clicking the countdown itself must not be captured as the target."""
    assert interpret_click(
        esc=False, clicked=True, cursor=(150, 60), ignore_rect=(0, 0, 300, 80), expired=False
    ) == ("wait", None)


def test_interpret_click_prefers_cancel_then_timeout() -> None:
    assert interpret_click(
        esc=True, clicked=True, cursor=(1, 1), ignore_rect=None, expired=True
    ) == ("cancel", None)
    assert interpret_click(
        esc=False, clicked=False, cursor=(1, 1), ignore_rect=None, expired=True
    ) == ("timeout", None)
    assert interpret_click(
        esc=False, clicked=False, cursor=(1, 1), ignore_rect=None, expired=False
    ) == ("wait", None)


# --------------------------------------------------------------- real window

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32", reason="UIA backend is Windows-only"
)


@WINDOWS_ONLY
@pytest.mark.desktop
def test_real_point_resolves_to_a_control_with_candidates() -> None:
    """End-to-end: a screen point inside a real window yields candidates."""
    try:
        driver = DesktopDriver.attach(title=APP)
    except WindowMinimized as exc:
        pytest.skip(f"目标窗口已最小化：{exc.title}")
    except WindowNotFound:
        pytest.skip(f"目标窗口未打开：{APP}")

    nodes, _ = driver.dump()
    anchors = [
        node
        for node in nodes
        if node.rect
        and node.automation_id
        and node.rect.width > 20
        and node.rect.height > 20
    ]
    if not anchors:
        pytest.skip("窗口里没有带 automation_id 的可点控件")

    node = anchors[0]
    assert node.rect is not None
    x = (node.rect.left + node.rect.right) // 2
    y = (node.rect.top + node.rect.bottom) // 2

    try:
        window = DesktopDriver.window_at(x, y)
    except WindowNotFound:
        pytest.skip(f"坐标 ({x}, {y}) 处没有窗口")
    if window.handle != driver.info.handle:
        pytest.skip("目标窗口被其他窗口遮挡，取点会落到别的窗口")

    hit = driver.control_at(x, y)
    assert hit.rect is not None and hit.rect.contains(x, y)

    candidates = driver.build_candidates(hit)
    assert candidates, "至少应生成一条候选"
    assert all("matched" in item for item in candidates)
    # A path is always derivable, so the chain never comes back empty.
    assert any(item["engine"] == "uia_path" for item in candidates)


@WINDOWS_ONLY
@pytest.mark.gui
def test_pick_point_times_out_without_a_click() -> None:
    """The countdown overlay appears, gives up on timeout, and restores the app."""
    tk = pytest.importorskip("tkinter")
    from elementrpa.picker.desk_pick import pick_point

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    root.withdraw()
    try:
        assert pick_point(root, countdown=0, timeout_s=0) is None
        assert root.state() == "normal", "picker window must be restored"
    finally:
        root.destroy()
