"""Local HTTP bridge between the PoC extension and Python (DESIGN.md §18.1).

**仅服务 `run_poc.py` 的协议演练**（端口取 0，随机）：生产路径的桥是
`elementrpa.extension.bridge`（`/poll` `/result` `/page/*` + `/info` + `/command`），
由 `elementrpa bridge serve` 或驱动自启，占 8765。
不要用这个模块长期绑定 8765——它答不出 `/info`，会让驱动把「桥在跑但版本不对」
误诊成「桥没起」（DESIGN §18.7）。

Stdlib only — no websockets, no native messaging, no registry. The extension
service worker polls ``/poll`` for a command and posts the answer to
``/result``; the Python side blocks in :meth:`Bridge.enqueue` until it arrives.

This is the *replaceable* half of the design: PROD-02 swaps it for Native
Messaging without touching the command protocol or the content script.

Example:
    >>> import bridge
    >>> with bridge.Bridge(page_root=Path("poc/browser_poc")) as b:
    ...     b.enqueue("find", {"strategy": {"engine": "css", "value": "#login-btn"}})
    {'ok': True, 'count': 1, 'rect': {...}}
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

#: Extensions allowed to be served to the test page.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
}


class BridgeError(RuntimeError):
    """The extension did not answer in time or the bridge is not running."""


class Bridge:
    """HTTP bridge serving the test page and relaying commands.

    Args:
        page_root: Directory whose files are served under ``/page/``.
        port: Fixed port, or ``0`` to let the OS pick one.
        token: Shared secret for ``/poll`` and ``/result`` (generated if omitted).
    """

    def __init__(
        self, page_root: Path | str, port: int = 0, token: str | None = None
    ) -> None:
        self.page_root = Path(page_root)
        self.token = token or secrets.token_hex(8)
        self._lock = threading.Condition()
        self._queue: list[dict[str, Any]] = []
        self._results: dict[str, dict[str, Any]] = {}
        self._counter = 0
        self._polls = 0
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        self._httpd.bridge = self  # type: ignore[attr-defined]
        self._httpd.daemon_threads = True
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
        """URL of a served page."""
        return f"{self.base_url}/page/{name}"

    def start(self) -> Bridge:
        """Run the HTTP server on a daemon thread."""
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        """Stop the server (idempotent)."""
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    # -------------------------------------------------------------- protocol

    def enqueue(
        self, cmd: str, args: dict[str, Any] | None = None, *, timeout: float = 15.0
    ) -> dict[str, Any]:
        """Queue one command and block until the extension answers.

        Args:
            cmd: One of the primitives (``find`` / ``click`` / ``read_text`` …).
            args: Command arguments (typically ``{"strategy": {...}}``).
            timeout: Seconds to wait for the result.

        Returns:
            The content script's response dictionary.

        Raises:
            BridgeError: No extension answered before ``timeout``.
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
                    raise BridgeError(
                        f"扩展没有在 {timeout:.0f}s 内回应 {cmd!r}"
                        "（检查 Chrome 是否带 --load-extension 启动、页面是否是 localhost）"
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
            self._lock.notify_all()
            return self._queue.pop(0) if self._queue else {}

    def deliver(self, command_id: str, result: dict[str, Any]) -> None:
        """Store a result and wake the waiting caller."""
        with self._lock:
            self._results[command_id] = result
            self._lock.notify_all()

    def serve_file(self, relative: str) -> tuple[bytes, str] | None:
        """Read a page file, refusing anything outside ``page_root``."""
        candidate = (self.page_root / relative.lstrip("/")).resolve()
        try:
            candidate.relative_to(self.page_root.resolve())
        except ValueError:
            return None
        if not candidate.is_file():
            return None
        suffix = candidate.suffix.lower()
        return candidate.read_bytes(), CONTENT_TYPES.get(suffix, "application/octet-stream")


class _Handler(BaseHTTPRequestHandler):
    """Routes: ``/poll``, ``/result``, ``/page/<file>``."""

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

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/poll":
            if not self._authorised(parsed.query):
                self._json({"error": "bad token"}, status=403)
                return
            self._json(self.bridge.take_command())
            return
        if parsed.path.startswith("/page/"):
            served = self.bridge.serve_file(parsed.path[len("/page/") :])
            if served is None:
                self._json({"error": "not found"}, status=404)
                return
            body, content_type = served
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._json({"error": "not found"}, status=404)

    def do_POST(self) -> None:
        # 先把请求体读干净再回包：否则客户端还在写、服务端已关连接，
        # Windows 上会变成 ConnectionAborted（偶发、只在测试里暴露）
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        parsed = urlparse(self.path)
        if parsed.path != "/result" or not self._authorised(parsed.query):
            self._json({"error": "not found"}, status=404)
            return
        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "bad json"}, status=400)
            return
        command_id = str(payload.get("id", ""))
        result = payload.get("result") or {"ok": False, "error": "empty result"}
        self.bridge.deliver(command_id, result)
        self._json({"ok": True})
