"""ExtensionBrowserDriver 面对"假扩展"的行为（不需要 Chrome）。

假扩展只实现协议、不碰 DOM：它按 ``strategy.value`` 查一张注册表，回答
count / text，并记录收到的 click / input。这样竞态、超时、歧义、能力拒收
都能确定性复现——真机验证留给 ``extension`` marker 的集成用例。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from elementrpa.actions.api import RPA
from elementrpa.core.errors import (
    ActionFailed,
    AssertionFailed,
    ContextGone,
    ContextMismatch,
    LocateTimeout,
    UnsupportedAction,
)
from elementrpa.core.models import BrowserContext, Engine, Expect, Strategy, Target
from elementrpa.core.result import ActionResult
from elementrpa.drivers.extension import ExtensionBrowserDriver
from elementrpa.extension.bridge import Bridge


def _key(value: Any) -> str:
    """Registry key for one strategy value (mirrors the fake's lookup)."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class FakeDom:
    """Scripted content script: registry in, protocol out."""

    def __init__(self) -> None:
        self.elements: dict[str, dict[str, Any]] = {}
        self.clicks: list[str] = []
        self.inputs: list[tuple[str, str, bool]] = []
        self.scrolls: list[dict[str, Any]] = []
        self.tabs: list[dict[str, Any]] = [
            {
                "id": 1,
                "url": "https://erp.example.com/orders",
                "title": "订单列表",
                "active": True,
            },
            {
                "id": 2,
                "url": "https://erp.example.com/login",
                "title": "登录",
                "active": False,
            },
        ]
        self.pinned: int | None = None
        self.opened: list[str] = []
        #: ``pick_element`` 的返回值；``None`` 表示用户按了 Esc / 超时
        self.pick_result: dict[str, Any] | None = None
        self.picks: list[dict[str, Any]] = []
        self.highlights: list[dict[str, Any]] = []

    def register(self, value: Any, **spec: Any) -> None:
        """Register what ``find``/``click``/``read_text`` should report."""
        self.elements[_key(value)] = spec

    def handle(self, cmd: str, args: dict[str, Any]) -> dict[str, Any]:
        if cmd == "info":
            return {"ok": True, "count": 1, "version": "0.3.0"}
        if cmd == "list_tabs":
            return {"ok": True, "count": len(self.tabs), "tabs": self.tabs}
        if cmd == "use_tab":
            self.pinned = int(args["tab_id"])
            return {"ok": True, "count": 1, "text": str(self.pinned)}
        if cmd == "pick_element":
            self.picks.append(args)
            if self.pick_result is None:
                return {"ok": True, "count": 0, "cancelled": True}
            return {"ok": True, "count": 1, "info": self.pick_result}
        if cmd == "highlight":
            self.highlights.append(args)
            return {"ok": True, "count": 1}
        if cmd == "open_tab":
            url = str(args.get("url"))
            self.opened.append(url)
            self.tabs.append({"id": 9, "url": url, "title": "", "active": True})
            return {"ok": True, "count": 1, "text": "9"}

        spec = self.elements.get(_key((args.get("strategy") or {}).get("value")), {})
        count = int(spec.get("count", 0))
        if cmd == "find":
            return {"ok": True, "count": count}
        if cmd == "click":
            if count == 0:
                return {"ok": False, "count": 0, "error": "0 命中"}
            self.clicks.append(_key((args.get("strategy") or {}).get("value")))
            return {"ok": True, "count": count}
        if cmd == "read_text":
            return {"ok": True, "count": count, "text": str(spec.get("text", ""))}
        if cmd == "input":
            self.inputs.append(
                (
                    _key((args.get("strategy") or {}).get("value")),
                    str(args.get("text", "")),
                    bool(args.get("clear", True)),
                )
            )
            return {"ok": True, "count": count, "text": args.get("text")}
        if cmd == "scroll":
            self.scrolls.append(args)
            return {"ok": True, "count": 1}
        if cmd == "wait_for":
            state = args.get("state")
            ok = (state == "appear" and count > 0) or (state == "disappear" and count == 0)
            return {"ok": ok, "count": count, "error": None if ok else "等待超时"}
        return {"ok": False, "error": f"unsupported cmd: {cmd}"}


class _Poller(threading.Thread):
    """Stand-in service worker wired to :class:`FakeDom`."""

    def __init__(self, bridge: Bridge, dom: FakeDom) -> None:
        super().__init__(daemon=True)
        self.bridge = bridge
        self.dom = dom
        self._stop_event = threading.Event()

    def run(self) -> None:
        token = self.bridge.token
        poll_url = f"{self.bridge.base_url}/poll?token={token}"
        result_url = f"{self.bridge.base_url}/result?token={token}"
        while not self._stop_event.is_set():
            try:
                with urllib.request.urlopen(poll_url, timeout=2) as response:
                    command = json.loads(response.read() or b"{}")
            except OSError:
                time.sleep(0.05)
                continue
            if not command.get("id"):
                time.sleep(0.01)
                continue
            result = self.dom.handle(command["cmd"], command.get("args") or {})
            request = urllib.request.Request(
                result_url,
                data=json.dumps({"id": command["id"], "result": result}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                urllib.request.urlopen(request, timeout=2).close()
            except OSError:
                pass
            time.sleep(0.005)

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=2)


@pytest.fixture()
def env() -> Iterator[tuple[ExtensionBrowserDriver, FakeDom]]:
    bridge = Bridge(page_root=None, port=0, token="t0ken").start()
    dom = FakeDom()
    poller = _Poller(bridge, dom)
    poller.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not bridge.status()["extension_connected"]:
        time.sleep(0.02)
    driver = ExtensionBrowserDriver(
        bridge.base_url, "t0ken", autostart=False, default_timeout_ms=1500
    )
    driver.connect()
    try:
        yield driver, dom
    finally:
        driver.close()
        poller.stop()
        bridge.stop()


def _target(
    *strategies: Strategy,
    expect: Expect = Expect.ONE,
    context: BrowserContext | None = None,
    name: str = "示例元素",
) -> Target:
    return Target(
        id="tgt_test",
        name=name,
        kind="browser",
        expect=expect,
        strategies=list(strategies),
        context=context,
    )


# --------------------------------------------------------------- locate


def test_locate_walks_the_chain_and_reports_the_winner(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    dom.register("#login-btn", count=1)
    target = _target(
        Strategy(engine=Engine.ROLE, value={"role": "button", "name": "登录"}),
        Strategy(engine=Engine.CSS, value="#login-btn"),
    )

    handle = driver.locate(target)
    assert handle.engine == "css"
    assert handle.strategy_index == 1
    assert handle.matched == 1
    assert handle.name == "示例元素"


def test_locate_timeout_lists_every_attempt(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, _dom = env
    target = _target(Strategy(engine=Engine.CSS, value="#missing"))

    with pytest.raises(LocateTimeout) as excinfo:
        driver.locate(target, timeout_ms=400)
    assert "#0 css: 0 match" in str(excinfo.value)


def test_count_is_live(env: tuple[ExtensionBrowserDriver, FakeDom]) -> None:
    driver, dom = env
    target = _target(Strategy(engine=Engine.CSS, value="#row"))
    dom.register("#row", count=3)

    handle = driver.locate(target)
    assert handle.matched == 3
    dom.register("#row", count=5)  # 元素数变化后 count() 要重新查
    assert handle.count() == 5


# -------------------------------------------------------------- actions


def test_click_acts_on_first_and_warns_on_ambiguity(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    dom.register("#row", count=3)
    target = _target(Strategy(engine=Engine.CSS, value="#row"))

    result = driver.click(target)
    assert result.transport == "extension"
    assert result.matched == 3
    assert result.warnings and "acting on the first" in result.warnings[0]
    assert dom.clicks == [_key("#row")]


def test_click_refuses_many_expectation(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    dom.register("#row", count=3)
    target = _target(Strategy(engine=Engine.CSS, value="#row"), expect=Expect.MANY)

    with pytest.raises(ActionFailed, match="expect: many"):
        driver.click(target)


def test_input_and_read_round_trip(env: tuple[ExtensionBrowserDriver, FakeDom]) -> None:
    driver, dom = env
    dom.register("#user", count=1, text="初始")
    target = _target(Strategy(engine=Engine.CSS, value="#user"))

    result = driver.input(target, "中文用户", clear=False)
    assert result.transport == "extension"
    assert dom.inputs == [(_key("#user"), "中文用户", False)]
    assert driver.read(target) == "初始"


def test_right_click_is_refused_with_a_hint(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, _dom = env
    target = _target(Strategy(engine=Engine.CSS, value="#x"))

    with pytest.raises(UnsupportedAction) as excinfo:
        driver.click(target, button="right")
    assert "CDP" in str(excinfo.value)


def test_scroll_by_direction_and_into_view(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    dom.register("#bottom", count=1)
    target = _target(Strategy(engine=Engine.CSS, value="#bottom"))

    driver.scroll("down", 300)
    assert dom.scrolls[-1] == {"dx": 0, "dy": 300}
    driver.scroll(target)
    assert "strategy" in dom.scrolls[-1]


# ----------------------------------------------------------- wait/assert


def test_wait_appear_and_disappear(env: tuple[ExtensionBrowserDriver, FakeDom]) -> None:
    driver, dom = env
    target = _target(Strategy(engine=Engine.CSS, value="#toast"))

    dom.register("#toast", count=0)
    driver.wait(target, state="disappear")
    with pytest.raises(AssertionFailed):
        driver.wait(target, state="appear", timeout_ms=300)

    dom.register("#toast", count=1)
    driver.wait(target, state="visible")


def test_wait_stable_is_refused(env: tuple[ExtensionBrowserDriver, FakeDom]) -> None:
    driver, _dom = env
    target = _target(Strategy(engine=Engine.CSS, value="#x"))

    with pytest.raises(UnsupportedAction) as excinfo:
        driver.wait(target, state="stable")
    assert "appear" in str(excinfo.value)


def test_assert_conditions(env: tuple[ExtensionBrowserDriver, FakeDom]) -> None:
    driver, dom = env
    dom.register("#row", count=4)
    target = _target(Strategy(engine=Engine.CSS, value="#row"))

    driver.assert_that(target, "exists")
    driver.assert_that(target, "visible")
    driver.assert_that(target, "count", value=4)
    driver.assert_that(target, "count_at_least", value=3)
    with pytest.raises(AssertionFailed, match="count=4"):
        driver.assert_that(target, "count", value=1, timeout_ms=300)


def test_text_assertions_are_refused(env: tuple[ExtensionBrowserDriver, FakeDom]) -> None:
    driver, _dom = env
    target = _target(Strategy(engine=Engine.CSS, value="#x"))

    with pytest.raises(UnsupportedAction) as excinfo:
        driver.assert_that(target, "text_equals", value="x")
    assert "count/exists" in str(excinfo.value)


# ------------------------------------------------------------- URL guard


def test_url_guard_uses_the_pinned_tab(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    dom.register("#user", count=1)
    target = _target(
        Strategy(engine=Engine.CSS, value="#user"),
        context=BrowserContext(url_pattern="https://erp.example.com/login"),
    )

    with pytest.raises(ContextMismatch):  # 活动页是 orders
        driver.locate(target)

    driver.use_tab(title="登录")  # 固定到 login 后才允许操作
    assert driver.locate(target).matched == 1


def test_url_guard_can_be_disabled(env: tuple[ExtensionBrowserDriver, FakeDom]) -> None:
    driver, dom = env
    dom.register("#user", count=1)
    target = _target(
        Strategy(engine=Engine.CSS, value="#user"),
        context=BrowserContext(
            url_pattern="https://erp.example.com/login", strict_url=False
        ),
    )
    assert driver.locate(target).matched == 1


# ------------------------------------------------------------------- tabs


def test_tabs_and_use_tab(env: tuple[ExtensionBrowserDriver, FakeDom]) -> None:
    driver, dom = env
    tabs = driver.tabs()
    assert [tab["title"] for tab in tabs] == ["订单列表", "登录"]
    assert tabs[0]["active"] is True

    chosen = driver.use_tab(url="login")
    assert chosen["id"] == "2"
    assert dom.pinned == 2

    with pytest.raises(ActionFailed, match="no tab matched"):
        driver.use_tab(title="不存在的页")


def test_goto_opens_and_pins_a_tab(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    driver.goto("https://erp.example.com/new")
    assert dom.opened == ["https://erp.example.com/new"]
    assert driver._active_tab_id == 9


# ------------------------------------------------------- refused features


@pytest.mark.parametrize("method", ["query", "screenshot"])
def test_collection_style_features_are_refused(
    env: tuple[ExtensionBrowserDriver, FakeDom], method: str
) -> None:
    """pick/highlight 已在 PROD-06 实现；集合与元素截图仍然只走 CDP。"""
    driver, _dom = env
    target = _target(Strategy(engine=Engine.CSS, value="#x"))

    with pytest.raises(UnsupportedAction):
        getattr(driver, method)(target)


def test_version_comes_from_the_extension(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, _dom = env
    assert driver.version == "0.3.0"


# ------------------------------------------------------------ facade wiring


def test_facade_defaults_to_cdp_transport(project_root: Path) -> None:
    rpa = RPA(project_root, browser="cdp")
    assert rpa.transport == "cdp"
    assert ActionResult(action="click", target="t", engine="css", strategy_index=0, matched=1, elapsed_ms=1.0).transport == "cdp"


def test_facade_rejects_unknown_mode(project_root: Path) -> None:
    with pytest.raises(ValueError, match="browser must be one of"):
        RPA(project_root, browser="selenium")


def test_facade_extension_mode_resolves_the_extension_driver(
    project_root: Path, env: tuple[ExtensionBrowserDriver, FakeDom]
) -> None:
    driver, _dom = env
    rpa = RPA(
        project_root,
        browser="extension",
        bridge_url=driver.bridge_url,
        bridge_token=driver.token,
    )
    try:
        assert isinstance(rpa.browser, ExtensionBrowserDriver)
        assert rpa.transport == "extension"
    finally:
        rpa.close()


def test_facade_auto_falls_back_to_extension(
    project_root: Path,
    env: tuple[ExtensionBrowserDriver, FakeDom],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    driver, _dom = env
    rpa = RPA(
        project_root,
        browser="auto",
        bridge_url=driver.bridge_url,
        bridge_token=driver.token,
    )
    monkeypatch.setattr(rpa, "_cdp_alive", lambda timeout_s=0.3: False)
    # 本机真开着 Chrome 时 native host 会连上来，测试必须与环境无关
    monkeypatch.setattr(rpa, "_native_driver", lambda probe: None)
    try:
        assert isinstance(rpa.browser, ExtensionBrowserDriver)
        assert rpa.transport == "extension"
        assert any("native" in note for note in rpa.notes)
    finally:
        rpa.close()


def test_facade_auto_reports_all_channels_when_nothing_answers(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rpa = RPA(project_root, browser="auto", bridge_url="http://127.0.0.1:1")
    monkeypatch.setattr(rpa, "_cdp_alive", lambda timeout_s=0.3: False)
    monkeypatch.setattr(rpa, "_native_driver", lambda probe: None)
    with pytest.raises(ContextGone) as excinfo:
        _ = rpa.browser
    message = str(excinfo.value)
    assert "CDP" in message and "HTTP" in message and "native" in message


# ------------------------------------------------ 交互动作跟随活动标签页


def test_follow_active_tab_wins_over_a_pinned_tab(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    """goto 钉住的标签页不能劫持"人正在看的那一页"（实测 bug）。"""
    driver, dom = env
    driver.use_tab(index=0)
    assert dom.pinned == 1

    dom.tabs[0]["active"] = False
    dom.tabs[1]["active"] = True

    chosen = driver.follow_active_tab()
    assert chosen["id"] == "2"
    assert dom.pinned == 2


def test_pick_targets_the_active_tab(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    """pick 会先把目标切到活动标签页，再开始拾取。"""
    driver, dom = env
    driver.use_tab(index=1)
    assert dom.pinned == 2

    dom.tabs[0]["active"] = True
    dom.tabs[1]["active"] = False
    dom.pick_result = {"tag": "button", "id": "ok"}

    info = driver.pick_element(timeout_ms=800)
    assert info == {"tag": "button", "id": "ok"}
    assert dom.pinned == 1, "pick 应该落在活动标签页上，而不是旧钉住的标签页"


def test_follow_active_tab_without_usable_page(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    dom.tabs = [
        {
            "id": 7,
            "url": "chrome://extensions",
            "title": "扩展程序",
            "active": True,
        }
    ]
    with pytest.raises(ActionFailed, match="没有可操作的标签页"):
        driver.follow_active_tab()


def test_driver_without_bridge_and_without_autostart() -> None:
    driver = ExtensionBrowserDriver("http://127.0.0.1:1", "t", autostart=False)
    with pytest.raises(ContextGone, match="扩展桥没有运行"):
        driver.connect()


def test_connect_reuses_an_existing_bridge(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    """``autostart`` must not bind a second port when a bridge already answers."""
    driver, _dom = env
    probe = ExtensionBrowserDriver(driver.bridge_url, driver.token, autostart=True)
    probe.connect()
    try:
        assert probe._owns_bridge is False
    finally:
        probe.close()

# ------------------------------------------------------- picker（PROD-06）

_INFO = {
    "tag": "button",
    "id": "login-btn",
    "classes": "primary",
    "text": "登录",
    "ariaLabel": "",
    "labelText": "",
    "placeholder": "",
    "testId": "",
    "inputType": "",
    "nthOfType": 1,
    "role": "",
    "rect": {"x": 10, "y": 20, "width": 30, "height": 40},
}


def test_pick_returns_the_page_description(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    dom.pick_result = _INFO

    info = driver.pick_element(timeout_ms=1500)
    assert info == _INFO
    assert dom.picks[0]["timeout_ms"] == 1500


def test_pick_cancel_returns_none(env: tuple[ExtensionBrowserDriver, FakeDom]) -> None:
    driver, dom = env
    dom.pick_result = None

    assert driver.pick_element(timeout_ms=1000) is None


def test_highlight_sends_the_rect_and_duration(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    driver.highlight({"left": 5, "top": 6, "width": 7, "height": 8}, duration_ms=1200)
    assert dom.highlights[-1] == {
        "rect": {"left": 5, "top": 6, "width": 7, "height": 8},
        "duration_ms": 1200,
    }


def test_highlight_without_rect_is_a_noop(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, dom = env
    driver.highlight(None)
    assert dom.highlights == []


def test_build_candidates_counts_through_find(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    """候选推导与 CDP 共用 core.candidates，这里只验证"数"由 find 提供。"""
    driver, dom = env
    dom.register("#login-btn", count=1)
    dom.register("登录", count=2)

    candidates = driver.build_candidates(_INFO)
    by_engine = {(item["engine"], str(item["value"])): item["matched"] for item in candidates}

    assert any(engine == "css" and matched == 1 for (engine, _), matched in by_engine.items())
    assert any(engine == "text" and matched == 2 for (engine, _), matched in by_engine.items())
    # 唯一匹配必须排在多匹配前面
    assert candidates[0]["matched"] == 1


def test_build_candidates_skips_unusable_proposals(
    env: tuple[ExtensionBrowserDriver, FakeDom],
) -> None:
    driver, _dom = env
    # 页面里什么都没有：每条候选都 0 匹配，但仍然返回（0 也是信息）
    assert driver.build_candidates({"tag": "div"})
