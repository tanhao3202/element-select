"""Grab-locality tests (DESIGN.md §13.6, §15.6).

An image template used to be searched for across the whole screen. Weak
templates (flat strips, edge fragments) then score high on unrelated look-alikes,
so validation drew the box over the wrong widget — the reported bug: "验证时没
圈住我截取的区域". These tests pin the fix: the grab rectangle is the search
prior, off-site look-alikes are refused with a diagnostic, and a miss still
marks where the template came from.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from elementrpa.core.models import (
    Capture,
    Engine,
    Expect,
    Kind,
    Strategy,
    Target,
    TemplateVariant,
)
from elementrpa.drivers.desktop import Rect
from elementrpa.drivers.image import ImageDriver, hint_rect
from elementrpa.picker.grab import (
    FLAT_TEMPLATE_STD,
    grab_outline,
    template_contrast,
)

# ------------------------------------------------------------------ helpers


def _patch(shade: int = 230) -> np.ndarray:
    """A small, high-contrast template patch (6x10 BGR)."""
    patch = np.zeros((6, 10, 3), dtype=np.uint8)
    patch[...] = shade
    patch[1:5, 1:9] = 20
    return patch


def _noisier(patch: np.ndarray, seed: int = 7) -> np.ndarray:
    """A near-identical patch: matches well, but never scores 1.0."""
    rng = np.random.default_rng(seed)
    noise = rng.integers(-18, 19, size=patch.shape, dtype=np.int16)
    return np.clip(patch.astype(np.int16) + noise, 0, 255).astype(np.uint8)


def _frame(width: int = 240, height: int = 180) -> np.ndarray:
    """Dark BGRA 'screen'."""
    frame = np.zeros((height, width, 4), dtype=np.uint8)
    frame[..., 3] = 255
    return frame


def _paste(frame: np.ndarray, patch: np.ndarray, left: int, top: int) -> None:
    height, width = patch.shape[:2]
    frame[top : top + height, left : left + width, :3] = patch


def _write(path: Path, image: np.ndarray) -> Path:
    import cv2

    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buffer = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


class FakeScreen(ImageDriver):
    """Driver whose screen is an array we control."""

    def __init__(self, frame: np.ndarray, base_dir: Path) -> None:
        super().__init__(base_dir, scale=1.0)
        self._frame = frame

    def screen(self) -> Rect:
        height, width = self._frame.shape[:2]
        return Rect(0, 0, width, height)

    def grab(self, region: Rect | None = None) -> np.ndarray:
        area = region or self.screen()
        return self._frame[area.top : area.bottom, area.left : area.right].copy()


def _target(
    payload: dict,
    *,
    capture_rect: list[int] | None = None,
    expect: Expect = Expect.ONE,
) -> Target:
    """Image target, optionally remembering where it was grabbed."""
    return Target(
        id="tgt_img_9",
        name="左栏指令",
        kind=Kind.IMAGE,
        expect=expect,
        capture=None if capture_rect is None else Capture(rect=capture_rect),
        strategies=[Strategy(engine=Engine.TEMPLATE, value=payload)],
    )


def _payload(**overrides) -> dict:
    payload = {
        "templates": [TemplateVariant(file="tpl/a.png", scale=1.0)],
        "grayscale": True,
        "multi": False,
    }
    payload.update(overrides)
    return payload


# ------------------------------------------------------- capture.rect schema


def test_capture_rect_is_optional() -> None:
    assert Capture().rect is None


def test_capture_rect_keeps_the_grab_rectangle() -> None:
    assert Capture(rect=[86, 506, 281, 540]).rect == [86, 506, 281, 540]


@pytest.mark.parametrize("rect", [[1, 2, 3], [1, 2, 3, 4, 5]])
def test_capture_rect_requires_four_values(rect: list[int]) -> None:
    with pytest.raises(ValueError, match="left, top, right, bottom"):
        Capture(rect=rect)


@pytest.mark.parametrize("rect", [[10, 10, 10, 40], [10, 10, 90, 10]])
def test_capture_rect_rejects_degenerate_boxes(rect: list[int]) -> None:
    with pytest.raises(ValueError, match="left < right"):
        Capture(rect=rect)


# ------------------------------------------------------------ hint geometry


def test_hint_rect_grows_by_half_of_the_larger_side() -> None:
    screen = Rect(0, 0, 1920, 1080)
    # 195x34 → margin = max(64, round(195 * 0.5)) = 98, clipped to the screen edge
    assert hint_rect([86, 506, 281, 540], screen) == Rect(0, 408, 379, 638)


def test_hint_rect_clamps_to_the_screen() -> None:
    assert hint_rect([0, 0, 20, 20], Rect(0, 0, 100, 100)) == Rect(0, 0, 84, 84)


def test_hint_rect_ignores_absent_or_broken_rectangles() -> None:
    screen = Rect(0, 0, 100, 100)
    assert hint_rect(None, screen) is None
    assert hint_rect([], screen) is None
    assert hint_rect([10, 10, 10, 40], screen) is None


# ------------------------------------------------------------- search prior


def test_hint_search_ignores_a_perfect_look_alike_elsewhere(tmp_path: Path) -> None:
    """The whole point: a 1.000 match far away must not win over the grab area."""
    frame = _frame()
    perfect = _patch()
    _paste(frame, perfect, 200, 120)  # outside the hint window
    _paste(frame, _noisier(perfect), 40, 40)  # inside the hint window
    _write(tmp_path / "tpl" / "a.png", perfect)

    with FakeScreen(frame, tmp_path) as driver:
        handle = driver.locate_first(_target(_payload(), capture_rect=[30, 30, 60, 50]))

    assert handle is not None
    assert handle.rect == Rect(40, 40, 50, 46)
    assert handle.hinted is True
    assert handle.score < 1.0


def test_hint_search_can_be_disabled(tmp_path: Path) -> None:
    """``hint: false`` keeps the old whole-screen behaviour (moving elements)."""
    frame = _frame()
    perfect = _patch()
    _paste(frame, perfect, 200, 120)
    _paste(frame, _noisier(perfect), 40, 40)
    _write(tmp_path / "tpl" / "a.png", perfect)

    target = _target(_payload(hint=False), capture_rect=[30, 30, 60, 50])
    with FakeScreen(frame, tmp_path) as driver:
        handle = driver.locate_first(target)

    assert handle is not None
    assert handle.rect == Rect(200, 120, 210, 126)
    assert handle.hinted is False
    assert handle.score == pytest.approx(1.0, abs=1e-6)


def test_multi_always_scans_the_whole_screen(tmp_path: Path) -> None:
    """Counting occurrences must not be limited to the grab window."""
    frame = _frame()
    perfect = _patch()
    _paste(frame, perfect, 40, 40)
    _paste(frame, perfect, 200, 120)
    _write(tmp_path / "tpl" / "a.png", perfect)

    target = _target(
        _payload(multi=True), capture_rect=[30, 30, 60, 50], expect=Expect.MANY
    )
    with FakeScreen(frame, tmp_path) as driver:
        assert driver.count(target) == 2


def test_targets_without_a_grab_rect_still_search_everywhere(tmp_path: Path) -> None:
    frame = _frame()
    perfect = _patch()
    _paste(frame, perfect, 200, 120)
    _write(tmp_path / "tpl" / "a.png", perfect)

    with FakeScreen(frame, tmp_path) as driver:
        handle = driver.locate_first(_target(_payload()))

    assert handle is not None
    assert handle.rect == Rect(200, 120, 210, 126)
    assert handle.hinted is False


# ------------------------------------------------------- off-site diagnostics


def test_offsite_look_alike_is_refused_and_explained(tmp_path: Path) -> None:
    frame = _frame()
    perfect = _patch()
    _paste(frame, perfect, 200, 120)
    _write(tmp_path / "tpl" / "a.png", perfect)

    with FakeScreen(frame, tmp_path) as driver:
        handle = driver.locate_first(_target(_payload(), capture_rect=[30, 30, 60, 50]))
        note = driver.last_note

    assert handle is None, "a look-alike outside the grab window must not be returned"
    assert note is not None
    assert "全屏最高分 1.000" in note
    assert "已忽略" in note
    assert "(200, 120, 210, 126)" in note


def test_no_note_when_nothing_matches_anywhere(tmp_path: Path) -> None:
    _write(tmp_path / "tpl" / "a.png", _patch())

    with FakeScreen(_frame(), tmp_path) as driver:
        handle = driver.locate_first(_target(_payload(), capture_rect=[30, 30, 60, 50]))
        note = driver.last_note

    assert handle is None
    assert note is None


def test_note_distinguishes_a_weak_look_alike_from_a_changed_screen(
    tmp_path: Path,
) -> None:
    """Below the threshold everywhere means "gone", not "look-alike refused"."""
    frame = _frame()
    similar = np.zeros((6, 10, 3), dtype=np.uint8)
    similar[...] = 230
    similar[2, 1:9] = 20
    similar[1:5, 1:4] = 20  # L-shape: correlates ~0.59 with the real patch
    _paste(frame, similar, 200, 120)
    _write(tmp_path / "tpl" / "a.png", _patch())

    with FakeScreen(frame, tmp_path) as driver:
        handle = driver.locate_first(_target(_payload(), capture_rect=[30, 30, 60, 50]))
        note = driver.last_note

    assert handle is None
    assert note is not None
    assert "也未达阈值" in note
    assert "已拒绝" not in note


# --------------------------------------------------------------- miss anchor


def test_grab_outline_converts_to_overlay_geometry() -> None:
    assert grab_outline([86, 506, 281, 540]) == (86, 506, 195, 34)


@pytest.mark.parametrize("captured", [None, [], [1, 2, 3], [10, 10, 10, 40]])
def test_grab_outline_skips_absent_or_broken_rectangles(
    captured: list[int] | None,
) -> None:
    assert grab_outline(captured) is None


# ------------------------------------------------------------ grab quality


def test_flat_template_is_flagged_at_grab_time(tmp_path: Path) -> None:
    import cv2

    ok, buffer = cv2.imencode(".png", np.full((20, 40, 3), 240, dtype=np.uint8))
    assert ok
    assert template_contrast(buffer.tobytes()) < FLAT_TEMPLATE_STD


def test_high_contrast_template_passes_the_gate(tmp_path: Path) -> None:
    import cv2

    image = np.zeros((20, 40, 3), dtype=np.uint8)
    image[4:16, 8:32] = 240
    ok, buffer = cv2.imencode(".png", image)
    assert ok
    assert template_contrast(buffer.tobytes()) > FLAT_TEMPLATE_STD


def test_polling_does_not_repeat_the_offsite_probe(tmp_path: Path) -> None:
    """The full-screen probe costs a match: it runs once, when reporting."""
    from elementrpa.core.errors import LocateTimeout

    frame = _frame()
    perfect = _patch()
    _paste(frame, perfect, 200, 120)
    _write(tmp_path / "tpl" / "a.png", perfect)

    grabs: list[int] = []

    class Counting(FakeScreen):
        def grab(self, region: Rect | None = None) -> np.ndarray:
            grabs.append(1)
            return super().grab(region)

    with Counting(frame, tmp_path) as driver:
        with pytest.raises(LocateTimeout):
            driver.locate(
                _target(_payload(), capture_rect=[30, 30, 60, 50]), timeout_ms=400
            )
        note = driver.last_note

    assert note is not None
    assert "全屏最高分" in note
    assert len(grabs) <= 6, f"the probe must not repeat per poll, got {len(grabs)} grabs"
