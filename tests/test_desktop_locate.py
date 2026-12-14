"""DESK-02 tests: locate / count / read / click on desktop targets.

These are written **before** the implementation (TDD). They are expected to
fail right now: the UIA engines do not exist yet and ``DesktopDriver`` has no
``locate`` / ``count`` / ``read`` / ``click``. A red run here defines the
contract the implementation has to satisfy.

Target application: 影刀 RPA (WPF). Verified reachable — see
``memory/2026-11-30.md`` for the UIA probe.
"""

from __future__ import annotations

import sys
from collections import Counter

import pytest

from elementrpa.core.errors import (
    ActionFailed,
    DesktopUnavailable,
    LocateTimeout,
    WindowMinimized,
    WindowNotFound,
)
from elementrpa.core.models import Engine, Kind, Strategy, Target

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32", reason="UIA backend is Windows-only"
)

APP = "影刀应用设计器"


def _target(*strategies: Strategy, window: str = APP) -> Target:
    """Build a desktop target bound to one window."""
    return Target(
        id="tgt_desk_1",
        name="新建应用按钮",
        kind=Kind.DESKTOP,
        app={"window_title": window},
        strategies=list(strategies),
    )


def _driver_or_skip():
    """Attach to 影刀, skipping when the app is not open or is minimized."""
    from elementrpa.drivers.desktop import DesktopDriver

    try:
        return DesktopDriver.attach(title=APP)
    except DesktopUnavailable as exc:
        pytest.skip(f"桌面后端不可用：{exc}")
    except WindowNotFound:
        pytest.skip(f"目标窗口未打开：{APP}")
    except WindowMinimized as exc:
        pytest.skip(f"目标窗口已最小化（DESK-02 明确报错）：{exc.title}")


# ------------------------------------------------------------------ 模型层


def test_engine_has_uia_values() -> None:
    """DESK-02 adds five UIA engines following the DESIGN §3 naming."""
    assert Engine.AUTOMATION_ID.value == "uia_automation_id"
    assert Engine.UIA_NAME.value == "uia_name"
    assert Engine.CLASS_NAME.value == "uia_class_name"
    assert Engine.CONTROL_TYPE.value == "uia_control_type"
    assert Engine.UIA_PATH.value == "uia_path"


def test_strategy_accepts_multi_condition_payload() -> None:
    """A dict payload combines conditions (影刀 reuses one automation_id)."""
    strategy = Strategy(
        engine=Engine.AUTOMATION_ID,
        value={"automation_id": "myAppsView", "class_name": "MyApps2View"},
    )
    assert strategy.value["class_name"] == "MyApps2View"


def test_strategy_rejects_empty_uia_value() -> None:
    """UIA engines need a payload, same rule as css / xpath."""
    with pytest.raises(ValueError, match="requires 'value'"):
        Strategy(engine=Engine.AUTOMATION_ID, value=None)


# ------------------------------------------------------------------ 定位层


@WINDOWS_ONLY
@pytest.mark.desktop
def test_locate_by_automation_id() -> None:
    """A unique automation id resolves to a clickable handle with a rect."""
    driver = _driver_or_skip()
    driver.dump()
    counts = Counter(node.automation_id for node in driver.nodes if node.automation_id)
    unique_id = next((aid for aid, count in counts.items() if count == 1), None)
    if unique_id is None:
        pytest.skip("当前界面没有唯一的 automation_id")

    target = _target(Strategy(engine=Engine.AUTOMATION_ID, value=unique_id))

    handle = driver.locate(target, timeout_ms=2000)

    assert handle.info.automation_id == unique_id
    assert handle.rect.width > 0
    assert handle.rect.height > 0


@WINDOWS_ONLY
@pytest.mark.desktop
def test_ambiguous_automation_id_is_reported() -> None:
    """A reused automation id is reported as ambiguous, not silently guessed."""
    driver = _driver_or_skip()
    driver.dump()
    counts = Counter(node.automation_id for node in driver.nodes if node.automation_id)
    reused = next((aid for aid, count in counts.items() if count > 1), None)
    if reused is None:
        pytest.skip("当前界面没有重复的 automation_id")

    target = _target(Strategy(engine=Engine.AUTOMATION_ID, value=reused))

    assert driver.count(target) > 1
    with pytest.raises(LocateTimeout, match="歧义"):
        driver.locate(target, timeout_ms=200)


@WINDOWS_ONLY
@pytest.mark.desktop
def test_count_reports_matches() -> None:
    """count() reports how many controls match, without raising on ambiguity."""
    driver = _driver_or_skip()
    target = _target(Strategy(engine=Engine.CLASS_NAME, value="Button"))

    assert driver.count(target) > 1


@WINDOWS_ONLY
@pytest.mark.desktop
def test_multi_condition_is_logical_and() -> None:
    """dict payload combines conditions with AND (影刀 reuses automation ids)."""
    driver = _driver_or_skip()
    driver.dump()
    candidate = next(
        (
            node
            for node in driver.nodes
            if node.automation_id and node.control_type == "Button"
        ),
        None,
    )
    if candidate is None:
        pytest.skip("当前界面没有带 automation_id 的 Button")

    positive = _target(
        Strategy(
            engine=Engine.AUTOMATION_ID,
            value={"automation_id": candidate.automation_id, "class_name": "Button"},
        )
    )
    negative = _target(
        Strategy(
            engine=Engine.AUTOMATION_ID,
            value={
                "automation_id": candidate.automation_id,
                "class_name": "__no_such_class__",
            },
        )
    )

    assert driver.count(positive) >= 1
    assert driver.count(negative) == 0


@WINDOWS_ONLY
@pytest.mark.desktop
def test_locate_timeout_lists_attempts() -> None:
    """A miss raises LocateTimeout carrying every attempted strategy."""
    driver = _driver_or_skip()
    target = _target(
        Strategy(engine=Engine.AUTOMATION_ID, value="__no_such_control__")
    )

    with pytest.raises(LocateTimeout) as excinfo:
        driver.locate(target, timeout_ms=500)

    assert "uia_automation_id" in str(excinfo.value)


@WINDOWS_ONLY
@pytest.mark.desktop
def test_missing_window_raises() -> None:
    """Binding a target to an absent window fails loudly, not silently."""
    from elementrpa.drivers.desktop import DesktopDriver

    target = _target(
        Strategy(engine=Engine.AUTOMATION_ID, value="whatever"),
        window="__elementrpa_no_such_window__",
    )

    with pytest.raises(WindowNotFound):
        DesktopDriver.for_target(target)


# ------------------------------------------------------------------ 读取层


@WINDOWS_ONLY
@pytest.mark.desktop
def test_read_control_value() -> None:
    """read() returns the value of an Edit control as a string."""
    driver = _driver_or_skip()
    driver.dump()
    if not any(node.control_type == "Edit" for node in driver.nodes):
        pytest.skip("当前界面没有 Edit 控件")

    target = _target(Strategy(engine=Engine.CONTROL_TYPE, value="Edit"))

    assert isinstance(driver.read(target), str)


# ------------------------------------------------------------------ 动作层


@WINDOWS_ONLY
@pytest.mark.desktop
def test_click_reports_action_result() -> None:
    """click() returns an ActionResult (right-panel toggle is reversible)."""
    driver = _driver_or_skip()
    driver.dump()
    if not any(node.automation_id == "RightPanel_Show_Btn" for node in driver.nodes):
        pytest.skip("当前界面没有 RightPanel_Show_Btn")

    target = _target(Strategy(engine=Engine.AUTOMATION_ID, value="RightPanel_Show_Btn"))
    try:
        result = driver.click(target)
    finally:
        try:
            driver.click(target)  # 恢复右面板显示状态
        except Exception:  # noqa: BLE001, S110 - best-effort restore
            pass

    assert result.ok is True
    assert result.engine == "uia_automation_id"
    assert result.matched == 1


# ------------------------------------------------------- 最小化窗口的行为


class _FakeRect:
    """Minimal stand-in for a UIA rectangle."""

    def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
        self.left, self.top, self.right, self.bottom = left, top, right, bottom

    def width(self) -> int:
        return self.right - self.left

    def height(self) -> int:
        return self.bottom - self.top


class _FakeElementInfo:
    """Element info of a fake window wrapper."""

    def __init__(self, rect: _FakeRect) -> None:
        self.rectangle = rect
        self.process_id = 4242
        self.name = "影刀"
        self.class_name = "HwndWrapper"


class _FakeWindow:
    """A window wrapper that can be minimized and restored, without UIA."""

    def __init__(self, *, minimized: bool) -> None:
        self.handle = 1234
        self._minimized = minimized
        self.restored = False
        # Minimized windows report the classic off-screen rectangle.
        rect = _FakeRect(-32000, -32000, -31840, -31972) if minimized else None
        self.element_info = _FakeElementInfo(rect or _FakeRect(0, 0, 800, 600))

    def is_minimized(self) -> bool:
        return self._minimized

    def restore(self) -> None:
        self._minimized = False
        self.restored = True
        self.element_info.rectangle = _FakeRect(0, 0, 800, 600)


def test_minimized_window_raises_instead_of_failing_later() -> None:
    """A minimized window is reported up-front, never silently acted on."""
    from elementrpa.drivers.desktop import DesktopDriver

    window = _FakeWindow(minimized=True)

    with pytest.raises(WindowMinimized) as info:
        DesktopDriver._ready(window, restore=False)

    assert "影刀" in str(info.value)
    assert "restore=True" in str(info.value)
    assert window.restored is False, "the default must not touch the desktop"


def test_minimized_window_is_restored_on_request() -> None:
    """``restore=True`` brings the window back and returns on-screen geometry."""
    from elementrpa.drivers.desktop import DesktopDriver

    window = _FakeWindow(minimized=True)

    info = DesktopDriver._ready(window, restore=True)

    assert window.restored is True
    assert info.rect.left == 0
    assert info.rect.right == 800


def test_normal_window_passes_through_untouched() -> None:
    """A normal window costs no extra UIA round-trip and is not restored."""
    from elementrpa.drivers.desktop import DesktopDriver

    window = _FakeWindow(minimized=False)

    info = DesktopDriver._ready(window, restore=True)

    assert window.restored is False
    assert info.title == "影刀"
    assert info.rect.width == 800


# --------------------------------------------------------- 预览定位（DESK-04）


@WINDOWS_ONLY
@pytest.mark.desktop
def test_locate_first_tolerates_ambiguity() -> None:
    """Highlighting needs *a* control even when the chain matches several."""
    driver = _driver_or_skip()
    nodes, _ = driver.dump()
    counts = Counter(node.automation_id for node in nodes if node.automation_id)
    reused = [aid for aid, count in counts.items() if count > 1]
    if not reused:
        pytest.skip("当前界面没有复用 automation_id 的控件")

    target = _target(Strategy(engine=Engine.AUTOMATION_ID, value=reused[0]))

    handle = driver.locate_first(target)

    assert handle is not None, "歧义时也要能拿到一个控件用于高亮"
    assert handle.node.automation_id == reused[0]
    assert driver.count(target) > 1


def test_desktop_path_engine_still_refuses_match() -> None:
    """uia_path 是结构定位，match 没有模糊语义，保持显式拒收。"""
    from elementrpa.core.errors import UnsupportedAction
    from elementrpa.core.models import MatchMode
    from elementrpa.drivers.desktop import DesktopDriver

    driver = DesktopDriver.__new__(DesktopDriver)  # 拦截发生在任何 I/O 之前

    with pytest.raises(UnsupportedAction, match="uia_path"):
        driver._filter(
            Strategy(engine=Engine.UIA_PATH, value="Window[0]", match=MatchMode.CONTAINS)
        )


def test_desktop_text_engines_honour_match() -> None:
    """uia_* 文本引擎支持 contains / regex / glob（不再静默忽略）。"""
    from elementrpa.core.models import MatchMode
    from elementrpa.drivers.desktop import DesktopDriver, _matches

    class _Info:
        automation_id = ""
        class_name = ""
        control_type = "Button"
        name = "邀请好友"

    class _Wrapper:
        element_info = _Info()

    wrapper = _Wrapper()
    # 单元层先钉住比较语义
    assert _matches(wrapper, {"name": "邀请好友"})
    assert _matches(wrapper, {"name": "邀请"}, MatchMode.CONTAINS)
    assert _matches(wrapper, {"name": "邀.+"}, MatchMode.REGEX)
    assert _matches(wrapper, {"name": "邀请*"}, MatchMode.GLOB)
    assert not _matches(wrapper, {"name": "邀请"}, MatchMode.EXACT)

    # _filter 全链路：contains 真正参与过滤（不再静默忽略）
    driver = DesktopDriver.__new__(DesktopDriver)
    driver.nodes = [object()]
    driver._path_cache = {"Window[0]/Button[0]": wrapper}
    hits = driver._filter(
        Strategy(engine=Engine.UIA_NAME, value="邀请", match=MatchMode.CONTAINS)
    )
    assert [path for path, _ in hits] == ["Window[0]/Button[0]"]


def test_desktop_invalid_regex_is_an_action_failure() -> None:
    """非法 regex 与浏览器同一报错风格（ActionFailed），不能静默或崩溃。"""
    from elementrpa.core.models import MatchMode
    from elementrpa.drivers.desktop import DesktopDriver

    class _Info:
        automation_id = ""
        class_name = ""
        control_type = "Button"
        name = "邀请好友"

    class _Wrapper:
        element_info = _Info()

    driver = DesktopDriver.__new__(DesktopDriver)
    driver.nodes = [object()]
    driver._path_cache = {"Window[0]/Button[0]": _Wrapper()}

    with pytest.raises(ActionFailed, match="invalid regex pattern"):
        driver._filter(
            Strategy(engine=Engine.UIA_NAME, value="([", match=MatchMode.REGEX)
        )


def test_locate_first_propagates_the_path_match_refusal() -> None:
    """locate_first 的"逐策略容忍"不能吞掉拒收类错误（ElementRPAError）。"""
    from elementrpa.core.errors import UnsupportedAction
    from elementrpa.core.models import MatchMode
    from elementrpa.drivers.desktop import DesktopDriver

    driver = DesktopDriver.__new__(DesktopDriver)
    driver.nodes = []
    driver._path_cache = {}
    driver.dump = lambda *args, **kwargs: None  # type: ignore[method-assign]
    target = _target(
        Strategy(engine=Engine.UIA_PATH, value="Window[0]", match=MatchMode.CONTAINS),
        Strategy(engine=Engine.UIA_NAME, value="按钮"),
    )

    with pytest.raises(UnsupportedAction, match="uia_path"):
        driver.locate_first(target)


def test_locate_first_returns_none_when_nothing_matches() -> None:
    """No match is a normal outcome for a preview, not an exception."""
    driver = _driver_or_skip()
    target = _target(Strategy(engine=Engine.AUTOMATION_ID, value="__no_such_id__"))

    assert driver.locate_first(target) is None
