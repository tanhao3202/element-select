"""Facade routing tests: ``RPA`` dispatches targets by ``kind`` (DESK-02).

The unit tests replace the desktop driver with a recorder, so they run on any
platform and prove that desktop targets never touch the browser driver. The
last test attaches to a real window and is marked ``desktop`` (skipped in CI).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from elementrpa import RPA
from elementrpa.core.errors import UnsupportedAction
from elementrpa.core.models import Engine, Kind, Strategy, Target
from elementrpa.core.result import ActionResult
from elementrpa.drivers.desktop import DesktopDriver

WINDOW = "影刀"


class FakeDesktopDriver:
    """Records every call instead of touching UIA."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.closed = False

    def count(self, target: Target) -> int:
        self.calls.append(("count", target))
        return 2

    def read(self, target: Target, *, timeout_ms: int = 5000) -> str:
        self.calls.append(("read", target))
        return "已读取"

    def click(self, target: Target, *, timeout_ms: int = 5000) -> ActionResult:
        self.calls.append(("click", target))
        return ActionResult(
            action="click",
            target=target.name,
            engine=target.strategies[0].engine.value,
            strategy_index=0,
            matched=1,
            elapsed_ms=1.0,
        )

    def input(self, target: Target, text: str, *, timeout_ms: int = 5000) -> ActionResult:
        self.calls.append(("input", (target, text)))
        return ActionResult(
            action="input",
            target=target.name,
            engine=target.strategies[0].engine.value,
            strategy_index=0,
            matched=1,
            elapsed_ms=1.0,
        )

    def close(self) -> None:
        self.closed = True


def _no_browser(self: RPA) -> Any:
    raise AssertionError("desktop targets must not reach the browser driver")


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeDesktopDriver:
    """Replace the desktop driver factory and poison the browser property."""
    driver = FakeDesktopDriver()
    monkeypatch.setattr(
        DesktopDriver, "for_target", classmethod(lambda cls, target: driver)
    )
    monkeypatch.setattr(RPA, "browser", property(_no_browser))
    return driver


@pytest.fixture()
def rpa(project_root: Path) -> RPA:
    """Session over the real library (no browser connection is opened)."""
    session = RPA(project_root)
    yield session
    session.close()


def _desktop_target(
    strategies: list[Strategy] | None = None, *, window: str = WINDOW
) -> Target:
    return Target(
        id="tgt_900001",
        name="提交按钮",
        kind=Kind.DESKTOP,
        app={"window_title": window},
        strategies=strategies
        or [Strategy(engine=Engine.AUTOMATION_ID, value="Application_Create_Btn")],
    )


# --------------------------------------------------------------------- routing


def test_click_routes_to_desktop_driver(rpa: RPA, fake: FakeDesktopDriver) -> None:
    result = rpa.click(_desktop_target())

    assert [name for name, _ in fake.calls] == ["click"]
    assert result.ok is True
    assert result.engine == "uia_automation_id"


def test_input_routes_to_desktop_driver(rpa: RPA, fake: FakeDesktopDriver) -> None:
    result = rpa.input(_desktop_target(), "SO-2026")

    assert [name for name, _ in fake.calls] == ["input"]
    target, text = fake.calls[0][1]
    assert text == "SO-2026"
    assert target.name == "提交按钮"
    assert result.action == "input"


def test_read_routes_to_desktop_driver(rpa: RPA, fake: FakeDesktopDriver) -> None:
    assert rpa.read(_desktop_target()) == "已读取"
    assert [name for name, _ in fake.calls] == ["read"]


def test_count_routes_to_desktop_driver(rpa: RPA, fake: FakeDesktopDriver) -> None:
    assert rpa.count(_desktop_target()) == 2
    assert [name for name, _ in fake.calls] == ["count"]


def test_params_are_rendered_before_the_desktop_driver_sees_them(
    rpa: RPA, fake: FakeDesktopDriver
) -> None:
    target = _desktop_target(
        [Strategy(engine=Engine.AUTOMATION_ID, value="row-{{order_no}}")]
    )

    rpa.click(target, params={"order_no": "8823"})

    rendered = fake.calls[0][1]
    assert rendered.strategies[0].value == "row-8823", "placeholder must be resolved"
    assert target.strategies[0].value == "row-{{order_no}}", "library record untouched"


def test_driver_is_reused_for_the_same_window(
    rpa: RPA, fake: FakeDesktopDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    created: list[str] = []

    def factory(cls: type, target: Target) -> FakeDesktopDriver:
        created.append(target.app["window_title"])
        return fake

    monkeypatch.setattr(DesktopDriver, "for_target", classmethod(factory))

    rpa.click(_desktop_target())
    rpa.read(_desktop_target())

    assert created == [WINDOW], "same window must reuse one driver (one tree dump)"


def test_driver_is_replaced_when_the_window_changes(
    rpa: RPA, fake: FakeDesktopDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    created: list[str] = []
    replacements: list[FakeDesktopDriver] = []

    def factory(cls: type, target: Target) -> FakeDesktopDriver:
        created.append(target.app["window_title"])
        replacement = fake if not replacements else FakeDesktopDriver()
        replacements.append(replacement)
        return replacement

    monkeypatch.setattr(DesktopDriver, "for_target", classmethod(factory))

    rpa.click(_desktop_target(window="影刀"))
    rpa.click(_desktop_target(window="记事本"))

    assert created == ["影刀", "记事本"]
    assert replacements[1].calls, "the second window must use a fresh driver"
    assert replacements[0].closed is True, "the old window cache must be released"


# -------------------------------------------------------------------- guardrails


def test_desktop_rejects_right_click(rpa: RPA, fake: FakeDesktopDriver) -> None:
    with pytest.raises(UnsupportedAction) as info:
        rpa.click(_desktop_target(), button="right")

    assert "桌面" in str(info.value)
    assert fake.calls == [], "nothing may be clicked when the option is ignored"


def test_desktop_rejects_double_click(rpa: RPA, fake: FakeDesktopDriver) -> None:
    with pytest.raises(UnsupportedAction):
        rpa.click(_desktop_target(), double=True)
    assert fake.calls == []


def test_desktop_rejects_browser_only_actions(
    rpa: RPA, fake: FakeDesktopDriver
) -> None:
    """``query`` stays browser-only; the message lists what desktop *does* support."""
    with pytest.raises(UnsupportedAction) as info:
        rpa.query(_desktop_target())

    assert "query" in str(info.value)
    assert "screenshot / wait / assert_that" in str(info.value)


def test_image_target_rejects_read(rpa: RPA, fake: FakeDesktopDriver) -> None:
    """Pixels have no read semantics, even now that clicking them works."""
    target = Target(
        id="tgt_900002",
        name="保存图标",
        kind=Kind.IMAGE,
        strategies=[Strategy(engine=Engine.TEMPLATE, value={"templates": [{"file": "tpl/a.png"}]})],
    )

    with pytest.raises(UnsupportedAction) as info:
        rpa.read(target)

    assert "图像" in str(info.value)
    assert "count" in str(info.value)


def test_close_releases_the_desktop_driver(
    rpa: RPA, fake: FakeDesktopDriver
) -> None:
    rpa.click(_desktop_target())
    rpa.close()

    assert fake.closed is True


# ---------------------------------------------------------------- real desktop

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32", reason="UIA needs Windows"
)


def test_library_path_string_reaches_the_desktop_driver(
    tmp_path: Path, fake: FakeDesktopDriver
) -> None:
    """A desktop YAML in the library is clickable by reference string.

    This is the "库中桌面元素可 rpa.click(...)" acceptance criterion, verified
    without touching a real window (the driver is faked).
    """
    from elementrpa.library.library import ElementLibrary

    root = tmp_path / "library"
    (root / "desktop" / "poc" / "main").mkdir(parents=True)
    lib = ElementLibrary(root)
    lib.create_target("desktop/poc/main", _desktop_target())

    with RPA(tmp_path) as rpa:
        result = rpa.click("desktop/poc/main/提交按钮")
        assert rpa.read("desktop/poc/main/提交按钮") == "已读取"

    assert result.ok is True
    assert [name for name, _ in fake.calls] == ["click", "read"]
    assert fake.calls[0][1].id == "tgt_900001"


@WINDOWS_ONLY
@pytest.mark.desktop
def test_real_window_read_through_the_facade(project_root: Path) -> None:
    """``rpa.count`` / ``rpa.read`` reach a real window end to end."""
    try:
        driver = DesktopDriver.attach(title=WINDOW)
    except Exception as exc:  # noqa: BLE001 - app not running
        pytest.skip(f"{WINDOW} not available: {exc}")

    nodes, _ = driver.dump()
    editable = [n for n in nodes if n.automation_id]
    driver.close()
    if not editable:
        pytest.skip("窗口里没有带 automation_id 的控件")

    node = editable[0]
    target = Target(
        id="tgt_900003",
        name=node.label,
        kind=Kind.DESKTOP,
        app={"window_title": WINDOW},
        strategies=[Strategy(engine=Engine.AUTOMATION_ID, value=node.automation_id)],
    )

    with RPA(project_root) as rpa:
        assert rpa.count(target) >= 1
        assert isinstance(rpa.read(target), str)
