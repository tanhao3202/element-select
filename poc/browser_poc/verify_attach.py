"""M1 PoC: attach to a running Chrome over CDP and verify browser capabilities.

Usage:
    1. Run ``start_chrome_debug.bat`` (starts Chrome with --remote-debugging-port=9222)
    2. ``uv run python poc/browser_poc/verify_attach.py``

Acceptance checks (docs/DESIGN.md §7 PoC-A):
    1. CDP endpoint reachable
    2. ``connect_over_cdp`` attaches; existing tabs enumerable
    3. role-based locator click takes effect (counter 0 -> 2)
    4. label-based input takes effect
    5. collection query counts all matched buttons, and ``nth(0)`` acts on one item
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import Browser, Page, sync_playwright

CDP_URL = "http://127.0.0.1:9222"
HERE = Path(__file__).resolve().parent
TEST_PAGE = HERE / "test_page.html"
SHOT_DIR = HERE / "shots"

_results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    """Record one check result and print it immediately.

    Args:
        name: Human-readable check name.
        ok: Whether the check passed.
        detail: Optional evidence shown next to the result.
    """
    _results.append((name, ok, detail))
    mark = "[PASS]" if ok else "[FAIL]"
    line = f"{mark} {name}"
    if detail:
        line += f" — {detail}"
    print(line, flush=True)


def cdp_version(timeout: float = 3.0) -> dict:
    """Query the CDP ``/json/version`` endpoint.

    Args:
        timeout: HTTP timeout in seconds.

    Returns:
        Parsed JSON payload (contains ``Browser`` and ``webSocketDebuggerUrl``).

    Raises:
        OSError: When the endpoint is unreachable.
    """
    with urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_checks(browser: Browser) -> None:
    """Run locator capability checks against the CDP-attached browser.

    Args:
        browser: Browser instance returned by ``connect_over_cdp``.
    """
    context = browser.contexts[0] if browser.contexts else browser.new_context()
    record("attach + enumerate tabs", True, f"{len(context.pages)} existing tab(s)")

    page: Page = context.new_page()
    page.goto(TEST_PAGE.as_uri())

    login_btn = page.get_by_role("button", name="登录")
    login_btn.click()
    login_btn.click()
    counter = page.locator("#click-count").inner_text()
    record("role locator click", counter == "2", f"click counter 0 -> {counter}")

    username = page.get_by_label("用户名")
    username.fill("rpa-admin")
    typed = page.get_by_label("用户名").input_value()
    record("label locator input", typed == "rpa-admin", f"#username = {typed!r}")

    task_buttons = page.get_by_role("button", name="处理")
    matched = task_buttons.count()
    record("collection count (expect: many)", matched == 5, f"matched {matched} buttons")

    task_buttons.nth(0).click()
    first_row = page.locator("#task-list li").nth(0).inner_text()
    record("collection nth() action", "已处理" in first_row, "row 1 -> 已处理")

    SHOT_DIR.mkdir(exist_ok=True)
    shot = SHOT_DIR / "poc_browser.png"
    page.screenshot(path=str(shot))
    print(f"       screenshot saved: {shot}")

    page.close()


def main() -> int:
    """Entry point: check CDP, attach, run checks, print summary.

    Returns:
        Process exit code (0 = all checks passed).
    """
    print(f"CDP endpoint: {CDP_URL}\n")
    try:
        info = cdp_version()
    except OSError as exc:
        print(f"[FAIL] CDP endpoint unreachable: {exc}")
        print("→ Start Chrome first: poc/browser_poc/start_chrome_debug.bat")
        return 1
    record("CDP endpoint", True, info.get("Browser", "unknown"))

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP_URL)
        try:
            run_checks(browser)
        finally:
            browser.close()

    failed = [item for item in _results if not item[1]]
    print()
    if failed:
        print(f"RESULT: {len(failed)} of {len(_results)} checks FAILED")
        return 1
    print(f"RESULT: all {len(_results)} checks PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
