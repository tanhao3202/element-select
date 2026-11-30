"""Facade: screenshot / wait / assert_that for desktop and image targets.

Flows need a failure screenshot and "wait until it shows up" on every kind, not
just in the browser (DESIGN.md §16.4). Pixels and UIA cannot answer every
condition, so the unsupported ones must fail loudly instead of pretending.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from elementrpa import RPA
from elementrpa.actions import api as api_mod
from elementrpa.core.errors import AssertionFailed, LocateTimeout, UnsupportedAction
from elementrpa.core.models import Engine, Kind, Strategy, Target
from elementrpa.drivers.desktop import DesktopDriver, Rect

RECT = Rect(10, 20, 60, 50)


class FakeScreen:
    """Desktop driver stand-in with a settable match count and rectangle."""

    def __init__(self, *, matched: int = 1) -> None:
        self.matched = matched
        self.calls: list[str] = []

    def count(self, target: Target) -> int:
        self.calls.append("count")
        return self.matched

    def locate_first(self, target: Target) -> Any:
        self.calls.append("locate_first")
        return SimpleNamespace(rect=RECT) if self.matched else None

    def close(self) -> None:
        return None


class FakeShotter:
    """Capture backend stand-in: records the region it was asked to crop."""

    def __init__(self) -> None:
        self.regions: list[Rect | None] = []

    def png_bytes(self, region: Rect | None = None) -> bytes:
        self.regions.append(region)
        return b"PNG"

    def close(self) -> None:
        return None


class FakeImageDriver(FakeScreen):
    """Same surface as the desktop stand-in (locate_first / count / close)."""


def _no_browser(self: RPA) -> Any:
    raise AssertionError("screen targets must not reach the browser driver")


@pytest.fixture()
def shotter(monkeypatch: pytest.MonkeyPatch) -> FakeShotter:
    backend = FakeShotter()
    monkeypatch.setattr(RPA, "_shotter", lambda self: backend)
    return backend


@pytest.fixture()
def screen(monkeypatch: pytest.MonkeyPatch) -> FakeScreen:
    driver = FakeScreen()
    monkeypatch.setattr(
        DesktopDriver, "for_target", classmethod(lambda cls, target: driver)
    )
    monkeypatch.setattr(RPA, "browser", property(_no_browser))
    monkeypatch.setattr(api_mod, "SCREEN_POLL_S", 0.001)
    return driver


@pytest.fixture()
def image(monkeypatch: pytest.MonkeyPatch) -> FakeImageDriver:
    driver = FakeImageDriver()
    monkeypatch.setattr(RPA, "_image", lambda self, target: driver)
    monkeypatch.setattr(RPA, "browser", property(_no_browser))
    monkeypatch.setattr(api_mod, "SCREEN_POLL_S", 0.001)
    return driver


@pytest.fixture()
def rpa(project_root) -> RPA:
    session = RPA(project_root)
    yield session
    session.close()


def _desktop_target() -> Target:
    return Target(
        id="tgt_900010",
        name="提交按钮",
        kind=Kind.DESKTOP,
        app={"window_title": "影刀"},
        strategies=[Strategy(engine=Engine.AUTOMATION_ID, value="btn_submit")],
    )


def _image_target() -> Target:
    return Target(
        id="tgt_900011",
        name="保存图标",
        kind=Kind.IMAGE,
        capture={"rect": [10, 20, 60, 50]},
        strategies=[
            Strategy(
                engine=Engine.TEMPLATE,
                value={"templates": [{"file": "tpl/a.png", "scale": 1.0}]},
            )
        ],
    )


# ------------------------------------------------------------------ screenshot


def test_desktop_screenshot_crops_the_control(rpa: RPA, screen, shotter) -> None:
    assert rpa.screenshot(_desktop_target()) == b"PNG"
    assert shotter.regions == [RECT]


def test_desktop_screenshot_falls_back_to_the_whole_screen(
    rpa: RPA, screen, shotter
) -> None:
    screen.matched = 0
    rpa.screenshot(_desktop_target())
    assert shotter.regions == [None]


def test_image_screenshot_crops_the_matched_rectangle(
    rpa: RPA, image, shotter
) -> None:
    assert rpa.screenshot(_image_target()) == b"PNG"
    assert shotter.regions == [RECT]


# ------------------------------------------------------------------------ wait


def test_wait_appear_returns_when_the_target_is_there(rpa: RPA, screen) -> None:
    rpa.wait(_desktop_target(), timeout_ms=200)
    assert screen.calls == ["count"]


def test_wait_disappear_returns_when_it_is_gone(rpa: RPA, screen) -> None:
    screen.matched = 0
    rpa.wait(_desktop_target(), state="disappear", timeout_ms=200)
    assert screen.calls == ["count"]


def test_wait_times_out_when_it_never_appears(rpa: RPA, screen) -> None:
    screen.matched = 0
    with pytest.raises(LocateTimeout, match="等待 appear 超时"):
        rpa.wait(_desktop_target(), timeout_ms=30)


@pytest.mark.parametrize("state", ["enabled", "stable"])
def test_wait_rejects_states_pixels_cannot_answer(
    rpa: RPA, screen, state: str
) -> None:
    with pytest.raises(UnsupportedAction, match="appear 或 disappear"):
        rpa.wait(_desktop_target(), state=state)
    assert screen.calls == []


def test_image_wait_appear_uses_the_image_driver(rpa: RPA, image) -> None:
    rpa.wait(_image_target(), timeout_ms=200)
    assert image.calls == ["count"]


# ------------------------------------------------------------------ assert_that


def test_assert_count_passes(rpa: RPA, screen) -> None:
    rpa.assert_that(_desktop_target(), "count", value="1", timeout_ms=200)


def test_assert_count_fails_with_the_observed_number(rpa: RPA, screen) -> None:
    screen.matched = 3
    with pytest.raises(AssertionFailed, match="当前匹配 3 个"):
        rpa.assert_that(_desktop_target(), "count", value="1", timeout_ms=30)


def test_assert_not_exists_passes_when_nothing_matches(rpa: RPA, screen) -> None:
    screen.matched = 0
    rpa.assert_that(_desktop_target(), "not_exists", timeout_ms=200)


def test_assert_rejects_text_conditions_on_pixels(rpa: RPA, screen) -> None:
    with pytest.raises(UnsupportedAction, match="text_equals"):
        rpa.assert_that(_desktop_target(), "text_equals", value="x")
    assert screen.calls == []


def test_assert_count_requires_a_numeric_value(rpa: RPA, screen) -> None:
    from elementrpa.core.errors import ActionFailed

    with pytest.raises(ActionFailed, match="必须是整数"):
        rpa.assert_that(_desktop_target(), "count", value="many", timeout_ms=30)


def test_image_assert_exists(rpa: RPA, image) -> None:
    rpa.assert_that(_image_target(), "exists", timeout_ms=200)
    assert image.calls == ["count"]
