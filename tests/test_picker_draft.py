"""The picker's edit draft must keep what the widgets do not edit.

Verification runs against ``_draft_target()``, so any field it drops is silently
disabled at validate time: no ``capture.rect`` means the image search falls back
to the whole screen (the reported "box drawn somewhere else" bug) and no ``app``
means desktop targets cannot find their window at all.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

from elementrpa.picker.app import ElementPickerApp

pytestmark = pytest.mark.gui


@pytest.fixture(scope="module")
def tk_root():
    """One Tk root for this module (a second live root breaks Tk)."""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def app(tmp_path: Path, project_root: Path, tk_root):
    """Picker app over a throwaway copy of the project library."""
    shutil.copytree(project_root / "library", tmp_path / "library")
    application = ElementPickerApp(
        tk_root, tmp_path, state_path=tmp_path / "state.json"
    )
    try:
        yield application, tmp_path
    finally:
        application.shutdown()


def test_draft_keeps_the_image_grab_rectangle(app) -> None:
    application, project = app
    from elementrpa.core.models import Engine, Kind, Strategy, Target
    from elementrpa.library.library import ElementLibrary

    library = ElementLibrary(project / "library")
    group = project / "library" / "image" / "grab"
    (group / "tpl").mkdir(parents=True, exist_ok=True)
    (group / "_group.yaml").write_text("title: 抓取暂存（图片）\n", encoding="utf-8")
    library.create_target(
        "image/grab",
        Target(
            id="",
            name="带矩形的图片",
            kind=Kind.IMAGE,
            capture={"rect": [86, 506, 281, 540], "dpi_scale": 1.0},
            strategies=[
                Strategy(
                    engine=Engine.TEMPLATE,
                    value={"templates": [{"file": "tpl/x.png", "scale": 1.0}]},
                )
            ],
        ),
    )
    application.library.refresh()
    application._refresh_tree()
    application._select_ref("image/grab/带矩形的图片")

    draft = application._draft_target()

    assert draft.capture is not None
    assert draft.capture.rect == [86, 506, 281, 540]
    assert draft.capture.dpi_scale == 1.0


def test_draft_keeps_the_desktop_window_selector(app) -> None:
    application, _ = app

    application._select_ref("desktop/shadowbot/指令搜索框")
    draft = application._draft_target()

    assert draft.app is not None
    assert draft.app.get("window_title")


def test_miss_outline_marks_the_grab_rectangle(app) -> None:
    """A failed validate must still show *where* the template came from."""
    application, _ = app
    from elementrpa.picker.highlight import to_logical_box

    application._show_grab_outline([86, 506, 281, 540])
    boxes = application.highlighter.shown_boxes()
    scale = application.highlighter.scale()
    application.highlighter.clear()

    assert boxes, "the orange outline should be on screen"
    left, top, width, _ = to_logical_box(86, 506, 195, 34, scale)
    assert boxes[0][:3] == (left, top, width)  # top strip starts at the corner
    assert len(boxes) == 4, "a miss outline is border-only (no fill)"


def test_miss_outline_is_skipped_without_a_rectangle(app) -> None:
    application, _ = app
    application._show_grab_outline(None)
    assert application.highlighter.shown_boxes() == []
