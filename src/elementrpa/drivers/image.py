"""Image driver — template matching against the live screen (DESIGN.md §13).

The image backend is the last resort of the locator chain: when no semantic
locator (DOM / UIA) can describe the target, look for its pixels. It is fully
decoupled from the browser and desktop drivers, and works on any platform the
``mss`` screenshot backend supports.

Layering matters here: only :meth:`ImageDriver._match` touches OpenCV, while
variant selection, region arithmetic and NMS are pure functions — so most of
this module is testable without the native dependency.

Example:
    >>> from elementrpa.drivers.image import ImageDriver
    >>> drv = ImageDriver(base_dir="library/image/poc/登录按钮")
    >>> handle = drv.locate_first(target)
    >>> print(handle.rect.as_tuple(), round(handle.score, 3))
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Self

from elementrpa.core.errors import (
    ActionFailed,
    EnvironmentMismatch,
    ImageUnavailable,
    LocateTimeout,
    TemplateMissing,
)
from elementrpa.core.models import (
    Engine,
    Expect,
    Strategy,
    Target,
    TemplatePayload,
    TemplateVariant,
)
from elementrpa.core.result import ActionResult
from elementrpa.drivers.desktop import Rect

#: How long :meth:`ImageDriver.locate` keeps re-matching before giving up.
DEFAULT_TIMEOUT_MS = 5000

#: Budget for the cross-library fallback (DESIGN.md §14.1) when not declared.
DEFAULT_FALLBACK_TIMEOUT_MS = 2000

#: Similarity used when neither the variant nor the strategy sets a threshold.
DEFAULT_THRESHOLD = 0.85

#: IoU above which two boxes are considered the same hit (DESIGN.md §4).
NMS_IOU = 0.3

#: Poll interval between match attempts inside :meth:`ImageDriver.locate`.
POLL_INTERVAL_S = 0.15

#: Smallest margin around ``capture.rect`` when searching near the grab point.
HINT_MARGIN_PX = 64

#: Margin as a fraction of the grabbed size (bigger elements drift further).
HINT_MARGIN_RATIO = 0.5

#: Display-scale drift (fraction) above which the rescale pass kicks in.
ENV_DRIFT_RATIO = 0.05


def _require_backend() -> None:
    """Ensure the screenshot / matching backend is importable.

    Raises:
        ImageUnavailable: ``mss``, ``numpy`` or ``opencv-python-headless``
            is missing. The message carries the install command.
    """
    try:
        import mss  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on install
        raise ImageUnavailable(
            "mss is not installed; run: uv add mss opencv-python-headless"
        ) from exc
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on install
        raise ImageUnavailable(
            "opencv-python-headless / numpy is not installed; run: "
            "uv add mss opencv-python-headless"
        ) from exc


def has_interactive_desktop() -> bool:
    """Whether the current session has an unlocked, interactive desktop.

    ``mss`` (GDI) returns an all-black frame when the workstation is locked or
    an RDP session is disconnected — a silently useless screenshot that would
    later match any black template with score 1.0. Checking up-front turns that
    into an actionable error instead of a mysterious "matched" result.

    Returns:
        ``True`` on non-Windows platforms (no cheap check available).
    """
    if sys.platform != "win32":
        return True
    import ctypes

    try:
        return bool(ctypes.windll.user32.GetForegroundWindow())
    except (AttributeError, OSError):  # pragma: no cover - defensive
        return True


def _wait_for_desktop(attempts: int = 3, delay: float = 0.05) -> bool:
    """Give the desktop a moment before declaring it unusable.

    Window activation briefly reports ``GetForegroundWindow() == 0`` while a
    window is being created or destroyed, so a single check can fail on a
    perfectly healthy desktop. Retrying a few times keeps the guard strict
    (locked really means locked) without turning a race into an error.

    Args:
        attempts: How many checks to make.
        delay: Seconds to sleep between checks.

    Returns:
        ``True`` as soon as the desktop answers.
    """
    for attempt in range(attempts):
        if has_interactive_desktop():
            return True
        if attempt + 1 < attempts:
            time.sleep(delay)
    return False


def system_scale() -> float:
    """Current Windows display scale as a ratio (``1.0`` = 100%).

    Uses the *system* scaling rather than the effective per-monitor one: image
    templates are stored per scale (100% / 125% / 150%), which is a system-wide
    setting in practice.

    Returns:
        ``1.0`` on non-Windows, or when neither API can report the value.
    """
    if sys.platform != "win32":
        return 1.0
    import ctypes

    try:
        scale = int(ctypes.windll.shcore.GetScaleFactorForDevice(0))
        if scale > 0:
            return round(scale / 100.0, 2)
    except (AttributeError, OSError):  # pragma: no cover - pre Win8.1
        pass
    try:
        dpi = int(ctypes.windll.user32.GetDpiForSystem())
    except (AttributeError, OSError):  # pragma: no cover - pre Win10 1607
        return 1.0
    return round(dpi / 96.0, 2) if dpi > 0 else 1.0


def physical_to_input(x: int, y: int, scale: float) -> tuple[int, int]:
    """Convert a physical-pixel point into the coordinates Windows expects.

    UIA rectangles and ``mss`` frames are in physical pixels, while an
    unaware process (which is what we are, deliberately — see DESIGN.md §14.2)
    gets its ``SetCursorPos`` / ``SendInput`` coordinates virtualised to
    *logical* pixels. At 125% scaling the raw physical point would land a
    quarter of the way off, so the two spaces have to be reconciled here.

    Args:
        x: Physical x coordinate.
        y: Physical y coordinate.
        scale: Display scale ratio (``1.0`` = 100%).

    Returns:
        ``(x, y)`` in logical pixels — identical to the input when ``scale``
        is 1.0 (or nonsensical, which is treated as 1.0).
    """
    if scale <= 0:
        return (x, y)
    return (round(x / scale), round(y / scale))


def click_physical(x: int, y: int, *, scale: float | None = None) -> tuple[int, int]:
    """Left-click once at a physical-pixel point.

    Args:
        x: Physical x coordinate (the same space UIA / mss report).
        y: Physical y coordinate.
        scale: Display scale override; defaults to :func:`system_scale`.

    Returns:
        The logical point actually handed to the OS.

    Raises:
        ImageUnavailable: Not running on Windows (only Win32 implements the
            injection here), so the caller gets an install-independent message.
    """
    if sys.platform != "win32":
        raise ImageUnavailable(
            "图片点击依赖 Win32 的鼠标注入（SendInput）"
            f"（当前平台：{sys.platform}）\n"
            "  → 图片定位（locate / count）跨平台可用，点击仅支持 Windows"
        )
    import ctypes

    ratio = system_scale() if scale is None else scale
    input_x, input_y = physical_to_input(x, y, ratio)
    user32 = ctypes.windll.user32
    user32.SetCursorPos(input_x, input_y)
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTDOWN
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTUP
    return (input_x, input_y)


def iou(first: Rect, second: Rect) -> float:
    """Intersection-over-union of two rectangles.

    Args:
        first: First rectangle.
        second: Second rectangle.

    Returns:
        ``0.0`` when they do not overlap, otherwise the IoU ratio.
    """
    left = max(first.left, second.left)
    top = max(first.top, second.top)
    right = min(first.right, second.right)
    bottom = min(first.bottom, second.bottom)
    if right <= left or bottom <= top:
        return 0.0
    inter = (right - left) * (bottom - top)
    union = first.width * first.height + second.width * second.height - inter
    return inter / union if union > 0 else 0.0


def pick_variants(
    templates: list[TemplateVariant], scale: float | None = None
) -> list[TemplateVariant]:
    """Order template variants for the current display scale (DESIGN.md §4).

    Exact-scale variants come first, then scale-agnostic ones (``scale: null``),
    then the rest by ascending distance — a slightly wrong variant still beats
    declaring failure, so nothing is dropped unless it simply is not needed.

    Args:
        templates: Declared variants, in author order.
        scale: Current scale ratio; ``None`` keeps the author order.

    Returns:
        The variants to try, in order.
    """
    if scale is None or not templates:
        return list(templates)
    exact: list[TemplateVariant] = []
    generic: list[TemplateVariant] = []
    near: list[tuple[float, int, TemplateVariant]] = []
    for position, variant in enumerate(templates):
        if variant.scale is None:
            generic.append(variant)
        elif abs(variant.scale - scale) < 1e-6:
            exact.append(variant)
        else:
            near.append((abs(variant.scale - scale), position, variant))
    near.sort(key=lambda item: (item[0], item[1]))
    return exact + generic + [variant for _, _, variant in near]


def region_rect(region: list[float] | None, screen: Rect) -> Rect:
    """Convert a relative search region into physical pixels.

    Args:
        region: ``[x1, y1, x2, y2]`` screen ratios, or ``None`` for full screen.
        screen: Screen rectangle reported by the capture backend.

    Returns:
        The region in physical pixels, clamped to ``screen``.
    """
    if region is None:
        return screen
    x1, y1, x2, y2 = region
    left = screen.left + round(screen.width * x1)
    top = screen.top + round(screen.height * y1)
    right = screen.left + round(screen.width * x2)
    bottom = screen.top + round(screen.height * y2)
    left = max(screen.left, min(screen.right - 1, left))
    top = max(screen.top, min(screen.bottom - 1, top))
    right = max(left + 1, min(screen.right, right))
    bottom = max(top + 1, min(screen.bottom, bottom))
    return Rect(left, top, right, bottom)


def hint_rect(
    capture_rect: list[int] | tuple[int, int, int, int] | None,
    screen: Rect,
    *,
    margin_px: int = HINT_MARGIN_PX,
    margin_ratio: float = HINT_MARGIN_RATIO,
) -> Rect | None:
    """Search window around the grab rectangle (``None`` when there is none).

    The template was cut out at a known place, and UI elements rarely teleport.
    Searching *only* there is what stops a low-contrast template from
    "confidently" matching an unrelated look-alike on the other side of the
    screen (DESIGN.md §13.6).

    Args:
        capture_rect: ``[left, top, right, bottom]`` of the grab, physical px.
        screen: Screen rectangle reported by the capture backend.
        margin_px: Minimum margin on every side.
        margin_ratio: Extra margin as a fraction of the larger side.

    Returns:
        The clamped search window, or ``None`` when ``capture_rect`` is absent.
    """
    if not capture_rect or len(capture_rect) != 4:
        return None
    left, top, right, bottom = (int(value) for value in capture_rect)
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return None
    margin = max(int(margin_px), round(max(width, height) * margin_ratio))
    return Rect(
        max(screen.left, left - margin),
        max(screen.top, top - margin),
        min(screen.right, right + margin),
        min(screen.bottom, bottom + margin),
    )


@dataclass(frozen=True, slots=True)
class Hit:
    """One template match on screen."""

    rect: Rect
    score: float
    variant: TemplateVariant
    hinted: bool = False
    degraded: bool = False


@dataclass(frozen=True, slots=True)
class ImageHandle:
    """A resolved image target (mirrors ``DesktopHandle`` semantics)."""

    driver: ImageDriver
    rect: Rect
    score: float
    template: TemplateVariant
    strategy: Strategy
    strategy_index: int
    matched: int
    hinted: bool = False
    degraded: bool = False

    def as_dict(self) -> dict[str, Any]:
        """Serialise for ``--json`` output."""
        return {
            "rect": list(self.rect.as_tuple()),
            "size": [self.rect.width, self.rect.height],
            "score": round(self.score, 4),
            "template": self.template.file,
            "scale": self.template.scale,
            "strategy_index": self.strategy_index,
            "matched": self.matched,
            "hinted": self.hinted,
            "degraded": self.degraded,
        }


def nms(hits: list[Hit], threshold: float = NMS_IOU) -> list[Hit]:
    """Drop overlapping duplicates, keeping the highest score.

    Args:
        hits: Candidate hits in any order.
        threshold: IoU above which a box counts as a duplicate.

    Returns:
        Non-overlapping hits, best score first.
    """
    kept: list[Hit] = []
    for hit in sorted(hits, key=lambda item: item.score, reverse=True):
        if all(iou(hit.rect, other.rect) <= threshold for other in kept):
            kept.append(hit)
    return kept


class ImageDriver:
    """Screen-capture + template-matching driver for ``kind: image`` targets.

    Args:
        base_dir: Directory that ``templates[].file`` paths are relative to —
            in a library this is the folder holding the element YAML.
        scale: Override the detected display scale (tests, or a template set
            captured on another machine).
    """

    def __init__(
        self, base_dir: Path | str = ".", *, scale: float | None = None
    ) -> None:
        _require_backend()
        self.base_dir = Path(base_dir)
        self._scale = scale
        self._sct: Any | None = None
        self._last_best = 0.0
        self._last_offsite: tuple[float, Rect | None] | None = None
        self._last_best_local = 0.0
        self._miss_context: tuple[Any, ...] | None = None
        #: Human-readable explanation of the last search (``None`` when clean).
        self.last_note: str | None = None

    # ------------------------------------------------------------- screens

    @property
    def scale(self) -> float:
        """Display scale ratio used to choose template variants."""
        if self._scale is None:
            self._scale = system_scale()
        return self._scale

    def _capture(self) -> Any:
        """Lazily created ``mss`` instance (reused across grabs)."""
        if self._sct is None:
            import mss

            self._sct = mss.mss()
        return self._sct

    def screen(self) -> Rect:
        """Full virtual-screen rectangle (all monitors, physical pixels)."""
        monitor = self._capture().monitors[0]
        return Rect(
            int(monitor["left"]),
            int(monitor["top"]),
            int(monitor["left"]) + int(monitor["width"]),
            int(monitor["top"]) + int(monitor["height"]),
        )

    def grab(self, region: Rect | None = None) -> Any:
        """Grab the screen (or a sub-rectangle) as a BGRA ``numpy`` array.

        Args:
            region: Rectangle to grab; ``None`` grabs the whole virtual screen.

        Returns:
            ``(height, width, 4)`` uint8 array in physical pixels.

        Raises:
            ActionFailed: When the session has no interactive desktop (locked /
                disconnected), or the capture backend returns an empty frame.
        """
        import numpy as np

        if not _wait_for_desktop():
            raise ActionFailed(
                "抓屏不可用：当前会话没有可交互桌面（屏幕已锁定或远程会话已断开）\n"
                "  → 解锁屏幕 / 重新连接远程桌面后重试"
            )
        area = region or self.screen()
        shot = self._capture().grab(
            {
                "left": area.left,
                "top": area.top,
                "width": area.width,
                "height": area.height,
            }
        )
        if shot.width <= 0 or shot.height <= 0:
            raise ActionFailed(
                "抓屏返回空画面（0×0）\n"
                "  → 检查远程桌面会话是否已断开、桌面是否被锁屏"
            )
        return np.frombuffer(shot.bgra, dtype=np.uint8).reshape(
            shot.height, shot.width, 4
        )

    def png_bytes(self, region: Rect | None = None) -> bytes:
        """Encode a screenshot as PNG bytes (preview, clipboard, template save).

        Args:
            region: Optional sub-rectangle; ``None`` captures the whole screen.

        Returns:
            PNG-encoded bytes.
        """
        import cv2

        frame = self.grab(region)
        image = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
        ok, buffer = cv2.imencode(".png", image)
        if not ok:  # pragma: no cover - encoder failure is environmental
            raise ActionFailed("PNG 编码失败")
        return buffer.tobytes()

    def save_png(self, path: Path | str, region: Rect | None = None) -> Path:
        """Write a screenshot to disk (used by the CLI and by IMG-03).

        Args:
            path: Destination PNG path.
            region: Optional sub-rectangle; ``None`` saves the whole screen.

        Returns:
            The written path.
        """
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(self.png_bytes(region))
        return destination

    # ------------------------------------------------------------ locating

    def locate_first(self, target: Target) -> ImageHandle | None:
        """Best hit, or ``None`` when nothing reaches the threshold.

        Used for previews (GUI verify, CLI ``--json``) where "not found" is a
        result rather than an exception.
        """
        hits, index, strategy = self._search(target)
        if not hits:
            self._ensure_note()
            drift = self._env_drift(target)
            if drift is not None and not self.last_note:
                captured, current = drift
                self.last_note = (
                    f"缩放漂移 {round(captured * 100)}% → {round(current * 100)}%，"
                    "重采样后仍未命中（建议在当前缩放重抓一份变体）"
                )
            return None
        return self._handle(hits, index, strategy, len(hits))

    def locate(
        self, target: Target, *, timeout_ms: int | None = None
    ) -> ImageHandle:
        """Locate ``target``, polling until the timeout expires.

        Args:
            target: Image target whose first ``template`` strategy matches.
            timeout_ms: Retry budget; defaults to :data:`DEFAULT_TIMEOUT_MS`.

        Returns:
            The resolved handle (``matched`` reports how many hits were seen).

        Raises:
            LocateTimeout: No hit before the deadline, or ``expect: one`` with
                several hits (reported as ambiguity instead of guessing).
            ActionFailed: The target has no usable ``template`` strategy.
            TemplateMissing: A declared template file does not exist.
        """
        deadline = time.monotonic() + (timeout_ms or DEFAULT_TIMEOUT_MS) / 1000
        attempts = 0
        while True:
            attempts += 1
            hits, index, strategy = self._search(target)
            if hits and strategy is not None:
                handle = self._handle(hits, index, strategy, len(hits))
                if target.expect is Expect.ONE and handle.matched > 1:
                    raise LocateTimeout(
                        target.name,
                        [
                            (
                                f"策略 #{index}（{strategy.engine.value}）"
                                f"歧义 {handle.matched} 个匹配（expect: one）"
                            ),
                            "收窄 region / 提高 threshold，或把 expect 改为 many",
                        ],
                        timeout_ms / 1000 if timeout_ms else DEFAULT_TIMEOUT_MS / 1000,
                    )
                return handle
            if time.monotonic() >= deadline:
                seconds = (timeout_ms or DEFAULT_TIMEOUT_MS) / 1000
                if self.last_note is None:
                    self._ensure_note()
                drift = self._env_drift(target)
                if drift is not None:
                    captured, current = drift
                    raise EnvironmentMismatch(
                        f"图片目标 {target.name!r} 环境不匹配：抓取于 "
                        f"{round(captured * 100)}%，当前 {round(current * 100)}%，"
                        "重采样后仍未命中\n"
                        "  → 在当前缩放重新框选一份变体（推荐），或把显示缩放改回抓取时的值"
                    )
                details = [
                    (
                        f"最高分 {self._last_best:.3f}，未达阈值"
                        f"（缩放 {self.scale}，尝试 {attempts} 次）"
                    )
                ]
                if self.last_note:
                    details.append(self.last_note)
                details.append(
                    "确认模板与当前界面一致：主题、DPI 缩放、是否被遮挡；"
                    "元素换了位置就重新框选（抓取位置是搜索先验）"
                )
                raise LocateTimeout(target.name, details, seconds)
            time.sleep(POLL_INTERVAL_S)

    def locate_all(self, target: Target) -> list[ImageHandle]:
        """Every hit of the first matching strategy (single attempt)."""
        hits, index, strategy = self._search(target)
        if strategy is None:
            return []
        return [self._handle([hit], index, strategy, len(hits)) for hit in hits]

    def count(self, target: Target) -> int:
        """Number of current matches (0 when nothing is found)."""
        return len(self._search(target)[0])

    def click(self, target: Target, *, timeout_ms: int | None = None) -> ActionResult:
        """Locate ``target`` and left-click the centre of its rectangle.

        Args:
            target: Image target to click.
            timeout_ms: Locate budget; defaults to :data:`DEFAULT_TIMEOUT_MS`.

        Returns:
            ActionResult describing the click.

        Raises:
            LocateTimeout: The template never reached the threshold.
            ImageUnavailable: Clicking is not available on this platform.
        """
        start = time.perf_counter()
        handle = self.locate(target, timeout_ms=timeout_ms)
        click_physical(*handle.rect.center, scale=self.scale)
        return ActionResult(
            action="click",
            target=target.name,
            engine=handle.strategy.engine.value,
            strategy_index=handle.strategy_index,
            matched=handle.matched,
            elapsed_ms=(time.perf_counter() - start) * 1000,
        )

    def close(self) -> None:
        """Release the capture backend (the screen itself is untouched)."""
        if self._sct is not None:
            self._sct.close()
            self._sct = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ----------------------------------------------------------- internals

    def _handle(
        self,
        hits: list[Hit],
        index: int,
        strategy: Strategy,
        matched: int,
    ) -> ImageHandle:
        """Wrap the best hit of ``hits`` into a handle."""
        best = max(hits, key=lambda item: item.score)
        return ImageHandle(
            driver=self,
            rect=best.rect,
            score=best.score,
            template=best.variant,
            strategy=strategy,
            strategy_index=index,
            matched=matched,
            hinted=best.hinted,
            degraded=best.degraded,
        )

    def _search(
        self, target: Target
    ) -> tuple[list[Hit], int, Strategy | None]:
        """Walk the strategy chain once and return the first strategy's hits.

        When the element remembers where it was grabbed (``capture.rect``) and
        the strategy keeps ``hint: true``, the search is confined to a window
        around that rectangle. Matching elsewhere on speculative grounds is
        what makes a weak template "hit" a look-alike and puts the highlight
        over the wrong widget (DESIGN.md §13.6) — so an off-site match is
        reported in :attr:`last_note` instead of being returned.

        Raises:
            ActionFailed: The target declares no ``template`` strategy, so the
                image driver has nothing it can resolve (silently reporting
                "0 matches" would look like a threshold problem instead).
        """
        self._last_best = 0.0
        self._last_offsite = None
        self.last_note = None
        self._miss_context = None
        screen = self.screen()
        saw_template = False
        for index, strategy in enumerate(target.strategies):
            if strategy.engine is not Engine.TEMPLATE:
                continue
            saw_template = True
            payload = strategy.template_payload
            full = region_rect(payload.region, screen)
            area = self._search_area(payload, target, screen)
            hits = self._scan(area, payload, strategy, target)
            if hits:
                if area != full:
                    hits = [replace(hit, hinted=True) for hit in hits]
                return hits, index, strategy
            degraded = self._rescan_degraded(area, payload, strategy, target)
            if degraded:
                return degraded, index, strategy
            if area != full:
                # 只记下来：探针要跑一次全屏匹配，轮询期间不该反复做
                self._miss_context = (full, area, payload, strategy, target)
        if not saw_template:
            engines = ", ".join(item.engine.value for item in target.strategies)
            raise ActionFailed(
                f"图片目标 {target.name!r} 没有 template 策略（现有：{engines}）\n"
                "  → 图片库元素的第一条策略应为 engine: template + templates 列表"
            )
        return [], -1, None

    def _scan(
        self,
        area: Rect,
        payload: TemplatePayload,
        strategy: Strategy,
        target: Target,
    ) -> list[Hit]:
        """First variant that matches inside ``area`` (empty list on a miss)."""
        frame = self.grab(area)
        for variant in pick_variants(payload.templates, self.scale):
            hits = self._match(frame, area, variant, payload, strategy, target)
            if hits:
                return hits
        return []

    def _env_drift(self, target: Target) -> tuple[float, float] | None:
        """``(captured, current)`` scale when they drifted apart (§16.10).

        Returns:
            The pair when the display scale moved more than
            :data:`ENV_DRIFT_RATIO` away from the capture scale, else ``None``.
        """
        capture = target.capture
        if capture is None or not capture.dpi_scale:
            return None
        captured = float(capture.dpi_scale)
        current = self.scale
        if captured <= 0 or abs(current - captured) / captured <= ENV_DRIFT_RATIO:
            return None
        return captured, current

    def _rescan_degraded(
        self,
        area: Rect,
        payload: TemplatePayload,
        strategy: Strategy,
        target: Target,
    ) -> list[Hit]:
        """Resample the closest variant to the current scale and match once.

        This is the last resort described in DESIGN.md §16.10: without a variant
        captured at the current DPI there is nothing left to try, and failing
        outright is worse than a flagged, slightly lower-confidence hit.
        """
        if not payload.rescale:
            return []
        drift = self._env_drift(target)
        if drift is None:
            return []
        captured, current = drift
        variant = min(
            payload.templates, key=lambda item: abs((item.scale or captured) - captured)
        )
        import cv2

        template = self._read_image(
            self._template_path(variant.file), payload.grayscale, target
        )
        ratio = current / captured
        height = max(1, round(template.shape[0] * ratio))
        width = max(1, round(template.shape[1] * ratio))
        interpolation = cv2.INTER_AREA if ratio < 1 else cv2.INTER_LINEAR
        resized = cv2.resize(template, (width, height), interpolation=interpolation)

        frame = self.grab(area)
        hits = self._match(
            frame, area, variant, payload, strategy, target, image=resized, degraded=True
        )
        if hits:
            self.last_note = (
                f"缩放漂移 {round(captured * 100)}% → {round(current * 100)}%，"
                f"已重采样命中（分数 {max(hit.score for hit in hits):.3f}）；"
                f"建议重新抓一份 {round(current * 100)}% 的变体"
            )
        return hits

    def _search_area(
        self, payload: TemplatePayload, target: Target, screen: Rect
    ) -> Rect:
        """Where to look: the grab window when known, else the full region.

        ``multi`` (``expect: many``) always scans the whole region — counting
        occurrences only near the grab would answer a different question.
        """
        full = region_rect(payload.region, screen)
        if payload.multi or not payload.hint:
            return full
        capture = target.capture
        hint = hint_rect(capture.rect if capture is not None else None, screen)
        if hint is None:
            return full
        return hint if hint.width < full.width or hint.height < full.height else full

    def _ensure_note(self) -> str | None:
        """Run the off-site probe once and return the resulting explanation.

        Only called when a result is about to be reported: the probe costs a
        full-screen match, so it must never sit inside :meth:`locate`'s polling
        loop (33 extra matches on a 5s timeout).

        Returns:
            :attr:`last_note` (``None`` when there is nothing to explain).
        """
        context, self._miss_context = self._miss_context, None
        if context is not None and self.last_note is None:
            self._probe_offsite(*context)
        return self.last_note

    def _probe_offsite(
        self,
        full: Rect,
        area: Rect,
        payload: TemplatePayload,
        strategy: Strategy,
        target: Target,
    ) -> None:
        """Record what the rest of the screen would have matched.

        Runs only after the grab window missed, purely so the failure message
        can tell "nothing there" from "a look-alike elsewhere". The result is
        never returned as a hit.
        """
        self._last_best_local = self._last_best
        best, rect = 0.0, None
        frame = self.grab(full)
        for variant in pick_variants(payload.templates, self.scale):
            path = self._template_path(variant.file)
            template = self._read_image(path, payload.grayscale, target)
            if (
                template.shape[0] > frame.shape[0]
                or template.shape[1] > frame.shape[1]
            ):
                continue
            score, box = self._peek(frame, full, template, payload)
            if score > best:
                best, rect = score, box
        self._last_offsite = (best, rect)
        if best > 0 and rect is not None:
            threshold = self._threshold(payload.templates[0], strategy)
            local = f"抓取位置附近最高分 {self._last_best_local:.3f}（阈值 {threshold:.2f}）"
            if best >= threshold:
                self.last_note = (
                    f"{local}；全屏最高分 {best:.3f} @ {rect.as_tuple()} 已忽略"
                    " —— 疑似同款外观，已拒绝以免点错控件（hint: false 可全屏匹配）"
                )
            else:
                self.last_note = (
                    f"{local}；全屏最高分 {best:.3f} @ {rect.as_tuple()} 也未达阈值"
                    " —— 屏幕上看不到该元素：界面已变 / 被遮挡 / 换了机器"
                    "（重新框选，或核对 theme 与 dpi_scale）"
                )

    def _peek(
        self,
        frame: Any,
        area: Rect,
        template: Any,
        payload: TemplatePayload,
    ) -> tuple[float, Rect | None]:
        """Best score of ``template`` in ``frame`` without threshold filtering."""
        import cv2
        import numpy as np

        image = frame
        if payload.grayscale:
            image = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        else:
            image = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
        scores = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
        scores = np.nan_to_num(scores, nan=-1.0, posinf=-1.0, neginf=-1.0)
        if not scores.size:
            return 0.0, None
        y, x = np.unravel_index(int(scores.argmax()), scores.shape)
        height, width = template.shape[:2]
        return (
            float(scores[y, x]),
            Rect(
                area.left + int(x),
                area.top + int(y),
                area.left + int(x) + int(width),
                area.top + int(y) + int(height),
            ),
        )

    def _match(
        self,
        frame: Any,
        area: Rect,
        variant: TemplateVariant,
        payload: TemplatePayload,
        strategy: Strategy,
        target: Target,
        *,
        image: Any | None = None,
        degraded: bool = False,
    ) -> list[Hit]:
        """Match one template variant against a grabbed frame.

        Args:
            frame: BGRA frame of ``area`` grabbed by :meth:`grab`.
            area: Screen rectangle the frame was taken from.
            variant: Template to look for.
            payload: Strategy payload (grayscale / multi / region).
            strategy: Owning strategy (provides the fallback threshold).
            target: Target being located (used in error messages).
            image: Pre-loaded (possibly resampled) template to use instead of
                reading ``variant.file`` — the degraded DPI pass needs this.
            degraded: Mark the hits as a degraded match (§16.10).

        Returns:
            Hits above the threshold, best first.
        """
        import cv2
        import numpy as np

        if image is not None:
            template = image
        else:
            path = self._template_path(variant.file)
            template = self._read_image(path, payload.grayscale, target)
        if template.shape[0] > frame.shape[0] or template.shape[1] > frame.shape[1]:
            return []  # template bigger than the search area: cannot match
        screen_image = (
            cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY) if payload.grayscale else frame
        )
        if not payload.grayscale:
            screen_image = cv2.cvtColor(screen_image, cv2.COLOR_BGRA2BGR)
        scores = cv2.matchTemplate(
            screen_image, template, cv2.TM_CCOEFF_NORMED
        )
        scores = np.nan_to_num(scores, nan=-1.0, posinf=-1.0, neginf=-1.0)
        threshold = self._threshold(variant, strategy)
        height, width = template.shape[:2]
        self._last_best = float(scores.max()) if scores.size else 0.0
        if self._last_best < threshold:
            return []

        hits: list[Hit] = []
        if payload.multi:
            ys, xs = np.where(scores >= threshold)
            for y, x in zip(ys.tolist(), xs.tolist(), strict=True):
                hits.append(
                    Hit(
                        rect=Rect(
                            area.left + int(x),
                            area.top + int(y),
                            area.left + int(x) + int(width),
                            area.top + int(y) + int(height),
                        ),
                        score=float(scores[y, x]),
                        variant=variant,
                        degraded=degraded,
                    )
                )
            return nms(hits)
        y, x = np.unravel_index(int(scores.argmax()), scores.shape)
        return [
            Hit(
                rect=Rect(
                    area.left + int(x),
                    area.top + int(y),
                    area.left + int(x) + int(width),
                    area.top + int(y) + int(height),
                ),
                score=float(scores[y, x]),
                variant=variant,
                degraded=degraded,
            )
        ]

    def _threshold(self, variant: TemplateVariant, strategy: Strategy) -> float:
        """Effective threshold: variant, then strategy, then default."""
        for candidate in (variant.threshold, strategy.threshold, DEFAULT_THRESHOLD):
            if candidate is not None:
                return float(candidate)
        return DEFAULT_THRESHOLD  # pragma: no cover - DEFAULT_THRESHOLD is set

    def _template_path(self, file: str) -> Path:
        """Resolve ``templates[].file`` against :attr:`base_dir`."""
        path = Path(file)
        return path if path.is_absolute() else self.base_dir / path

    def _read_image(
        self, path: Path, grayscale: bool, target: Target
    ) -> Any:
        """Load a template image, tolerating non-ASCII paths.

        ``cv2.imread`` silently fails on non-ASCII paths on Windows, so the
        bytes are read with ``numpy`` and decoded in memory.

        Raises:
            TemplateMissing: The file does not exist.
            ActionFailed: The file exists but is not a readable image.
        """
        import cv2
        import numpy as np

        if not path.is_file():
            raise TemplateMissing(str(path), target.name)
        data = np.fromfile(str(path), dtype=np.uint8)
        flag = cv2.IMREAD_GRAYSCALE if grayscale else cv2.IMREAD_COLOR
        image = cv2.imdecode(data, flag)
        if image is None:
            raise ActionFailed(f"模板不是可读的图片：{path}")
        return image
