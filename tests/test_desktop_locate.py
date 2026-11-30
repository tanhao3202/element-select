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

from elementrpa.core.errors import LocateTimeout, WindowNotFound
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
    """Attach to 影刀, skipping when the app is not open."""
    from elementrpa.drivers.desktop import DesktopDriver

    try:
        return DesktopDriver.attach(title=APP)
    except WindowNotFound:
        pytest.skip(f"目标窗口未打开：{APP}")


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
