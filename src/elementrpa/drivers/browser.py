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

from elementrpa.core.errors import ActionFailed, ContextGone, LocateTimeout
from elementrpa.core.models import Engine, Expect, MatchMode, Strategy, Target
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

    def texts(self) -> list[str]:
        """Read all matched texts in one round-trip (fast path for listings)."""
        return self._locator.all_inner_texts()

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

    # ------------------------------------------------------------- lifecycle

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
        if self._browser is not None:
            try:
                self._browser.close()
            finally:
                self._browser = None
        if self._pw is not None:
            self._pw.stop()
            self._pw = None

    @property
    def context(self) -> BrowserContext:
        """The first browser context (default profile context)."""
        if self._browser is None:
            self.connect()
        assert self._browser is not None
        if self._browser.contexts:
            return self._browser.contexts[0]
        return self._browser.new_context()

    @property
    def page(self) -> Page:
        """The most recently opened tab (creates one when none exists)."""
        ctx = self.context
        if ctx.pages:
            return ctx.pages[-1]
        return ctx.new_page()

    def goto(self, url: str) -> Page:
        """Navigate the active tab to ``url`` and return the page."""
        page = self.page
        try:
            page.goto(url)
        except PlaywrightError as exc:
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

    def _build_locator(self, strategy: Strategy) -> Locator:
        """Map one strategy to a Playwright locator.

        Args:
            strategy: Strategy from the target chain (already parameter-rendered).

        Returns:
            A locator (not yet resolved).

        Raises:
            ActionFailed: For engines the browser driver cannot handle, or when
                a match mode is not applicable to the engine.
        """
        page = self.page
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
            return page.get_by_role(**kwargs)

        if engine in (Engine.TEXT, Engine.LABEL, Engine.PLACEHOLDER):
            getter = {
                Engine.TEXT: page.get_by_text,
                Engine.LABEL: page.get_by_label,
                Engine.PLACEHOLDER: page.get_by_placeholder,
            }[engine]
            if pattern is not None:
                return getter(pattern)
            return getter(str(value), exact=strategy.match is MatchMode.EXACT)

        if engine is Engine.CSS:
            if pattern is not None:
                raise ActionFailed(
                    f"css does not support match: {strategy.match.value}; "
                    "use engine 'xpath' with matches() or switch to text/role"
                )
            return page.locator(f"css={value}")
        if engine is Engine.XPATH:
            if pattern is not None:
                raise ActionFailed(
                    f"xpath does not support match: {strategy.match.value}; "
                    "write the predicate directly in the XPath expression"
                )
            return page.locator(f"xpath={value}")
        if engine is Engine.TEST_ID:
            return page.get_by_test_id(str(value))
        raise ActionFailed(
            f"engine {engine.value!r} is not supported by the browser driver "
            "(image engines are resolved by the image library driver)"
        )

    def locate(
        self,
        target: Target,
        *,
        timeout_ms: int | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> BrowserHandle:
        """Resolve a target through its strategy chain with polling retry.

        Args:
            target: Target whose ``strategies`` are tried in order.
            timeout_ms: Locate timeout; defaults to the driver default.
            params: Values for ``{{name}}`` placeholders (DESIGN.md §5.2).

        Returns:
            Handle of the first strategy that matched at least one element.

        Raises:
            LocateTimeout: When every strategy failed until the timeout.
            MissingParam: When a placeholder has no value and no default.
        """
        target = render_target(target, params)
        timeout_ms = timeout_ms or self.default_timeout_ms
        deadline = time.monotonic() + timeout_ms / 1000
        attempts: list[str] = []

        while True:
            attempts.clear()
            for index, strategy in enumerate(target.strategies):
                try:
                    locator = self._build_locator(strategy)
                    matched = locator.count()
                except PlaywrightError as exc:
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
            raise ActionFailed(f"read on {handle.name!r} failed: {exc}") from exc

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
