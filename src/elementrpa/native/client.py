"""Native-messaging client — the native twin of :class:`ExtensionBridgeClient`.

DESIGN.md §20.2: the driver only knows three methods (``info`` / ``is_alive`` /
``send``), so the transport swap is a one-line change at the call site and the
800-line extension driver is untouched.

The shape of the channel:

```
driver (this process)  ──pipe──▶  host (Chrome spawns it)  ──stdio frames──▶  extension SW
```

Two consequences worth knowing before reading the code:

1. **The driver owns the pipe server.** A host only exists while Chrome has a
   connected port, and the extension re-dials ``connectNative`` after the host
   exits (1.5s, backing off to 30s). So the first command of a fresh process may
   legitimately wait — ``connect_timeout_s`` is that budget, and it is why
   ``auto`` probes with a much shorter one.
2. **Silence is ambiguous.** A ``PipeTimeout`` means either "host died" or "the
   extension is busy". They map to different domain errors (``ContextGone`` vs
   ``BridgeTimeout``, DESIGN §20.7), and the discriminator is whether the pipe
   is still attached.
"""

from __future__ import annotations

from typing import Any, Self

from elementrpa.core.errors import ContextGone
from elementrpa.extension.bridge import BridgeTimeout
from elementrpa.native.pipe import PipeBusy, PipeServer, PipeTimeout

#: Budget for the ``browser="auto"`` probe (DESIGN §20.5: native gets 1000ms).
PROBE_TIMEOUT_S = 1.0

#: How long a *forced* ``browser="native"`` waits for the extension to redial.
#: Matches the bridge's autostart window: the extension may be mid-backoff.
CONNECT_TIMEOUT_S = 25.0

_NO_HOST_HINT = (
    "  → 确认扩展已装并启用：chrome://extensions（elementRPA bridge 0.4.0）\n"
    "  → 注册 host：`elementrpa native install`，然后**重启 Chrome**\n"
    "  → 自检：`elementrpa native info`（应打印「扩展：在线」）"
)


class NativeMessagingClient:
    """Talks to the extension through the native-messaging host.

    Args:
        default_timeout_s: Command budget when the caller passes no ``timeout_ms``.
        connect_timeout_s: How long a command may wait for the host to attach.
        probe_timeout_s: Budget used by :meth:`is_alive` (``auto`` probing).
        server: Pre-built pipe server (tests inject a fake).
    """

    transport = "native"

    def __init__(
        self,
        *,
        default_timeout_s: float = 15.0,
        connect_timeout_s: float = CONNECT_TIMEOUT_S,
        probe_timeout_s: float = PROBE_TIMEOUT_S,
        server: Any | None = None,
    ) -> None:
        self.default_timeout_s = default_timeout_s
        self.connect_timeout_s = connect_timeout_s
        self.probe_timeout_s = probe_timeout_s
        self._server = server
        self._owns_server = server is None

    # ------------------------------------------------------------------ setup

    def _ensure_server(self) -> Any:
        """Start the pipe server on first use (idempotent).

        Raises:
            ContextGone: Another driver process already owns the pipes.
        """
        if self._server is not None:
            return self._server
        try:
            self._server = PipeServer().start()
        except PipeBusy as exc:
            raise ContextGone(
                "native 管道被另一个驱动进程占着（同一时刻只能有一个）\n"
                "  → 关掉正在跑的那个脚本/会话，或改用 browser=\"extension\"\n"
                f"  → 原始错误：{exc}"
            ) from exc
        return self._server

    def close(self) -> None:
        """Release the pipes (never touches the host process itself)."""
        server, self._server = self._server, None
        if server is not None and self._owns_server:
            try:
                server.stop()
            except OSError:  # already closed
                pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -------------------------------------------------------------------- API

    def info(self, *, timeout_s: float | None = None) -> dict[str, Any]:
        """Ask the extension for its ``info`` document.

        Args:
            timeout_s: Override the budget (``is_alive`` passes the short probe).

        Returns:
            The extension's info dictionary (``version`` / ``name`` / …).

        Raises:
            ContextGone: No host attached within the connect budget.
            BridgeTimeout: Host attached but the extension never answered.
        """
        budget = self.default_timeout_s if timeout_s is None else timeout_s
        server = self._ensure_server()
        connect_budget = min(budget, self.connect_timeout_s)
        if not server.wait_for_client(timeout=connect_budget):
            raise ContextGone(f"native host 没有连上（{budget:.1f}s 内无连接）\n{_NO_HOST_HINT}")
        try:
            return server.request("info", timeout=budget)
        except PipeTimeout as first:
            # info 是幂等命令：超时后 request 已断开不可信客户端（陈旧 host
            # 自愈路径），等新 host 连上再试一次，用户不必手动重跑。
            if not server.wait_for_client(timeout=connect_budget):
                raise self._map_timeout(first) from first
            try:
                return server.request("info", timeout=budget)
            except PipeTimeout as second:
                raise self._map_timeout(second) from second

    def is_alive(self) -> bool:
        """True when a host answers ``info`` within the probe budget."""
        try:
            return bool(self.info(timeout_s=self.probe_timeout_s))
        except (ContextGone, BridgeTimeout):
            return False

    def send(
        self,
        cmd: str,
        args: dict[str, Any] | None = None,
        *,
        timeout_ms: int | None = None,
    ) -> dict[str, Any]:
        """Send one primitive and return the extension's result.

        Args:
            cmd: Primitive name (``find`` / ``click`` / ``read_text`` …).
            args: Command arguments.
            timeout_ms: Command budget; defaults to ``default_timeout_s``.

        Returns:
            The result dictionary produced by the content script.

        Raises:
            ContextGone: Host never attached, or it went away mid-command.
            BridgeTimeout: Host attached but the extension stayed silent.
        """
        budget_s = timeout_ms / 1000 if timeout_ms is not None else self.default_timeout_s
        server = self._ensure_server()
        if not server.connected and not server.wait_for_client(self.connect_timeout_s):
            raise ContextGone(f"native host 未连接（等 {self.connect_timeout_s:.0f}s）\n{_NO_HOST_HINT}")
        try:
            return server.request(cmd, args or {}, timeout=budget_s)
        except PipeTimeout as exc:
            raise self._map_timeout(exc) from exc

    # -------------------------------------------------------------- internals

    def _map_timeout(self, exc: PipeTimeout) -> Exception:
        """Split "host died" from "extension busy" (DESIGN §20.7)."""
        if self._server is None or not self._server.connected:
            return ContextGone(
                f"native host 断开了：{exc}\n"
                "  → Chrome 被关闭 / 扩展被停用 / host 进程崩溃，重新打开 Chrome 或重启扩展\n"
                f"{_NO_HOST_HINT}"
            )
        hint = ""
        if getattr(self._server, "kicks", 0):
            hint = (
                f"\n  → 已断开不可信 host 并重连 {self._server.kicks} 次"
                "（陈旧 host 自愈），重试一次命令"
            )
        return BridgeTimeout(f"native 通道无响应：{exc}{hint}")
