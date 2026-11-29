"""Browser driver extras: URL guard, wait/assert, filter, scroll, frames, tabs.

Requires the debugging Chrome (CDP 127.0.0.1:9222); skipped otherwise.
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

import pytest

from elementrpa import RPA
from elementrpa.core.errors import AssertionFailed, ContextMismatch, LocateTimeout
from elementrpa.core.models import BrowserContext, Engine, Expect, Strategy, Target

PROJECT_ROOT = Path(__file__).resolve().parents[1]
POC = PROJECT_ROOT / "poc" / "browser_poc"
TEST_PAGE = POC / "test_page.html"
DYNAMIC_PAGE = POC / "dynamic_page.html"
FRAME_PAGE = POC / "frame_page.html"
VIRTUAL_PAGE = POC / "virtual_list.html"


def _cdp_available() -> bool:
    try:
        urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=1)
        return True
    except OSError:
        return False


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _cdp_available(), reason="Chrome CDP 9222 not running"),
]


@pytest.fixture()
def rpa():
    """Fresh session on the PoC test page."""
    with RPA(PROJECT_ROOT) as session:
        session.goto(TEST_PAGE.as_uri())
        yield session


def _target(
    name: str,
    strategies: list[Strategy],
    *,
    expect: Expect = Expect.ONE,
    context: BrowserContext | None = None,
) -> Target:
    return Target(
        id=f"tgt_adhoc_{name}",
        name=name,
        kind="browser",
        expect=expect,
        strategies=strategies,
        context=context,
    )


ROWS = _target(
    "任务行",
    [Strategy(engine=Engine.CSS, value="#task-list li")],
    expect=Expect.MANY,
)


def test_url_guard_blocks_foreign_page(rpa: RPA) -> None:
    rpa.goto(DYNAMIC_PAGE.as_uri())
    with pytest.raises(ContextMismatch) as info:
        rpa.click("browser/poc/login/登录按钮")
    message = str(info.value)
    assert "test_page" in message
    assert "dynamic_page" in message


def test_url_guard_can_be_disabled(rpa: RPA) -> None:
    rpa.goto(DYNAMIC_PAGE.as_uri())
    relaxed = Target(
        id="tgt_relaxed",
        name="跨页元素",
        kind="browser",
        context=BrowserContext(url_pattern="file://*/test_page.html", strict_url=False),
        strategies=[Strategy(engine=Engine.CSS, value="#login-btn")],
    )
    with pytest.raises(LocateTimeout):
        rpa.click(relaxed, timeout_ms=800)


def test_url_guard_supports_glob(rpa: RPA) -> None:
    guarded = Target(
        id="tgt_glob",
        name="glob 守卫",
        kind="browser",
        context=BrowserContext(url_pattern="file://*test_page.html*"),
        strategies=[Strategy(engine=Engine.CSS, value="#login-btn")],
    )
    assert rpa.click(guarded).matched == 1


def test_wait_appear_and_disappear(rpa: RPA) -> None:
    rpa.wait("browser/poc/login/登录按钮", state="appear", timeout_ms=2000)
    rpa.browser.page.evaluate("() => document.getElementById('login-btn').remove()")
    rpa.wait("browser/poc/login/登录按钮", state="disappear", timeout_ms=2000)


def test_wait_timeout_raises(rpa: RPA) -> None:
    with pytest.raises(AssertionFailed, match="wait state=disabled"):
        rpa.wait("browser/poc/login/登录按钮", state="disabled", timeout_ms=300)


def test_assert_that_conditions(rpa: RPA) -> None:
    rpa.assert_that(ROWS, "count", value=5)
    rpa.assert_that(ROWS, "count_at_least", value=4)
    rpa.assert_that(ROWS, "visible")
    rpa.assert_that("browser/poc/login/点击次数", "text_equals", value="0")
    rpa.assert_that("browser/poc/login/用户名输入框", "enabled")


def test_assert_that_failure(rpa: RPA) -> None:
    with pytest.raises(AssertionFailed, match="count=5"):
        rpa.assert_that(ROWS, "count", value=99, timeout_ms=300)


def test_collection_filter(rpa: RPA) -> None:
    rows = rpa.query(ROWS)
    assert rows.count() == 5
    only_a = rows.filter(has_text="任务 A")
    assert only_a.count() == 1
    assert rows.filter(has_not_text="任务 A").count() == 4


def test_texts_scroll_collect_virtual_list(rpa: RPA) -> None:
    rpa.goto(VIRTUAL_PAGE.as_uri())
    rows = _target(
        "虚拟行",
        [Strategy(engine=Engine.CSS, value=".vrow")],
        expect=Expect.MANY,
    )
    texts = rpa.query(rows).texts(scroll_collect=True)
    assert len(texts) == 60
    assert "Item 01" in texts
    assert "Item 60" in texts


def test_nested_iframe_locator(rpa: RPA) -> None:
    rpa.goto(FRAME_PAGE.as_uri())
    outer = _target(
        "外层帧按钮",
        [Strategy(engine=Engine.CSS, value="#outer-btn")],
        context=BrowserContext(frame_path="#outer"),
    )
    assert rpa.click(outer).matched == 1

    inner_input = _target(
        "内层帧输入",
        [Strategy(engine=Engine.CSS, value="#inner-input")],
        context=BrowserContext(frame_path=["#outer", "#inner"]),
    )
    rpa.input(inner_input, "帧内文本")
    assert rpa.read(inner_input) == "帧内文本"


def test_switch_tab_and_list(rpa: RPA) -> None:
    extra = rpa.browser.context.new_page()
    try:
        extra.goto(DYNAMIC_PAGE.as_uri())
        rpa.switch_tab(url="dynamic_page")
        assert "dynamic_page" in rpa.browser.page.url
        rpa.switch_tab(url="test_page")
        assert "test_page" in rpa.browser.page.url
        assert len(rpa.tabs()) >= 2
    finally:
        extra.close()


def test_reconnect_after_driver_close(rpa: RPA) -> None:
    driver = rpa.browser
    driver.close()
    handle = driver.locate(rpa.lib.get("browser/poc/login/登录按钮"))
    assert handle.matched == 1


def test_screenshot_returns_png(rpa: RPA) -> None:
    png = rpa.screenshot("browser/poc/login/登录按钮")
    assert png.startswith(b"\x89PNG\r\n\x1a\n")


def test_scroll_direction_and_element(rpa: RPA) -> None:
    rpa.scroll("down", 200)
    rpa.scroll("browser/poc/tasks/处理按钮", 120)
    rpa.assert_that("browser/poc/login/登录按钮", "visible")
