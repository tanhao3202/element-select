"""Pure builders for grabbed elements (DESIGN.md §12).

No Tkinter and no Win32 here on purpose: the GUI layer collects the input, these
functions turn it into a :class:`Target`. That keeps the YAML shape unit-testable
on every platform and in CI.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from elementrpa.core.models import (
    BrowserContext,
    Capture,
    Engine,
    Expect,
    Kind,
    ParamSpec,
    Strategy,
    Target,
)
from elementrpa.drivers.desktop import ControlNode, WindowInfo

_UNSAFE = re.compile(r'[\s/:*?"<>|]+')

#: Chinese label per library kind, shared by the GUI and error messages.
KIND_LABELS: dict[Kind, str] = {
    Kind.BROWSER: "浏览器",
    Kind.DESKTOP: "桌面",
    Kind.IMAGE: "图片",
}

_GROUP_EXAMPLES = {
    Kind.BROWSER: "browser/poc/login",
    Kind.DESKTOP: "desktop/shadowbot",
    Kind.IMAGE: "image/icons",
}

#: Chinese suffix per UIA control type, so ``Button`` ends up as ``…按钮``.
_CONTROL_SUFFIX: dict[str, str] = {
    "Button": "按钮",
    "Edit": "输入框",
    "Text": "文本",
    "CheckBox": "复选框",
    "RadioButton": "单选框",
    "ComboBox": "下拉框",
    "ListItem": "列表项",
    "MenuItem": "菜单项",
    "TabItem": "页签",
    "TreeItem": "树节点",
    "DataItem": "数据项",
    "Hyperlink": "链接",
    "Window": "窗口",
    "Pane": "面板",
}


def group_kind_error(group: str, kind: Kind) -> str | None:
    """Validate that a target group belongs to the grabbed ``kind``.

    A desktop element stored under ``browser/...`` would load but never resolve
    (the library routes by folder), so the grab dialog rejects it up-front.

    Args:
        group: Group path typed in the grab dialog, e.g. ``desktop/shadowbot``.
        kind: Kind of the element being saved.

    Returns:
        An error message, or ``None`` when the group matches.
    """
    prefix = group.strip("/").split("/")[0]
    if prefix == kind.value:
        return None
    example = _GROUP_EXAMPLES[kind]
    return (
        f"{KIND_LABELS[kind]}元素必须存放在 {kind.value}/ 分组下\n例如：{example}"
    )


def slug(text: str, *, limit: int = 30) -> str:
    """Turn arbitrary control text into a filesystem- and YAML-safe name."""
    cleaned = _UNSAFE.sub("-", str(text).strip())[:limit].strip("-")
    return cleaned or "新元素"


def suggest_desktop_name(node: ControlNode) -> str:
    """Derive a readable element name from a grabbed control.

    Args:
        node: Control returned by :meth:`DesktopDriver.control_at`.

    Returns:
        A short name such as ``新建应用按钮``; never empty.
    """
    base = (node.name or node.automation_id or "").strip()
    if not base:
        base = f"{node.control_type}-{node.index}" if node.control_type else "新元素"
    name = slug(base)
    suffix = _CONTROL_SUFFIX.get(node.control_type, "")
    if suffix and not name.endswith(suffix):
        name = (name + suffix)[:30]
    return name


def desktop_app(window: WindowInfo) -> dict[str, Any]:
    """``app`` block for a grabbed desktop element.

    ``window_title`` is what :meth:`DesktopDriver.for_target` matches on, so it
    is stored verbatim (substring match). ``process_name`` is diagnostic only.
    """
    app: dict[str, Any] = {"window_title": window.title}
    if window.process_name:
        app["process_name"] = window.process_name
    return app


def desktop_capture(window: WindowInfo, node: ControlNode) -> Capture:
    """Provenance recorded when a desktop element is grabbed."""
    return Capture(
        app_version=window.process_name or window.class_name or None,
        captured_at=datetime.now(),
        note=(
            f"GUI 抓取（桌面 pick）· 窗口「{window.title}」pid {window.pid}"
            f" · {node.control_type} @ ({node.rect.left}, {node.rect.top})"
            if node.rect
            else f"GUI 抓取（桌面 pick）· 窗口「{window.title}」pid {window.pid}"
        ),
    )


def desktop_target(
    *,
    name: str,
    expect: str,
    strategies: list[dict[str, Any]],
    window: WindowInfo,
    control: ControlNode,
    params: list[dict[str, Any]] | None = None,
) -> Target:
    """Assemble the ``kind: desktop`` target a grab produces.

    Args:
        name: Element name (unique within the group).
        expect: ``"one"`` or ``"many"``.
        strategies: Candidate strategies the user kept.
        window: Window the control was grabbed from.
        control: The grabbed control (used for the capture note).
        params: Parameters registered through "设为参数…".

    Returns:
        A target ready for ``ElementLibrary.create_target``.
    """
    return Target(
        id="",
        name=name,
        kind=Kind.DESKTOP,
        expect=Expect(expect),
        tags=["grab"],
        capture=desktop_capture(window, control),
        app=desktop_app(window),
        params=[ParamSpec(**item) for item in (params or [])],
        strategies=[Strategy(**item) for item in strategies],
    )


def browser_target(
    *,
    name: str,
    expect: str,
    strategies: list[dict[str, Any]],
    url: str,
    browser_version: str,
    params: list[dict[str, Any]] | None = None,
    url_pattern: str | None = None,
) -> Target:
    """Assemble the ``kind: browser`` target a grab produces.

    Args:
        name: Element name.
        expect: ``"one"`` or ``"many"``.
        strategies: Candidate strategies the user kept.
        url: Page the element was grabbed on (used for ``context``).
        browser_version: Chrome version string.
        params: Parameters registered through "设为参数…".
        url_pattern: Pre-computed scope pattern; derived from ``url`` when omitted.
    """
    pattern = url_pattern if url_pattern is not None else _url_pattern(url)
    return Target(
        id="",
        name=name,
        kind=Kind.BROWSER,
        expect=Expect(expect),
        tags=["grab"],
        capture=Capture(
            app_version=f"Chrome {browser_version}" if browser_version else None,
            captured_at=datetime.now(),
            note="GUI 抓取（浏览器 pick）",
        ),
        context=BrowserContext(url_pattern=pattern) if pattern else None,
        params=[ParamSpec(**item) for item in (params or [])],
        strategies=[Strategy(**item) for item in strategies],
    )


#: Sub-directory (next to the element YAML) that holds template PNGs.
TEMPLATE_DIR = "tpl"

#: Below this grayscale std a template is too flat to match reliably.
FLAT_TEMPLATE_STD = 8.0

#: Characters Windows forbids in a file name (plus path separators and spaces).
_FILE_UNSAFE = re.compile(r'[\\/:*?"<>|\s]+')


def suggest_image_name(width: int, height: int) -> str:
    """Default element name for a grabbed rectangle.

    Args:
        width: Rectangle width in physical pixels.
        height: Rectangle height in physical pixels.

    Returns:
        A readable name such as ``图片元素-94x24``.
    """
    return f"图片元素-{int(width)}x{int(height)}"


def template_filename(name: str, scale: float) -> str:
    """File name for a template, keyed by element name and capture scale.

    Names are unique within a group (the library enforces it), so
    ``<name>_<scale>.png`` cannot collide — which is why no target id is needed
    before the file is written. CJK is kept (proven to work through
    ``np.fromfile + cv2.imdecode``), path-hostile characters are replaced.

    Args:
        name: Element name the template belongs to.
        scale: Display scale at capture time (``1.25`` → ``_125``).

    Returns:
        A relative path fragment such as ``指令搜索框_100.png``.
    """
    percent = round(scale * 100) if scale > 0 else 100
    base = _FILE_UNSAFE.sub("_", str(name).strip())[:40].strip("_") or "template"
    return f"{base}_{percent}.png"


def image_capture(
    *,
    rect: tuple[int, int, int, int],
    dpi_scale: float,
    resolution: tuple[int, int],
    theme: str = "light",
) -> Capture:
    """Provenance for a grabbed image template (DESIGN.md §4).

    Args:
        rect: Grabbed rectangle in physical pixels.
        dpi_scale: Display scale at capture time.
        resolution: Screen resolution in physical pixels.
        theme: ``light`` / ``dark``; recorded so a mismatch is diagnosable.
    """
    left, top, right, bottom = rect
    return Capture(
        captured_at=datetime.now(),
        dpi_scale=round(dpi_scale, 2),
        resolution=[int(resolution[0]), int(resolution[1])],
        theme=theme or None,
        rect=[int(left), int(top), int(right), int(bottom)],
        note=(
            f"GUI 抓取（图片框选）· 区域 ({left}, {top}) "
            f"{right - left}×{bottom - top} @ {round(dpi_scale * 100)}%"
        ),
    )


def grab_outline(
    captured: list[int] | tuple[int, int, int, int] | None,
) -> tuple[int, int, int, int] | None:
    """Turn a stored grab rectangle into overlay ``(left, top, width, height)``.

    Used to mark *where the template came from* when validation finds nothing:
    the user asked for a box around the region they grabbed, and on a miss that
    region is the only meaningful coordinate left (DESIGN.md §15.6).

    Args:
        captured: ``[left, top, right, bottom]`` in physical pixels, if known.

    Returns:
        ``(left, top, width, height)``, or ``None`` when the element predates
        ``capture.rect`` or the rectangle is degenerate.
    """
    if not captured or len(captured) != 4:
        return None
    left, top, right, bottom = (int(value) for value in captured)
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return None
    return left, top, width, height


def template_contrast(png: bytes) -> float:
    """Grayscale standard deviation of a captured template.

    A nearly flat crop (std < :data:`FLAT_TEMPLATE_STD`) has almost no signal
    for ``matchTemplate`` — it will happily score high on any similarly flat
    area elsewhere on screen. The picker warns about it at grab time instead of
    letting the user discover it during a failed validate (DESIGN.md §15.6).

    Args:
        png: PNG bytes of the cropped region.

    Returns:
        The standard deviation, or ``0.0`` when the bytes cannot be decoded.
    """
    import cv2
    import numpy as np

    data = np.frombuffer(png, dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if image is None:
        return 0.0
    return float(image.std())


def image_target(
    *,
    name: str,
    template_file: str,
    scale: float,
    rect: tuple[int, int, int, int],
    resolution: tuple[int, int],
    threshold: float | None = None,
    grayscale: bool = True,
    multi: bool = False,
    expect: str = "one",
    theme: str = "light",
) -> Target:
    """Assemble the ``kind: image`` target a rectangle grab produces.

    Args:
        name: Element name (unique within the group).
        template_file: ``tpl/…png`` path relative to the element YAML.
        scale: Capture-time display scale, stored on the variant.
        rect: Grabbed rectangle in physical pixels (documented in ``capture``).
        resolution: Screen resolution in physical pixels.
        threshold: Optional similarity threshold; ``None`` keeps the default.
        grayscale: Compare in grayscale (the sane default for RPA).
        multi: Allow multiple hits (``expect: many`` scenarios).
        expect: ``"one"`` or ``"many"``.
        theme: ``light`` / ``dark``.

    Returns:
        A target ready for ``ElementLibrary.create_target``.
    """
    variant: dict[str, Any] = {"file": f"{TEMPLATE_DIR}/{template_file}", "scale": scale}
    if threshold is not None:
        variant["threshold"] = threshold
    payload: dict[str, Any] = {"templates": [variant], "grayscale": grayscale, "multi": multi}
    return Target(
        id="",
        name=name,
        kind=Kind.IMAGE,
        expect=Expect(expect),
        tags=["grab"],
        capture=image_capture(
            rect=rect, dpi_scale=scale, resolution=resolution, theme=theme
        ),
        strategies=[Strategy(engine=Engine.TEMPLATE, value=payload)],
    )


def append_variant(
    strategies: list[dict[str, Any]],
    file: str,
    *,
    scale: float,
    threshold: float | None = None,
) -> list[dict[str, Any]]:
    """Return a copy of an image target's strategies with one more variant.

    Used when the same UI is re-grabbed at another scale (or after a restyle):
    the new PNG is appended to the existing ``templates`` list instead of
    creating a second element with the same name (DESIGN.md §4 — variants are
    tried in order, so keeping both is the point).

    Args:
        strategies: Existing strategy dicts of the image target.
        file: New template file name (relative to ``tpl/``).
        scale: Capture-time display scale of the new variant.
        threshold: Optional threshold for the new variant.

    Returns:
        Deep-copied strategy list with the variant appended.
    """
    import copy

    updated = copy.deepcopy(strategies)
    variant: dict[str, Any] = {"file": f"{TEMPLATE_DIR}/{file}", "scale": scale}
    if threshold is not None:
        variant["threshold"] = threshold
    for strategy in updated:
        if strategy.get("engine") != Engine.TEMPLATE.value:
            continue
        payload = strategy.setdefault("value", {})
        payload.setdefault("templates", []).append(variant)
        break
    else:  # pragma: no cover - an image target without a template strategy is broken
        updated.append(
            Strategy(engine=Engine.TEMPLATE, value={"templates": [variant]}).model_dump(
                mode="json", exclude_none=True
            )
        )
    return updated


def _url_pattern(url: str) -> str:
    """Reduce a URL to a scope pattern (scheme + host + path)."""
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
    except ValueError:
        return url
    if parsed.scheme in ("http", "https"):
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    return url


def interpret_click(
    *,
    esc: bool,
    clicked: bool,
    cursor: tuple[int, int],
    ignore_rect: tuple[int, int, int, int] | None,
    expired: bool,
) -> tuple[str, tuple[int, int] | None]:
    """Decide what one polling tick of the desktop grab means (DESK-03).

    Kept here (no Tkinter, no Win32) so the state machine is testable on any
    platform; :mod:`elementrpa.picker.desk_pick` only feeds it real input.

    Args:
        esc: Escape is currently down.
        clicked: A left click happened since the previous tick.
        cursor: Current screen position.
        ignore_rect: ``(left, top, right, bottom)`` to ignore — our own hint
            window, so clicking the countdown does not capture the hint.
        expired: The overall timeout has passed.

    Returns:
        ``("click", point)`` / ``("cancel", None)`` / ``("timeout", None)`` /
        ``("wait", None)``.
    """
    if esc:
        return "cancel", None
    if clicked:
        x, y = cursor
        if ignore_rect is not None:
            left, top, right, bottom = ignore_rect
            if left <= x <= right and top <= y <= bottom:
                return "wait", None
        return "click", cursor
    if expired:
        return "timeout", None
    return "wait", None
