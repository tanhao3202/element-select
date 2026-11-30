"""IMG-01 tests: template matching pipeline (DESIGN.md §13).

The module is split so that the interesting logic — variant selection, region
arithmetic, thresholding, NMS — needs neither a screen nor OpenCV. Matching
itself is exercised against a synthetic frame: the driver's ``grab`` /
``screen`` are replaced, so the real ``matchTemplate`` path runs on pixels we
control instead of whatever the desktop happens to show.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

from elementrpa.core.errors import ActionFailed, TemplateMissing
from elementrpa.core.models import (
    Capture,
    Engine,
    Expect,
    Kind,
    Strategy,
    Target,
    TemplatePayload,
    TemplateVariant,
)
from elementrpa.drivers.desktop import Rect
from elementrpa.drivers.image import (
    Hit,
    ImageDriver,
    has_interactive_desktop,
    iou,
    nms,
    pick_variants,
    region_rect,
    system_scale,
)

# ------------------------------------------------------------------ helpers


def _variant(file: str, *, scale: float | None = None, threshold: float | None = None):
    """Build one template variant."""
    return TemplateVariant(file=file, scale=scale, threshold=threshold)


def _image_target(payload: dict, *, expect: Expect = Expect.ONE) -> Target:
    """Build an image target with a single ``template`` strategy."""
    return Target(
        id="tgt_img_1",
        name="搜索指令框",
        kind=Kind.IMAGE,
        expect=expect,
        strategies=[Strategy(engine=Engine.TEMPLATE, value=payload)],
    )


def _write_png(path: Path, rgb: np.ndarray) -> Path:
    """Write a BGR array as PNG so the driver can load it like a real template."""
    import cv2

    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buffer = cv2.imencode(".png", rgb)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


def _screen_frame(width: int = 240, height: int = 180) -> np.ndarray:
    """A dark BGRA 'screen' with a few distinguishable patches pasted in."""
    frame = np.zeros((height, width, 4), dtype=np.uint8)
    frame[..., 3] = 255
    return frame


def _paste(frame: np.ndarray, patch: np.ndarray, left: int, top: int) -> None:
    """Blit a BGR patch into a BGRA frame at ``(left, top)``."""
    height, width = patch.shape[:2]
    frame[top : top + height, left : left + width, :3] = patch


def _patch(kind: str = "box") -> np.ndarray:
    """Build a small, high-contrast template patch (10x6 BGR)."""
    patch = np.zeros((6, 10, 3), dtype=np.uint8)
    if kind == "box":
        patch[...] = 230
        patch[1:5, 1:9] = 20
    else:
        patch[..., 0] = 200
        patch[0:3, :] = 90
    return patch


class FakeImageDriver(ImageDriver):
    """Image driver whose 'screen' is an array we control (no mss involved)."""

    def __init__(self, frame: np.ndarray, base_dir: Path, *, scale: float = 1.0):
        super().__init__(base_dir, scale=scale)
        self._frame = frame

    def screen(self) -> Rect:
        height, width = self._frame.shape[:2]
        return Rect(0, 0, width, height)

    def grab(self, region: Rect | None = None) -> np.ndarray:
        area = region or self.screen()
        return self._frame[area.top : area.bottom, area.left : area.right].copy()


# ------------------------------------------------------- variant selection


def test_pick_variants_prefers_exact_scale() -> None:
    templates = [_variant("a.png", scale=1.0), _variant("b.png", scale=1.25)]
    assert [v.file for v in pick_variants(templates, 1.25)] == ["b.png", "a.png"]


def test_pick_variants_orders_the_rest_by_distance() -> None:
    templates = [
        _variant("far.png", scale=1.5),
        _variant("near.png", scale=1.3),
        _variant("exact.png", scale=1.25),
    ]
    assert [v.file for v in pick_variants(templates, 1.25)] == [
        "exact.png",
        "near.png",
        "far.png",
    ]


def test_pick_variants_keeps_generic_after_exact() -> None:
    templates = [
        _variant("generic.png"),
        _variant("wrong.png", scale=1.5),
        _variant("exact.png", scale=1.0),
    ]
    assert [v.file for v in pick_variants(templates, 1.0)] == [
        "exact.png",
        "generic.png",
        "wrong.png",
    ]


def test_pick_variants_without_scale_keeps_author_order() -> None:
    templates = [_variant("a.png", scale=1.5), _variant("b.png", scale=1.0)]
    assert pick_variants(templates, None) == templates


# ------------------------------------------------------------- geometry


def test_region_rect_uses_ratios() -> None:
    screen = Rect(0, 0, 1000, 800)
    assert region_rect([0.5, 0.25, 1.0, 0.75], screen).as_tuple() == (500, 200, 1000, 600)


def test_region_rect_offsets_by_screen_origin() -> None:
    screen = Rect(-1920, 0, 0, 1080)
    assert region_rect([0.0, 0.0, 0.5, 0.5], screen).as_tuple() == (-1920, 0, -960, 540)


def test_region_rect_none_returns_the_screen() -> None:
    screen = Rect(10, 20, 110, 220)
    assert region_rect(None, screen) == screen


def test_iou_scores_overlap() -> None:
    assert iou(Rect(0, 0, 10, 10), Rect(0, 0, 10, 10)) == pytest.approx(1.0)
    assert iou(Rect(0, 0, 10, 10), Rect(20, 20, 30, 30)) == 0.0
    assert iou(Rect(0, 0, 10, 10), Rect(0, 0, 10, 5)) == pytest.approx(0.5)


def test_nms_keeps_the_best_of_two_overlapping_hits() -> None:
    good = Hit(rect=Rect(0, 0, 20, 20), score=0.95, variant=_variant("a.png"))
    worse = Hit(rect=Rect(2, 2, 22, 22), score=0.88, variant=_variant("a.png"))
    apart = Hit(rect=Rect(100, 100, 120, 120), score=0.90, variant=_variant("a.png"))
    kept = nms([worse, apart, good])
    assert [round(hit.score, 2) for hit in kept] == [0.95, 0.90]


def test_system_scale_is_a_ratio() -> None:
    scale = system_scale()
    assert isinstance(scale, float)
    assert 0.5 <= scale <= 4.0
    if sys.platform != "win32":
        assert scale == 1.0


# ------------------------------------------------------------ schema guards


def test_template_strategy_requires_templates() -> None:
    with pytest.raises(ValueError, match="template strategy requires"):
        Strategy(engine=Engine.TEMPLATE)


def test_template_strategy_rejects_empty_template_list() -> None:
    with pytest.raises(ValueError, match="at least 1 item"):
        Strategy(engine=Engine.TEMPLATE, value={"templates": []})


def test_template_variant_rejects_out_of_range_threshold() -> None:
    with pytest.raises(ValueError, match="within"):
        Strategy(
            engine=Engine.TEMPLATE,
            value={"templates": [{"file": "a.png", "threshold": 1.4}]},
        )


def test_template_payload_rejects_bad_region() -> None:
    with pytest.raises(ValueError, match="x1 < x2"):
        TemplatePayload(templates=[_variant("a.png")], region=[0.5, 0.0, 0.2, 1.0])
    with pytest.raises(ValueError, match=r"\[x1, y1, x2, y2\]"):
        TemplatePayload(templates=[_variant("a.png")], region=[0.0, 0.0, 1.0])


def test_capture_records_the_image_environment() -> None:
    capture = Capture(dpi_scale=1.25, resolution=[1920, 1080], theme="light")
    assert capture.dpi_scale == 1.25
    assert capture.resolution == [1920, 1080]
    assert capture.theme == "light"


def test_image_engine_still_requires_a_reference() -> None:
    with pytest.raises(ValueError, match="requires 'ref'"):
        Strategy(engine=Engine.IMAGE)


# ---------------------------------------------------------------- matching


def test_locate_finds_the_template_on_screen(tmp_path: Path) -> None:
    patch = _patch()
    _write_png(tmp_path / "tpl" / "box.png", patch)
    frame = _screen_frame()
    _paste(frame, patch, 50, 60)
    target = _image_target({"templates": [{"file": "tpl/box.png"}]})

    with FakeImageDriver(frame, tmp_path) as driver:
        handle = driver.locate_first(target)

    assert handle is not None
    assert handle.rect.as_tuple() == (50, 60, 60, 66)
    assert handle.score > 0.99
    assert handle.template.file == "tpl/box.png"
    assert handle.strategy_index == 0


def test_locate_returns_none_below_threshold(tmp_path: Path) -> None:
    patch = _patch()
    _write_png(tmp_path / "tpl" / "box.png", patch)
    other = _screen_frame()
    _paste(other, _patch("other"), 20, 20)
    target = _image_target({"templates": [{"file": "tpl/box.png", "threshold": 0.95}]})

    with FakeImageDriver(other, tmp_path) as driver:
        assert driver.locate_first(target) is None
        assert driver.count(target) == 0


def test_locate_honours_region(tmp_path: Path) -> None:
    patch = _patch()
    _write_png(tmp_path / "tpl" / "box.png", patch)
    frame = _screen_frame()
    _paste(frame, patch, 150, 120)  # bottom-right quadrant
    target = _image_target({"templates": [{"file": "tpl/box.png"}], "region": [0, 0, 0.5, 0.5]})

    with FakeImageDriver(frame, tmp_path) as driver:
        assert driver.locate_first(target) is None

    target_full = _image_target({"templates": [{"file": "tpl/box.png"}]})
    with FakeImageDriver(frame, tmp_path) as driver:
        handle = driver.locate_first(target_full)
    assert handle is not None
    assert handle.rect.as_tuple() == (150, 120, 160, 126)


def test_multi_returns_every_hit_after_nms(tmp_path: Path) -> None:
    patch = _patch()
    _write_png(tmp_path / "tpl" / "box.png", patch)
    frame = _screen_frame()
    _paste(frame, patch, 20, 20)
    _paste(frame, patch, 160, 120)
    target = _image_target({"templates": [{"file": "tpl/box.png"}], "multi": True})

    with FakeImageDriver(frame, tmp_path) as driver:
        handles = driver.locate_all(target)

    assert [handle.rect.as_tuple() for handle in handles] == [
        (20, 20, 30, 26),
        (160, 120, 170, 126),
    ]


def test_missing_template_file_raises(tmp_path: Path) -> None:
    target = _image_target({"templates": [{"file": "tpl/nope.png"}]})
    driver = FakeImageDriver(_screen_frame(), tmp_path)
    with pytest.raises(TemplateMissing, match="nope.png"), driver:
        driver.locate_first(target)


def test_target_without_template_strategy_is_reported(tmp_path: Path) -> None:
    target = Target(
        id="tgt_img_2",
        name="无策略",
        kind=Kind.IMAGE,
        strategies=[Strategy(engine=Engine.IMAGE, ref="tgt_000001")],
    )
    driver = FakeImageDriver(_screen_frame(), tmp_path)
    with pytest.raises(ActionFailed, match="没有 template 策略"), driver:
        driver.locate_first(target)


def test_grab_refuses_without_an_interactive_desktop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        "elementrpa.drivers.image.has_interactive_desktop", lambda: False
    )
    driver = ImageDriver(tmp_path)
    with pytest.raises(ActionFailed, match="没有可交互桌面"):
        driver.grab()
    driver.close()


def test_has_interactive_desktop_reports_a_boolean() -> None:
    assert isinstance(has_interactive_desktop(), bool)


def test_save_png_writes_the_matched_area(tmp_path: Path) -> None:
    import cv2

    frame = _screen_frame(64, 48)
    frame[..., :3] = 128
    with FakeImageDriver(frame, tmp_path) as driver:
        written = driver.save_png(tmp_path / "shot.png", Rect(4, 6, 24, 26))

    assert written.is_file()
    saved = cv2.imdecode(np.fromfile(str(written), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert saved.shape[:2] == (20, 20)
