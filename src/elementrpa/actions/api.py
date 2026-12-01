"""RPA facade: library + drivers behind one small API (DESIGN.md §5).

Scripts only ever touch :class:`RPA`; target references are polymorphic
(``"browser/group/name"`` path string, id, ``Target`` or a resolved handle).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Self

from elementrpa.core.errors import (
    ActionFailed,
    AssertionFailed,
    ContextGone,
    LocateTimeout,
    UnsupportedAction,
)
from elementrpa.core.models import Engine, Kind, Strategy, Target
from elementrpa.core.render import render_target
from elementrpa.core.result import ActionResult
from elementrpa.drivers.browser import (
    DEFAULT_CDP_URL,
    BrowserCollection,
    BrowserDriver,
    BrowserHandle,
)
from elementrpa.drivers.desktop import DesktopDriver, DesktopHandle
from elementrpa.drivers.extension import ExtensionBrowserDriver, ExtensionHandle
from elementrpa.drivers.image import DEFAULT_FALLBACK_TIMEOUT_MS, ImageDriver
from elementrpa.extension.client import DEFAULT_BRIDGE_URL
from elementrpa.library.library import ElementLibrary, GroupView
from elementrpa.paths import resolve_library_root

#: Locate timeout used for desktop targets when the caller does not pass one.
DESKTOP_TIMEOUT_MS = 5000

#: Poll interval while waiting for a desktop / image target.
SCREEN_POLL_S = 0.15

#: wait states screen-based kinds can honour (DESIGN.md §16.7).
SCREEN_WAIT_STATES = ("appear", "disappear")

#: assert_that conditions screen-based kinds can evaluate.
SCREEN_CONDITIONS = ("exists", "not_exists", "visible", "count", "count_at_least")

#: Browser channel selection (DESIGN.md §19.5 / §20.5).
BROWSER_MODES = ("auto", "cdp", "native", "extension")

#: Probe budgets for ``browser="auto"`` (§19.5, §20.5: CDP → native → HTTP).
CDP_PROBE_S = 0.3
NATIVE_PROBE_S = 1.0
EXTENSION_PROBE_S = 1.0

#: A forced ``browser="native"`` waits longer than a probe: the extension may be
#: mid-backoff (it redials ``connectNative`` at 1.5s, doubling up to 30s).
NATIVE_ATTACH_S = 5.0


def _is_desktop(resolved: Any) -> bool:
    """True when the resolved reference is a desktop library target."""
    return isinstance(resolved, Target) and resolved.kind is Kind.DESKTOP


def _is_image(resolved: Any) -> bool:
    """True when the resolved reference is an image library target."""
    return isinstance(resolved, Target) and resolved.kind is Kind.IMAGE


def _kind_label(target: Target) -> str:
    """Human label used in error messages ("桌面" / "图像")."""
    return "桌面" if target.kind is Kind.DESKTOP else "图像"


def _screen_condition_holds(condition: str, matched: int, value: Any) -> bool:
    """Evaluate one ``assert_that`` condition against a match count.

    Args:
        condition: One of :data:`SCREEN_CONDITIONS`.
        matched: Current match count.
        value: Expected value for ``count`` / ``count_at_least``.

    Returns:
        Whether the condition holds right now.

    Raises:
        ActionFailed: When ``value`` is required but missing / not numeric.
    """
    if condition in ("exists", "visible"):
        return matched > 0
    if condition == "not_exists":
        return matched == 0
    if value is None:
        raise ActionFailed(f"条件 {condition!r} 需要 value（期望数量）")
    try:
        expected = int(value)
    except (TypeError, ValueError) as exc:
        raise ActionFailed(f"条件 {condition!r} 的 value 必须是整数，收到 {value!r}") from exc
    if condition == "count":
        return matched == expected
    return matched >= expected


def _desktop_timeout(timeout_ms: int | None) -> int:
    """Normalise an optional timeout to the desktop default."""
    return DESKTOP_TIMEOUT_MS if timeout_ms is None else timeout_ms



class ElementProxy:
    """A library target bound to an :class:`RPA` session.

    Produced by :attr:`RPA.elements` so calls read like object methods::

        rpa.elements.browser.poc.login.登录按钮.click()
        rpa.elements.browser.poc.login.登录按钮.input("admin")
        rpa.elements.browser.poc.login.登录按钮.read()

    Unknown attributes are delegated to the underlying :class:`Target`, so
    ``el.name`` / ``el.id`` / ``el.strategies`` keep working.
    """

    __slots__ = ("_rpa", "_target")

    def __init__(self, rpa: RPA, target: Target) -> None:
        self._rpa = rpa
        self._target = target

    # ------------------------------------------------------------- passthrough

    @property
    def target(self) -> Target:
        """The underlying library record."""
        return self._target

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._target, name)

    def __repr__(self) -> str:
        return f"ElementProxy(name={self._target.name!r}, id={self._target.id!r})"

    # ----------------------------------------------------------------- actions

    def click(self, **kwargs: Any) -> ActionResult:
        """Click the element (see :meth:`RPA.click`)."""
        return self._rpa.click(self._target, **kwargs)

    def input(self, text: str, **kwargs: Any) -> ActionResult:
        """Type into the element (see :meth:`RPA.input`)."""
        return self._rpa.input(self._target, text, **kwargs)

    def read(self, **kwargs: Any) -> str:
        """Read the element's value or text (see :meth:`RPA.read`)."""
        return self._rpa.read(self._target, **kwargs)

    def count(self, **kwargs: Any) -> int:
        """Number of matches the element resolves to (see :meth:`RPA.count`)."""
        return self._rpa.count(self._target, **kwargs)

    def query(self, **kwargs: Any) -> BrowserCollection:
        """Return a lazy collection (see :meth:`RPA.query`)."""
        return self._rpa.query(self._target, **kwargs)

    def wait(self, state: str = "appear", **kwargs: Any) -> None:
        """Wait for a state (see :meth:`RPA.wait`)."""
        return self._rpa.wait(self._target, state=state, **kwargs)

    def assert_that(self, condition: str, **kwargs: Any) -> None:
        """Assert a condition (see :meth:`RPA.assert_that`)."""
        return self._rpa.assert_that(self._target, condition, **kwargs)

    def screenshot(self, **kwargs: Any) -> bytes:
        """Capture the element as PNG (see :meth:`RPA.screenshot`)."""
        return self._rpa.screenshot(self._target, **kwargs)

    def scroll(self, amount: int = 500) -> None:
        """Bring this element into view and scroll by ``amount`` (see :meth:`RPA.scroll`)."""
        self._rpa.scroll(self._target, amount)

    def bind(self, **params: Any) -> ElementProxy:
        """Return a copy with ``{{name}}`` parameters pre-filled."""
        return ElementProxy(self._rpa, render_target(self._target, params))


class RPA:
    """Entry point for automation scripts.

    Targets are routed by ``kind``: ``browser`` goes to the CDP driver,
    ``desktop`` to the UIA driver. Both live in the same session, so a script
    can mix them freely::

        with RPA("D:/Project/demo") as rpa:
            rpa.goto("file:///.../test_page.html")
            rpa.click("browser/poc/login/登录按钮")
            rpa.input("desktop/erp/main/搜索框", "SO-2026")

    Args:
        project_root: Project root containing ``library/``; defaults to
            ``<cwd>`` (DESIGN.md §9.1 position convention). Passing the
            ``library`` directory itself is also accepted.
        cdp_url: CDP endpoint of the debugging Chrome.
        browser: Channel selection — ``auto`` (probe CDP then extension),
            ``cdp`` (Playwright only) or ``extension`` (bridge only).
            See DESIGN.md §19.5.
        bridge_url: Base URL of the extension bridge (``extension`` / ``auto``).
        bridge_token: Shared secret for the bridge (must match ``config.js``).

    Example:
        >>> with RPA("D:/Project/demo") as rpa:
        ...     rpa.goto("file:///.../test_page.html")
        ...     result = rpa.click("browser/poc/login/登录按钮")
        ...     print(result.engine, result.strategy_index, result.transport)
    """

    def __init__(
        self,
        project_root: str | Path | None = None,
        *,
        cdp_url: str = DEFAULT_CDP_URL,
        browser: str = "auto",
        bridge_url: str = DEFAULT_BRIDGE_URL,
        bridge_token: str = "dev-poc",
    ) -> None:
        mode = (browser or "auto").strip().lower()
        if mode not in BROWSER_MODES:
            raise ValueError(
                f"browser must be one of {BROWSER_MODES}, got {browser!r}"
            )
        # ``None`` means "the data root": the executable's directory in a frozen
        # build, cwd in a source checkout. Passing ``Path.cwd()`` explicitly
        # would defeat that and make a packaged run look for its library in
        # whatever directory the shell happened to be in.
        self.lib = ElementLibrary(resolve_library_root(project_root))
        self._driver: BrowserDriver | ExtensionBrowserDriver | None = None
        self._desktop_driver: DesktopDriver | None = None
        self._desktop_key: str | None = None
        self._image_driver: ImageDriver | None = None
        self._image_key: str | None = None
        self._shotter_driver: ImageDriver | None = None
        self._credential_store: Any | None = None
        self.cdp_url = cdp_url
        self.browser_mode = mode
        self.bridge_url = bridge_url
        self.bridge_token = bridge_token
        #: Session-level notes (e.g. "native 未就绪，回落到 HTTP 桥"). Visible to
        #: callers so a silent 1s probe cost never becomes a mystery.
        self.notes: list[str] = []

    # ------------------------------------------------------------- plumbing

    def _cdp_alive(self, timeout_s: float = CDP_PROBE_S) -> bool:
        """Cheap CDP liveness probe (no Playwright, no side effects)."""
        import urllib.request

        endpoint = f"{self.cdp_url.rstrip('/')}/json/version"
        try:
            with urllib.request.urlopen(endpoint, timeout=timeout_s) as response:
                return int(getattr(response, "status", 200)) == 200
        except OSError:
            return False

    def _native_driver(self, *, probe: bool) -> ExtensionBrowserDriver | None:
        """Build a driver on the native-messaging channel (DESIGN.md §20.5).

        Args:
            probe: True for the ``auto`` sequence (1s budget, silent on failure);
                False for a forced ``browser="native"`` (waits ``NATIVE_ATTACH_S``
                for the extension to redial, then reports why).

        Returns:
            A connected driver, or ``None`` when probing found nothing.
        """
        from elementrpa.native.client import NativeMessagingClient

        client = NativeMessagingClient(
            probe_timeout_s=NATIVE_PROBE_S if probe else NATIVE_ATTACH_S
        )
        driver = ExtensionBrowserDriver(
            self.bridge_url,
            self.bridge_token,
            autostart=False,
            client=client,
            transport="native",
        )
        if driver.is_alive():
            return driver
        client.close()
        return None

    def _pick_browser_driver(self) -> BrowserDriver | ExtensionBrowserDriver:
        """Choose the channel for this session (DESIGN.md §19.5, §20.5).

        ``auto`` order is CDP → native → HTTP; every fallback leaves a note so the
        probe cost is explainable afterwards.

        Raises:
            ContextGone: ``auto`` found no channel (message lists all three
                fixes), or an explicit channel cannot be opened.
        """
        if self.browser_mode == "cdp":
            return BrowserDriver(self.cdp_url)
        if self.browser_mode == "extension":
            return ExtensionBrowserDriver(
                self.bridge_url, self.bridge_token, autostart=True
            )
        if self.browser_mode == "native":
            native = self._native_driver(probe=False)
            if native is not None:
                return native
            raise ContextGone(
                "native 通道未就绪：host 没有连上\n"
                "  → `elementrpa native install` 注册 host，然后**重启 Chrome**\n"
                "  → chrome://extensions 确认 elementRPA bridge 0.4.0 已启用\n"
                "  → 自检：`elementrpa native info`\n"
                '  → 或改用 browser="extension"（HTTP 桥，不需要 host 注册）'
            )

        if self._cdp_alive():
            return BrowserDriver(self.cdp_url)

        native = self._native_driver(probe=True)
        if native is not None:
            return native
        self.notes.append("native 通道未就绪（host 没连上），按序回落到 HTTP 桥")

        extension = ExtensionBrowserDriver(
            self.bridge_url,
            self.bridge_token,
            autostart=False,
            client=None,
        )
        if extension.is_alive():
            return extension
        raise ContextGone(
            "浏览器通道都不通（CDP → native → HTTP 桥都试过）：\n"
            f"  · CDP：{self.cdp_url} 无响应 → 用 poc/browser_poc/start_chrome_debug.bat 启动\n"
            "  · native：host 没连上 → `elementrpa native install` 后重启 Chrome\n"
            f"  · HTTP：{self.bridge_url} 无桥 → `elementrpa bridge serve`\n"
            '  → 或显式指定 browser="cdp" / "native" / "extension"'
        )

    @property
    def browser(self) -> BrowserDriver | ExtensionBrowserDriver:
        """Lazily connected browser driver (attach happens on first use)."""
        if self._driver is None:
            self._driver = self._pick_browser_driver()
            self._driver.connect()
        return self._driver

    @property
    def transport(self) -> str:
        """Which browser channel is serving this session.

        Returns ``"cdp"`` / ``"native"`` / ``"extension"`` once resolved, and
        ``"unknown"`` for an unresolved ``auto`` (asking must not open a
        connection).
        """
        if self._driver is None:
            if self.browser_mode in ("cdp", "native", "extension"):
                return self.browser_mode
            return "unknown"
        return getattr(self._driver, "transport", "cdp")

    @property
    def desktop(self) -> DesktopDriver:
        """Driver of the most recently used desktop window.

        Raises:
            DesktopUnavailable: No desktop target has been used in this session
                (or the backend is unavailable on this machine).
        """
        if self._desktop_driver is None:
            raise UnsupportedAction(
                "desktop 属性",
                "会话",
                "尚未定位过任何桌面元素",
                "先调用一次桌面元素动作，驱动会按 target.app 自动挂接窗口",
            )
        return self._desktop_driver

    def _desktop(self, target: Target) -> DesktopDriver:
        """Return a driver attached to ``target.app``, reused per selector.

        Desktop windows are identified by the ``app`` selector, so consecutive
        actions on the same window share one driver — and therefore one control
        tree dump (see :class:`DesktopDriver`).

        Args:
            target: Desktop target; ``app.window_title`` / ``app.window_re``
                picks the window.

        Returns:
            A driver bound to that window.

        Raises:
            DesktopUnavailable: Backend not usable on this machine.
            WindowNotFound: No window matched the selector.
        """
        app = target.app or {}
        key = f"{app.get('window_title')!r}|{app.get('window_re')!r}"
        if self._desktop_driver is None or self._desktop_key != key:
            if self._desktop_driver is not None:
                self._desktop_driver.close()
            self._desktop_driver = DesktopDriver.for_target(target)
            self._desktop_key = key
        return self._desktop_driver

    def _image(self, target: Target) -> ImageDriver:
        """Return an image driver rooted at the target's library folder.

        ``templates[].file`` is relative to the element YAML (DESIGN.md §4), so
        the driver is rebuilt whenever the folder changes — templates of two
        groups must not be resolved against each other.

        Args:
            target: Image target that must be registered in this library.

        Returns:
            A driver whose ``base_dir`` is the target's group folder.

        Raises:
            TargetNotFound: The target is not part of this library (an image
                target cannot be resolved without knowing where its templates
                live).
        """
        base = self.lib.path_of(target).parent
        key = str(base)
        if self._image_driver is None or self._image_key != key:
            if self._image_driver is not None:
                self._image_driver.close()
            self._image_driver = ImageDriver(base)
            self._image_key = key
        return self._image_driver

    def _image_fallback(
        self, target: Target
    ) -> tuple[Target, Strategy, int] | None:
        """Resolve the tail ``image`` strategy of a browser/desktop target.

        Args:
            target: Target whose chain may end with a cross-library fallback.

        Returns:
            ``(image_target, strategy, index)`` when the chain ends with an
            ``image`` strategy, otherwise ``None``.

        Raises:
            TargetNotFound: The ``ref`` points at an id this library does not
                know (a dangling fallback would otherwise look like a timeout).
        """
        if not target.strategies:
            return None
        index = len(target.strategies) - 1
        strategy = target.strategies[index]
        if strategy.engine is not Engine.IMAGE or not strategy.ref:
            return None
        return self.lib.get(strategy.ref), strategy, index

    def _fallback_timeout(self, strategy: Strategy) -> int:
        """Image-fallback budget: the strategy's own, else the default."""
        return strategy.timeout or DEFAULT_FALLBACK_TIMEOUT_MS

    def _click_by_image(
        self,
        target: Target,
        *,
        cause: LocateTimeout,
        button: str = "left",
        double: bool = False,
    ) -> ActionResult:
        """Click through the tail image strategy after the semantic chain failed.

        Args:
            target: Browser/desktop target that timed out.
            cause: The ``LocateTimeout`` to re-raise when there is no fallback.
            button: Requested mouse button (only ``left`` is supported).
            double: Double-click flag (also unsupported here).

        Returns:
            ActionResult whose ``engine`` is ``image`` and whose
            ``strategy_index`` points at the fallback position.

        Raises:
            LocateTimeout: No ``image`` strategy at the tail.
            UnsupportedAction: Non-left / double click requested.
        """
        fallback = self._image_fallback(target)
        if fallback is None:
            raise cause
        if button != "left" or double:
            raise UnsupportedAction(
                "click",
                "图像兜底",
                f"button={button!r} / double={double}",
                "像素兜底只有左键单击；双击请在元素库拆成两次 click",
            )
        image_target, strategy, index = fallback
        result = self._image(image_target).click(
            image_target, timeout_ms=self._fallback_timeout(strategy)
        )
        return ActionResult(
            action="click",
            target=target.name,
            engine=Engine.IMAGE.value,
            strategy_index=index,
            matched=result.matched,
            elapsed_ms=result.elapsed_ms,
            warnings=[f"语义定位超时，已用图片兜底（{image_target.id}）"],
        )

    def _count_by_image(
        self, target: Target, *, cause: LocateTimeout | None = None
    ) -> int:
        """Count through the tail image strategy.

        Called either after a ``LocateTimeout`` (browser chain) or when the UIA
        chain reported zero matches — desktop ``count`` answers 0 instead of
        raising, so it needs the extra nudge to reach the fallback.

        Args:
            target: Browser/desktop target whose chain ends with ``image``.
            cause: Original timeout to re-raise when there is no fallback.

        Returns:
            Number of template matches (0 when no fallback is declared).
        """
        fallback = self._image_fallback(target)
        if fallback is None:
            if cause is not None:
                raise cause
            return 0
        image_target, _, _ = fallback
        return self._image(image_target).count(image_target)

    @property
    def elements(self) -> GroupView:
        """Object view over the library, bound to this session.

        Every leaf is an :class:`ElementProxy` with ``click`` / ``input`` /
        ``read`` / ``query`` / ``bind`` methods::

            rpa.elements.browser.poc.login.登录按钮.click()
            rpa.elements.browser.poc.orders.订单行_编辑按钮.bind(order_no="SO-1").click()
        """
        return GroupView(self.lib, (), lambda target: ElementProxy(self, target))

    def el(self, target: Any, /, **params: Any) -> ElementProxy:
        """Wrap a library reference (or target) as an action-capable element.

        Args:
            target: Path string, id, ``Target`` or ``ElementProxy``.
            **params: Values for ``{{name}}`` placeholders (optional).

        Returns:
            A proxy exposing ``click`` / ``input`` / ``read`` / ``query``.

        Raises:
            TypeError: When a resolved handle is passed in.
        """
        resolved = self._resolve(target)
        if isinstance(resolved, (BrowserHandle, ExtensionHandle, DesktopHandle)):
            raise TypeError("el() expects a library target, not a resolved handle")
        return ElementProxy(self, render_target(resolved, params))

    def _resolve(
        self, target: Any
    ) -> Target | BrowserHandle | ExtensionHandle | DesktopHandle:
        """Normalise a polymorphic reference into a target or handle.

        Args:
            target: Path string, id, ``Target``, ``ElementProxy`` or handle.

        Returns:
            The resolved object.

        Raises:
            TypeError: For unsupported reference types.
            TargetNotFound: When a string reference cannot be resolved.
        """
        if isinstance(target, ElementProxy):
            return target.target
        if isinstance(target, (Target, BrowserHandle, ExtensionHandle, DesktopHandle)):
            return target
        if isinstance(target, str):
            return self.lib.get(target)
        raise TypeError(f"unsupported target reference: {type(target)!r}")

    # -------------------------------------------------------------- actions

    def target(self, target: Any, /, **params: Any) -> Target:
        """Bind parameter values and return a concrete target.

        Useful when the same parameterised element is used repeatedly: bind
        once, then pass the result to ``click`` / ``input`` / ``read``.

        Args:
            target: Library reference (path / id / Target).
            **params: Values for ``{{name}}`` placeholders.

        Returns:
            A rendered copy of the target (the library record is untouched).

        Raises:
            TypeError: When a resolved handle carries no target to render.
            MissingParam: When a placeholder has no value and no default.

        Example:
            >>> edit = rpa.target("browser/采购/订单/订单行-编辑", order_no="SO-001")
            >>> rpa.click(edit)
        """
        resolved = self._resolve(target)
        if isinstance(resolved, (BrowserHandle, ExtensionHandle, DesktopHandle)):
            raise TypeError("target() expects a library target, not a resolved handle")
        return render_target(resolved, params)

    def click(
        self,
        target: Any,
        *,
        button: str = "left",
        double: bool = False,
        timeout_ms: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> ActionResult:
        """Click a target; ``params`` fills ``{{name}}`` placeholders.

        Browser targets honour ``button`` / ``double``. The desktop driver
        performs a single left click (Invoke, falling back to a coordinate
        click) and rejects the other options instead of ignoring them. Image
        targets, and browser/desktop targets whose chain ends with an ``image``
        strategy, are clicked at the centre of the template rectangle
        (DESIGN.md §14).
        """
        resolved = self._resolve(target)
        if isinstance(resolved, DesktopHandle):
            return resolved.click()
        if _is_desktop(resolved):
            if button != "left" or double:
                raise UnsupportedAction(
                    "click",
                    "桌面",
                    f"button={button!r} / double={double}",
                    "UIA 只有单击；需要双击请在元素库改用两次 click 或扩展驱动",
                )
            rendered = render_target(resolved, params)
            try:
                return self._desktop(rendered).click(
                    rendered, timeout_ms=_desktop_timeout(timeout_ms)
                )
            except LocateTimeout as exc:
                return self._click_by_image(
                    rendered, cause=exc, button=button, double=double
                )
        if _is_image(resolved):
            rendered = render_target(resolved, params)
            return self._image(rendered).click(rendered, timeout_ms=timeout_ms)
        if isinstance(resolved, BrowserHandle):
            return self.browser.click(
                resolved,
                button=button,
                double=double,
                timeout_ms=timeout_ms,
                params=params,
            )
        ref = self._browser_ref(resolved, "click")
        try:
            return self.browser.click(
                ref,
                button=button,
                double=double,
                timeout_ms=timeout_ms,
                params=params,
            )
        except LocateTimeout as exc:
            return self._click_by_image(
                render_target(ref, params), cause=exc, button=button, double=double
            )

    def input(
        self,
        target: Any,
        text: str,
        *,
        clear: bool = True,
        timeout_ms: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> ActionResult:
        """Type ``text`` into a target (CJK-safe via Playwright fill).

        Desktop targets always replace the existing value (``ValuePattern``
        wins over keystrokes), so ``clear=False`` has no effect there.
        """
        resolved = self._resolve(target)
        if isinstance(resolved, DesktopHandle):
            return resolved.input(text)
        if _is_desktop(resolved):
            rendered = render_target(resolved, params)
            return self._desktop(rendered).input(
                rendered, text, timeout_ms=_desktop_timeout(timeout_ms)
            )
        ref = self._browser_ref(resolved, "input")
        return self.browser.input(
            ref,
            text,
            clear=clear,
            timeout_ms=timeout_ms,
            params=params,
        )

    def read(
        self,
        target: Any,
        *,
        timeout_ms: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> str:
        """Read a target's value or visible text.

        Desktop reads tolerate ambiguity (the first match wins) because a read
        has no side effect; ``click`` / ``input`` still require a unique match.
        """
        resolved = self._resolve(target)
        if isinstance(resolved, DesktopHandle):
            return resolved.read()
        if _is_desktop(resolved):
            rendered = render_target(resolved, params)
            return self._desktop(rendered).read(
                rendered, timeout_ms=_desktop_timeout(timeout_ms)
            )
        ref = self._browser_ref(resolved, "read")
        return self.browser.read(ref, timeout_ms=timeout_ms, params=params)

    def count(
        self,
        target: Any,
        *,
        timeout_ms: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> int:
        """Return how many controls / elements the target currently matches.

        Desktop targets report the first strategy that hits (see
        :meth:`DesktopDriver.count`); image targets match their template on
        screen (see :meth:`ImageDriver.count`); browser targets locate normally
        and report the match count of the winning strategy.
        """
        resolved = self._resolve(target)
        if isinstance(resolved, DesktopHandle):
            return 1
        if _is_desktop(resolved):
            rendered = render_target(resolved, params)
            matched = self._desktop(rendered).count(rendered)
            if matched == 0 and self._image_fallback(rendered) is not None:
                return self._count_by_image(rendered)
            return matched
        if _is_image(resolved):
            rendered = render_target(resolved, params)
            return self._image(rendered).count(rendered)
        if isinstance(resolved, BrowserHandle):
            return resolved.count()
        ref = self._browser_ref(resolved, "count")
        try:
            handle = self.browser.locate(ref, timeout_ms=timeout_ms, params=params)
        except LocateTimeout as exc:
            return self._count_by_image(render_target(ref, params), cause=exc)
        return handle.count()

    def query(
        self,
        target: Any,
        *,
        timeout_ms: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> BrowserCollection:
        """Return a lazy collection for a multi-match target (``expect: many``)."""
        resolved = self._resolve(target)
        if isinstance(resolved, (BrowserHandle, ExtensionHandle, DesktopHandle)):
            raise TypeError("query() expects a library target, not a resolved handle")
        ref = self._browser_ref(resolved, "query")
        return self.browser.query(ref, timeout_ms=timeout_ms, params=params)

    def wait(
        self,
        target: Any,
        *,
        state: str = "appear",
        timeout_ms: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> None:
        """Wait until a target appears / disappears / is enabled / is stable.

        Browser targets honour every state; desktop and image targets only
        ``appear`` / ``disappear`` — pixels and UIA expose no trustworthy
        "enabled" semantics (DESIGN.md §16.7).
        """
        resolved = self._resolve(target)
        if _is_desktop(resolved) or _is_image(resolved):
            self._wait_screen(
                render_target(resolved, params),
                state=state,
                timeout_ms=timeout_ms,
            )
            return
        ref = self._browser_ref(resolved, "wait")
        self.browser.wait(ref, state=state, timeout_ms=timeout_ms, params=params)

    def assert_that(
        self,
        target: Any,
        condition: str,
        *,
        value: Any | None = None,
        timeout_ms: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> None:
        """Assert a condition on a target (``exists`` / ``visible`` / ``count`` …)."""
        resolved = self._resolve(target)
        if _is_desktop(resolved) or _is_image(resolved):
            self._assert_screen(
                render_target(resolved, params),
                condition,
                value=value,
                timeout_ms=timeout_ms,
            )
            return
        ref = self._browser_ref(resolved, "assert_that")
        self.browser.assert_that(
            ref,
            condition,
            value=value,
            timeout_ms=timeout_ms,
            params=params,
        )

    def scroll(self, target_or_direction: Any, amount: int = 500) -> None:
        """Scroll the page (``"down"``) or bring an element into view."""
        if isinstance(target_or_direction, str) and target_or_direction.lower() in (
            "up",
            "down",
            "left",
            "right",
        ):
            self.browser.scroll(target_or_direction, amount)
            return
        ref = self._to_target(target_or_direction, "scroll")
        self.browser.scroll(ref, amount)

    def screenshot(
        self,
        target: Any,
        *,
        timeout_ms: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> bytes:
        """Capture a target as PNG bytes (browser / desktop / image).

        Desktop and image targets have no native screenshot API, so the located
        rectangle is cropped from the screen instead — which is also what a flow
        needs for a failure screenshot (DESIGN.md §16.4).
        """
        resolved = self._resolve(target)
        if _is_desktop(resolved) or _is_image(resolved):
            return self._screen_png(render_target(resolved, params))
        ref = self._browser_ref(resolved, "screenshot")
        return self.browser.screenshot(ref, timeout_ms=timeout_ms, params=params)

    def switch_tab(
        self,
        *,
        title: str | None = None,
        url: str | None = None,
        index: int | None = None,
    ) -> None:
        """Select the tab later actions operate on."""
        self.browser.use_tab(title=title, url=url, index=index)

    def tabs(self) -> list[dict[str, str]]:
        """Describe the open tabs (title + url)."""
        return self.browser.tabs()

    def _browser_ref(
        self,
        resolved: Target | BrowserHandle | ExtensionHandle | DesktopHandle,
        action: str,
    ) -> Target | BrowserHandle | ExtensionHandle:
        """Return the reference when the browser driver can serve ``action``.

        Args:
            resolved: Result of :meth:`_resolve`.
            action: Action name, used in the error message.

        Returns:
            The same reference, narrowed to browser-compatible types.

        Raises:
            UnsupportedAction: The reference belongs to the desktop or image
                kind, neither of which implements ``action``.
        """
        if isinstance(resolved, DesktopHandle) or _is_desktop(resolved):
            raise UnsupportedAction(
                action,
                "桌面",
                "该动作只由浏览器驱动实现",
                "桌面支持 click / input / read / count / screenshot / wait / assert_that；"
                "query / scroll / switch_tab 仅浏览器",
            )
        if isinstance(resolved, Target) and resolved.kind is Kind.IMAGE:
            raise UnsupportedAction(
                action,
                "图像",
                "图片目标只支持 count / click / screenshot / wait / assert_that",
                "input / read 需要语义定位；请改用浏览器 / 桌面元素",
            )
        return resolved

    def _shotter(self) -> ImageDriver:
        """Shared capture driver for cropped snapshots (base dir is irrelevant)."""
        if self._shotter_driver is None:
            self._shotter_driver = ImageDriver(".")
        return self._shotter_driver

    def _screen_png(self, target: Target) -> bytes:
        """PNG of a desktop / image target; full screen when it cannot be found."""
        if _is_desktop(target):
            handle = self._desktop(target).locate_first(target)
        else:
            handle = self._image(target).locate_first(target)
        return self._shotter().png_bytes(handle.rect if handle is not None else None)

    def _wait_screen(
        self, target: Target, *, state: str, timeout_ms: int | None
    ) -> None:
        """Poll until a desktop / image target appears or disappears.

        Raises:
            UnsupportedAction: For states that need semantics pixels lack.
            LocateTimeout: The state never held before the deadline.
        """
        if state not in SCREEN_WAIT_STATES:
            raise UnsupportedAction(
                "wait",
                _kind_label(target),
                f"state={state!r}",
                "桌面 / 图片只能等 appear 或 disappear；enabled / stable 需要语义信息",
            )
        timeout = (timeout_ms or DESKTOP_TIMEOUT_MS) / 1000
        deadline = time.monotonic() + timeout
        while True:
            matched = self.count(target)
            if bool(matched) is (state == "appear"):
                return
            if time.monotonic() >= deadline:
                raise LocateTimeout(
                    target.name,
                    [
                        f"等待 {state} 超时（当前匹配 {matched} 个，预算 {timeout:.1f}s）",
                        "确认目标窗口已打开、界面已就绪，或放宽 timeout_ms",
                    ],
                    timeout,
                )
            time.sleep(SCREEN_POLL_S)

    def _assert_screen(
        self,
        target: Target,
        condition: str,
        *,
        value: Any | None,
        timeout_ms: int | None,
    ) -> None:
        """Poll an ``assert_that`` condition for a desktop / image target."""
        if condition not in SCREEN_CONDITIONS:
            raise UnsupportedAction(
                "assert_that",
                _kind_label(target),
                f"condition={condition!r}",
                f"桌面 / 图片支持：{', '.join(SCREEN_CONDITIONS)}",
            )
        timeout = (timeout_ms or DESKTOP_TIMEOUT_MS) / 1000
        deadline = time.monotonic() + timeout
        while True:
            matched = self.count(target)
            if _screen_condition_holds(condition, matched, value):
                return
            if time.monotonic() >= deadline:
                raise AssertionFailed(
                    target.name,
                    condition,
                    f"当前匹配 {matched} 个，期望 {value!r}（预算 {timeout:.1f}s）",
                )
            time.sleep(SCREEN_POLL_S)

    def _to_target(self, target: Any, action: str = "action") -> Target:
        """Resolve a browser reference that must be a library target."""
        resolved = self._resolve(target)
        if isinstance(resolved, (BrowserHandle, ExtensionHandle, DesktopHandle)):
            raise TypeError("this action needs a library target, not a resolved handle")
        return self._browser_ref(resolved, action)

    def cred(self, name: str) -> str:
        """Return a stored credential (DESIGN.md §17.2).

        Args:
            name: Credential name as registered with ``elementrpa cred set``.

        Returns:
            The secret, for passing straight into :meth:`input` etc.

        Raises:
            CredentialMissing: The name is not stored (message lists the rest).
            CredentialUnavailable: DPAPI is unusable or the file is corrupt.
        """
        if self._credential_store is None:
            from elementrpa.core.credentials import CredentialStore

            self._credential_store = CredentialStore()
        return self._credential_store.require(name)

    def goto(self, url: str) -> None:
        """Navigate the active tab."""
        self.browser.goto(url)

    # ------------------------------------------------------------ lifecycle

    def close(self) -> None:
        """Detach from the browser, drop desktop window caches, release capture.

        Chrome, the extension and the target applications keep running. When the
        driver started its own bridge, that bridge is stopped too (the extension
        simply keeps polling nothing).
        """
        if self._driver is not None:
            self._driver.close()
            self._driver = None
        if self._desktop_driver is not None:
            self._desktop_driver.close()
            self._desktop_driver = None
            self._desktop_key = None
        if self._image_driver is not None:
            self._image_driver.close()
            self._image_driver = None
        if self._shotter_driver is not None:
            self._shotter_driver.close()
            self._shotter_driver = None
            self._image_key = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
