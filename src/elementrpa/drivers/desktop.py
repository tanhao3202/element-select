"""Desktop driver — UIA window enumeration and control-tree dump (DESIGN.md §11).

The desktop backend is Windows-only and optional: ``pywinauto`` is imported
lazily so that ``import elementrpa`` keeps working on Linux / macOS (CI runs
there without a desktop session).

This module covers **read-only exploration** (ROADMAP DESK-01): list windows,
attach to one, walk its UIA tree. Locating and acting on controls (DESK-02)
builds on the ``path`` values produced here.

Example:
    >>> from elementrpa.drivers.desktop import DesktopDriver
    >>> for win in DesktopDriver.windows():
    ...     print(win.title, hex(win.handle))
    >>> drv = DesktopDriver.attach(title="影刀")
    >>> nodes, elapsed = drv.dump(max_depth=3)
    >>> print(len(nodes), f"{elapsed * 1000:.0f}ms")
"""

from __future__ import annotations

import sys
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, ClassVar, Self

from elementrpa.core.errors import DesktopUnavailable, WindowNotFound

_IS_WINDOWS = sys.platform == "win32"


def _require_backend() -> None:
    """Ensure the UIA backend can be used on this machine.

    Raises:
        DesktopUnavailable: Not running on Windows, or ``pywinauto`` missing.
    """
    if not _IS_WINDOWS:
        raise DesktopUnavailable(
            f"desktop backend requires Windows (current platform: {sys.platform})"
        )
    try:
        import pywinauto  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on install
        raise DesktopUnavailable(
            "pywinauto is not installed; run: "
            "uv add 'pywinauto>=0.6.9; sys_platform == \"win32\"'"
        ) from exc


@dataclass(frozen=True, slots=True)
class Rect:
    """Screen rectangle in physical pixels."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        """Horizontal size in pixels."""
        return self.right - self.left

    @property
    def height(self) -> int:
        """Vertical size in pixels."""
        return self.bottom - self.top

    def contains(self, x: int, y: int) -> bool:
        """Whether a screen point falls inside the rectangle (inclusive)."""
        return self.left <= x <= self.right and self.top <= y <= self.bottom

    def as_tuple(self) -> tuple[int, int, int, int]:
        """Return ``(left, top, right, bottom)`` for JSON output."""
        return (self.left, self.top, self.right, self.bottom)


@dataclass(frozen=True, slots=True)
class WindowInfo:
    """One top-level window as reported by UIA."""

    handle: int
    pid: int
    title: str
    class_name: str
    rect: Rect

    def as_dict(self) -> dict[str, Any]:
        """Serialise for ``--json`` output."""
        return {
            "handle": self.handle,
            "handle_hex": hex(self.handle),
            "pid": self.pid,
            "title": self.title,
            "class_name": self.class_name,
            "rect": self.rect.as_tuple(),
            "size": [self.rect.width, self.rect.height],
        }


@dataclass(frozen=True, slots=True)
class ControlNode:
    """One node of a dumped UIA tree.

    ``path`` is a stable, human-writable identifier of the form
    ``Window[0]/Button[3]/Text[0]`` — the index is the position among siblings
    of the same control type, so re-dumping the same window yields the same
    paths (DESK-02 resolves targets through them).
    """

    depth: int
    index: int
    control_type: str
    name: str
    automation_id: str
    class_name: str
    rect: Rect | None
    path: str
    children_count: int

    @property
    def label(self) -> str:
        """Best human-readable label: name, else automation id, else class."""
        return self.name or self.automation_id or self.class_name or self.control_type

    def as_dict(self) -> dict[str, Any]:
        """Serialise for ``--json`` output."""
        return {
            "depth": self.depth,
            "index": self.index,
            "control_type": self.control_type,
            "name": self.name,
            "automation_id": self.automation_id,
            "class_name": self.class_name,
            "rect": self.rect.as_tuple() if self.rect else None,
            "path": self.path,
            "children_count": self.children_count,
        }


class DesktopDriver:
    """An attached top-level window plus a cached view of its control tree.

    Instances are cheap to create: the underlying UIA wrapper is cached per
    window handle, so repeated ``attach()`` calls in one process reuse the same
    connection (the "handle cache" required by DESK-01).

    Example:
        >>> with DesktopDriver.attach(title="影刀") as drv:
        ...     nodes, elapsed = drv.dump(max_depth=4)
        ...     print(nodes[0].path)
    """

    _handle_cache: ClassVar[dict[int, Any]] = {}

    def __init__(self, wrapper: Any, info: WindowInfo) -> None:
        self._window = wrapper
        self.info = info
        self._path_cache: dict[str, Any] = {}
        self.nodes: list[ControlNode] = []
        self.elapsed: float = 0.0

    # ---------------------------------------------------------- enumeration

    @classmethod
    def windows(cls, *, min_width: int = 0, min_height: int = 0) -> list[WindowInfo]:
        """Enumerate visible top-level windows.

        Args:
            min_width: Skip windows narrower than this (filters tooltips/popups).
            min_height: Skip windows shorter than this.

        Returns:
            Windows sorted by title, with handle, pid, class and rectangle.

        Raises:
            DesktopUnavailable: Backend not usable (non-Windows / no pywinauto).
        """
        _require_backend()
        from pywinauto import Desktop

        found: list[WindowInfo] = []
        for wrapper in Desktop(backend="uia").windows():
            try:
                element = wrapper.element_info
                rect = element.rectangle
                if rect.width() < min_width or rect.height() < min_height:
                    continue
                found.append(
                    WindowInfo(
                        handle=wrapper.handle,
                        pid=element.process_id,
                        title=element.name or "",
                        class_name=element.class_name or "",
                        rect=Rect(rect.left, rect.top, rect.right, rect.bottom),
                    )
                )
            except Exception:  # noqa: BLE001, S112 - window may close mid-enumeration
                continue
        return sorted(found, key=lambda w: (w.title, w.handle))

    @classmethod
    def attach(
        cls,
        *,
        title: str | None = None,
        pid: int | None = None,
        handle: int | None = None,
        exact: bool = False,
    ) -> DesktopDriver:
        """Attach to one window by handle, pid or title.

        Args:
            title: Window title to match (case-insensitive substring unless
                ``exact`` is true).
            pid: Owning process id.
            handle: Native window handle (takes precedence over title/pid).
            exact: Require an exact, case-sensitive title match.

        Returns:
            A driver bound to the first matching window.

        Raises:
            DesktopUnavailable: Backend not usable.
            WindowNotFound: Nothing matched the selector.
        """
        _require_backend()
        from pywinauto import Desktop

        if handle is not None:
            wrapper = cls._cached(handle)
            if wrapper is None:
                wrapper = Desktop(backend="uia").window(handle=handle).wrapper_object()
                cls._handle_cache[handle] = wrapper
            return cls(wrapper, cls._describe(wrapper))

        candidates = cls.windows()
        if title is not None:
            if exact:
                candidates = [w for w in candidates if w.title == title]
            else:
                needle = title.casefold()
                candidates = [w for w in candidates if needle in w.title.casefold()]
        if pid is not None:
            candidates = [w for w in candidates if w.pid == pid]

        selector = f"title={title!r} pid={pid!r} handle={handle!r}"
        if not candidates:
            raise WindowNotFound(selector)

        target = candidates[0]
        wrapper = cls._cached(target.handle)
        if wrapper is None:
            wrapper = (
                Desktop(backend="uia").window(handle=target.handle).wrapper_object()
            )
            cls._handle_cache[target.handle] = wrapper
        return cls(wrapper, target)

    @classmethod
    def _cached(cls, handle: int) -> Any | None:
        """Return a cached wrapper if it is still alive, else drop it."""
        wrapper = cls._handle_cache.get(handle)
        if wrapper is None:
            return None
        try:
            _ = wrapper.element_info.process_id  # liveness probe
        except Exception:  # noqa: BLE001 - window is gone
            cls._handle_cache.pop(handle, None)
            return None
        return wrapper

    @staticmethod
    def _describe(wrapper: Any) -> WindowInfo:
        """Build WindowInfo from a live UIA wrapper."""
        element = wrapper.element_info
        rect = element.rectangle
        return WindowInfo(
            handle=wrapper.handle,
            pid=element.process_id,
            title=element.name or "",
            class_name=element.class_name or "",
            rect=Rect(rect.left, rect.top, rect.right, rect.bottom),
        )

    # ----------------------------------------------------------------- dump

    def dump(
        self,
        *,
        max_depth: int | None = None,
        limit: int | None = None,
    ) -> tuple[list[ControlNode], float]:
        """Walk the UIA tree and return every node (depth-first, pre-order).

        Args:
            max_depth: Stop descending past this depth (0 = root only).
            limit: Hard cap on returned nodes, for very large trees.

        Returns:
            ``(nodes, elapsed_seconds)``; nodes carry the path used by DESK-02.

        Raises:
            DesktopUnavailable: Backend not usable.
        """
        _require_backend()
        start = time.perf_counter()
        nodes: list[ControlNode] = []
        self._path_cache.clear()

        def walk(wrapper: Any, depth: int, index: int, parent_path: str) -> None:
            if limit is not None and len(nodes) >= limit:
                return

            element = wrapper.element_info
            control_type = element.control_type or ""
            path = (
                f"{parent_path}/{control_type}[{index}]"
                if parent_path
                else f"{control_type}[{index}]"
            )
            try:
                children = wrapper.children()
            except Exception:  # noqa: BLE001 - element vanished
                children = []

            rect: Rect | None
            try:
                raw = element.rectangle
                rect = Rect(raw.left, raw.top, raw.right, raw.bottom)
            except Exception:  # noqa: BLE001 - offscreen / virtualised
                rect = None

            nodes.append(
                ControlNode(
                    depth=depth,
                    index=index,
                    control_type=control_type,
                    name=element.name or "",
                    automation_id=element.automation_id or "",
                    class_name=element.class_name or "",
                    rect=rect,
                    path=path,
                    children_count=len(children),
                )
            )
            self._path_cache[path] = wrapper

            if max_depth is not None and depth >= max_depth:
                return
            for position, child in enumerate(children):
                walk(child, depth + 1, position, path)

        walk(self._window, 0, 0, "")
        self.elapsed = time.perf_counter() - start
        self.nodes = nodes
        return nodes, self.elapsed

    def wrapper_of(self, path: str) -> Any:
        """Return the live UIA wrapper for a dumped ``path``.

        Args:
            path: A path produced by :meth:`dump` (e.g. ``Window[0]/Button[3]``).

        Returns:
            The pywinauto wrapper (DESK-02 will act on it).

        Raises:
            KeyError: The path is not in the current dump (re-run ``dump()``).
        """
        if path not in self._path_cache:
            raise KeyError(f"path not in current dump: {path!r}; re-run dump()")
        return self._path_cache[path]

    def close(self) -> None:
        """Drop cached wrappers for this window."""
        self._path_cache.clear()
        type(self)._handle_cache.pop(self.info.handle, None)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def format_tree(nodes: Iterable[ControlNode]) -> Iterator[str]:
    """Render dumped nodes as indented text lines for the CLI.

    Args:
        nodes: Nodes produced by :meth:`DesktopDriver.dump`.

    Yields:
        One line per node: ``<indent><control_type>  <label>  (aid)``.
    """
    for node in nodes:
        indent = "  " * node.depth
        parts = [f"{indent}{node.control_type}", node.label]
        if node.automation_id:
            parts.append(f"#{node.automation_id}")
        if node.children_count:
            parts.append(f"({node.children_count})")
        yield "  ".join(parts)
