"""Dev demo: picker with a parameterised element + live verify (auto-close).

Run:
    poc/browser_poc/start_chrome_debug.bat      # prerequisite (once)
    uv run python poc/params_demo.py
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

from elementrpa.picker.app import ElementPickerApp

ROOT_DIR = Path(__file__).resolve().parents[1]
DYNAMIC_PAGE = ROOT_DIR / "poc" / "browser_poc" / "dynamic_page.html"


def main() -> None:
    root = tk.Tk()
    app = ElementPickerApp(root, ROOT_DIR)

    def demo() -> None:
        try:
            app._get_driver().goto(DYNAMIC_PAGE.as_uri())
            app._select_ref("browser/poc/orders/订单行-编辑按钮")
            var = app._param_vars.get("order_no")
            if var is not None:
                var.set("SO-20261129-002")
            app._validate()
        except Exception as exc:  # noqa: BLE001 - demo helper
            app.status_var.set(f"demo error: {exc}")

    root.after(900, demo)
    root.after(12000, lambda: (app.shutdown(), root.destroy()))
    root.mainloop()


if __name__ == "__main__":
    main()
