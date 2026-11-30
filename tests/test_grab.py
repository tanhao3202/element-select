"""Tests for element grabbing: pick script, candidates, create_target, dialog."""

from __future__ import annotations

import threading
import time
import urllib.request
from pathlib import Path

import pytest

from elementrpa.core.models import Kind, Strategy, Target
from elementrpa.core.render import slice_to_placeholder
from elementrpa.drivers.browser import BrowserDriver
from elementrpa.library.library import ElementLibrary
from elementrpa.picker.grab import group_kind_error

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_PAGE = PROJECT_ROOT / "poc" / "browser_poc" / "test_page.html"
CDP_URL = "http://127.0.0.1:9222"

BASE = """\
id: {id}
name: {name}
kind: browser
strategies:
  - engine: css
    value: "{css}"
"""


def _cdp_available() -> bool:
    try:
        urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=1)
        return True
    except OSError:
        return False


# --------------------------------------------------------------- create_target


def test_create_target_auto_id(tmp_path: Path) -> None:
    folder = tmp_path / "browser" / "g"
    folder.mkdir(parents=True)
    (folder / "tgt_000003.yaml").write_text(
        BASE.format(id="tgt_000003", name="已存在", css="#x"), encoding="utf-8"
    )
    lib = ElementLibrary(tmp_path)

    target = Target(
        id="",
        name="新按钮",
        kind="browser",
        strategies=[Strategy(engine="css", value="#btn")],
    )
    created = lib.create_target("browser/g", target)

    assert created.id == "tgt_000004"
    assert lib.get("browser/g/新按钮").id == "tgt_000004"
    assert (folder / "tgt_000004.yaml").is_file()


def test_create_target_rejects_duplicate_name(tmp_path: Path) -> None:
    folder = tmp_path / "browser" / "g"
    folder.mkdir(parents=True)
    (folder / "tgt_000001.yaml").write_text(
        BASE.format(id="tgt_000001", name="同名", css="#a"), encoding="utf-8"
    )
    lib = ElementLibrary(tmp_path)

    from elementrpa.core.errors import DuplicateName

    with pytest.raises(DuplicateName):
        lib.create_target(
            "browser/g",
            Target(
                id="",
                name="同名",
                kind="browser",
                strategies=[Strategy(engine="css", value="#b")],
            ),
        )


# ---------------------------------------------------------- candidates (real page)


@pytest.mark.integration
@pytest.mark.skipif(not _cdp_available(), reason="Chrome CDP 9222 not running")
def test_build_candidates_on_real_page() -> None:
    driver = BrowserDriver()
    driver.connect()
    try:
        driver.goto(TEST_PAGE.as_uri())
        info = {
            "tag": "button",
            "id": "login-btn",
            "classes": "",
            "text": "登录",
            "role": "",
            "ariaLabel": "",
            "labelText": "",
            "placeholder": "",
            "testId": "",
            "inputType": "",
            "nthOfType": 1,
        }
        candidates = driver.build_candidates(info)

        assert candidates, "should produce candidates"
        assert candidates[0]["matched"] == 1, "unique candidate must sort first"

        css = [
            item
            for item in candidates
            if item["engine"] == "css" and item["value"] == "#login-btn"
        ]
        assert css, "id-based css candidate expected"
        assert css[0]["matched"] == 1
    finally:
        driver.close()


@pytest.mark.integration
@pytest.mark.skipif(not _cdp_available(), reason="Chrome CDP 9222 not running")
def test_pick_element_via_simulated_click() -> None:
    """Run the real pick script and click the button from a second connection."""
    from playwright.sync_api import sync_playwright

    captured: dict[str, object] = {}

    def picker() -> None:
        driver = BrowserDriver()
        driver.connect()
        try:
            driver.goto(TEST_PAGE.as_uri())
            captured["info"] = driver.pick_element(timeout_ms=15_000)
        finally:
            driver.close()

    def clicker() -> None:
        time.sleep(1.5)
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(CDP_URL)
            try:
                page = browser.contexts[0].pages[-1]
                box = page.locator("#login-btn").bounding_box()
                if box:
                    page.mouse.click(
                        box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                    )
            finally:
                browser.close()

    pick_thread = threading.Thread(target=picker)
    click_thread = threading.Thread(target=clicker)
    pick_thread.start()
    click_thread.start()
    pick_thread.join(25)
    click_thread.join(25)

    info = captured.get("info")
    assert isinstance(info, dict), "pick should return element description"
    assert info.get("tag") == "button"
    assert info.get("id") == "login-btn"


# --------------------------------------------------------------- grab dialog


@pytest.fixture(scope="module")
def tk_root():
    """One Tk root shared by dialog tests (re-creating Tk in a process fails)."""
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tkinter")
    root.withdraw()
    yield root
    root.destroy()


def test_grab_dialog_autochecks_unique_candidates(tk_root) -> None:
    from elementrpa.picker.app import GrabDialog

    candidates = [
        {"engine": "role", "value": {"role": "button"}, "matched": 1, "note": ""},
        {"engine": "css", "value": "#x", "matched": 3, "note": ""},
    ]
    dialog = GrabDialog(
        tk_root,
        kind=Kind.BROWSER,
        summary='button  "登录"',
        source="file:///test.html   ·   Chrome 158",
        candidates=candidates,
        groups=["browser/grab"],
        default_group="browser/grab",
        default_name="登录按钮",
    )
    assert dialog._checked == [True, False], "unique candidates auto-checked"

    dialog.group_var.set("browser/poc")
    dialog._ok()

    assert dialog.result is not None
    name, group, expect, strategies, params = dialog.result
    assert name == "登录按钮"
    assert group == "browser/poc"
    assert expect == "one"
    assert strategies == [{"engine": "role", "value": {"role": "button"}}]
    assert params == [], "no parameters until 设为参数… is used"


# ------------------------------------------------------- UX-01 slice → param


def test_slice_to_placeholder_rewrites_selected_fragment() -> None:
    """Selecting ``8823`` inside a captured css selector yields a placeholder."""
    assert slice_to_placeholder("#row-8823", "8823", "order_no") == "#row-{{order_no}}"


def test_slice_to_placeholder_first_occurrence_by_default() -> None:
    """Only the first match is replaced unless ``replace_all`` is set."""
    assert slice_to_placeholder("a-b-a", "a", "x") == "{{x}}-b-a"
    assert (
        slice_to_placeholder("a-b-a", "a", "x", replace_all=True) == "{{x}}-b-{{x}}"
    )


def test_slice_to_placeholder_rejects_bad_input() -> None:
    """Empty fragment, illegal name and absent fragment are all rejected."""
    with pytest.raises(ValueError, match="片段不能为空"):
        slice_to_placeholder("#row-1", "", "p")
    with pytest.raises(ValueError, match="参数名非法"):
        slice_to_placeholder("#row-1", "row", "1bad")
    with pytest.raises(ValueError, match="不在策略值中"):
        slice_to_placeholder("#row-1", "nope", "p")


def test_grab_dialog_carries_parameters_into_result(tk_root) -> None:
    """Parameters registered via 设为参数… reach the dialog result."""
    from elementrpa.picker.app import GrabDialog

    candidates = [{"engine": "css", "value": "#row-8823", "matched": 1, "note": ""}]
    dialog = GrabDialog(
        tk_root,
        kind=Kind.BROWSER,
        summary='tr  ""',
        source="file:///t.html   ·   Chrome 158",
        candidates=candidates,
        groups=["browser/grab"],
        default_group="browser/grab",
        default_name="订单行",
    )
    # 模拟 ParamSliceDialog 的结果回写候选与参数表
    dialog._candidates[0]["value"] = "#row-{{order_no}}"
    dialog._candidates[0]["matched"] = "?"
    dialog._params.append({"name": "order_no", "example": "8823"})
    dialog._refresh_param_label()
    dialog._ok()

    assert dialog.result is not None
    _, _, _, strategies, params = dialog.result
    assert strategies == [{"engine": "css", "value": "#row-{{order_no}}"}]
    assert params == [{"name": "order_no", "example": "8823"}]


def test_group_must_match_the_element_kind() -> None:
    """Regression: the grab dialog used to demand ``browser/`` even for desktop."""
    assert group_kind_error("desktop/shadowbot", Kind.DESKTOP) is None
    assert group_kind_error("browser/poc/login", Kind.BROWSER) is None
    assert group_kind_error("/desktop/grab/", Kind.DESKTOP) is None

    desktop_err = group_kind_error("desktop/shadowbot", Kind.BROWSER)
    assert desktop_err is not None
    assert "browser/" in desktop_err, "错误提示必须说明该存到哪里"

    browser_err = group_kind_error("browser/grab", Kind.DESKTOP)
    assert browser_err is not None
    assert "desktop/" in browser_err
    assert "示例" not in browser_err

    empty_err = group_kind_error("", Kind.DESKTOP)
    assert empty_err is not None and "desktop/" in empty_err
