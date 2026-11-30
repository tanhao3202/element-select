"""RPA facade: library + drivers behind one small API (DESIGN.md §5).

Scripts only ever touch :class:`RPA`; target references are polymorphic
(``"browser/group/name"`` path string, id, ``Target`` or a resolved handle).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Self

from elementrpa.core.errors import UnsupportedAction
from elementrpa.core.models import Kind, Target
from elementrpa.core.render import render_target
from elementrpa.core.result import ActionResult
from elementrpa.drivers.browser import (
    DEFAULT_CDP_URL,
    BrowserCollection,
    BrowserDriver,
    BrowserHandle,
)
from elementrpa.drivers.desktop import DesktopDriver, DesktopHandle
from elementrpa.drivers.image import ImageDriver
from elementrpa.library.library import ElementLibrary, GroupView
from elementrpa.paths import resolve_library_root

#: Locate timeout used for desktop targets when the caller does not pass one.
DESKTOP_TIMEOUT_MS = 5000


def _is_desktop(resolved: Any) -> bool:
    """True when the resolved reference is a desktop library target."""
    return isinstance(resolved, Target) and resolved.kind is Kind.DESKTOP


def _is_image(resolved: Any) -> bool:
    """True when the resolved reference is an image library target."""
    return isinstance(resolved, Target) and resolved.kind is Kind.IMAGE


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

    Example:
        >>> with RPA("D:/Project/demo") as rpa:
        ...     rpa.goto("file:///.../test_page.html")
        ...     result = rpa.click("browser/poc/login/登录按钮")
        ...     print(result.engine, result.strategy_index)
    """

    def __init__(
        self,
        project_root: str | Path | None = None,
        *,
        cdp_url: str = DEFAULT_CDP_URL,
    ) -> None:
        base = Path(project_root) if project_root is not None else Path.cwd()
        self.lib = ElementLibrary(resolve_library_root(base))
        self._driver = BrowserDriver(cdp_url)
        self._desktop_driver: DesktopDriver | None = None
        self._desktop_key: str | None = None
        self._image_driver: ImageDriver | None = None
        self._image_key: str | None = None
        self.cdp_url = cdp_url

    # ------------------------------------------------------------- plumbing

    @property
    def browser(self) -> BrowserDriver:
        """Lazily connected browser driver (attach happens on first use)."""
        self._driver.connect()
        return self._driver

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
        if isinstance(resolved, (BrowserHandle, DesktopHandle)):
            raise TypeError("el() expects a library target, not a resolved handle")
        return ElementProxy(self, render_target(resolved, params))

    def _resolve(self, target: Any) -> Target | BrowserHandle | DesktopHandle:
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
        if isinstance(target, (Target, BrowserHandle, DesktopHandle)):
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
        if isinstance(resolved, (BrowserHandle, DesktopHandle)):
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
        click) and rejects the other options instead of ignoring them.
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
            return self._desktop(rendered).click(
                rendered, timeout_ms=_desktop_timeout(timeout_ms)
            )
        ref = self._browser_ref(resolved, "click")
        return self.browser.click(
            ref,
            button=button,
            double=double,
            timeout_ms=timeout_ms,
            params=params,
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
            return self._desktop(rendered).count(rendered)
        if _is_image(resolved):
            rendered = render_target(resolved, params)
            return self._image(rendered).count(rendered)
        ref = self._browser_ref(resolved, "count")
        handle = self.browser.locate(ref, timeout_ms=timeout_ms, params=params)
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
        if isinstance(resolved, (BrowserHandle, DesktopHandle)):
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
        """Wait until a target appears / disappears / is enabled / is stable."""
        ref = self._to_target(target, "wait")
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
        ref = self._to_target(target, "assert_that")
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
        """Capture a target as PNG bytes (used by the picker's grab flow)."""
        ref = self._browser_ref(self._resolve(target), "screenshot")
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
        self, resolved: Target | BrowserHandle | DesktopHandle, action: str
    ) -> Target | BrowserHandle:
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
                "桌面驱动目前只支持 click / input / read / count",
            )
        if isinstance(resolved, Target) and resolved.kind is Kind.IMAGE:
            raise UnsupportedAction(
                action,
                "图像",
                "图片目标目前只实现 count / locate（IMG-01）",
                "点击等动作随 IMG-02（图片动作 + 跨库兜底）补齐；"
                "现在可先用 rpa.count(图片元素) 校验定位",
            )
        return resolved

    def _to_target(self, target: Any, action: str = "action") -> Target:
        """Resolve a browser reference that must be a library target."""
        resolved = self._resolve(target)
        if isinstance(resolved, (BrowserHandle, DesktopHandle)):
            raise TypeError("this action needs a library target, not a resolved handle")
        return self._browser_ref(resolved, action)

    def goto(self, url: str) -> None:
        """Navigate the active tab."""
        self.browser.goto(url)

    # ------------------------------------------------------------ lifecycle

    def close(self) -> None:
        """Detach from the browser, drop desktop window caches, release capture.

        Chrome and the target applications keep running.
        """
        self._driver.close()
        if self._desktop_driver is not None:
            self._desktop_driver.close()
            self._desktop_driver = None
            self._desktop_key = None
        if self._image_driver is not None:
            self._image_driver.close()
            self._image_driver = None
            self._image_key = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
