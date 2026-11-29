"""RPA facade: library + drivers behind one small API (DESIGN.md §5).

Scripts only ever touch :class:`RPA`; target references are polymorphic
(``"browser/group/name"`` path string, id, ``Target`` or a resolved handle).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Self

from elementrpa.core.models import Target
from elementrpa.core.render import render_target
from elementrpa.core.result import ActionResult
from elementrpa.drivers.browser import (
    DEFAULT_CDP_URL,
    BrowserCollection,
    BrowserDriver,
    BrowserHandle,
)
from elementrpa.library.library import ElementLibrary, GroupView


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

    def query(self, **kwargs: Any) -> BrowserCollection:
        """Return a lazy collection (see :meth:`RPA.query`)."""
        return self._rpa.query(self._target, **kwargs)

    def bind(self, **params: Any) -> ElementProxy:
        """Return a copy with ``{{name}}`` parameters pre-filled."""
        return ElementProxy(self._rpa, render_target(self._target, params))


def _resolve_library_root(base: Path) -> Path:
    """Resolve the actual ``library/`` directory from a project root.

    Args:
        base: Project root, or the ``library`` directory itself.

    Returns:
        The path to the library directory (existence is validated by
        :class:`ElementLibrary`).
    """
    candidate = base / "library"
    if candidate.is_dir():
        return candidate
    if base.name == "library" and base.is_dir():
        return base
    return candidate


class RPA:
    """Entry point for automation scripts.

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
        self.lib = ElementLibrary(_resolve_library_root(base))
        self._driver = BrowserDriver(cdp_url)
        self.cdp_url = cdp_url

    # ------------------------------------------------------------- plumbing

    @property
    def browser(self) -> BrowserDriver:
        """Lazily connected browser driver (attach happens on first use)."""
        self._driver.connect()
        return self._driver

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
            TypeError: When a resolved browser handle is passed in.
        """
        resolved = self._resolve(target)
        if isinstance(resolved, BrowserHandle):
            raise TypeError("el() expects a library target, not a resolved handle")
        return ElementProxy(self, render_target(resolved, params))

    def _resolve(self, target: Any) -> Target | BrowserHandle:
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
        if isinstance(target, (Target, BrowserHandle)):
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
        if isinstance(resolved, BrowserHandle):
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
        """Click a target; ``params`` fills ``{{name}}`` placeholders."""
        return self.browser.click(
            self._resolve(target),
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
        """Type ``text`` into a target (CJK-safe via Playwright fill)."""
        return self.browser.input(
            self._resolve(target),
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
        """Read a target's value or visible text."""
        return self.browser.read(
            self._resolve(target), timeout_ms=timeout_ms, params=params
        )

    def query(
        self,
        target: Any,
        *,
        timeout_ms: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> BrowserCollection:
        """Return a lazy collection for a multi-match target (``expect: many``)."""
        resolved = self._resolve(target)
        if isinstance(resolved, BrowserHandle):
            raise TypeError("query() expects a library target, not a resolved handle")
        return self.browser.query(resolved, timeout_ms=timeout_ms, params=params)

    def goto(self, url: str) -> None:
        """Navigate the active tab."""
        self.browser.goto(url)

    # ------------------------------------------------------------ lifecycle

    def close(self) -> None:
        """Detach from the browser (Chrome keeps running)."""
        self._driver.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
