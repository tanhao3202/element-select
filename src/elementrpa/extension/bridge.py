"""Local HTTP bridge between the browser extension and the Python driver.

Protocol (DESIGN.md §19, promoted from the PoC in ``poc/browser_ext/bridge.py``):

===============  ======  =====================================================
Route            Method  Purpose
===============  ======  =====================================================
``/poll``        GET     service worker asks for the next command (long-idle)
``/result``      POST    service worker posts a command result
``/command``     POST    Python enqueues a command and blocks for its result
``/info``        GET     liveness / version probe used by ``connect()``
``/page/<file>`` GET     static pages (test page, demo pages)
===============  ======  =====================================================

Why ``/command`` exists: the PoC ran the bridge in the same process and called
``enqueue()`` directly. The product needs an out-of-process driver, so the
enqueue path had to become an HTTP call as well.

This module is the *replaceable* half: PROD-02 swaps the transport for Native
Messaging without touching the command protocol or the content script.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlparse

#: Content types served under ``/page/``.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
}

#: Bridge protocol version, reported by ``/info``.
BRIDGE_VERSION = 1

#: How long after the last poll the extension still counts as connected.
#: The service worker polls every ~120ms, so 5s tolerates a reclaimed worker
#: waking up again without declaring it gone.
CONNECTED_WINDOW_S = 5.0

#: Default port/token — must match ``extension/config.js``.
DEFAULT_PORT = 8765
DEFAULT_TOKEN = "dev-poc"


class _BridgeServer(ThreadingHTTPServer):
    """HTTP server that refuses to share its port.

    ``HTTPServer`` ships ``allow_reuse_address = True``; on Windows that flag maps
    to ``SO_REUSEADDR``, which lets a *second* bridge bind the same port and the
    two then silently split incoming requests (verified: only ``False`` raises
    WinError 10048). Two bridges on 8765 is exactly how "有桥却连不上" starts.
    """

    allow_reuse_address = False
    daemon_threads = True


class BridgeError(RuntimeError):
    """The extension did not answer in time or the bridge is not running."""


class BridgeTimeout(BridgeError):
    """The command was delivered but no result arrived before the timeout."""


class Bridge:
    """HTTP bridge serving pages and relaying commands to the extension.

    Args:
        page_root: Directory whose files are served under ``/page/``.
        port: Fixed port, or ``0`` to let the OS pick one.
        token: Shared secret for every route except ``/page/``.
    """

    def __init__(
        self, page_root: Path | str | None = None, port: int = 0, token: str | None = None
    ) -> None:
        self.page_root = Path(page_root) if page_root is not None else None
        self.token = token or secrets.token_hex(8)
        self._lock = threading.Condition()
        self._queue: list[dict[str, Any]] = []
        self._results: dict[str, dict[str, Any]] = {}
        self._counter = 0
        self._polls = 0
        self._last_poll = 0.0
        self._httpd = _BridgeServer(("127.0.0.1", port), _Handler)
        self._httpd.bridge = self  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------- lifecycle

    @property
    def port(self) -> int:
        """Actual bound port (useful when ``port=0``)."""
        return int(self._httpd.server_address[1])

    @property
    def base_url(self) -> str:
        """Base URL the extension should poll."""
        return f"http://127.0.0.1:{self.port}"

    def page_url(self, name: str = "test_page.html") -> str:
        """URL of a page served from ``page_root``."""
        return f"{self.base_url}/page/{name}"

    def start(self) -> Bridge:
        """Run the HTTP server on a daemon thread."""
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        """Stop the server (idempotent)."""
        try:
            self._httpd.shutdown()
        finally:
            self._httpd.server_close()

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    # -------------------------------------------------------------- protocol

    def status(self) -> dict[str, Any]:
        """Liveness snapshot for ``/info``."""
        with self._lock:
            age = time.monotonic() - self._last_poll if self._last_poll else None
            return {
                "ok": True,
                "bridge": "elementrpa",
                "version": BRIDGE_VERSION,
                "base_url": self.base_url,
                "polls": self._polls,
                "extension_connected": bool(age is not None and age <= CONNECTED_WINDOW_S),
                "last_poll_age_ms": None if age is None else round(age * 1000, 1),
            }

    def enqueue(
        self, cmd: str, args: dict[str, Any] | None = None, *, timeout: float = 15.0
    ) -> dict[str, Any]:
        """Queue one command and block until the extension answers.

        Args:
            cmd: Primitive name (``find`` / ``click`` / ``read_text`` …).
            args: Command arguments (typically ``{"strategy": {...}}``).
            timeout: Seconds to wait for the result.

        Returns:
            The content script's response dictionary.

        Raises:
            BridgeTimeout: No result before ``timeout``.
        """
        with self._lock:
            self._counter += 1
            command_id = f"c{self._counter}"
            self._queue.append({"id": command_id, "cmd": cmd, "args": args or {}})
            self._lock.notify_all()
            deadline = time.monotonic() + timeout
            while command_id not in self._results:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise BridgeTimeout(
                        f"扩展没有在 {timeout:.1f}s 内回应 {cmd!r}"
                        "（检查扩展是否已加载、chrome://extensions 是否有报错、"
                        "config.js 的端口与令牌是否与驱动一致）"
                    )
                self._lock.wait(remaining)
            return self._results.pop(command_id)

    def wait_for_extension(self, *, timeout: float = 25.0) -> bool:
        """Block until the service worker polls for the first time."""
        with self._lock:
            deadline = time.monotonic() + timeout
            while self._polls == 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._lock.wait(remaining)
            return True

    # ------------------------------------------------------------- internals

    def take_command(self) -> dict[str, Any]:
        """Pop the next command for the extension (``{}`` when idle)."""
        with self._lock:
            self._polls += 1
            self._last_poll = time.monotonic()
            self._lock.notify_all()
            return self._queue.pop(0) if self._queue else {}

    def deliver(self, command_id: str, result: dict[str, Any]) -> None:
        """Store a result and wake the waiting caller."""
        with self._lock:
            self._results[command_id] = result
            self._lock.notify_all()

    def serve_file(self, relative: str) -> tuple[bytes, str] | None:
        """Read a page file, refusing anything outside ``page_root``."""
        if self.page_root is None:
            return None
        root = self.page_root.resolve()
        candidate = (root / relative.lstrip("/")).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return None
        if not candidate.is_file():
            return None
        suffix = candidate.suffix.lower()
        return candidate.read_bytes(), CONTENT_TYPES.get(
            suffix, "application/octet-stream"
        )


class _Handler(BaseHTTPRequestHandler):
    """Routes: ``/poll``, ``/result``, ``/command``, ``/info``, ``/page/<file>``."""

    server: ThreadingHTTPServer

    def log_message(self, *args: Any) -> None:
        return

    @property
    def bridge(self) -> Bridge:
        return self.server.bridge  # type: ignore[attr-defined]

    def _authorised(self, query: str) -> bool:
        for part in query.split("&"):
            name, _, value = part.partition("=")
            if name == "token" and value == self.bridge.token:
                return True
        return False

    def _json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def handle_one_request(self) -> None:
        """Swallow the connection resets Chrome produces on tab close."""
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/info":
            if not self._authorised(parsed.query):
                self._json({"ok": False, "error": "bad token"}, status=403)
                return
            self._json(self.bridge.status())
            return
        if parsed.path == "/poll":
            if not self._authorised(parsed.query):
                self._json({"error": "bad token"}, status=403)
                return
            self._json(self.bridge.take_command())
            return
        if parsed.path.startswith("/page/"):
            served = self.bridge.serve_file(parsed.path[len("/page/"):])
            if served is None:
                self._json({"error": "not found"}, status=404)
                return
            body, content_type = served
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            # 不缓存：改完测试页/演示页立刻生效，否则 Chrome 会给旧版本
            # （实测踩过：加了自动化钩子仍跑旧页面，白查半小时）
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(body)
            return
        self._json({"error": "not found"}, status=404)

    def do_POST(self) -> None:
        # Read the body first: replying before the client finished writing turns
        # into ConnectionAborted on Windows (PoC hit this intermittently).
        raw = self._read_body()
        parsed = urlparse(self.path)
        if not self._authorised(parsed.query):
            self._json({"ok": False, "error": "bad token"}, status=403)
            return
        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self._json({"ok": False, "error": "bad json"}, status=400)
            return

        if parsed.path == "/result":
            command_id = str(payload.get("id", ""))
            result = payload.get("result") or {"ok": False, "error": "empty result"}
            self.bridge.deliver(command_id, result)
            self._json({"ok": True})
            return

        if parsed.path == "/command":
            status = self.bridge.status()
            if not status["extension_connected"]:
                self._json(
                    {
                        "ok": False,
                        "error": "no extension polling",
                        "polls": status["polls"],
                        "last_poll_age_ms": status["last_poll_age_ms"],
                    },
                    status=503,
                )
                return
            cmd = str(payload.get("cmd") or "")
            if not cmd:
                self._json({"ok": False, "error": "cmd is required"}, status=400)
                return
            timeout_s = float(payload.get("timeout_ms") or 15_000) / 1000
            try:
                result = self.bridge.enqueue(cmd, payload.get("args") or {}, timeout=timeout_s)
            except BridgeTimeout as exc:
                self._json({"ok": False, "error": str(exc)}, status=504)
                return
            self._json({"ok": True, "result": result})
            return

        self._json({"error": "not found"}, status=404)
