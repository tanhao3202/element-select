"""Picker opening a project: 有库就加载，没库就建，路径错了才报错。

历史三次变化都发生在这里，所以值得逐条锁住：
v0.7.0 弹「library root does not exist」→ v0.7.1 问一句「要不要建」→ 现在目录
由用户在启动对话框里选定，"没有库"等价于"这是个新项目"，直接建、不再多问一次。
"""

from __future__ import annotations

from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

from elementrpa.library.library import SKELETON_DIRS
from elementrpa.picker import app as app_module
from elementrpa.picker.app import ElementPickerApp
from elementrpa.picker.state import load_last_project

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


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the remembered-project file out of the real user profile."""
    monkeypatch.setenv("ELEMENTRPA_HOME", str(tmp_path / "home"))


def _open(project: Path, tk_root) -> ElementPickerApp:
    return ElementPickerApp(tk_root, project, state_path=project / "state.json")


def test_empty_folder_gets_a_new_library(tmp_path: Path, tk_root) -> None:
    application = _open(tmp_path, tk_root)
    try:
        assert application.library is not None
        for name in SKELETON_DIRS:
            assert (tmp_path / "library" / name).is_dir()
        assert application.library.names() == []
        # 状态栏必须说清楚"刚建了一个空库"，否则用户看到空树会以为库丢了
        assert "新建空元素库" in application.status_var.get()
    finally:
        application.shutdown()


def test_existing_library_is_loaded_untouched(tmp_path: Path, tk_root) -> None:
    library = tmp_path / "library"
    for name in SKELETON_DIRS:
        (library / name).mkdir(parents=True)
    marker = library / "browser" / "demo" / "tgt_000001.yaml"
    marker.parent.mkdir(parents=True)
    marker.write_text(
        "id: tgt_000001\nname: 已有元素\nkind: browser\n"
        "strategies:\n  - engine: css\n    value: '#a'\n",
        encoding="utf-8",
    )

    application = _open(tmp_path, tk_root)
    try:
        assert application.library is not None
        assert application.library.names() == ["browser/demo/已有元素"]
        assert "已加载 1 个元素" in application.status_var.get()
        assert marker.is_file()  # 加载不能顺手改文件
    finally:
        application.shutdown()


def test_opening_remembers_the_project(tmp_path: Path, tk_root) -> None:
    application = _open(tmp_path, tk_root)
    try:
        assert load_last_project() == tmp_path.resolve()
    finally:
        application.shutdown()


def test_missing_project_folder_is_reported_not_created(
    tmp_path: Path, tk_root, monkeypatch: pytest.MonkeyPatch
) -> None:
    """项目目录本身不存在时不能"顺手建一堆目录"—— 那是打错路径的信号。"""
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


def test_pointing_at_a_library_folder_directly(tmp_path: Path, tk_root) -> None:
    """用户在框里选到了 ``library`` 本身（很常见），不能出现 ``library/library``。"""
    library = tmp_path / "library"
    (library / "browser").mkdir(parents=True)

    application = ElementPickerApp(
        tk_root, library, state_path=tmp_path / "state.json"
    )
    try:
        assert application.library is not None
        assert (library / "library").exists() is False
    finally:
        application.shutdown()
