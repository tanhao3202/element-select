"""Integration tests: real Chrome via CDP (skipped when Chrome is not running).

Requires:
    poc/browser_poc/start_chrome_debug.bat  (CDP on 127.0.0.1:9222)
"""

from __future__ import annotations

import urllib.error
import urllib.request
from pathlib import Path

import pytest

from elementrpa import RPA
from elementrpa.core.models import Engine, Strategy, Target

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_PAGE = PROJECT_ROOT / "poc" / "browser_poc" / "test_page.html"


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
    """Fresh RPA session with the PoC test page loaded (state reset)."""
    with RPA(PROJECT_ROOT) as session:
        session.goto(TEST_PAGE.as_uri())
        yield session


def test_click_login_button(rpa: RPA) -> None:
    result = rpa.click("browser/poc/login/登录按钮")
    assert result.engine == "role"
    assert result.strategy_index == 0
    assert result.matched == 1
    assert rpa.read("browser/poc/login/点击次数") == "1"


def test_input_username(rpa: RPA) -> None:
    result = rpa.input("browser/poc/login/用户名输入框", "内核验证")
    assert result.engine == "label"
    assert rpa.read("browser/poc/login/用户名输入框") == "内核验证"


def test_query_many_and_nth(rpa: RPA) -> None:
    buttons = rpa.query("browser/poc/tasks/处理按钮")
    assert buttons.count() == 5
    assert len(buttons.texts()) == 5

    rpa.click(buttons.nth(0))
    assert buttons.count() == 4


def test_strategy_chain_fallback(rpa: RPA) -> None:
    target = Target(
        id="tgt_tmp",
        name="兜底按钮",
        kind="browser",
        strategies=[
            Strategy(engine=Engine.ROLE, value={"role": "button", "name": "不存在的按钮"}),
            Strategy(engine=Engine.CSS, value="#login-btn"),
        ],
    )
    result = rpa.click(target, timeout_ms=3000)
    assert result.engine == "css"
    assert result.strategy_index == 1


def test_iter_mutation_safe(rpa: RPA) -> None:
    """Reverse-order iteration survives destructive clicks (no index drift)."""
    buttons = rpa.query("browser/poc/tasks/处理按钮")
    assert buttons.count() == 5

    for handle in buttons.iter(mutation_safe=True):
        rpa.click(handle)

    assert buttons.count() == 0


def test_enforce_expect_many(rpa: RPA) -> None:
    from elementrpa.core.errors import ActionFailed

    buttons = rpa.query("browser/poc/tasks/处理按钮")
    handle = buttons.nth(0)
    handle.matched = 5  # simulate an un-narrowed handle
    with pytest.raises(ActionFailed):
        rpa.click(handle)


def test_elements_object_api(rpa: RPA) -> None:
    """Object access: rpa.elements.browser.poc.login.登录按钮.click()."""
    login_button = rpa.elements.browser.poc.login.登录按钮
    assert login_button.name == "登录按钮"

    result = login_button.click()
    assert result.matched == 1
    assert rpa.read(rpa.elements.browser.poc.login.点击次数) == "1"

    rpa.el("browser/poc/login/用户名输入框").input("对象调用")
    assert rpa.elements.browser.poc.login.用户名输入框.read() == "对象调用"
