"""Dev demo: full grab flow — pick an element and show the candidate dialog.

Run:
    poc/browser_poc/start_chrome_debug.bat      # prerequisite
    uv run python poc/grab_demo.py
"""

from __future__ import annotations

import threading
import time
import tkinter as tk
from pathlib import Path

from playwright.sync_api import sync_playwright

from elementrpa.picker.app import ElementPickerApp

ROOT_DIR = Path(__file__).resolve().parents[1]
TEST_PAGE = ROOT_DIR / "poc" / "browser_poc" / "test_page.html"
CDP_URL = "http://127.0.0.1:9222"


def prepare_page() -> None:
    """Load the test page in the debugging Chrome."""
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(CDP_URL)
        try:
            page = browser.contexts[0].pages[-1]
            page.goto(TEST_PAGE.as_uri())
        finally:
            browser.close()


def click_login_button(delay_s: float) -> None:
    """Simulate the user clicking the login button (pick target)."""
    time.sleep(delay_s)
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


def main() -> None:
    prepare_page()

    root = tk.Tk()
    app = ElementPickerApp(root, ROOT_DIR)

    # 1.2s: start the pick session on the loaded page; 3s: click the target
    root.after(1200, app._grab_browser)
    threading.Thread(target=click_login_button, args=(3.0,), daemon=True).start()
    root.after(15000, lambda: (app.shutdown(), root.destroy()))
    root.mainloop()


if __name__ == "__main__":
    main()
