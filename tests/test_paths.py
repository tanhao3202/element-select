"""Path resolution in source checkouts and frozen builds (DESIGN.md §21).

The frozen cases are simulated with ``sys.frozen`` + ``sys.executable`` instead
of actually running PyInstaller: the whole point of the abstraction is that the
rest of the code never has to know which mode it is in, so the mode itself is
the only thing that needs stubbing.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from elementrpa import paths
from elementrpa.native import install as installer

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both overrides silently change every assertion below — keep them out."""
    monkeypatch.delenv(paths.HOME_ENV, raising=False)
    monkeypatch.delenv("ELEMENTRPA_EXTENSION_SRC", raising=False)


def _freeze(monkeypatch: pytest.MonkeyPatch, exe_dir: Path, meipass: Path | None = None) -> Path:
    """Pretend to be a frozen build whose executable lives in ``exe_dir``.

    ``meipass`` mirrors PyInstaller: when set, that is the ``_internal``
    directory holding bundled resources, while user data stays beside the exe.
    """
    exe = exe_dir / "elementrpa.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    if meipass is not None:
        monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    return exe


def test_source_checkout_keeps_previous_behaviour() -> None:
    assert paths.is_frozen() is False
    assert paths.bundle_root() == REPO_ROOT
    assert paths.data_root() == Path.cwd()


def test_home_env_overrides_both_roots(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(paths.HOME_ENV, str(tmp_path))

    assert paths.data_root() == tmp_path
    # 数据根可覆盖，资源根不受影响：扩展是随程序分发的，不是用户数据
    assert paths.bundle_root() == REPO_ROOT


def test_frozen_roots_point_at_executable_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _freeze(monkeypatch, tmp_path)

    assert paths.is_frozen() is True
    # 没有 _MEIPASS（onefile 解包前/简化场景）时退回 exe 目录
    assert paths.bundle_root() == tmp_path
    assert paths.data_root() == tmp_path


def test_frozen_resources_come_from_internal_but_data_stays_beside_exe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """onedir 的真实布局：资源在 _internal/，library 必须在 exe 旁边。"""
    internal = tmp_path / "_internal"
    ext = internal / "extension"
    ext.mkdir(parents=True)
    (ext / "manifest.json").write_text("{}", encoding="utf-8")
    _freeze(monkeypatch, tmp_path, meipass=internal)

    assert paths.bundle_root() == internal
    assert paths.data_root() == tmp_path
    assert installer.extension_source_dir() == ext
    # 用户数据绝不跟着进 _internal，否则升级替换程序文件时会一起没掉
    assert paths.resolve_library_root() == tmp_path / "library"


def test_frozen_library_is_next_to_the_executable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """cwd 在双击启动时不可预测，库必须跟着 exe 走。"""
    (tmp_path / "library").mkdir()
    _freeze(monkeypatch, tmp_path)
    monkeypatch.chdir(tmp_path.parent)

    assert paths.resolve_library_root() == tmp_path / "library"


def test_frozen_extension_source_falls_back_to_executable_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ext = tmp_path / "extension"
    ext.mkdir()
    (ext / "manifest.json").write_text("{}", encoding="utf-8")
    _freeze(monkeypatch, tmp_path)

    assert installer.extension_source_dir() == ext


def test_extension_override_still_wins_when_frozen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom = tmp_path / "custom-ext"
    custom.mkdir()
    (custom / "manifest.json").write_text("{}", encoding="utf-8")
    _freeze(monkeypatch, tmp_path / "bundled")
    monkeypatch.setenv("ELEMENTRPA_EXTENSION_SRC", str(custom))

    assert installer.extension_source_dir() == custom


def test_library_dir_passed_as_base_is_still_accepted(tmp_path: Path) -> None:
    """既有行为：传进来的既可以是项目根，也可以直接是 library 目录。"""
    library = tmp_path / "library"
    library.mkdir()

    assert paths.resolve_library_root(tmp_path) == library
    assert paths.resolve_library_root(library) == library
