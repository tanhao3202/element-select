"""Entry point: ``elementrpa-picker`` (or ``python -m elementrpa.picker``).

Startup is two steps by design: **ask which project, then open it.**

    last project (remembered in ``<app_dir>/picker-last.json``)
        ↓  pre-selected in the dialog
    directory chooser ──取消──> the same default, opened anyway
        ↓
    ``<dir>/library`` exists? ──没有──> 新建空库（browser/desktop/image/flows）
        ↓ 有
    load and show

Why ask instead of just reopening the last project: switching projects is a
routine action, and the previous behaviour (v0.7.0 opened the data root) turned
the first double-click of the portable package into "library root does not
exist". Asking once covers both "same as yesterday" (press 确定) and "some other
folder" (navigate away) in one step.
"""

from __future__ import annotations

import argparse
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

from elementrpa.paths import data_root
from elementrpa.picker.app import ElementPickerApp
from elementrpa.picker.state import load_last_project


def initial_project(explicit: str | None = None) -> Path:
    """Directory to pre-select: ``--project`` → last used → data root.

    Args:
        explicit: Value of ``--project`` (skips the chooser entirely when set).

    Returns:
        The directory to open by default. ``--project`` and the remembered
        project are returned as given; the data root is the last resort.
    """
    if explicit:
        return Path(explicit)
    remembered = load_last_project()
    if remembered is not None:
        return remembered
    return data_root()


def ask_project(initial: Path, parent: tk.Misc | None = None) -> Path:
    """Run the directory chooser with ``initial`` pre-selected.

    Cancelling is **not** an error: ``initial`` is opened instead, so a
    mis-click never leaves the user staring at nothing. The folder is allowed
    to not exist yet in the chooser's own validation, because the picker
    creates ``library/`` anyway and the error for a really wrong path is
    reported once, in the GUI, with the path spelled out.
    """
    chosen = filedialog.askdirectory(
        title="选择项目目录（元素库 library/ 所在目录）",
        initialdir=str(initial),
        parent=parent,
    )
    return Path(chosen) if chosen else initial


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
        help="项目根目录（含 library/）；给了就不弹目录选择框",
    )
    parser.add_argument(
        "--select",
        default=None,
        help="启动后自动选中的元素引用，如 browser/分组/名称",
    )
    args = parser.parse_args(argv)

    root = tk.Tk()
    # Ask before showing anything: an empty window flashing up first, then the
    # dialog, reads like the app started with the wrong project.
    root.withdraw()
    project = initial_project(args.project)
    if args.project is None:
        project = ask_project(project, parent=root)
    root.deiconify()

    app = ElementPickerApp(root, project)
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
