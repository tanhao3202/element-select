"""Picker startup: 先问哪个项目，再决定新建还是加载。

Two things are being pinned here, both of them user-visible contracts:

* ``initial_project`` — 默认目录的来源顺序（``--project`` → 上次 → 数据根）。
  便携版双击时没有 ``--project``，全靠这条链决定弹框停在哪。
* 记住上次的项目这一行为本身：文件必须落在 :func:`elementrpa.paths.app_dir`
  （用户级），而不是项目里 —— 因为"上次是哪个项目"要在**知道项目之前**读出来。

No Tk root is created in this file, so it runs headless.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from elementrpa.paths import HOME_ENV, app_dir, data_root
from elementrpa.picker.__main__ import initial_project
from elementrpa.picker.state import (
    LAST_PROJECT_FILE,
    last_project_path,
    load_last_project,
    save_last_project,
)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate the user-level state dir so tests never touch the real one."""
    monkeypatch.setenv(HOME_ENV, str(tmp_path / "home"))
    return tmp_path / "home"


def test_last_project_lives_outside_any_project(home: Path) -> None:
    """「上次的项目」不能存在项目里 —— 项目正是它要回答的问题。"""
    assert last_project_path() == app_dir() / LAST_PROJECT_FILE
    assert home in last_project_path().parents


def test_last_project_roundtrip(home: Path, tmp_path: Path) -> None:
    project = tmp_path / "my-rpa"
    project.mkdir()

    assert save_last_project(project) is True
    assert load_last_project() == project


def test_missing_or_corrupt_file_means_no_default(home: Path) -> None:
    assert load_last_project() is None

    path = last_project_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ not json", encoding="utf-8")
    assert load_last_project() is None


def test_deleted_project_is_not_offered_again(home: Path, tmp_path: Path) -> None:
    """目录被删掉后不能再当默认值，否则每次启动都停在一个打不开的路径。"""
    project = tmp_path / "gone"
    project.mkdir()
    save_last_project(project)
    project.rmdir()

    assert load_last_project() is None


def test_initial_project_prefers_explicit_then_last_then_data_root(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remembered = tmp_path / "remembered"
    remembered.mkdir()
    explicit = tmp_path / "explicit"
    explicit.mkdir()

    # 什么都没有时落到数据根
    assert initial_project() == data_root()

    # 记住之后成为默认
    save_last_project(remembered)
    assert initial_project() == remembered

    # --project 压过一切
    assert initial_project(str(explicit)) == explicit


def test_save_last_project_never_raises_when_unwritable(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """只读的 profile 目录不能让 GUI 起不来（便携包可能放在 U 盘/只读位置）。"""

    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("read-only")

    monkeypatch.setattr(Path, "mkdir", boom)
    assert save_last_project(Path("C:/whatever")) is False


def test_chooser_returns_the_picked_folder(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """选中的目录就是用来的目录，且目录框要停在上次的目录上。"""
    from elementrpa.picker import __main__ as entry

    seen: dict[str, str] = {}
    picked = tmp_path / "picked"
    picked.mkdir()

    def fake(parent=None, **kwargs):
        seen.update(kwargs)
        return str(picked)

    monkeypatch.setattr(entry.filedialog, "askdirectory", fake)
    remembered = tmp_path / "remembered"
    remembered.mkdir()

    assert entry.ask_project(remembered) == picked
    assert seen["initialdir"] == str(remembered)


def test_cancelling_the_chooser_opens_the_default(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """取消不是错误：按默认目录继续开，不能什么都不发生。"""
    from elementrpa.picker import __main__ as entry

    monkeypatch.setattr(entry.filedialog, "askdirectory", lambda **kwargs: "")
    default = tmp_path / "default"
    default.mkdir()

    assert entry.ask_project(default) == default
