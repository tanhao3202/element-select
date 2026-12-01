"""First run of the portable picker: an empty folder must not be a dead end.

Real report (v0.7.0): unzip the portable package, double-click
``elementrpa-picker.exe`` before ever running ``elementrpa setup`` → modal
"library root does not exist". The package's own ``使用说明.txt`` listed the
picker as step 1, so the documented happy path produced an error dialog. The
picker now offers to create the skeleton itself, which is exactly what ``setup``
does for the library part.
"""

from __future__ import annotations

from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

from elementrpa.library.library import SKELETON_DIRS
from elementrpa.picker import app as app_module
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


def _open(project: Path, tk_root) -> ElementPickerApp:
    return ElementPickerApp(tk_root, project, state_path=project / "state.json")


def test_accepting_the_prompt_creates_the_library(
    tmp_path: Path, tk_root, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_module.messagebox, "askyesno", lambda *a, **k: True)
    application = _open(tmp_path, tk_root)
    try:
        assert application.library is not None
        for name in SKELETON_DIRS:
            assert (tmp_path / "library" / name).is_dir()
        assert application.library.names() == []
    finally:
        application.shutdown()


def test_declining_leaves_the_folder_untouched(
    tmp_path: Path, tk_root, monkeypatch: pytest.MonkeyPatch
) -> None:
    """「否」必须真的什么都不做 —— 不能悄悄建目录，也不能崩掉整个窗口。"""
    errors: list[str] = []
    monkeypatch.setattr(app_module.messagebox, "askyesno", lambda *a, **k: False)
    monkeypatch.setattr(
        app_module.messagebox, "showerror", lambda title, msg, **k: errors.append(msg)
    )
    application = _open(tmp_path, tk_root)
    try:
        assert application.library is None
        assert not (tmp_path / "library").exists()
        assert errors == []
    finally:
        application.shutdown()


def test_missing_project_folder_says_so_instead_of_creating_it(
    tmp_path: Path, tk_root, monkeypatch: pytest.MonkeyPatch
) -> None:
    """项目目录本身不存在时不能「顺手建一堆目录」—— 那是打错路径的信号。"""
    errors: list[str] = []
    monkeypatch.setattr(
        app_module.messagebox, "showerror", lambda title, msg, **k: errors.append(msg)
    )
    ghost = tmp_path / "typo-folder"

    application = _open(ghost, tk_root)
    try:
        assert application.library is None
        assert not ghost.exists()
        assert len(errors) == 1 and "不存在" in errors[0]
    finally:
        application.shutdown()
