"""IMG-03 tests: rectangle grab → template file → image target.

The pure part (naming, rectangle normalisation, DPI conversion, YAML shape) runs
everywhere; the overlay and the confirm dialog are marked ``gui`` because they
need a display.
"""

from __future__ import annotations

import pytest

from elementrpa.core.models import Engine, Expect, Kind
from elementrpa.picker.grab import (
    TEMPLATE_DIR,
    append_variant,
    group_kind_error,
    image_target,
    suggest_image_name,
    template_filename,
)
from elementrpa.picker.highlight import to_physical_box
from elementrpa.picker.screen_pick import MIN_SIZE, ScreenSelector, normalise_drag

# ------------------------------------------------------------------- naming


def test_suggest_image_name_reports_the_size() -> None:
    assert suggest_image_name(94, 24) == "图片元素-94x24"


def test_template_filename_keeps_cjk_and_appends_scale() -> None:
    assert template_filename("指令搜索框", 1.0) == "指令搜索框_100.png"
    assert template_filename("指令搜索框", 1.25) == "指令搜索框_125.png"


def test_template_filename_strips_path_hostile_characters() -> None:
    assert template_filename('a/b:c*?"<>| d', 1.5) == "a_b_c_d_150.png"


def test_template_filename_falls_back_when_the_name_is_empty() -> None:
    assert template_filename("   ", 1.0) == "template_100.png"
    assert template_filename("///", 1.0) == "template_100.png"


def test_template_filename_treats_a_bad_scale_as_100() -> None:
    assert template_filename("按钮", 0) == "按钮_100.png"


# -------------------------------------------------------------- target shape


def test_image_target_records_capture_and_template() -> None:
    target = image_target(
        name="搜索框",
        template_file="搜索框_100.png",
        scale=1.0,
        rect=(172, 165, 266, 189),
        resolution=(1920, 1080),
        threshold=0.9,
    )

    assert target.kind is Kind.IMAGE
    assert target.expect is Expect.ONE
    assert target.tags == ["grab"]
    assert target.capture is not None
    assert target.capture.dpi_scale == 1.0
    assert target.capture.resolution == [1920, 1080]
    assert target.capture.theme == "light"
    assert "94×24" in (target.capture.note or "")
    strategy = target.strategies[0]
    assert strategy.engine is Engine.TEMPLATE
    payload = strategy.template_payload
    assert payload.grayscale is True
    assert payload.multi is False
    assert payload.templates[0].file == f"{TEMPLATE_DIR}/搜索框_100.png"
    assert payload.templates[0].scale == 1.0
    assert payload.templates[0].threshold == 0.9


def test_image_target_can_be_a_collection() -> None:
    target = image_target(
        name="列表项",
        template_file="列表项_100.png",
        scale=1.0,
        rect=(0, 0, 10, 10),
        resolution=(800, 600),
        multi=True,
        expect="many",
    )
    assert target.expect is Expect.MANY
    assert target.strategies[0].template_payload.multi is True


def test_image_target_accepts_the_image_group() -> None:
    assert group_kind_error("image/grab", Kind.IMAGE) is None
    error = group_kind_error("browser/grab", Kind.IMAGE)
    assert error is not None and "image/" in error


# ------------------------------------------------------------- variant merge


def _image_strategies() -> list[dict]:
    target = image_target(
        name="搜索框",
        template_file="搜索框_100.png",
        scale=1.0,
        rect=(0, 0, 10, 10),
        resolution=(1920, 1080),
    )
    return [item.model_dump(mode="json", exclude_none=True) for item in target.strategies]


def test_append_variant_adds_to_the_template_strategy() -> None:
    updated = append_variant(_image_strategies(), "搜索框_125.png", scale=1.25)

    templates = updated[0]["value"]["templates"]
    assert [item["file"] for item in templates] == [
        f"{TEMPLATE_DIR}/搜索框_100.png",
        f"{TEMPLATE_DIR}/搜索框_125.png",
    ]
    assert templates[1]["scale"] == 1.25


def test_append_variant_carries_the_threshold_and_keeps_the_original() -> None:
    original = _image_strategies()
    updated = append_variant(original, "b.png", scale=1.5, threshold=0.92)

    assert updated[0]["value"]["templates"][1]["threshold"] == 0.92
    assert len(original[0]["value"]["templates"]) == 1, "input must not be mutated"
    assert updated[0]["value"]["grayscale"] is True, "other payload fields survive"


# --------------------------------------------------------------- geometry


def test_normalise_drag_orders_any_direction() -> None:
    assert normalise_drag((10, 20), (50, 60)) == (10, 20, 50, 60)
    assert normalise_drag((50, 60), (10, 20)) == (10, 20, 50, 60)
    assert normalise_drag((50, 20), (10, 60)) == (10, 20, 50, 60)


def test_to_physical_box_scales_for_hidpi() -> None:
    assert to_physical_box(10, 20, 40, 30, 1.0) == (10, 20, 40, 30)
    assert to_physical_box(10, 20, 40, 30, 1.25) == (12, 25, 50, 38)
    assert to_physical_box(10, 20, 40, 30, 0) == (10, 20, 40, 30)


# --------------------------------------------------------------------- GUI


@pytest.fixture(scope="module")
def tk_root():
    """One Tk root for this module (a second live root breaks Tk)."""
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")
    root.withdraw()
    yield root
    root.destroy()


@pytest.mark.gui
def test_selector_reports_the_dragged_rectangle(tk_root) -> None:
    selector = ScreenSelector(tk_root)
    selector.scale = 1.0
    selector.start(30, 40)
    selector.update_to(120, 100)
    selector.finish(120, 100)

    assert selector.result == (30, 40, 120, 100)


@pytest.mark.gui
def test_selector_converts_to_physical_pixels(tk_root) -> None:
    selector = ScreenSelector(tk_root)
    selector.scale = 1.25
    selector.start(10, 20)
    selector.finish(50, 60)

    # (10,20)-(50,60) → 12.5/25 物理偏移，40×40 → 50×50 物理尺寸
    assert selector.result == (12, 25, 62, 75)


@pytest.mark.gui
def test_selector_ignores_a_tiny_drag(tk_root) -> None:
    selector = ScreenSelector(tk_root)
    selector.scale = 1.0
    selector.start(10, 10)
    selector.finish(10 + MIN_SIZE - 1, 10 + MIN_SIZE - 1)

    assert selector.result is None, "a stray click must not produce a template"
    selector.cancel()
    assert selector.result is None


@pytest.mark.gui
def test_grab_dialog_returns_name_group_and_threshold(tk_root) -> None:
    import cv2
    import numpy as np

    from elementrpa.picker.app import ImageGrabDialog

    ok, buffer = cv2.imencode(".png", np.full((24, 94, 3), 128, dtype=np.uint8))
    assert ok
    dialog = ImageGrabDialog(
        tk_root,
        png=buffer.tobytes(),
        size=(94, 24),
        scale=1.0,
        groups=["image/grab", "image/poc"],
        default_group="image/poc",
        default_name="指令搜索框",
        existing=None,
    )
    assert dialog.name_var.get() == "指令搜索框"
    assert dialog.group_var.get() == "image/poc"

    dialog.threshold_var.set("0.92")
    dialog._ok()

    assert dialog.result == ("指令搜索框", "image/poc", 0.92, False)


@pytest.mark.gui
def test_grab_dialog_offers_a_variant_when_the_name_exists(tk_root) -> None:
    import cv2
    import numpy as np

    from elementrpa.picker.app import ImageGrabDialog

    ok, buffer = cv2.imencode(".png", np.full((24, 94, 3), 200, dtype=np.uint8))
    assert ok
    existing = image_target(
        name="指令搜索框",
        template_file="指令搜索框_100.png",
        scale=1.0,
        rect=(0, 0, 94, 24),
        resolution=(1920, 1080),
    )
    dialog = ImageGrabDialog(
        tk_root,
        png=buffer.tobytes(),
        size=(94, 24),
        scale=1.25,
        groups=["image/poc"],
        default_group="image/poc",
        default_name="指令搜索框",
        existing=existing,
    )
    assert dialog.variant_var.get() is True, "variant mode is the safe default"

    dialog._ok()

    assert dialog.result is not None
    assert dialog.result[3] is True
