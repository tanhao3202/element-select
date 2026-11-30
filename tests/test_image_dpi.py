"""DPI drift handling for image targets (DESIGN.md §16.10).

A template grabbed at 100% cannot match a 125% screen by pixel comparison, so
the last resort is a resampled retry — flagged as degraded, never silently
passed off as a clean hit.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from elementrpa.core.errors import EnvironmentMismatch, LocateTimeout
from elementrpa.core.models import (
    Capture,
    Engine,
    Kind,
    Strategy,
    Target,
    TemplateVariant,
)
from elementrpa.drivers.desktop import Rect
from elementrpa.drivers.image import ENV_DRIFT_RATIO, ImageDriver


def _patch() -> np.ndarray:
    """12x20 texture patch: unique enough that a scaled copy is the only match.

    A flat block would "match" any window inside its scaled copy, which is
    exactly the false positive this feature must not rely on.
    """
    rng = np.random.default_rng(5)
    return rng.integers(0, 256, size=(12, 20, 3), dtype=np.uint8)


def _frame() -> np.ndarray:
    frame = np.zeros((180, 240, 4), dtype=np.uint8)
    frame[..., 3] = 255
    return frame


def _write(path: Path, image: np.ndarray) -> Path:
    import cv2

    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buffer = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


def _scaled(patch: np.ndarray, ratio: float) -> np.ndarray:
    """Resize exactly the way the driver does, so the test is rounding-agnostic."""
    import cv2

    height = max(1, round(patch.shape[0] * ratio))
    width = max(1, round(patch.shape[1] * ratio))
    interpolation = cv2.INTER_AREA if ratio < 1 else cv2.INTER_LINEAR
    return cv2.resize(patch, (width, height), interpolation=interpolation)


class FakeScreen(ImageDriver):
    """Screen backed by an array we control."""

    def __init__(self, frame: np.ndarray, base_dir: Path, *, scale: float) -> None:
        super().__init__(base_dir, scale=scale)
        self._frame = frame

    def screen(self) -> Rect:
        height, width = self._frame.shape[:2]
        return Rect(0, 0, width, height)

    def grab(self, region: Rect | None = None) -> np.ndarray:
        area = region or self.screen()
        return self._frame[area.top : area.bottom, area.left : area.right].copy()


def _target(*, scale: float | None = 1.0, rescale: bool = True) -> Target:
    return Target(
        id="tgt_dpi",
        name="保存图标",
        kind=Kind.IMAGE,
        capture=Capture(dpi_scale=scale, theme="light", rect=[30, 30, 90, 70]),
        strategies=[
            Strategy(
                engine=Engine.TEMPLATE,
                value={
                    "templates": [TemplateVariant(file="tpl/a.png", scale=1.0)],
                    "rescale": rescale,
                },
            )
        ],
    )


def test_drift_threshold_is_five_percent() -> None:
    assert ENV_DRIFT_RATIO == 0.05


def test_rescaled_match_is_flagged_degraded(tmp_path: Path) -> None:
    patch = _patch()
    frame = _frame()
    scaled = _scaled(patch, 1.25)
    frame[40 : 40 + scaled.shape[0], 40 : 40 + scaled.shape[1], :3] = scaled
    _write(tmp_path / "tpl" / "a.png", patch)

    driver = FakeScreen(frame, tmp_path, scale=1.25)
    handle = driver.locate_first(_target(scale=1.0))

    assert handle is not None
    assert handle.degraded is True
    assert handle.score > 0.9
    assert handle.rect.left == 40 and handle.rect.top == 40
    assert driver.last_note is not None
    assert "缩放漂移 100% → 125%" in driver.last_note


def test_rescale_can_be_disabled(tmp_path: Path) -> None:
    patch = _patch()
    frame = _frame()
    scaled = _scaled(patch, 1.25)
    frame[40 : 40 + scaled.shape[0], 40 : 40 + scaled.shape[1], :3] = scaled
    _write(tmp_path / "tpl" / "a.png", patch)

    driver = FakeScreen(frame, tmp_path, scale=1.25)
    with pytest.raises(EnvironmentMismatch):
        driver.locate(_target(scale=1.0, rescale=False), timeout_ms=60)


def test_nothing_matches_anywhere_raises_environment_mismatch(tmp_path: Path) -> None:
    _write(tmp_path / "tpl" / "a.png", _patch())

    driver = FakeScreen(_frame(), tmp_path, scale=1.25)
    with pytest.raises(EnvironmentMismatch) as info:
        driver.locate(_target(scale=1.0), timeout_ms=60)

    message = str(info.value)
    assert "100%" in message and "125%" in message
    assert "重新框选" in message


def test_no_drift_keeps_the_plain_timeout(tmp_path: Path) -> None:
    """Same scale, nothing on screen → ordinary LocateTimeout, not an env error."""
    _write(tmp_path / "tpl" / "a.png", _patch())

    driver = FakeScreen(_frame(), tmp_path, scale=1.0)
    with pytest.raises(LocateTimeout):
        driver.locate(_target(scale=1.0), timeout_ms=60)


def test_missing_capture_scale_cannot_drift(tmp_path: Path) -> None:
    _write(tmp_path / "tpl" / "a.png", _patch())

    driver = FakeScreen(_frame(), tmp_path, scale=1.25)
    with pytest.raises(LocateTimeout):
        driver.locate(_target(scale=None), timeout_ms=60)
