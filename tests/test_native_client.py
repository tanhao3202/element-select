"""``NativeMessagingClient`` + ``browser="native"`` 路由（DESIGN.md §20.2 / §20.5）。

不连真 Chrome、不起真管道：用假 PipeServer 钉住三条语义——

* 没有 host → ``ContextGone``（消息里必须给出装法，否则用户只知道"连不上"）；
* host 在但沉默 → ``BridgeTimeout``（与 HTTP 版同一异常，报告才能按通道归类）；
* 命令进行到一半 host 死了 → ``ContextGone`` 而不是超时（两者的修法完全不同）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("win32file", reason="native messaging 只有 Windows 实现")

from elementrpa.actions.api import RPA
from elementrpa.core.errors import ContextGone
from elementrpa.drivers.extension import ExtensionBrowserDriver
from elementrpa.extension.bridge import BridgeTimeout
from elementrpa.native import client as native_client
from elementrpa.native.pipe import PipeBusy, PipeTimeout


class _FakeServer:
    """Stands in for ``PipeServer``: records calls, scripts failures."""

    def __init__(self, *, connected: bool = True) -> None:
        self._connected = connected
        self.result: dict[str, Any] = {"version": "0.4.0", "name": "elementRPA bridge"}
        self.timeout: BaseException | None = None
        self.drop_on_request = False
        self.requests: list[tuple[str, dict[str, Any] | None, float]] = []
        self.waits: list[float] = []
        self.stopped = False

    @property
    def connected(self) -> bool:
        return self._connected

    def wait_for_client(self, timeout: float = 3.0) -> bool:
        self.waits.append(timeout)
        return self._connected

    def request(
        self,
        cmd: str,
        args: dict[str, Any] | None = None,
        *,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        self.requests.append((cmd, args, timeout))
        if self.drop_on_request:
            self._connected = False
        if self.timeout is not None:
            raise self.timeout
        return self.result

    def stop(self) -> None:
        self.stopped = True


class _FakeClient:
    """Stands in for a transport client (driver-side Protocol)."""

    def __init__(self, *, alive: bool = True) -> None:
        self.alive = alive
        self.sent: list[str] = []
        self.closed = False

    def info(self) -> dict[str, Any]:
        return {"version": "0.4.0", "name": "elementRPA bridge"}

    def is_alive(self) -> bool:
        return self.alive

    def send(
        self,
        cmd: str,
        args: dict[str, Any] | None = None,
        *,
        timeout_ms: int | None = None,
    ) -> dict[str, Any]:
        self.sent.append(cmd)
        return {"ok": True, "count": 1}

    def close(self) -> None:
        self.closed = True


def _client(server: _FakeServer, **kwargs: Any) -> native_client.NativeMessagingClient:
    return native_client.NativeMessagingClient(server=server, **kwargs)


# ------------------------------------------------------------------ transport


def test_send_returns_the_extension_result() -> None:
    server = _FakeServer()
    server.result = {"ok": True, "count": 2}

    result = _client(server).send("find", {"strategy": {}}, timeout_ms=1500)

    assert result == {"ok": True, "count": 2}
    cmd, args, budget = server.requests[0]
    assert cmd == "find"
    assert args == {"strategy": {}}
    assert budget == pytest.approx(1.5)


def test_send_without_a_host_explains_how_to_install() -> None:
    server = _FakeServer(connected=False)

    with pytest.raises(ContextGone) as excinfo:
        _client(server, connect_timeout_s=0.1).send("find")

    message = str(excinfo.value)
    assert "native install" in message
    assert "chrome://extensions" in message
    assert server.requests == []  # never wrote into a dead pipe


def test_silent_host_maps_to_bridge_timeout() -> None:
    server = _FakeServer()
    server.timeout = PipeTimeout("no answer")

    with pytest.raises(BridgeTimeout):
        _client(server).send("find")


def test_host_dying_mid_command_maps_to_context_gone() -> None:
    """Pipe still open but the peer vanished → ChannelGone, not a timeout."""
    server = _FakeServer()
    server.timeout = PipeTimeout("broken pipe")
    server.drop_on_request = True

    with pytest.raises(ContextGone, match="断开"):
        _client(server).send("click")


def test_info_retries_once_after_a_timeout() -> None:
    """超时后 request 已踢掉不可信客户端；info 幂等，自动重试一次。"""
    server = _FakeServer()
    calls = {"n": 0}

    def flaky(
        cmd: str, args: dict[str, Any] | None = None, *, timeout: float = 15.0
    ) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise PipeTimeout("第一次超时")
        return {"ok": True}

    server.request = flaky  # type: ignore[assignment]

    assert _client(server).info() == {"ok": True}
    assert calls["n"] == 2


def test_timeout_message_mentions_the_kick_and_retry() -> None:
    """被踢过客户端时，send 的超时信息必须告诉用户可以直接重试。"""
    server = _FakeServer()
    server.timeout = PipeTimeout("no answer")
    server.kicks = 2  # type: ignore[attr-defined]

    with pytest.raises(BridgeTimeout, match="重试一次"):
        _client(server).send("click")


def test_is_alive_uses_the_short_probe_budget() -> None:
    server = _FakeServer()

    assert _client(server, probe_timeout_s=0.2).is_alive() is True
    assert server.waits[0] == pytest.approx(0.2)


def test_is_alive_is_false_without_a_host() -> None:
    server = _FakeServer(connected=False)

    assert _client(server, probe_timeout_s=0.1).is_alive() is False


def test_pipe_busy_means_another_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    class _BusyServer:
        def __init__(self) -> None:
            pass

        def start(self) -> _BusyServer:
            raise PipeBusy("已被占用")

    monkeypatch.setattr(native_client, "PipeServer", _BusyServer)

    with pytest.raises(ContextGone, match="另一个驱动"):
        native_client.NativeMessagingClient().send("find")


def test_close_leaves_an_injected_server_alone() -> None:
    server = _FakeServer()
    client = _client(server)

    client.close()

    assert server.stopped is False


# --------------------------------------------------------------------- driver


def test_driver_reports_the_native_transport() -> None:
    driver = ExtensionBrowserDriver(
        autostart=False, client=_FakeClient(), transport="native"
    )

    assert driver.transport == "native"


def test_native_driver_without_host_points_at_native_install() -> None:
    driver = ExtensionBrowserDriver(
        autostart=False, client=_FakeClient(alive=False), transport="native"
    )

    with pytest.raises(ContextGone) as excinfo:
        driver.connect()

    message = str(excinfo.value)
    assert "native 通道不可用" in message
    assert "native install" in message


def test_native_transport_reaches_action_results() -> None:
    """``transport`` must be per-instance: the same class serves both channels."""
    http = ExtensionBrowserDriver(autostart=False, client=_FakeClient())
    native = ExtensionBrowserDriver(
        autostart=False, client=_FakeClient(), transport="native"
    )

    assert http.transport == "extension"
    assert native.transport == "native"


def test_facade_native_mode_reports_native(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rpa = RPA(project_root, browser="native")
    driver = ExtensionBrowserDriver(
        autostart=False, client=_FakeClient(), transport="native"
    )
    monkeypatch.setattr(rpa, "_native_driver", lambda probe: driver)
    try:
        assert rpa.browser is driver
        assert rpa.transport == "native"
    finally:
        rpa.close()


def test_facade_native_mode_errors_when_no_host(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rpa = RPA(project_root, browser="native")
    monkeypatch.setattr(rpa, "_native_driver", lambda probe: None)

    with pytest.raises(ContextGone) as excinfo:
        _ = rpa.browser

    assert "native install" in str(excinfo.value)
