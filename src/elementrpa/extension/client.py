"""HTTP client for the local extension bridge (DESIGN.md §19).

Deliberately thin: it owns *transport* concerns (URL, token, timeouts, error
mapping) and nothing about locating or acting. PROD-02 swaps this class for a
Native Messaging client with the same three methods.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from elementrpa.core.errors import ContextGone
from elementrpa.extension.bridge import DEFAULT_PORT, DEFAULT_TOKEN, BridgeTimeout

DEFAULT_BRIDGE_URL = f"http://127.0.0.1:{DEFAULT_PORT}"

#: Extra sockets timeout on top of the command budget, so a hung socket cannot
#: eat the caller's whole deadline silently.
_SOCKET_SLACK_S = 5.0

_FIX_HINT = (
    "  → 启动桥：`elementrpa bridge serve`（或让驱动自启，browser=\"extension\"）\n"
    "  → Chrome 里加载扩展目录 extension/（正式用应加载 `elementrpa native install`"
    " 部署的安装目录），步骤见 docs/EXTENSION_INSTALL.md\n"
    "  → 桥地址/令牌需与扩展 config.js 一致（默认 127.0.0.1:8765 / dev-poc）"
)

#: 端口被别的 HTTP 服务占着时（`/info` 404）单独说清楚，否则会被当成「桥没起」
_PORT_TAKEN_HINT = (
    "  → 该端口上有服务但不是扩展桥（缺 /info）：可能是旧版 PoC 桥"
    "（poc/browser_ext/bridge.py，只有 /poll /result /page）或别的程序\n"
    "  → 先停掉它，再 `elementrpa bridge serve`；或换端口并同步改扩展 config.js"
)


class ExtensionBridgeClient:
    """Talks to a running bridge over HTTP.

    Args:
        base_url: Bridge base URL (no trailing slash needed).
        token: Shared secret; must equal the bridge's and the extension's.
        default_timeout_s: Command budget used when the caller passes none.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BRIDGE_URL,
        token: str = DEFAULT_TOKEN,
        *,
        default_timeout_s: float = 15.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.default_timeout_s = default_timeout_s

    # ---------------------------------------------------------------- helpers

    def _url(self, path: str) -> str:
        separator = "&" if "?" in path else "?"
        return f"{self.base_url}{path}{separator}token={urllib.parse.quote(self.token)}"

    def _call(
        self, method: str, path: str, payload: dict[str, Any] | None, timeout_s: float
    ) -> tuple[int, dict[str, Any]]:
        """Perform one HTTP call and return ``(status, json)``.

        Raises:
            ContextGone: The bridge is unreachable (never started / stopped).
        """
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(
            self._url(path), data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                return response.status, _decode(response.read())
        except urllib.error.HTTPError as exc:
            # 403 / 503 / 504 still carry a JSON body we want to surface.
            return exc.code, _decode(exc.read())
        except (urllib.error.URLError, OSError) as exc:
            raise ContextGone(
                f"扩展桥连不上：{self.base_url}（{exc}）\n{_FIX_HINT}"
            ) from exc

    # ------------------------------------------------------------------ API

    def info(self) -> dict[str, Any]:
        """Return the bridge status document.

        Raises:
            ContextGone: Unreachable bridge, or a non-200 answer (bad token).
        """
        status, body = self._call("GET", "/info", None, _SOCKET_SLACK_S)
        if status == 404:
            raise ContextGone(
                f"{self.base_url} 上有服务，但它不是扩展桥（/info 404）\n{_PORT_TAKEN_HINT}"
            )
        if status != 200:
            raise ContextGone(
                f"扩展桥 /info 返回 {status}：{body.get('error', body)}\n{_FIX_HINT}"
            )
        return body

    def is_alive(self) -> bool:
        """Return True when a bridge answers ``/info`` with our token."""
        try:
            return bool(self.info().get("ok"))
        except ContextGone:
            return False

    def send(
        self,
        cmd: str,
        args: dict[str, Any] | None = None,
        *,
        timeout_ms: int | None = None,
    ) -> dict[str, Any]:
        """Send one command and return the content script's result.

        Args:
            cmd: Primitive name (``find`` / ``click`` / ``read_text`` …).
            args: Command arguments.
            timeout_ms: Command budget; defaults to ``default_timeout_s``.

        Returns:
            The result dictionary (``ok`` plus command-specific fields).

        Raises:
            ContextGone: Bridge gone, token rejected, or no extension polling.
            BridgeTimeout: The extension accepted the command but never replied.
        """
        budget_s = (
            timeout_ms / 1000 if timeout_ms is not None else self.default_timeout_s
        )
        payload = {
            "cmd": cmd,
            "args": args or {},
            "timeout_ms": max(int(budget_s * 1000), 1),
        }
        status, body = self._call(
            "POST", "/command", payload, budget_s + _SOCKET_SLACK_S
        )
        if status == 200 and body.get("ok"):
            return dict(body.get("result") or {})
        if status == 503:
            raise ContextGone(
                "扩展没有在轮询桥（服务已起，但 Chrome 里没有装/没启用扩展）\n"
                f"{_FIX_HINT}"
            )
        if status == 403:
            raise ContextGone(
                "桥拒绝了令牌（config.js 的 token 与桥不一致）\n" + _FIX_HINT
            )
        if status == 504:
            raise BridgeTimeout(str(body.get("error") or "扩展未回应"))
        if status == 404:
            raise ContextGone(
                f"{self.base_url} 上没有 /command（404）：端口被非扩展桥的服务占着\n"
                f"{_PORT_TAKEN_HINT}"
            )
        raise ContextGone(
            f"桥返回 {status}：{body.get('error', body)}\n{_FIX_HINT}"
        )


def _decode(raw: bytes) -> dict[str, Any]:
    """Decode a JSON body, tolerating junk (returns an error dict)."""
    try:
        payload = json.loads(raw or b"{}")
    except json.JSONDecodeError:
        return {"ok": False, "error": raw[:200].decode("utf-8", "replace")}
    return payload if isinstance(payload, dict) else {"ok": False, "error": "bad payload"}
