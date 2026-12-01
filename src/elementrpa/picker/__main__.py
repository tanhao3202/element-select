"""Entry point: ``elementrpa-picker`` (or ``python -m elementrpa.picker``)."""

from __future__ import annotations

import argparse
import tkinter as tk
from pathlib import Path

from elementrpa.paths import data_root
from elementrpa.picker.app import ElementPickerApp


def main(argv: list[str] | None = None) -> int:
    """Launch the GUI picker.

    Args:
        argv: Optional CLI arguments (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="elementSelect 元素选择器（GUI）")
    parser.add_argument(
        "--project",
        default=None,
        help="项目根目录（含 library/），默认为数据根（打包版为程序所在目录，源码运行为当前目录）",
    )
    parser.add_argument(
        "--select",
        default=None,
        help="启动后自动选中的元素引用，如 browser/分组/名称",
    )
    args = parser.parse_args(argv)

    root = tk.Tk()
    app = ElementPickerApp(
        root, Path(args.project) if args.project else data_root()
    )
    if args.select:
        root.after(300, lambda: app._select_ref(args.select))

    def _on_close() -> None:
        app.shutdown()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", _on_close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
