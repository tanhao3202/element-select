"""扩展桥协议（不需要 Chrome）：``/info`` / ``/command`` / ``/poll`` + ``/result``。

驱动与扩展之间的契约是"驱动 POST /command 阻塞取结果、SW GET /poll 领取、POST /result 回填"，
这三步任何一步坏了都表现为"命令超时"，所以逐条钉住。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from elementrpa.extension.bridge import Bridge


def _get(url: str, timeout: float = 5.0) -> tuple[int, dict[str, Any]]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def _post(url: str, payload: dict[str, Any], timeout: float = 5.0) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


class _Poller(threading.Thread):
    """Minimal stand-in for the service worker: poll, answer, post."""

    def __init__(self, bridge: Bridge, reply: dict[str, Any] | None = None) -> None:
        super().__init__(daemon=True)
        self.bridge = bridge
        self.reply = reply
        self.seen: list[dict[str, Any]] = []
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
                time.sleep(0.02)
                continue
            self.seen.append(command)
            if self.reply is not None:
                _post(result_url, {"id": command["id"], "result": self.reply})

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=2)



def _wait_connected(bridge: Bridge, timeout_s: float = 3.0) -> None:
    """Block until the fake worker has polled at least once (else /command 503s)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if bridge.status()["extension_connected"]:
            return
        time.sleep(0.02)
    raise AssertionError("fake extension never polled the bridge")


@pytest.fixture()
def bridge() -> Iterator[Bridge]:
    instance = Bridge(page_root=None, port=0, token="t0ken").start()
    try:
        yield instance
    finally:
        instance.stop()


def test_info_requires_token(bridge: Bridge) -> None:
    status, body = _get(f"{bridge.base_url}/info")
    assert status == 403
    assert body["ok"] is False


def test_info_reports_extension_liveness(bridge: Bridge) -> None:
    status, body = _get(f"{bridge.base_url}/info?token=t0ken")
    assert status == 200
    assert body["ok"] is True
    assert body["extension_connected"] is False
    assert body["polls"] == 0

    poller = _Poller(bridge)
    poller.start()
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            _, body = _get(f"{bridge.base_url}/info?token=t0ken")
            if body["extension_connected"]:
                break
            time.sleep(0.05)
        assert body["extension_connected"] is True
        assert body["polls"] > 0
    finally:
        poller.stop()


def test_command_without_extension_is_503(bridge: Bridge) -> None:
    status, body = _post(
        f"{bridge.base_url}/command?token=t0ken", {"cmd": "find", "args": {}}
    )
    assert status == 503
    assert "no extension" in body["error"]


def test_command_round_trip(bridge: Bridge) -> None:
    poller = _Poller(bridge, reply={"ok": True, "count": 1, "text": "pong"})
    poller.start()
    _wait_connected(bridge)
    try:
        status, body = _post(
            f"{bridge.base_url}/command?token=t0ken",
            {"cmd": "ping", "args": {}, "timeout_ms": 3000},
        )
        assert status == 200
        assert body["ok"] is True
        assert body["result"]["text"] == "pong"
        assert poller.seen and poller.seen[0]["cmd"] == "ping"
    finally:
        poller.stop()


def test_command_timeout_is_504(bridge: Bridge) -> None:
    poller = _Poller(bridge, reply=None)  # 领走但不回填，模拟 SW 卡住
    poller.start()
    _wait_connected(bridge)
    try:
        status, body = _post(
            f"{bridge.base_url}/command?token=t0ken",
            {"cmd": "find", "args": {}, "timeout_ms": 200},
        )
        assert status == 504
        assert body["ok"] is False
    finally:
        poller.stop()


def test_command_requires_cmd(bridge: Bridge) -> None:
    poller = _Poller(bridge, reply={"ok": True})
    poller.start()
    _wait_connected(bridge)
    try:
        status, body = _post(f"{bridge.base_url}/command?token=t0ken", {"args": {}})
        assert status == 400
        assert "cmd" in body["error"]
    finally:
        poller.stop()


def test_page_serving_stays_inside_root(tmp_path: Path) -> None:
    pages = tmp_path / "pages"
    pages.mkdir()
    (pages / "ok.html").write_text("<h1>ok</h1>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")
    instance = Bridge(page_root=pages, port=0, token="t0ken").start()
    try:
        with urllib.request.urlopen(
            f"{instance.base_url}/page/ok.html", timeout=5
        ) as response:
            assert response.status == 200
            assert b"<h1>ok</h1>" in response.read()

        # 编码过的上跳路径必须被 serve_file 的 relative_to 拦住
        status, _ = _get(f"{instance.base_url}/page/%2e%2e%2fsecret.txt")
        assert status == 404
    finally:
        instance.stop()


def test_bridge_refuses_to_share_its_port() -> None:
    """端口严格绑定：Windows 的 SO_REUSEADDR 允许双绑，两个桥共存会让请求乱飞。

    实测（2026-12-01）：``HTTPServer.allow_reuse_address = True`` 时第二个
    ``ThreadingHTTPServer`` 能绑同一端口且不报错；改成 ``False`` 才抛 WinError 10048。
    """
    first = Bridge(port=0, token="t").start()
    try:
        with pytest.raises(OSError):
            Bridge(port=first.port, token="t")
    finally:
        first.stop()


class _NotFoundHandler(BaseHTTPRequestHandler):
    """Stand-in for「端口被别的服务占了」：任何 GET 都 404。"""

    def do_GET(self) -> None:
        body = b'{"error": "not found"}'
        self.send_response(404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        return


def test_client_blames_the_port_not_a_missing_bridge_on_info_404() -> None:
    """``/info`` 404 是「端口上有别的服务」，不是「桥没起」——后者会让人白忙一场。"""
    from elementrpa.core.errors import ContextGone
    from elementrpa.extension.client import ExtensionBridgeClient

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _NotFoundHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        client = ExtensionBridgeClient(
            base_url=f"http://127.0.0.1:{httpd.server_address[1]}"
        )
        with pytest.raises(ContextGone) as info:
            client.info()
        message = str(info.value)
        assert "不是扩展桥" in message
        assert "启动桥" not in message
    finally:
        httpd.shutdown()
        httpd.server_close()
