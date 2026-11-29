"""Dev demo: open the picker, select a target and verify it (auto-close).

Run:
    poc/browser_poc/start_chrome_debug.bat      # prerequisite (once)
    uv run python poc/picker_demo.py
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

from elementrpa.picker.app import ElementPickerApp

ROOT_DIR = Path(__file__).resolve().parents[1]
TEST_PAGE = ROOT_DIR / "poc" / "browser_poc" / "test_page.html"


def main() -> None:
    root = tk.Tk()
    app = ElementPickerApp(root, ROOT_DIR)

    def demo() -> None:
        try:
            app._get_driver().goto(TEST_PAGE.as_uri())
            app._select_ref("browser/poc/login/登录按钮")
            app._validate()
        except Exception as exc:  # noqa: BLE001 - demo helper
            app.status_var.set(f"demo error: {exc}")

    root.after(800, demo)
    root.after(9000, lambda: (app.shutdown(), root.destroy()))
    root.mainloop()


if __name__ == "__main__":
    main()
