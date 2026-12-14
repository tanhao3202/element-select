"""三通道一致性（DESIGN.md §20.6）：同一份元素在两条扩展通道上行为必须相同。

这里比的是 **native 与 extension**——两者共用同一个驱动、同一个 content script，
唯一变量就是传输层。所以任何差异都只可能来自 ``NativeMessagingClient``：
超时怎么归、错误怎么映射、重试快不快。

CDP 通道不在这里：它连 Playwright，不存在"同一份 content script"，属于另一种
一致性问题（同一个库元素在三种定位实现下命中同一节点），由 ``scripts/parity_3way.py``
在真机浏览器上验。

做法：一个脚本化 DOM，前面挂两套传输——

```
            ┌── 真 HTTP 桥 ──── _HttpPoller ──┐
ScriptedDom ┤                                 ├── 同一个 handle(cmd, args)
            └── 真命名管道 ──── _PipeHost ────┘
```
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("win32file", reason="native messaging 只有 Windows 实现")

from elementrpa.core.errors import (
    LocateTimeout,
    UnsupportedAction,
)
from elementrpa.core.models import Engine, Expect, Kind, Strategy, Target
from elementrpa.drivers.extension import ExtensionBrowserDriver
from elementrpa.extension.bridge import Bridge
from elementrpa.native.client import NativeMessagingClient
from elementrpa.native.pipe import PipeClient, PipeServer

#: 一笔"账"，两条通道对它的读数必须字字相同。
BUTTON = {"count": 1, "text": "登录"}
LABEL = {"count": 1, "text": "订单列表"}
ABSENT = {"count": 0}


def _key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class ScriptedDom:
    """Content script 的替身：按 ``strategy.value`` 查表回答。"""

    def __init__(self) -> None:
        self.elements: dict[str, dict[str, Any]] = {}
        self.clicks: list[str] = []

    def register(self, value: Any, **spec: Any) -> None:
        self.elements[_key(value)] = spec

    def handle(self, cmd: str, args: dict[str, Any]) -> dict[str, Any]:
        if cmd == "info":
            return {"ok": True, "count": 1, "version": "0.4.0"}
        if cmd == "open_tab":
            return {"ok": True, "count": 1, "text": "1"}
        if cmd == "use_tab":
            return {"ok": True, "count": 1, "text": str(args.get("tab_id"))}
        if cmd == "list_tabs":
            return {"ok": True, "count": 1, "tabs": [{"id": 1, "url": "https://e.test/", "title": "", "active": True}]}

        spec = self.elements.get(_key((args.get("strategy") or {}).get("value")), {"count": 0})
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
        return {"ok": False, "error": f"unsupported cmd: {cmd}"}


class _HttpPoller(threading.Thread):
    """扮演扩展的 service worker，围着 HTTP 桥轮询。"""

    def __init__(self, bridge: Bridge, dom: ScriptedDom) -> None:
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


class _PipeHost(threading.Thread):
    """扮演 Chrome 拉起的 native host：从管道读帧、交给同一个 dom、写回结果。"""

    def __init__(self, server: PipeServer, dom: ScriptedDom) -> None:
        super().__init__(daemon=True)
        self.server = server
        self.dom = dom
        self._stop_event = threading.Event()
        self.ready = threading.Event()

    def run(self) -> None:
        peer = PipeClient(self.server.base)
        if not peer.connect(deadline_s=10.0, interval_s=0.05):
            return
        self.ready.set()
        try:
            while not self._stop_event.is_set():
                message = peer.read_frame()
                if message is None:
                    break
                result = self.dom.handle(message["cmd"], message.get("args") or {})
                peer.write_frame({"id": message["id"], "result": result})
        finally:
            peer.close()

    def stop(self) -> None:
        self._stop_event.set()


def _pipe_base() -> str:
    return rf"\\.\pipe\elementrpa-parity-{uuid.uuid4().hex[:8]}"


@pytest.fixture()
def channels() -> Iterator[tuple[ExtensionBrowserDriver, ExtensionBrowserDriver, ScriptedDom]]:
    """同一份 DOM 上的两条通道：``(http_driver, native_driver, dom)``。"""
    dom = ScriptedDom()
    dom.register("登录", **BUTTON)
    dom.register("订单列表", **LABEL)
    dom.register("不存在的元素", **ABSENT)

    bridge = Bridge(page_root=None, port=0, token="parity").start()
    poller = _HttpPoller(bridge, dom)
    poller.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not bridge.status()["extension_connected"]:
        time.sleep(0.02)

    http_driver = ExtensionBrowserDriver(bridge.base_url, "parity", autostart=False)
    http_driver.connect()

    server = PipeServer(_pipe_base()).start()
    host = _PipeHost(server, dom)
    host.start()
    assert host.ready.wait(10.0), "假 host 没连上管道"

    native_driver = ExtensionBrowserDriver(
        autostart=False,
        client=NativeMessagingClient(server=server, connect_timeout_s=5.0),
        transport="native",
    )
    native_driver.connect()

    try:
        yield http_driver, native_driver, dom
    finally:
        native_driver.close()
        host.stop()
        server.stop()
        http_driver.close()
        poller.stop()
        bridge.stop()


def _target(
    name: str,
    engine: Engine,
    value: Any,
    *,
    expect: Expect = Expect.ONE,
    extra: Strategy | None = None,
) -> Target:
    strategies = [Strategy(engine=engine, value=value)]
    if extra is not None:
        strategies.insert(0, extra)
    return Target(
        id=f"tgt_{name}",
        name=name,
        kind=Kind.BROWSER,
        expect=expect,
        strategies=strategies,
    )


# ------------------------------------------------------------------ 定位一致


@pytest.mark.parametrize("engine", [Engine.TEXT, Engine.CSS, Engine.ROLE])
def test_locate_reports_the_same_handle_on_both_channels(
    channels: tuple[ExtensionBrowserDriver, ExtensionBrowserDriver, ScriptedDom],
    engine: Engine,
) -> None:
    http_driver, native_driver, _dom = channels
    target = _target("登录按钮", engine, "登录")

    http_handle = http_driver.locate(target, timeout_ms=1500)
    native_handle = native_driver.locate(target, timeout_ms=1500)

    assert (
        http_handle.engine,
        http_handle.strategy_index,
        http_handle.matched,
    ) == (
        native_handle.engine,
        native_handle.strategy_index,
        native_handle.matched,
    )
    assert http_handle.matched == BUTTON["count"]


def test_falling_through_to_the_second_strategy_is_identical(
    channels: tuple[ExtensionBrowserDriver, ExtensionBrowserDriver, ScriptedDom],
) -> None:
    """第一条 0 命中、第二条命中时，两边都要报 ``strategy_index == 1``。"""
    http_driver, native_driver, _dom = channels
    target = _target(
        "登录按钮",
        Engine.TEXT,
        "登录",
        extra=Strategy(engine=Engine.CSS, value=".does-not-exist"),
    )

    http_handle = http_driver.locate(target, timeout_ms=2500)
    native_handle = native_driver.locate(target, timeout_ms=2500)

    assert http_handle.strategy_index == native_handle.strategy_index == 1


def test_absent_target_times_out_the_same_way(
    channels: tuple[ExtensionBrowserDriver, ExtensionBrowserDriver, ScriptedDom],
) -> None:
    http_driver, native_driver, _dom = channels
    target = _target("不存在的元素", Engine.TEXT, "不存在的元素")

    with pytest.raises(LocateTimeout) as http_error:
        http_driver.locate(target, timeout_ms=600)
    with pytest.raises(LocateTimeout) as native_error:
        native_driver.locate(target, timeout_ms=600)

    assert type(http_error.value) is type(native_error.value)


# -------------------------------------------------------------------- 读数一致


def test_read_returns_the_same_text(
    channels: tuple[ExtensionBrowserDriver, ExtensionBrowserDriver, ScriptedDom],
) -> None:
    http_driver, native_driver, _dom = channels
    target = _target("订单标题", Engine.TEXT, "订单列表")

    assert http_driver.read(target) == native_driver.read(target) == LABEL["text"]


def test_click_touches_the_page_exactly_once_per_channel(
    channels: tuple[ExtensionBrowserDriver, ExtensionBrowserDriver, ScriptedDom],
) -> None:
    http_driver, native_driver, dom = channels
    target = _target("登录按钮", Engine.TEXT, "登录")
    before = len(dom.clicks)

    http_result = http_driver.click(target)
    assert len(dom.clicks) == before + 1
    native_result = native_driver.click(target)
    assert len(dom.clicks) == before + 2

    assert http_result.action == native_result.action == "click"
    assert http_result.matched == native_result.matched == BUTTON["count"]
    # 通道必须写进结果：报告里"这一条走的哪条路"靠它
    assert (http_result.transport, native_result.transport) == ("extension", "native")


def test_unsupported_capability_is_refused_by_both(
    channels: tuple[ExtensionBrowserDriver, ExtensionBrowserDriver, ScriptedDom],
) -> None:
    """两条通道共用驱动，能力拒收必须一致（不能一边拒一边静默降级）。"""
    http_driver, native_driver, _dom = channels

    with pytest.raises(UnsupportedAction):
        http_driver.screenshot(_target("登录按钮", Engine.TEXT, "登录"))
    with pytest.raises(UnsupportedAction):
        native_driver.screenshot(_target("登录按钮", Engine.TEXT, "登录"))
