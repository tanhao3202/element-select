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
