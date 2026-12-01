"""GUI integration: select a target in the picker and verify it end-to-end.

Requires Chrome CDP on 9222 (skipped otherwise) and a desktop session for Tk.
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

from elementrpa.picker.app import ElementPickerApp

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_PAGE = PROJECT_ROOT / "poc" / "browser_poc" / "test_page.html"


def _cdp_available() -> bool:
    try:
        urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=1)
        return True
    except OSError:
        return False


@pytest.mark.gui
@pytest.mark.integration
@pytest.mark.skipif(not _cdp_available(), reason="Chrome CDP 9222 not running")
def test_validate_updates_statusbar(project_root: Path) -> None:
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = ElementPickerApp(root, project_root)

        try:
            driver = app._get_driver()
            driver.goto(TEST_PAGE.as_uri())

            app._select_ref("browser/poc/login/登录按钮")
            app._validate()
            status = app.status_var.get()
            assert "验证通过" in status
            assert "匹配 1 个" in status
            assert "role" in status
        finally:
            app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
@pytest.mark.integration
@pytest.mark.skipif(not _cdp_available(), reason="Chrome CDP 9222 not running")
def test_structured_edit_verify_and_save(tmp_path: Path, project_root: Path) -> None:
    """Edit the strategy chain in the GUI, verify the draft, then persist it."""
    import shutil

    shutil.copytree(project_root / "library", tmp_path / "library")

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = ElementPickerApp(root, tmp_path)
        try:
            app._get_driver().goto(TEST_PAGE.as_uri())
            app._select_ref("browser/poc/login/登录按钮")
            assert len(app._draft_strategies) == 3

            # narrow the chain to css only, verify the unsaved draft
            app._draft_strategies = [{"engine": "css", "value": "#login-btn"}]
            app._render_strategies()
            app._validate()
            status = app.status_var.get()
            assert "验证通过" in status
            assert "css" in status

            # persist the structured edit
            app._apply_save()
            assert "已保存" in app.status_var.get()

            from elementrpa.library.library import ElementLibrary

            lib = ElementLibrary(tmp_path / "library")
            saved = lib.get("browser/poc/login/登录按钮")
            assert len(saved.strategies) == 1
            assert saved.strategies[0].engine.value == "css"
        finally:
            app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
def test_tree_lists_all_targets(project_root: Path) -> None:
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = ElementPickerApp(root, project_root)
        targets = [
            item
            for item in app.tree.get_children()
            if app.tree.item(item, "text") == "browser"
        ]
        assert targets, "browser kind group should exist"
        # all four PoC targets must be present somewhere in the tree
        found = []

        def walk(node: str) -> None:
            for child in app.tree.get_children(node):
                if child.startswith("target:"):
                    found.append(child)
                walk(child)

        walk("")
        assert len(found) >= 4

        app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
@pytest.mark.integration
@pytest.mark.skipif(not _cdp_available(), reason="Chrome CDP 9222 not running")
def test_highlight_auto_clears(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page outline must disappear shortly after a verify (HIGHLIGHT_MS)."""
    import time

    from elementrpa.picker import app as app_module

    monkeypatch.setattr(app_module, "HIGHLIGHT_MS", 80)

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = ElementPickerApp(root, project_root)
        try:
            app._get_driver().goto(TEST_PAGE.as_uri())
            app._select_ref("browser/poc/login/登录按钮")
            app._validate()

            assert app._highlighted_locator is not None, "highlight should be active"
            assert app._highlight_job is not None, "auto-clear timer should be scheduled"

            time.sleep(0.15)
            root.update()  # let Tk run the pending after() callback

            assert app._highlight_job is None
            assert app._highlighted_locator is None
        finally:
            app.shutdown()
    finally:
        root.destroy()


# ----------------------------------------------------------------- UX-03/04/05


def _open_app(root: tk.Tk, project: Path, state: Path) -> ElementPickerApp:
    """Create a picker bound to an isolated state file (keeps the repo clean)."""
    return ElementPickerApp(root, project, state_path=state)


@pytest.mark.gui
def test_tree_shows_group_title(project_root: Path, tmp_path: Path) -> None:
    """UX-03: the tree shows the Chinese title from ``_group.yaml``."""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = _open_app(root, project_root, tmp_path / "ui.json")
        try:
            assert app.tree.exists("group:browser/poc")
            assert app.tree.item("group:browser/poc", "text") == "PoC 验证 (poc)"
            assert app.tree.item("group:browser/poc/login", "text") == "登录表单 (login)"
        finally:
            app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
def test_search_filters_tree(project_root: Path, tmp_path: Path) -> None:
    """UX-04: typing narrows the tree, an empty result is allowed."""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = _open_app(root, project_root, tmp_path / "ui.json")
        try:
            total = len(app.library.names())
            # 期望值必须跟"库里现在有什么"一致，而不是假设只有 browser/poc/login/：
            # 用户抓取的元素（如 browser/grab/登录按钮）也会命中关键字，写死前缀会误判。
            login_refs = {
                ref for ref in app.library.names() if app._matches_query(ref, "登录")
            }
            assert login_refs, "库里应该至少有一个含「登录」的元素"

            app.search_var.set("登录")
            root.update()
            visible = {iid[len("target:"):] for iid in app._visible_targets()}
            assert visible == login_refs
            assert app.search_info.get() == f"{len(login_refs)}/{total} 个元素"

            app.search_var.set("没有这个元素zzz")
            root.update()
            assert app._visible_targets() == []
            assert app.search_info.get() == f"0/{total} 个元素"

            app._clear_search()
            root.update()
            assert len(app._visible_targets()) == total
            assert app.search_info.get() == f"{total} 个元素"
        finally:
            app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
def test_search_matches_more_than_the_name(
    project_root: Path, tmp_path: Path
) -> None:
    """关键字命中策略值 / 标签 / 分组标题时也要出现在结果里（UX-04 的语义）。"""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = _open_app(root, project_root, tmp_path / "ui.json")
        try:
            matched = {
                ref for ref in app.library.names() if app._matches_query(ref, "登录")
            }
            named_only = {ref for ref in matched if "登录" in ref.rsplit("/", 1)[-1]}
            assert matched - named_only, (
                "应存在「名称不含关键字但其他字段命中」的元素，"
                "否则这条用例证明不了搜索范围"
            )
        finally:
            app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
def test_search_matches_group_title(project_root: Path, tmp_path: Path) -> None:
    """UX-04: searching a Chinese group title finds the whole group."""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = _open_app(root, project_root, tmp_path / "ui.json")
        try:
            app.search_var.set("订单列表")
            root.update()
            visible = {iid[len("target:"):] for iid in app._visible_targets()}
            expected = {
                ref
                for ref in app.library.names()
                if ref.startswith("browser/poc/orders/")
            }
            assert expected and visible == expected
        finally:
            app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
def test_keyboard_navigation_moves_between_elements(
    project_root: Path, tmp_path: Path
) -> None:
    """UX-04: Up/Down walk the visible elements in tree order."""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = _open_app(root, project_root, tmp_path / "ui.json")
        try:
            items = [iid[len("target:"):] for iid in app._visible_targets()]
            assert len(items) >= 2

            app._select_ref(items[0])
            assert app._move_selection(1) == "break"
            assert app.current_ref == items[1]
            app._move_selection(-1)
            assert app.current_ref == items[0]
        finally:
            app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
def test_audit_lists_problem_and_jumps(tmp_path: Path) -> None:
    """UX-02: audit runs without the CLI and a double-click jumps to the element."""
    import shutil

    from elementrpa.core.models import Kind, Target
    from elementrpa.library.library import ElementLibrary

    source = Path(__file__).resolve().parents[1] / "library"
    shutil.copytree(source, tmp_path / "library")
    lib = ElementLibrary(tmp_path / "library")
    created = lib.create_target(
        "browser/poc/login",
        Target(id="", name="空壳元素", kind=Kind.BROWSER, strategies=[]),
    )

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = _open_app(root, tmp_path, tmp_path / "ui.json")
        try:
            app._run_audit()
            rows = app.audit_tree.get_children()
            assert len(rows) == 1
            assert "1 个问题" in app.audit_summary.get()
            assert app.notebook.index("current") == 2  # switched to the audit tab

            app.audit_tree.selection_set(rows[0])
            app._on_audit_activate()
            assert app.current_ref == f"browser/poc/login/{created.name}"
            assert app.title_label.cget("text") == created.name
        finally:
            app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
def test_audit_passes_on_healthy_library(project_root: Path, tmp_path: Path) -> None:
    """UX-02: a healthy library reports zero problems instead of an empty table."""
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = _open_app(root, project_root, tmp_path / "ui.json")
        try:
            app._run_audit()
            assert app.audit_tree.get_children() == ()
            assert "体检通过" in app.audit_summary.get()
        finally:
            app.shutdown()
    finally:
        root.destroy()


@pytest.mark.gui
def test_column_widths_and_state_persist(project_root: Path, tmp_path: Path) -> None:
    """UX-05: column widths survive a restart; a broken file falls back safely."""
    state_file = tmp_path / "ui.json"

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root.withdraw()
        app = _open_app(root, project_root, state_file)
        app.strategy_tree.column("engine", width=154)
        app.shutdown()
        root.destroy()
    except tk.TclError:  # pragma: no cover - window manager quirks
        pytest.skip("Tk window operations unavailable")

    assert state_file.is_file()

    try:
        root2 = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    try:
        root2.withdraw()
        again = _open_app(root2, project_root, state_file)
        try:
            root2.update()  # run the after_idle restore
            assert int(again.strategy_tree.column("engine", "width")) == 154
        finally:
            again.shutdown()
    finally:
        root2.destroy()


# --------------------------------------------------- PROD-06 通道回退


@pytest.mark.gui
def test_picker_falls_back_to_the_extension_channel(
    project_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CDP 连不上时，选择器应自动改用扩展通道，而不是直接报错（DESIGN §19.5）。"""
    from elementrpa.core.errors import ContextGone
    from elementrpa.picker import app as app_module

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")

    def no_cdp(self: object) -> None:
        raise ContextGone("CDP 9222 not running (test)")

    try:
        root.withdraw()
        app = _open_app(root, project_root, tmp_path / "ui.json")
        try:
            monkeypatch.setattr(app_module.BrowserDriver, "connect", no_cdp)
            monkeypatch.setattr(
                app_module.ExtensionBrowserDriver, "connect", lambda self: None
            )
            driver = app._get_driver()
            assert isinstance(driver, app_module.ExtensionBrowserDriver)
            assert app._channel_label().startswith("扩展通道")
        finally:
            app.shutdown()
    finally:
        root.destroy()
