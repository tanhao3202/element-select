"""Smoke tests for the picker GUI (needs a desktop session for Tkinter)."""

from __future__ import annotations

from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

from elementrpa.picker.app import ElementPickerApp
from elementrpa.picker.highlight import rect_strips

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_rect_strips_geometry() -> None:
    strips = rect_strips(100, 200, 50, 20, border=3)
    assert strips[0] == (100, 200, 50, 3)  # top
    assert strips[1] == (100, 217, 50, 3)  # bottom
    assert strips[2] == (100, 200, 3, 20)  # left
    assert strips[3] == (147, 200, 3, 20)  # right


@pytest.mark.gui
def test_picker_window_builds(project_root: Path) -> None:
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = ElementPickerApp(root, project_root)
        assert app.library is not None
        assert len(app.library.names()) >= 4
        app.shutdown()
    finally:
        root.destroy()
