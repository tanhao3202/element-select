"""Browser driver: CDP attach + strategy-chain resolution (DESIGN.md §2/§5).

The driver owns the Playwright connection and translates library ``Target``
objects into concrete Playwright locators, trying the strategy chain in order
and falling back only when a strategy matches nothing.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator, Mapping
from typing import Any

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Locator,
    Page,
    sync_playwright,
)
from playwright.sync_api import (
    Error as PlaywrightError,
)

from elementrpa.core.errors import (
    ActionFailed,
    AssertionFailed,
    ContextGone,
    ContextMismatch,
    LocateTimeout,
)
from elementrpa.core.models import Engine, Expect, Kind, MatchMode, Strategy, Target
from elementrpa.core.render import render_target
from elementrpa.core.result import ActionResult
from elementrpa.drivers.pick_script import PICK_SCRIPT

DEFAULT_CDP_URL = "http://127.0.0.1:9222"
DEFAULT_TIMEOUT_MS = 10_000
POLL_INTERVAL_S = 0.25

# Implicit ARIA roles used when the element has no explicit role attribute.
IMPLICIT_ROLES: dict[str, str] = {
    "button": "button",
    "a": "link",
    "select": "combobox",
    "textarea": "textbox",
    "img": "img",
    "h1": "heading",
    "h2": "heading",
    "h3": "heading",
    "h4": "heading",
    "h5": "heading",
    "h6": "heading",
    "ul": "list",
    "ol": "list",
    "li": "listitem",
    "table": "table",
    "tr": "row",
    "td": "cell",
    "th": "columnheader",
}

INPUT_TYPE_ROLES: dict[str, str] = {
    "button": "button",
    "submit": "button",
    "reset": "button",
    "checkbox": "checkbox",
    "radio": "radio",
    "text": "textbox",
    "search": "textbox",
    "email": "textbox",
    "tel": "textbox",
    "url": "textbox",
}

# Engine preference for candidate ordering (lower = tried earlier).
ENGINE_RANK: dict[str, int] = {
    "role": 0,
    "label": 1,
    "placeholder": 2,
    "test_id": 3,
    "text": 4,
    "css": 5,
    "xpath": 6,
}


def _glob_to_regex(pattern: str) -> str:
    """Translate a shell-style glob into a JS-compatible anchored regex.

    ``fnmatch.translate`` is not used because it emits ``\\Z``, which
    JavaScript regex engines do not understand (Playwright compiles Python
    patterns in the page context).

    Args:
        pattern: Glob such as ``SO-*-003`` (``*`` any run, ``?`` one char).

    Returns:
        An anchored regular expression string.
    """
    parts: list[str] = []
    for char in pattern:
        if char == "*":
            parts.append(".*")
        elif char == "?":
            parts.append(".")
        else:
            parts.append(re.escape(char))
    return "^" + "".join(parts) + "$"


def _url_matches(pattern: str, url: str) -> bool:
    """Return whether ``url`` falls inside the scope recorded by the picker.

    ``*`` / ``?`` in the pattern are treated as globs; otherwise the comparison
    is exact on ``scheme://host/path`` and also accepts deeper paths below it
    (``…/orders`` covers ``…/orders/42?tab=1``).

    Args:
        pattern: ``context.url_pattern`` value.
        url: The active page URL.

    Returns:
        True when the page is inside the target's scope.
    """
    if "*" in pattern or "?" in pattern:
        return re.fullmatch(_glob_to_regex(pattern), url) is not None
    base = url.split("#", 1)[0].split("?", 1)[0]
    expected = pattern.rstrip("/")
    return base == expected or base.startswith(expected + "/")


def _is_context_gone(exc: Exception) -> bool:
    """Heuristically detect a dead CDP connection / closed tab."""
    message = str(exc).lower()
    return any(
        marker in message
        for marker in (
            "target page, context or browser has been closed",
            "target closed",
            "has been closed",
            "browser has disconnected",
            "connection closed",
            "websocket",
        )
    )


class BrowserHandle:
    """A resolved element bound to a live Playwright locator.

    Instances are produced by :meth:`BrowserDriver.locate` or
    :meth:`BrowserCollection.nth`; the action layer accepts them directly so a
    located element can be reused without re-resolving the chain.
    """

    __slots__ = ("engine", "locator", "matched", "strategy_index", "target")

    def __init__(
        self,
        locator: Locator,
        *,
        target: Target | None,
        engine: str,
        strategy_index: int,
        matched: int,
    ) -> None:
        self.locator = locator
        self.target = target
        self.engine = engine
        self.strategy_index = strategy_index
        self.matched = matched

    @property
    def name(self) -> str:
        """Human-readable target name for messages."""
        return self.target.name if self.target is not None else "<handle>"

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"BrowserHandle(name={self.name!r}, engine={self.engine!r}, "
            f"strategy_index={self.strategy_index}, matched={self.matched})"
        )


class BrowserCollection:
    """Lazy collection over multiple matched elements (DESIGN.md §5.1).

    ``nth(i)`` re-resolves against the live DOM every call, so iteration stays
    safe when earlier actions mutate the page (e.g. rows being removed).
    """

    def __init__(self, driver: BrowserDriver, locator: Locator, target: Target) -> None:
        self._driver = driver
        self._locator = locator
        self._target = target

    def count(self) -> int:
        """Return the current number of matches (queried live)."""
        return self._locator.count()

    def nth(self, index: int) -> BrowserHandle:
        """Return a handle for the element at ``index`` (live re-query).

        Args:
            index: Zero-based index into the current match set.

        Raises:
            ActionFailed: When the index is out of range (fail fast instead of
                waiting for the action timeout).
        """
        total = self.count()
        if index < 0 or index >= total:
            raise ActionFailed(
                f"index {index} out of range for {self._target.name!r} "
                f"(current count: {total})"
            )
        return BrowserHandle(
            self._locator.nth(index),
            target=self._target,
            engine="collection",
            strategy_index=-1,
            matched=1,
        )

    def texts(self, *, scroll_collect: bool = False, max_rounds: int = 200) -> list[str]:
        """Read matched texts (one round-trip by default).

        Args:
            scroll_collect: Keep scrolling the nearest scrollable ancestor (or
                the window) and collect newly revealed rows — the workaround for
                virtualised lists that only render the visible window.
            max_rounds: Safety cap for the scroll loop.

        Returns:
            Texts in page order, de-duplicated. Identical rows (same text) are
            collapsed, which is the documented limitation of this fast path.
        """
        if not scroll_collect:
            return self._locator.all_inner_texts()

        seen: dict[str, None] = {}
        idle_rounds = 0
        for _ in range(max_rounds):
            before = len(seen)
            for text in self._locator.all_inner_texts():
                seen.setdefault(text, None)
            gained = len(seen) > before

            if not self._scroll_step():
                # The container cannot scroll any further. Virtualised lists may
                # still be rendering the rows revealed by the previous step, so
                # require two consecutive quiet passes before stopping.
                idle_rounds += 1
                if idle_rounds >= 2 and not gained:
                    break
                self._driver.page.wait_for_timeout(150)
                continue

            idle_rounds = 0
            self._driver.page.wait_for_timeout(120)
        return list(seen)

    def _scroll_step(self) -> bool:
        """Scroll one screen forward inside the collection's container.

        Returns:
            True when the container actually moved (more rows may be pending).
        """
        script = """
        el => {
          let node = el;
          while (node && node !== document.body) {
            const style = getComputedStyle(node);
            if (/(auto|scroll)/.test(style.overflowY) &&
                node.scrollHeight > node.clientHeight + 4) {
              const before = node.scrollTop;
              node.scrollTop = Math.min(
                node.scrollHeight,
                node.scrollTop + node.clientHeight * 0.9
              );
              return node.scrollTop !== before;
            }
            node = node.parentElement;
          }
          const before = window.scrollY;
          window.scrollBy(0, window.innerHeight * 0.9);
          return window.scrollY !== before;
        }
        """
        try:
            if self._locator.count() == 0:
                return False
            return bool(self._locator.first.evaluate(script))
        except PlaywrightError:
            return False

    def filter(
        self,
        *,
        has_text: str | None = None,
        has_not_text: str | None = None,
    ) -> BrowserCollection:
        """Narrow the collection with Playwright's built-in ``filter``.

        Args:
            has_text: Keep items containing this text (or matching a regex).
            has_not_text: Drop items containing this text.

        Returns:
            A new lazy collection over the filtered set.
        """
        kwargs: dict[str, Any] = {}
        if has_text is not None:
            kwargs["has_text"] = has_text
        if has_not_text is not None:
            kwargs["has_not_text"] = has_not_text
        locator = self._locator.filter(**kwargs) if kwargs else self._locator
        return BrowserCollection(self._driver, locator, self._target)


    def __len__(self) -> int:
        return self.count()

    def __iter__(self) -> Iterator[BrowserHandle]:
        """Iterate forward (``0 .. count-1``), re-resolving every step.

        Warning:
            Destructive loops (click that removes/disables items) shift later
            indices and may skip elements — use :meth:`iter` with
            ``mutation_safe=True`` instead.
        """
        for index in range(self.count()):
            yield self.nth(index)

    def iter(self, *, mutation_safe: bool = False) -> Iterator[BrowserHandle]:
        """Iterate the collection, optionally defending against mutation.

        Args:
            mutation_safe: When True, iterate **in reverse order** so that
                disabling/removing the current element never shifts the
                remaining (lower-index) ones — the safe pattern for
                "click every row" loops (DESIGN.md §5.1).

        Yields:
            Handles in iteration order.
        """
        if mutation_safe:
            for index in range(self.count() - 1, -1, -1):
                yield self.nth(index)
        else:
            yield from self.__iter__()


class BrowserDriver:
    """Playwright driver attached to a running Chrome via CDP.

    Args:
        cdp_url: CDP endpoint of the debugging Chrome instance.
        default_timeout_ms: Default locate/action timeout in milliseconds.
    """

    def __init__(
        self,
        cdp_url: str = DEFAULT_CDP_URL,
        *,
        default_timeout_ms: int = DEFAULT_TIMEOUT_MS,
    ) -> None:
        self.cdp_url = cdp_url
        self.default_timeout_ms = default_timeout_ms
        self._pw = None
        self._browser: Browser | None = None
        self._active_page: Page | None = None

    # ------------------------------------------------------------- lifecycle

    def _ensure_browser(self) -> Browser:
        """Return a live connection, reconnecting once when it dropped.

        Returns:
            The connected browser.

        Raises:
            ContextGone: When the CDP endpoint cannot be reached.
        """
        if self._browser is not None and self._browser.is_connected():
            return self._browser
        if self._browser is not None:
            self.close()
        self.connect()
        assert self._browser is not None
        return self._browser

    def connect(self) -> None:
        """Attach to the debugging browser (idempotent).

        Raises:
            ContextGone: When the CDP endpoint cannot be reached.
        """
        if self._browser is not None:
            return
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.connect_over_cdp(self.cdp_url)
        except PlaywrightError as exc:
            self._pw.stop()
            self._pw = None
            raise ContextGone(
                f"cannot attach to Chrome at {self.cdp_url}: {exc}\n"
                "→ start it first: poc/browser_poc/start_chrome_debug.bat"
            ) from exc

    def close(self) -> None:
        """Detach from the browser and stop Playwright (Chrome keeps running)."""
        self._active_page = None
        if self._browser is not None:
            try:
                self._browser.close()
            except PlaywrightError:  # already disconnected
                pass
            finally:
                self._browser = None
        if self._pw is not None:
            try:
                self._pw.stop()
            finally:
                self._pw = None

    def _reconnect(self) -> None:
        """Drop the broken connection and attach again (single attempt)."""
        self.close()
        try:
            self.connect()
        except ContextGone as exc:
            raise ContextGone(
                f"browser connection lost and reconnect failed: {exc}"
            ) from exc

    @property
    def context(self) -> BrowserContext:
        """The first browser context (default profile context)."""
        browser = self._ensure_browser()
        if browser.contexts:
            return browser.contexts[0]
        return browser.new_context()

    @property
    def page(self) -> Page:
        """The active tab (explicit via :meth:`use_tab`, else the last opened)."""
        if self._active_page is not None:
            try:
                if not self._active_page.is_closed():
                    return self._active_page
            except PlaywrightError:
                pass
            self._active_page = None
        ctx = self.context
        if ctx.pages:
            return ctx.pages[-1]
        return ctx.new_page()

    def tabs(self) -> list[dict[str, str]]:
        """Describe the currently open tabs (title + url)."""
        described: list[dict[str, str]] = []
        for page in self.context.pages:
            try:
                described.append({"title": page.title(), "url": page.url})
            except PlaywrightError:
                described.append({"title": "", "url": ""})
        return described

    def use_tab(
        self,
        *,
        title: str | None = None,
        url: str | None = None,
        index: int | None = None,
    ) -> Page:
        """Select the tab subsequent actions operate on.

        Args:
            title: Case-insensitive substring of the tab title.
            url: Case-insensitive substring of the tab URL.
            index: Zero-based tab index (takes precedence over title/url).

        Returns:
            The selected page.

        Raises:
            ActionFailed: When no tab matches (message lists the open tabs).
        """
        pages = self.context.pages
        if not pages:
            raise ActionFailed("no open tab in the attached browser")

        if index is not None:
            if index < 0 or index >= len(pages):
                raise ActionFailed(
                    f"tab index {index} out of range (open tabs: {len(pages)})"
                )
            chosen = pages[index]
        else:
            needle_title = (title or "").lower()
            needle_url = (url or "").lower()
            chosen = None
            for page in pages:
                try:
                    page_title = page.title().lower()
                except PlaywrightError:
                    page_title = ""
                if needle_title and needle_title not in page_title:
                    continue
                if needle_url and needle_url not in page.url.lower():
                    continue
                chosen = page
                break
            if chosen is None:
                listed = ", ".join(
                    f"{i}: {item['title']!r} {item['url']}" for i, item in enumerate(self.tabs())
                )
                raise ActionFailed(
                    f"no tab matched title={title!r} url={url!r}; open tabs: {listed}"
                )

        self._active_page = chosen
        return chosen

    def goto(self, url: str) -> Page:
        """Navigate the active tab to ``url`` and return the page."""
        page = self.page
        try:
            page.goto(url)
        except PlaywrightError as exc:
            if _is_context_gone(exc):
                raise ContextGone(f"navigation to {url!r} lost the tab: {exc}") from exc
            raise ContextGone(f"navigation to {url!r} failed: {exc}") from exc
        return page

    # ------------------------------------------------------------- locating

    def _match_pattern(self, strategy: Strategy) -> re.Pattern[str] | None:
        """Build a regex for ``match: regex`` / ``match: glob`` strategies.

        Args:
            strategy: Strategy whose ``value`` carries the pattern.

        Returns:
            A compiled pattern, or ``None`` when the strategy has no regex-ish
            match mode.

        Raises:
            ActionFailed: When the pattern cannot be compiled.
        """
        if strategy.match not in (MatchMode.REGEX, MatchMode.GLOB):
            return None
        raw = str(strategy.value)
        if strategy.match is MatchMode.GLOB:
            raw = _glob_to_regex(raw)
        try:
            return re.compile(raw)
        except re.error as exc:
            raise ActionFailed(f"invalid {strategy.match.value} pattern {raw!r}: {exc}") from exc

    def _build_locator(self, strategy: Strategy, root: Any | None = None) -> Locator:
        """Map one strategy to a Playwright locator.

        Args:
            strategy: Strategy from the target chain (already parameter-rendered).
            root: Page or FrameLocator to search in; defaults to the active page.

        Returns:
            A locator (not yet resolved).

        Raises:
            ActionFailed: For engines the browser driver cannot handle, or when
                a match mode is not applicable to the engine.
        """
        scope = root if root is not None else self.page
        engine = strategy.engine
        value = strategy.value
        pattern = self._match_pattern(strategy)

        if engine is Engine.ROLE:
            kwargs = dict(value) if isinstance(value, dict) else {"role": str(value)}
            if pattern is not None:
                if "name" not in kwargs:
                    raise ActionFailed(
                        "role strategy needs a 'name' to use match: "
                        f"{strategy.match.value}"
                    )
                kwargs["name"] = pattern
                kwargs.pop("exact", None)
            elif strategy.match is MatchMode.EXACT:
                kwargs.setdefault("exact", True)
            elif strategy.match is MatchMode.CONTAINS:
                kwargs.setdefault("exact", False)
            return scope.get_by_role(**kwargs)

        if engine in (Engine.TEXT, Engine.LABEL, Engine.PLACEHOLDER):
            getter = {
                Engine.TEXT: scope.get_by_text,
                Engine.LABEL: scope.get_by_label,
                Engine.PLACEHOLDER: scope.get_by_placeholder,
            }[engine]
            if pattern is not None:
                return getter(pattern)
            return getter(str(value), exact=strategy.match is MatchMode.EXACT)

        if engine is Engine.CSS:
            if pattern is not None:
                raise ActionFailed(
                    f"css does not support match: {strategy.match.value}; "
                    "use attribute prefixes ([id^=…]) or switch to text/role"
                )
            return scope.locator(f"css={value}")
        if engine is Engine.XPATH:
            if pattern is not None:
                raise ActionFailed(
                    f"xpath does not support match: {strategy.match.value}; "
                    "write the predicate directly in the XPath expression"
                )
            return scope.locator(f"xpath={value}")
        if engine is Engine.TEST_ID:
            return scope.get_by_test_id(str(value))
        raise ActionFailed(
            f"engine {engine.value!r} is not supported by the browser driver "
            "(image engines are resolved by the image library driver)"
        )

    def _root_for(self, target: Target) -> Any:
        """Return the page or nested FrameLocator a target lives in.

        ``context.frame_path`` lists iframe selectors outermost-first; each one
        becomes a ``frame_locator`` step, so nested frames need no switching.

        Args:
            target: Target whose ``context.frame_path`` is honoured.

        Returns:
            A ``Page`` or ``FrameLocator`` accepted by :meth:`_build_locator`.
        """
        root: Any = self.page
        context = target.context
        for selector in context.frame_selectors if context else []:
            root = root.frame_locator(selector)
        return root

    def check_url(self, target: Target) -> None:
        """Enforce ``context.url_pattern`` before acting on a browser target.

        Args:
            target: Target about to be located.

        Raises:
            ContextMismatch: When the active page is outside the captured scope.
        """
        if target.kind is not Kind.BROWSER:
            return
        context = target.context
        pattern = (context.url_pattern or "").strip() if context else ""
        if not pattern or not context.strict_url:
            return
        actual = self.page.url
        if not _url_matches(pattern, actual):
            raise ContextMismatch(target.name, pattern, actual)

    def _first_locator(self, target: Target) -> Locator:
        """Build the first usable locator for a target (no match required).

        Used by ``wait`` / ``assert_that`` where "zero matches" is a valid
        starting state (e.g. waiting for something to disappear).

        Raises:
            ActionFailed: When no strategy can be turned into a locator.
        """
        root = self._root_for(target)
        errors: list[str] = []
        for index, strategy in enumerate(target.strategies):
            try:
                return self._build_locator(strategy, root=root)
            except (ActionFailed, PlaywrightError) as exc:
                errors.append(f"#{index} {strategy.engine.value}: {exc}")
        raise ActionFailed(
            f"no usable strategy for {target.name!r}:\n  " + "\n  ".join(errors)
        )

    def locate(
        self,
        target: Target,
        *,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> BrowserHandle:
        """Resolve a target through its strategy chain with polling retry.

        When the CDP connection dropped, the driver reconnects once and retries
        the whole locate (roadmap BR-02) instead of failing every caller.

        Args:
            target: Target whose ``strategies`` are tried in order.
            timeout_ms: Locate timeout; defaults to the driver default.
            params: Values for ``{{name}}`` placeholders (DESIGN.md §5.2).

        Returns:
            Handle of the first strategy that matched at least one element.

        Raises:
            LocateTimeout: When every strategy failed until the timeout.
            ContextMismatch: When ``context.url_pattern`` does not cover the page.
            ContextGone: When the browser cannot be reached even after a retry.
            MissingParam: When a placeholder has no value and no default.
        """
        target = render_target(target, params)
        timeout_ms = timeout_ms or self.default_timeout_ms
        last_error: ContextGone | None = None
        for attempt in (0, 1):
            try:
                self.check_url(target)
                return self._poll_locate(target, timeout_ms)
            except ContextGone as exc:
                last_error = exc
                if attempt == 0:
                    self._reconnect()
        raise last_error or ContextGone("browser connection lost")

    def _poll_locate(self, target: Target, timeout_ms: int) -> BrowserHandle:
        """Try the strategy chain until a strategy matches or the timeout hits."""
        deadline = time.monotonic() + timeout_ms / 1000
        attempts: list[str] = []
        root = self._root_for(target)

        while True:
            attempts.clear()
            for index, strategy in enumerate(target.strategies):
                try:
                    locator = self._build_locator(strategy, root=root)
                    matched = locator.count()
                except PlaywrightError as exc:
                    if _is_context_gone(exc):
                        raise ContextGone(
                            f"page/context closed while locating {target.name!r}: {exc}"
                        ) from exc
                    attempts.append(f"#{index} {strategy.engine.value}: error {exc}")
                    continue
                except ActionFailed as exc:
                    attempts.append(f"#{index} {strategy.engine.value}: {exc}")
                    continue

                if matched > 0:
                    return BrowserHandle(
                        locator,
                        target=target,
                        engine=strategy.engine.value,
                        strategy_index=index,
                        matched=matched,
                    )
                attempts.append(f"#{index} {strategy.engine.value}: 0 match")

            if time.monotonic() >= deadline:
                raise LocateTimeout(target.name, attempts, timeout_ms / 1000)
            time.sleep(POLL_INTERVAL_S)

    def query(
        self,
        target: Target,
        *,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> BrowserCollection:
        """Return a lazy collection for a (typically ``expect: many``) target."""
        handle = self.locate(target, timeout_ms=timeout_ms, params=params)
        return BrowserCollection(self, handle.locator, target)

    # -------------------------------------------------------------- actions

    def _sole(self, handle: BrowserHandle) -> tuple[Locator, list[str]]:
        """Return a single-element locator for an action, plus warnings.

        ``expect: one`` with multiple matches is tolerated by acting on the first
        element and recording a warning; ``expect: many`` must be iterated via
        :meth:`query` instead.

        Raises:
            ActionFailed: When a ``many`` target is used as a single element.
        """
        warnings: list[str] = []
        if handle.matched <= 1:
            return handle.locator, warnings

        expect = handle.target.expect if handle.target is not None else Expect.ONE
        if expect is Expect.MANY:
            raise ActionFailed(
                f"target {handle.name!r} matches {handle.matched} elements "
                "(expect: many) — use rpa.query(...) and act on nth(i)"
            )
        warnings.append(
            f"ambiguous match: {handle.matched} elements, acting on the first one"
        )
        return handle.locator.first, warnings

    def click(
        self,
        target: Target | BrowserHandle,
        *,
        button: str = "left",
        double: bool = False,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> ActionResult:
        """Click a target or a pre-resolved handle.

        Args:
            target: Library target or handle.
            button: Mouse button (``left`` / ``right`` / ``middle``).
            double: Perform a double click.
            timeout_ms: Locate and action timeout.
            params: Values for ``{{name}}`` placeholders.

        Returns:
            Action result with engine/strategy telemetry.
        """
        started = time.perf_counter()
        handle = target if isinstance(target, BrowserHandle) else self.locate(
            target, timeout_ms=timeout_ms, params=params
        )
        locator, warnings = self._sole(handle)
        timeout = timeout_ms or self.default_timeout_ms
        try:
            if double:
                locator.dblclick(button=button, timeout=timeout)
            else:
                locator.click(button=button, timeout=timeout)
        except PlaywrightError as exc:
            if _is_context_gone(exc):
                raise ContextGone(f"click on {handle.name!r} lost the tab: {exc}") from exc
            raise ActionFailed(f"click on {handle.name!r} failed: {exc}") from exc

        return ActionResult(
            action="dblclick" if double else "click",
            target=handle.name,
            engine=handle.engine,
            strategy_index=handle.strategy_index,
            matched=handle.matched,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
            warnings=warnings,
        )

    def input(
        self,
        target: Target | BrowserHandle,
        text: str,
        *,
        clear: bool = True,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> ActionResult:
        """Type text into a target (``fill`` semantics; CJK-safe).

        Playwright ``fill`` sets the value directly, so Chinese input is not
        affected by IME state (unlike raw SendInput approaches).
        """
        started = time.perf_counter()
        handle = target if isinstance(target, BrowserHandle) else self.locate(
            target, timeout_ms=timeout_ms, params=params
        )
        locator, warnings = self._sole(handle)
        timeout = timeout_ms or self.default_timeout_ms
        try:
            if clear:
                locator.fill(text, timeout=timeout)
            else:
                locator.press_sequentially(text, timeout=timeout)
        except PlaywrightError as exc:
            if _is_context_gone(exc):
                raise ContextGone(f"input on {handle.name!r} lost the tab: {exc}") from exc
            raise ActionFailed(f"input on {handle.name!r} failed: {exc}") from exc

        return ActionResult(
            action="input",
            target=handle.name,
            engine=handle.engine,
            strategy_index=handle.strategy_index,
            matched=handle.matched,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
            warnings=warnings,
        )

    def read(
        self,
        target: Target | BrowserHandle,
        *,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> str:
        """Read a target's value (input fields) or visible text."""
        handle = target if isinstance(target, BrowserHandle) else self.locate(
            target, timeout_ms=timeout_ms, params=params
        )
        locator, _ = self._sole(handle)
        try:
            tag = locator.evaluate("el => el.tagName.toLowerCase()")
            if tag in ("input", "textarea"):
                return locator.input_value(timeout=timeout_ms or self.default_timeout_ms)
            return locator.inner_text(timeout=timeout_ms or self.default_timeout_ms)
        except PlaywrightError as exc:
            if _is_context_gone(exc):
                raise ContextGone(f"read on {handle.name!r} lost the tab: {exc}") from exc
            raise ActionFailed(f"read on {handle.name!r} failed: {exc}") from exc

    def screenshot(
        self,
        target: Target | BrowserHandle,
        *,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> bytes:
        """Capture the element itself as PNG bytes (roadmap CAP-01).

        Args:
            target: Library target or a pre-resolved handle.
            timeout_ms: Locate/action timeout.
            params: Values for ``{{name}}`` placeholders.

        Returns:
            PNG bytes of the element's bounding box.

        Raises:
            ActionFailed: When the element cannot be captured.
        """
        handle = target if isinstance(target, BrowserHandle) else self.locate(
            target, timeout_ms=timeout_ms, params=params
        )
        locator, _ = self._sole(handle)
        try:
            return locator.screenshot(timeout=timeout_ms or self.default_timeout_ms)
        except PlaywrightError as exc:
            raise ActionFailed(
                f"screenshot of {handle.name!r} failed: {exc}"
            ) from exc

    # ---------------------------------------------------------- waiting/asserts

    def wait(
        self,
        target: Target,
        *,
        state: str = "appear",
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> None:
        """Wait until a target reaches ``state`` (roadmap BR-03).

        Args:
            target: Target to watch.
            state: ``appear`` / ``disappear`` / ``enabled`` / ``disabled`` /
                ``stable`` (also accepts Playwright's ``visible`` / ``hidden`` /
                ``attached`` / ``detached``).
            timeout_ms: Maximum wait.
            params: Values for ``{{name}}`` placeholders.

        Raises:
            AssertionFailed: When the state is not reached in time.
            ActionFailed: For an unknown state.
        """
        target = render_target(target, params)
        timeout = timeout_ms or self.default_timeout_ms
        self.check_url(target)
        locator = self._first_locator(target).first
        key = state.lower()

        if key in ("appear", "visible", "attached", "hidden", "disappear", "detached"):
            pw_state = {"appear": "visible", "disappear": "hidden"}.get(key, key)
            try:
                locator.wait_for(state=pw_state, timeout=timeout)  # type: ignore[arg-type]
            except PlaywrightError as exc:
                raise AssertionFailed(
                    target.name,
                    f"wait state={key}",
                    f"not reached within {timeout}ms: {exc}",
                ) from exc
            return

        if key not in ("enabled", "disabled", "stable"):
            raise ActionFailed(
                f"unknown wait state {state!r}; expected appear / disappear / "
                "enabled / disabled / stable"
            )

        deadline = time.monotonic() + timeout / 1000
        while True:
            try:
                if key == "enabled" and locator.is_enabled():
                    return
                if key == "disabled" and not locator.is_enabled():
                    return
                if key == "stable" and self._is_stable(locator):
                    return
            except PlaywrightError as exc:
                if _is_context_gone(exc):
                    raise ContextGone(f"wait on {target.name!r} lost the tab") from exc
            if time.monotonic() >= deadline:
                raise AssertionFailed(
                    target.name,
                    f"wait state={key}",
                    f"not satisfied within {timeout}ms",
                )
            time.sleep(0.1)

    def _is_stable(self, locator: Locator, *, interval_ms: int = 120) -> bool:
        """Return True when the element's box did not move during one interval."""
        try:
            first = locator.bounding_box()
            if first is None:
                return False
            time.sleep(interval_ms / 1000)
            second = locator.bounding_box()
        except PlaywrightError:
            return False
        if second is None:
            return False
        return all(abs(first[key] - second[key]) <= 1 for key in ("x", "y", "width", "height"))

    def assert_that(
        self,
        target: Target,
        condition: str,
        *,
        value: Any | None = None,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> None:
        """Assert a condition on a target, polling until the timeout (BR-03).

        Supported conditions: ``exists`` / ``not_exists`` / ``visible`` /
        ``hidden`` / ``enabled`` / ``disabled`` / ``text_contains`` /
        ``text_equals`` / ``value_equals`` / ``count`` / ``count_at_least``.

        Args:
            target: Target to inspect.
            condition: Condition name (case-insensitive).
            value: Expected value for the conditions that need one.
            timeout_ms: Maximum wait for the condition to become true.
            params: Values for ``{{name}}`` placeholders.

        Raises:
            AssertionFailed: When the condition does not hold in time.
            ActionFailed: For an unknown condition or a missing ``value``.
        """
        target = render_target(target, params)
        timeout = timeout_ms or self.default_timeout_ms
        self.check_url(target)
        locator = self._first_locator(target)
        key = condition.lower()
        known = {
            "exists",
            "not_exists",
            "visible",
            "hidden",
            "enabled",
            "disabled",
            "text_contains",
            "text_equals",
            "value_equals",
            "count",
            "count_at_least",
        }
        if key not in known:
            raise ActionFailed(
                f"unknown condition {condition!r}; expected one of {sorted(known)}"
            )
        if key in {"text_contains", "text_equals", "value_equals", "count", "count_at_least"} and value is None:
            raise ActionFailed(f"condition {key!r} needs value=...")

        deadline = time.monotonic() + timeout / 1000
        detail = ""
        while True:
            try:
                detail = self._check_condition(locator, key, value)
            except PlaywrightError as exc:
                if _is_context_gone(exc):
                    raise ContextGone(
                        f"assertion on {target.name!r} lost the tab"
                    ) from exc
                detail = f"error: {exc}"
            if detail == "":
                return
            if time.monotonic() >= deadline:
                expected = key if value is None else f"{key}={value!r}"
                raise AssertionFailed(target.name, expected, detail)
            time.sleep(0.1)

    def _check_condition(self, locator: Locator, key: str, value: Any) -> str:
        """Return ``""`` when the condition holds, else a human description."""
        count = locator.count()
        if key == "exists":
            return "" if count > 0 else "0 matches"
        if key == "not_exists":
            return "" if count == 0 else f"{count} matches"
        if key == "count":
            return "" if count == int(value) else f"count={count}, expected {value}"
        if key == "count_at_least":
            return "" if count >= int(value) else f"count={count}, expected >= {value}"
        if count == 0:
            return "0 matches"

        first = locator.first
        if key == "visible":
            return "" if first.is_visible() else "element is not visible"
        if key == "hidden":
            return "" if not first.is_visible() else "element is visible"
        if key == "enabled":
            return "" if first.is_enabled() else "element is disabled"
        if key == "disabled":
            return "" if not first.is_enabled() else "element is enabled"
        if key == "text_contains":
            text = first.inner_text()
            return "" if str(value) in text else f"text={text!r} does not contain {value!r}"
        if key == "text_equals":
            text = first.inner_text()
            return "" if text == str(value) else f"text={text!r}, expected {value!r}"
        if key == "value_equals":
            actual = first.input_value()
            return "" if actual == str(value) else f"value={actual!r}, expected {value!r}"
        return f"unsupported condition {key!r}"

    def scroll(
        self,
        target: Target | BrowserHandle | str,
        amount: int = 500,
    ) -> None:
        """Scroll the page or bring an element into view (roadmap BR-03).

        Args:
            target: ``"up"`` / ``"down"`` / ``"left"`` / ``"right"`` for a wheel
                scroll, or a target/handle to scroll into view (then wheel by
                ``amount`` with the pointer over it).
            amount: Pixels per wheel step.

        Raises:
            ActionFailed: When scrolling fails.
        """
        try:
            if isinstance(target, str) and target.lower() in (
                "up",
                "down",
                "left",
                "right",
            ):
                page = self.page
                size = page.viewport_size or {"width": 1280, "height": 800}
                page.mouse.move(size["width"] / 2, size["height"] / 2)
                dx, dy = {
                    "down": (0, amount),
                    "up": (0, -amount),
                    "right": (amount, 0),
                    "left": (-amount, 0),
                }[target.lower()]
                page.mouse.wheel(dx, dy)
                return

            if isinstance(target, str):
                raise ActionFailed(
                    f"unknown scroll direction {target!r}; "
                    "expected up/down/left/right or a target"
                )
            handle = target if isinstance(target, BrowserHandle) else self.locate(target)
            # Scrolling a collection is unambiguous: bring its first item into view.
            locator = handle.locator.first
            locator.scroll_into_view_if_needed(timeout=self.default_timeout_ms)
            if amount:
                locator.hover()
                self.page.mouse.wheel(0, amount)
        except PlaywrightError as exc:
            raise ActionFailed(f"scroll failed: {exc}") from exc

    # --------------------------------------------------------------- picking

    @property
    def version(self) -> str:
        """Connected browser version string (empty when not connected)."""
        if self._browser is None:
            return ""
        try:
            return self._browser.version
        except PlaywrightError:  # pragma: no cover - connection dropped
            return ""

    def pick_element(self, *, timeout_ms: int = 60_000) -> dict[str, Any] | None:
        """Wait for the user to click an element in the active page.

        The injected script draws a hover outline, blocks the click's default
        action, and resolves with an element description.

        Args:
            timeout_ms: Hard timeout for the pick session (JS side).

        Returns:
            Element description dict, or ``None`` when cancelled (Esc) or timed out.

        Raises:
            ActionFailed: When the page cannot be scripted.
        """
        page = self.page
        try:
            result = page.evaluate(PICK_SCRIPT, timeout_ms)
        except PlaywrightError as exc:
            raise ActionFailed(f"element picking failed: {exc}") from exc
        return result if isinstance(result, dict) else None

    def build_candidates(self, info: dict[str, Any]) -> list[dict[str, Any]]:
        """Generate candidate strategies from a pick result, with match counts.

        Args:
            info: Element description produced by :meth:`pick_element`.

        Returns:
            Candidates sorted by (uniqueness first, engine rank, match count).
            Each entry is ``{"engine", "value", "matched", "note"}``.
        """
        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()

        def add(engine: str, value: Any, note: str = "") -> None:
            try:
                strategy = Strategy(engine=Engine(engine), value=value)
                locator = self._build_locator(strategy)
                matched = locator.count()
            except (ValueError, PlaywrightError, ActionFailed):
                return
            fingerprint = json.dumps(
                {"engine": engine, "value": value}, ensure_ascii=False, sort_keys=True
            )
            if fingerprint in seen:
                return
            seen.add(fingerprint)
            candidates.append(
                {"engine": engine, "value": value, "matched": matched, "note": note}
            )

        tag = str(info.get("tag") or "").lower()
        text = str(info.get("text") or "").strip()
        aria = str(info.get("ariaLabel") or "").strip()
        label_text = str(info.get("labelText") or "").strip()
        placeholder = str(info.get("placeholder") or "").strip()
        test_id = str(info.get("testId") or "").strip()
        element_id = str(info.get("id") or "").strip()
        input_type = str(info.get("inputType") or "").lower()
        classes = [
            item
            for item in str(info.get("classes") or "").split()
            if re.fullmatch(r"[A-Za-z_][\w-]*", item)
        ]
        accessible_name = (aria or text or placeholder or label_text)[:40]

        roles: list[str] = []
        explicit = str(info.get("role") or "").strip()
        if explicit:
            roles.append(explicit)
        if tag == "input":
            implicit = INPUT_TYPE_ROLES.get(input_type, "")
        else:
            implicit = IMPLICIT_ROLES.get(tag, "")
        if implicit and implicit not in roles:
            roles.append(implicit)

        for role_value in roles:
            if accessible_name:
                add(
                    "role",
                    {"role": role_value, "name": accessible_name, "exact": True},
                    "role + 精确名",
                )
                add(
                    "role",
                    {"role": role_value, "name": accessible_name},
                    "role + 子串名",
                )
            else:
                add("role", {"role": role_value}, "仅 role")

        if label_text:
            add("label", label_text)
        if placeholder:
            add("placeholder", placeholder)
        if test_id:
            add("test_id", test_id)
        if text and len(text) <= 40:
            add("text", text)

        if element_id and re.fullmatch(r"[A-Za-z][\w-]*", element_id):
            add("css", f"#{element_id}", "id 选择器")
            add("xpath", f'//*[@id="{element_id}"]')

        nth = int(info.get("nthOfType") or 1)
        if classes:
            add("css", f"{tag}.{classes[0]}:nth-of-type({nth})", "类名 + 序号")
        add("css", f"{tag}:nth-of-type({nth})", "结构路径")

        if text and len(text) <= 40 and "'" not in text:
            add("xpath", f"//{tag}[normalize-space()='{text}']", "文本 xpath")

        candidates.sort(
            key=lambda item: (
                item["matched"] != 1,
                ENGINE_RANK.get(item["engine"], 99),
                item["matched"],
            )
        )
        return candidates
