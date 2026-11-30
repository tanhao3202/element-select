"""Extension bridge transport contract (poc/browser_ext/bridge.py).

No Chrome needed: these tests play both roles — the Python caller and a fake
service worker that polls ``/poll`` and posts to ``/result``. What matters is
that the transport cannot be abused (token, path traversal) and that
``enqueue`` fails loudly when nothing answers.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "poc" / "browser_ext"))

import bridge

PAGE_ROOT = ROOT / "poc" / "browser_poc"


@pytest.fixture()
def server():
    instance = bridge.Bridge(page_root=PAGE_ROOT).start()
    try:
        yield instance
    finally:
        instance.stop()


def _get(url: str, timeout: float = 3.0) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _post(url: str, payload: dict, timeout: float = 3.0) -> int:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_serves_the_test_page(server: bridge.Bridge) -> None:
    status, body = _get(server.page_url("test_page.html"))
    assert status == 200
    assert b"login-btn" in body


def test_blocks_path_traversal(server: bridge.Bridge) -> None:
    status, _ = _get(f"{server.base_url}/page/../run_poc.py")
    assert status == 404


def test_poll_requires_the_token(server: bridge.Bridge) -> None:
    status, _ = _get(f"{server.base_url}/poll")
    assert status == 403

    status, body = _get(f"{server.base_url}/poll?token={server.token}")
    assert status == 200
    assert json.loads(body) == {}  # idle


def test_round_trip_moves_one_command_and_one_result(server: bridge.Bridge) -> None:
    """A worker thread plays the extension: poll, then post the answer."""
    seen: dict[str, object] = {}

    def fake_extension() -> None:
        _status, body = _get(f"{server.base_url}/poll?token={server.token}", timeout=5)
        command = json.loads(body)
        seen["cmd"] = command.get("cmd")
        seen["args"] = command.get("args")
        time.sleep(0.05)
        _post(
            f"{server.base_url}/result?token={server.token}",
            {"id": command["id"], "result": {"ok": True, "count": 1, "id": "login-btn"}},
        )

    worker = threading.Thread(target=fake_extension, daemon=True)
    worker.start()

    result = server.enqueue("find", {"strategy": {"engine": "css", "value": "#login-btn"}})

    assert result == {"ok": True, "count": 1, "id": "login-btn"}
    assert seen["cmd"] == "find"
    assert seen["args"] == {"strategy": {"engine": "css", "value": "#login-btn"}}


def test_enqueue_times_out_loudly(server: bridge.Bridge) -> None:
    with pytest.raises(bridge.BridgeError, match="没有在"):
        server.enqueue("find", {"strategy": {"engine": "css", "value": "#x"}}, timeout=0.3)


def test_wait_for_extension_reports_a_silent_bridge(server: bridge.Bridge) -> None:
    assert server.wait_for_extension(timeout=0.2) is False
    _get(f"{server.base_url}/poll?token={server.token}")
    assert server.wait_for_extension(timeout=1.0) is True


def test_result_requires_the_token(server: bridge.Bridge) -> None:
    status = _post(f"{server.base_url}/result", {"id": "c1", "result": {"ok": True}})
    assert status == 404


def test_commands_are_queued_in_order(server: bridge.Bridge) -> None:
    first = server.take_command()
    assert first == {}
    threading.Thread(
        target=lambda: server.enqueue("ping", {}, timeout=2), daemon=True
    ).start()
    time.sleep(0.1)
    command = server.take_command()
    assert command["cmd"] == "ping"
    assert command["args"] == {}
