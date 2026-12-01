"""Extension browser driver — path B, no debugging port (DESIGN.md §19).

The driver is a *peer* of :class:`~elementrpa.drivers.browser.BrowserDriver`, not
an adapter: the extension protocol has no equivalent of Playwright's
``expect`` / ``texts(scroll_collect)`` / iframe routing, so the two channels are
wired side by side and the facade routes between them (§19.1).

What differs from CDP is enumerated in one place — :data:`UNSUPPORTED_HINTS` —
and every gap raises :class:`~elementrpa.core.errors.UnsupportedAction` with the
alternative, never a silent degradation (§19.3).
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

from elementrpa.core.candidates import propose_candidates, rank_candidates
from elementrpa.core.errors import (
    ActionFailed,
    AssertionFailed,
    ContextGone,
    ContextMismatch,
    LocateTimeout,
    UnsupportedAction,
)
from elementrpa.core.models import Engine, Expect, Kind, Strategy, Target
from elementrpa.core.render import render_target
from elementrpa.core.result import ActionResult
from elementrpa.core.urls import url_matches
from elementrpa.extension.bridge import Bridge, BridgeTimeout
from elementrpa.extension.client import DEFAULT_BRIDGE_URL, ExtensionBridgeClient

DEFAULT_TIMEOUT_MS = 10_000

#: Poll interval between full strategy-chain rounds (§19.8).
POLL_INTERVAL_S = 0.25

#: Wait budget for the first poll when the driver starts its own bridge.
START_TIMEOUT_S = 8.0

#: Cap for one command inside a locate round (§19.8): a stuck ``find`` must not
#: burn the whole budget, but a busy page still deserves more than 250ms.
MIN_COMMAND_MS = 2_000

#: Slack on top of a pick session, so the page-side timer fires first.
_PICK_TIMEOUT_SLACK_MS = 5_000

#: Schemes that host a real page (content script can be injected).
_PAGE_SCHEMES = ("http://", "https://", "file://")
MAX_COMMAND_MS = 30_000

_TRANSPORT = "extension"


class BridgeClient(Protocol):
    """What the driver needs from a transport (DESIGN.md §20.2).

    Both :class:`~elementrpa.extension.client.ExtensionBridgeClient` (HTTP) and
    :class:`~elementrpa.native.client.NativeMessagingClient` (native messaging)
    satisfy it, which is the whole point of keeping this protocol narrow.
    """

    def info(self) -> dict[str, Any]:
        """Return the channel's info document."""
        ...

    def is_alive(self) -> bool:
        """Return True when the channel answers within its probe budget."""
        ...

    def send(
        self,
        cmd: str,
        args: dict[str, Any] | None = None,
        *,
        timeout_ms: int | None = None,
    ) -> dict[str, Any]:
        """Send one primitive and return the result."""
        ...


UNSUPPORTED_HINTS: dict[str, str] = {
    "query": "扩展通道 v1 没有集合迭代；用 count() + 逐次 click/read，或切回 CDP（browser=\"cdp\"）",
    "screenshot": "DOM 层拿不到元素位图；需要截图就用 CDP 通道（browser=\"cdp\"）",
    "text_assert": "文本/取值断言 v1 不实现（半成品比对更危险）；改用 count/exists 或走 CDP",
    "wait_state": "DOM 层判不到 enabled/stable；改用 appear / disappear",
    "click_modifier": "DOM click 没有按键与坐标语义；右键/双击只能走 CDP",
    "iframe": "content script 只注顶层帧；iframe 内元素请走 CDP",
}


def _strategy_payload(strategy: Strategy) -> dict[str, Any]:
    """Serialise one strategy for the content script.

    ``value`` is passed through untouched: role strategies carry a dict
    (``{"role": "button", "name": "登录"}``) and css/text carry a string, both of
    which the content script already understands (``payload()``).
    """
    data: dict[str, Any] = {"engine": strategy.engine.value}
    if strategy.value is not None:
        data["value"] = strategy.value
    if strategy.match is not None:
        data["match"] = strategy.match.value
    return data


@dataclass
class ExtensionHandle:
    """A located element on the extension channel.

    ``rect`` is the ``getBoundingClientRect()`` in viewport coordinates — it is
    for reporting only, never for input (§19.4).
    """

    driver: ExtensionBrowserDriver
    target: Target
    strategy: Strategy
    engine: str
    strategy_index: int
    matched: int
    rect: dict[str, float] | None = None

    @property
    def name(self) -> str:
        """Target name (used in error messages and results)."""
        return self.target.name

    def count(self) -> int:
        """Re-query the current match count (live, like the CDP handle)."""
        return self.driver.count(self.target)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"ExtensionHandle(name={self.target.name!r}, engine={self.engine!r}, "
            f"strategy_index={self.strategy_index}, matched={self.matched})"
        )


class ExtensionBrowserDriver:
    """Browser driver that talks to a loaded extension over a local bridge.

    Args:
        bridge_url: Base URL of the bridge (must match the extension's
            ``config.js``).
        token: Shared secret for the bridge.
        default_timeout_ms: Default locate/action timeout.
        autostart: Start an in-process bridge when none is listening. Only
            ``browser="extension"`` sets this; the ``auto`` probe stays
            side-effect free.
        page_root: Optional directory served under ``/page/`` (test pages).
        start_timeout_s: How long to wait for the extension's first poll after
            starting our own bridge.
        client: Transport to use. Defaults to HTTP; pass a
            :class:`~elementrpa.native.client.NativeMessagingClient` for the
            native channel.
        transport: Reported in ``ActionResult.transport`` (``extension`` /
            ``native``). The channel is not visible to the driver otherwise.

    Raises:
        Nothing at construction: connecting is explicit so a probe never has
        side effects.
    """

    transport = _TRANSPORT

    def __init__(
        self,
        bridge_url: str = DEFAULT_BRIDGE_URL,
        token: str = "dev-poc",
        *,
        default_timeout_ms: int = DEFAULT_TIMEOUT_MS,
        autostart: bool = True,
        page_root: str | Path | None = None,
        start_timeout_s: float = START_TIMEOUT_S,
        client: BridgeClient | None = None,
        transport: str = _TRANSPORT,
    ) -> None:
        self.bridge_url = bridge_url.rstrip("/")
        self.token = token
        self.default_timeout_ms = default_timeout_ms
        self.autostart = autostart
        self.page_root = Path(page_root) if page_root is not None else None
        self.start_timeout_s = start_timeout_s
        self.transport = transport
        self._client: BridgeClient = client or ExtensionBridgeClient(
            self.bridge_url, token, default_timeout_s=default_timeout_ms / 1000
        )
        self._bridge: Bridge | None = None
        self._owns_bridge = False
        self._active_tab_id: int | None = None
        self._extension_version: str | None = None

    # ------------------------------------------------------------- lifecycle

    def connect(self) -> None:
        """Ensure a bridge is reachable (idempotent).

        Starting our own bridge is a side effect, so it happens only when
        ``autostart`` is true — the ``auto`` probe calls ``is_alive()`` instead.

        Raises:
            ContextGone: No bridge, and either autostart is off, the port is
                taken by something else, or the extension never polls.
        """
        if self._client.is_alive():
            return
        if self.transport == "native":
            # There is no "start it ourselves" for native messaging: the host is
            # spawned by Chrome, so a missing host is always a setup problem.
            raise ContextGone(
                "native 通道不可用：host 没有连上\n"
                "  → `elementrpa native install` 注册 host，然后**重启 Chrome**\n"
                "  → chrome://extensions 确认 elementRPA bridge 0.4.0 已启用\n"
                "  → 自检：`elementrpa native info`（应打印「扩展：在线」）\n"
                '  → 或改用 browser="extension"（HTTP 桥，不需要 host 注册）'
            )
        if not self.autostart:
            raise ContextGone(
                f"扩展桥没有运行：{self.bridge_url}\n"
                "  → 启动：`elementrpa bridge serve`，或改用 browser=\"extension\" 让驱动自启"
            )
        self._start_bridge()

    def _start_bridge(self) -> None:
        """Bind the bridge port ourselves, then wait for the extension's first poll."""
        port = urlparse(self.bridge_url).port or 8765
        try:
            bridge = Bridge(page_root=self.page_root, port=port, token=self.token)
        except OSError as exc:
            raise ContextGone(
                f"端口 {port} 起不来：{exc}\n"
                f"  → 已有桥在跑（`elementrpa bridge serve` / 另一个进程内的驱动桥）："
                f"直接复用即可，不必再自启\n"
                f"  → 若是别的程序占了端口：停掉它，或换端口并同步改扩展 config.js"
            ) from exc
        bridge.start()
        self._bridge = bridge
        self._owns_bridge = True
        if not bridge.wait_for_extension(timeout=self.start_timeout_s):
            self.close()
            raise ContextGone(
                f"桥已在 {self.bridge_url} 监听，但 {self.start_timeout_s:.0f}s 内没有扩展来轮询\n"
                "  → 打开 chrome://extensions 加载 extension/（或 `elementrpa native install`"
                " 部署的安装目录），"
                "确认没有报错且已启用\n"
                "  → 扩展的 config.js 端口/令牌必须与驱动一致"
            )

    def close(self) -> None:
        """Stop the bridge if we started it (never touches an external one)."""
        self._active_tab_id = None
        if self.transport == "native":
            closer = getattr(self._client, "close", None)
            if callable(closer):
                closer()
            return
        if self._bridge is not None and self._owns_bridge:
            try:
                self._bridge.stop()
            except OSError:  # already closed
                pass
        self._bridge = None
        self._owns_bridge = False

    def is_alive(self) -> bool:
        """True when a bridge answers ``/info`` with our token (no side effects)."""
        return self._client.is_alive()

    @property
    def version(self) -> str:
        """Extension version reported by the loaded extension.

        Returns ``""`` when nothing answers: the GUI asks for this to build a
        label, and a closed bridge must not blow up a label.
        """
        if self._extension_version is None:
            try:
                result = self._command("info", {}, self.default_timeout_ms)
            except ContextGone:
                return ""
            version = str(result.get("version") or "")
            if not version:
                return ""
            self._extension_version = version
        return self._extension_version

    # ---------------------------------------------------------------- tabs

    def tabs(self) -> list[dict[str, str]]:
        """Describe the open tabs (title + url), like the CDP driver."""
        result = self._command("list_tabs", {}, self.default_timeout_ms)
        tabs = result.get("tabs") or []
        described: list[dict[str, str]] = []
        for tab in tabs:
            described.append(
                {
                    "title": str(tab.get("title") or ""),
                    "url": str(tab.get("url") or ""),
                    "id": str(tab.get("id") or ""),
                    "active": bool(tab.get("active")),
                }
            )
        return described

    def _current_tab(self) -> dict[str, str]:
        """Return the tab actions operate on (pinned one, else the active tab)."""
        tabs = self.tabs()
        if self._active_tab_id is not None:
            for tab in tabs:
                if tab["id"] == str(self._active_tab_id):
                    return tab
            self._active_tab_id = None  # the tab was closed
        for tab in tabs:
            if tab.get("active"):
                return tab
        if tabs:
            return tabs[0]
        raise ContextGone("浏览器没有可用标签页\n  → 先在 Chrome 里打开目标页面")

    def use_tab(
        self,
        *,
        title: str | None = None,
        url: str | None = None,
        index: int | None = None,
    ) -> dict[str, str]:
        """Pin the tab later actions operate on.

        Args:
            title: Case-insensitive substring of the tab title.
            url: Case-insensitive substring of the tab URL.
            index: Zero-based index into ``tabs()`` (takes precedence).

        Returns:
            The chosen tab description.

        Raises:
            ActionFailed: No tab matched (the message lists what is open).
        """
        tabs = self.tabs()
        if not tabs:
            raise ActionFailed("no open tab in the attached browser")

        if index is not None:
            if index < 0 or index >= len(tabs):
                raise ActionFailed(
                    f"tab index {index} out of range (open tabs: {len(tabs)})"
                )
            chosen = tabs[index]
        else:
            needle_title = (title or "").lower()
            needle_url = (url or "").lower()
            matches = [
                tab
                for tab in tabs
                if (not needle_title or needle_title in tab["title"].lower())
                and (not needle_url or needle_url in tab["url"].lower())
            ]
            if not matches:
                listed = ", ".join(
                    f"{i}: {tab['title']!r} {tab['url']}" for i, tab in enumerate(tabs)
                )
                raise ActionFailed(
                    f"no tab matched title={title!r} url={url!r}; open tabs: {listed}"
                )
            chosen = matches[0]

        # Pin inside the service worker too: the content script is reached
        # through that tab, so the driver and the worker must agree.
        self._command(
            "use_tab", {"tab_id": int(chosen["id"])}, self.default_timeout_ms
        )
        self._active_tab_id = int(chosen["id"])
        return chosen

    def goto(self, url: str) -> dict[str, str]:
        """Open ``url`` in a new tab and pin it (§19.9: no ``navigate`` in v1)."""
        result = self._command("open_tab", {"url": url}, self.default_timeout_ms)
        tab_id = result.get("text")
        if tab_id:
            self._active_tab_id = int(tab_id)
        # Give the content script a moment to be injected on the new document.
        time.sleep(0.3)
        return {"title": "", "url": url, "id": str(tab_id or ""), "active": True}

    # --------------------------------------------------------------- guard

    def check_url(self, target: Target) -> None:
        """Enforce ``context.url_pattern`` exactly like the CDP driver does.

        Raises:
            ContextMismatch: When the active tab is outside the captured scope.
        """
        if target.kind is not Kind.BROWSER:
            return
        context = target.context
        pattern = (context.url_pattern or "").strip() if context else ""
        if not pattern or not context.strict_url:
            return
        actual = self._current_tab()["url"]
        if not url_matches(pattern, actual):
            raise ContextMismatch(target.name, pattern, actual)

    # ------------------------------------------------------------- locating

    def _command(
        self, cmd: str, args: dict[str, Any], timeout_ms: int
    ) -> dict[str, Any]:
        """Send one primitive, mapping transport failures to domain errors."""
        return self._client.send(cmd, args, timeout_ms=timeout_ms)

    def _find(self, strategy: Strategy, timeout_ms: int) -> dict[str, Any]:
        """Run one ``find``; a command timeout is reported as a 0-match round."""
        try:
            return self._command(
                "find", {"strategy": _strategy_payload(strategy)}, timeout_ms
            )
        except ContextGone:
            raise
        except BridgeTimeout as exc:
            # This strategy hung; treat it as "not matched this round" instead of
            # aborting the whole locate — the page may be busy on one selector.
            return {"ok": False, "count": 0, "error": str(exc), "timed_out": True}

    @staticmethod
    def _command_budget(deadline: float) -> int:
        """Budget for one command inside a locate round (§19.8)."""
        remaining_ms = max((deadline - time.monotonic()) * 1000, 0)
        return int(min(max(remaining_ms, MIN_COMMAND_MS), MAX_COMMAND_MS))

    def locate(
        self,
        target: Target,
        *,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> ExtensionHandle:
        """Resolve a target through its strategy chain with polling.

        Args:
            target: Target whose ``strategies`` are tried in order.
            timeout_ms: Locate timeout; defaults to the driver default.
            params: Values for ``{{name}}`` placeholders.

        Returns:
            Handle of the first strategy that matched at least one element.

        Raises:
            LocateTimeout: Every strategy failed until the timeout.
            ContextMismatch: ``context.url_pattern`` does not cover the page.
            ContextGone: The bridge/extension is unreachable.
            MissingParam: A placeholder has no value and no default.
        """
        rendered = render_target(target, params)
        timeout = timeout_ms or self.default_timeout_ms
        self.check_url(rendered)
        return self._poll_locate(rendered, timeout)

    def _poll_locate(self, target: Target, timeout_ms: int) -> ExtensionHandle:
        """Try the chain until one strategy matches or the deadline passes."""
        deadline = time.monotonic() + timeout_ms / 1000
        attempts: list[str] = []

        while True:
            attempts.clear()
            for index, strategy in enumerate(target.strategies):
                if strategy.engine is Engine.IMAGE:
                    attempts.append(
                        f"#{index} image: 扩展通道不支持跨库兜底（门面负责）"
                    )
                    continue
                found = self._find(strategy, self._command_budget(deadline))
                if not found.get("ok", True) and found.get("timed_out"):
                    attempts.append(
                        f"#{index} {strategy.engine.value}: 命令超时"
                    )
                    continue
                matched = int(found.get("count") or 0)
                if matched > 0:
                    rect = found.get("rect")
                    return ExtensionHandle(
                        driver=self,
                        target=target,
                        strategy=strategy,
                        engine=strategy.engine.value,
                        strategy_index=index,
                        matched=matched,
                        rect=rect if isinstance(rect, dict) else None,
                    )
                attempts.append(f"#{index} {strategy.engine.value}: 0 match")

            if time.monotonic() >= deadline:
                raise LocateTimeout(target.name, attempts, timeout_ms / 1000)
            time.sleep(POLL_INTERVAL_S)

    def count(
        self,
        target: Target,
        *,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> int:
        """Return how many elements the winning strategy matches."""
        return self.locate(target, timeout_ms=timeout_ms, params=params).matched

    # -------------------------------------------------------------- actions

    def _sole(self, handle: ExtensionHandle) -> tuple[int, list[str]]:
        """Decide which index to act on, mirroring the CDP driver's rules.

        Returns:
            ``(index, warnings)``.

        Raises:
            ActionFailed: When a ``many`` target is used as a single element.
        """
        if handle.matched <= 1:
            return 0, []
        expect = handle.target.expect
        if expect is Expect.MANY:
            raise ActionFailed(
                f"target {handle.name!r} matches {handle.matched} elements "
                "(expect: many) — 扩展通道 v1 不支持集合迭代，"
                "请用 rpa.count() 确认后逐次定位，或走 CDP 的 rpa.query()"
            )
        return (
            0,
            [f"ambiguous match: {handle.matched} elements, acting on the first one"],
        )

    def _act(
        self, cmd: str, args: dict[str, Any], handle: ExtensionHandle, action: str
    ) -> dict[str, Any]:
        """Send an acting primitive and turn ``ok:false`` into ``ActionFailed``."""
        try:
            result = self._command(cmd, args, self.default_timeout_ms)
        except ContextGone:
            raise
        except Exception as exc:  # BridgeTimeout
            raise ContextGone(
                f"扩展在 {action} 时无响应（{handle.name!r}）：{exc}\n"
                "  → 检查 chrome://extensions 是否报错，或重启桥/扩展"
            ) from exc
        if not result.get("ok"):
            raise ActionFailed(f"{action} on {handle.name!r} failed: {result.get('error')}")
        return result

    def click(
        self,
        target: Target | ExtensionHandle,
        *,
        button: str = "left",
        double: bool = False,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> ActionResult:
        """Click an element through the content script (DOM ``click()``).

        Raises:
            UnsupportedAction: For ``button != "left"`` or ``double=True``:
                DOM clicks carry neither button nor coordinates.
        """
        if button != "left" or double:
            raise UnsupportedAction(
                "click",
                "扩展通道",
                f"button={button!r} double={double}",
                UNSUPPORTED_HINTS["click_modifier"],
            )
        started = time.perf_counter()
        handle = target if isinstance(target, ExtensionHandle) else self.locate(
            target, timeout_ms=timeout_ms, params=params
        )
        index, warnings = self._sole(handle)
        self._act(
            "click",
            {"strategy": _strategy_payload(handle.strategy), "index": index},
            handle,
            "click",
        )
        return ActionResult(
            action="click",
            target=handle.name,
            engine=handle.engine,
            strategy_index=handle.strategy_index,
            matched=handle.matched,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
            warnings=warnings,
            transport=self.transport,
        )

    def input(
        self,
        target: Target | ExtensionHandle,
        text: str,
        *,
        clear: bool = True,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> ActionResult:
        """Type into an element (prototype setter + input/change events)."""
        started = time.perf_counter()
        handle = target if isinstance(target, ExtensionHandle) else self.locate(
            target, timeout_ms=timeout_ms, params=params
        )
        index, warnings = self._sole(handle)
        self._act(
            "input",
            {
                "strategy": _strategy_payload(handle.strategy),
                "text": text,
                "clear": clear,
                "index": index,
            },
            handle,
            "input",
        )
        return ActionResult(
            action="input",
            target=handle.name,
            engine=handle.engine,
            strategy_index=handle.strategy_index,
            matched=handle.matched,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
            warnings=warnings,
            transport=self.transport,
        )

    def read(
        self,
        target: Target | ExtensionHandle,
        *,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> str:
        """Read an element's value (inputs) or text (everything else)."""
        handle = target if isinstance(target, ExtensionHandle) else self.locate(
            target, timeout_ms=timeout_ms, params=params
        )
        index, _ = self._sole(handle)
        result = self._act(
            "read_text",
            {"strategy": _strategy_payload(handle.strategy), "index": index},
            handle,
            "read",
        )
        return str(result.get("text") or "")

    # -------------------------------------------------------- wait / asserts

    def wait(
        self,
        target: Target,
        *,
        state: str = "appear",
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> None:
        """Wait for ``appear`` / ``disappear`` (``visible`` / ``hidden`` aliases).

        Raises:
            UnsupportedAction: For ``enabled`` / ``disabled`` / ``stable``.
            AssertionFailed: The state was not reached in time.
        """
        rendered = render_target(target, params)
        timeout = timeout_ms or self.default_timeout_ms
        key = state.lower()
        aliases = {
            "appear": "appear",
            "visible": "appear",
            "attached": "appear",
            "disappear": "disappear",
            "hidden": "disappear",
            "detached": "disappear",
        }
        if key not in aliases:
            raise UnsupportedAction(
                "wait",
                "扩展通道",
                f"state={state!r}",
                UNSUPPORTED_HINTS["wait_state"],
            )
        self.check_url(rendered)
        strategy = self._first_strategy(rendered)
        try:
            result = self._command(
                "wait_for",
                {
                    "strategy": _strategy_payload(strategy),
                    "state": aliases[key],
                    "timeout_ms": timeout,
                },
                timeout + MIN_COMMAND_MS,
            )
        except ContextGone:
            raise
        except Exception as exc:  # BridgeTimeout
            raise AssertionFailed(
                rendered.name, f"wait state={key}", f"扩展无响应：{exc}"
            ) from exc
        if not result.get("ok"):
            raise AssertionFailed(
                rendered.name,
                f"wait state={key}",
                str(result.get("error") or "not reached"),
            )

    def assert_that(
        self,
        target: Target,
        condition: str,
        *,
        value: Any | None = None,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> None:
        """Poll a condition until it holds or the timeout expires (§19.3).

        Supported: ``exists`` / ``not_exists`` / ``visible`` / ``hidden`` /
        ``count`` / ``count_at_least``. ``visible`` uses the same
        ``getClientRects().length > 0`` approximation as ``find`` — declared in
        DESIGN §19.3 rather than silently differing from CDP.

        Raises:
            UnsupportedAction: For text/value assertions (v1 refuses them).
            AssertionFailed: The condition did not hold in time.
        """
        rendered = render_target(target, params)
        timeout = timeout_ms or self.default_timeout_ms
        key = condition.lower()
        supported = {
            "exists",
            "not_exists",
            "visible",
            "hidden",
            "count",
            "count_at_least",
        }
        if key not in supported:
            raise UnsupportedAction(
                "assert_that",
                "扩展通道",
                f"condition={condition!r}",
                UNSUPPORTED_HINTS["text_assert"],
            )
        if key in {"count", "count_at_least"} and value is None:
            raise ActionFailed(f"condition {key!r} needs value=...")

        self.check_url(rendered)
        strategy = self._first_strategy(rendered)
        deadline = time.monotonic() + timeout / 1000
        detail = ""
        while True:
            found = self._find(strategy, self._command_budget(deadline))
            matched = int(found.get("count") or 0)
            detail = self._condition_detail(key, matched, value)
            if detail == "":
                return
            if time.monotonic() >= deadline:
                expected = key if value is None else f"{key}={value!r}"
                raise AssertionFailed(rendered.name, expected, detail)
            time.sleep(0.1)

    @staticmethod
    def _condition_detail(key: str, matched: int, value: Any) -> str:
        """Return ``""`` when the condition holds, else a human description."""
        if key == "exists":
            return "" if matched > 0 else "0 matches"
        if key == "not_exists":
            return "" if matched == 0 else f"{matched} matches"
        if key == "count":
            return "" if matched == int(value) else f"count={matched}, expected {value}"
        if key == "count_at_least":
            return (
                "" if matched >= int(value) else f"count={matched}, expected >= {value}"
            )
        if key == "visible":
            return "" if matched > 0 else "element is not visible"
        if key == "hidden":
            return "" if matched == 0 else "element is visible"
        return f"unsupported condition {key!r}"

    def _first_strategy(self, target: Target) -> Strategy:
        """First non-image strategy (wait/assert only need one probe)."""
        for strategy in target.strategies:
            if strategy.engine is not Engine.IMAGE:
                return strategy
        raise ActionFailed(
            f"no usable strategy for {target.name!r}: 扩展通道无法执行 image 策略"
        )

    # ---------------------------------------------------------------- scroll

    def scroll(
        self,
        target: Target | ExtensionHandle | str,
        amount: int = 500,
    ) -> None:
        """Scroll the page (direction) or bring an element into view (§19.2)."""
        if isinstance(target, str) and target.lower() in (
            "up",
            "down",
            "left",
            "right",
        ):
            direction = target.lower()
            dx = 0
            dy = 0
            if direction == "down":
                dy = amount
            elif direction == "up":
                dy = -amount
            elif direction == "right":
                dx = amount
            else:
                dx = -amount
            self._command("scroll", {"dx": dx, "dy": dy}, self.default_timeout_ms)
            return

        handle = target if isinstance(target, ExtensionHandle) else self.locate(target)
        self._act(
            "scroll",
            {"strategy": _strategy_payload(handle.strategy), "index": 0},
            handle,
            "scroll",
        )

    # ------------------------------------------------------- not supported

    def query(self, target: Target, **_kwargs: Any) -> Any:
        """Collections are not available on this channel (§19.3)."""
        raise UnsupportedAction(
            "query", "扩展通道", "v1 不支持集合元素", UNSUPPORTED_HINTS["query"]
        )

    def screenshot(self, target: Any, **_kwargs: Any) -> bytes:
        """Element screenshots need CDP (§19.3)."""
        raise UnsupportedAction(
            "screenshot",
            "扩展通道",
            "v1 不支持元素截图",
            UNSUPPORTED_HINTS["screenshot"],
        )

    # ------------------------------------------------- picker (PROD-06)

    @property
    def current_url(self) -> str:
        """URL of the tab actions operate on (mirrors ``BrowserDriver.page.url``)."""
        try:
            return self._current_tab()["url"]
        except ContextGone:
            return ""

    def follow_active_tab(self) -> dict[str, str]:
        """Retarget to the tab the user is currently looking at.

        ``goto`` pins the tab it opened inside the service worker, which is right
        for scripted flows but wrong for interactive work: picking or verifying
        must follow the page the human switched to, not a tab some earlier
        ``goto`` left behind (实测：验证时 pick 一直打在我开的测试页上).

        Returns:
            The chosen tab description.

        Raises:
            ActionFailed: No http(s)/file tab is open.
        """
        tabs = self.tabs()
        usable = [
            index
            for index, tab in enumerate(tabs)
            if str(tab.get("url") or "").startswith(_PAGE_SCHEMES)
        ]
        if not usable:
            raise ActionFailed(
                "没有可操作的标签页（当前只有 chrome:// 之类）\n"
                "  → 先在 Chrome 里打开要抓取的页面"
            )
        chosen = next(
            (index for index in usable if tabs[index].get("active")), usable[0]
        )
        return self.use_tab(index=chosen)

    def pick_element(self, *, timeout_ms: int = 60_000) -> dict[str, Any] | None:
        """Wait for the user to click an element inside the page.

        The content script draws the same hover outline as the CDP picker and
        returns the **same info shape**, so Python-side candidate derivation is
        shared between channels (``core/candidates.py``).

        Picking is interactive, so it first calls :meth:`follow_active_tab` —
        otherwise a tab pinned by an earlier ``goto`` would receive the click.

        Args:
            timeout_ms: Hard timeout for the pick session (page side).

        Returns:
            Element description, or ``None`` when the user pressed Esc / timed out.

        Raises:
            ActionFailed: The page could not be scripted, or the command hung.
            ContextGone: The bridge/extension went away.
        """
        self.follow_active_tab()
        try:
            result = self._client.send(
                "pick_element",
                {"timeout_ms": timeout_ms},
                timeout_ms=timeout_ms + _PICK_TIMEOUT_SLACK_MS,
            )
        except ContextGone:
            raise
        except BridgeTimeout as exc:
            raise ActionFailed(f"element picking failed: {exc}") from exc
        if not result.get("ok"):
            raise ActionFailed(f"element picking failed: {result.get('error')}")
        if result.get("cancelled"):
            return None
        info = result.get("info")
        return info if isinstance(info, dict) else None

    def highlight(
        self,
        rect: Mapping[str, float] | None,
        *,
        duration_ms: int = 2_000,
    ) -> None:
        """Draw a short-lived page overlay around ``rect`` (viewport coords).

        Args:
            rect: ``{"x","y","width","height"}`` or ``{"left","top",...}``.
            duration_ms: How long the box stays (page side removes it itself).

        Raises:
            ActionFailed: The page refused the overlay.
        """
        if not rect:
            return
        try:
            result = self._client.send(
                "highlight",
                {"rect": dict(rect), "duration_ms": duration_ms},
                timeout_ms=MIN_COMMAND_MS,
            )
        except ContextGone:
            raise
        except BridgeTimeout as exc:
            raise ActionFailed(f"highlight failed: {exc}") from exc
        if not result.get("ok"):
            raise ActionFailed(f"highlight failed: {result.get('error')}")

    def build_candidates(self, info: dict[str, Any]) -> list[dict[str, Any]]:
        """Count every shared candidate proposal through ``find``.

        Args:
            info: Element description from :meth:`pick_element`.

        Returns:
            Candidates ``{"engine", "value", "matched", "note"}`` ranked the same
            way as the CDP channel.
        """
        candidates: list[dict[str, Any]] = []
        for proposal in propose_candidates(info):
            try:
                strategy = Strategy(
                    engine=Engine(proposal["engine"]), value=proposal["value"]
                )
            except ValueError:
                continue
            found = self._find(strategy, MIN_COMMAND_MS)
            if found.get("timed_out"):
                continue
            candidates.append(
                {**proposal, "matched": int(found.get("count") or 0)}
            )
        return rank_candidates(candidates)
