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


class UnsupportedAction(ElementRPAError):
    """The action exists for other target kinds but not for this one.

    Raised when a script mixes a kind-specific option with a kind that does
    not implement it (for example ``button="right"`` on a desktop element),
    instead of silently ignoring the option.
    """

    def __init__(self, action: str, kind: str, detail: str, hint: str = "") -> None:
        message = f"{kind} 元素不支持 {action}：{detail}"
        if hint:
            message += f"\n  → {hint}"
        super().__init__(message)
        self.action = action
        self.kind = kind
        self.detail = detail


class NativeUnavailable(ElementRPAError):
    """native messaging 的注册表/命名管道在当前平台不可用。

    这些能力依赖 Windows 注册表与命名管道；在 Linux/macOS 上调用
    ``native install`` / ``uninstall`` 会抛本错误（``status`` 等只读路径仍可用）。
    """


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


class NoControlAtPoint(ElementRPAError):
    """The clicked point does not fall inside any dumped control.

    Raised by the desktop grab flow when the user clicks blank space, a window
    border, or an area the UIA tree does not expose.
    """

    def __init__(self, x: int, y: int, window_title: str) -> None:
        super().__init__(
            f"坐标 ({x}, {y}) 处没有可识别的控件（窗口：{window_title!r}）\n"
            "  → 往目标控件中心再点一次；若整块区域都没有控件，说明该界面未暴露 UIA"
        )
        self.x = x
        self.y = y
        self.window_title = window_title


class WindowMinimized(ElementRPAError):
    """The target window is minimized, so its controls cannot be acted on.

    A minimized window reports off-screen rectangles and rejects coordinate
    clicks, which would otherwise fail deep inside an action with a confusing
    message. Raised up-front so the caller can restore the window first (or
    pass ``restore=True`` when attaching).
    """

    def __init__(self, title: str) -> None:
        super().__init__(
            f"窗口已最小化，无法定位控件：{title!r}\n"
            "  → 先还原窗口，或用 DesktopDriver.attach(..., restore=True) 让驱动代为还原"
        )
        self.title = title


class ImageUnavailable(ElementRPAError):
    """The image backend (screen capture / OpenCV) cannot be used.

    Raised when ``mss`` or ``opencv-python-headless`` is missing, or when the
    screen cannot be captured (no interactive session). The message carries
    the fix.
    """


class TemplateMissing(ElementRPAError):
    """A ``template`` strategy points at a template file that does not exist."""

    def __init__(self, path: str, target_name: str) -> None:
        super().__init__(
            f"template for {target_name!r} not found: {path}\n"
            "  → 重新抓取模板，或修正 templates[].file"
            "（相对元素 YAML 所在目录，如 tpl/xxx.png）"
        )
        self.path = path
        self.target_name = target_name


class FlowInvalid(ElementRPAError):
    """A flow file is unusable: broken YAML, bad schema, or a dangling reference.

    Flows are validated as a whole before anything runs — a flow that would fail
    on step 4 must not start step 1.
    """


class StepFailed(ElementRPAError):
    """A flow step failed after its retries were exhausted.

    The original error is kept as ``__cause__``; the message carries the step
    index / id so a report can point at it without re-parsing logs.
    """

    def __init__(self, step_index: int, step_id: str, cause: BaseException) -> None:
        super().__init__(
            f"步骤 {step_index}（{step_id}）失败：{type(cause).__name__}: {cause}"
        )
        self.step_index = step_index
        self.step_id = step_id


class CredentialUnavailable(ElementRPAError):
    """The credential store cannot be used on this machine.

    Raised when DPAPI is unavailable (non-Windows) or the store file cannot be
    read/decrypted. The message carries the fix.
    """


class CredentialMissing(ElementRPAError):
    """A ``{{creds.x}}`` reference points at a name that is not stored."""

    def __init__(self, name: str, known: list[str]) -> None:
        available = ", ".join(sorted(known)) or "（空）"
        super().__init__(
            f"没有凭据 {name!r}\n"
            f"  已有：{available}\n"
            f"  → elementrpa cred set {name}"
        )
        self.name = name
        self.known = sorted(known)


class PrivilegeRequired(ElementRPAError):
    """The target window runs at a higher integrity level than this process.

    Windows UIPI silently drops input aimed at elevated windows, so the desktop
    driver refuses up front instead of "clicking with no effect"
    (DESIGN.md §17.4).
    """

    def __init__(self, window: str, target_level: str, own_level: str) -> None:
        super().__init__(
            f"无法操作 {window!r}：目标窗口以更高权限运行（{target_level}），"
            f"当前进程是 {own_level}\n"
            "  → 用同等权限启动 elementRPA（右键以管理员身份运行），"
            "或从目标应用里去掉管理员权限\n"
            "  → 本工具不做提权/注入绕过"
        )
        self.window = window
        self.target_level = target_level
        self.own_level = own_level
