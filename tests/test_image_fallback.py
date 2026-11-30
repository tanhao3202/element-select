"""IMG-02 tests: image clicking, DPI conversion and cross-library fallback.

Two groups:

* **Clicking** — the driver clicks the centre of the matched rectangle, and the
  physical→logical conversion is a pure function we can pin at 100/125/150%.
* **Fallback** — a browser/desktop target whose chain ends with an ``image``
  strategy retries through the image driver, with its own timeout, and only for
  actions that make sense on pixels (``click`` / ``count``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from elementrpa import RPA
from elementrpa.core.errors import LocateTimeout, UnsupportedAction
from elementrpa.core.models import Engine, Kind, Strategy, Target
from elementrpa.core.result import ActionResult
from elementrpa.drivers import image as image_mod
from elementrpa.drivers.desktop import Rect
from elementrpa.drivers.image import (
    DEFAULT_FALLBACK_TIMEOUT_MS,
    ImageDriver,
    physical_to_input,
)
from elementrpa.library.library import ElementLibrary

GROUP = "image/poc"
BROWSER_GROUP = "browser/poc"


# ------------------------------------------------------------------ helpers


def _write_png(path: Path, patch: Any | None = None) -> Path:
    """Write a template PNG — the real patch when given, else a 200-gray block."""
    import cv2
    import numpy as np

    image = np.full((6, 10, 3), 200, dtype=np.uint8) if patch is None else patch
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buffer = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


class FakeScreenDriver(ImageDriver):
    """Image driver with a synthetic screen (no mss)."""

    def __init__(self, frame: Any, base_dir: Path, *, scale: float = 1.0) -> None:
        super().__init__(base_dir, scale=scale)
        self._frame = frame

    def screen(self) -> Rect:
        height, width = self._frame.shape[:2]
        return Rect(0, 0, width, height)

    def grab(self, region: Rect | None = None) -> Any:
        area = region or self.screen()
        return self._frame[area.top : area.bottom, area.left : area.right].copy()


def _frame_with_patch(left: int = 50, top: int = 60) -> tuple[Any, Any]:
    """Dark frame with a distinctive 10x6 patch stamped at ``(left, top)``."""
    import numpy as np

    patch = np.zeros((6, 10, 3), dtype=np.uint8)
    patch[...] = 230
    patch[1:5, 1:9] = 20
    frame = np.zeros((180, 240, 4), dtype=np.uint8)
    frame[..., 3] = 255
    frame[top : top + 6, left : left + 10, :3] = patch
    return frame, patch


def _template_target(file: str = "tpl/box.png") -> Target:
    return Target(
        id="tgt_img_1",
        name="搜索指令框",
        kind=Kind.IMAGE,
        strategies=[
            Strategy(engine=Engine.TEMPLATE, value={"templates": [{"file": file}]})
        ],
    )


# ------------------------------------------------------- physical → input


def test_physical_to_input_is_identity_at_100_percent() -> None:
    assert physical_to_input(172, 165, 1.0) == (172, 165)


def test_physical_to_input_divides_at_125_percent() -> None:
    assert physical_to_input(250, 250, 1.25) == (200, 200)
    # 172/1.25 = 137.6 → rounds away from zero-less error, never accumulates
    assert physical_to_input(172, 165, 1.25) == (138, 132)


def test_physical_to_input_divides_at_150_percent() -> None:
    assert physical_to_input(300, 375, 1.5) == (200, 250)


def test_physical_to_input_ignores_a_nonsensical_scale() -> None:
    assert physical_to_input(10, 20, 0) == (10, 20)
    assert physical_to_input(10, 20, -1.0) == (10, 20)


# ---------------------------------------------------------------- clicking


def test_click_aims_at_the_rectangle_centre(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frame, patch = _frame_with_patch()
    _write_png(tmp_path / "tpl" / "box.png", patch)
    clicked: list[tuple[int, int]] = []

    monkeypatch.setattr(
        image_mod, "click_physical", lambda x, y, *, scale=None: clicked.append((x, y))
    )
    with FakeScreenDriver(frame, tmp_path) as driver:
        result = driver.click(_template_target())

    # patch occupies (50,60)-(60,66) → centre is (55, 63)
    assert clicked == [(55, 63)]
    assert result.action == "click"
    assert result.engine == "template"
    assert result.strategy_index == 0
    assert result.matched == 1


def test_rect_centre_is_the_click_anchor() -> None:
    assert Rect(172, 165, 266, 189).center == (219, 177)


def test_click_reports_an_unsupported_platform(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeSys:
        platform = "linux"

    monkeypatch.setattr(image_mod, "sys", FakeSys())
    with pytest.raises(image_mod.ImageUnavailable, match="SendInput"):
        image_mod.click_physical(1, 2)


# ------------------------------------------------------ fallback: contract


def test_image_strategy_must_be_the_last_one() -> None:
    with pytest.raises(ValueError, match="must be the last one"):
        Target(
            id="tgt_1",
            name="错位兜底",
            kind=Kind.BROWSER,
            strategies=[
                Strategy(engine=Engine.IMAGE, ref="tgt_000042"),
                Strategy(engine=Engine.CSS, value="#x"),
            ],
        )


def test_image_strategy_is_allowed_at_the_tail() -> None:
    target = Target(
        id="tgt_1",
        name="正确兜底",
        kind=Kind.BROWSER,
        strategies=[
            Strategy(engine=Engine.CSS, value="#x"),
            Strategy(engine=Engine.IMAGE, ref="tgt_000042", timeout=1500),
        ],
    )
    assert target.strategies[-1].timeout == 1500


# ----------------------------------------------------- fallback: behaviour


class FakeBrowser:
    """Browser driver stand-in: every locate times out."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def click(self, *args: Any, **kwargs: Any) -> ActionResult:
        self.calls.append("click")
        raise LocateTimeout("浏览器元素", ["#0 css: 0 match"], 0.1)

    def locate(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append("locate")
        raise LocateTimeout("浏览器元素", ["#0 css: 0 match"], 0.1)

    def read(self, *args: Any, **kwargs: Any) -> str:
        self.calls.append("read")
        raise LocateTimeout("浏览器元素", ["#0 css: 0 match"], 0.1)


class FakeImageDriver:
    """Records what the fallback asked for."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self.calls: list[tuple[str, Any, Any]] = []

    def click(self, target: Target, *, timeout_ms: int | None = None) -> ActionResult:
        self.calls.append(("click", target, timeout_ms))
        return ActionResult(
            action="click",
            target=target.name,
            engine="template",
            strategy_index=0,
            matched=1,
            elapsed_ms=3.0,
        )

    def count(self, target: Target) -> int:
        self.calls.append(("count", target, None))
        return 2

    def close(self) -> None:
        return None


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """Library with one image target and one browser target that falls back."""
    library_root = tmp_path / "library"
    image_dir = library_root / "image" / "poc"
    browser_dir = library_root / "browser" / "poc"
    image_dir.mkdir(parents=True)
    browser_dir.mkdir(parents=True)
    (image_dir / "_group.yaml").write_text("title: PoC 图片\n", encoding="utf-8")
    (browser_dir / "_group.yaml").write_text("title: PoC\n", encoding="utf-8")
    _write_png(image_dir / "tpl" / "box.png")

    library = ElementLibrary(library_root)
    image_target = library.create_target(
        GROUP,
        Target(
            id="",
            name="搜索指令框",
            kind=Kind.IMAGE,
            strategies=[
                Strategy(
                    engine=Engine.TEMPLATE,
                    value={"templates": [{"file": "tpl/box.png"}]},
                )
            ],
        ),
    )
    library.create_target(
        BROWSER_GROUP,
        Target(
            id="",
            name="提交按钮",
            kind=Kind.BROWSER,
            strategies=[
                Strategy(engine=Engine.CSS, value="#submit"),
                Strategy(engine=Engine.IMAGE, ref=image_target.id, timeout=1500),
            ],
        ),
    )
    library.create_target(
        BROWSER_GROUP,
        Target(
            id="",
            name="无兜底按钮",
            kind=Kind.BROWSER,
            strategies=[Strategy(engine=Engine.CSS, value="#other")],
        ),
    )
    return tmp_path


@pytest.fixture()
def session(project: Path) -> Any:
    session = RPA(project)
    yield session
    session.close()


@pytest.fixture()
def fakes(monkeypatch: pytest.MonkeyPatch) -> tuple[FakeBrowser, list[FakeImageDriver]]:
    browser = FakeBrowser()
    created: list[FakeImageDriver] = []

    def factory(base_dir: Path) -> FakeImageDriver:
        driver = FakeImageDriver(base_dir)
        created.append(driver)
        return driver

    monkeypatch.setattr(RPA, "browser", property(lambda self: browser))
    monkeypatch.setattr("elementrpa.actions.api.ImageDriver", factory)
    return browser, created


def test_click_falls_back_to_the_image_strategy(session: RPA, fakes: Any) -> None:
    browser, images = fakes

    result = session.click(f"{BROWSER_GROUP}/提交按钮")

    assert browser.calls == ["click"], "the semantic driver must be tried first"
    assert result.engine == "image"
    assert result.strategy_index == 1, "must report the fallback position in the chain"
    assert result.target == "提交按钮", "report the original target, not the image one"
    assert result.matched == 1
    assert result.warnings and "图片兜底" in result.warnings[0]
    assert images[0].calls[0][1].name == "搜索指令框", "the ref target is what gets clicked"


def test_fallback_uses_its_own_timeout(session: RPA, fakes: Any) -> None:
    _, images = fakes
    session.click(f"{BROWSER_GROUP}/提交按钮")
    assert images[0].calls[0][2] == 1500


def test_fallback_default_timeout_is_used_without_declaration(
    session: RPA, fakes: Any, project: Path
) -> None:
    library = ElementLibrary(project / "library")
    image_id = library.get(f"{GROUP}/搜索指令框").id
    library.create_target(
        BROWSER_GROUP,
        Target(
            id="",
            name="默认兜底",
            kind=Kind.BROWSER,
            strategies=[
                Strategy(engine=Engine.CSS, value="#default"),
                Strategy(engine=Engine.IMAGE, ref=image_id),
            ],
        ),
    )
    session.lib.refresh()

    _, images = fakes
    session.click(f"{BROWSER_GROUP}/默认兜底")
    assert images[0].calls[0][2] == DEFAULT_FALLBACK_TIMEOUT_MS


def test_missing_fallback_reraises_the_timeout(
    session: RPA, fakes: Any
) -> None:
    _, images = fakes
    target = session.lib.get(f"{BROWSER_GROUP}/无兜底按钮")

    with pytest.raises(LocateTimeout):
        session.click(target)

    assert images == [], "no image strategy means no capture backend"


def test_count_falls_back_to_image(session: RPA, fakes: Any) -> None:
    assert session.count(f"{BROWSER_GROUP}/提交按钮") == 2


def test_fallback_refuses_double_click(session: RPA, fakes: Any) -> None:
    with pytest.raises(UnsupportedAction, match="图像兜底"):
        session.click(f"{BROWSER_GROUP}/提交按钮", double=True)


def test_fallback_does_not_apply_to_read(session: RPA, fakes: Any) -> None:
    """Reading pixels has no meaning, so the timeout is reported as-is."""
    _, images = fakes
    with pytest.raises(LocateTimeout):
        session.read(f"{BROWSER_GROUP}/提交按钮")
    assert images == []


def test_desktop_count_falls_back_when_the_chain_finds_nothing(
    session: RPA,
    fakes: Any,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UIA ``count`` answers 0 instead of raising, so it needs its own nudge."""
    from elementrpa.drivers.desktop import DesktopDriver

    library = ElementLibrary(project / "library")
    group = project / "library" / "desktop" / "poc"
    group.mkdir(parents=True, exist_ok=True)
    (group / "_group.yaml").write_text("title: PoC 桌面\n", encoding="utf-8")
    image_id = library.get(f"{GROUP}/搜索指令框").id
    library.create_target(
        "desktop/poc",
        Target(
            id="",
            name="桌面兜底",
            kind=Kind.DESKTOP,
            app={"window_title": "任意窗口"},
            strategies=[
                Strategy(engine=Engine.AUTOMATION_ID, value="NO_SUCH_ID"),
                Strategy(engine=Engine.IMAGE, ref=image_id),
            ],
        ),
    )
    session.lib.refresh()

    class ZeroDesktop:
        def count(self, target: Target) -> int:
            return 0

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        DesktopDriver, "for_target", classmethod(lambda cls, target: ZeroDesktop())
    )

    assert session.count("desktop/poc/桌面兜底") == 2
