"""Error hierarchy for elementrpa (docs/DESIGN.md §6).

All failures raised by the library, drivers and action layer derive from
:class:`ElementRPAError`, so a runner can catch element-level failures in one place.
"""

from __future__ import annotations


class ElementRPAError(Exception):
    """Base class for every elementrpa failure."""


class LibraryError(ElementRPAError):
    """Library structure, loading or write problem (bad YAML, broken layout)."""


class TargetNotFound(LibraryError):
    """The reference string or id does not resolve to a target in the library."""

    def __init__(self, ref: str) -> None:
        super().__init__(f"target not found in library: {ref!r}")
        self.ref = ref


class DuplicateName(LibraryError):
    """Two targets share the same name inside one group (names must be unique)."""

    def __init__(self, key: str, first: str, second: str) -> None:
        super().__init__(
            f"duplicate target name in group: {key!r}\n  -> {first}\n  -> {second}"
        )
        self.key = key


class LocateTimeout(ElementRPAError):
    """Every strategy in the chain failed until the timeout expired."""

    def __init__(self, target_name: str, attempts: list[str], timeout_s: float) -> None:
        detail = "\n  ".join(attempts) if attempts else "(no strategies defined)"
        super().__init__(
            f"target {target_name!r} not located within {timeout_s:.1f}s; attempts:\n  {detail}"
        )
        self.target_name = target_name
        self.attempts = attempts
        self.timeout_s = timeout_s


class MissingParam(ElementRPAError):
    """A parameterised target was resolved without the values it needs."""

    def __init__(self, target_name: str, missing: list[str], declared: list[str]) -> None:
        names = ", ".join(missing)
        known = ", ".join(declared) if declared else "(none declared)"
        super().__init__(
            f"target {target_name!r} needs parameter(s): {names}\n"
            f"  declared: {known}\n"
            f"  pass them with params={{...}} or set defaults in the YAML"
        )
        self.target_name = target_name
        self.missing = missing


class ContextGone(ElementRPAError):
    """The window / tab / session the target lives in disappeared."""


class ContextMismatch(ElementRPAError):
    """The active page is not the one the target was captured on.

    Raised when a target declares ``context.url_pattern`` and the current tab
    does not fall inside that scope. Acting anyway would click whatever happens
    to sit at the same selector on a different page (DESIGN.md §2).
    """

    def __init__(self, target_name: str, expected: str, actual: str) -> None:
        super().__init__(
            f"target {target_name!r} belongs to {expected!r}, "
            f"but the active page is {actual!r}\n"
            "  → switch to the right page, update context.url_pattern, "
            "or set context.strict_url: false to disable the guard"
        )
        self.target_name = target_name
        self.expected = expected
        self.actual = actual


class AssertionFailed(ElementRPAError):
    """A ``wait`` / ``assert_that`` condition did not hold before the timeout."""

    def __init__(self, target_name: str, condition: str, detail: str) -> None:
        super().__init__(
            f"assertion failed for {target_name!r}: {condition}\n  {detail}"
        )
        self.target_name = target_name
        self.condition = condition


class ActionFailed(ElementRPAError):
    """The element was located but the action could not be performed."""


class EnvironmentMismatch(ElementRPAError):
    """Capture environment (DPI / theme / app version) no longer matches."""


class DesktopUnavailable(ElementRPAError):
    """The desktop (UIA) backend cannot be used on this machine.

    Raised when not running on Windows, or when the optional ``pywinauto``
    dependency is missing. The message always carries the fix.
    """


class WindowNotFound(ElementRPAError):
    """No top-level window matched the given selector (title / pid / handle)."""

    def __init__(self, selector: str) -> None:
        super().__init__(
            f"no window matched {selector}\n"
            "  → run `elementrpa desk windows` to list visible windows"
        )
        self.selector = selector
