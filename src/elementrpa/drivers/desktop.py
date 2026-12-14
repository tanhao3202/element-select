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

import os
import re
import sys
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, ClassVar, Self

from elementrpa.core.errors import (
    ActionFailed,
    DesktopUnavailable,
    ElementRPAError,
    LocateTimeout,
    NoControlAtPoint,
    PrivilegeRequired,
    UnsupportedAction,
    WindowMinimized,
    WindowNotFound,
)
from elementrpa.core.models import Engine, MatchMode, Strategy, Target
from elementrpa.core.result import ActionResult
from elementrpa.core.urls import glob_to_regex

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

    @property
    def center(self) -> tuple[int, int]:
        """Center point in physical pixels (what coordinate clicks aim at)."""
        return ((self.left + self.right) // 2, (self.top + self.bottom) // 2)


#: Windows integrity levels (UIPI): RID → readable name.
INTEGRITY_LEVELS = {
    4096: "低完整性",
    8192: "中完整性",
    8448: "中+完整性",
    12288: "高完整性（管理员）",
    16384: "系统完整性",
}


def integrity_level(pid: int) -> tuple[int, str] | None:
    """Integrity level of a process as ``(rid, label)``, or ``None``.

    Reading the token needs only ``PROCESS_QUERY_LIMITED_INFORMATION``, which
    works for elevated processes too. ``None`` means "cannot tell" — callers
    must let the call through rather than block a normal window.

    Args:
        pid: Process id.

    Returns:
        Tuple of the integrity RID and a readable label, or ``None``.
    """
    try:
        import win32api
        import win32con
        import win32security

        handle = win32api.OpenProcess(
            win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        try:
            token = win32security.OpenProcessToken(handle, win32con.TOKEN_QUERY)
            sid, _size = win32security.GetTokenInformation(
                token, win32security.TokenIntegrityLevel
            )
            text = win32security.ConvertSidToStringSid(sid)
        finally:
            handle.Close()
    except Exception:  # noqa: BLE001 - "cannot tell" must not block the call
        return None
    rid = int(text.rsplit("-", 1)[-1])
    return rid, INTEGRITY_LEVELS.get(rid, f"RID {rid}")


@dataclass(frozen=True, slots=True)
class WindowInfo:
    """One top-level window as reported by UIA."""

    handle: int
    pid: int
    title: str
    class_name: str
    rect: Rect
    process_name: str = ""

    def as_dict(self) -> dict[str, Any]:
        """Serialise for ``--json`` output."""
        return {
            "handle": self.handle,
            "handle_hex": hex(self.handle),
            "pid": self.pid,
            "process_name": self.process_name,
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


_CRITERIA_KEYS = ("automation_id", "class_name", "control_type", "name")

# ``button#3`` -> ``button[3]``: the early DESIGN §3 path syntax.
_PATH_ALIAS = re.compile(r"#(\d+)")


def _normalize_path(path: str) -> str:
    """Accept both ``Window[0]/Button[3]`` and ``pane>button#3`` path forms."""
    return _PATH_ALIAS.sub(r"[\1]", str(path).strip().replace(">", "/"))


def _criteria(strategy: Strategy) -> dict[str, str]:
    """Map a UIA strategy to pywinauto filter criteria (AND semantics).

    Args:
        strategy: A strategy using one of the ``uia_*`` engines.

    Returns:
        Criteria dict keyed by ``automation_id`` / ``class_name`` /
        ``control_type`` / ``name``; empty when the engine is not UIA.

    Every UIA engine accepts a dict value: each recognised key becomes an AND
    condition (DESIGN.md §12.4). A plain string is the single key the engine
    stands for.
    """
    value = strategy.value
    if isinstance(value, dict):
        return {
            str(key): str(item)
            for key, item in value.items()
            if str(key) in _CRITERIA_KEYS
        }

    if strategy.engine is Engine.AUTOMATION_ID:
        return {"automation_id": str(value)} if value is not None else {}

    field = {
        Engine.UIA_NAME: "name",
        Engine.CLASS_NAME: "class_name",
        Engine.CONTROL_TYPE: "control_type",
    }.get(strategy.engine)
    if field is None or value is None:
        return {}
    return {field: str(value)}


def _nodes_at(nodes: Iterable[ControlNode], x: int, y: int) -> list[ControlNode]:
    """Controls whose rectangle contains the point, smallest area first.

    Picking the smallest containing rectangle is what makes grabbing work at
    all: UIA's ``ElementFromPoint`` returns visual overlays (实测影刀按钮中心
    返回覆盖层 ``TaskBarView``), while the geometry never lies. Ties are broken
    by depth (a deeper node is more specific).

    Args:
        nodes: Dumped control tree.
        x: Screen x coordinate.
        y: Screen y coordinate.

    Returns:
        Matching nodes, most specific first; empty when the point is blank.
    """

    def area(node: ControlNode) -> int:
        return node.rect.width * node.rect.height if node.rect else 2**31

    return sorted(
        (node for node in nodes if node.rect and node.rect.contains(x, y)),
        key=lambda node: (area(node), -node.depth),
    )


def _process_name(pid: int) -> str:
    """Best-effort executable name of ``pid`` (empty when unavailable)."""
    try:
        import win32api
        import win32con
        import win32process

        handle = win32api.OpenProcess(
            win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        try:
            path = win32process.GetModuleFileNameEx(handle, 0)
        finally:
            win32api.CloseHandle(handle)
        return path.rsplit("\\", 1)[-1]
    except Exception:  # noqa: BLE001 - 权限不足 / 进程已退出都只是缺个诊断字段
        return ""


def _compile_matcher(mode: MatchMode, pattern: str) -> Any:
    """Build a predicate for one ``match`` mode (browser semantics).

    Raises:
        ActionFailed: The regex/glob pattern does not compile (same message
            style as the browser driver so reports read the same way).
    """
    if mode is MatchMode.CONTAINS:
        return lambda actual: pattern in actual
    regex = glob_to_regex(pattern) if mode is MatchMode.GLOB else pattern
    try:
        compiled = re.compile(regex)
    except re.error as exc:
        raise ActionFailed(
            f"invalid {mode.value} pattern {pattern!r}: {exc}"
        ) from exc
    return lambda actual: compiled.search(actual) is not None


def _matches(
    wrapper: Any, criteria: dict[str, str], mode: MatchMode | None = None
) -> bool:
    """Whether a control satisfies every criterion (logical AND).

    ``mode`` applies to every criterion at once (``Strategy.match`` is a
    per-strategy setting, like the browser's ``role``/``text`` engines):
    ``None`` / ``exact`` compares exactly, ``contains`` is a substring test,
    ``regex`` / ``glob`` use ``re.search`` (glob translated first).
    """
    element = wrapper.element_info
    actual = {
        "automation_id": element.automation_id or "",
        "class_name": element.class_name or "",
        "control_type": element.control_type or "",
        "name": element.name or "",
    }
    if mode is None or mode is MatchMode.EXACT:
        return all(actual.get(key) == expected for key, expected in criteria.items())
    matchers = {key: _compile_matcher(mode, expected) for key, expected in criteria.items()}
    return all(matcher(actual.get(key, "")) for key, matcher in matchers.items())


@dataclass(frozen=True, slots=True)
class DesktopHandle:
    """A located control, ready for actions (DESK-02).

    Attributes:
        driver: Owning driver (keeps its window cache alive).
        wrapper: pywinauto wrapper of the control.
        node: Dumped tree node describing the control.
        path: Path as produced by :meth:`DesktopDriver.dump`.
        strategy: The strategy that produced this handle.
        strategy_index: Zero-based index of that strategy in the chain.
    """

    driver: DesktopDriver
    wrapper: Any
    node: ControlNode
    path: str
    strategy: Strategy
    strategy_index: int = 0

    @property
    def info(self) -> ControlNode:
        """Dumped metadata of the control."""
        return self.node

    @property
    def rect(self) -> Rect:
        """Screen rectangle (zero-sized when unknown)."""
        return self.node.rect or Rect(0, 0, 0, 0)

    def read(self) -> str:
        """Return the control value, falling back to its Name.

        Returns:
            The current text (ValuePattern), else the Name; empty string when
            neither is available. A missing value is not an error.
        """
        try:
            value = self.wrapper.get_value()
        except Exception:  # noqa: BLE001 - control has no ValuePattern
            value = None
        if value:
            return str(value)
        try:
            return str(self.wrapper.window_text())
        except Exception:  # noqa: BLE001 - element vanished mid-call
            return ""

    def click(self) -> ActionResult:
        """Invoke the control, falling back to a coordinate click.

        Returns:
            ActionResult describing the click.

        Raises:
            ActionFailed: Control is disabled, or neither Invoke nor a
                coordinate click succeeded.
        """
        start = time.perf_counter()
        if not self.wrapper.is_enabled():
            raise ActionFailed(f"控件不可用（disabled）：{self.node.label}")
        try:
            self.wrapper.invoke()
        except Exception:  # noqa: BLE001 - no InvokePattern (ListItem, Text, ...)
            try:
                self.wrapper.click_input()
            except Exception as exc:  # offscreen / vanished
                raise ActionFailed(
                    f"点击失败：{self.node.label}（{type(exc).__name__}）"
                ) from exc
        return ActionResult(
            action="click",
            target=self.node.label,
            engine=self.strategy.engine.value,
            strategy_index=self.strategy_index,
            matched=1,
            elapsed_ms=(time.perf_counter() - start) * 1000,
        )

    def input(self, text: str) -> ActionResult:
        """Write ``text`` into the control (SetValue, else focus + keystrokes).

        Args:
            text: Text to write.

        Returns:
            ActionResult describing the input.

        Raises:
            ActionFailed: The control rejects both ValuePattern and keystrokes.
        """
        start = time.perf_counter()
        try:
            self.wrapper.set_edit_text(text)
        except Exception:  # noqa: BLE001 - read-only / no ValuePattern
            try:
                self.wrapper.set_focus()
                self.wrapper.type_keys(text, with_spaces=True)
            except Exception as exc:  # disabled / vanished
                raise ActionFailed(
                    f"输入失败：{self.node.label}（{type(exc).__name__}）"
                ) from exc
        return ActionResult(
            action="input",
            target=self.node.label,
            engine=self.strategy.engine.value,
            strategy_index=self.strategy_index,
            matched=1,
            elapsed_ms=(time.perf_counter() - start) * 1000,
        )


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
        restore: bool = False,
    ) -> DesktopDriver:
        """Attach to one window by handle, pid or title.

        Args:
            title: Window title to match (case-insensitive substring unless
                ``exact`` is true).
            pid: Owning process id.
            handle: Native window handle (takes precedence over title/pid).
            exact: Require an exact, case-sensitive title match.
            restore: Restore the window when it is minimized; otherwise a
                minimized window raises :class:`WindowMinimized` instead of
                failing later with off-screen rectangles.

        Returns:
            A driver bound to the first matching window.

        Raises:
            DesktopUnavailable: Backend not usable.
            WindowNotFound: Nothing matched the selector.
            WindowMinimized: Window is minimized and ``restore`` is false.
        """
        _require_backend()
        from pywinauto import Desktop

        if handle is not None:
            wrapper = cls._cached(handle)
            if wrapper is None:
                wrapper = Desktop(backend="uia").window(handle=handle).wrapper_object()
                cls._handle_cache[handle] = wrapper
            info = cls._ready(wrapper, restore=restore)
            cls._ensure_privilege(info)
            return cls(wrapper, info)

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
        info = cls._ready(wrapper, restore=restore, info=target)
        cls._ensure_privilege(info)
        return cls(wrapper, info)

    @classmethod
    def _ready(
        cls,
        wrapper: Any,
        *,
        restore: bool,
        info: WindowInfo | None = None,
    ) -> WindowInfo:
        """Return usable window info, restoring or rejecting a minimized window.

        Args:
            wrapper: Live UIA window wrapper.
            restore: Restore the window instead of raising.
            info: Already computed window info (avoids a second UIA round-trip).

        Returns:
            Window info with an on-screen rectangle.

        Raises:
            WindowMinimized: Window is minimized and ``restore`` is false.
        """
        try:
            minimized = bool(wrapper.is_minimized())
        except Exception:  # noqa: BLE001 - wrapper without that API
            return info if info is not None else cls._describe(wrapper)

        if not minimized:
            return info if info is not None else cls._describe(wrapper)

        title = (info.title if info is not None else None) or cls._describe(wrapper).title
        if not restore:
            raise WindowMinimized(title)
        wrapper.restore()
        return cls._describe(wrapper)

    @classmethod
    def _ensure_privilege(cls, info: WindowInfo) -> None:
        """Refuse a window that UIPI will silently ignore our input on.

        Args:
            info: Target window info (needs ``pid``).

        Raises:
            PrivilegeRequired: The target runs at a higher integrity level than
                this process (DESIGN.md §17.4).
        """
        if not info.pid:
            return
        target = integrity_level(info.pid)
        own = integrity_level(os.getpid())
        if target is None or own is None:
            return
        if target[0] > own[0]:
            raise PrivilegeRequired(info.title, target[1], own[1])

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
            process_name=_process_name(element.process_id),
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

    # -------------------------------------------------------------- locating

    @classmethod
    def for_target(cls, target: Target) -> DesktopDriver:
        """Attach to the window declared by ``target.app``.

        Args:
            target: Desktop target; ``app.window_title`` (substring) or
                ``app.window_re`` (regex) selects the window.

        Returns:
            A driver bound to the first matching window.

        Raises:
            DesktopUnavailable: Backend not usable.
            WindowNotFound: No window matched, or ``app`` carries no selector.
        """
        app = target.app or {}
        title = app.get("window_title")
        if title:
            return cls.attach(title=str(title))

        pattern = app.get("window_re")
        if pattern:
            regex = re.compile(str(pattern))
            for win in cls.windows():
                if regex.search(win.title):
                    return cls.attach(handle=win.handle)
            raise WindowNotFound(f"window_re={pattern!r}")

        raise WindowNotFound("target.app 缺少 window_title / window_re")

    # ------------------------------------------------------------------ grab

    @classmethod
    def window_at(cls, x: int, y: int) -> WindowInfo:
        """Top-level window covering a screen point (DESK-03).

        Uses Win32 ``WindowFromPoint`` (Z-order aware) rather than UIA's
        ``ElementFromPoint``, which returns visual overlays instead of the
        control you see.

        Args:
            x: Screen x coordinate.
            y: Screen y coordinate.

        Returns:
            Info of the owning top-level window.

        Raises:
            DesktopUnavailable: Backend not usable.
            WindowNotFound: No window under the point.
            WindowMinimized: The window is minimized (cannot be grabbed).
        """
        _require_backend()
        import win32con
        import win32gui

        hwnd = win32gui.WindowFromPoint((x, y))
        if not hwnd:
            raise WindowNotFound(f"point=({x}, {y})")
        root = win32gui.GetAncestor(hwnd, win32con.GA_ROOT) or hwnd
        return cls.attach(handle=root).info

    def control_at(self, x: int, y: int) -> ControlNode:
        """Most specific control covering a screen point (DESK-03).

        Args:
            x: Screen x coordinate.
            y: Screen y coordinate.

        Returns:
            The node with the smallest rectangle containing the point.

        Raises:
            NoControlAtPoint: The point falls outside every dumped control.
        """
        self._ensure_dump()
        hits = _nodes_at(self.nodes, x, y)
        if not hits:
            raise NoControlAtPoint(x, y, self.info.title)
        return hits[0]

    def build_candidates(self, node: ControlNode) -> list[dict[str, Any]]:
        """Generate candidate strategies for a grabbed control, with counts.

        Args:
            node: Control returned by :meth:`control_at`.

        Returns:
            Candidates sorted by (uniqueness first, engine rank, match count).
            Each entry is ``{"engine", "value", "matched", "note"}``.
        """
        self._ensure_dump()
        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()

        def add(engine: Engine, value: Any, note: str = "") -> None:
            if not value:
                return
            try:
                strategy = Strategy(engine=engine, value=value)
                matched = len(self._filter(strategy))
            except (ValueError, TypeError):
                return
            fingerprint = f"{engine.value}|{value!r}"
            if fingerprint in seen:
                return
            seen.add(fingerprint)
            candidates.append(
                {
                    "engine": engine.value,
                    "value": value,
                    "matched": matched,
                    "note": note,
                }
            )

        automation_id = node.automation_id.strip()
        name = node.name.strip()
        control_type = node.control_type.strip()
        class_name = node.class_name.strip()

        # 1) automation id — best uniqueness when the developer set one.
        add(Engine.AUTOMATION_ID, automation_id, "自动化 id")
        if automation_id and control_type:
            add(
                Engine.AUTOMATION_ID,
                {"automation_id": automation_id, "control_type": control_type},
                "id + 控件类型（消歧）",
            )
        # 2) name — falls back when no id; locale dependent.
        add(Engine.UIA_NAME, name, "控件名称")
        # 3) type + class, for id-less custom controls.
        if control_type and class_name:
            add(
                Engine.CONTROL_TYPE,
                {"control_type": control_type, "class_name": class_name},
                "类型 + 类名（消歧）",
            )
        add(Engine.CONTROL_TYPE, control_type, "控件类型")
        # 4) structural path — last resort, position bound.
        add(Engine.UIA_PATH, node.path, "结构路径（位置绑定）")

        rank = {
            Engine.AUTOMATION_ID: 0,
            Engine.UIA_NAME: 1,
            Engine.CONTROL_TYPE: 2,
            Engine.UIA_PATH: 3,
        }
        candidates.sort(
            key=lambda item: (
                item["matched"] != 1,
                rank.get(Engine(item["engine"]), 9),
                item["matched"],
            )
        )
        return candidates

    def locate_first(
        self, target: Target, *, refresh: bool = False
    ) -> DesktopHandle | None:
        """First control matched by the chain, tolerating ambiguity.

        Previewing ("show me where this is") must work even when a strategy
        matches several controls, so this never raises for ambiguity — unlike
        :meth:`locate`, which guards real actions.

        Args:
            target: Target whose strategy chain drives the search.
            refresh: Re-dump the tree first (the UI may have changed).

        Returns:
            A handle on the first match, or ``None`` when nothing matched.
        """
        if refresh or not self.nodes:
            self.dump()

        def first_hit() -> DesktopHandle | None:
            for index, strategy in enumerate(target.strategies):
                try:
                    hits = self._filter(strategy)
                except ElementRPAError:
                    raise  # 拒收类错误（match / 最小化 / 权限）必须浮出，不能当"没命中"
                except Exception:  # noqa: BLE001, S112 - try the next strategy
                    continue
                if not hits:
                    continue
                path, wrapper = hits[0]
                node = next((n for n in self.nodes if n.path == path), None)
                if node is None:
                    continue
                return DesktopHandle(
                    driver=self,
                    wrapper=wrapper,
                    node=node,
                    path=path,
                    strategy=strategy,
                    strategy_index=index,
                )
            return None

        found = first_hit()
        if found is None and not refresh:
            self.dump()  # 界面可能刚变过，重取一次再找
            found = first_hit()
        return found

    def count(self, target: Target) -> int:
        """Number of controls matched by the first strategy that hits.

        Args:
            target: Target whose strategy chain drives the search.

        Returns:
            Match count (0 when nothing in the chain matches).
        """
        self._ensure_dump()
        for strategy in target.strategies:
            hits = self._filter(strategy)
            if hits:
                return len(hits)
        return 0

    def locate(self, target: Target, *, timeout_ms: int = 5000) -> DesktopHandle:
        """Resolve a target to exactly one control.

        Strategies are tried in order. A strategy matching several controls is
        treated as ambiguous and skipped — taking the first would click
        whatever happens to come first.

        Args:
            target: Target whose strategy chain drives the search.
            timeout_ms: How long to keep retrying before giving up.

        Returns:
            A handle bound to the unique match.

        Raises:
            DesktopUnavailable: Backend not usable.
            LocateTimeout: No strategy produced a unique match in time.
        """
        deadline = time.monotonic() + max(timeout_ms, 0) / 1000
        while True:
            self._ensure_dump()
            failures: list[str] = []

            for index, strategy in enumerate(target.strategies):
                try:
                    hits = self._filter(strategy)
                except Exception as exc:  # noqa: BLE001 - report then try next
                    failures.append(f"{strategy.engine.value}: 异常 {exc}")
                    continue

                if len(hits) == 1:
                    path, wrapper = hits[0]
                    node = next((n for n in self.nodes if n.path == path), None)
                    if node is None:  # pragma: no cover - cache/tree mismatch
                        failures.append(f"{strategy.engine.value}: 节点缓存不一致")
                        continue
                    return DesktopHandle(
                        driver=self,
                        wrapper=wrapper,
                        node=node,
                        path=path,
                        strategy=strategy,
                        strategy_index=index,
                    )

                failures.append(
                    f"{strategy.engine.value}: "
                    + ("0 命中" if not hits else f"歧义 {len(hits)} 个（不猜）")
                )

            if time.monotonic() >= deadline:
                raise LocateTimeout(target.name, failures, timeout_ms / 1000)
            self.nodes = []  # 界面可能已变化：下一轮重新 dump
            time.sleep(0.2)

    def read(self, target: Target, *, timeout_ms: int = 5000) -> str:
        """Read the first control matched by the chain.

        Reading is non-destructive, so ambiguity is tolerated here: the first
        match wins (``click`` / ``input`` still require a unique match).

        Args:
            target: Target to read.
            timeout_ms: Locate timeout, in milliseconds.

        Returns:
            The control value (see :meth:`DesktopHandle.read`).

        Raises:
            LocateTimeout: Nothing in the chain matched.
        """
        handle = self._first_match(target)
        if handle is None:
            raise LocateTimeout(target.name, ["read: 0 命中"], timeout_ms / 1000)
        return handle.read()

    def _first_match(self, target: Target) -> DesktopHandle | None:
        """First control matched by the chain, ignoring ambiguity."""
        self._ensure_dump()
        for index, strategy in enumerate(target.strategies):
            try:
                hits = self._filter(strategy)
            except ElementRPAError:
                raise  # 拒收类错误必须浮出，不能当"没命中"
            except Exception:  # noqa: BLE001, S112 - try the next strategy
                continue
            if not hits:
                continue
            path, wrapper = hits[0]
            node = next((n for n in self.nodes if n.path == path), None)
            if node is None:
                continue
            return DesktopHandle(
                driver=self,
                wrapper=wrapper,
                node=node,
                path=path,
                strategy=strategy,
                strategy_index=index,
            )
        return None

    def click(self, target: Target, *, timeout_ms: int = 5000) -> ActionResult:
        """Locate ``target`` and click it.

        Args:
            target: Target to click.
            timeout_ms: Locate timeout, in milliseconds.

        Returns:
            ActionResult describing the click.
        """
        return self.locate(target, timeout_ms=timeout_ms).click()

    def input(
        self, target: Target, text: str, *, timeout_ms: int = 5000
    ) -> ActionResult:
        """Locate ``target`` and write ``text`` into it.

        Args:
            target: Target receiving the text.
            text: Text to write.
            timeout_ms: Locate timeout, in milliseconds.

        Returns:
            ActionResult describing the input.
        """
        return self.locate(target, timeout_ms=timeout_ms).input(text)

    def _ensure_dump(self) -> None:
        """Dump the tree once; later calls reuse the cached nodes."""
        if not self.nodes:
            self.dump()

    def _filter(self, strategy: Strategy) -> list[tuple[str, Any]]:
        """Return ``(path, wrapper)`` for every control matching a strategy.

        ``strategy.match`` applies to every criterion at once (DESIGN §5.2,
        same semantics as the browser's text engines); ``uia_path`` is a
        structural locator and keeps refusing ``match``.

        Raises:
            UnsupportedAction: ``uia_path`` carries ``match``.
            ActionFailed: A regex / glob pattern does not compile.
        """
        if strategy.engine is Engine.UIA_PATH:
            if strategy.match is not None:
                raise UnsupportedAction(
                    action="match",
                    kind="desktop",
                    detail="uia_path 是结构定位，没有模糊匹配语义",
                    hint="去掉 match 字段；模糊匹配请用 uia_name / "
                        "uia_automation_id 等文本引擎（支持 contains/regex/glob）",
                )
            path = _normalize_path(str(strategy.value))
            wrapper = self._path_cache.get(path)
            return [(path, wrapper)] if wrapper is not None else []

        criteria = _criteria(strategy)
        if not criteria:
            return []
        return [
            (path, wrapper)
            for path, wrapper in self._path_cache.items()
            if _matches(wrapper, criteria, strategy.match)
        ]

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
