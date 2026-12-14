"""Unit tests for the YAML element library (DESIGN.md §9)."""

from __future__ import annotations

from pathlib import Path

import pytest

from elementrpa.core.errors import DuplicateName, LibraryError, TargetNotFound
from elementrpa.library.library import ElementLibrary

BASE = """\
id: {id}
name: {name}
kind: browser
strategies:
  - engine: css
    value: "{css}"
"""


def write_target(root: Path, group: str, filename: str, text: str) -> Path:
    """Create ``root/browser/<group>/<filename>`` with given YAML text."""
    folder = root / "browser" / group
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture()
def lib(tmp_path: Path) -> ElementLibrary:
    write_target(
        tmp_path,
        "purchase/login",
        "tgt_000001.yaml",
        BASE.format(id="tgt_000001", name="用户名输入框", css="#username"),
    )
    write_target(
        tmp_path,
        "purchase/login",
        "tgt_000002.yaml",
        BASE.format(id="tgt_000002", name="登录按钮", css="#login-btn"),
    )
    return ElementLibrary(tmp_path)


def test_lookup_by_path_and_id(lib: ElementLibrary) -> None:
    target = lib.get("browser/purchase/login/用户名输入框")
    assert target.id == "tgt_000001"
    assert lib.get("tgt_000001").name == "用户名输入框"


def test_non_ascii_group_dir_is_rejected(tmp_path: Path) -> None:
    write_target(
        tmp_path,
        "采购系统",
        "tgt_000001.yaml",
        BASE.format(id="tgt_000001", name="按钮", css="#btn"),
    )
    with pytest.raises(LibraryError) as info:
        ElementLibrary(tmp_path)
    assert "ASCII" in str(info.value)
    assert "采购系统" in str(info.value)


def test_object_access_by_attribute_and_item(lib: ElementLibrary) -> None:
    by_attr = lib.browser.purchase.login.用户名输入框
    by_item = lib.browser.purchase["login"]["用户名输入框"]
    assert by_attr.name == "用户名输入框"
    assert by_item.id == by_attr.id
    assert lib.browser.purchase.login.target("登录按钮").id == "tgt_000002"


def test_group_view_listing_and_membership(lib: ElementLibrary) -> None:
    group = lib.browser.purchase
    assert group.groups() == ["login"]
    assert group.targets() == []
    assert {t.name for t in group.all_targets()} == {"用户名输入框", "登录按钮"}
    assert len(lib.browser) == 2
    assert "purchase" in lib.browser
    assert "login" in lib.browser.purchase
    assert "nope" not in lib.browser.purchase


def test_missing_child_message_is_helpful(lib: ElementLibrary) -> None:
    with pytest.raises(AttributeError) as info:
        _ = lib.browser.purchase.nope
    assert "no child named" in str(info.value)
    assert "login" in str(info.value)


def test_unknown_reference_raises(lib: ElementLibrary) -> None:
    with pytest.raises(TargetNotFound):
        lib.get("browser/purchase/login/不存在")


def test_rename_keeps_comments_and_updates_index(lib: ElementLibrary) -> None:
    path = lib.path_of("tgt_000002")
    path.write_text(
        path.read_text(encoding="utf-8") + "\n# 维护笔记: 请保留我\n", encoding="utf-8"
    )

    renamed = lib.rename("tgt_000002", "提交按钮")

    assert renamed.name == "提交按钮"
    text = path.read_text(encoding="utf-8")
    assert "# 维护笔记: 请保留我" in text
    assert "name: 提交按钮" in text
    assert lib.get("browser/purchase/login/提交按钮").id == "tgt_000002"
    with pytest.raises(TargetNotFound):
        lib.get("browser/purchase/login/登录按钮")


def test_duplicate_name_rejected(tmp_path: Path) -> None:
    write_target(
        tmp_path, "g", "tgt_a.yaml", BASE.format(id="tgt_a", name="同名", css="#a")
    )
    write_target(
        tmp_path, "g", "tgt_b.yaml", BASE.format(id="tgt_b", name="同名", css="#b")
    )
    with pytest.raises(DuplicateName):
        ElementLibrary(tmp_path)


def test_audit_flags_problems(tmp_path: Path) -> None:
    write_target(
        tmp_path,
        "g",
        "tgt_empty.yaml",
        "id: tgt_empty\nname: 空元素\nkind: browser\nstrategies: []\n",
    )
    write_target(
        tmp_path,
        "g",
        "tgt_badref.yaml",
        (
            "id: tgt_badref\nname: 坏引用\nkind: browser\n"
            "capture:\n  screenshot: shots/missing.png\n"
            "strategies:\n  - engine: css\n    value: '#x'\n"
        ),
    )
    lib = ElementLibrary(tmp_path)
    problems = lib.audit()
    assert any("empty strategy chain" in p for p in problems)
    assert any("screenshot missing" in p for p in problems)


def test_update_target_preserves_header_comments(lib: ElementLibrary) -> None:
    """Value edits keep header comments (including strategy-item comments)."""
    path = lib.path_of("tgt_000001")
    path.write_text(
        "# 元素维护笔记：保留我\n" + path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    updated = lib.update_target(
        "tgt_000001",
        name="账号输入框",
        expect="many",
        tags=["新标签"],
        strategies=[{"engine": "css", "value": "#user"}],
    )

    assert updated.name == "账号输入框"
    assert updated.expect.value == "many"
    assert updated.strategies[0].value == "#user"
    text = path.read_text(encoding="utf-8")
    assert "# 元素维护笔记：保留我" in text
    assert "name: 账号输入框" in text


def test_update_target_keeps_strategy_item_comments(lib: ElementLibrary) -> None:
    """策略链重写不能丢条目注释：按 engine 复用旧节点，只改字段值。"""
    path = lib.path_of("tgt_000001")
    path.write_text(
        "id: tgt_000001\n"
        "name: 用户名输入框\n"
        "kind: browser\n"
        "strategies:\n"
        "  # 主策略：按 id\n"
        "  - engine: css\n"
        "    value: \"#username\"  # 行尾注释\n"
        "  # 备选：XPath\n"
        "  - engine: xpath\n"
        "    value: \"//input[@id=\'username\']\"\n",
        encoding="utf-8",
    )

    lib.update_target(
        "tgt_000001",
        strategies=[
            {"engine": "css", "value": "#user"},
            {"engine": "xpath", "value": "//input[@id='user']"},
        ],
    )

    text = path.read_text(encoding="utf-8")
    assert "# 主策略：按 id" in text
    assert "# 行尾注释" in text
    assert "# 备选：XPath" in text
    assert "#user" in text


def test_update_target_adding_a_strategy_keeps_existing_comments(
    lib: ElementLibrary,
) -> None:
    path = lib.path_of("tgt_000001")
    path.write_text(
        "id: tgt_000001\n"
        "name: 用户名输入框\n"
        "kind: browser\n"
        "strategies:\n"
        "  # 主策略\n"
        "  - engine: css\n"
        "    value: \"#username\"\n",
        encoding="utf-8",
    )

    lib.update_target(
        "tgt_000001",
        strategies=[
            {"engine": "css", "value": "#user"},
            {"engine": "test_id", "value": "user"},
        ],
    )

    text = path.read_text(encoding="utf-8")
    assert "# 主策略" in text
    assert "test_id" in text


def test_update_target_rejects_invalid_without_writing(lib: ElementLibrary) -> None:
    path = lib.path_of("tgt_000001")
    before = path.read_text(encoding="utf-8")

    with pytest.raises(LibraryError):
        lib.update_target("tgt_000001", strategies=[{"engine": "css"}])

    assert path.read_text(encoding="utf-8") == before


def test_hot_reload_on_mtime_change(lib: ElementLibrary) -> None:
    path = lib.path_of("tgt_000001")
    text = path.read_text(encoding="utf-8").replace("#username", "#user-name")
    path.write_text(text, encoding="utf-8")
    # force a different mtime (filesystems may have coarse timestamps)
    import os

    stat = path.stat()
    os.utime(path, (stat.st_atime, stat.st_mtime + 5))

    target = lib.get("browser/purchase/login/用户名输入框")
    assert target.strategies[0].value == "#user-name"


# --------------------------------------------------------------- skeleton


def test_missing_root_points_at_the_setup_command(tmp_path: Path) -> None:
    """打开不存在的库时，报错必须给出**能照做**的那一条命令。

    原文案是 ``(or run: elementrpa lib --help)`` —— ``lib --help`` 只打印帮助，
    不会建目录，照着做还是打不开（便携版首次双击 picker 就是这条路）。
    """
    with pytest.raises(LibraryError) as excinfo:
        ElementLibrary(tmp_path / "library")

    message = str(excinfo.value)
    assert "elementrpa setup" in message
    assert "lib --help" not in message


def test_create_skeleton_builds_every_group(tmp_path: Path) -> None:
    from elementrpa.library.library import SKELETON_DIRS, create_skeleton

    root = tmp_path / "library"
    created = create_skeleton(root)

    assert created == list(SKELETON_DIRS)
    for name in SKELETON_DIRS:
        assert (root / name).is_dir()
    # 建完必须能直接加载（否则「创建成功但打不开」比报错更糟）
    assert ElementLibrary(root).names() == []


def test_create_skeleton_is_idempotent(tmp_path: Path) -> None:
    from elementrpa.library.library import create_skeleton

    root = tmp_path / "library"
    create_skeleton(root)
    marker = root / "browser" / "keep.yaml"
    marker.write_text("id: tgt_000001\n", encoding="utf-8")

    assert create_skeleton(root) == []
    assert marker.is_file()
