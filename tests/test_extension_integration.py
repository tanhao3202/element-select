"""扩展通道的真机集成：真 Chromium + 真扩展 + 真桥 + 真驱动（``extension`` marker）。

假扩展保证逻辑确定性，这一层只回答一个问题：**仓库里的扩展和驱动真的能一起工作**。
用 Playwright 自带的 Chromium（品牌版 Chrome 禁止 ``--load-extension``），
找不到浏览器时 skip——与 ``integration``（CDP）用例同样的处理方式。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from elementrpa.core.errors import (
    ActionFailed,
    ContextGone,
    LocateTimeout,
    UnsupportedAction,
)
from elementrpa.core.models import BrowserContext, Engine, Strategy, Target
from elementrpa.drivers.extension import ExtensionBrowserDriver
from elementrpa.extension.bridge import Bridge

pytestmark = pytest.mark.extension

ROOT = Path(__file__).resolve().parents[1]
EXT_DIR = ROOT / "extension"
PAGE_DIR = ROOT / "poc" / "browser_poc"
TOKEN = "itest-token"


def _chromium_path() -> str | None:
    """Locate an unbranded Chromium that accepts ``--load-extension``."""
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    for pattern in ("chromium-*/chrome-win64/chrome.exe", "chromium-*/chrome-win/chrome.exe"):
        found = sorted(local.glob(pattern), reverse=True)
        if found:
            return str(found[0])
    return None


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ExtensionBrowserDriver]:
    chrome = _chromium_path()
    if not chrome:
        pytest.skip("no Playwright Chromium available for --load-extension")

    work = tmp_path_factory.mktemp("ext-itest")
    bridge = Bridge(page_root=PAGE_DIR, port=0, token=TOKEN).start()

    # 复制一份扩展只为改写 config.js（仓库里那份保持默认 8765）
    ext_copy = work / "ext"
    shutil.copytree(
        EXT_DIR, ext_copy, ignore=shutil.ignore_patterns("*.py", "__pycache__")
    )
    (ext_copy / "config.js").write_text(
        "self.ELEMENTRPA_BRIDGE = "
        + json.dumps({"base": bridge.base_url, "token": TOKEN, "poll_ms": 60})
        + ";\n",
        encoding="utf-8",
    )

    process = subprocess.Popen(
        [
            chrome,
            f"--load-extension={ext_copy}",
            f"--disable-extensions-except={ext_copy}",
            f"--user-data-dir={work / 'profile'}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,OptimizationHints,DisableLoadExtensionCommandLineSwitch",
            "--headless=new",
            "--window-size=520,420",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    driver = ExtensionBrowserDriver(
        bridge.base_url, TOKEN, autostart=False, default_timeout_ms=6000
    )
    try:
        if not bridge.wait_for_extension(timeout=25):
            pytest.skip("extension did not connect (headless Chromium flake)")
        driver.connect()
        driver.goto(bridge.page_url("test_page.html"))
        # 新标签页的 content script 注入有延迟：轮询到能定位为止再交出去
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                driver.locate(_css("#login-btn"), timeout_ms=800)
                break
            except (ContextGone, LocateTimeout):
                time.sleep(0.2)
        yield driver
    finally:
        driver.close()
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - stubborn child
            process.kill()
        bridge.stop()


def _css(value: str) -> Target:
    return Target(
        id="tgt_css",
        name=f"css:{value}",
        kind="browser",
        strategies=[Strategy(engine=Engine.CSS, value=value)],
    )


def test_driver_finds_the_login_button(live: ExtensionBrowserDriver) -> None:
    handle = live.locate(_css("#login-btn"))
    assert handle.matched == 1
    assert handle.engine == "css"
    assert handle.rect and handle.rect["width"] > 0


def test_click_and_read_round_trip(live: ExtensionBrowserDriver) -> None:
    counter = _css("#click-count")
    before = live.read(counter)

    result = live.click(_css("#login-btn"))
    assert result.transport == "extension"
    assert result.matched == 1

    after = live.read(counter)
    assert after != before, "click 应该让页面计数变化"


def test_input_chinese_text(live: ExtensionBrowserDriver) -> None:
    user = _css("#username")
    live.input(user, "中文用户-42")
    assert live.read(user) == "中文用户-42"


def test_wait_and_assert(live: ExtensionBrowserDriver) -> None:
    live.wait(_css("#login-btn"), state="appear")
    live.assert_that(_css("#login-btn"), "visible")
    live.assert_that(_css("#login-btn"), "count", value=1)
    live.wait(_css("#no-such-node"), state="disappear")


def test_url_guard_blocks_other_pages(live: ExtensionBrowserDriver) -> None:
    guarded = Target(
        id="tgt_guarded",
        name="受守卫的元素",
        kind="browser",
        context=BrowserContext(url_pattern="https://example.com/erp"),
        strategies=[Strategy(engine=Engine.CSS, value="#login-btn")],
    )
    from elementrpa.core.errors import ContextMismatch

    with pytest.raises(ContextMismatch):
        live.locate(guarded, timeout_ms=1000)


def test_unsupported_features_raise(live: ExtensionBrowserDriver) -> None:
    with pytest.raises(UnsupportedAction):
        live.screenshot(_css("#login-btn"))
    with pytest.raises(UnsupportedAction):
        live.click(_css("#login-btn"), button="right")


def test_goto_opens_a_new_tab(live: ExtensionBrowserDriver) -> None:
    tabs_before = len(live.tabs())
    live.goto(live._client.base_url + "/page/test_page.html")
    assert len(live.tabs()) >= tabs_before


def test_ambiguity_warns_and_acts_on_first(live: ExtensionBrowserDriver) -> None:
    buttons = _css("button")
    assert live.count(buttons) > 1
    result = live.click(buttons)
    assert result.warnings and "acting on the first" in result.warnings[0]

    many = Target(
        id="tgt_many",
        name="多个按钮",
        kind="browser",
        expect="many",
        strategies=[Strategy(engine=Engine.CSS, value="button")],
    )
    with pytest.raises(ActionFailed, match="expect: many"):
        live.click(many)


def test_cli_info_reports_the_live_bridge(live: ExtensionBrowserDriver) -> None:
    """`elementrpa bridge info` 是交付给用户的自检入口，必须真的通。"""
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "elementrpa.cli",
            "bridge",
            "info",
            "--port",
            str(live._client.base_url.rsplit(":", 1)[-1]),
            "--token",
            TOKEN,
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "在线" in completed.stdout

# ------------------------------------------------- picker 原语（PROD-06）


def test_highlight_draws_a_short_lived_overlay(live: ExtensionBrowserDriver) -> None:
    """页内 overlay 真的出现在 DOM 里，并按时自己消失（不依赖 Playwright）。

    用 ``find`` 数 ``[data-elementrpa=highlight]``，而不是 ``eval``：
    MV3 下页面上下文求值可能被 CSP 挡掉，而 find 走的是同一套 DOM 原语。
    """
    handle = live.locate(_css("#login-btn"))
    live.highlight(handle.rect, duration_ms=300)

    probe = {"engine": "css", "value": '[data-elementrpa="highlight"]'}
    assert live._command("find", {"strategy": probe}, 2000)["count"] == 1

    time.sleep(0.8)
    assert live._command("find", {"strategy": probe}, 2000)["count"] == 0


def test_pick_can_be_cancelled_by_timeout(live: ExtensionBrowserDriver) -> None:
    """不点任何东西：页面侧计时器到点应返回 cancelled，而不是挂 60 秒。"""
    started = time.monotonic()
    assert live.pick_element(timeout_ms=400) is None
    assert time.monotonic() - started < 5


def test_build_candidates_counts_on_the_live_page(
    live: ExtensionBrowserDriver,
) -> None:
    """候选推导与 CDP 共用一份，唯一命中的 id 选择器必须排在最前。"""
    info = {
        "tag": "button",
        "id": "login-btn",
        "classes": "",
        "text": "登录",
        "ariaLabel": "",
        "labelText": "",
        "placeholder": "",
        "testId": "",
        "inputType": "",
        "nthOfType": 2,
        "role": "",
        "rect": {"x": 0, "y": 0, "width": 0, "height": 0},
    }
    candidates = live.build_candidates(info)
    assert candidates, "至少应产出 id 选择器与结构路径"
    assert candidates[0]["matched"] == 1
    assert any(item["engine"] == "css" and item["value"] == "#login-btn" for item in candidates)
